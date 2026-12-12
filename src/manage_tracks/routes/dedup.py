"""Web routes for Task 05: run selection for deduplication and golden-track reports."""

from __future__ import annotations

from flask import Blueprint, flash, redirect, render_template, request, url_for
from sqlalchemy import select
from werkzeug.wrappers.response import Response

from manage_tracks.deduplication import build_dedup_report, deduplicate_run
from manage_tracks.models import ProcessRun, db

dedup_bp = Blueprint("dedup", __name__, url_prefix="/dedup")


@dedup_bp.route("/")
def select_run() -> str:
    """Allow the user to select a processed run for deduplication processing."""
    runs = db.session.scalars(
        select(ProcessRun).order_by(ProcessRun.created_at.desc(), ProcessRun.id.desc())
    ).all()

    run_cards = []
    for run in runs:
        golden_count = sum(1 for t in run.tracks if t.is_golden)
        unique_hashes = len({t.track_hash for t in run.tracks})
        duplicate_potential = len(run.tracks) - unique_hashes
        run_cards.append(
            {
                "run": run,
                "track_count": len(run.tracks),
                "unique_hashes": unique_hashes,
                "duplicate_potential": duplicate_potential,
                "golden_count": golden_count,
            }
        )

    return render_template("dedup/index.html", run_cards=run_cards)


@dedup_bp.route("/run", methods=["POST"])
def run_deduplication() -> Response:
    """Run deduplication on the selected ProcessRun and redirect to its report."""
    run_id_raw = request.form.get("run_id", "").strip()
    if not run_id_raw:
        flash("Please select a run to deduplicate.", "warning")
        return redirect(url_for("dedup.select_run"))

    try:
        run_id = int(run_id_raw)
    except ValueError:
        flash("Invalid run selection.", "danger")
        return redirect(url_for("dedup.select_run"))

    run = db.session.get(ProcessRun, run_id)
    if run is None:
        flash("Selected run was not found.", "danger")
        return redirect(url_for("dedup.select_run"))

    try:
        report = deduplicate_run(run)
    except ValueError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("dedup.select_run"))

    flash(
        f"Deduplication complete for Run #{run.id}: "
        f"{report['golden_count']} golden tracks, "
        f"{report['duplicate_count']} duplicates across "
        f"{report['clash_group_count']} clashing hash groups.",
        "success",
    )
    return redirect(url_for("dedup.dedup_report", run_id=run.id))


def _render_dedup_report(run_id: int, template_name: str) -> str:
    """Shared helper to render either the outer dedup report or its iframe."""
    run = db.get_or_404(ProcessRun, run_id)
    report = build_dedup_report(run)
    filter_mode = request.args.get("filter", "all").strip().lower()

    groups = report["groups"]
    if filter_mode == "clashes":
        groups = [g for g in groups if g["is_clash"]]
    elif filter_mode == "golden":
        groups = [
            {**g, "tracks": [t for t in g["tracks"] if t.is_golden]}
            for g in groups
            if g["golden_track"] is not None
        ]

    return render_template(
        template_name,
        report=report,
        groups=groups,
        filter_mode=filter_mode,
    )


@dedup_bp.route("/<int:run_id>")
def dedup_report(run_id: int) -> str:
    """Display the outer Deduplication Report page hosting the report in an iframe."""
    return _render_dedup_report(run_id, "dedup/report.html")


@dedup_bp.route("/<int:run_id>/frame")
def dedup_report_frame(run_id: int) -> str:
    """Render the compact Deduplication Report inside an iframe."""
    return _render_dedup_report(run_id, "dedup/report_frame.html")
