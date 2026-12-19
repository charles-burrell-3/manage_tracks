"""macOS iTunesLibrary integration, sync job manager, and groupings report builder."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import threading
import time
import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from flask import Flask, current_app, has_app_context
from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError

from manage_tracks.models import ItunesTrackGrouping, ProcessRun, db
from manage_tracks.normalization import normalize_artist
from manage_tracks.types import (
    GroupingsReportData,
    GroupingSummaryRow,
    GroupingSyncJobSnapshot,
    GroupingTrackRow,
    ItunesGroupingEntry,
)

DEFAULT_LIBRARY_TIMEOUT_SECONDS: int = 120
LIBRARY_TIMEOUT_ENV_VAR: str = "MUSIC_LIBRARY_TIMEOUT"
_TOP_ARTISTS_PREVIEW_LIMIT: int = 5

StageCallback = Callable[[str, int, int], None]

_ITUNES_LIBRARY_SWIFT_SOURCE: str = """\
import Foundation
import iTunesLibrary

do {
    let library = try ITLibrary(apiVersion: "1.0")
    var records: [[String: Any]] = []
    for item in library.allMediaItems {
        guard let rawGrouping = item.grouping else { continue }
        let grouping = rawGrouping.trimmingCharacters(in: .whitespacesAndNewlines)
        if grouping.isEmpty { continue }
        let artist = item.artist?.name ?? ""
        let album = item.album.title ?? ""
        let title = item.title
        let location = item.location?.path ?? ""
        records.append([
            "grouping": grouping,
            "artist": artist,
            "album": album,
            "title": title,
            "file_location": location,
        ])
    }
    let data = try JSONSerialization.data(withJSONObject: records, options: [])
    if let jsonText = String(data: data, encoding: .utf8) {
        print(jsonText)
    }
} catch {
    fputs("iTunesLibrary error: \\(error.localizedDescription)\\n", stderr)
    exit(1)
}
"""


def get_library_timeout(
    default: int = DEFAULT_LIBRARY_TIMEOUT_SECONDS,
) -> int:
    """Return configured iTunesLibrary sync timeout seconds from env (default 120)."""
    raw_timeout: str = os.environ.get(LIBRARY_TIMEOUT_ENV_VAR, "").strip()
    if not raw_timeout:
        return default
    try:
        parsed_timeout: int = int(raw_timeout)
    except ValueError:
        return default
    return parsed_timeout if parsed_timeout >= 1 else default


def _normalize_location(raw_location: str) -> str | None:
    """Normalize a POSIX file path returned by iTunesLibrary for reliable matching."""
    cleaned_location: str = raw_location.strip()
    if not cleaned_location:
        return None
    try:
        return str(Path(cleaned_location).expanduser().resolve(strict=False))
    except OSError:
        return cleaned_location


def parse_itunes_library_json(raw_output: str) -> list[ItunesGroupingEntry]:
    """Parse JSON emitted by the Swift ``iTunesLibrary`` helper into typed entries."""
    cleaned_output: str = raw_output.strip()
    if not cleaned_output:
        return []

    parsed_payload: object
    try:
        parsed_payload = json.loads(cleaned_output)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Unable to parse Apple Music library output: {error}"
        ) from error

    if not isinstance(parsed_payload, list):
        raise ValueError("Unexpected Apple Music library output format.")

    entries: list[ItunesGroupingEntry] = []
    for item in parsed_payload:
        if not isinstance(item, dict):
            continue
        grouping_value: str = str(item.get("grouping") or "").strip()
        if not grouping_value:
            continue

        raw_artist: str = str(item.get("artist") or "").strip() or "Unknown Artist"
        normalized_artist_name: str = normalize_artist(raw_artist)
        album_value: str | None = str(item.get("album") or "").strip() or None
        title_value: str = str(item.get("title") or "").strip() or "Untitled"
        raw_location: str = str(item.get("file_location") or "")
        file_location: str | None = _normalize_location(raw_location)

        entries.append(
            {
                "grouping": grouping_value,
                "artist": raw_artist,
                "normalized_artist": normalized_artist_name,
                "album": album_value,
                "title": title_value,
                "file_location": file_location,
            }
        )
    return entries


def _ensure_compiled_helper(cache_dir: Path, timeout_seconds: int) -> Path | None:
    """Compile and cache the Swift ``iTunesLibrary`` helper binary for fast syncs."""
    source_digest: str = hashlib.sha256(
        _ITUNES_LIBRARY_SWIFT_SOURCE.encode("utf-8")
    ).hexdigest()[:12]
    binary_path: Path = cache_dir / f"itunes_groupings_{source_digest}.bin"
    if binary_path.exists() and os.access(binary_path, os.X_OK):
        return binary_path

    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        compile_result: subprocess.CompletedProcess[str] = subprocess.run(
            ["swiftc", "-O", "-", "-o", str(binary_path)],
            input=_ITUNES_LIBRARY_SWIFT_SOURCE,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None

    if compile_result.returncode != 0 or not binary_path.exists():
        return None
    return binary_path


def fetch_itunes_groupings(
    *,
    timeout_seconds: int | None = None,
    cache_dir: Path | None = None,
) -> list[ItunesGroupingEntry]:
    """Query Apple Music's native ``iTunesLibrary`` framework for grouped tracks."""
    effective_timeout: int = (
        timeout_seconds if timeout_seconds is not None else get_library_timeout()
    )
    compiled_helper: Path | None = (
        _ensure_compiled_helper(cache_dir, effective_timeout)
        if cache_dir is not None
        else None
    )

    command: list[str]
    stdin_payload: str | None
    if compiled_helper is not None:
        command = [str(compiled_helper)]
        stdin_payload = None
    else:
        command = ["swift", "-"]
        stdin_payload = _ITUNES_LIBRARY_SWIFT_SOURCE

    completed: subprocess.CompletedProcess[str]
    try:
        completed = subprocess.run(
            command,
            input=stdin_payload,
            capture_output=True,
            text=True,
            timeout=effective_timeout,
            check=False,
        )
    except FileNotFoundError as error:
        raise ValueError(
            "Swift toolchain is not available on this system to query iTunesLibrary."
        ) from error
    except subprocess.TimeoutExpired as error:
        raise ValueError(
            f"Timed out after {effective_timeout}s reading Apple Music library."
        ) from error
    except OSError as error:
        raise ValueError(f"Unable to run iTunesLibrary helper: {error}") from error

    if completed.returncode != 0:
        stderr_message: str = completed.stderr.strip() or (
            f"iTunesLibrary helper exited with status {completed.returncode}."
        )
        raise ValueError(f"Apple Music library query failed: {stderr_message}")

    return parse_itunes_library_json(completed.stdout)


