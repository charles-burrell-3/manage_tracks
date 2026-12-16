"""Batch processor and background job runner for Task 02 track imports."""

from __future__ import annotations

import os
import threading
import time
import uuid
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

from flask import Flask
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from manage_tracks.genres import export_genre_cache_to_json, sync_artist_genre_cache
from manage_tracks.metadata import Track as TrackMetadata
from manage_tracks.metadata import extract_track_metadata
from manage_tracks.models import (
    ProcessRun,
    ProcessRunArtist,
    ProcessRunTrack,
    ScanRun,
    db,
)
from manage_tracks.models import Track as TrackModel
from manage_tracks.types import ProcessJobSnapshot

DEFAULT_MAX_THREADS: int = 10
MAX_THREADS_ENV_VAR: str = "PROCESS_MAX_THREADS"


def get_max_threads(default: int = DEFAULT_MAX_THREADS) -> int:
    """Return configured thread count from ``PROCESS_MAX_THREADS`` (default 10)."""
    raw_thread_count: str = os.environ.get(MAX_THREADS_ENV_VAR, "").strip()
    if not raw_thread_count:
        return default
    try:
        parsed_count: int = int(raw_thread_count)
    except ValueError:
        return default
    return parsed_count if parsed_count >= 1 else default


@dataclass
class ProcessSummary:
    """Result summary for a database-backed track-processing run."""

    total_files: int
    run_name: str = ""
    scan_run_id: int | None = None
    created_count: int = 0
    updated_count: int = 0
    skipped_count: int = 0
    errors: list[str] = field(default_factory=list)
    run_id: int | None = None

    @property
    def processed_count(self) -> int:
        """Total number of tracks successfully created or updated."""
        return self.created_count + self.updated_count

    @property
    def display_label(self) -> str:
        """Return run name when available, otherwise a fallback scan label."""
        if self.run_name:
            return self.run_name
        if self.scan_run_id is not None:
            return f"Scan #{self.scan_run_id}"
        return "Processed Run"


ProgressCallback = Callable[[int, int, str, ProcessSummary], None]
ExtractionResult = tuple[Path, TrackMetadata | None, str | None]


def _extract_track_safely(audio_path: Path) -> ExtractionResult:
    """Extract metadata in a worker thread, returning ``(path, metadata, error)``."""
    try:
        return audio_path, extract_track_metadata(audio_path), None
    except ValueError as error:
        return audio_path, None, str(error)


def _upsert_track_record(track_metadata: TrackMetadata) -> tuple[TrackModel, bool]:
    """Insert or update a ``Track`` record, returning ``(record, created)``."""
    existing_record: TrackModel | None = db.session.scalars(
        select(TrackModel).where(
            TrackModel.file_location == track_metadata.file_location
        )
    ).first()

    if existing_record is not None:
        existing_record.artist = track_metadata.artist
        existing_record.album = track_metadata.album or None
        existing_record.title = track_metadata.title
        if track_metadata.genre:
            existing_record.genre = track_metadata.genre
        existing_record.track_number = track_metadata.track_number
        existing_record.disc = track_metadata.disc
        existing_record.extension = track_metadata.extension
        existing_record.track_hash = track_metadata.track_hash
        existing_record.bitrate = track_metadata.bitrate
        existing_record.bitdepth = track_metadata.bitdepth
        existing_record.samplerate = track_metadata.samplerate
        existing_record.release_year = track_metadata.release_year
        return existing_record, False

    new_record: TrackModel = TrackModel(
        artist=track_metadata.artist,
        album=track_metadata.album or None,
        title=track_metadata.title,
        genre=track_metadata.genre,
        track_number=track_metadata.track_number,
        disc=track_metadata.disc,
        extension=track_metadata.extension,
        file_location=track_metadata.file_location,
        track_hash=track_metadata.track_hash,
        bitrate=track_metadata.bitrate,
        bitdepth=track_metadata.bitdepth,
        samplerate=track_metadata.samplerate,
        release_year=track_metadata.release_year,
    )
    db.session.add(new_record)
    return new_record, True


