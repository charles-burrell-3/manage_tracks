"""Web routes for Task 03: processed-run artist reports and global genre cache."""

from __future__ import annotations

from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from sqlalchemy import select
from werkzeug.wrappers.response import Response

from manage_tracks.genres import (
    UNKNOWN_GENRE,
    add_lookup_genre_rule,
    build_run_report,
    bulk_set_artist_genres,
    delete_lookup_genre_rule,
    get_existing_genres,
    list_lookup_genre_rules,
    resolve_missing_or_listed_genres,
    set_artist_genre,
    sync_artist_genre_cache,
)
from manage_tracks.models import ArtistGenre, ProcessRun, db

reports_bp = Blueprint("reports", __name__, url_prefix="/reports")


def _safe_next_url(next_url: str | None, fallback: str) -> str:
    """Allow only local relative redirects to prevent open redirects."""
    if next_url and next_url.startswith("/") and not next_url.startswith("//"):
        return next_url
    return fallback


@reports_bp.route("/")
def list_reports() -> str:
    """List all processed runs with artist and unknown-genre counts."""
    cache = sync_artist_genre_cache()
    runs = db.session.scalars(
        select(ProcessRun).order_by(ProcessRun.created_at.desc(), ProcessRun.id.desc())
    ).all()

    run_summaries = []
    for run in runs:
        unknown_in_run = sum(
            1
            for item in run.artists
            if (
                cache.get(item.artist) is None
                or cache[item.artist].genre.strip().lower() == UNKNOWN_GENRE
            )
        )
        run_summaries.append(
            {
                "run": run,
                "artist_count": len(run.artists),
                "unknown_count": unknown_in_run,
            }
        )

    total_cached = len(cache)
    total_unknown = sum(
        1 for entry in cache.values() if entry.genre.strip().lower() == UNKNOWN_GENRE
    )

    return render_template(
        "reports/list.html",
        run_summaries=run_summaries,
        total_cached=total_cached,
        total_unknown=total_unknown,
    )


def _render_run_report(run_id: int, template_name: str) -> str:
    """Shared helper to render either the outer report page or its iframe content."""
    run = db.get_or_404(ProcessRun, run_id)
    report = build_run_report(run)
    filter_mode = request.args.get("filter", "all").strip().lower()

    artists = report["artists"]
    tracks = report["tracks"]
    if filter_mode == "unknown":
        artists = [row for row in artists if row["is_unknown"]]
        allowed = {row["artist"] for row in artists}
        tracks = [t for t in tracks if t["artist"] in allowed]
    elif filter_mode == "lookup":
        artists = [row for row in artists if row["is_lookup_eligible"]]
        allowed = {row["artist"] for row in artists}
        tracks = [t for t in tracks if t["artist"] in allowed]

    return render_template(
        template_name,
        report=report,
        artists=artists,
        tracks=tracks,
        filter_mode=filter_mode,
        existing_genres=get_existing_genres(),
        lookup_rules=list_lookup_genre_rules(),
    )


@reports_bp.route("/<int:run_id>")
def run_report(run_id: int) -> str:
    """Display the outer Run Report page hosting the report in an iframe."""
    return _render_run_report(run_id, "reports/detail.html")


@reports_bp.route("/<int:run_id>/frame")
def run_report_frame(run_id: int) -> str:
    """Render the compact, scrollable Run Report inside an iframe."""
    return _render_run_report(run_id, "reports/detail_frame.html")


@reports_bp.route("/genres")
def genre_cache() -> str:
    """Display the global artist genre cache shared across all runs."""
    sync_artist_genre_cache()
    filter_mode = request.args.get("filter", "all").strip().lower()
    entries = db.session.scalars(
        select(ArtistGenre).order_by(ArtistGenre.artist.asc())
    ).all()
    lookup_rules = list_lookup_genre_rules()
    rule_names = {r.genre_name.strip().lower() for r in lookup_rules}

    unknown_count = sum(
        1 for entry in entries if entry.genre.strip().lower() == UNKNOWN_GENRE
    )
    lookup_eligible_count = sum(
        1
        for entry in entries
        if entry.genre.strip().lower() == UNKNOWN_GENRE
        or entry.genre.strip().lower() in rule_names
    )

    if filter_mode == "unknown":
        displayed = [
            entry for entry in entries if entry.genre.strip().lower() == UNKNOWN_GENRE
        ]
    elif filter_mode == "lookup":
        displayed = [
            entry
            for entry in entries
            if entry.genre.strip().lower() == UNKNOWN_GENRE
            or entry.genre.strip().lower() in rule_names
        ]
    else:
        displayed = list(entries)

    return render_template(
        "reports/genres.html",
        entries=displayed,
        total_count=len(entries),
        unknown_count=unknown_count,
        lookup_eligible_count=lookup_eligible_count,
        filter_mode=filter_mode,
        existing_genres=get_existing_genres(),
        lookup_rules=lookup_rules,
    )


@reports_bp.route("/genres/suggestions", methods=["GET"])
def genre_suggestions() -> Response:
    """Return distinct known genres as JSON for autocomplete consumers."""
    return jsonify({"genres": get_existing_genres()})


