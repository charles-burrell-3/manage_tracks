"""Unit tests for Task 02 batch processor and /process web routes."""

from __future__ import annotations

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
from manage_tracks.models import (
    ProcessRun,
    ProcessRunArtist,
    ProcessRunTrack,
    ScanRun,
    ScanRunFile,
    Track,
    db,
)
from manage_tracks.processor import (
    DEFAULT_MAX_THREADS,
    MAX_THREADS_ENV_VAR,
    ProcessJobManager,
    get_max_threads,
    process_scan_run,
)


def _create_wav(path: Path) -> None:
    """Write a minimal valid WAV file."""
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(b"\x00\x00" * 50)


def test_process_page_get(app: Flask, client: FlaskClient, tmp_path: Path) -> None:
    """GET /process displays saved database scan runs."""
    with app.app_context():
        run = ScanRun(
            name="Studio Archive",
            source_path=str(tmp_path),
            files_count=3,
        )
        db.session.add(run)
        db.session.commit()

    resp = client.get("/process")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "Process Tracks" in body
    assert "Saved Scan Runs" in body
    assert "Studio Archive" in body


def test_process_from_existing_scan_and_rerun_updates(
    app: Flask, client: FlaskClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /process with scan_id imports tracks, normalizes artists, and upserts."""
    wav_file = tmp_path / "song.wav"
    _create_wav(wav_file)

    with app.app_context():
        run = ScanRun(
            name="Abbey Scan",
            source_path=str(tmp_path),
            files_count=2,
        )
        run.files.extend(
            [
                ScanRunFile(filename="song.wav", filepath=str(wav_file)),
                ScanRunFile(filename="gone.mp3", filepath=str(tmp_path / "gone.mp3")),
            ]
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

        process_runs = db.session.query(ProcessRun).all()
        assert len(process_runs) == 1
        assert process_runs[0].scan_run_id == scan_id
        assert process_runs[0].run_name == "Abbey Scan"
        assert db.session.query(ProcessRunTrack).count() == 1
        assert db.session.query(ProcessRunArtist).count() == 1

    # Only the external genre cache JSON exists; no track JSON files are written
    assert [p.name for p in tmp_path.glob("*.json")] == ["genre_cache.json"]

    # Verify detail page renders the new metadata fields
    detail_resp = client.get(f"/tracks/{track_id}")
    assert detail_resp.status_code == 200
    detail_body = detail_resp.get_data(as_text=True)
    assert "44100 Hz" in detail_body
    assert "16-bit" in detail_body

    # Re-running updates the existing record instead of duplicating it
    resp_again = client.post("/process", data={"scan_id": str(scan_id)})
    assert resp_again.status_code == 200
    with app.app_context():
        assert db.session.query(Track).count() == 1
        assert db.session.query(ProcessRun).count() == 2


def test_process_route_validation_and_db_error(
    app: Flask, client: FlaskClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """/process validates scan_id and rolls back on DB commit failure."""
    assert client.post("/process", data={}).status_code == 400
    assert client.post("/process", data={"scan_id": "abc"}).status_code == 400
    assert client.post("/process", data={"scan_id": "9999"}).status_code == 404

    with app.app_context():
        empty_scan = ScanRun(
            name="Empty Scan",
            source_path=str(tmp_path),
            files_count=0,
        )
        db.session.add(empty_scan)
        db.session.commit()

        def _boom() -> None:
            raise SQLAlchemyError("db fail")

        monkeypatch.setattr(db.session, "commit", _boom)
        with pytest.raises(ValueError, match="Database error"):
            process_scan_run(empty_scan)


def test_process_api_start_and_status(
    app: Flask, client: FlaskClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /api/process/start and GET /api/process/status return live job progress."""
    wav_file = tmp_path / "live.wav"
    _create_wav(wav_file)

    with app.app_context():
        run = ScanRun(
            name="Live Scan",
            source_path=str(tmp_path),
            files_count=1,
        )
        run.files.append(ScanRunFile(filename="live.wav", filepath=str(wav_file)))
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
    assert started["run_name"] == "Live Scan"
    assert started["percent"] == 100
    assert started["created_count"] == 1
    assert isinstance(started["elapsed_seconds"], float)
    assert started["elapsed_seconds"] >= 0.0

    status_resp = client.get(f"/api/process/status/{started['job_id']}")
    assert status_resp.status_code == 200
    assert status_resp.get_json()["processed_count"] == 1

    assert client.get("/api/process/status/does-not-exist").status_code == 404
    assert client.post("/api/process/start", json={}).status_code == 400
    assert client.post("/api/process/start", json={"scan_id": "abc"}).status_code == 400
    assert client.post("/api/process/start", json={"scan_id": 9999}).status_code == 404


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

    with async_app.app_context():
        scan_run = ScanRun(
            name="Async Scan",
            source_path=str(tmp_path),
            files_count=1,
        )
        scan_run.files.append(ScanRunFile(filename="tone.wav", filepath=str(wav_file)))
        db.session.add(scan_run)
        db.session.commit()
        scan_id = scan_run.id

        manager = ProcessJobManager()
        snapshot = manager.start_scan_job(async_app, scan_id, run_async=True)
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
    assert manager.active_scan_ids() == set()

    with async_app.app_context():
        assert db.session.query(Track).count() == 1
        assert db.session.query(ProcessRun).count() == 1
        db.session.remove()
        db.engine.dispose()


def test_reset_db_cli_command(app: Flask) -> None:
    """flask reset-db drops and recreates all tables cleanly."""
    with app.app_context():
        db.session.add(Track(title="Temp", artist="Artist"))
        db.session.add(ScanRun(name="Temp Run", source_path="/a", files_count=1))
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


def test_process_scan_run_multithreaded_batch(
    app: Flask, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Multiple audio files in a DB ScanRun are processed concurrently and saved."""
    wav_paths: list[Path] = []
    for i in range(6):
        wav = tmp_path / f"track_{i}.wav"
        _create_wav(wav)
        wav_paths.append(wav)

    monkeypatch.setenv(MAX_THREADS_ENV_VAR, "4")
    progress_steps: list[int] = []

    with app.app_context():
        scan_run = ScanRun(
            name="Batch Scan",
            source_path=str(tmp_path),
            files_count=len(wav_paths),
        )
        scan_run.files.extend(
            ScanRunFile(filename=wav.name, filepath=str(wav)) for wav in wav_paths
        )
        db.session.add(scan_run)
        db.session.commit()

        summary = process_scan_run(
            scan_run,
            on_progress=lambda done, _total, _f, _s: progress_steps.append(done),
        )
        assert summary.created_count == 6
        assert summary.skipped_count == 0
        assert progress_steps[0] == 0
        assert progress_steps[-1] == 6
        assert db.session.query(Track).count() == 6
        assert db.session.query(ProcessRunTrack).count() == 6
