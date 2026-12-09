"""Unit tests for Task 02 batch processor and /process web routes."""

from __future__ import annotations

import json
import time
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy.exc import SQLAlchemyError
from tinytag import TinyTag

from manage_tracks import create_app
from manage_tracks.models import ScanRun, Track, db
from manage_tracks.processor import (
    DEFAULT_MAX_THREADS,
    MAX_THREADS_ENV_VAR,
    ProcessJobManager,
    get_max_threads,
    process_json_tracks,
)


def _create_wav(path: Path) -> None:
    """Write a minimal valid WAV file."""
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(b"\x00\x00" * 50)


def test_process_page_get(app: Flask, client: FlaskClient, tmp_path: Path) -> None:
    """GET /process displays previously scanned paths and custom JSON form."""
    with app.app_context():
        run = ScanRun(
            source_path=str(tmp_path),
            output_path=str(tmp_path / "tree.json"),
            files_count=3,
        )
        db.session.add(run)
        db.session.commit()

    resp = client.get("/process")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "Process Tracks" in body
    assert "Previously Scanned Paths" in body
    assert "tree.json" in body


def test_process_from_existing_scan_and_rerun_updates(
    app: Flask, client: FlaskClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /process with scan_id imports tracks, normalizes artists, and upserts."""
    wav_file = tmp_path / "song.wav"
    _create_wav(wav_file)

    json_file = tmp_path / "scanned.json"
    json_file.write_text(
        json.dumps(
            {
                "files": [
                    {"filename": "song.wav", "filepath": str(wav_file)},
                    {"filename": "gone.mp3", "filepath": str(tmp_path / "gone.mp3")},
                ]
            }
        ),
        encoding="utf-8",
    )

    with app.app_context():
        run = ScanRun(
            source_path=str(tmp_path),
            output_path=str(json_file),
            files_count=2,
        )
        db.session.add(run)
        db.session.commit()
        scan_id = run.id

    fake_tag = SimpleNamespace(
        artist="Beatles",
        album="Abbey Road",
        title='Come Together, "Remaster"',
        track="1",
        disc="1",
        bitrate=1411.2,
        bitdepth=16,
        samplerate=44100,
    )
    monkeypatch.setattr(TinyTag, "get", lambda _p: fake_tag)

    resp = client.post("/process", data={"scan_id": str(scan_id)})
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert 'id="processCompleteModal"' in body
    assert "Processing Complete" in body
    assert "Skipped files (1):" in body

    with app.app_context():
        tracks = db.session.query(Track).all()
        assert len(tracks) == 1
        assert tracks[0].artist == "The Beatles"
        assert tracks[0].title == "Come Together- 'Remaster'"
        assert tracks[0].extension == "wav"
        assert tracks[0].track_number == 1
        assert tracks[0].disc == 1
        assert tracks[0].samplerate == 44100
        track_id = tracks[0].id

    # Verify detail page renders the new metadata fields
    detail_resp = client.get(f"/tracks/{track_id}")
    assert detail_resp.status_code == 200
    detail_body = detail_resp.get_data(as_text=True)
    assert "44100 Hz" in detail_body
    assert "16-bit" in detail_body

    # Re-running updates the existing record instead of duplicating it
    resp_again = client.post("/process", data={"json_path": str(json_file)})
    assert resp_again.status_code == 200
    with app.app_context():
        assert db.session.query(Track).count() == 1


def test_process_route_validation_and_db_error(
    app: Flask, client: FlaskClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """/process validates scan_id, json_path, and rolls back on DB commit failure."""
    assert client.post("/process", data={}).status_code == 400
    assert client.post("/process", data={"scan_id": "abc"}).status_code == 400
    assert client.post("/process", data={"scan_id": "9999"}).status_code == 404
    assert (
        client.post(
            "/process", data={"json_path": str(tmp_path / "missing.json")}
        ).status_code
        == 400
    )

    json_file = tmp_path / "empty.json"
    json_file.write_text(json.dumps({"files": []}), encoding="utf-8")

    def _boom() -> None:
        raise SQLAlchemyError("db fail")

    with app.app_context():
        monkeypatch.setattr(db.session, "commit", _boom)
        with pytest.raises(ValueError, match="Database error"):
            process_json_tracks(json_file)


def test_process_api_start_and_status(
    app: Flask, client: FlaskClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /api/process/start and GET /api/process/status return live job progress."""
    wav_file = tmp_path / "live.wav"
    _create_wav(wav_file)

    json_file = tmp_path / "live.json"
    json_file.write_text(
        json.dumps({"files": [{"filename": "live.wav", "filepath": str(wav_file)}]}),
        encoding="utf-8",
    )

    with app.app_context():
        run = ScanRun(
            source_path=str(tmp_path), output_path=str(json_file), files_count=1
        )
        db.session.add(run)
        db.session.commit()
        scan_id = run.id

    fake_tag = SimpleNamespace(
        artist="feist",
        album="The Reminder",
        title="1234",
        track="5",
        disc="1",
        bitrate=1411.2,
        bitdepth=16,
        samplerate=44100,
    )
    monkeypatch.setattr(TinyTag, "get", lambda _p: fake_tag)

    start_resp = client.post("/api/process/start", json={"scan_id": scan_id})
    assert start_resp.status_code == 202
    started = start_resp.get_json()
    assert started is not None
    assert started["status"] == "completed"
    assert started["percent"] == 100
    assert started["created_count"] == 1
    assert isinstance(started["elapsed_seconds"], float)
    assert started["elapsed_seconds"] >= 0.0

    status_resp = client.get(f"/api/process/status/{started['job_id']}")
    assert status_resp.status_code == 200
    assert status_resp.get_json()["processed_count"] == 1

    assert client.get("/api/process/status/does-not-exist").status_code == 404
    assert client.post("/api/process/start", json={}).status_code == 400
    assert (
        client.post(
            "/api/process/start", json={"json_path": str(tmp_path / "missing.json")}
        ).status_code
        == 400
    )


def test_process_job_manager_async_thread(tmp_path: Path) -> None:
    """ProcessJobManager runs asynchronously against a SQLite DB and completes."""
    db_file = tmp_path / "async_test.db"
    async_app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
        }
    )

    wav_file = tmp_path / "tone.wav"
    _create_wav(wav_file)
    json_file = tmp_path / "async.json"
    json_file.write_text(
        json.dumps({"files": [{"filename": "tone.wav", "filepath": str(wav_file)}]}),
        encoding="utf-8",
    )

    manager = ProcessJobManager()
    snapshot = manager.start_job(async_app, json_file, run_async=True)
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
    assert final_state["percent"] == 100
    assert final_state["created_count"] == 1
    assert final_state["elapsed_seconds"] >= 0.0
    assert manager.active_json_paths() == set()

    with async_app.app_context():
        assert db.session.query(Track).count() == 1
        db.session.remove()
        db.engine.dispose()


