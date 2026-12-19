"""Apple Music favorite-status JXA integration, sync job, and report builder."""

from __future__ import annotations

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

from flask import Flask
from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError

from manage_tracks.models import ItunesTrackFavorite, db
from manage_tracks.normalization import normalize_artist
from manage_tracks.types import (
    FavoritesReportData,
    FavoriteStatusOverviewRow,
    FavoriteSyncJobSnapshot,
    FavoriteTrackRow,
    ItunesFavoriteEntry,
)

STATUS_FAVORITED: str = "favorited"
STATUS_DISLIKED: str = "disliked"
STATUS_UNMARKED: str = "none"

STATUS_ORDER: tuple[str, ...] = (
    STATUS_FAVORITED,
    STATUS_DISLIKED,
    STATUS_UNMARKED,
)
STATUS_LABELS: dict[str, str] = {
    STATUS_FAVORITED: "Favorited",
    STATUS_DISLIKED: "Disliked",
    STATUS_UNMARKED: "Unmarked",
}

DEFAULT_MUSIC_APP_NAME: str = "Music"
DEFAULT_FAVORITES_TIMEOUT_SECONDS: int = 120
FAVORITES_TIMEOUT_ENV_VAR: str = "MUSIC_FAVORITES_TIMEOUT"
_TOP_ARTISTS_PREVIEW_LIMIT: int = 5

FavoriteStageCallback = Callable[[str, int, int, int, int], None]


def get_favorites_timeout(
    default: int = DEFAULT_FAVORITES_TIMEOUT_SECONDS,
) -> int:
    """Return configured JXA timeout seconds from environment (default 120)."""
    raw_timeout: str = os.environ.get(FAVORITES_TIMEOUT_ENV_VAR, "").strip()
    if not raw_timeout:
        return default
    try:
        parsed_timeout: int = int(raw_timeout)
    except ValueError:
        return default
    return parsed_timeout if parsed_timeout >= 1 else default


def _build_favorites_jxa_script(app_name: str) -> str:
    """Return bulk JXA script fetching favorite/disliked statuses as JSON."""
    escaped_app: str = app_name.replace("\\", "\\\\").replace('"', '\\"')
    return f"""
const Music = Application("{escaped_app}");
const lib = Music.libraryPlaylists[0];
const tracks = lib.tracks;
const total = tracks.length;
if (total === 0) {{
    "[]";
}} else {{
    const names = tracks.name();
    const artists = tracks.artist();
    const albums = tracks.album();
    const genres = tracks.genre();
    const favs = tracks.favorited();
    const diss = tracks.disliked();
    const rows = new Array(total);
    for (let i = 0; i < total; i++) {{
        rows[i] = {{
            title: names[i] || "",
            artist: artists[i] || "",
            album: albums[i] || "",
            genre: genres[i] || "",
            favorited: Boolean(favs[i]),
            disliked: Boolean(diss[i])
        }};
    }}
    JSON.stringify(rows);
}}
""".strip()


def _classify_favorite_status(*, is_favorited: bool, is_disliked: bool) -> str:
    """Map Apple Music booleans to a canonical favorite status string."""
    if is_favorited:
        return STATUS_FAVORITED
    if is_disliked:
        return STATUS_DISLIKED
    return STATUS_UNMARKED


def parse_itunes_favorites_json(raw_output: str) -> list[ItunesFavoriteEntry]:
    """Parse JSON emitted by the JXA favorites script into typed entries."""
    cleaned_output: str = raw_output.strip()
    if not cleaned_output:
        return []

    parsed_payload: object
    try:
        parsed_payload = json.loads(cleaned_output)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Unable to parse Apple Music favorites output: {error}"
        ) from error

    if not isinstance(parsed_payload, list):
        raise ValueError("Unexpected Apple Music favorites output format.")

    entries: list[ItunesFavoriteEntry] = []
    for item in parsed_payload:
        if not isinstance(item, dict):
            continue
        raw_artist: str = str(item.get("artist") or "").strip() or "Unknown Artist"
        normalized_artist_name: str = normalize_artist(raw_artist)
        album_value: str | None = str(item.get("album") or "").strip() or None
        title_value: str = str(item.get("title") or "").strip() or "Untitled"
        genre_value: str | None = str(item.get("genre") or "").strip() or None
        status_value: str = _classify_favorite_status(
            is_favorited=bool(item.get("favorited", False)),
            is_disliked=bool(item.get("disliked", False)),
        )
        entries.append(
            {
                "favorite_status": status_value,
                "artist": raw_artist,
                "normalized_artist": normalized_artist_name,
                "album": album_value,
                "title": title_value,
                "genre": genre_value,
            }
        )
    return entries


