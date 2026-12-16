"""Audio file metadata extraction, Track dataclass, and JSON batch loader."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tinytag import TinyTag, TinyTagException

from manage_tracks.normalization import normalize_artist

_EXTENSION_PRECEDENCES: dict[str, int] = {
    "mp3": 10,
    "mp2": 9,
    "mp1": 8,
    "m4a": 7,
    "wav": 6,
    "ogg": 5,
}
_HASH_CHUNK_SIZE_BYTES: int = 65536


def clean_title(title: str | None) -> str | None:
    """Replace some of the more unfortunate chars from the title.

    :param title: Raw track title.
    :return: Cleaned title, or None when title is empty/None.
    """
    return title.replace(",", "-").replace('"', "'") if title else None


@dataclass
class Track:
    """Holds normalized audio track metadata for a single file."""

    artist: str
    album: str
    title: str
    track_number: int
    extension: str
    file_location: str
    track_hash: str
    bitrate: float
    bitdepth: int
    samplerate: int
    disc: int = field(default_factory=lambda: 1)
    genre: str | None = None
    release_year: int | None = None

    def extension_precedence(self) -> int:
        """Return the order of precedence for this extension.

        The order is mp3 > mp2 > mp1 > m4a > wav > ogg > other.
        """
        return (
            -1
            if self.extension not in _EXTENSION_PRECEDENCES
            else _EXTENSION_PRECEDENCES[self.extension]
        )


def _parse_int(raw_value: object, default_value: int) -> int:
    """Safely parse a tag integer such as '3' or '3/12'."""
    if raw_value is None:
        return default_value
    if isinstance(raw_value, int):
        return raw_value
    text_value: str = str(raw_value).strip()
    if not text_value:
        return default_value
    leading_token: str = text_value.split("/", 1)[0].strip()
    try:
        return int(leading_token)
    except ValueError:
        return default_value


def _parse_year(raw_value: object) -> int | None:
    """Extract a 4-digit release year from a tag value such as '1969-09-26'."""
    if raw_value is None:
        return None
    if isinstance(raw_value, int):
        return raw_value if 1000 <= raw_value <= 9999 else None
    text_value: str = str(raw_value).strip()
    if len(text_value) >= 4 and text_value[:4].isdigit():
        parsed_year: int = int(text_value[:4])
        return parsed_year if 1000 <= parsed_year <= 9999 else None
    return None


def build_track_hash(
    artist: str,
    album: str,
    disc: int,
    track_number: int,
    title: str,
) -> str:
    """Produce deduplication hash: '{artist}::{album}::{disc}-{track}-{title}'.

    Both ``disc`` and ``track_number`` are zero-padded when less than 10.
    """
    padded_disc: str = f"0{disc}" if disc < 10 else str(disc)
    padded_track_number: str = (
        f"0{track_number}" if track_number < 10 else str(track_number)
    )
    return f"{artist}::{album}::{padded_disc}-{padded_track_number}-{title}"


def compute_file_hash(filepath: Path) -> str:
    """Compute a deterministic SHA-256 hash of an audio file."""
    sha256_digest = hashlib.sha256()
    with filepath.open("rb") as file_handle:
        for chunk in iter(lambda: file_handle.read(_HASH_CHUNK_SIZE_BYTES), b""):
            sha256_digest.update(chunk)
    return sha256_digest.hexdigest()


def extract_track_metadata(filepath: str | Path) -> Track:
    """Read audio tags and technical metadata from ``filepath`` into a ``Track``."""
    candidate_path: Path = Path(filepath).expanduser()
    if not candidate_path.exists() or not candidate_path.is_file():
        raise ValueError(f"Audio file not found: {candidate_path}")

    resolved_path: Path = candidate_path.resolve()
    try:
        audio_tag: TinyTag = TinyTag.get(resolved_path)
    except (TinyTagException, OSError) as error:
        raise ValueError(
            f"Unable to read metadata from {resolved_path}: {error}"
        ) from error

    raw_artist: str = (audio_tag.artist or "").strip()
    normalized_artist: str = (
        normalize_artist(raw_artist) if raw_artist else "Unknown Artist"
    )
    album_name: str = (audio_tag.album or "").strip()
    raw_title: str = (audio_tag.title or "").strip() or resolved_path.stem
    cleaned_title: str = clean_title(raw_title) or resolved_path.stem
    track_number: int = _parse_int(audio_tag.track, 0)
    disc_number: int = _parse_int(audio_tag.disc, 1)
    file_extension: str = resolved_path.suffix.lstrip(".").lower()
    bitrate: float = float(audio_tag.bitrate or 0.0)
    bitdepth: int = int(audio_tag.bitdepth or 0)
    samplerate: int = int(audio_tag.samplerate or 0)
    raw_genre: str = (getattr(audio_tag, "genre", None) or "").strip()
    genre: str | None = raw_genre or None
    release_year: int | None = _parse_year(getattr(audio_tag, "year", None))
    track_hash: str = build_track_hash(
        normalized_artist, album_name, disc_number, track_number, cleaned_title
    )

    return Track(
        artist=normalized_artist,
        album=album_name,
        title=cleaned_title,
        track_number=track_number,
        extension=file_extension,
        file_location=str(resolved_path),
        track_hash=track_hash,
        bitrate=bitrate,
        bitdepth=bitdepth,
        samplerate=samplerate,
        disc=disc_number,
        genre=genre,
        release_year=release_year,
    )


def load_json_file_paths(json_path: str | Path) -> list[Path]:
    """Load and validate audio file paths from a Task 01 JSON file."""
    raw_json_path: str = str(json_path).strip()
    if not raw_json_path:
        raise ValueError("JSON file path is required.")

    source_file: Path = Path(raw_json_path).expanduser()
    if not source_file.exists() or not source_file.is_file():
        raise ValueError(f"JSON file does not exist: {source_file}")

    parsed_payload: Any
    try:
        parsed_payload = json.loads(source_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Unable to parse JSON file {source_file}: {error}") from error

    if not isinstance(parsed_payload, dict) or not isinstance(
        parsed_payload.get("files"), list
    ):
        raise ValueError("Invalid JSON format: expected an object with a 'files' list.")

    audio_paths: list[Path] = []
    for file_entry in parsed_payload["files"]:
        if isinstance(file_entry, dict) and file_entry.get("filepath"):
            audio_paths.append(Path(str(file_entry["filepath"])))
    return audio_paths