def sync_itunes_groupings(
    *,
    timeout_seconds: int | None = None,
    on_stage: StageCallback | None = None,
) -> int:
    """Fetch groupings via ``iTunesLibrary`` and replace the persisted DB snapshot."""
    if on_stage is not None:
        on_stage("Reading Apple Music library via iTunesLibrary…", 0, 0)

    helper_cache_dir: Path | None = (
        Path(current_app.instance_path)
        if has_app_context() and not bool(current_app.config.get("TESTING", False))
        else None
    )
    fetched_entries: list[ItunesGroupingEntry] = fetch_itunes_groupings(
        timeout_seconds=timeout_seconds,
        cache_dir=helper_cache_dir,
    )
    distinct_groupings: int = len({entry["grouping"] for entry in fetched_entries})
    if on_stage is not None:
        on_stage(
            f"Saving {len(fetched_entries)} tracks across "
            f"{distinct_groupings} groupings to database…",
            len(fetched_entries),
            distinct_groupings,
        )

    sync_timestamp: datetime = datetime.now(UTC)

    try:
        db.session.execute(delete(ItunesTrackGrouping))
        for entry in fetched_entries:
            db.session.add(
                ItunesTrackGrouping(
                    grouping=entry["grouping"],
                    artist=entry["artist"],
                    normalized_artist=entry["normalized_artist"],
                    album=entry["album"],
                    title=entry["title"],
                    file_location=entry["file_location"],
                    synced_at=sync_timestamp,
                )
            )
        db.session.commit()
    except SQLAlchemyError as error:
        db.session.rollback()
        raise ValueError(
            f"Database error while saving Apple Music groupings: {error}"
        ) from error

    return len(fetched_entries)


