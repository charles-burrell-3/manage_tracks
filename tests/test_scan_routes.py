"""Unit tests for Task 01 & 11 DB-backed scan web routes and duplicate-name alerts."""

from __future__ import annotations

from pathlib import Path

from flask import Flask
from flask.testing import FlaskClient
from pytest import MonkeyPatch
from sqlalchemy.exc import SQLAlchemyError

from manage_tracks.models import ScanRun, ScanRunFile, db


def test_browse_api_lists_directories_and_handles_errors(
    client: FlaskClient, tmp_path: Path
) -> None:
    """GET /api/browse returns subdirectories and rejects invalid paths."""
    (tmp_path / "Music").mkdir()
    (tmp_path / ".hidden").mkdir()

    resp = client.get(f"/api/browse?path={tmp_path}")
    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload is not None
    assert payload["current_path"] == str(tmp_path.resolve())
    assert [d["name"] for d in payload["directories"]] == ["Music"]
    assert payload["shortcuts"]

    resp_hidden = client.get(f"/api/browse?path={tmp_path}&show_hidden=1")
    assert resp_hidden.status_code == 200
    payload_hidden = resp_hidden.get_json()
    assert payload_hidden is not None
    assert [d["name"] for d in payload_hidden["directories"]] == [".hidden", "Music"]

    resp_bad = client.get(f"/api/browse?path={tmp_path / 'nope'}")
    assert resp_bad.status_code == 400
    assert "does not exist" in resp_bad.get_json()["error"]


def test_browse_mkdir_api_creates_folder_and_validates(
    client: FlaskClient, tmp_path: Path
) -> None:
    """POST /api/browse/mkdir creates a new folder and returns 400 on invalid input."""
    resp = client.post(
        "/api/browse/mkdir",
        json={"parent_path": str(tmp_path), "folder_name": "exports_2026"},
    )
    assert resp.status_code == 201
    payload = resp.get_json()
    assert payload is not None
    assert payload["name"] == "exports_2026"
    assert payload["created_path"] == str((tmp_path / "exports_2026").resolve())
    assert (tmp_path / "exports_2026").is_dir()

    resp_dup = client.post(
        "/api/browse/mkdir",
        json={"parent_path": str(tmp_path), "folder_name": "exports_2026"},
    )
    assert resp_dup.status_code == 400
    assert "already exists" in resp_dup.get_json()["error"]

    resp_bad = client.post(
        "/api/browse/mkdir",
        json={"parent_path": str(tmp_path), "folder_name": "../bad"},
    )
    assert resp_bad.status_code == 400
    assert "without directory separators" in resp_bad.get_json()["error"]


def test_scan_page_get(client: FlaskClient) -> None:
    """GET / renders run name input, source directory picker, and duplicate alert."""
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "Scan Audio Files" in body
    assert 'name="run_name"' in body
    assert 'name="source_path"' in body
    assert 'id="duplicateRunNameAlert"' in body
    assert 'id="directoryPickerModal"' in body
    assert 'id="scanCompleteModal"' not in body


def test_scan_post_stores_in_db_and_rejects_duplicate_names(
    app: Flask, client: FlaskClient, tmp_path: Path
) -> None:
    """POST / stores ScanRun + ScanRunFile in DB and blocks duplicate names."""
    src_dir = tmp_path / "external_drive"
    sub = src_dir / "jazz"
    sub.mkdir(parents=True)
    (src_dir / "a.mp3").write_bytes(b"1")
    (sub / "b.ogg").write_bytes(b"2")
    (sub / "ignore.pdf").write_bytes(b"3")

    resp = client.post(
        "/",
        data={"run_name": "External Jazz", "source_path": str(src_dir)},
    )
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert 'id="scanCompleteModal"' in body
    assert "Scan Complete" in body
    assert "External Jazz" in body
    assert ">2<" in body

    with app.app_context():
        runs = db.session.query(ScanRun).all()
        assert len(runs) == 1
        assert runs[0].name == "External Jazz"
        assert not runs[0].output_path
        assert runs[0].files_count == 2
        assert len(runs[0].files) == 2
        assert {f.filename for f in runs[0].files} == {"a.mp3", "b.ogg"}
        assert "ScanRun" in repr(runs[0])
        assert "ScanRunFile" in repr(runs[0].files[0])
        expected_ts = runs[0].created_at.strftime("%Y-%m-%d %H:%M")

    assert expected_ts in body

    # Live duplicate-name check endpoint detects case-insensitive match
    check_taken = client.get("/api/scans/check-name?name=external%20jazz")
    assert check_taken.status_code == 200
    assert check_taken.get_json() == {"name": "external jazz", "exists": True}

    check_free = client.get("/api/scans/check-name?name=Brand%20New")
    assert check_free.status_code == 200
    assert check_free.get_json() == {"name": "Brand New", "exists": False}

    # Submitting a duplicate run name returns 400 with warning alert
    dup_resp = client.post(
        "/",
        data={"run_name": "external jazz", "source_path": str(src_dir)},
    )
    assert dup_resp.status_code == 400
    assert "already exists" in dup_resp.get_data(as_text=True)


def test_scan_post_validation_errors(client: FlaskClient, tmp_path: Path) -> None:
    """Missing fields or nonexistent source directory return 400."""
    resp_empty = client.post("/", data={"run_name": "", "source_path": ""})
    assert resp_empty.status_code == 400
    body_empty = resp_empty.get_data(as_text=True)
    assert "Please enter a unique name for this run." in body_empty
    assert "Please choose a source directory." in body_empty

    resp_missing_src = client.post(
        "/",
        data={
            "run_name": "Missing Source",
            "source_path": str(tmp_path / "missing_src"),
        },
    )
    assert resp_missing_src.status_code == 400
    assert "Source directory does not exist" in resp_missing_src.get_data(as_text=True)


def test_scan_delete_and_db_rollback(
    app: Flask, client: FlaskClient, tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Scan runs can be deleted, and DB commit errors roll back cleanly."""
    with app.app_context():
        run = ScanRun(
            name="Initial Run",
            source_path=str(tmp_path),
            files_count=1,
        )
        run.files.append(
            ScanRunFile(filename="a.mp3", filepath=str(tmp_path / "a.mp3"))
        )
        db.session.add(run)
        db.session.commit()
        run_id = run.id

    def _boom() -> None:
        raise SQLAlchemyError("simulated failure")

    monkeypatch.setattr(db.session, "commit", _boom)

    resp_save_err = client.post(
        "/",
        data={"run_name": "DB Error Run", "source_path": str(tmp_path)},
    )
    assert resp_save_err.status_code == 500
    assert "database error" in resp_save_err.get_data(as_text=True)

    resp_del_err = client.post(f"/scans/{run_id}/delete", follow_redirects=True)
    assert resp_del_err.status_code == 200
    assert "Unable to delete scan run" in resp_del_err.get_data(as_text=True)

    monkeypatch.undo()

    resp_del = client.post(f"/scans/{run_id}/delete", follow_redirects=True)
    assert resp_del.status_code == 200
    assert "deleted" in resp_del.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(ScanRun, run_id) is None
        assert db.session.query(ScanRunFile).count() == 0
