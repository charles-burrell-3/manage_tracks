"""Unit tests for Task 12: Apple Music / iTunesLibrary Groupings Report."""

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
from manage_tracks import itunes_groupings as groupings_mod
from manage_tracks.itunes_groupings import (
    DEFAULT_LIBRARY_TIMEOUT_SECONDS,
    LIBRARY_TIMEOUT_ENV_VAR,
    GroupingSyncJobManager,
    build_groupings_report,
    fetch_itunes_groupings,
    get_library_timeout,
    grouping_sync_manager,
    parse_itunes_library_json,
    sync_itunes_groupings,
)
from manage_tracks.models import (
    ItunesTrackGrouping,
    ProcessRun,
    ProcessRunTrack,
    db,
)


def _json_rows(rows: list[dict[str, str]]) -> str:
    """Serialize helper track dicts as JSON stdout."""
    return json.dumps(rows)


def test_parse_itunes_library_json_normalizes_and_validates(tmp_path: Path) -> None:
    """Parser normalizes artist names, skips blank groupings, and validates JSON."""
    song_path = tmp_path / "song.mp3"
    raw = _json_rows(
        [
            {
                "grouping": "Chill",
                "artist": "Beatles",
                "album": "Abbey Road",
                "title": "Come Together",
                "file_location": str(song_path),
            },
            {
                "grouping": "   ",
                "artist": "Ignored Artist",
                "album": "Album",
                "title": "No Grouping",
                "file_location": "",
            },
            {
                "grouping": "Workout",
                "artist": "",
                "album": "",
                "title": "Mystery Beat",
                "file_location": "",
            },
        ]
    )

    entries = parse_itunes_library_json(raw)
    assert len(entries) == 2
    assert entries[0] == {
        "grouping": "Chill",
        "artist": "Beatles",
        "normalized_artist": "The Beatles",
        "album": "Abbey Road",
        "title": "Come Together",
        "file_location": str(song_path.resolve(strict=False)),
    }
    assert entries[1] == {
        "grouping": "Workout",
        "artist": "Unknown Artist",
        "normalized_artist": "Unknown Artist",
        "album": None,
        "title": "Mystery Beat",
        "file_location": None,
    }
    assert parse_itunes_library_json("   ") == []

    with pytest.raises(ValueError, match="Unable to parse"):
        parse_itunes_library_json("{not json")

    with pytest.raises(ValueError, match="Unexpected Apple Music library"):
        parse_itunes_library_json('{"not": "a list"}')


def test_fetch_itunes_groupings_success_and_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """fetch_itunes_groupings handles success and subprocess error conditions."""
    sample_stdout = _json_rows(
        [
            {
                "grouping": "Jazz Classics",
                "artist": "e.s.t.",
                "album": "Viaticum",
                "title": "Tide of Trepidation",
                "file_location": "",
            }
        ]
    )

    def _ok_run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=["swift", "-"], returncode=0, stdout=sample_stdout, stderr=""
        )

    monkeypatch.setattr(groupings_mod.subprocess, "run", _ok_run)
    entries = fetch_itunes_groupings()
    assert len(entries) == 1
    assert entries[0]["grouping"] == "Jazz Classics"
    assert entries[0]["normalized_artist"] == "Esbjörn Svensson Trio"

    def _nonzero_run(
        *_args: object, **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=["swift", "-"],
            returncode=1,
            stdout="",
            stderr="iTunesLibrary error: permission denied",
        )

    monkeypatch.setattr(groupings_mod.subprocess, "run", _nonzero_run)
    with pytest.raises(ValueError, match="Apple Music library query failed"):
        fetch_itunes_groupings()

    def _missing_swift(*_args: object, **_kwargs: object) -> object:
        raise FileNotFoundError("swift")

    monkeypatch.setattr(groupings_mod.subprocess, "run", _missing_swift)
    with pytest.raises(ValueError, match="Swift toolchain is not available"):
        fetch_itunes_groupings()

    def _timeout_run(*_args: object, **_kwargs: object) -> object:
        raise subprocess.TimeoutExpired(cmd="swift", timeout=5)

    monkeypatch.setattr(groupings_mod.subprocess, "run", _timeout_run)
    with pytest.raises(ValueError, match="Timed out"):
        fetch_itunes_groupings(timeout_seconds=5)


