"""Unit tests for SQLAlchemy models."""

from __future__ import annotations

from flask import Flask

from manage_tracks.models import Track, db


def test_track_model_defaults_and_formatting(app: Flask) -> None:
    """Track formats duration cleanly and produces a readable repr."""
    with app.app_context():
        track = Track(title="Midnight City", artist="M83", duration_seconds=243)
        db.session.add(track)
        db.session.commit()

        assert track.id is not None
        assert track.formatted_duration == "4:03"
        assert "Midnight City" in repr(track)
        assert "M83" in repr(track)


def test_track_formatted_duration_none(app: Flask) -> None:
    """Track without duration returns an em-dash."""
    with app.app_context():
        track = Track(title="Untitled", artist="Unknown")
        assert track.formatted_duration == "—"
