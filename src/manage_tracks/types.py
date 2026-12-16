"""Shared TypedDict and type alias definitions for Manage Tracks."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, TypedDict

if TYPE_CHECKING:
    from manage_tracks.models import ProcessRun, ProcessRunTrack


class AudioFileRecord(TypedDict):
    """Single audio file entry discovered during a directory scan."""

    filename: str
    filepath: str


class DirectoryOption(TypedDict):
    """Subdirectory option returned by the web directory picker API."""

    name: str
    path: str


class DirectoryShortcut(TypedDict):
    """Quick-navigation shortcut shown in the web directory picker."""

    label: str
    path: str


class DirectoryListing(TypedDict):
    """JSON payload returned by the directory browser service."""

    current_path: str
    parent_path: str | None
    directories: list[DirectoryOption]
    shortcuts: list[DirectoryShortcut]
    error: str | None


class ProcessJobSnapshot(TypedDict):
    """Thread-safe progress snapshot for a background track-processing job."""

    job_id: str
    scan_id: int | None
    run_name: str
    status: str
    total_files: int
    processed_files: int
    processed_count: int
    created_count: int
    updated_count: int
    skipped_count: int
    current_file: str
    percent: int
    errors: list[str]
    error_message: str | None
    elapsed_seconds: float
    run_id: int | None


class GenreLookupStatistics(TypedDict):
    """Counts returned after running best-effort artist genre lookup."""

    attempted: int
    resolved: int
    unresolved: int


class RunArtistRow(TypedDict):
    """Grouped artist row displayed in a processed run report."""

    artist: str
    track_count: int
    album_count: int
    genre: str
    source: str
    is_unknown: bool
    is_lookup_eligible: bool


class RunTrackRow(TypedDict):
    """Track row with deduplication hash displayed in a processed run report."""

    artist: str
    album: str
    title: str
    disc: int
    track_number: int
    extension: str
    release_year: int | None
    file_location: str
    track_hash: str
    is_duplicate: bool


class TopGroupEntry(TypedDict):
    """Entry in the Top 10 Groups summary table."""

    name: str
    count: int
    albums: int


class TopGenreEntry(TypedDict):
    """Entry in the Top 10 Genres summary table."""

    name: str
    count: int


class TopReleaseYearEntry(TypedDict):
    """Entry in the Top 10 Release Years summary table."""

    year: int
    count: int


class RunReportData(TypedDict):
    """Complete data structure for a Task 03/04/07 processed run report."""

    run: ProcessRun
    artists: list[RunArtistRow]
    tracks: list[RunTrackRow]
    total_artists: int
    total_tracks: int
    duplicate_hash_count: int
    known_genre_count: int
    unknown_genre_count: int
    lookup_eligible_count: int
    genre_breakdown: list[tuple[str, int]]
    top_groups: list[TopGroupEntry]
    top_genres: list[TopGenreEntry]
    top_release_years: list[TopReleaseYearEntry]
    unknown_year_count: int


class DeduplicationGroup(TypedDict):
    """Hash group of one or more tracks in a deduplication report."""

    track_hash: str
    tracks: list[ProcessRunTrack]
    golden_track: ProcessRunTrack | None
    is_clash: bool
    reason_code: str
    reason_label: str


class DeduplicationReportData(TypedDict):
    """Complete data structure for a Task 05 deduplication report."""

    run: ProcessRun
    groups: list[DeduplicationGroup]
    total_tracks: int
    unique_hash_count: int
    golden_count: int
    duplicate_count: int
    clash_group_count: int


class PlannedTrackEntry(TypedDict):
    """Single golden track entry inside the hierarchical copy plan report."""

    title: str
    track_number: int
    disc: int
    extension: str
    filename: str
    source_path: str
    destination_path: str


class PlannedDiscGroup(TypedDict):
    """Disc folder node inside a release in the copy plan report."""

    disc_label: str
    tracks: list[PlannedTrackEntry]


class PlannedReleaseGroup(TypedDict):
    """Release (album) folder node inside an artist in the copy plan report."""

    album: str
    discs: list[PlannedDiscGroup]


class PlannedArtistGroup(TypedDict):
    """Top-level artist folder node in the copy plan report."""

    artist: str
    releases: list[PlannedReleaseGroup]


class CopyPlanReportData(TypedDict):
    """Complete data structure for a Task 06/09 copy plan report."""

    run: ProcessRun
    destination_root: str
    directories_executed: bool
    directories_created_at: datetime | None
    tree: list[PlannedArtistGroup]
    total_golden: int
    total_planned: int
    artist_count: int
    release_count: int
    disc_count: int


class DirectoryExecutionStatistics(TypedDict):
    """Summary returned after executing a directory plan on disk."""

    total_directories: int
    created_count: int
    existing_count: int
    directories: list[str]
