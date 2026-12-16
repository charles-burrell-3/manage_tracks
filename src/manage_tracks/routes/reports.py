"""Web routes for Task 03 & 07: processed-run artist reports and global genre cache."""

from __future__ import annotations

from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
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
from manage_tracks.models import ArtistGenre, LookupGenreRule, ProcessRun, db
from manage_tracks.types import (
    GenreLookupStatistics,
    RunArtistRow,
    RunReportData,
    RunTrackRow,
)

reports_blueprint: Blueprint = Blueprint("reports", __name__, url_prefix="/reports")


def _safe_next_url(next_url: str | None, fallback: str) -> str:
    """Allow only local relative redirects to prevent open redirects."""
    if next_url and next_url.startswith("/") and not next_url.startswith("//"):
        return next_url
    return fallback


@reports_blueprint.route("/")
def list_reports() -> str:
    """List all processed runs with artist and unknown-genre counts."""
    cache_by_artist: dict[str, ArtistGenre] = sync_artist_genre_cache()
    select_statement = select(ProcessRun).order_by(
        ProcessRun.created_at.desc(), ProcessRun.id.desc()
    )
    process_runs: list[ProcessRun] = list(db.session.scalars(select_statement).all())

    run_summaries: list[dict[str, object]] = []
    for process_run in process_runs:
        unknown_in_run: int = sum(
            1
            for artist_summary in process_run.artists
            if (
                cache_by_artist.get(artist_summary.artist) is None
                or cache_by_artist[artist_summary.artist].genre.strip().lower()
                == UNKNOWN_GENRE
            )
        )
        run_summaries.append(
            {
                "run": process_run,
                "artist_count": len(process_run.artists),
                "unknown_count": unknown_in_run,
            }
        )

    total_cached: int = len(cache_by_artist)
    total_unknown: int = sum(
        1
        for entry in cache_by_artist.values()
        if entry.genre.strip().lower() == UNKNOWN_GENRE
    )

    return render_template(
        "reports/list.html",
        run_summaries=run_summaries,
        total_cached=total_cached,
        total_unknown=total_unknown,
    )


def _render_run_report(run_id: int, template_name: str) -> str:
    """Shared helper to render either the outer report page or its iframe content."""
    process_run: ProcessRun = db.get_or_404(ProcessRun, run_id)
    report: RunReportData = build_run_report(process_run)
    filter_mode: str = request.args.get("filter", "all").strip().lower()

    filtered_artists: list[RunArtistRow] = report["artists"]
    filtered_tracks: list[RunTrackRow] = report["tracks"]
    if filter_mode == "unknown":
        filtered_artists = [row for row in filtered_artists if row["is_unknown"]]
        allowed_artists: set[str] = {row["artist"] for row in filtered_artists}
        filtered_tracks = [
            track_row
            for track_row in filtered_tracks
            if track_row["artist"] in allowed_artists
        ]
    elif filter_mode == "lookup":
        filtered_artists = [
            row for row in filtered_artists if row["is_lookup_eligible"]
        ]
        allowed_artists = {row["artist"] for row in filtered_artists}
        filtered_tracks = [
            track_row
            for track_row in filtered_tracks
            if track_row["artist"] in allowed_artists
        ]

    return render_template(
        template_name,
        report=report,
        artists=filtered_artists,
        tracks=filtered_tracks,
        filter_mode=filter_mode,
        existing_genres=get_existing_genres(),
        lookup_rules=list_lookup_genre_rules(),
    )


@reports_blueprint.route("/<int:run_id>")
def run_report(run_id: int) -> str:
    """Display the outer Run Report page hosting the report in an iframe."""
    return _render_run_report(run_id, "reports/detail.html")


@reports_blueprint.route("/<int:run_id>/frame")
def run_report_frame(run_id: int) -> str:
    """Render the compact, scrollable Run Report inside an iframe."""
    return _render_run_report(run_id, "reports/detail_frame.html")


