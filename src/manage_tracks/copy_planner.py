"""Task 06: Golden-track destination folder planner and report builder (dry-run)."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from manage_tracks.models import ProcessRun, ProcessRunTrack, Track, db

_UNSAFE_PATH_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_path_segment(value: str | None, fallback: str) -> str:
    """Sanitize a folder or file name segment so it is safe across filesystems."""
    raw = (value or "").strip()
    cleaned = _UNSAFE_PATH_CHARS.sub("_", raw).strip(" .")
    return cleaned or fallback


def build_golden_destination(
    base_dir: str | Path, track: ProcessRunTrack
) -> tuple[Path, str, str, str]:
    """Compute ``<base>/<Artist>/<Release>/<Disc>/<filename>`` for a golden track."""
    artist_folder = sanitize_path_segment(track.artist, "Unknown Artist")
    album_folder = sanitize_path_segment(track.album, "Unknown Album")
    disc_num = track.disc if track.disc and track.disc > 0 else 1
    disc_folder = f"Disc {disc_num:02d}"

    source_name = Path(track.file_location).name if track.file_location else ""
    if not source_name:
        ext = (track.extension or "bin").lstrip(".")
        source_name = f"{sanitize_path_segment(track.title, 'track')}.{ext}"

    resolved_base = Path(str(base_dir).strip()).expanduser().resolve()
    dest = resolved_base / artist_folder / album_folder / disc_folder / source_name
    return dest, artist_folder, album_folder, disc_folder


def plan_golden_copy(run: ProcessRun, base_dir: str | Path) -> dict[str, Any]:
    """Build destination paths for all golden tracks in ``run`` and save to DB.

    Does NOT copy any files or create subdirectories on disk.
    """
    raw_dir = str(base_dir).strip()
    if not raw_dir:
        raise ValueError("Please choose a destination folder.")

    target = Path(raw_dir).expanduser()
    if not target.exists():
        raise ValueError(f"Destination folder does not exist: {target}")
    if not target.is_dir():
        raise ValueError(f"Destination path is not a directory: {target}")

    golden_tracks = [t for t in run.tracks if t.is_golden]
    if not golden_tracks:
        raise ValueError("This run has no golden tracks yet. Run deduplication first.")

    resolved_base = target.resolve()
    run.copy_destination_root = str(resolved_base)
    run.directories_created_at = None

    for run_track in golden_tracks:
        dest_path, _artist, _album, _disc = build_golden_destination(
            resolved_base, run_track
        )
        dest_str = str(dest_path)
        run_track.destination_path = dest_str

        if run_track.track_id is not None:
            db_track = db.session.get(Track, run_track.track_id)
            if db_track is not None:
                db_track.destination_path = dest_str

    try:
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        raise ValueError(f"Database error while saving copy plan: {exc}") from exc

    return build_copy_plan_report(run)


def execute_directory_plan(run: ProcessRun) -> dict[str, Any]:
    """Create planned Artist/Release/Disc folders on disk without copying files."""
    if not run.copy_destination_root:
        raise ValueError(
            "No copy plan has been saved for this run yet. Build a copy plan first."
        )

    base = Path(run.copy_destination_root).expanduser()
    if not base.exists() or not base.is_dir():
        raise ValueError(f"Destination base folder does not exist: {base}")

    planned_tracks = [t for t in run.tracks if t.is_golden and t.destination_path]
    if not planned_tracks:
        raise ValueError(
            "This run has no planned golden track destinations to execute."
        )

    target_dirs = sorted(
        {Path(t.destination_path).parent for t in planned_tracks if t.destination_path},
        key=lambda p: str(p).lower(),
    )

    created_count = 0
    existing_count = 0
    for directory in target_dirs:
        if directory.exists():
            existing_count += 1
            continue
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ValueError(
                f"Unable to create directory '{directory}': {exc}"
            ) from exc
        created_count += 1

    run.directories_created_at = datetime.now(UTC)
    try:
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        raise ValueError(
            f"Database error while recording directory plan execution: {exc}"
        ) from exc

    return {
        "total_directories": len(target_dirs),
        "created_count": created_count,
        "existing_count": existing_count,
        "directories": [str(d) for d in target_dirs],
    }


def build_copy_plan_report(run: ProcessRun) -> dict[str, Any]:
    """Build the hierarchical Artist -> Release -> Disc -> [tracks] report."""
    golden_tracks = [t for t in run.tracks if t.is_golden]
    golden_tracks.sort(
        key=lambda t: (
            (t.artist or "").lower(),
            (t.album or "").lower(),
            t.disc or 1,
            t.track_number or 0,
            (t.title or "").lower(),
        )
    )

    nested: dict[str, dict[str, dict[str, list[dict[str, Any]]]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(list))
    )
    planned_count = 0

    for item in golden_tracks:
        artist_folder = sanitize_path_segment(item.artist, "Unknown Artist")
        album_folder = sanitize_path_segment(item.album, "Unknown Album")
        disc_num = item.disc if item.disc and item.disc > 0 else 1
        disc_folder = f"Disc {disc_num:02d}"
        if item.destination_path:
            planned_count += 1
        nested[artist_folder][album_folder][disc_folder].append(
            {
                "title": item.title,
                "track_number": item.track_number,
                "disc": disc_num,
                "extension": item.extension or "",
                "filename": Path(item.file_location).name if item.file_location else "",
                "source_path": item.file_location,
                "destination_path": item.destination_path or "",
            }
        )

    tree: list[dict[str, Any]] = []
    release_count = 0
    disc_count = 0

    for artist_name in sorted(nested, key=str.lower):
        releases_list: list[dict[str, Any]] = []
        for album_name in sorted(nested[artist_name], key=str.lower):
            release_count += 1
            discs_list: list[dict[str, Any]] = []
            for disc_label in sorted(nested[artist_name][album_name]):
                disc_count += 1
                discs_list.append(
                    {
                        "disc_label": disc_label,
                        "tracks": nested[artist_name][album_name][disc_label],
                    }
                )
            releases_list.append(
                {
                    "album": album_name,
                    "discs": discs_list,
                }
            )
        tree.append(
            {
                "artist": artist_name,
                "releases": releases_list,
            }
        )

    return {
        "run": run,
        "destination_root": run.copy_destination_root or "",
        "directories_executed": run.directories_created_at is not None,
        "directories_created_at": run.directories_created_at,
        "tree": tree,
        "total_golden": len(golden_tracks),
        "total_planned": planned_count,
        "artist_count": len(tree),
        "release_count": release_count,
        "disc_count": disc_count,
    }
