"""Web routes and live-sync API for Task 13: Apple Music Favorite Statuses view."""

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
from werkzeug.wrappers.response import Response

from manage_tracks.itunes_favorites import (
    STATUS_LABELS,
    build_favorites_report,
    favorite_sync_manager,
    sync_itunes_favorites,
)
from manage_tracks.types import FavoritesReportData, FavoriteSyncJobSnapshot

favorites_blueprint: Blueprint = Blueprint(
    "favorites", __name__, url_prefix="/favorites"
)


def _normalize_status_filter(raw_status: str) -> str:
    """Validate the ``status`` query param, defaulting unknown values to ``all``."""
    cleaned: str = raw_status.strip().lower()
    if cleaned in STATUS_LABELS:
        return cleaned
    return "all"


@favorites_blueprint.route("/")
def favorites_report() -> str:
    """Render the outer Favorite Statuses view with overview + song listings."""
    status_filter: str = _normalize_status_filter(request.args.get("status", "all"))
    report: FavoritesReportData = build_favorites_report(status_filter=status_filter)
    return render_template(
        "favorites/index.html",
        report=report,
        status_filter=status_filter,
        active_sync_job=favorite_sync_manager.active_job(),
    )


@favorites_blueprint.route("/frame")
def favorites_report_frame() -> str:
    """Render the compact I-Frame body with Favorite Status Overview and Song List."""
    status_filter: str = _normalize_status_filter(request.args.get("status", "all"))
    report: FavoritesReportData = build_favorites_report(status_filter=status_filter)
    return render_template(
        "favorites/report_frame.html",
        report=report,
        status_filter=status_filter,
    )


@favorites_blueprint.route("/api/sync/start", methods=["POST"])
def start_favorites_sync() -> tuple[Response, int]:
    """Start (or attach to) a background Apple Music favorites sync job."""
    run_async: bool = not bool(current_app.config.get("TESTING", False))
    flask_app: Flask = current_app._get_current_object()  # type: ignore[attr-defined]
    snapshot: FavoriteSyncJobSnapshot = favorite_sync_manager.start_sync_job(
        flask_app, run_async=run_async
    )
    return jsonify(snapshot), 202


@favorites_blueprint.route("/api/sync/status/<job_id>", methods=["GET"])
def favorites_sync_status(job_id: str) -> Response | tuple[Response, int]:
    """Return live progress for a running or completed favorites sync job."""
    snapshot: FavoriteSyncJobSnapshot | None = favorite_sync_manager.get_job(job_id)
    if snapshot is None:
        return jsonify({"error": "Favorites sync job not found."}), 404
    return jsonify(snapshot)


@favorites_blueprint.route("/sync", methods=["POST"])
def sync_favorites() -> Response:
    """Fallback non-JS form handler to sync Apple Music favorite statuses."""
    status_filter: str = _normalize_status_filter(request.form.get("status", "all"))
    try:
        synced_count: int = sync_itunes_favorites()
        noun: str = "song" if synced_count == 1 else "songs"
        flash(
            f"Synced {synced_count} {noun} from Apple Music.",
            "success",
        )
    except ValueError as error:
        flash(str(error), "danger")

    if status_filter != "all":
        return redirect(url_for("favorites.favorites_report", status=status_filter))
    return redirect(url_for("favorites.favorites_report"))
