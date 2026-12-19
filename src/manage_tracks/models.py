"""SQLAlchemy database instance and models."""

from __future__ import annotations

from datetime import UTC, datetime

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Base declarative class for SQLAlchemy models."""


db = SQLAlchemy(model_class=Base)


def _utcnow() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


class Track(db.Model):
    """Represents a musical or audio track managed by the application."""

    __tablename__ = "tracks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    artist: Mapped[str] = mapped_column(String(150), nullable=False)
    album: Mapped[str | None] = mapped_column(String(150), nullable=True)
    genre: Mapped[str | None] = mapped_column(String(80), nullable=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    track_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    disc: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    extension: Mapped[str | None] = mapped_column(String(16), nullable=True)
    file_location: Mapped[str | None] = mapped_column(
        String(1024), nullable=True, index=True
    )
    destination_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    track_hash: Mapped[str | None] = mapped_column(
        String(512), nullable=True, index=True
    )
    bitrate: Mapped[float | None] = mapped_column(Float, nullable=True)
    bitdepth: Mapped[int | None] = mapped_column(Integer, nullable=True)
    samplerate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    release_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_golden: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    @property
    def formatted_duration(self) -> str:
        """Return duration formatted as M:SS, or an em-dash if unset."""
        if self.duration_seconds is None:
            return "—"
        minutes, seconds = divmod(self.duration_seconds, 60)
        return f"{minutes}:{seconds:02d}"

    def __repr__(self) -> str:
        return f"<Track id={self.id!r} title={self.title!r} artist={self.artist!r}>"


class ScanRun(db.Model):
    """Records a completed recursive audio directory scan stored in the database."""

    __tablename__ = "scan_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(
        String(150), unique=True, nullable=False, index=True
    )
    source_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    output_path: Mapped[str | None] = mapped_column(
        String(1024), nullable=True, default=""
    )
    files_count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    files: Mapped[list[ScanRunFile]] = relationship(
        back_populates="scan_run",
        cascade="all, delete-orphan",
        order_by="ScanRunFile.filepath",
    )

    def __repr__(self) -> str:
        return (
            f"<ScanRun id={self.id!r} name={self.name!r} "
            f"source_path={self.source_path!r} files_count={self.files_count!r}>"
        )


class ScanRunFile(db.Model):
    """Stores an eligible audio file discovered during a ScanRun."""

    __tablename__ = "scan_run_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scan_run_id: Mapped[int] = mapped_column(
        ForeignKey("scan_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    filepath: Mapped[str] = mapped_column(String(1024), nullable=False)

    scan_run: Mapped[ScanRun] = relationship(back_populates="files")

    def __repr__(self) -> str:
        return (
            f"<ScanRunFile scan_run_id={self.scan_run_id!r} filename={self.filename!r}>"
        )


class ArtistGenre(db.Model):
    """Global artist-to-genre cache shared across all processed runs."""

    __tablename__ = "artist_genres"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    artist: Mapped[str] = mapped_column(
        String(150), unique=True, nullable=False, index=True
    )
    genre: Mapped[str] = mapped_column(String(80), nullable=False, default="unknown")
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    def __repr__(self) -> str:
        return (
            f"<ArtistGenre artist={self.artist!r} genre={self.genre!r} "
            f"source={self.source!r}>"
        )


class LookupGenreRule(db.Model):
    """User-provided genre names that should trigger best-effort genre lookup."""

    __tablename__ = "lookup_genre_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    genre_name: Mapped[str] = mapped_column(
        String(80), unique=True, nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    def __repr__(self) -> str:
        return f"<LookupGenreRule genre_name={self.genre_name!r}>"


class ProcessRun(db.Model):
    """Records a completed Task 02 track-processing run for reporting."""

    __tablename__ = "process_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scan_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("scan_runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    run_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    json_path: Mapped[str | None] = mapped_column(
        String(1024), nullable=True, default=""
    )
    total_files: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    elapsed_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    deduplicated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    copy_destination_root: Mapped[str | None] = mapped_column(
        String(1024), nullable=True
    )
    directories_created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    artists: Mapped[list[ProcessRunArtist]] = relationship(
        back_populates="process_run",
        cascade="all, delete-orphan",
        order_by="ProcessRunArtist.artist",
    )
    tracks: Mapped[list[ProcessRunTrack]] = relationship(
        back_populates="process_run",
        cascade="all, delete-orphan",
        order_by="ProcessRunTrack.track_hash",
    )

    @property
    def display_label(self) -> str:
        """Return the human-readable run name, falling back to path or run ID."""
        if self.run_name:
            return self.run_name
        if self.json_path:
            return self.json_path
        return f"Run #{self.id}"

    def __repr__(self) -> str:
        return (
            f"<ProcessRun id={self.id!r} run_name={self.run_name!r} "
            f"json_path={self.json_path!r}>"
        )


class ProcessRunTrack(db.Model):
    """Stores each track processed during a specific run for reports and dedup."""

    __tablename__ = "process_run_tracks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    process_run_id: Mapped[int] = mapped_column(
        ForeignKey("process_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    track_id: Mapped[int | None] = mapped_column(
        ForeignKey("tracks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    artist: Mapped[str] = mapped_column(String(150), nullable=False)
    album: Mapped[str | None] = mapped_column(String(150), nullable=True)
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    disc: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    track_number: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    extension: Mapped[str | None] = mapped_column(String(16), nullable=True)
    bitrate: Mapped[float | None] = mapped_column(Float, nullable=True)
    bitdepth: Mapped[int | None] = mapped_column(Integer, nullable=True)
    samplerate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    release_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    file_location: Mapped[str] = mapped_column(String(1024), nullable=False)
    destination_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    track_hash: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    is_golden: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    golden_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)

    process_run: Mapped[ProcessRun] = relationship(back_populates="tracks")

    def __repr__(self) -> str:
        return (
            f"<ProcessRunTrack run_id={self.process_run_id!r} "
            f"track_hash={self.track_hash!r}>"
        )


class ProcessRunArtist(db.Model):
    """Grouped artist summary for a specific processed run."""

    __tablename__ = "process_run_artists"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    process_run_id: Mapped[int] = mapped_column(
        ForeignKey("process_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    artist: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    track_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    album_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    process_run: Mapped[ProcessRun] = relationship(back_populates="artists")

    def __repr__(self) -> str:
        return (
            f"<ProcessRunArtist run_id={self.process_run_id!r} "
            f"artist={self.artist!r} tracks={self.track_count!r}>"
        )


class ItunesTrackGrouping(db.Model):
    """Stores an iTunes / Apple Music track grouping synced via AppleScript."""

    __tablename__ = "itunes_track_groupings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    grouping: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    artist: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    normalized_artist: Mapped[str] = mapped_column(
        String(150), nullable=False, index=True
    )
    album: Mapped[str | None] = mapped_column(String(150), nullable=True)
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    file_location: Mapped[str | None] = mapped_column(
        String(1024), nullable=True, index=True
    )
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    def __repr__(self) -> str:
        return (
            f"<ItunesTrackGrouping grouping={self.grouping!r} "
            f"artist={self.artist!r} title={self.title!r}>"
        )


class ItunesTrackFavorite(db.Model):
    """Stores an Apple Music track's favorite status (favorited, disliked, none)."""

    __tablename__ = "itunes_track_favorites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    favorite_status: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    artist: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    normalized_artist: Mapped[str] = mapped_column(
        String(150), nullable=False, index=True
    )
    album: Mapped[str | None] = mapped_column(String(150), nullable=True)
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    genre: Mapped[str | None] = mapped_column(String(80), nullable=True)
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    def __repr__(self) -> str:
        return (
            f"<ItunesTrackFavorite status={self.favorite_status!r} "
            f"artist={self.artist!r} title={self.title!r}>"
        )
