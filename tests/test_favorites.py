"""Unit tests for Task 13: Apple Music Favorite Statuses view and JXA sync."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy.exc import SQLAlchemyError

from manage_tracks import create_app
from manage_tracks import itunes_favorites as favorites_mod
from manage_tracks.itunes_favorites import (
    DEFAULT_FAVORITES_TIMEOUT_SECONDS,
    FAVORITES_TIMEOUT_ENV_VAR,
    STATUS_DISLIKED,
    STATUS_FAVORITED,
    STATUS_UNMARKED,
    FavoriteSyncJobManager,
    build_favorites_report,
    favorite_sync_manager,
    fetch_itunes_favorites,
    get_favorites_timeout,
    parse_itunes_favorites_json,
    sync_itunes_favorites,
)
from manage_tracks.models import ItunesTrackFavorite, db


def _jxa_payload(rows: list[dict[str, object]]) -> str:
    """Serialize mock JXA track dicts as JSON."""
    return json.dumps(rows)


def test_parse_itunes_favorites_json_classifies_and_validates() -> None:
    """Parser maps favorited/disliked flags, normalizes artists, and validates JSON."""
    raw = _jxa_payload(
        [
            {
                "title": "Come Together",
                "artist": "Beatles",
                "album": "Abbey Road",
                "genre": "Rock",
                "favorited": True,
                "disliked": False,
            },
            {
                "title": "Skip Me",
                "artist": "",
                "album": "",
                "genre": "",
                "favorited": False,
                "disliked": True,
            },
            {
                "title": "Neutral Song",
                "artist": "feist",
                "album": "The Reminder",
                "genre": "Indie",
                "favorited": False,
                "disliked": False,
            },
        ]
    )

    entries = parse_itunes_favorites_json(raw)
    assert len(entries) == 3
    assert entries[0] == {
        "favorite_status": STATUS_FAVORITED,
        "artist": "Beatles",
        "normalized_artist": "The Beatles",
        "album": "Abbey Road",
        "title": "Come Together",
        "genre": "Rock",
    }
    assert entries[1] == {
        "favorite_status": STATUS_DISLIKED,
        "artist": "Unknown Artist",
        "normalized_artist": "Unknown Artist",
        "album": None,
        "title": "Skip Me",
        "genre": None,
    }
    assert entries[2]["favorite_status"] == STATUS_UNMARKED
    assert entries[2]["normalized_artist"] == "Feist"

    assert parse_itunes_favorites_json("   ") == []
    with pytest.raises(ValueError, match="Unable to parse"):
        parse_itunes_favorites_json("{bad json")
    with pytest.raises(ValueError, match="Unexpected Apple Music favorites"):
        parse_itunes_favorites_json('{"not": "list"}')


def test_fetch_itunes_favorites_success_and_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """fetch_itunes_favorites handles success and subprocess errors cleanly."""
    sample = _jxa_payload(
        [
            {
                "title": "1234",
                "artist": "Feist",
                "album": "The Reminder",
                "genre": "Pop",
                "favorited": True,
                "disliked": False,
            }
        ]
    )

    def _ok_run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=["osascript"], returncode=0, stdout=sample, stderr=""
        )

    monkeypatch.setattr(favorites_mod.subprocess, "run", _ok_run)
    entries = fetch_itunes_favorites()
    assert len(entries) == 1
    assert entries[0]["favorite_status"] == STATUS_FAVORITED

    def _nonzero(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=["osascript"], returncode=1, stdout="", stderr="Music not authorized"
        )

    monkeypatch.setattr(favorites_mod.subprocess, "run", _nonzero)
    with pytest.raises(ValueError, match="Apple Music favorites query failed"):
        fetch_itunes_favorites()

    def _missing(*_args: object, **_kwargs: object) -> object:
        raise FileNotFoundError("osascript")

    monkeypatch.setattr(favorites_mod.subprocess, "run", _missing)
    with pytest.raises(ValueError, match="osascript is not available"):
        fetch_itunes_favorites()

    def _timeout(*_args: object, **_kwargs: object) -> object:
        raise subprocess.TimeoutExpired(cmd="osascript", timeout=5)

    monkeypatch.setattr(favorites_mod.subprocess, "run", _timeout)
    with pytest.raises(ValueError, match="Timed out"):
        fetch_itunes_favorites(timeout_seconds=5)


def test_sync_and_build_favorites_report_overview_and_filters(
    app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    """sync_itunes_favorites persists rows and builds overview + filtered song lists."""
    payload = _jxa_payload(
        [
            {
                "title": "Come Together",
                "artist": "Beatles",
                "album": "Abbey Road",
                "genre": "Rock",
                "favorited": True,
                "disliked": False,
            },
            {
                "title": "Let It Be",
                "artist": "The Beatles",
                "album": "Let It Be",
                "genre": "Rock",
                "favorited": True,
                "disliked": False,
            },
            {
                "title": "No Thanks",
                "artist": "Rush",
                "album": "Signals",
                "genre": "Rock",
                "favorited": False,
                "disliked": True,
            },
            {
                "title": "A Walk",
                "artist": "Tycho",
                "album": "Dive",
                "genre": "Ambient",
                "favorited": False,
                "disliked": False,
            },
        ]
    )

    def _ok_run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=["osascript"], returncode=0, stdout=payload, stderr=""
        )

    monkeypatch.setattr(favorites_mod.subprocess, "run", _ok_run)

    with app.app_context():
        synced = sync_itunes_favorites()
        assert synced == 4
        first_row = db.session.query(ItunesTrackFavorite).first()
        assert first_row is not None
        assert "ItunesTrackFavorite" in repr(first_row)

        all_report = build_favorites_report()
        assert all_report["total_tracks"] == 4
        assert all_report["favorited_count"] == 2
        assert all_report["disliked_count"] == 1
        assert all_report["unmarked_count"] == 1
        assert all_report["total_artists"] == 3
        assert len(all_report["overview"]) == 3
        assert all_report["overview"][0]["status"] == STATUS_FAVORITED
        assert all_report["overview"][0]["percentage"] == 50.0
        assert all_report["overview"][0]["album_count"] == 2
        assert all_report["overview"][0]["top_artists"] == ["The Beatles"]
        assert len(all_report["tracks"]) == 4

        fav_only = build_favorites_report(status_filter="favorited")
        assert len(fav_only["tracks"]) == 2
        assert all(t["favorite_status"] == STATUS_FAVORITED for t in fav_only["tracks"])

        dis_only = build_favorites_report(status_filter="disliked")
        assert len(dis_only["tracks"]) == 1
        assert dis_only["tracks"][0]["title"] == "No Thanks"

        none_only = build_favorites_report(status_filter="none")
        assert len(none_only["tracks"]) == 1
        assert none_only["tracks"][0]["title"] == "A Walk"

        def _boom() -> None:
            raise SQLAlchemyError("db fail")

        monkeypatch.setattr(db.session, "commit", _boom)
        with pytest.raises(ValueError, match="Database error"):
            sync_itunes_favorites()


def test_favorites_routes_and_sync_api(
    app: Flask, client: FlaskClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """/favorites/, /favorites/frame, /favorites/sync, and live sync API work."""
    favorite_sync_manager.clear()

    empty_resp = client.get("/favorites/")
    assert empty_resp.status_code == 200
    assert "Apple Music Favorite Statuses" in empty_resp.get_data(as_text=True)

    empty_frame = client.get("/favorites/frame")
    assert empty_frame.status_code == 200
    assert "No favorite statuses synced yet" in empty_frame.get_data(as_text=True)

    payload = _jxa_payload(
        [
            {
                "title": "1234",
                "artist": "Feist",
                "album": "The Reminder",
                "genre": "Indie",
                "favorited": True,
                "disliked": False,
            },
            {
                "title": "Meh Track",
                "artist": "Other",
                "album": "Album",
                "genre": "Pop",
                "favorited": False,
                "disliked": True,
            },
        ]
    )

    def _ok_run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=["osascript"], returncode=0, stdout=payload, stderr=""
        )

    monkeypatch.setattr(favorites_mod.subprocess, "run", _ok_run)

    # Live sync API
    start_resp = client.post("/favorites/api/sync/start")
    assert start_resp.status_code == 202
    started = start_resp.get_json()
    assert started is not None
    assert started["status"] == "completed"
    assert started["synced_count"] == 2
    assert started["favorited_count"] == 1
    assert started["disliked_count"] == 1

    status_resp = client.get(f"/favorites/api/sync/status/{started['job_id']}")
    assert status_resp.status_code == 200
    assert status_resp.get_json()["synced_count"] == 2
    assert client.get("/favorites/api/sync/status/missing").status_code == 404

    # Frame renders Overview BEFORE Song Listings
    frame_resp = client.get("/favorites/frame")
    frame_body = frame_resp.get_data(as_text=True)
    assert "Favorite Status Overview" in frame_body
    assert "Song Listings" in frame_body
    assert frame_body.index("Favorite Status Overview") < frame_body.index(
        "Song Listings"
    )
    assert "1234" in frame_body
    assert "Meh Track" in frame_body

    # Filtered frame shows only disliked songs
    dis_frame = client.get("/favorites/frame?status=disliked")
    dis_body = dis_frame.get_data(as_text=True)
    assert "Meh Track" in dis_body
    assert "1234" not in dis_body

    # Fallback form sync route & error handling
    form_resp = client.post(
        "/favorites/sync", data={"status": "favorited"}, follow_redirects=True
    )
    assert form_resp.status_code == 200
    assert "Synced 2 songs from Apple Music." in form_resp.get_data(as_text=True)

    def _fail_run(
        *_args: object, **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=["osascript"], returncode=1, stdout="", stderr="Music closed"
        )

    monkeypatch.setattr(favorites_mod.subprocess, "run", _fail_run)
    err_resp = client.post("/favorites/sync", follow_redirects=True)
    assert err_resp.status_code == 200
    assert "Music closed" in err_resp.get_data(as_text=True)

    # Async manager test
    monkeypatch.setattr(favorites_mod.subprocess, "run", _ok_run)
    db_file = tmp_path / "fav_async.db"
    async_app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
        }
    )
    manager = FavoriteSyncJobManager()
    snapshot = manager.start_sync_job(async_app, run_async=True)
    job_id = snapshot["job_id"]
    deadline = time.monotonic() + 5.0
    final_state = snapshot
    while time.monotonic() < deadline:
        current = manager.get_job(job_id)
        assert current is not None
        final_state = current
        if final_state["status"] != "running":
            break
        time.sleep(0.05)

    assert final_state["status"] == "completed"
    assert final_state["synced_count"] == 2
    assert manager.active_job() is None

    with async_app.app_context():
        assert db.session.query(ItunesTrackFavorite).count() == 2
        db.session.remove()
        db.engine.dispose()
    favorite_sync_manager.clear()


def test_get_favorites_timeout_env_var(monkeypatch: pytest.MonkeyPatch) -> None:
    """get_favorites_timeout defaults to 120s and validates env overrides."""
    monkeypatch.delenv(FAVORITES_TIMEOUT_ENV_VAR, raising=False)
    assert get_favorites_timeout() == DEFAULT_FAVORITES_TIMEOUT_SECONDS == 120

    monkeypatch.setenv(FAVORITES_TIMEOUT_ENV_VAR, "90")
    assert get_favorites_timeout() == 90

    monkeypatch.setenv(FAVORITES_TIMEOUT_ENV_VAR, "0")
    assert get_favorites_timeout() == 120

    monkeypatch.setenv(FAVORITES_TIMEOUT_ENV_VAR, "bad")
    assert get_favorites_timeout() == 120