def _build_process_run_record(
    *,
    scan_run_id: int | None,
    run_name: str | None,
    summary: ProcessSummary,
    elapsed_seconds: float,
    artist_track_counts: dict[str, int],
    artist_albums: dict[str, set[str]],
    processed_records: list[tuple[TrackMetadata, TrackModel]],
) -> ProcessRun:
    """Create a ``ProcessRun`` populated with its grouped artists and tracks."""
    process_run: ProcessRun = ProcessRun(
        scan_run_id=scan_run_id,
        run_name=run_name,
        json_path="",
        total_files=summary.total_files,
        created_count=summary.created_count,
        updated_count=summary.updated_count,
        skipped_count=summary.skipped_count,
        elapsed_seconds=elapsed_seconds,
    )
    for artist_name in sorted(artist_track_counts):
        process_run.artists.append(
            ProcessRunArtist(
                artist=artist_name,
                track_count=artist_track_counts[artist_name],
                album_count=len(artist_albums.get(artist_name, set())),
            )
        )
    for track_metadata, track_record in processed_records:
        process_run.tracks.append(
            ProcessRunTrack(
                track_id=track_record.id,
                artist=track_metadata.artist,
                album=track_metadata.album or None,
                title=track_metadata.title,
                disc=track_metadata.disc,
                track_number=track_metadata.track_number,
                extension=track_metadata.extension,
                bitrate=track_metadata.bitrate,
                bitdepth=track_metadata.bitdepth,
                samplerate=track_metadata.samplerate,
                release_year=track_metadata.release_year,
                file_location=track_metadata.file_location,
                track_hash=track_metadata.track_hash,
            )
        )
    return process_run


def _process_audio_paths(
    audio_file_paths: list[Path],
    *,
    scan_run_id: int | None = None,
    run_name: str | None = None,
    on_progress: ProgressCallback | None = None,
    max_workers: int | None = None,
) -> ProcessSummary:
    """Extract metadata in parallel for ``audio_file_paths`` and persist to DB."""
    total_files: int = len(audio_file_paths)
    summary: ProcessSummary = ProcessSummary(
        run_name=run_name or "",
        scan_run_id=scan_run_id,
        total_files=total_files,
    )
    started_at: float = time.monotonic()
    artist_track_counts: dict[str, int] = defaultdict(int)
    artist_albums: dict[str, set[str]] = defaultdict(set)
    processed_records: list[tuple[TrackMetadata, TrackModel]] = []

    if on_progress is not None:
        on_progress(0, total_files, "", summary)

    if total_files > 0:
        configured_workers: int = (
            max_workers if max_workers is not None else get_max_threads()
        )
        worker_count: int = max(1, min(configured_workers, total_files))

        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            futures: list[Future[ExtractionResult]] = [
                executor.submit(_extract_track_safely, audio_path)
                for audio_path in audio_file_paths
            ]
            for completed_index, future in enumerate(as_completed(futures), start=1):
                audio_path: Path
                track_metadata: TrackMetadata | None
                error_message: str | None
                audio_path, track_metadata, error_message = future.result()
                current_filename: str = audio_path.name

                if error_message is not None or track_metadata is None:
                    summary.skipped_count += 1
                    summary.errors.append(
                        error_message or f"Failed to read {audio_path}"
                    )
                    if on_progress is not None:
                        on_progress(
                            completed_index, total_files, current_filename, summary
                        )
                    continue

                artist_track_counts[track_metadata.artist] += 1
                if track_metadata.album:
                    artist_albums[track_metadata.artist].add(track_metadata.album)

                track_record: TrackModel
                was_created: bool
                track_record, was_created = _upsert_track_record(track_metadata)
                processed_records.append((track_metadata, track_record))
                if was_created:
                    summary.created_count += 1
                else:
                    summary.updated_count += 1

                if on_progress is not None:
                    on_progress(completed_index, total_files, current_filename, summary)

    db.session.flush()

    elapsed_seconds: float = round(max(0.0, time.monotonic() - started_at), 2)
    process_run: ProcessRun = _build_process_run_record(
        scan_run_id=scan_run_id,
        run_name=run_name,
        summary=summary,
        elapsed_seconds=elapsed_seconds,
        artist_track_counts=artist_track_counts,
        artist_albums=artist_albums,
        processed_records=processed_records,
    )
    db.session.add(process_run)

    try:
        db.session.commit()
    except SQLAlchemyError as error:
        db.session.rollback()
        raise ValueError(f"Database error while saving tracks: {error}") from error

    summary.run_id = process_run.id
    sync_artist_genre_cache()
    export_genre_cache_to_json()
    return summary


def process_scan_run(
    scan_run: ScanRun,
    on_progress: ProgressCallback | None = None,
    max_workers: int | None = None,
) -> ProcessSummary:
    """Process all audio files recorded under ``scan_run`` in the database."""
    audio_file_paths: list[Path] = [
        Path(file_record.filepath) for file_record in scan_run.files
    ]
    return _process_audio_paths(
        audio_file_paths,
        scan_run_id=scan_run.id,
        run_name=scan_run.name,
        on_progress=on_progress,
        max_workers=max_workers,
    )


