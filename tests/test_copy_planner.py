"""Unit tests for Task 06: golden-track copy planner, DB persistence, and /copy UI."""

from __future__ import annotations

from pathlib import Path

import pytest
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy.exc import SQLAlchemyError

from manage_tracks.copy_planner import (
    build_golden_destination,
    execute_directory_plan,
    plan_golden_copy,
    sanitize_path_segment,
)
from manage_tracks.models import ProcessRun, ProcessRunTrack, Track, db


def test_sanitize_and_build_golden_destination(tmp_path: Path) -> None:
    """Destination paths follow <base>/<Artist>/<Album>/Disc <NN>/<filename>."""
    assert sanitize_path_segment("AC/DC: Live?", "Fallback") == "AC_DC_ Live_"
    assert sanitize_path_segment("   ", "Unknown Artist") == "Unknown Artist"

    track = ProcessRunTrack(
        process_run_id=1,
        artist="The Beatles",
        album="Abbey Road",
        title="Come Together",
        disc=1,
        track_number=1,
        extension="mp3",
        file_location="/source/01 - Come Together.mp3",
        track_hash="The Beatles::Abbey Road::01-01-Come Together",
        is_golden=True,
    )
    dest, artist, album, disc = build_golden_destination(tmp_path, track)
    assert artist == "The Beatles"
    assert album == "Abbey Road"
    assert disc == "Disc 01"
    assert dest == (
        tmp_path.resolve()
        / "The Beatles"
        / "Abbey Road"
        / "Disc 01"
        / "01 - Come Together.mp3"
    )


