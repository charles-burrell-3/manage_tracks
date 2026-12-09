"""SQLAlchemy database instance and models."""

from __future__ import annotations

from datetime import UTC, datetime

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import DateTime, Float, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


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
    track_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    bitrate: Mapped[float | None] = mapped_column(Float, nullable=True)
    bitdepth: Mapped[int | None] = mapped_column(Integer, nullable=True)
    samplerate: Mapped[int | None] = mapped_column(Integer, nullable=True)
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
    """Records a completed recursive audio directory scan and JSON export."""

    __tablename__ = "scan_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    output_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    files_count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    def __repr__(self) -> str:
        return (
            f"<ScanRun id={self.id!r} source_path={self.source_path!r} "
            f"files_count={self.files_count!r}>"
        )
