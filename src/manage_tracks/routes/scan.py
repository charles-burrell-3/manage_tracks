"""Web routes for Task 01 & 11: recursive audio scanning stored directly in the DB."""

from __future__ import annotations

from pathlib import Path

from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.wrappers.response import Response

from manage_tracks.models import ScanRun, ScanRunFile, db
from manage_tracks.processor import job_manager, latest_runs_by_scan_id
from manage_tracks.scanner import (
    create_directory,
    list_directories,
    scan_audio_files,
)
from manage_tracks.types import AudioFileRecord, DirectoryListing

scan_blueprint: Blueprint = Blueprint("scan", __name__)


def _recent_scans(limit: int = 10) -> list[ScanRun]:
    """Return the most recent scan runs stored in SQLAlchemy."""
    select_statement = (
        select(ScanRun)
        .order_by(ScanRun.created_at.desc(), ScanRun.id.desc())
        .limit(limit)
    )
    return list(db.session.scalars(select_statement).all())


def _run_name_exists(run_name: str) -> bool:
    """Return True if a scan run with the given name exists (case-insensitive)."""
    cleaned_name: str = run_name.strip().lower()
    if not cleaned_name:
        return False
    existing: ScanRun | None = db.session.scalars(
        select(ScanRun).where(func.lower(ScanRun.name) == cleaned_name)
    ).first()
    return existing is not None


def _render_scan_page(
    *,
    form_data: dict[str, str],
    errors: dict[str, str],
    scan_result: dict[str, str | int] | None,
) -> str:
    """Render the scan page with recent DB runs and active job state."""
    return render_template(
        "scan/index.html",
        form_data=form_data,
        errors=errors,
        scan_result=scan_result,
        recent_scans=_recent_scans(),
        saved_runs_by_scan_id=latest_runs_by_scan_id(),
        active_scan_ids=job_manager.active_scan_ids(),
    )


@scan_blueprint.route("/api/scans/check-name", methods=["GET"])
def check_run_name() -> Response:
    """Check whether a desired scan run name is already taken."""
    candidate_name: str = request.args.get("name", "").strip()
    exists: bool = _run_name_exists(candidate_name)
    return jsonify({"name": candidate_name, "exists": exists})


@scan_blueprint.route("/api/browse", methods=["GET"])
def browse_directories() -> Response | tuple[Response, int]:
    """Return subdirectories for the in-web Bootstrap directory picker."""
    target_path: str | None = request.args.get("path", "").strip() or None
    include_hidden: bool = request.args.get("show_hidden", "").lower() in {
        "1",
        "true",
        "yes",
    }
    try:
        directory_listing: DirectoryListing = list_directories(
            target_path, include_hidden=include_hidden
        )
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    return jsonify(directory_listing)


@scan_blueprint.route("/api/browse/mkdir", methods=["POST"])
def create_browse_directory() -> tuple[Response, int]:
    """Create a new folder inside the currently browsed directory."""
    request_payload: dict[str, object] = request.get_json(silent=True) or {}
    parent_path: str = str(request_payload.get("parent_path", "")).strip()
    folder_name: str = str(request_payload.get("folder_name", "")).strip()
    try:
        created_directory: Path = create_directory(parent_path, folder_name)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    return (
        jsonify(
            {"created_path": str(created_directory), "name": created_directory.name}
        ),
        201,
    )


@scan_blueprint.route("/", methods=["GET", "POST"])
def scan_files() -> str | tuple[str, int]:
    """Prompt for a unique run name and source directory, then save run in the DB."""
    form_data: dict[str, str] = {}
    errors: dict[str, str] = {}
    scan_result: dict[str, str | int] | None = None

    if request.method == "POST":
        form_data = request.form.to_dict()
        run_name: str = form_data.get("run_name", "").strip()
        source_path: str = form_data.get("source_path", "").strip()

        if not run_name:
            errors["run_name"] = "Please enter a unique name for this run."
        elif _run_name_exists(run_name):
            errors["run_name"] = (
                f'A run named "{run_name}" already exists. '
                "Please choose a unique run name."
            )
            flash(errors["run_name"], "warning")

        if not source_path:
            errors["source_path"] = "Please choose a source directory."

        if errors:
            return (
                _render_scan_page(form_data=form_data, errors=errors, scan_result=None),
                400,
            )

        discovered_files: list[AudioFileRecord]
        try:
            discovered_files = scan_audio_files(source_path)
        except ValueError as error:
            errors["source_path"] = str(error)
            return (
                _render_scan_page(form_data=form_data, errors=errors, scan_result=None),
                400,
            )

        resolved_source_path: str = str(Path(source_path).expanduser().resolve())
        scan_record: ScanRun = ScanRun(
            name=run_name,
            source_path=resolved_source_path,
            output_path="",
            files_count=len(discovered_files),
        )
        for audio_file in discovered_files:
            scan_record.files.append(
                ScanRunFile(
                    filename=audio_file["filename"],
                    filepath=audio_file["filepath"],
                )
            )

        try:
            db.session.add(scan_record)
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            flash("Unable to save scan run due to a database error.", "danger")
            return (
                _render_scan_page(form_data=form_data, errors=errors, scan_result=None),
                500,
            )

        scan_result = {
            "run_name": scan_record.name,
            "files_count": len(discovered_files),
            "source_path": resolved_source_path,
        }
        form_data = {}

    return _render_scan_page(
        form_data=form_data, errors=errors, scan_result=scan_result
    )


@scan_blueprint.route("/scans/<int:scan_id>/delete", methods=["POST"])
def delete_scan(scan_id: int) -> Response:
    """Delete a recorded scan run and its files from the database."""
    scan_record: ScanRun = db.get_or_404(ScanRun, scan_id)
    try:
        db.session.delete(scan_record)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        flash("Unable to delete scan run.", "danger")
        return redirect(url_for("scan.scan_files"))

    flash(f'Scan run "{scan_record.name}" deleted.', "info")
    return redirect(url_for("scan.scan_files"))
