"""Unit tests for Task 01 scan web routes, directory picker API, and popup."""

from __future__ import annotations

import json
from pathlib import Path

from flask import Flask
from flask.testing import FlaskClient
from pytest import MonkeyPatch
from sqlalchemy.exc import SQLAlchemyError

from manage_tracks.models import ScanRun, db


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
    """GET / renders directory pickers, filename input, and picker modal."""
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "Scan Audio Files" in body
    assert 'name="source_path"' in body
    assert 'name="dest_dir"' in body
    assert 'name="output_filename"' in body
    assert 'id="directoryPickerModal"' in body
    assert 'data-dir-picker-allow-create="true"' in body
    assert 'data-mkdir-url="/api/browse/mkdir"' in body
    assert 'id="scanCompleteModal"' not in body


def test_scan_post_success_shows_popup_and_writes_json(
    app: Flask, client: FlaskClient, tmp_path: Path
) -> None:
    """POST / scans recursively, writes named JSON in dest_dir, and shows popup."""
    src_dir = tmp_path / "external_drive"
    sub = src_dir / "jazz"
    sub.mkdir(parents=True)
    (src_dir / "a.mp3").write_bytes(b"1")
    (sub / "b.ogg").write_bytes(b"2")
    (sub / "ignore.pdf").write_bytes(b"3")

    dest_dir = tmp_path / "exports"
    dest_dir.mkdir()

    resp = client.post(
        "/",
        data={
            "source_path": str(src_dir),
            "dest_dir": str(dest_dir),
            "output_filename": "my_library",
        },
    )
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert 'id="scanCompleteModal"' in body
    assert "Scan Complete" in body
    assert "files read" in body
    assert ">2<" in body

    out_file = dest_dir / "my_library.json"
    assert out_file.exists()
    data = json.loads(out_file.read_text(encoding="utf-8"))
    assert len(data["files"]) == 2
    assert {f["filename"] for f in data["files"]} == {"a.mp3", "b.ogg"}

    with app.app_context():
        runs = db.session.query(ScanRun).all()
        assert len(runs) == 1
        assert runs[0].files_count == 2
        assert runs[0].output_path == str(out_file.resolve())
        assert "ScanRun" in repr(runs[0])
        expected_ts = runs[0].created_at.strftime("%Y-%m-%d %H:%M")

    assert expected_ts in body


def test_scan_post_validation_errors(client: FlaskClient, tmp_path: Path) -> None:
    """Missing fields, invalid filename, or missing directories return 400."""
    resp_empty = client.post(
        "/", data={"source_path": "", "dest_dir": "", "output_filename": ""}
    )
    assert resp_empty.status_code == 400
    body_empty = resp_empty.get_data(as_text=True)
    assert "Please choose a source directory." in body_empty
    assert "Please choose a destination directory." in body_empty
    assert "Please enter a JSON filename." in body_empty

    resp_bad_name = client.post(
        "/",
        data={
            "source_path": str(tmp_path),
            "dest_dir": str(tmp_path),
            "output_filename": "../evil.json",
        },
    )
    assert resp_bad_name.status_code == 400
    assert "without directory separators" in resp_bad_name.get_data(as_text=True)

    resp_missing_dest = client.post(
        "/",
        data={
            "source_path": str(tmp_path),
            "dest_dir": str(tmp_path / "missing_dest"),
            "output_filename": "out.json",
        },
    )
    assert resp_missing_dest.status_code == 400
    assert "Destination directory does not exist" in resp_missing_dest.get_data(
        as_text=True
    )

    resp_missing_src = client.post(
        "/",
        data={
            "source_path": str(tmp_path / "missing_src"),
            "dest_dir": str(tmp_path),
            "output_filename": "out.json",
        },
    )
    assert resp_missing_src.status_code == 400
    assert "Source directory does not exist" in resp_missing_src.get_data(as_text=True)


def test_scan_delete_and_db_rollback(
    app: Flask, client: FlaskClient, tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Scan history entries can be deleted, and DB commit errors roll back cleanly."""
    with app.app_context():
        run = ScanRun(
            source_path=str(tmp_path),
            output_path=str(tmp_path / "out.json"),
            files_count=1,
        )
        db.session.add(run)
        db.session.commit()
        run_id = run.id

    def _boom() -> None:
        raise SQLAlchemyError("simulated failure")

    monkeypatch.setattr(db.session, "commit", _boom)

    resp_save_err = client.post(
        "/",
        data={
            "source_path": str(tmp_path),
            "dest_dir": str(tmp_path),
            "output_filename": "exported.json",
        },
    )
    assert resp_save_err.status_code == 200
    assert "scan history could not be saved" in resp_save_err.get_data(as_text=True)
    assert (tmp_path / "exported.json").exists()

    resp_del_err = client.post(f"/scans/{run_id}/delete", follow_redirects=True)
    assert resp_del_err.status_code == 200
    assert "Unable to delete scan history entry" in resp_del_err.get_data(as_text=True)

    monkeypatch.undo()

    resp_del = client.post(f"/scans/{run_id}/delete", follow_redirects=True)
    assert resp_del.status_code == 200
    assert "Scan history entry deleted" in resp_del.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(ScanRun, run_id) is None
