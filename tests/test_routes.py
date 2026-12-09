"""Unit tests for Track CRUD routes and templates."""

from __future__ import annotations

from flask import Flask
from flask.testing import FlaskClient
from pytest import MonkeyPatch
from sqlalchemy.exc import SQLAlchemyError

from manage_tracks.models import Track, db


def _seed_track(
    app: Flask,
    title: str = "Time",
    artist: str = "Hans Zimmer",
    album: str | None = "Inception",
    genre: str | None = "Score",
    duration_seconds: int | None = 275,
    notes: str | None = "Crescendo finale",
) -> int:
    """Insert a Track into the test database and return its ID."""
    with app.app_context():
        track = Track(
            title=title,
            artist=artist,
            album=album,
            genre=genre,
            duration_seconds=duration_seconds,
            notes=notes,
        )
        db.session.add(track)
        db.session.commit()
        return track.id


def test_list_tracks_empty_and_layout_basics(client: FlaskClient) -> None:
    """Empty tracks page renders Bootstrap layout, viewport meta, and theme toggle."""
    response = client.get("/tracks")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "No tracks yet" in body
    assert 'name="viewport"' in body
    assert 'id="theme-toggle"' in body
    assert "data-bs-theme" in body


def test_list_tracks_and_search(app: Flask, client: FlaskClient) -> None:
    """Index lists seeded tracks and filters by search query."""
    _seed_track(app, title="Midnight City", artist="M83", genre="Synthpop")
    _seed_track(app, title="Time", artist="Hans Zimmer", genre="Score")

    response = client.get("/tracks")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Midnight City" in body
    assert "Hans Zimmer" in body

    filtered = client.get("/tracks?q=Synthpop")
    assert filtered.status_code == 200
    filtered_body = filtered.get_data(as_text=True)
    assert "Midnight City" in filtered_body
    assert "Hans Zimmer" not in filtered_body

    no_match = client.get("/tracks?q=nonexistent-genre")
    assert no_match.status_code == 200
    assert "No matching tracks" in no_match.get_data(as_text=True)


def test_create_track_success(app: Flask, client: FlaskClient) -> None:
    """GET renders the form and POST creates a track in SQLAlchemy."""
    get_resp = client.get("/tracks/new")
    assert get_resp.status_code == 200
    assert "Add Track" in get_resp.get_data(as_text=True)

    post_resp = client.post(
        "/tracks/new",
        data={
            "title": "Breathe",
            "artist": "Pink Floyd",
            "album": "The Dark Side of the Moon",
            "genre": "Progressive Rock",
            "duration_seconds": "169",
            "file_location": "/music/pink_floyd/breathe.mp3",
            "notes": "Classic opener",
        },
        follow_redirects=True,
    )
    assert post_resp.status_code == 200
    body = post_resp.get_data(as_text=True)
    assert "Breathe" in body
    assert "created successfully" in body

    with app.app_context():
        track = db.session.query(Track).filter_by(title="Breathe").one()
        assert track.artist == "Pink Floyd"
        assert track.duration_seconds == 169
        assert track.file_location == "/music/pink_floyd/breathe.mp3"


def test_create_track_validation_errors(client: FlaskClient) -> None:
    """Missing required fields or invalid duration returns 400 with feedback."""
    resp_missing = client.post("/tracks/new", data={"title": "", "artist": ""})
    assert resp_missing.status_code == 400
    body = resp_missing.get_data(as_text=True)
    assert "Title is required." in body
    assert "Artist is required." in body

    resp_negative = client.post(
        "/tracks/new",
        data={"title": "Test", "artist": "Artist", "duration_seconds": "-5"},
    )
    assert resp_negative.status_code == 400
    assert "non-negative integer" in resp_negative.get_data(as_text=True)

    resp_non_numeric = client.post(
        "/tracks/new",
        data={"title": "Test", "artist": "Artist", "duration_seconds": "abc"},
    )
    assert resp_non_numeric.status_code == 400
    assert "whole number of seconds" in resp_non_numeric.get_data(as_text=True)


def test_detail_track_and_not_found(app: Flask, client: FlaskClient) -> None:
    """Detail page renders track metadata and returns 404 for unknown IDs."""
    track_id = _seed_track(app)

    resp = client.get(f"/tracks/{track_id}")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "Time" in body
    assert "Hans Zimmer" in body
    assert "4:35" in body

    missing = client.get("/tracks/9999")
    assert missing.status_code == 404


def test_edit_track_success_and_validation(app: Flask, client: FlaskClient) -> None:
    """Edit route loads existing data, validates input, and persists updates."""
    track_id = _seed_track(app)

    get_resp = client.get(f"/tracks/{track_id}/edit")
    assert get_resp.status_code == 200
    assert "Edit Track" in get_resp.get_data(as_text=True)

    invalid_resp = client.post(
        f"/tracks/{track_id}/edit",
        data={"title": "", "artist": "Hans Zimmer"},
    )
    assert invalid_resp.status_code == 400
    assert "Title is required." in invalid_resp.get_data(as_text=True)

    update_resp = client.post(
        f"/tracks/{track_id}/edit",
        data={
            "title": "Time (Live)",
            "artist": "Hans Zimmer",
            "album": "Live in Prague",
            "genre": "Soundtrack",
            "duration_seconds": "300",
            "notes": "Live orchestra",
        },
        follow_redirects=True,
    )
    assert update_resp.status_code == 200
    body = update_resp.get_data(as_text=True)
    assert "Time (Live)" in body
    assert "updated successfully" in body

    with app.app_context():
        updated = db.session.get(Track, track_id)
        assert updated is not None
        assert updated.title == "Time (Live)"
        assert updated.duration_seconds == 300


def test_delete_track(app: Flask, client: FlaskClient) -> None:
    """POST to delete removes the track from the database."""
    track_id = _seed_track(app, title="Delete Me")

    resp = client.post(f"/tracks/{track_id}/delete", follow_redirects=True)
    assert resp.status_code == 200
    assert "deleted" in resp.get_data(as_text=True)

    with app.app_context():
        assert db.session.get(Track, track_id) is None


def test_database_error_rollbacks(
    app: Flask, client: FlaskClient, monkeypatch: MonkeyPatch
) -> None:
    """Commit failures roll back cleanly on create, edit, and delete."""
    track_id = _seed_track(app, title="Stable Track")

    def _boom() -> None:
        raise SQLAlchemyError("simulated failure")

    monkeypatch.setattr(db.session, "commit", _boom)

    create_resp = client.post(
        "/tracks/new",
        data={"title": "Fail", "artist": "Artist"},
    )
    assert create_resp.status_code == 500
    assert "database error" in create_resp.get_data(as_text=True)

    edit_resp = client.post(
        f"/tracks/{track_id}/edit",
        data={"title": "Fail Edit", "artist": "Artist"},
    )
    assert edit_resp.status_code == 500
    assert "database error" in edit_resp.get_data(as_text=True)

    delete_resp = client.post(
        f"/tracks/{track_id}/delete",
        follow_redirects=True,
    )
    assert delete_resp.status_code == 200
    assert "database error" in delete_resp.get_data(as_text=True)
