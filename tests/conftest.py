"""Pytest fixtures for Manage Tracks."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from flask import Flask
from flask.testing import FlaskClient

from manage_tracks import create_app
from manage_tracks.models import db
from manage_tracks.processor import job_manager


@pytest.fixture()
def app(tmp_path: Path) -> Generator[Flask]:
    """Create a Flask app configured with an isolated in-memory SQLite database."""
    test_app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SECRET_KEY": "test-secret-key",
            "GENRE_CACHE_FILE": str(tmp_path / "genre_cache.json"),
        }
    )

    with test_app.app_context():
        db.create_all()
        yield test_app
        job_manager.clear()
        db.session.remove()
        db.drop_all()
        db.engine.dispose()


@pytest.fixture()
def client(app: Flask) -> FlaskClient:
    """Return a Flask test client bound to the test app."""
    return app.test_client()
