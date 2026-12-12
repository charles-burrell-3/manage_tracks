"""Batch processor and background job runner for Task 02 track imports."""

from __future__ import annotations

import os
import threading
import time
import uuid
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from flask import Flask
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from manage_tracks.genres import export_genre_cache_to_json, sync_artist_genre_cache
from manage_tracks.metadata import Track as TrackData
from manage_tracks.metadata import extract_track_metadata, load_json_file_paths
from manage_tracks.models import ProcessRun, ProcessRunArtist, ProcessRunTrack, db
from manage_tracks.models import Track as TrackModel

DEFAULT_MAX_THREADS = 10
MAX_THREADS_ENV_VAR = "PROCESS_MAX_THREADS"


def get_max_threads(default: int = DEFAULT_MAX_THREADS) -> int:
    """Return configured thread count from ``PROCESS_MAX_THREADS`` (default 10)."""
    raw = os.environ.get(MAX_THREADS_ENV_VAR, "").strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
    except ValueError:
        return default
    return parsed if parsed >= 1 else default


@dataclass
class ProcessSummary:
    """Result summary for a Task 02 JSON track-processing run."""

    json_path: str
    total_files: int
    created_count: int = 0
    updated_count: int = 0
    skipped_count: int = 0
    errors: list[str] = field(default_factory=list)
    run_id: int | None = None

    @property
    def processed_count(self) -> int:
        """Total number of tracks successfully created or updated."""
        return self.created_count + self.updated_count


ProgressCallback = Callable[[int, int, str, ProcessSummary], None]


def _extract_safe(audio_path: Path) -> tuple[Path, TrackData | None, str | None]:
    """Extract metadata in a worker thread, returning ``(path, data, error)``."""
    try:
        return audio_path, extract_track_metadata(audio_path), None
    except ValueError as exc:
        return audio_path, None, str(exc)


def process_json_tracks(
    json_path: str | Path,
    on_progress: ProgressCallback | None = None,
    max_workers: int | None = None,
) -> ProcessSummary:
    """Read audio paths from ``json_path``, extract metadata in parallel, and save."""
    resolved_json = str(Path(str(json_path).strip()).expanduser().resolve())
    file_paths = load_json_file_paths(json_path)

    total = len(file_paths)
    summary = ProcessSummary(json_path=resolved_json, total_files=total)
    started_at = time.monotonic()
    artist_track_counts: dict[str, int] = defaultdict(int)
    artist_albums: dict[str, set[str]] = defaultdict(set)
    processed_records: list[tuple[TrackData, TrackModel]] = []

    if on_progress is not None:
        on_progress(0, total, "", summary)

    if total > 0:
        configured = max_workers if max_workers is not None else get_max_threads()
        worker_count = max(1, min(configured, total))

        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            futures = [executor.submit(_extract_safe, path) for path in file_paths]
            for index, future in enumerate(as_completed(futures), start=1):
                audio_path, track_data, error = future.result()
                current_name = audio_path.name
                if error is not None or track_data is None:
                    summary.skipped_count += 1
                    summary.errors.append(error or f"Failed to read {audio_path}")
                    if on_progress is not None:
                        on_progress(index, total, current_name, summary)
                    continue

                artist_track_counts[track_data.artist] += 1
                if track_data.album:
                    artist_albums[track_data.artist].add(track_data.album)

                existing = db.session.scalars(
                    select(TrackModel).where(
                        TrackModel.file_location == track_data.file_location
                    )
                ).first()

                if existing is not None:
                    existing.artist = track_data.artist
                    existing.album = track_data.album or None
                    existing.title = track_data.title
                    if track_data.genre:
                        existing.genre = track_data.genre
                    existing.track_number = track_data.track_number
                    existing.disc = track_data.disc
                    existing.extension = track_data.extension
                    existing.track_hash = track_data.track_hash
                    existing.bitrate = track_data.bitrate
                    existing.bitdepth = track_data.bitdepth
                    existing.samplerate = track_data.samplerate
                    existing.release_year = track_data.release_year
                    processed_records.append((track_data, existing))
                    summary.updated_count += 1
                else:
                    record = TrackModel(
                        artist=track_data.artist,
                        album=track_data.album or None,
                        title=track_data.title,
                        genre=track_data.genre,
                        track_number=track_data.track_number,
                        disc=track_data.disc,
                        extension=track_data.extension,
                        file_location=track_data.file_location,
                        track_hash=track_data.track_hash,
                        bitrate=track_data.bitrate,
                        bitdepth=track_data.bitdepth,
                        samplerate=track_data.samplerate,
                        release_year=track_data.release_year,
                    )
                    db.session.add(record)
                    processed_records.append((track_data, record))
                    summary.created_count += 1

                if on_progress is not None:
                    on_progress(index, total, current_name, summary)

    db.session.flush()

    elapsed = round(max(0.0, time.monotonic() - started_at), 2)
    run = ProcessRun(
        json_path=resolved_json,
        total_files=total,
        created_count=summary.created_count,
        updated_count=summary.updated_count,
        skipped_count=summary.skipped_count,
        elapsed_seconds=elapsed,
    )
    for artist in sorted(artist_track_counts):
        run.artists.append(
            ProcessRunArtist(
                artist=artist,
                track_count=artist_track_counts[artist],
                album_count=len(artist_albums.get(artist, set())),
            )
        )
    for track_data, record in processed_records:
        run.tracks.append(
            ProcessRunTrack(
                track_id=record.id,
                artist=track_data.artist,
                album=track_data.album or None,
                title=track_data.title,
                disc=track_data.disc,
                track_number=track_data.track_number,
                extension=track_data.extension,
                bitrate=track_data.bitrate,
                bitdepth=track_data.bitdepth,
                samplerate=track_data.samplerate,
                release_year=track_data.release_year,
                file_location=track_data.file_location,
                track_hash=track_data.track_hash,
            )
        )
    db.session.add(run)

    try:
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        raise ValueError(f"Database error while saving tracks: {exc}") from exc

    summary.run_id = run.id
    sync_artist_genre_cache()
    export_genre_cache_to_json()
    return summary