@reports_bp.route("/genres/sync", methods=["POST"])
def sync_genres() -> Response:
    """Refresh the global artist genre cache from all tracks in the database."""
    try:
        cache = sync_artist_genre_cache()
    except ValueError as exc:
        flash(str(exc), "danger")
    else:
        flash(f"Global genre cache synced ({len(cache)} artists).", "success")
    return redirect(url_for("reports.genre_cache"))


@reports_bp.route("/genres/update", methods=["POST"])
def update_artist_genre() -> Response:
    """Save a user-provided or edited genre for a single artist in the global cache."""
    artist = request.form.get("artist", "").strip()
    genre = request.form.get("genre", "").strip()
    next_url = _safe_next_url(
        request.form.get("next", "").strip(), url_for("reports.genre_cache")
    )

    try:
        entry = set_artist_genre(artist, genre)
    except ValueError as exc:
        flash(str(exc), "danger")
    else:
        flash(
            f'Updated global genre for "{entry.artist}" to "{entry.genre}".',
            "success",
        )

    return redirect(next_url)


@reports_bp.route("/genres/bulk-update", methods=["POST"])
def bulk_update_artist_genres() -> Response:
    """Apply mass genre edits (changed rows or selected artists) to the global cache."""
    action = request.form.get("action", "save_all").strip()
    next_url = _safe_next_url(
        request.form.get("next", "").strip(), url_for("reports.genre_cache")
    )

    updates: list[tuple[str, str]] = []
    if action == "apply_selected":
        selected_artists = [
            a.strip() for a in request.form.getlist("selected_artists") if a.strip()
        ]
        bulk_genre = request.form.get("bulk_genre", "").strip()
        if not selected_artists:
            flash("Select at least one artist to apply a genre.", "warning")
            return redirect(next_url)
        if not bulk_genre:
            flash("Enter a genre to apply to the selected artists.", "warning")
            return redirect(next_url)
        updates = [(artist, bulk_genre) for artist in selected_artists]
    else:
        artists = request.form.getlist("artists")
        original_genres = request.form.getlist("original_genres")
        genres = request.form.getlist("genres")
        for artist, orig, new_genre in zip(
            artists, original_genres, genres, strict=False
        ):
            clean_artist = artist.strip()
            clean_orig = orig.strip()
            clean_new = new_genre.strip()
            if clean_artist and clean_new and clean_new != clean_orig:
                updates.append((clean_artist, clean_new))

    if not updates:
        flash("No genre changes detected.", "info")
        return redirect(next_url)

    try:
        count = bulk_set_artist_genres(updates)
    except ValueError as exc:
        flash(str(exc), "danger")
    else:
        noun = "artist" if count == 1 else "artists"
        flash(f"Updated global genres for {count} {noun}.", "success")

    return redirect(next_url)


@reports_bp.route("/genres/lookup", methods=["POST"])
def auto_lookup_genres() -> Response:
    """Run best-effort genre lookup for unknown or user-listed genre artists."""
    run_id_raw = request.form.get("run_id", "").strip()
    next_url = _safe_next_url(
        request.form.get("next", "").strip(), url_for("reports.genre_cache")
    )

    artist_names: set[str] | None = None
    if run_id_raw:
        try:
            run_id = int(run_id_raw)
        except ValueError:
            flash("Invalid run ID for genre lookup.", "danger")
            return redirect(next_url)
        run = db.session.get(ProcessRun, run_id)
        if run is None:
            flash("Processed run not found.", "danger")
            return redirect(next_url)
        artist_names = {item.artist for item in run.artists}

    try:
        stats = resolve_missing_or_listed_genres(artist_names=artist_names)
    except ValueError as exc:
        flash(str(exc), "danger")
    else:
        if stats["attempted"] == 0:
            flash("No unknown or auto-lookup genres needed resolution.", "info")
        else:
            flash(
                f"Auto-lookup finished: resolved {stats['resolved']} of "
                f"{stats['attempted']} artists ({stats['unresolved']} unchanged).",
                "success" if stats["resolved"] > 0 else "warning",
            )

    return redirect(next_url)


@reports_bp.route("/genres/lookup-rules", methods=["POST"])
def create_lookup_rule() -> Response:
    """Add a genre name to the user-provided auto-lookup list."""
    genre_name = request.form.get("genre_name", "").strip()
    next_url = _safe_next_url(
        request.form.get("next", "").strip(), url_for("reports.genre_cache")
    )
    try:
        rule = add_lookup_genre_rule(genre_name)
    except ValueError as exc:
        flash(str(exc), "danger")
    else:
        flash(f'Added "{rule.genre_name}" to auto-lookup genres.', "success")
    return redirect(next_url)


@reports_bp.route("/genres/lookup-rules/<int:rule_id>/delete", methods=["POST"])
def remove_lookup_rule(rule_id: int) -> Response:
    """Remove a genre name from the user-provided auto-lookup list."""
    next_url = _safe_next_url(
        request.form.get("next", "").strip(), url_for("reports.genre_cache")
    )
    try:
        delete_lookup_genre_rule(rule_id)
    except ValueError as exc:
        flash(str(exc), "danger")
    else:
        flash("Removed genre from auto-lookup list.", "info")
    return redirect(next_url)
