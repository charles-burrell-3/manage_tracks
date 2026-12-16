"""Web routes and live-progress API for Task 02 & 11 DB-backed track processing."""

from __future__ import annotations

from flask import Blueprint, Flask, current_app, jsonify, render_template, request
from sqlalchemy import select
from werkzeug.wrappers.response import Response

from manage_tracks.models import ScanRun, db
from manage_tracks.processor import (
    ProcessSummary,
    job_manager,
    latest_runs_by_scan_id,
    process_scan_run,
)
from manage_tracks.types import ProcessJobSnapshot

process_blueprint: Blueprint = Blueprint("process", __name__)


def _available_scans(limit: int = 25) -> list[ScanRun]:
    """Return previously scanned runs stored in SQLAlchemy."""
    select_statement = (
        select(ScanRun)
        .order_by(ScanRun.created_at.desc(), ScanRun.id.desc())
        .limit(limit)
    )
    return list(db.session.scalars(select_statement).all())


def _render_process_page(
    *,
    errors: dict[str, str],
    process_result: ProcessSummary | None,
) -> str:
    """Render the process page with DB-backed scan runs and active job state."""
    return render_template(
        "process/index.html",
        scans=_available_scans(),
        saved_runs_by_scan_id=latest_runs_by_scan_id(),
        active_scan_ids=job_manager.active_scan_ids(),
        errors=errors,
        process_result=process_result,
    )


def _resolve_scan_run(scan_id_raw: str) -> tuple[ScanRun | None, str | None, int]:
    """Validate ``scan_id_raw`` and fetch the corresponding ``ScanRun`` from DB."""
    if not scan_id_raw:
        return None, "Please select a scan run to process.", 400
    scan_id: int
    try:
        scan_id = int(scan_id_raw)
    except ValueError:
        return None, "Invalid scan selection.", 400
    scan_record: ScanRun | None = db.session.get(ScanRun, scan_id)
    if scan_record is None:
        return None, "Selected scan record was not found.", 404
    return scan_record, None, 200


@process_blueprint.route("/api/process/start", methods=["POST"])
def start_process_job() -> tuple[Response, int]:
    """Start a background processing job for a DB-stored ScanRun."""
    request_payload: dict[str, object] = request.get_json(silent=True) or {}
    scan_id_raw: str = str(request_payload.get("scan_id", "")).strip()

    scan_record: ScanRun | None
    error_message: str | None
    status_code: int
    scan_record, error_message, status_code = _resolve_scan_run(scan_id_raw)
    if error_message or scan_record is None:
        return jsonify({"error": error_message}), status_code

    run_async: bool = not bool(current_app.config.get("TESTING", False))
    flask_app: Flask = current_app._get_current_object()  # type: ignore[attr-defined]
    try:
        job_snapshot: ProcessJobSnapshot = job_manager.start_scan_job(
            flask_app, scan_record.id, run_async=run_async
        )
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    return jsonify(job_snapshot), 202


@process_blueprint.route("/api/process/status/<job_id>", methods=["GET"])
def process_job_status(job_id: str) -> Response | tuple[Response, int]:
    """Return live progress for a running or completed processing job."""
    job_snapshot: ProcessJobSnapshot | None = job_manager.get_job(job_id)
    if job_snapshot is None:
        return jsonify({"error": "Processing job not found."}), 404
    return jsonify(job_snapshot)


@process_blueprint.route("/process", methods=["GET", "POST"])
def process_tracks() -> str | tuple[str, int]:
    """Allow starting track processing for DB-stored scan runs."""
    errors: dict[str, str] = {}
    process_result: ProcessSummary | None = None

    if request.method == "POST":
        scan_id_raw: str = request.form.get("scan_id", "").strip()
        scan_record: ScanRun | None
        error_message: str | None
        status_code: int
        scan_record, error_message, status_code = _resolve_scan_run(scan_id_raw)
        if error_message or scan_record is None:
            errors["scan_id"] = error_message or "Invalid request."
            return (
                _render_process_page(errors=errors, process_result=None),
                status_code,
            )
        try:
            process_result = process_scan_run(scan_record)
        except ValueError as error:
            errors["scan_id"] = str(error)
            return (
                _render_process_page(errors=errors, process_result=None),
                400,
            )

    return _render_process_page(errors=errors, process_result=process_result)
