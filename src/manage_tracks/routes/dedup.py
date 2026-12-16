"""Web routes for Task 05: run selection for deduplication and golden-track reports."""

from __future__ import annotations

from flask import Blueprint, flash, redirect, render_template, request, url_for
from sqlalchemy import select
from werkzeug.wrappers.response import Response

from manage_tracks.deduplication import build_dedup_report, deduplicate_run
from manage_tracks.models import ProcessRun, db
from manage_tracks.types import DeduplicationGroup, DeduplicationReportData

dedup_blueprint: Blueprint = Blueprint("dedup", __name__, url_prefix="/dedup")


@dedup_blueprint.route("/")
def select_run() -> str:
    """Allow the user to select a processed run for deduplication processing."""
    select_statement = select(ProcessRun).order_by(
        ProcessRun.created_at.desc(), ProcessRun.id.desc()
    )
    process_runs: list[ProcessRun] = list(db.session.scalars(select_statement).all())

    run_cards: list[dict[str, object]] = []
    for process_run in process_runs:
        golden_count: int = sum(
            1 for run_track in process_run.tracks if run_track.is_golden
        )
        unique_hash_count: int = len(
            {run_track.track_hash for run_track in process_run.tracks}
        )
        duplicate_potential: int = len(process_run.tracks) - unique_hash_count
        run_cards.append(
            {
                "run": process_run,
                "track_count": len(process_run.tracks),
                "unique_hashes": unique_hash_count,
                "duplicate_potential": duplicate_potential,
                "golden_count": golden_count,
            }
        )

    return render_template("dedup/index.html", run_cards=run_cards)


@dedup_blueprint.route("/run", methods=["POST"])
def run_deduplication() -> Response:
    """Run deduplication on the selected ProcessRun and redirect to its report."""
    run_id_raw: str = request.form.get("run_id", "").strip()
    if not run_id_raw:
        flash("Please select a run to deduplicate.", "warning")
        return redirect(url_for("dedup.select_run"))

    run_id: int
    try:
        run_id = int(run_id_raw)
    except ValueError:
        flash("Invalid run selection.", "danger")
        return redirect(url_for("dedup.select_run"))

    process_run: ProcessRun | None = db.session.get(ProcessRun, run_id)
    if process_run is None:
        flash("Selected run was not found.", "danger")
        return redirect(url_for("dedup.select_run"))

    report: DeduplicationReportData
    try:
        report = deduplicate_run(process_run)
    except ValueError as error:
        flash(str(error), "danger")
        return redirect(url_for("dedup.select_run"))

    flash(
        f"Deduplication complete for Run #{process_run.id}: "
        f"{report['golden_count']} golden tracks, "
        f"{report['duplicate_count']} duplicates across "
        f"{report['clash_group_count']} clashing hash groups.",
        "success",
    )
    return redirect(url_for("dedup.dedup_report", run_id=process_run.id))


def _render_dedup_report(run_id: int, template_name: str) -> str:
    """Shared helper to render either the outer dedup report or its iframe."""
    process_run: ProcessRun = db.get_or_404(ProcessRun, run_id)
    report: DeduplicationReportData = build_dedup_report(process_run)
    filter_mode: str = request.args.get("filter", "all").strip().lower()

    filtered_groups: list[DeduplicationGroup] = report["groups"]
    if filter_mode == "clashes":
        filtered_groups = [group for group in filtered_groups if group["is_clash"]]
    elif filter_mode == "golden":
        filtered_groups = [
            {
                **group,
                "tracks": [
                    run_track for run_track in group["tracks"] if run_track.is_golden
                ],
            }
            for group in filtered_groups
            if group["golden_track"] is not None
        ]

    return render_template(
        template_name,
        report=report,
        groups=filtered_groups,
        filter_mode=filter_mode,
    )


@dedup_blueprint.route("/<int:run_id>")
def dedup_report(run_id: int) -> str:
    """Display the outer Deduplication Report page hosting the report in an iframe."""
    return _render_dedup_report(run_id, "dedup/report.html")


@dedup_blueprint.route("/<int:run_id>/frame")
def dedup_report_frame(run_id: int) -> str:
    """Render the compact Deduplication Report inside an iframe."""
    return _render_dedup_report(run_id, "dedup/report_frame.html")