def latest_runs_by_scan_id() -> dict[int, ProcessRun]:
    """Return the most recent saved ``ProcessRun`` keyed by ``scan_run_id``."""
    saved_runs: list[ProcessRun] = list(
        db.session.scalars(
            select(ProcessRun)
            .where(ProcessRun.scan_run_id.is_not(None))
            .order_by(ProcessRun.created_at.desc(), ProcessRun.id.desc())
        ).all()
    )
    latest_by_scan: dict[int, ProcessRun] = {}
    for process_run in saved_runs:
        if process_run.scan_run_id is not None:
            latest_by_scan.setdefault(process_run.scan_run_id, process_run)
    return latest_by_scan


@dataclass
class ProcessJob:
    """Tracks live progress of a background track-processing job."""

    job_id: str
    scan_id: int | None = None
    run_name: str = ""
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
        end_timestamp: float = (
            self.finished_at if self.finished_at is not None else time.monotonic()
        )
        return round(max(0.0, end_timestamp - self.started_at), 2)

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

    def to_dict(self) -> ProcessJobSnapshot:
        """Serialize job progress for JSON API responses."""
        return {
            "job_id": self.job_id,
            "scan_id": self.scan_id,
            "run_name": self.run_name,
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
    """Thread-safe registry for background track-processing jobs."""

    def __init__(self) -> None:
        self._lock: threading.Lock = threading.Lock()
        self._jobs: dict[str, ProcessJob] = {}
        self._active_by_key: dict[str, str] = {}

    def active_scan_ids(self) -> set[int]:
        """Return scan run IDs that currently have a running processing job."""
        with self._lock:
            return {
                int(key.removeprefix("scan:"))
                for key in self._active_by_key
                if key.startswith("scan:")
            }

    def get_job(self, job_id: str) -> ProcessJobSnapshot | None:
        """Return a thread-safe snapshot of a job by ID, or None if unknown."""
        with self._lock:
            job: ProcessJob | None = self._jobs.get(job_id)
            return job.to_dict() if job is not None else None

    def clear(self) -> None:
        """Clear all tracked jobs (intended for test isolation)."""
        with self._lock:
            self._jobs.clear()
            self._active_by_key.clear()

    def _launch_job(
        self,
        *,
        app: Flask,
        dedup_key: str,
        job: ProcessJob,
        runner: Callable[[ProgressCallback], ProcessSummary],
        run_async: bool,
    ) -> ProcessJobSnapshot:
        """Register and execute a processing job synchronously or in a thread."""
        with self._lock:
            existing_job_id: str | None = self._active_by_key.get(dedup_key)
            if existing_job_id is not None and existing_job_id in self._jobs:
                return self._jobs[existing_job_id].to_dict()

            self._jobs[job.job_id] = job
            self._active_by_key[dedup_key] = job.job_id
            initial_snapshot: ProcessJobSnapshot = job.to_dict()

        def _update_progress(
            processed_files: int,
            total_files: int,
            current_filename: str,
            summary: ProcessSummary,
        ) -> None:
            with self._lock:
                job.processed_files = processed_files
                job.total_files = total_files
                job.current_file = current_filename
                job.created_count = summary.created_count
                job.updated_count = summary.updated_count
                job.skipped_count = summary.skipped_count
                job.errors = list(summary.errors)

        def _run_worker() -> None:
            try:
                with app.app_context():
                    summary: ProcessSummary = runner(_update_progress)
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
            except Exception as error:
                with self._lock:
                    job.status = "failed"
                    job.error_message = str(error)
            finally:
                with self._lock:
                    job.finished_at = time.monotonic()
                    if self._active_by_key.get(dedup_key) == job.job_id:
                        del self._active_by_key[dedup_key]

        if run_async:
            worker_thread: threading.Thread = threading.Thread(
                target=_run_worker, daemon=True
            )
            worker_thread.start()
            return initial_snapshot

        _run_worker()
        with self._lock:
            return job.to_dict()

    def start_scan_job(
        self, app: Flask, scan_run_id: int, *, run_async: bool = True
    ) -> ProcessJobSnapshot:
        """Start processing a DB-backed ``ScanRun`` and return its progress snapshot."""
        scan_record: ScanRun | None = db.session.get(ScanRun, scan_run_id)
        if scan_record is None:
            raise ValueError("Selected scan run was not found.")

        job: ProcessJob = ProcessJob(
            job_id=uuid.uuid4().hex,
            scan_id=scan_record.id,
            run_name=scan_record.name,
            total_files=len(scan_record.files),
        )

        def _runner(on_progress: ProgressCallback) -> ProcessSummary:
            loaded_scan: ScanRun | None = db.session.get(ScanRun, scan_run_id)
            if loaded_scan is None:
                raise ValueError("Selected scan run was not found.")
            return process_scan_run(loaded_scan, on_progress=on_progress)

        return self._launch_job(
            app=app,
            dedup_key=f"scan:{scan_run_id}",
            job=job,
            runner=_runner,
            run_async=run_async,
        )


job_manager: ProcessJobManager = ProcessJobManager()
