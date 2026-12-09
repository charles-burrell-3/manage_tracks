"""Unit tests for the recursive audio scanner, directory browser, and JSON exporter."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from manage_tracks.scanner import (
    ELIGIBLE_EXTENSIONS,
    build_output_path,
    create_directory,
    list_directories,
    save_file_tree_json,
    scan_and_export,
    scan_audio_files,
)


def test_build_output_path_valid_and_auto_extension(tmp_path: Path) -> None:
    """build_output_path joins destination dir and filename, appending .json if bare."""
    assert build_output_path(tmp_path, "my_tracks") == tmp_path.resolve() / (
        "my_tracks.json"
    )
    assert build_output_path(tmp_path, "export.json") == tmp_path.resolve() / (
        "export.json"
    )
    assert build_output_path(tmp_path, "tree.txt") == tmp_path.resolve() / "tree.txt"


def test_build_output_path_validation_errors(tmp_path: Path) -> None:
    """build_output_path rejects invalid directories and unsafe filenames."""
    with pytest.raises(ValueError, match="Destination directory is required"):
        build_output_path("", "tracks.json")

    with pytest.raises(ValueError, match="does not exist"):
        build_output_path(tmp_path / "missing", "tracks.json")

    file_not_dir = tmp_path / "file.txt"
    file_not_dir.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="not a directory"):
        build_output_path(file_not_dir, "tracks.json")

    with pytest.raises(ValueError, match="JSON filename is required"):
        build_output_path(tmp_path, "   ")

    for bad_name in ("sub/tracks.json", "..", ".", "a\\b.json"):
        with pytest.raises(ValueError, match="without directory separators"):
            build_output_path(tmp_path, bad_name)


def test_create_directory_success_and_validation_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """create_directory creates a new folder and rejects invalid inputs or OS errors."""
    created = create_directory(tmp_path, "json_exports")
    assert created == (tmp_path / "json_exports").resolve()
    assert created.is_dir()

    with pytest.raises(ValueError, match="already exists"):
        create_directory(tmp_path, "json_exports")

    with pytest.raises(ValueError, match="Parent directory is required"):
        create_directory("", "new_dir")

    with pytest.raises(ValueError, match="does not exist"):
        create_directory(tmp_path / "missing_parent", "new_dir")

    regular_file = tmp_path / "a_file.txt"
    regular_file.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="not a directory"):
        create_directory(regular_file, "new_dir")

    with pytest.raises(ValueError, match="Folder name is required"):
        create_directory(tmp_path, "   ")

    for bad_name in ("a/b", "..", ".", "a\\b"):
        with pytest.raises(ValueError, match="without directory separators"):
            create_directory(tmp_path, bad_name)

    def _fail_mkdir(*_args: object, **_kwargs: object) -> None:
        raise OSError("permission denied")

    monkeypatch.setattr(Path, "mkdir", _fail_mkdir)
    with pytest.raises(ValueError, match="Unable to create folder"):
        create_directory(tmp_path, "cannot_create")


def test_list_directories_filtering_and_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """list_directories lists folders, respects hidden flag, and handles errors."""
    (tmp_path / "Beta").mkdir()
    (tmp_path / "alpha").mkdir()
    (tmp_path / ".secret").mkdir()
    (tmp_path / "note.txt").write_text("hi", encoding="utf-8")

    result = list_directories(tmp_path)
    assert result["current_path"] == str(tmp_path.resolve())
    assert [d["name"] for d in result["directories"]] == ["alpha", "Beta"]
    assert result["error"] is None

    result_hidden = list_directories(tmp_path, include_hidden=True)
    assert [d["name"] for d in result_hidden["directories"]] == [
        ".secret",
        "alpha",
        "Beta",
    ]

    with pytest.raises(ValueError, match="does not exist"):
        list_directories(tmp_path / "missing")

    with pytest.raises(ValueError, match="not a directory"):
        list_directories(tmp_path / "note.txt")

    def _deny_iterdir(_self: Path) -> object:
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "iterdir", _deny_iterdir)
    denied = list_directories(tmp_path)
    assert denied["directories"] == []
    assert "Permission denied" in str(denied["error"])


def test_scan_audio_files_recursively_filters_extensions(tmp_path: Path) -> None:
    """Scanner recurses subdirectories and only keeps eligible audio files."""
    nested = tmp_path / "artist" / "album"
    nested.mkdir(parents=True)

    (tmp_path / "root_track.mp3").write_bytes(b"mp3")
    (tmp_path / "readme.txt").write_text("ignore", encoding="utf-8")
    (nested / "song_one.M4A").write_bytes(b"m4a")
    (nested / "song_two.wav").write_bytes(b"wav")
    (nested / "song_three.ogg").write_bytes(b"ogg")
    (nested / "cover.jpg").write_bytes(b"jpg")

    results = scan_audio_files(tmp_path)

    assert len(results) == 4
    filenames = {item["filename"] for item in results}
    assert filenames == {
        "root_track.mp3",
        "song_one.M4A",
        "song_two.wav",
        "song_three.ogg",
    }
    for item in results:
        path = Path(item["filepath"])
        assert path.is_absolute()
        assert path.name == item["filename"]
        assert path.suffix.lower() in ELIGIBLE_EXTENSIONS


def test_scan_audio_files_validation_errors(tmp_path: Path) -> None:
    """Scanner raises ValueError for empty, missing, or non-directory paths."""
    with pytest.raises(ValueError, match="required"):
        scan_audio_files("   ")

    with pytest.raises(ValueError, match="does not exist"):
        scan_audio_files(tmp_path / "does_not_exist")

    regular_file = tmp_path / "single.mp3"
    regular_file.write_bytes(b"data")
    with pytest.raises(ValueError, match="not a directory"):
        scan_audio_files(regular_file)


def test_save_file_tree_json_and_scan_and_export(tmp_path: Path) -> None:
    """Export writes JSON with a files array of filename/filepath dicts."""
    music_dir = tmp_path / "music"
    sub_dir = music_dir / "disc1"
    sub_dir.mkdir(parents=True)
    track_path = sub_dir / "hello.mp3"
    track_path.write_bytes(b"audio")

    output_file = tmp_path / "out" / "tree.json"
    files, saved_path = scan_and_export(music_dir, output_file)

    assert len(files) == 1
    assert saved_path == output_file.resolve()

    loaded = json.loads(saved_path.read_text(encoding="utf-8"))
    assert loaded == {
        "files": [
            {
                "filename": "hello.mp3",
                "filepath": str(track_path.resolve()),
            }
        ]
    }


def test_save_file_tree_json_validation_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """JSON exporter rejects empty paths, directories, and OS write errors."""
    with pytest.raises(ValueError, match="required"):
        save_file_tree_json([], "")

    with pytest.raises(ValueError, match="directory"):
        save_file_tree_json([], tmp_path)

    def _fail_write(*_args: object, **_kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", _fail_write)
    with pytest.raises(ValueError, match="Unable to write output file"):
        save_file_tree_json([], tmp_path / "tree.json")
