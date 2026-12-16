"""Web routes for Task 06 & 09: golden-track copy planning and folder execution."""

from __future__ import annotations

from flask import Blueprint, flash, redirect, render_template, request, url_for
from sqlalchemy import select
from werkzeug.wrappers.response import Response

from manage_tracks.copy_planner import (
    build_copy_plan_report,
    execute_directory_plan,
    plan_golden_copy,
)
from manage_tracks.models import ProcessRun, ProcessRunTrack, db
from manage_tracks.types import CopyPlanReportData, DirectoryExecutionStatistics

copy_blueprint: Blueprint = Blueprint("copy", __name__, url_prefix="/copy")


def _runs_with_golden_counts() -> list[dict[str, object]]:
    """Return processed runs with their golden and planned track counts."""
    select_statement = select(ProcessRun).order_by(
        ProcessRun.created_at.desc(), ProcessRun.id.desc()
    )
    process_runs: list[ProcessRun] = list(db.session.scalars(select_statement).all())
    run_items: list[dict[str, object]] = []

    for process_run in process_runs:
        golden_tracks: list[ProcessRunTrack] = [
            run_track for run_track in process_run.tracks if run_track.is_golden
        ]
        planned_count: int = sum(
            1 for run_track in golden_tracks if run_track.destination_path
        )
        run_items.append(
            {
                "run": process_run,
                "golden_count": len(golden_tracks),
                "planned_count": planned_count,
            }
        )
    return run_items


def _render_copy_planner_page(
    *,
    run_items: list[dict[str, object]],
    form_data: dict[str, str],
    errors: dict[str, str],
) -> str:
    """Render the Task 06 copy planner selection form."""
    return render_template(
        "copy/index.html",
        run_items=run_items,
        form_data=form_data,
        errors=errors,
    )


@copy_blueprint.route("/", methods=["GET", "POST"])
def copy_planner() -> str | tuple[str, int] | Response:
    """Prompt for a deduplicated run and destination folder, save plan, show report."""
    run_items: list[dict[str, object]] = _runs_with_golden_counts()
    form_data: dict[str, str] = {}
    errors: dict[str, str] = {}

    if request.method == "POST":
        form_data = request.form.to_dict()
        run_id_raw: str = form_data.get("run_id", "").strip()
        destination_directory: str = form_data.get("dest_dir", "").strip()

        if not run_id_raw:
            errors["run_id"] = "Please select a deduplicated run."
        if not destination_directory:
            errors["dest_dir"] = "Please choose a destination folder."

        if errors:
            return (
                _render_copy_planner_page(
                    run_items=run_items, form_data=form_data, errors=errors
                ),
                400,
            )

        run_id: int
        try:
            run_id = int(run_id_raw)
        except ValueError:
            errors["run_id"] = "Invalid run selection."
            return (
                _render_copy_planner_page(
                    run_items=run_items, form_data=form_data, errors=errors
                ),
                400,
            )

        process_run: ProcessRun | None = db.session.get(ProcessRun, run_id)
        if process_run is None:
            errors["run_id"] = "Selected run was not found."
            return (
                _render_copy_planner_page(
                    run_items=run_items, form_data=form_data, errors=errors
                ),
                404,
            )

        report: CopyPlanReportData
        try:
            report = plan_golden_copy(process_run, destination_directory)
        except ValueError as error:
            error_message: str = str(error)
            if "golden" in error_message.lower():
                errors["run_id"] = error_message
            else:
                errors["dest_dir"] = error_message
            return (
                _render_copy_planner_page(
                    run_items=run_items, form_data=form_data, errors=errors
                ),
                400,
            )

        flash(
            f"Saved copy plan for {report['total_planned']} golden tracks "
            "(no files copied yet).",
            "success",
        )
        return redirect(url_for("copy.copy_report", run_id=process_run.id))

    selected_run_id: str = request.args.get("run_id", "").strip()
    if selected_run_id:
        form_data["run_id"] = selected_run_id

    return _render_copy_planner_page(
        run_items=run_items, form_data=form_data, errors=errors
    )


@copy_blueprint.route("/<int:run_id>")
def copy_report(run_id: int) -> str:
    """Present the outer Copy Plan Report page hosting the report in an iframe."""
    process_run: ProcessRun = db.get_or_404(ProcessRun, run_id)
    report: CopyPlanReportData = build_copy_plan_report(process_run)
    return render_template("copy/report.html", report=report)


@copy_blueprint.route("/<int:run_id>/frame")
def copy_report_frame(run_id: int) -> str:
    """Render the compact Artist -> Release -> Disc -> [tracks] report in an iframe."""
    process_run: ProcessRun = db.get_or_404(ProcessRun, run_id)
    report: CopyPlanReportData = build_copy_plan_report(process_run)
    return render_template("copy/report_frame.html", report=report)


@copy_blueprint.route("/<int:run_id>/execute-plan", methods=["POST"])
def execute_copy_directory_plan(run_id: int) -> Response:
    """Execute the planned directory structure on disk without copying any files."""
    process_run: ProcessRun = db.get_or_404(ProcessRun, run_id)
    try:
        execution_stats: DirectoryExecutionStatistics = execute_directory_plan(
            process_run
        )
    except ValueError as error:
        flash(str(error), "danger")
    else:
        flash(
            f"Directory plan executed: created {execution_stats['created_count']} "
            f"folders ({execution_stats['existing_count']} already existed). "
            "No audio files were copied.",
            "success",
        )
    return redirect(url_for("copy.copy_report", run_id=process_run.id))