@dataclass
class GroupingSyncJob:
    """Tracks live progress of a background Apple Music grouping sync."""

    job_id: str
    status: str = "running"
    stage: str = "Reading Apple Music library via iTunesLibrary…"
    synced_count: int = 0
    total_groupings: int = 0
    error_message: str | None = None
    started_at: float = field(default_factory=time.monotonic)
    finished_at: float | None = None

    @property
    def elapsed_seconds(self) -> float:
        """Return elapsed sync time in seconds."""
        end_timestamp: float = (
            self.finished_at if self.finished_at is not None else time.monotonic()
        )
        return round(max(0.0, end_timestamp - self.started_at), 2)

    def to_dict(self) -> GroupingSyncJobSnapshot:
        """Serialize job progress for JSON API responses."""
        return {
            "job_id": self.job_id,
            "status": self.status,
            "stage": self.stage,
            "synced_count": self.synced_count,
            "total_groupings": self.total_groupings,
            "elapsed_seconds": self.elapsed_seconds,
            "error_message": self.error_message,
        }


class GroupingSyncJobManager:
    """Thread-safe registry ensuring only one Apple Music sync runs at a time."""

    def __init__(self) -> None:
        self._lock: threading.Lock = threading.Lock()
        self._jobs: dict[str, GroupingSyncJob] = {}
        self._active_job_id: str | None = None

    def active_job(self) -> GroupingSyncJobSnapshot | None:
        """Return a snapshot of the currently running sync job, or None."""
        with self._lock:
            if self._active_job_id is None:
                return None
            job: GroupingSyncJob | None = self._jobs.get(self._active_job_id)
            return job.to_dict() if job is not None else None

    def get_job(self, job_id: str) -> GroupingSyncJobSnapshot | None:
        """Return a thread-safe snapshot of a sync job by ID, or None if unknown."""
        with self._lock:
            job: GroupingSyncJob | None = self._jobs.get(job_id)
            return job.to_dict() if job is not None else None

    def clear(self) -> None:
        """Clear all tracked sync jobs (intended for test isolation)."""
        with self._lock:
            self._jobs.clear()
            self._active_job_id = None

    def start_sync_job(
        self, app: Flask, *, run_async: bool = True
    ) -> GroupingSyncJobSnapshot:
        """Start syncing Apple Music groupings in the background (or inline)."""
        with self._lock:
            if self._active_job_id is not None and self._active_job_id in self._jobs:
                return self._jobs[self._active_job_id].to_dict()

            job: GroupingSyncJob = GroupingSyncJob(job_id=uuid.uuid4().hex)
            self._jobs[job.job_id] = job
            self._active_job_id = job.job_id
            initial_snapshot: GroupingSyncJobSnapshot = job.to_dict()

        def _update_stage(
            stage_message: str, synced_count: int, total_groupings: int
        ) -> None:
            with self._lock:
                job.stage = stage_message
                job.synced_count = synced_count
                job.total_groupings = total_groupings

        def _run_worker() -> None:
            try:
                with app.app_context():
                    synced_count: int = sync_itunes_groupings(on_stage=_update_stage)
                    distinct_groupings: int = (
                        db.session.scalar(
                            select(
                                func.count(func.distinct(ItunesTrackGrouping.grouping))
                            )
                        )
                        or 0
                    )
                with self._lock:
                    job.synced_count = synced_count
                    job.total_groupings = distinct_groupings
                    noun: str = "track" if synced_count == 1 else "tracks"
                    job.stage = (
                        f"Synced {synced_count} {noun} across "
                        f"{distinct_groupings} groupings."
                    )
                    job.status = "completed"
            except Exception as error:
                with self._lock:
                    job.status = "failed"
                    job.stage = "Sync failed."
                    job.error_message = str(error)
            finally:
                with self._lock:
                    job.finished_at = time.monotonic()
                    if self._active_job_id == job.job_id:
                        self._active_job_id = None

        if run_async:
            worker_thread: threading.Thread = threading.Thread(
                target=_run_worker, daemon=True
            )
            worker_thread.start()
            return initial_snapshot

        _run_worker()
        with self._lock:
            return job.to_dict()