@reports_blueprint.route("/<int:run_id>/delete", methods=["POST"])
def delete_run_report(run_id: int) -> Response:
    """Delete a saved processed run report and its grouped artist/track rows."""
    process_run: ProcessRun = db.get_or_404(ProcessRun, run_id)
    run_label: str = process_run.display_label
    try:
        db.session.delete(process_run)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        flash(
            f"Unable to delete run report #{run_id} due to a database error.", "danger"
        )
        return redirect(url_for("reports.list_reports"))

    flash(f'Deleted run report #{run_id} ("{run_label}").', "info")
    return redirect(url_for("reports.list_reports"))


@reports_blueprint.route("/genres")
def genre_cache() -> str:
    """Display the global artist genre cache shared across all runs."""
    sync_artist_genre_cache()
    filter_mode: str = request.args.get("filter", "all").strip().lower()
    cached_entries: list[ArtistGenre] = list(
        db.session.scalars(select(ArtistGenre).order_by(ArtistGenre.artist.asc())).all()
    )
    lookup_rules: list[LookupGenreRule] = list_lookup_genre_rules()
    flagged_genre_names: set[str] = {
        rule.genre_name.strip().lower() for rule in lookup_rules
    }

    unknown_count: int = sum(
        1 for entry in cached_entries if entry.genre.strip().lower() == UNKNOWN_GENRE
    )
    lookup_eligible_count: int = sum(
        1
        for entry in cached_entries
        if entry.genre.strip().lower() == UNKNOWN_GENRE
        or entry.genre.strip().lower() in flagged_genre_names
    )

    displayed_entries: list[ArtistGenre]
    if filter_mode == "unknown":
        displayed_entries = [
            entry
            for entry in cached_entries
            if entry.genre.strip().lower() == UNKNOWN_GENRE
        ]
    elif filter_mode == "lookup":
        displayed_entries = [
            entry
            for entry in cached_entries
            if entry.genre.strip().lower() == UNKNOWN_GENRE
            or entry.genre.strip().lower() in flagged_genre_names
        ]
    else:
        displayed_entries = list(cached_entries)

    return render_template(
        "reports/genres.html",
        entries=displayed_entries,
        total_count=len(cached_entries),
        unknown_count=unknown_count,
        lookup_eligible_count=lookup_eligible_count,
        filter_mode=filter_mode,
        existing_genres=get_existing_genres(),
        lookup_rules=lookup_rules,
    )


@reports_blueprint.route("/genres/suggestions", methods=["GET"])
def genre_suggestions() -> Response:
    """Return distinct known genres as JSON for autocomplete consumers."""
    suggestions: list[str] = get_existing_genres()
    return jsonify({"genres": suggestions})


@reports_blueprint.route("/genres/sync", methods=["POST"])
def sync_genres() -> Response:
    """Refresh the global artist genre cache from all tracks in the database."""
    try:
        cache_by_artist: dict[str, ArtistGenre] = sync_artist_genre_cache()
    except ValueError as error:
        flash(str(error), "danger")
    else:
        flash(f"Global genre cache synced ({len(cache_by_artist)} artists).", "success")
    return redirect(url_for("reports.genre_cache"))


@reports_blueprint.route("/genres/update", methods=["POST"])
def update_artist_genre() -> Response:
    """Save a user-provided or edited genre for a single artist in the global cache."""
    artist_name: str = request.form.get("artist", "").strip()
    genre_name: str = request.form.get("genre", "").strip()
    next_url: str = _safe_next_url(
        request.form.get("next", "").strip(), url_for("reports.genre_cache")
    )

    try:
        updated_entry: ArtistGenre = set_artist_genre(artist_name, genre_name)
    except ValueError as error:
        flash(str(error), "danger")
    else:
        flash(
            f'Updated global genre for "{updated_entry.artist}" '
            f'to "{updated_entry.genre}".',
            "success",
        )

    return redirect(next_url)