def fetch_itunes_favorites(
    *,
    app_name: str = DEFAULT_MUSIC_APP_NAME,
    timeout_seconds: int | None = None,
) -> list[ItunesFavoriteEntry]:
    """Query Apple Music via bulk JXA for all tracks and their favorite statuses."""
    effective_timeout: int = (
        timeout_seconds if timeout_seconds is not None else get_favorites_timeout()
    )
    jxa_script: str = _build_favorites_jxa_script(app_name)
    completed: subprocess.CompletedProcess[str]
    try:
        completed = subprocess.run(
            ["osascript", "-l", "JavaScript", "-e", jxa_script],
            capture_output=True,
            text=True,
            timeout=effective_timeout,
            check=False,
        )
    except FileNotFoundError as error:
        raise ValueError(
            "osascript is not available on this system to query Apple Music."
        ) from error
    except subprocess.TimeoutExpired as error:
        raise ValueError(
            f"Timed out after {effective_timeout}s waiting for {app_name} to respond."
        ) from error
    except OSError as error:
        raise ValueError(f"Unable to run osascript: {error}") from error

    if completed.returncode != 0:
        stderr_message: str = completed.stderr.strip() or (
            f"osascript exited with status {completed.returncode}."
        )
        raise ValueError(f"Apple Music favorites query failed: {stderr_message}")

    return parse_itunes_favorites_json(completed.stdout)


def sync_itunes_favorites(
    *,
    app_name: str = DEFAULT_MUSIC_APP_NAME,
    timeout_seconds: int | None = None,
    on_stage: FavoriteStageCallback | None = None,
) -> int:
    """Fetch favorite statuses from Apple Music and replace the persisted snapshot."""
    if on_stage is not None:
        on_stage("Reading favorite statuses from Apple Music…", 0, 0, 0, 0)

    fetched_entries: list[ItunesFavoriteEntry] = fetch_itunes_favorites(
        app_name=app_name,
        timeout_seconds=timeout_seconds,
    )
    favorited_count: int = sum(
        1 for entry in fetched_entries if entry["favorite_status"] == STATUS_FAVORITED
    )
    disliked_count: int = sum(
        1 for entry in fetched_entries if entry["favorite_status"] == STATUS_DISLIKED
    )
    unmarked_count: int = len(fetched_entries) - favorited_count - disliked_count

    if on_stage is not None:
        on_stage(
            f"Saving {len(fetched_entries)} songs to database…",
            len(fetched_entries),
            favorited_count,
            disliked_count,
            unmarked_count,
        )

    sync_timestamp: datetime = datetime.now(UTC)
    try:
        db.session.execute(delete(ItunesTrackFavorite))
        for entry in fetched_entries:
            db.session.add(
                ItunesTrackFavorite(
                    favorite_status=entry["favorite_status"],
                    artist=entry["artist"],
                    normalized_artist=entry["normalized_artist"],
                    album=entry["album"],
                    title=entry["title"],
                    genre=entry["genre"],
                    synced_at=sync_timestamp,
                )
            )
        db.session.commit()
    except SQLAlchemyError as error:
        db.session.rollback()
        raise ValueError(
            f"Database error while saving Apple Music favorites: {error}"
        ) from error

    return len(fetched_entries)


@dataclass
class FavoriteSyncJob:
    """Tracks live progress of a background Apple Music favorites sync."""

    job_id: str
    status: str = "running"
    stage: str = "Reading favorite statuses from Apple Music…"
    synced_count: int = 0
    favorited_count: int = 0
    disliked_count: int = 0
    unmarked_count: int = 0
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

    def to_dict(self) -> FavoriteSyncJobSnapshot:
        """Serialize job progress for JSON API responses."""
        return {
            "job_id": self.job_id,
            "status": self.status,
            "stage": self.stage,
            "synced_count": self.synced_count,
            "favorited_count": self.favorited_count,
            "disliked_count": self.disliked_count,
            "unmarked_count": self.unmarked_count,
            "elapsed_seconds": self.elapsed_seconds,
            "error_message": self.error_message,
        }


