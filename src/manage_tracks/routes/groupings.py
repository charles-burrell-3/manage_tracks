"""Web routes and live-sync API for Task 12: Apple Music / iTunes Groupings Report."""

from __future__ import annotations

from flask import (
    Blueprint,
    Flask,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from sqlalchemy import select
from werkzeug.wrappers.response import Response

from manage_tracks.itunes_groupings import (
    build_groupings_report,
    grouping_sync_manager,
    sync_itunes_groupings,
)
from manage_tracks.models import ProcessRun, db
from manage_tracks.types import GroupingsReportData, GroupingSyncJobSnapshot

groupings_blueprint: Blueprint = Blueprint(
    "groupings", __name__, url_prefix="/groupings"
)


def _list_process_runs() -> list[ProcessRun]:
    """Return all saved processed runs newest first for the scope selector."""
    select_statement = select(ProcessRun).order_by(
        ProcessRun.created_at.desc(), ProcessRun.id.desc()
    )
    return list(db.session.scalars(select_statement).all())


def _resolve_optional_run(run_id_raw: str) -> tuple[ProcessRun | None, bool]:
    """Resolve an optional ``run_id`` query parameter.

    Returns ``(process_run, is_valid)`` where ``is_valid`` is False only when a
    non-empty ``run_id_raw`` is malformed or does not exist.
    """
    cleaned_id: str = run_id_raw.strip()
    if not cleaned_id:
        return None, True
    run_id: int
    try:
        run_id = int(cleaned_id)
    except ValueError:
        return None, False
    process_run: ProcessRun | None = db.session.get(ProcessRun, run_id)
    return process_run, process_run is not None


@groupings_blueprint.route("/")
def groupings_report() -> str | tuple[str, int]:
    """Render the outer iTunes Groupings Report page with run scope selector."""
    run_id_raw: str = request.args.get("run_id", "")
    grouping_filter: str = request.args.get("grouping", "").strip()
    selected_run: ProcessRun | None
    is_valid: bool
    selected_run, is_valid = _resolve_optional_run(run_id_raw)
    if not is_valid:
        flash("Selected processed run was not found.", "warning")
        selected_run = None

    report: GroupingsReportData = build_groupings_report(
        selected_run, grouping_filter=grouping_filter
    )
    return render_template(
        "groupings/index.html",
        report=report,
        runs=_list_process_runs(),
        selected_run=selected_run,
        grouping_filter=grouping_filter,
        active_sync_job=grouping_sync_manager.active_job(),
    )


@groupings_blueprint.route("/frame")
def groupings_report_frame() -> str:
    """Render the compact I-Frame body for the iTunes Groupings Report."""
    run_id_raw: str = request.args.get("run_id", "")
    grouping_filter: str = request.args.get("grouping", "").strip()
    selected_run: ProcessRun | None
    _is_valid: bool
    selected_run, _is_valid = _resolve_optional_run(run_id_raw)

    report: GroupingsReportData = build_groupings_report(
        selected_run, grouping_filter=grouping_filter
    )
    return render_template(
        "groupings/report_frame.html",
        report=report,
        selected_run=selected_run,
        grouping_filter=grouping_filter,
    )


@groupings_blueprint.route("/api/sync/start", methods=["POST"])
def start_groupings_sync() -> tuple[Response, int]:
    """Start (or attach to) a background Apple Music groupings sync job."""
    run_async: bool = not bool(current_app.config.get("TESTING", False))
    flask_app: Flask = current_app._get_current_object()  # type: ignore[attr-defined]
    snapshot: GroupingSyncJobSnapshot = grouping_sync_manager.start_sync_job(
        flask_app, run_async=run_async
    )
    return jsonify(snapshot), 202


@groupings_blueprint.route("/api/sync/status/<job_id>", methods=["GET"])
def groupings_sync_status(job_id: str) -> Response | tuple[Response, int]:
    """Return live progress for a running or completed groupings sync job."""
    snapshot: GroupingSyncJobSnapshot | None = grouping_sync_manager.get_job(job_id)
    if snapshot is None:
        return jsonify({"error": "Groupings sync job not found."}), 404
    return jsonify(snapshot)


@groupings_blueprint.route("/sync", methods=["POST"])
def sync_groupings() -> Response:
    """Fallback non-JS form handler to sync Apple Music groupings synchronously."""
    run_id_raw: str = request.form.get("run_id", "").strip()
    try:
        synced_count: int = sync_itunes_groupings()
        noun: str = "track" if synced_count == 1 else "tracks"
        flash(
            f"Synced {synced_count} {noun} with groupings from Apple Music.",
            "success",
        )
    except ValueError as error:
        flash(str(error), "danger")

    if run_id_raw:
        return redirect(url_for("groupings.groupings_report", run_id=run_id_raw))
    return redirect(url_for("groupings.groupings_report"))
