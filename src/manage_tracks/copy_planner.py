"""Task 06 & 09: Golden-track destination folder planner, executor, and report."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from manage_tracks.models import ProcessRun, ProcessRunTrack, Track, db
from manage_tracks.types import (
    CopyPlanReportData,
    DirectoryExecutionStatistics,
    PlannedArtistGroup,
    PlannedDiscGroup,
    PlannedReleaseGroup,
    PlannedTrackEntry,
)

# Matches filesystem-reserved characters (< > : " / \ | ? *) and
# ASCII control characters (0x00-0x1F) that cannot safely appear in paths.
_UNSAFE_PATH_CHAR_REGEX: str = r'[<>:"/\\|?*\x00-\x1f]'
_UNSAFE_PATH_CHARS: re.Pattern[str] = re.compile(_UNSAFE_PATH_CHAR_REGEX)


def sanitize_path_segment(value: str | None, fallback: str) -> str:
    """Sanitize a folder or file name segment so it is safe across filesystems."""
    raw_value: str = (value or "").strip()
    sanitized: str = _UNSAFE_PATH_CHARS.sub("_", raw_value).strip(" .")
    return sanitized or fallback


def build_golden_destination(
    base_dir: str | Path, track: ProcessRunTrack
) -> tuple[Path, str, str, str]:
    """Compute ``<base>/<Artist>/<Release>/<Disc>/<filename>`` for a golden track."""
    artist_folder: str = sanitize_path_segment(track.artist, "Unknown Artist")
    album_folder: str = sanitize_path_segment(track.album, "Unknown Album")
    disc_number: int = track.disc if track.disc and track.disc > 0 else 1
    disc_folder: str = f"Disc {disc_number:02d}"

    source_filename: str = Path(track.file_location).name if track.file_location else ""
    if not source_filename:
        extension: str = (track.extension or "bin").lstrip(".")
        source_filename = f"{sanitize_path_segment(track.title, 'track')}.{extension}"

    resolved_base_dir: Path = Path(str(base_dir).strip()).expanduser().resolve()
    destination_path: Path = (
        resolved_base_dir / artist_folder / album_folder / disc_folder / source_filename
    )
    return destination_path, artist_folder, album_folder, disc_folder


def plan_golden_copy(run: ProcessRun, base_dir: str | Path) -> CopyPlanReportData:
    """Build destination paths for all golden tracks in ``run`` and save to DB.

    Does NOT copy any files or create subdirectories on disk.
    """
    raw_base_dir: str = str(base_dir).strip()
    if not raw_base_dir:
        raise ValueError("Please choose a destination folder.")

    target_directory: Path = Path(raw_base_dir).expanduser()
    if not target_directory.exists():
        raise ValueError(f"Destination folder does not exist: {target_directory}")
    if not target_directory.is_dir():
        raise ValueError(f"Destination path is not a directory: {target_directory}")

    golden_tracks: list[ProcessRunTrack] = [
        run_track for run_track in run.tracks if run_track.is_golden
    ]
    if not golden_tracks:
        raise ValueError("This run has no golden tracks yet. Run deduplication first.")

    resolved_base_dir: Path = target_directory.resolve()
    run.copy_destination_root = str(resolved_base_dir)
    run.directories_created_at = None

    for run_track in golden_tracks:
        destination_path: Path
        destination_path, _, _, _ = build_golden_destination(
            resolved_base_dir, run_track
        )
        destination_text: str = str(destination_path)
        run_track.destination_path = destination_text

        if run_track.track_id is not None:
            linked_track: Track | None = db.session.get(Track, run_track.track_id)
            if linked_track is not None:
                linked_track.destination_path = destination_text

    try:
        db.session.commit()
    except SQLAlchemyError as error:
        db.session.rollback()
        raise ValueError(f"Database error while saving copy plan: {error}") from error

    return build_copy_plan_report(run)


def execute_directory_plan(run: ProcessRun) -> DirectoryExecutionStatistics:
    """Create planned Artist/Release/Disc folders on disk without copying files."""
    if not run.copy_destination_root:
        raise ValueError(
            "No copy plan has been saved for this run yet. Build a copy plan first."
        )

    base_directory: Path = Path(run.copy_destination_root).expanduser()
    if not base_directory.exists() or not base_directory.is_dir():
        raise ValueError(f"Destination base folder does not exist: {base_directory}")

    planned_tracks: list[ProcessRunTrack] = [
        run_track
        for run_track in run.tracks
        if run_track.is_golden and run_track.destination_path
    ]
    if not planned_tracks:
        raise ValueError(
            "This run has no planned golden track destinations to execute."
        )

    target_directories: list[Path] = sorted(
        {
            Path(run_track.destination_path).parent
            for run_track in planned_tracks
            if run_track.destination_path
        },
        key=lambda directory_path: str(directory_path).lower(),
    )

    created_count: int = 0
    existing_count: int = 0
    for directory_path in target_directories:
        if directory_path.exists():
            existing_count += 1
            continue
        try:
            directory_path.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise ValueError(
                f"Unable to create directory '{directory_path}': {error}"
            ) from error
        created_count += 1

    run.directories_created_at = datetime.now(UTC)
    try:
        db.session.commit()
    except SQLAlchemyError as error:
        db.session.rollback()
        raise ValueError(
            f"Database error while recording directory plan execution: {error}"
        ) from error

    return {
        "total_directories": len(target_directories),
        "created_count": created_count,
        "existing_count": existing_count,
        "directories": [str(directory_path) for directory_path in target_directories],
    }


def build_copy_plan_report(run: ProcessRun) -> CopyPlanReportData:
    """Build the hierarchical Artist -> Release -> Disc -> [tracks] report."""
    golden_tracks: list[ProcessRunTrack] = [
        run_track for run_track in run.tracks if run_track.is_golden
    ]
    golden_tracks.sort(
        key=lambda run_track: (
            (run_track.artist or "").lower(),
            (run_track.album or "").lower(),
            run_track.disc or 1,
            run_track.track_number or 0,
            (run_track.title or "").lower(),
        )
    )

    nested_hierarchy: dict[str, dict[str, dict[str, list[PlannedTrackEntry]]]] = (
        defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    )
    planned_count: int = 0

    for run_track in golden_tracks:
        artist_folder: str = sanitize_path_segment(run_track.artist, "Unknown Artist")
        album_folder: str = sanitize_path_segment(run_track.album, "Unknown Album")
        disc_number: int = (
            run_track.disc if run_track.disc and run_track.disc > 0 else 1
        )
        disc_folder: str = f"Disc {disc_number:02d}"
        if run_track.destination_path:
            planned_count += 1

        track_entry: PlannedTrackEntry = {
            "title": run_track.title,
            "track_number": run_track.track_number,
            "disc": disc_number,
            "extension": run_track.extension or "",
            "filename": (
                Path(run_track.file_location).name if run_track.file_location else ""
            ),
            "source_path": run_track.file_location,
            "destination_path": run_track.destination_path or "",
        }
        nested_hierarchy[artist_folder][album_folder][disc_folder].append(track_entry)

    artist_groups: list[PlannedArtistGroup] = []
    release_count: int = 0
    disc_count: int = 0

    for artist_name in sorted(nested_hierarchy, key=str.lower):
        release_groups: list[PlannedReleaseGroup] = []
        for album_name in sorted(nested_hierarchy[artist_name], key=str.lower):
            release_count += 1
            disc_groups: list[PlannedDiscGroup] = []
            for disc_label in sorted(nested_hierarchy[artist_name][album_name]):
                disc_count += 1
                disc_groups.append(
                    {
                        "disc_label": disc_label,
                        "tracks": nested_hierarchy[artist_name][album_name][disc_label],
                    }
                )
            release_groups.append({"album": album_name, "discs": disc_groups})
        artist_groups.append({"artist": artist_name, "releases": release_groups})

    return {
        "run": run,
        "destination_root": run.copy_destination_root or "",
        "directories_executed": run.directories_created_at is not None,
        "directories_created_at": run.directories_created_at,
        "tree": artist_groups,
        "total_golden": len(golden_tracks),
        "total_planned": planned_count,
        "artist_count": len(artist_groups),
        "release_count": release_count,
        "disc_count": disc_count,
    }
