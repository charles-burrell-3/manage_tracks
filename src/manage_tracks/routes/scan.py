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

scan_bp = Blueprint("scan", __name__)

DEFAULT_OUTPUT_FILENAME = "tracks_tree.json"


def _recent_scans(limit: int = 10) -> list[ScanRun]:
    """Return the most recent scan runs stored in SQLAlchemy."""
    stmt = (
        select(ScanRun)
        .order_by(ScanRun.created_at.desc(), ScanRun.id.desc())
        .limit(limit)
    )
    return list(db.session.scalars(stmt).all())


@scan_bp.route("/api/browse", methods=["GET"])
def browse_directories() -> Response | tuple[Response, int]:
    """Return subdirectories for the in-web Bootstrap directory picker."""
    target_path = request.args.get("path", "").strip() or None
    include_hidden = request.args.get("show_hidden", "").lower() in {"1", "true", "yes"}
    try:
        listing = list_directories(target_path, include_hidden=include_hidden)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(listing)


@scan_bp.route("/api/browse/mkdir", methods=["POST"])
def create_browse_directory() -> tuple[Response, int]:
    """Create a new folder inside the currently browsed directory."""
    payload = request.get_json(silent=True) or {}
    parent_path = str(payload.get("parent_path", "")).strip()
    folder_name = str(payload.get("folder_name", "")).strip()
    try:
        created = create_directory(parent_path, folder_name)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"created_path": str(created), "name": created.name}), 201


@scan_bp.route("/", methods=["GET", "POST"])
def scan_files() -> str | tuple[str, int]:
    """Prompt for source directory, destination directory, and JSON filename."""
    form_data: dict[str, str] = {"output_filename": DEFAULT_OUTPUT_FILENAME}
    errors: dict[str, str] = {}
    scan_result: dict[str, str | int] | None = None

    if request.method == "POST":
        form_data = request.form.to_dict()
        source_path = form_data.get("source_path", "").strip()
        dest_dir = form_data.get("dest_dir", "").strip()
        output_filename = form_data.get("output_filename", "").strip()

        if not source_path:
            errors["source_path"] = "Please choose a source directory."
        if not dest_dir:
            errors["dest_dir"] = "Please choose a destination directory."
        if not output_filename:
            errors["output_filename"] = "Please enter a JSON filename."

        if errors:
            return (
                render_template(
                    "scan/index.html",
                    form_data=form_data,
                    errors=errors,
                    scan_result=None,
                    recent_scans=_recent_scans(),
                ),
                400,
            )

        try:
            output_path = build_output_path(dest_dir, output_filename)
        except ValueError as exc:
            message = str(exc)
            if "Filename" in message or "filename" in message:
                errors["output_filename"] = message
            else:
                errors["dest_dir"] = message
            return (
                render_template(
                    "scan/index.html",
                    form_data=form_data,
                    errors=errors,
                    scan_result=None,
                    recent_scans=_recent_scans(),
                ),
                400,
            )

        try:
            files, saved_path = scan_and_export(source_path, output_path)
        except ValueError as exc:
            message = str(exc)
            if "write output" in message or "Output" in message:
                errors["dest_dir"] = message
            else:
                errors["source_path"] = message
            return (
                render_template(
                    "scan/index.html",
                    form_data=form_data,
                    errors=errors,
                    scan_result=None,
                    recent_scans=_recent_scans(),
                ),
                400,
            )

        resolved_source = str(Path(source_path).expanduser().resolve())
        run = ScanRun(
            source_path=resolved_source,
            output_path=str(saved_path),
            files_count=len(files),
        )
        try:
            db.session.add(run)
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            flash(
                "Files were exported, but scan history could not be saved.",
                "warning",
            )

        scan_result = {
            "files_count": len(files),
            "source_path": resolved_source,
            "output_path": str(saved_path),
        }

    return render_template(
        "scan/index.html",
        form_data=form_data,
        errors=errors,
        scan_result=scan_result,
        recent_scans=_recent_scans(),
        saved_runs_by_path=latest_runs_by_json_path(),
        active_json_paths=job_manager.active_json_paths(),
    )


@scan_bp.route("/scans/<int:scan_id>/delete", methods=["POST"])
def delete_scan(scan_id: int) -> Response:
    """Delete a recorded scan run from history."""
    run = db.get_or_404(ScanRun, scan_id)
    try:
        db.session.delete(run)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        flash("Unable to delete scan history entry.", "danger")
        return redirect(url_for("scan.scan_files"))

    flash("Scan history entry deleted.", "info")
    return redirect(url_for("scan.scan_files"))
