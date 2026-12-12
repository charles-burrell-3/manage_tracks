"""Audio file metadata extraction, Track dataclass, and JSON batch loader."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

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


def clean_title(title: str | None) -> str | None:
    """Replace some of the more unfortunate chars from the title.

    :param title: Raw track title.
    :return: Cleaned title, or None when title is empty/None.
    """
    return title.replace(",", "-").replace('"', "'") if title else None


@dataclass
class Track:
    """Holds track data."""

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


def _parse_int(value: object, default: int) -> int:
    """Safely parse a tag integer such as '3' or '3/12'."""
    if value is None:
        return default
    if isinstance(value, int):
        return value
    raw = str(value).strip()
    if not raw:
        return default
    head = raw.split("/", 1)[0].strip()
    try:
        return int(head)
    except ValueError:
        return default


def _parse_year(value: object) -> int | None:
    """Extract a 4-digit release year from a tag value such as '1969-09-26'."""
    if value is None:
        return None
    if isinstance(value, int):
        return value if 1000 <= value <= 9999 else None
    raw = str(value).strip()
    if len(raw) >= 4 and raw[:4].isdigit():
        year = int(raw[:4])
        return year if 1000 <= year <= 9999 else None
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
    disc_str = f"0{disc}" if disc < 10 else str(disc)
    track_str = f"0{track_number}" if track_number < 10 else str(track_number)
    return f"{artist}::{album}::{disc_str}-{track_str}-{title}"


def compute_file_hash(filepath: Path) -> str:
    """Compute a deterministic SHA-256 hash of an audio file."""
    digest = hashlib.sha256()
    with filepath.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def extract_track_metadata(filepath: str | Path) -> Track:
    """Read audio tags and technical metadata from ``filepath`` into a ``Track``."""
    path = Path(filepath).expanduser()
    if not path.exists() or not path.is_file():
        raise ValueError(f"Audio file not found: {path}")

    resolved = path.resolve()
    try:
        tag = TinyTag.get(resolved)
    except (TinyTagException, OSError) as exc:
        raise ValueError(f"Unable to read metadata from {resolved}: {exc}") from exc

    raw_artist = (tag.artist or "").strip()
    artist = normalize_artist(raw_artist) if raw_artist else "Unknown Artist"
    album = (tag.album or "").strip()
    raw_title = (tag.title or "").strip() or resolved.stem
    title = clean_title(raw_title) or resolved.stem
    track_number = _parse_int(tag.track, 0)
    disc = _parse_int(tag.disc, 1)
    extension = resolved.suffix.lstrip(".").lower()
    bitrate = float(tag.bitrate or 0.0)
    bitdepth = int(tag.bitdepth or 0)
    samplerate = int(tag.samplerate or 0)
    raw_genre = (getattr(tag, "genre", None) or "").strip()
    genre = raw_genre or None
    release_year = _parse_year(getattr(tag, "year", None))
    track_hash = build_track_hash(artist, album, disc, track_number, title)

    return Track(
        artist=artist,
        album=album,
        title=title,
        track_number=track_number,
        extension=extension,
        file_location=str(resolved),
        track_hash=track_hash,
        bitrate=bitrate,
        bitdepth=bitdepth,
        samplerate=samplerate,
        disc=disc,
        genre=genre,
        release_year=release_year,
    )


def load_json_file_paths(json_path: str | Path) -> list[Path]:
    """Load and validate audio file paths from a Task 01 JSON file."""
    raw = str(json_path).strip()
    if not raw:
        raise ValueError("JSON file path is required.")

    path = Path(raw).expanduser()
    if not path.exists() or not path.is_file():
        raise ValueError(f"JSON file does not exist: {path}")

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Unable to parse JSON file {path}: {exc}") from exc

    if not isinstance(data, dict) or not isinstance(data.get("files"), list):
        raise ValueError("Invalid JSON format: expected an object with a 'files' list.")

    paths: list[Path] = []
    for entry in data["files"]:
        if isinstance(entry, dict) and entry.get("filepath"):
            paths.append(Path(str(entry["filepath"])))
    return paths