def test_copy_planner_saves_destinations_without_copying_files(
    app: Flask, client: FlaskClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Planning saves golden destinations to DB, renders tree report, copies nothing."""
    # Empty state before any runs exist
    empty_resp = client.get("/copy/")
    assert empty_resp.status_code == 200
    assert "No processed runs available" in empty_resp.get_data(as_text=True)

    dest_root = tmp_path / "organized_music"
    dest_root.mkdir()

    with app.app_context():
        t_golden = Track(
            title="Come Together",
            artist="The Beatles",
            album="Abbey Road",
            disc=1,
            track_number=1,
            extension="mp3",
            file_location="/orig/beatles/come_together.mp3",
            track_hash="The Beatles::Abbey Road::01-01-Come Together",
            is_golden=True,
        )
        t_dup = Track(
            title="Come Together",
            artist="The Beatles",
            album="Abbey Road",
            disc=1,
            track_number=1,
            extension="ogg",
            file_location="/orig/beatles/come_together.ogg",
            track_hash="The Beatles::Abbey Road::01-01-Come Together",
            is_golden=False,
        )
        db.session.add_all([t_golden, t_dup])
        db.session.flush()

        run = ProcessRun(json_path="/tmp/tree.json", total_files=2, created_count=2)
        run.tracks.extend(
            [
                ProcessRunTrack(
                    track_id=t_golden.id,
                    artist=t_golden.artist,
                    album=t_golden.album,
                    title=t_golden.title,
                    disc=1,
                    track_number=1,
                    extension="mp3",
                    file_location=t_golden.file_location or "",
                    track_hash=t_golden.track_hash or "",
                    is_golden=True,
                ),
                ProcessRunTrack(
                    track_id=t_dup.id,
                    artist=t_dup.artist,
                    album=t_dup.album,
                    title=t_dup.title,
                    disc=1,
                    track_number=1,
                    extension="ogg",
                    file_location=t_dup.file_location or "",
                    track_hash=t_dup.track_hash or "",
                    is_golden=False,
                ),
            ]
        )
        db.session.add(run)
        db.session.commit()
        run_id = run.id
        golden_id = t_golden.id
        dup_id = t_dup.id

    # Validation errors on POST /copy/
    assert client.post("/copy/", data={}).status_code == 400
    assert (
        client.post(
            "/copy/", data={"run_id": "abc", "dest_dir": str(dest_root)}
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/copy/", data={"run_id": "9999", "dest_dir": str(dest_root)}
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/copy/",
            data={"run_id": str(run_id), "dest_dir": str(tmp_path / "missing")},
        ).status_code
        == 400
    )

    # Plan copy via POST /copy/ -> outer page with iframe
    resp = client.post(
        "/copy/",
        data={"run_id": str(run_id), "dest_dir": str(dest_root)},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert f"/copy/{run_id}/frame" in resp.get_data(as_text=True)

    frame_resp = client.get(f"/copy/{run_id}/frame")
    assert frame_resp.status_code == 200
    body = frame_resp.get_data(as_text=True)
    assert "report-compact" in body
    assert "Preview Report Only" in body
    assert "The Beatles" in body
    assert "Abbey Road" in body
    assert "Disc 01" in body
    assert "come_together.mp3" in body
    assert "come_together.ogg" not in body

    # CRITICAL: No files or subdirectories created on disk!
    assert list(dest_root.iterdir()) == []

    # Verify planned destinations saved in DB for golden tracks only
    expected_dest = str(
        dest_root.resolve()
        / "The Beatles"
        / "Abbey Road"
        / "Disc 01"
        / "come_together.mp3"
    )
    with app.app_context():
        db_golden = db.session.get(Track, golden_id)
        db_dup = db.session.get(Track, dup_id)
        assert db_golden is not None
        assert db_dup is not None
        assert db_golden.destination_path == expected_dest
        assert db_dup.destination_path is None

        run_obj = db.session.get(ProcessRun, run_id)
        assert run_obj is not None
        assert run_obj.copy_destination_root == str(dest_root.resolve())

        # DB rollback path
        def _boom() -> None:
            raise SQLAlchemyError("copy plan commit fail")

        monkeypatch.setattr(db.session, "commit", _boom)
        with pytest.raises(ValueError, match="Database error while saving copy plan"):
            plan_golden_copy(run_obj, dest_root)


def test_copy_planner_rejects_run_without_golden_tracks(
    app: Flask, client: FlaskClient, tmp_path: Path
) -> None:
    """Runs without golden tracks return 400 instructing user to deduplicate first."""
    with app.app_context():
        run = ProcessRun(json_path="/tmp/no_golden.json", total_files=0)
        db.session.add(run)
        db.session.commit()
        run_id = run.id

    resp = client.post(
        "/copy/",
        data={"run_id": str(run_id), "dest_dir": str(tmp_path)},
    )
    assert resp.status_code == 400
    assert "no golden tracks yet" in resp.get_data(as_text=True)


def test_execute_directory_plan_creates_folders_without_copying_files(
    app: Flask, client: FlaskClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Executing the plan creates Artist/Release/Disc folders and copies zero files."""
    src_file = tmp_path / "src_track.mp3"
    src_file.write_bytes(b"fake-audio")

    dest_root = tmp_path / "target_library"
    dest_root.mkdir()

    with app.app_context():
        run = ProcessRun(json_path="/tmp/exec.json", total_files=1, created_count=1)
        run.tracks.append(
            ProcessRunTrack(
                artist="Rush",
                album="Moving Pictures",
                title="YYZ",
                disc=1,
                track_number=3,
                extension="mp3",
                file_location=str(src_file),
                track_hash="Rush::Moving Pictures::01-03-YYZ",
                is_golden=True,
            )
        )
        db.session.add(run)
        db.session.commit()
        run_id = run.id

        # Executing before planning fails cleanly
        with pytest.raises(ValueError, match="No copy plan has been saved"):
            execute_directory_plan(run)

        plan_golden_copy(run, dest_root)

    # Outer report shows Execute Directory Plan button
    report_before = client.get(f"/copy/{run_id}")
    assert "Execute Directory Plan (No Copy)" in report_before.get_data(as_text=True)

    # Execute directory plan via web route
    exec_resp = client.post(f"/copy/{run_id}/execute-plan", follow_redirects=True)
    assert exec_resp.status_code == 200
    assert "created 1 folders (0 already existed)" in exec_resp.get_data(as_text=True)
    assert "No audio files were copied" in exec_resp.get_data(as_text=True)

    # Verify folder hierarchy exists on disk AND zero audio files were copied
    expected_dir = dest_root.resolve() / "Rush" / "Moving Pictures" / "Disc 01"
    assert expected_dir.is_dir()
    assert list(expected_dir.iterdir()) == []

    # Iframe banner reflects executed state & /copy/ shows Folders Created badge
    frame_after = client.get(f"/copy/{run_id}/frame")
    assert "Directory Plan Executed" in frame_after.get_data(as_text=True)
    index_after = client.get("/copy/")
    assert "Folders Created" in index_after.get_data(as_text=True)

    # Re-running is idempotent (0 newly created, 1 already existed)
    re_resp = client.post(f"/copy/{run_id}/execute-plan", follow_redirects=True)
    assert "created 0 folders (1 already existed)" in re_resp.get_data(as_text=True)

    # DB rollback on commit error
    with app.app_context():
        run_obj = db.session.get(ProcessRun, run_id)
        assert run_obj is not None

        def _boom() -> None:
            raise SQLAlchemyError("commit failed")

        monkeypatch.setattr(db.session, "commit", _boom)
        with pytest.raises(ValueError, match="Database error while recording"):
            execute_directory_plan(run_obj)