def test_sync_and_build_groupings_report_global_and_per_run(
    app: Flask, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """sync_itunes_groupings persists rows and build_groupings_report scopes cleanly."""
    track_a_path = tmp_path / "come_together.mp3"
    track_b_path = tmp_path / "other_song.mp3"

    raw_output = _json_rows(
        [
            {
                "grouping": "Classic Rock",
                "artist": "Beatles",
                "album": "Abbey Road",
                "title": "Come Together",
                "file_location": str(track_a_path),
            },
            {
                "grouping": "Classic Rock",
                "artist": "The Beatles",
                "album": "Let It Be",
                "title": "Let It Be",
                "file_location": "",
            },
            {
                "grouping": "Ambient",
                "artist": "Tycho",
                "album": "Dive",
                "title": "A Walk",
                "file_location": str(track_b_path),
            },
        ]
    )

    def _ok_run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=["swift", "-"], returncode=0, stdout=raw_output, stderr=""
        )

    monkeypatch.setattr(groupings_mod.subprocess, "run", _ok_run)

    with app.app_context():
        synced = sync_itunes_groupings()
        assert synced == 3
        first_row = db.session.query(ItunesTrackGrouping).first()
        assert first_row is not None
        assert "ItunesTrackGrouping" in repr(first_row)

        global_report = build_groupings_report()
        assert global_report["total_groupings"] == 2
        assert global_report["total_tracks"] == 3
        assert global_report["total_artists"] == 2
        assert global_report["last_synced_at"] is not None
        assert global_report["groupings"][0]["grouping"] == "Classic Rock"
        assert global_report["groupings"][0]["track_count"] == 2
        assert global_report["groupings"][0]["album_count"] == 2

        filtered_report = build_groupings_report(grouping_filter="Ambient")
        assert len(filtered_report["tracks"]) == 1
        assert filtered_report["tracks"][0]["title"] == "A Walk"

        process_run = ProcessRun(run_name="Vinyl Rip", total_files=2, created_count=2)
        process_run.tracks.extend(
            [
                ProcessRunTrack(
                    artist="The Beatles",
                    album="Abbey Road",
                    title="Come Together",
                    file_location=str(track_a_path.resolve(strict=False)),
                    track_hash="The Beatles::Abbey Road::01-01-Come Together",
                ),
                ProcessRunTrack(
                    artist="The Beatles",
                    album="Let It Be",
                    title="Let It Be",
                    file_location="/moved/let_it_be.mp3",
                    track_hash="The Beatles::Let It Be::01-06-Let It Be",
                ),
            ]
        )
        db.session.add(process_run)
        db.session.commit()

        run_report = build_groupings_report(process_run)
        assert run_report["run"] is process_run
        assert run_report["total_groupings"] == 1
        assert run_report["total_tracks"] == 2
        assert run_report["groupings"][0]["grouping"] == "Classic Rock"

        def _boom() -> None:
            raise SQLAlchemyError("db fail")

        monkeypatch.setattr(db.session, "commit", _boom)
        with pytest.raises(ValueError, match="Database error"):
            sync_itunes_groupings()