@reports_blueprint.route("/genres/bulk-update", methods=["POST"])
def bulk_update_artist_genres() -> Response:
    """Apply mass genre edits (changed rows or selected artists) to the global cache."""
    action: str = request.form.get("action", "save_all").strip()
    next_url: str = _safe_next_url(
        request.form.get("next", "").strip(), url_for("reports.genre_cache")
    )

    pending_updates: list[tuple[str, str]] = []
    if action == "apply_selected":
        selected_artists: list[str] = [
            artist_name.strip()
            for artist_name in request.form.getlist("selected_artists")
            if artist_name.strip()
        ]
        bulk_genre: str = request.form.get("bulk_genre", "").strip()
        if not selected_artists:
            flash("Select at least one artist to apply a genre.", "warning")
            return redirect(next_url)
        if not bulk_genre:
            flash("Enter a genre to apply to the selected artists.", "warning")
            return redirect(next_url)
        pending_updates = [
            (artist_name, bulk_genre) for artist_name in selected_artists
        ]
    else:
        artist_names: list[str] = request.form.getlist("artists")
        original_genres: list[str] = request.form.getlist("original_genres")
        submitted_genres: list[str] = request.form.getlist("genres")
        for artist_name, original_genre, new_genre in zip(
            artist_names, original_genres, submitted_genres, strict=False
        ):
            cleaned_artist: str = artist_name.strip()
            cleaned_original: str = original_genre.strip()
            cleaned_new: str = new_genre.strip()
            if cleaned_artist and cleaned_new and cleaned_new != cleaned_original:
                pending_updates.append((cleaned_artist, cleaned_new))

    if not pending_updates:
        flash("No genre changes detected.", "info")
        return redirect(next_url)

    try:
        updated_count: int = bulk_set_artist_genres(pending_updates)
    except ValueError as error:
        flash(str(error), "danger")
    else:
        noun: str = "artist" if updated_count == 1 else "artists"
        flash(f"Updated global genres for {updated_count} {noun}.", "success")

    return redirect(next_url)


@reports_blueprint.route("/genres/lookup", methods=["POST"])
def auto_lookup_genres() -> Response:
    """Run best-effort genre lookup for unknown or user-listed genre artists."""
    run_id_raw: str = request.form.get("run_id", "").strip()
    next_url: str = _safe_next_url(
        request.form.get("next", "").strip(), url_for("reports.genre_cache")
    )

    scoped_artist_names: set[str] | None = None
    if run_id_raw:
        run_id: int
        try:
            run_id = int(run_id_raw)
        except ValueError:
            flash("Invalid run ID for genre lookup.", "danger")
            return redirect(next_url)
        process_run: ProcessRun | None = db.session.get(ProcessRun, run_id)
        if process_run is None:
            flash("Processed run not found.", "danger")
            return redirect(next_url)
        scoped_artist_names = {
            artist_summary.artist for artist_summary in process_run.artists
        }

    try:
        lookup_stats: GenreLookupStatistics = resolve_missing_or_listed_genres(
            artist_names=scoped_artist_names
        )
    except ValueError as error:
        flash(str(error), "danger")
    else:
        if lookup_stats["attempted"] == 0:
            flash("No unknown or auto-lookup genres needed resolution.", "info")
        else:
            flash(
                f"Auto-lookup finished: resolved {lookup_stats['resolved']} of "
                f"{lookup_stats['attempted']} artists "
                f"({lookup_stats['unresolved']} unchanged).",
                "success" if lookup_stats["resolved"] > 0 else "warning",
            )

    return redirect(next_url)


@reports_blueprint.route("/genres/lookup-rules", methods=["POST"])
def create_lookup_rule() -> Response:
    """Add a genre name to the user-provided auto-lookup list."""
    genre_name: str = request.form.get("genre_name", "").strip()
    next_url: str = _safe_next_url(
        request.form.get("next", "").strip(), url_for("reports.genre_cache")
    )
    try:
        created_rule: LookupGenreRule = add_lookup_genre_rule(genre_name)
    except ValueError as error:
        flash(str(error), "danger")
    else:
        flash(f'Added "{created_rule.genre_name}" to auto-lookup genres.', "success")
    return redirect(next_url)


@reports_blueprint.route("/genres/lookup-rules/<int:rule_id>/delete", methods=["POST"])
def remove_lookup_rule(rule_id: int) -> Response:
    """Remove a genre name from the user-provided auto-lookup list."""
    next_url: str = _safe_next_url(
        request.form.get("next", "").strip(), url_for("reports.genre_cache")
    )
    try:
        delete_lookup_genre_rule(rule_id)
    except ValueError as error:
        flash(str(error), "danger")
    else:
        flash("Removed genre from auto-lookup list.", "info")
    return redirect(next_url)