class FavoriteSyncJobManager:
    """Thread-safe registry ensuring only one Apple Music favorites sync runs."""

    def __init__(self) -> None:
        self._lock: threading.Lock = threading.Lock()
        self._jobs: dict[str, FavoriteSyncJob] = {}
        self._active_job_id: str | None = None

    def active_job(self) -> FavoriteSyncJobSnapshot | None:
        """Return a snapshot of the currently running favorites sync, or None."""
        with self._lock:
            if self._active_job_id is None:
                return None
            job: FavoriteSyncJob | None = self._jobs.get(self._active_job_id)
            return job.to_dict() if job is not None else None

    def get_job(self, job_id: str) -> FavoriteSyncJobSnapshot | None:
        """Return a thread-safe snapshot of a favorites sync job by ID."""
        with self._lock:
            job: FavoriteSyncJob | None = self._jobs.get(job_id)
            return job.to_dict() if job is not None else None

    def clear(self) -> None:
        """Clear all tracked favorites sync jobs (intended for test isolation)."""
        with self._lock:
            self._jobs.clear()
            self._active_job_id = None

    def start_sync_job(
        self, app: Flask, *, run_async: bool = True
    ) -> FavoriteSyncJobSnapshot:
        """Start syncing Apple Music favorite statuses in the background (or inline)."""
        with self._lock:
            if self._active_job_id is not None and self._active_job_id in self._jobs:
                return self._jobs[self._active_job_id].to_dict()

            job: FavoriteSyncJob = FavoriteSyncJob(job_id=uuid.uuid4().hex)
            self._jobs[job.job_id] = job
            self._active_job_id = job.job_id
            initial_snapshot: FavoriteSyncJobSnapshot = job.to_dict()

        def _update_stage(
            stage_message: str,
            synced_count: int,
            favorited_count: int,
            disliked_count: int,
            unmarked_count: int,
        ) -> None:
            with self._lock:
                job.stage = stage_message
                job.synced_count = synced_count
                job.favorited_count = favorited_count
                job.disliked_count = disliked_count
                job.unmarked_count = unmarked_count

        def _run_worker() -> None:
            try:
                with app.app_context():
                    synced_count: int = sync_itunes_favorites(on_stage=_update_stage)
                with self._lock:
                    job.synced_count = synced_count
                    noun: str = "song" if synced_count == 1 else "songs"
                    job.stage = (
                        f"Synced {synced_count} {noun} "
                        f"({job.favorited_count} favorited, "
                        f"{job.disliked_count} disliked, "
                        f"{job.unmarked_count} unmarked)."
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


favorite_sync_manager: FavoriteSyncJobManager = FavoriteSyncJobManager()


def build_favorites_report(*, status_filter: str = "all") -> FavoritesReportData:
    """Build overview and filtered song listings for Apple Music favorite statuses."""
    all_records: list[ItunesTrackFavorite] = list(
        db.session.scalars(
            select(ItunesTrackFavorite).order_by(
                ItunesTrackFavorite.normalized_artist.asc(),
                ItunesTrackFavorite.album.asc(),
                ItunesTrackFavorite.title.asc(),
            )
        ).all()
    )
    last_synced_at: datetime | None = db.session.scalar(
        select(func.max(ItunesTrackFavorite.synced_at))
    )

    records_by_status: dict[str, list[ItunesTrackFavorite]] = {
        status_code: [] for status_code in STATUS_ORDER
    }
    distinct_artists: set[str] = set()
    for record in all_records:
        bucket_key: str = (
            record.favorite_status
            if record.favorite_status in records_by_status
            else STATUS_UNMARKED
        )
        records_by_status[bucket_key].append(record)
        distinct_artists.add(record.normalized_artist)

    total_tracks: int = len(all_records)
    overview_rows: list[FavoriteStatusOverviewRow] = []
    for status_code in STATUS_ORDER:
        bucket_records: list[ItunesTrackFavorite] = records_by_status[status_code]
        artist_counts: dict[str, int] = defaultdict(int)
        albums_in_bucket: set[str] = set()
        for record in bucket_records:
            artist_counts[record.normalized_artist] += 1
            if record.album:
                albums_in_bucket.add(record.album)

        top_artists: list[str] = [
            artist_name
            for artist_name, _count in sorted(
                artist_counts.items(),
                key=lambda item: (-item[1], item[0].lower()),
            )[:_TOP_ARTISTS_PREVIEW_LIMIT]
        ]
        percentage: float = (
            round((len(bucket_records) / total_tracks) * 100.0, 1)
            if total_tracks > 0
            else 0.0
        )
        overview_rows.append(
            {
                "status": status_code,
                "label": STATUS_LABELS[status_code],
                "track_count": len(bucket_records),
                "percentage": percentage,
                "artist_count": len(artist_counts),
                "album_count": len(albums_in_bucket),
                "top_artists": top_artists,
            }
        )

    cleaned_filter: str = status_filter.strip().lower()
    if cleaned_filter not in STATUS_LABELS:
        cleaned_filter = "all"

    display_records: list[ItunesTrackFavorite] = (
        records_by_status[cleaned_filter]
        if cleaned_filter in records_by_status
        else all_records
    )

    track_rows: list[FavoriteTrackRow] = [
        {
            "favorite_status": record.favorite_status,
            "status_label": STATUS_LABELS.get(record.favorite_status, "Unmarked"),
            "artist": record.normalized_artist,
            "album": record.album or "",
            "title": record.title,
            "genre": record.genre or "",
        }
        for record in display_records
    ]

    return {
        "overview": overview_rows,
        "tracks": track_rows,
        "total_tracks": total_tracks,
        "favorited_count": len(records_by_status[STATUS_FAVORITED]),
        "disliked_count": len(records_by_status[STATUS_DISLIKED]),
        "unmarked_count": len(records_by_status[STATUS_UNMARKED]),
        "total_artists": len(distinct_artists),
        "status_filter": cleaned_filter,
        "last_synced_at": last_synced_at,
    }