def test_reset_db_cli_command(app: Flask) -> None:
    """flask reset-db drops and recreates all tables cleanly."""
    with app.app_context():
        db.session.add(Track(title="Temp", artist="Artist"))
        db.session.add(ScanRun(source_path="/a", output_path="/b.json", files_count=1))
        db.session.commit()
        assert db.session.query(Track).count() == 1
        assert db.session.query(ScanRun).count() == 1

    runner = app.test_cli_runner()
    result = runner.invoke(args=["reset-db"])
    assert result.exit_code == 0
    assert "Database reset complete." in result.output

    with app.app_context():
        assert db.session.query(Track).count() == 0
        assert db.session.query(ScanRun).count() == 0


def test_get_max_threads_env_var(monkeypatch: pytest.MonkeyPatch) -> None:
    """get_max_threads defaults to 10, parses valid ints, and ignores invalid values."""
    monkeypatch.delenv(MAX_THREADS_ENV_VAR, raising=False)
    assert get_max_threads() == DEFAULT_MAX_THREADS == 10

    monkeypatch.setenv(MAX_THREADS_ENV_VAR, "4")
    assert get_max_threads() == 4

    monkeypatch.setenv(MAX_THREADS_ENV_VAR, "0")
    assert get_max_threads() == 10

    monkeypatch.setenv(MAX_THREADS_ENV_VAR, "not-a-number")
    assert get_max_threads() == 10


def test_process_json_tracks_multithreaded_batch(
    app: Flask, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Multiple audio files are processed concurrently and saved cleanly."""
    files_payload = []
    for i in range(6):
        wav = tmp_path / f"track_{i}.wav"
        _create_wav(wav)
        files_payload.append({"filename": wav.name, "filepath": str(wav)})

    json_file = tmp_path / "batch.json"
    json_file.write_text(json.dumps({"files": files_payload}), encoding="utf-8")

    monkeypatch.setenv(MAX_THREADS_ENV_VAR, "4")
    progress_steps: list[int] = []

    with app.app_context():
        summary = process_json_tracks(
            json_file,
            on_progress=lambda done, _total, _f, _s: progress_steps.append(done),
        )
        assert summary.created_count == 6
        assert summary.skipped_count == 0
        assert progress_steps[0] == 0
        assert progress_steps[-1] == 6
        assert db.session.query(Track).count() == 6
