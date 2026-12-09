"""Track management CRUD routes."""

from __future__ import annotations

from flask import Blueprint, flash, redirect, render_template, request, url_for
from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.wrappers.response import Response

from manage_tracks.genres import get_existing_genres
from manage_tracks.models import Track, db

tracks_bp = Blueprint("tracks", __name__)


def _parse_track_form(
    form_data: dict[str, str],
) -> tuple[dict[str, str | int | None], dict[str, str]]:
    """Validate and normalize submitted track form fields."""
    title = form_data.get("title", "").strip()
    artist = form_data.get("artist", "").strip()
    album = form_data.get("album", "").strip() or None
    genre = form_data.get("genre", "").strip() or None
    duration_raw = form_data.get("duration_seconds", "").strip()
    file_location = form_data.get("file_location", "").strip() or None
    notes = form_data.get("notes", "").strip() or None

    errors: dict[str, str] = {}
    if not title:
        errors["title"] = "Title is required."
    if not artist:
        errors["artist"] = "Artist is required."

    duration_seconds: int | None = None
    if duration_raw:
        try:
            duration_seconds = int(duration_raw)
            if duration_seconds < 0:
                errors["duration_seconds"] = "Duration must be a non-negative integer."
        except ValueError:
            errors["duration_seconds"] = "Duration must be a whole number of seconds."

    cleaned: dict[str, str | int | None] = {
        "title": title,
        "artist": artist,
        "album": album,
        "genre": genre,
        "duration_seconds": duration_seconds,
        "file_location": file_location,
        "notes": notes,
    }
    return cleaned, errors


@tracks_bp.route("/tracks")
def list_tracks() -> str:
    """Display all tracks with optional search filtering."""
    query_text = request.args.get("q", "").strip()
    stmt = select(Track).order_by(Track.updated_at.desc(), Track.id.desc())

    if query_text:
        pattern = f"%{query_text}%"
        stmt = stmt.where(
            or_(
                Track.title.ilike(pattern),
                Track.artist.ilike(pattern),
                Track.album.ilike(pattern),
                Track.genre.ilike(pattern),
                Track.file_location.ilike(pattern),
            )
        )

    tracks = db.session.scalars(stmt).all()
    return render_template("tracks/list.html", tracks=tracks, query_text=query_text)


@tracks_bp.route("/tracks/new", methods=["GET", "POST"])
def create_track() -> str | Response:
    """Create a new track."""
    if request.method == "POST":
        form_values = request.form.to_dict()
        cleaned, errors = _parse_track_form(form_values)
        if errors:
            return (
                render_template(
                    "tracks/form.html",
                    mode="create",
                    form_data=form_values,
                    errors=errors,
                    existing_genres=get_existing_genres(),
                ),
                400,
            )

        track = Track(**cleaned)
        try:
            db.session.add(track)
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            flash("Unable to save track due to a database error.", "danger")
            return (
                render_template(
                    "tracks/form.html",
                    mode="create",
                    form_data=form_values,
                    errors={},
                    existing_genres=get_existing_genres(),
                ),
                500,
            )

        flash(f'Track "{track.title}" created successfully.', "success")
        return redirect(url_for("tracks.list_tracks"))

    return render_template(
        "tracks/form.html",
        mode="create",
        form_data={},
        errors={},
        existing_genres=get_existing_genres(),
    )


@tracks_bp.route("/tracks/<int:track_id>")
def detail_track(track_id: int) -> str:
    """Display details for a single track."""
    track = db.get_or_404(Track, track_id)
    return render_template("tracks/detail.html", track=track)


@tracks_bp.route("/tracks/<int:track_id>/edit", methods=["GET", "POST"])
def edit_track(track_id: int) -> str | Response:
    """Edit an existing track."""
    track = db.get_or_404(Track, track_id)

    if request.method == "POST":
        form_values = request.form.to_dict()
        cleaned, errors = _parse_track_form(form_values)
        if errors:
            return (
                render_template(
                    "tracks/form.html",
                    mode="edit",
                    track=track,
                    form_data=form_values,
                    errors=errors,
                    existing_genres=get_existing_genres(),
                ),
                400,
            )

        track.title = str(cleaned["title"])
        track.artist = str(cleaned["artist"])
        track.album = cleaned["album"] if isinstance(cleaned["album"], str) else None
        track.genre = cleaned["genre"] if isinstance(cleaned["genre"], str) else None
        track.duration_seconds = (
            cleaned["duration_seconds"]
            if isinstance(cleaned["duration_seconds"], int)
            else None
        )
        track.file_location = (
            cleaned["file_location"]
            if isinstance(cleaned["file_location"], str)
            else None
        )
        track.notes = cleaned["notes"] if isinstance(cleaned["notes"], str) else None

        try:
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            flash("Unable to update track due to a database error.", "danger")
            return (
                render_template(
                    "tracks/form.html",
                    mode="edit",
                    track=track,
                    form_data=form_values,
                    errors={},
                    existing_genres=get_existing_genres(),
                ),
                500,
            )

        flash(f'Track "{track.title}" updated successfully.', "success")
        return redirect(url_for("tracks.detail_track", track_id=track.id))

    form_values = {
        "title": track.title,
        "artist": track.artist,
        "album": track.album or "",
        "genre": track.genre or "",
        "duration_seconds": (
            "" if track.duration_seconds is None else str(track.duration_seconds)
        ),
        "file_location": track.file_location or "",
        "notes": track.notes or "",
    }
    return render_template(
        "tracks/form.html",
        mode="edit",
        track=track,
        form_data=form_values,
        errors={},
        existing_genres=get_existing_genres(),
    )


@tracks_bp.route("/tracks/<int:track_id>/delete", methods=["POST"])
def delete_track(track_id: int) -> Response:
    """Delete a track."""
    track = db.get_or_404(Track, track_id)
    title = track.title
    try:
        db.session.delete(track)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        flash("Unable to delete track due to a database error.", "danger")
        return redirect(url_for("tracks.detail_track", track_id=track_id))

    flash(f'Track "{title}" deleted.', "warning")
    return redirect(url_for("tracks.list_tracks"))
