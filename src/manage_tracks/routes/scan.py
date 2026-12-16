"""Web routes for Task 01: recursive audio file scanning and JSON export."""

from __future__ import annotations

from pathlib import Path

from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.wrappers.response import Response

from manage_tracks.models import ScanRun, db
from manage_tracks.processor import job_manager, latest_runs_by_json_path
from manage_tracks.scanner import (
    build_output_path,
    create_directory,
    list_directories,
    scan_and_export,
)
from manage_tracks.types import AudioFileRecord, DirectoryListing

scan_blueprint: Blueprint = Blueprint("scan", __name__)

DEFAULT_OUTPUT_FILENAME: str = "tracks_tree.json"


def _recent_scans(limit: int = 10) -> list[ScanRun]:
    """Return the most recent scan runs stored in SQLAlchemy."""
    select_statement = (
        select(ScanRun)
        .order_by(ScanRun.created_at.desc(), ScanRun.id.desc())
        .limit(limit)
    )
    return list(db.session.scalars(select_statement).all())


def _render_scan_page(
    *,
    form_data: dict[str, str],
    errors: dict[str, str],
    scan_result: dict[str, str | int] | None,
) -> str:
    """Render the Task 01 scan page with recent scans and active job state."""
    return render_template(
        "scan/index.html",
        form_data=form_data,
        errors=errors,
        scan_result=scan_result,
        recent_scans=_recent_scans(),
        saved_runs_by_path=latest_runs_by_json_path(),
        active_json_paths=job_manager.active_json_paths(),
    )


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
    """Prompt for source directory, destination directory, and JSON filename."""
    form_data: dict[str, str] = {"output_filename": DEFAULT_OUTPUT_FILENAME}
    errors: dict[str, str] = {}
    scan_result: dict[str, str | int] | None = None

    if request.method == "POST":
        form_data = request.form.to_dict()
        source_path: str = form_data.get("source_path", "").strip()
        destination_directory: str = form_data.get("dest_dir", "").strip()
        output_filename: str = form_data.get("output_filename", "").strip()

        if not source_path:
            errors["source_path"] = "Please choose a source directory."
        if not destination_directory:
            errors["dest_dir"] = "Please choose a destination directory."
        if not output_filename:
            errors["output_filename"] = "Please enter a JSON filename."

        if errors:
            return (
                _render_scan_page(form_data=form_data, errors=errors, scan_result=None),
                400,
            )

        output_path: Path
        try:
            output_path = build_output_path(destination_directory, output_filename)
        except ValueError as error:
            error_message: str = str(error)
            if "Filename" in error_message or "filename" in error_message:
                errors["output_filename"] = error_message
            else:
                errors["dest_dir"] = error_message
            return (
                _render_scan_page(form_data=form_data, errors=errors, scan_result=None),
                400,
            )

        discovered_files: list[AudioFileRecord]
        saved_json_path: Path
        try:
            discovered_files, saved_json_path = scan_and_export(
                source_path, output_path
            )
        except ValueError as error:
            scan_error_message: str = str(error)
            if "write output" in scan_error_message or "Output" in scan_error_message:
                errors["dest_dir"] = scan_error_message
            else:
                errors["source_path"] = scan_error_message
            return (
                _render_scan_page(form_data=form_data, errors=errors, scan_result=None),
                400,
            )

        resolved_source_path: str = str(Path(source_path).expanduser().resolve())
        scan_record: ScanRun = ScanRun(
            source_path=resolved_source_path,
            output_path=str(saved_json_path),
            files_count=len(discovered_files),
        )
        try:
            db.session.add(scan_record)
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            flash(
                "Files were exported, but scan history could not be saved.",
                "warning",
            )

        scan_result = {
            "files_count": len(discovered_files),
            "source_path": resolved_source_path,
            "output_path": str(saved_json_path),
        }

    return _render_scan_page(
        form_data=form_data, errors=errors, scan_result=scan_result
    )


@scan_blueprint.route("/scans/<int:scan_id>/delete", methods=["POST"])
def delete_scan(scan_id: int) -> Response:
    """Delete a recorded scan run from history."""
    scan_record: ScanRun = db.get_or_404(ScanRun, scan_id)
    try:
        db.session.delete(scan_record)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        flash("Unable to delete scan history entry.", "danger")
        return redirect(url_for("scan.scan_files"))

    flash("Scan history entry deleted.", "info")
    return redirect(url_for("scan.scan_files"))