def latest_runs_by_json_path() -> dict[str, ProcessRun]:
    """Return the most recent saved ``ProcessRun`` keyed by resolved ``json_path``."""
    runs = db.session.scalars(
        select(ProcessRun).order_by(ProcessRun.created_at.desc(), ProcessRun.id.desc())
    ).all()
    latest: dict[str, ProcessRun] = {}
    for run in runs:
        latest.setdefault(run.json_path, run)
    return latest


@dataclass
class ProcessJob:
    """Tracks live progress of a background JSON track-processing job."""

    job_id: str
    json_path: str
    status: str = "running"
    total_files: int = 0
    processed_files: int = 0
    created_count: int = 0
    updated_count: int = 0
    skipped_count: int = 0
    current_file: str = ""
    errors: list[str] = field(default_factory=list)
    error_message: str | None = None
    run_id: int | None = None
    started_at: float = field(default_factory=time.monotonic)
    finished_at: float | None = None

    @property
    def elapsed_seconds(self) -> float:
        """Return elapsed processing time in seconds."""
        end = self.finished_at if self.finished_at is not None else time.monotonic()
        return round(max(0.0, end - self.started_at), 2)

    @property
    def percent(self) -> int:
        """Compute completion percentage (0-100)."""
        if self.status == "completed":
            return 100
        if self.total_files <= 0:
            return 0
        return min(100, int((self.processed_files / self.total_files) * 100))

    @property
    def processed_count(self) -> int:
        """Total tracks successfully created or updated."""
        return self.created_count + self.updated_count

    def to_dict(self) -> dict[str, Any]:
        """Serialize job progress for JSON API responses."""
        return {
            "job_id": self.job_id,
            "json_path": self.json_path,
            "status": self.status,
            "total_files": self.total_files,
            "processed_files": self.processed_files,
            "processed_count": self.processed_count,
            "created_count": self.created_count,
            "updated_count": self.updated_count,
            "skipped_count": self.skipped_count,
            "current_file": self.current_file,
            "percent": self.percent,
            "errors": list(self.errors),
            "error_message": self.error_message,
            "elapsed_seconds": self.elapsed_seconds,
            "run_id": self.run_id,
        }


class ProcessJobManager:
    """Thread-safe registry for background JSON track-processing jobs."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, ProcessJob] = {}
        self._active_by_path: dict[str, str] = {}

    def active_json_paths(self) -> set[str]:
        """Return resolved JSON paths that currently have a running job."""
        with self._lock:
            return set(self._active_by_path.keys())

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        """Return a thread-safe snapshot of a job by ID, or None if unknown."""
        with self._lock:
            job = self._jobs.get(job_id)
            return job.to_dict() if job is not None else None

    def clear(self) -> None:
        """Clear all tracked jobs (intended for test isolation)."""
        with self._lock:
            self._jobs.clear()
            self._active_by_path.clear()

    def start_job(
        self, app: Flask, json_path: str | Path, *, run_async: bool = True
    ) -> dict[str, Any]:
        """Start processing ``json_path`` in the background and return its snapshot."""
        file_paths = load_json_file_paths(json_path)
        resolved_json = str(Path(str(json_path).strip()).expanduser().resolve())

        with self._lock:
            existing_id = self._active_by_path.get(resolved_json)
            if existing_id is not None and existing_id in self._jobs:
                return self._jobs[existing_id].to_dict()

            job_id = uuid.uuid4().hex
            job = ProcessJob(
                job_id=job_id,
                json_path=resolved_json,
                total_files=len(file_paths),
            )
            self._jobs[job_id] = job
            self._active_by_path[resolved_json] = job_id
            snapshot = job.to_dict()

        def _on_progress(
            processed: int, total: int, current_file: str, summary: ProcessSummary
        ) -> None:
            with self._lock:
                job.processed_files = processed
                job.total_files = total
                job.current_file = current_file
                job.created_count = summary.created_count
                job.updated_count = summary.updated_count
                job.skipped_count = summary.skipped_count
                job.errors = list(summary.errors)

        def _worker() -> None:
            try:
                with app.app_context():
                    summary = process_json_tracks(
                        resolved_json, on_progress=_on_progress
                    )
                with self._lock:
                    job.processed_files = summary.total_files
                    job.total_files = summary.total_files
                    job.created_count = summary.created_count
                    job.updated_count = summary.updated_count
                    job.skipped_count = summary.skipped_count
                    job.errors = list(summary.errors)
                    job.run_id = summary.run_id
                    job.current_file = ""
                    job.status = "completed"
            except Exception as exc:
                with self._lock:
                    job.status = "failed"
                    job.error_message = str(exc)
            finally:
                with self._lock:
                    job.finished_at = time.monotonic()
                    if self._active_by_path.get(resolved_json) == job_id:
                        del self._active_by_path[resolved_json]

        if run_async:
            thread = threading.Thread(target=_worker, daemon=True)
            thread.start()
            return snapshot

        _worker()
        with self._lock:
            return job.to_dict()


job_manager = ProcessJobManager()
