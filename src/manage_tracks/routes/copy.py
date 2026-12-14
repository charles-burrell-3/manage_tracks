"""Web routes for Task 06: golden-track copy folder planning and preview report."""

from __future__ import annotations

from flask import Blueprint, flash, redirect, render_template, request, url_for
from sqlalchemy import select
from werkzeug.wrappers.response import Response

from manage_tracks.copy_planner import (
    build_copy_plan_report,
    execute_directory_plan,
    plan_golden_copy,
)
from manage_tracks.models import ProcessRun, db

copy_bp = Blueprint("copy", __name__, url_prefix="/copy")


def _runs_with_golden_counts() -> list[dict[str, object]]:
    """Return processed runs with their golden and planned track counts."""
    runs = db.session.scalars(
        select(ProcessRun).order_by(ProcessRun.created_at.desc(), ProcessRun.id.desc())
    ).all()
    items: list[dict[str, object]] = []
    for run in runs:
        golden = [t for t in run.tracks if t.is_golden]
        planned = sum(1 for t in golden if t.destination_path)
        items.append(
            {
                "run": run,
                "golden_count": len(golden),
                "planned_count": planned,
            }
        )
    return items


@copy_bp.route("/", methods=["GET", "POST"])
def copy_planner() -> str | tuple[str, int] | Response:
    """Prompt for a deduplicated run and destination folder, save plan, show report."""
    run_items = _runs_with_golden_counts()
    form_data: dict[str, str] = {}
    errors: dict[str, str] = {}

    if request.method == "POST":
        form_data = request.form.to_dict()
        run_id_raw = form_data.get("run_id", "").strip()
        dest_dir = form_data.get("dest_dir", "").strip()

        if not run_id_raw:
            errors["run_id"] = "Please select a deduplicated run."
        if not dest_dir:
            errors["dest_dir"] = "Please choose a destination folder."

        if errors:
            return (
                render_template(
                    "copy/index.html",
                    run_items=run_items,
                    form_data=form_data,
                    errors=errors,
                ),
                400,
            )

        try:
            run_id = int(run_id_raw)
        except ValueError:
            errors["run_id"] = "Invalid run selection."
            return (
                render_template(
                    "copy/index.html",
                    run_items=run_items,
                    form_data=form_data,
                    errors=errors,
                ),
                400,
            )

        run = db.session.get(ProcessRun, run_id)
        if run is None:
            errors["run_id"] = "Selected run was not found."
            return (
                render_template(
                    "copy/index.html",
                    run_items=run_items,
                    form_data=form_data,
                    errors=errors,
                ),
                404,
            )

        try:
            report = plan_golden_copy(run, dest_dir)
        except ValueError as exc:
            message = str(exc)
            if "golden" in message.lower():
                errors["run_id"] = message
            else:
                errors["dest_dir"] = message
            return (
                render_template(
                    "copy/index.html",
                    run_items=run_items,
                    form_data=form_data,
                    errors=errors,
                ),
                400,
            )

        flash(
            f"Saved copy plan for {report['total_planned']} golden tracks "
            f"(no files copied yet).",
            "success",
        )
        return redirect(url_for("copy.copy_report", run_id=run.id))

    selected_run_id = request.args.get("run_id", "").strip()
    if selected_run_id:
        form_data["run_id"] = selected_run_id

    return render_template(
        "copy/index.html",
        run_items=run_items,
        form_data=form_data,
        errors=errors,
    )


@copy_bp.route("/<int:run_id>")
def copy_report(run_id: int) -> str:
    """Present the outer Copy Plan Report page hosting the report in an iframe."""
    run = db.get_or_404(ProcessRun, run_id)
    report = build_copy_plan_report(run)
    return render_template("copy/report.html", report=report)


@copy_bp.route("/<int:run_id>/frame")
def copy_report_frame(run_id: int) -> str:
    """Render the compact Artist -> Release -> Disc -> [tracks] report in an iframe."""
    run = db.get_or_404(ProcessRun, run_id)
    report = build_copy_plan_report(run)
    return render_template("copy/report_frame.html", report=report)


@copy_bp.route("/<int:run_id>/execute-plan", methods=["POST"])
def execute_copy_directory_plan(run_id: int) -> Response:
    """Execute the planned directory structure on disk without copying any files."""
    run = db.get_or_404(ProcessRun, run_id)
    try:
        stats = execute_directory_plan(run)
    except ValueError as exc:
        flash(str(exc), "danger")
    else:
        flash(
            f"Directory plan executed: created {stats['created_count']} folders "
            f"({stats['existing_count']} already existed). No audio files were copied.",
            "success",
        )
    return redirect(url_for("copy.copy_report", run_id=run.id))
