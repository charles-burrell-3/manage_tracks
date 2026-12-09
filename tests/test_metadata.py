"""Unit tests for Track dataclass, clean_title, precedence, and metadata extraction."""

from __future__ import annotations

import json
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest
from tinytag import TinyTag, TinyTagException

from manage_tracks.metadata import (
    Track,
    build_track_hash,
    clean_title,
    extract_track_metadata,
    load_json_file_paths,
)


def _write_wav(path: Path) -> None:
    """Create a tiny valid PCM WAV file for real TinyTag testing."""
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(b"\x00\x00" * 100)


def test_clean_title() -> None:
    """clean_title replaces commas and double quotes and handles empty/None values."""
    assert clean_title('Hello, "World"') == "Hello- 'World'"
    assert clean_title("") is None
    assert clean_title(None) is None


def test_track_dataclass_default_disc_and_extension_precedence() -> None:
    """Track defaults disc to 1 and computes extension precedence accurately."""
    expected = {
        "mp3": 10,
        "mp2": 9,
        "mp1": 8,
        "m4a": 7,
        "wav": 6,
        "ogg": 5,
        "flac": -1,
    }
    for ext, score in expected.items():
        track = Track(
            artist="Toto",
            album="Toto IV",
            title="Africa",
            track_number=10,
            extension=ext,
            file_location=f"/music/africa.{ext}",
            track_hash="abc123",
            bitrate=320.0,
            bitdepth=16,
            samplerate=44100,
        )
        assert track.disc == 1
        assert track.extension_precedence() == score


def test_build_track_hash_padding() -> None:
    """build_track_hash zero-pads disc and track numbers < 10 and keeps >= 10."""
    assert (
        build_track_hash("The Beatles", "Abbey Road", 1, 3, "Something")
        == "The Beatles::Abbey Road::01-03-Something"
    )
    assert (
        build_track_hash("Rush", "Moving Pictures", 10, 12, "YYZ")
        == "Rush::Moving Pictures::10-12-YYZ"
    )


def test_extract_track_metadata_real_wav(tmp_path: Path) -> None:
    """extract_track_metadata reads real technical fields from a WAV file."""
    wav_path = tmp_path / 'Track, "One".wav'
    _write_wav(wav_path)

    track = extract_track_metadata(wav_path)
    assert track.artist == "Unknown Artist"
    assert track.title == "Track- 'One'"
    assert track.extension == "wav"
    assert track.disc == 1
    assert track.samplerate == 44100
    assert track.bitdepth == 16
    assert track.track_hash == "Unknown Artist::::01-00-Track- 'One'"
    assert track.file_location == str(wav_path.resolve())


def test_extract_track_metadata_normalized_and_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """extract_track_metadata normalizes artist, cleans title, and handles errors."""
    audio = tmp_path / "song.mp3"
    audio.write_bytes(b"fake-mp3-bytes")

    fake_tag = SimpleNamespace(
        artist="Bob Marley and the Wailers",
        album="Legend",
        title='Three Little Birds, "Live"',
        track="4/14",
        disc="2/2",
        bitrate=256.5,
        bitdepth=16,
        samplerate=48000,
    )
    monkeypatch.setattr(TinyTag, "get", lambda _p: fake_tag)

    track = extract_track_metadata(audio)
    assert track.artist == "Bob Marley & The Wailers"
    assert track.album == "Legend"
    assert track.title == "Three Little Birds- 'Live'"
    assert track.track_number == 4
    assert track.disc == 2
    assert track.extension == "mp3"
    assert track.extension_precedence() == 10
    assert track.bitrate == 256.5
    assert track.bitdepth == 16
    assert track.samplerate == 48000

    with pytest.raises(ValueError, match="Audio file not found"):
        extract_track_metadata(tmp_path / "missing.mp3")

    def _bad_tag(_p: Path) -> object:
        raise TinyTagException("corrupt header")

    monkeypatch.setattr(TinyTag, "get", _bad_tag)
    with pytest.raises(ValueError, match="Unable to read metadata"):
        extract_track_metadata(audio)


def test_load_json_file_paths_valid_and_errors(tmp_path: Path) -> None:
    """load_json_file_paths loads valid JSON lists and rejects malformed files."""
    json_file = tmp_path / "tree.json"
    json_file.write_text(
        json.dumps(
            {
                "files": [
                    {"filename": "a.mp3", "filepath": "/music/a.mp3"},
                    {"filename": "b.ogg", "filepath": "/music/b.ogg"},
                ]
            }
        ),
        encoding="utf-8",
    )
    assert load_json_file_paths(json_file) == [
        Path("/music/a.mp3"),
        Path("/music/b.ogg"),
    ]

    with pytest.raises(ValueError, match="JSON file path is required"):
        load_json_file_paths("   ")

    with pytest.raises(ValueError, match="does not exist"):
        load_json_file_paths(tmp_path / "missing.json")

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ValueError, match="Unable to parse JSON"):
        load_json_file_paths(bad_json)

    wrong_shape = tmp_path / "wrong.json"
    wrong_shape.write_text(json.dumps({"other": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid JSON format"):
        load_json_file_paths(wrong_shape)