grouping_sync_manager: GroupingSyncJobManager = GroupingSyncJobManager()


def _filter_records_for_run(
    all_records: list[ItunesTrackGrouping], process_run: ProcessRun
) -> list[ItunesTrackGrouping]:
    """Return iTunes grouping rows that match tracks belonging to ``process_run``."""
    run_locations: set[str] = set()
    run_artist_titles: set[tuple[str, str]] = set()

    for run_track in process_run.tracks:
        normalized_path: str | None = _normalize_location(run_track.file_location)
        if normalized_path:
            run_locations.add(normalized_path)
        run_artist_titles.add(
            (run_track.artist.strip().lower(), run_track.title.strip().lower())
        )

    matched_records: list[ItunesTrackGrouping] = []
    for record in all_records:
        if record.file_location and record.file_location in run_locations:
            matched_records.append(record)
            continue
        artist_title_key: tuple[str, str] = (
            record.normalized_artist.strip().lower(),
            record.title.strip().lower(),
        )
        if artist_title_key in run_artist_titles:
            matched_records.append(record)
    return matched_records


def build_groupings_report(
    process_run: ProcessRun | None = None,
    *,
    grouping_filter: str = "",
) -> GroupingsReportData:
    """Build aggregated and per-track iTunes Groupings Report data."""
    all_records: list[ItunesTrackGrouping] = list(
        db.session.scalars(
            select(ItunesTrackGrouping).order_by(
                ItunesTrackGrouping.grouping.asc(),
                ItunesTrackGrouping.normalized_artist.asc(),
                ItunesTrackGrouping.album.asc(),
                ItunesTrackGrouping.title.asc(),
            )
        ).all()
    )
    last_synced_at: datetime | None = db.session.scalar(
        select(func.max(ItunesTrackGrouping.synced_at))
    )

    scoped_records: list[ItunesTrackGrouping] = (
        _filter_records_for_run(all_records, process_run)
        if process_run is not None
        else all_records
    )

    tracks_by_grouping: dict[str, list[ItunesTrackGrouping]] = defaultdict(list)
    distinct_artists: set[str] = set()
    for record in scoped_records:
        tracks_by_grouping[record.grouping].append(record)
        distinct_artists.add(record.normalized_artist)

    grouping_summaries: list[GroupingSummaryRow] = []
    for grouping_name, grouping_records in tracks_by_grouping.items():
        artist_counts: dict[str, int] = defaultdict(int)
        albums_in_grouping: set[str] = set()
        for record in grouping_records:
            artist_counts[record.normalized_artist] += 1
            if record.album:
                albums_in_grouping.add(record.album)

        top_artists: list[str] = [
            artist_name
            for artist_name, _count in sorted(
                artist_counts.items(),
                key=lambda item: (-item[1], item[0].lower()),
            )[:_TOP_ARTISTS_PREVIEW_LIMIT]
        ]
        grouping_summaries.append(
            {
                "grouping": grouping_name,
                "track_count": len(grouping_records),
                "artist_count": len(artist_counts),
                "album_count": len(albums_in_grouping),
                "artists": top_artists,
            }
        )

    grouping_summaries.sort(
        key=lambda row: (-row["track_count"], row["grouping"].lower())
    )

    cleaned_filter: str = grouping_filter.strip()
    display_records: list[ItunesTrackGrouping] = (
        [
            record
            for record in scoped_records
            if record.grouping.lower() == cleaned_filter.lower()
        ]
        if cleaned_filter
        else scoped_records
    )

    track_rows: list[GroupingTrackRow] = [
        {
            "grouping": record.grouping,
            "artist": record.normalized_artist,
            "album": record.album or "",
            "title": record.title,
            "file_location": record.file_location or "",
        }
        for record in display_records
    ]

    return {
        "run": process_run,
        "groupings": grouping_summaries,
        "tracks": track_rows,
        "total_groupings": len(grouping_summaries),
        "total_tracks": len(scoped_records),
        "total_artists": len(distinct_artists),
        "last_synced_at": last_synced_at,
    }
