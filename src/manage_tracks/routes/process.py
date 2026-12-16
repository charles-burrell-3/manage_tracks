"""Web routes and live-progress API for Task 02 track processing."""

from __future__ import annotations

from flask import Blueprint, Flask, current_app, jsonify, render_template, request
from sqlalchemy import select
from werkzeug.wrappers.response import Response

from manage_tracks.models import ScanRun, db
from manage_tracks.processor import (
    ProcessSummary,
    job_manager,
    latest_runs_by_json_path,
    process_json_tracks,
)
from manage_tracks.types import ProcessJobSnapshot

process_blueprint: Blueprint = Blueprint("process", __name__)


def _available_scans(limit: int = 25) -> list[ScanRun]:
    """Return previously scanned JSON outputs stored in SQLAlchemy."""
    select_statement = (
        select(ScanRun)
        .order_by(ScanRun.created_at.desc(), ScanRun.id.desc())
        .limit(limit)
    )
    return list(db.session.scalars(select_statement).all())


def _render_process_page(
    *,
    form_data: dict[str, str],
    errors: dict[str, str],
    process_result: ProcessSummary | None,
) -> str:
    """Render the Task 02 process page with saved scan/run states."""
    return render_template(
        "process/index.html",
        scans=_available_scans(),
        saved_runs_by_path=latest_runs_by_json_path(),
        active_json_paths=job_manager.active_json_paths(),
        form_data=form_data,
        errors=errors,
        process_result=process_result,
    )


def _resolve_target_json(
    scan_id_raw: str, json_path: str
) -> tuple[str | None, str | None, int]:
    """Resolve target JSON path from either ``scan_id`` or ``json_path``."""
    if scan_id_raw:
        scan_id: int
        try:
            scan_id = int(scan_id_raw)
        except ValueError:
            return None, "Invalid scan selection.", 400
        scan_record: ScanRun | None = db.session.get(ScanRun, scan_id)
        if scan_record is None:
            return None, "Selected scan record was not found.", 404
        return scan_record.output_path, None, 200

    if not json_path:
        return None, "Please select a previous scan or enter a JSON path.", 400

    return json_path, None, 200


@process_blueprint.route("/api/process/start", methods=["POST"])
def start_process_job() -> tuple[Response, int]:
    """Start a background Task 02 processing job and return its job ID and state."""
    request_payload: dict[str, object] = request.get_json(silent=True) or {}
    scan_id_raw: str = str(request_payload.get("scan_id", "")).strip()
    json_path_raw: str = str(request_payload.get("json_path", "")).strip()

    target_json_path: str | None
    error_message: str | None
    status_code: int
    target_json_path, error_message, status_code = _resolve_target_json(
        scan_id_raw, json_path_raw
    )
    if error_message or target_json_path is None:
        return jsonify({"error": error_message}), status_code

    run_async: bool = not bool(current_app.config.get("TESTING", False))
    try:
        flask_app: Flask = current_app._get_current_object()  # type: ignore[attr-defined]
        job_snapshot: ProcessJobSnapshot = job_manager.start_job(
            flask_app, target_json_path, run_async=run_async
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
    """Allow starting Task 02 from already-scanned paths or a custom JSON file."""
    form_data: dict[str, str] = {}
    errors: dict[str, str] = {}
    process_result: ProcessSummary | None = None

    if request.method == "POST":
        form_data = request.form.to_dict()
        scan_id_raw: str = form_data.get("scan_id", "").strip()
        json_path_raw: str = form_data.get("json_path", "").strip()

        target_json_path: str | None
        error_message: str | None
        status_code: int
        target_json_path, error_message, status_code = _resolve_target_json(
            scan_id_raw, json_path_raw
        )
        if error_message or target_json_path is None:
            errors["json_path"] = error_message or "Invalid request."
            return (
                _render_process_page(
                    form_data=form_data, errors=errors, process_result=None
                ),
                status_code,
            )

        try:
            process_result = process_json_tracks(target_json_path)
        except ValueError as error:
            errors["json_path"] = str(error)
            return (
                _render_process_page(
                    form_data=form_data, errors=errors, process_result=None
                ),
                400,
            )

    return _render_process_page(
        form_data=form_data, errors=errors, process_result=process_result
    )