def test_groupings_routes_and_sync_workflow(
    app: Flask, client: FlaskClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GET /groupings/, /groupings/frame, and POST /groupings/sync work end to end."""
    initial_resp = client.get("/groupings/")
    assert initial_resp.status_code == 200
    assert "iTunes Groupings Report" in initial_resp.get_data(as_text=True)

    initial_frame = client.get("/groupings/frame")
    assert initial_frame.status_code == 200
    assert "No iTunes groupings synced yet" in initial_frame.get_data(as_text=True)

    raw_output = _json_rows(
        [
            {
                "grouping": "Late Night",
                "artist": "Feist",
                "album": "The Reminder",
                "title": "1234",
                "file_location": "/music/1234.mp3",
            }
        ]
    )

    def _ok_run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=["swift", "-"], returncode=0, stdout=raw_output, stderr=""
        )

    monkeypatch.setattr(groupings_mod.subprocess, "run", _ok_run)

    sync_resp = client.post("/groupings/sync", follow_redirects=True)
    assert sync_resp.status_code == 200
    assert "Synced 1 track with groupings from Apple Music." in sync_resp.get_data(
        as_text=True
    )

    frame_resp = client.get("/groupings/frame")
    frame_body = frame_resp.get_data(as_text=True)
    assert "Late Night" in frame_body
    assert "Feist" in frame_body
    assert "1234" in frame_body

    with app.app_context():
        run = ProcessRun(run_name="Feist Run", total_files=1, created_count=1)
        run.tracks.append(
            ProcessRunTrack(
                artist="Feist",
                album="The Reminder",
                title="1234",
                file_location="/music/1234.mp3",
                track_hash="Feist::The Reminder::01-05-1234",
            )
        )
        db.session.add(run)
        db.session.commit()
        run_id = run.id

    run_page = client.get(f"/reports/{run_id}")
    assert f"/groupings/?run_id={run_id}" in run_page.get_data(as_text=True)

    scoped_resp = client.get(f"/groupings/?run_id={run_id}")
    assert scoped_resp.status_code == 200
    assert "Feist Run" in scoped_resp.get_data(as_text=True)

    bad_run_resp = client.get("/groupings/?run_id=9999")
    assert bad_run_resp.status_code == 200
    assert "Selected processed run was not found." in bad_run_resp.get_data(
        as_text=True
    )

    def _fail_run(
        *_args: object, **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=["swift", "-"],
            returncode=1,
            stdout="",
            stderr="Library not accessible",
        )

    monkeypatch.setattr(groupings_mod.subprocess, "run", _fail_run)
    err_resp = client.post(
        "/groupings/sync", data={"run_id": str(run_id)}, follow_redirects=True
    )
    assert err_resp.status_code == 200
    assert "Library not accessible" in err_resp.get_data(as_text=True)


def test_get_library_timeout_env_var(monkeypatch: pytest.MonkeyPatch) -> None:
    """get_library_timeout defaults to 120s and validates env overrides."""
    monkeypatch.delenv(LIBRARY_TIMEOUT_ENV_VAR, raising=False)
    assert get_library_timeout() == DEFAULT_LIBRARY_TIMEOUT_SECONDS == 120

    monkeypatch.setenv(LIBRARY_TIMEOUT_ENV_VAR, "180")
    assert get_library_timeout() == 180

    monkeypatch.setenv(LIBRARY_TIMEOUT_ENV_VAR, "0")
    assert get_library_timeout() == 120

    monkeypatch.setenv(LIBRARY_TIMEOUT_ENV_VAR, "invalid")
    assert get_library_timeout() == 120


def test_groupings_sync_api_and_async_manager(
    app: Flask, client: FlaskClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Live sync API endpoints and GroupingSyncJobManager track progress cleanly."""
    grouping_sync_manager.clear()
    raw_output = _json_rows(
        [
            {
                "grouping": "Focus",
                "artist": "Tycho",
                "album": "Awake",
                "title": "Awake",
                "file_location": "/music/awake.mp3",
            }
        ]
    )

    def _ok_run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=["swift", "-"], returncode=0, stdout=raw_output, stderr=""
        )

    monkeypatch.setattr(groupings_mod.subprocess, "run", _ok_run)

    start_resp = client.post("/groupings/api/sync/start")
    assert start_resp.status_code == 202
    started = start_resp.get_json()
    assert started is not None
    assert started["status"] == "completed"
    assert started["synced_count"] == 1
    assert started["total_groupings"] == 1
    assert started["elapsed_seconds"] >= 0.0

    status_resp = client.get(f"/groupings/api/sync/status/{started['job_id']}")
    assert status_resp.status_code == 200
    assert status_resp.get_json()["synced_count"] == 1
    assert client.get("/groupings/api/sync/status/unknown-id").status_code == 404

    db_file = tmp_path / "sync_async.db"
    async_app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
        }
    )
    manager = GroupingSyncJobManager()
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
    assert final_state["synced_count"] == 1
    assert manager.active_job() is None

    with async_app.app_context():
        assert db.session.query(ItunesTrackGrouping).count() == 1
        db.session.remove()
        db.engine.dispose()
    grouping_sync_manager.clear()
