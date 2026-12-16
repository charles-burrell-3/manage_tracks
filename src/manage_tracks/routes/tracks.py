"""Track management CRUD routes."""

from __future__ import annotations

from flask import Blueprint, flash, redirect, render_template, request, url_for
from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.wrappers.response import Response

from manage_tracks.genres import get_existing_genres
from manage_tracks.models import Track, db

tracks_blueprint: Blueprint = Blueprint("tracks", __name__)


def _parse_track_form(
    form_data: dict[str, str],
) -> tuple[dict[str, str | int | None], dict[str, str]]:
    """Validate and normalize submitted track form fields."""
    title: str = form_data.get("title", "").strip()
    artist: str = form_data.get("artist", "").strip()
    album: str | None = form_data.get("album", "").strip() or None
    genre: str | None = form_data.get("genre", "").strip() or None
    duration_raw: str = form_data.get("duration_seconds", "").strip()
    file_location: str | None = form_data.get("file_location", "").strip() or None
    notes: str | None = form_data.get("notes", "").strip() or None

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

    cleaned_fields: dict[str, str | int | None] = {
        "title": title,
        "artist": artist,
        "album": album,
        "genre": genre,
        "duration_seconds": duration_seconds,
        "file_location": file_location,
        "notes": notes,
    }
    return cleaned_fields, errors


def _render_track_form(
    *,
    mode: str,
    form_data: dict[str, str],
    errors: dict[str, str],
    track: Track | None = None,
) -> str:
    """Render the shared track create/edit form with existing genre autocomplete."""
    return render_template(
        "tracks/form.html",
        mode=mode,
        track=track,
        form_data=form_data,
        errors=errors,
        existing_genres=get_existing_genres(),
    )


@tracks_blueprint.route("/tracks")
def list_tracks() -> str:
    """Display all tracks with optional search filtering."""
    search_query: str = request.args.get("q", "").strip()
    select_statement = select(Track).order_by(Track.updated_at.desc(), Track.id.desc())

    if search_query:
        like_pattern: str = f"%{search_query}%"
        select_statement = select_statement.where(
            or_(
                Track.title.ilike(like_pattern),
                Track.artist.ilike(like_pattern),
                Track.album.ilike(like_pattern),
                Track.genre.ilike(like_pattern),
                Track.file_location.ilike(like_pattern),
            )
        )

    matched_tracks: list[Track] = list(db.session.scalars(select_statement).all())
    return render_template(
        "tracks/list.html", tracks=matched_tracks, query_text=search_query
    )


@tracks_blueprint.route("/tracks/new", methods=["GET", "POST"])
def create_track() -> str | tuple[str, int] | Response:
    """Create a new track."""
    if request.method == "POST":
        form_values: dict[str, str] = request.form.to_dict()
        cleaned_fields: dict[str, str | int | None]
        errors: dict[str, str]
        cleaned_fields, errors = _parse_track_form(form_values)
        if errors:
            return (
                _render_track_form(mode="create", form_data=form_values, errors=errors),
                400,
            )

        new_track: Track = Track(**cleaned_fields)
        try:
            db.session.add(new_track)
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            flash("Unable to save track due to a database error.", "danger")
            return (
                _render_track_form(mode="create", form_data=form_values, errors={}),
                500,
            )

        flash(f'Track "{new_track.title}" created successfully.', "success")
        return redirect(url_for("tracks.list_tracks"))

    return _render_track_form(mode="create", form_data={}, errors={})


@tracks_blueprint.route("/tracks/<int:track_id>")
def detail_track(track_id: int) -> str:
    """Display details for a single track."""
    track_record: Track = db.get_or_404(Track, track_id)
    return render_template("tracks/detail.html", track=track_record)


@tracks_blueprint.route("/tracks/<int:track_id>/edit", methods=["GET", "POST"])
def edit_track(track_id: int) -> str | tuple[str, int] | Response:
    """Edit an existing track."""
    track_record: Track = db.get_or_404(Track, track_id)

    if request.method == "POST":
        form_values: dict[str, str] = request.form.to_dict()
        cleaned_fields: dict[str, str | int | None]
        errors: dict[str, str]
        cleaned_fields, errors = _parse_track_form(form_values)
        if errors:
            return (
                _render_track_form(
                    mode="edit",
                    track=track_record,
                    form_data=form_values,
                    errors=errors,
                ),
                400,
            )

        track_record.title = str(cleaned_fields["title"])
        track_record.artist = str(cleaned_fields["artist"])
        track_record.album = (
            cleaned_fields["album"]
            if isinstance(cleaned_fields["album"], str)
            else None
        )
        track_record.genre = (
            cleaned_fields["genre"]
            if isinstance(cleaned_fields["genre"], str)
            else None
        )
        track_record.duration_seconds = (
            cleaned_fields["duration_seconds"]
            if isinstance(cleaned_fields["duration_seconds"], int)
            else None
        )
        track_record.file_location = (
            cleaned_fields["file_location"]
            if isinstance(cleaned_fields["file_location"], str)
            else None
        )
        track_record.notes = (
            cleaned_fields["notes"]
            if isinstance(cleaned_fields["notes"], str)
            else None
        )

        try:
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            flash("Unable to update track due to a database error.", "danger")
            return (
                _render_track_form(
                    mode="edit",
                    track=track_record,
                    form_data=form_values,
                    errors={},
                ),
                500,
            )

        flash(f'Track "{track_record.title}" updated successfully.', "success")
        return redirect(url_for("tracks.detail_track", track_id=track_record.id))

    initial_form_values: dict[str, str] = {
        "title": track_record.title,
        "artist": track_record.artist,
        "album": track_record.album or "",
        "genre": track_record.genre or "",
        "duration_seconds": (
            ""
            if track_record.duration_seconds is None
            else str(track_record.duration_seconds)
        ),
        "file_location": track_record.file_location or "",
        "notes": track_record.notes or "",
    }
    return _render_track_form(
        mode="edit",
        track=track_record,
        form_data=initial_form_values,
        errors={},
    )


@tracks_blueprint.route("/tracks/<int:track_id>/delete", methods=["POST"])
def delete_track(track_id: int) -> Response:
    """Delete a track."""
    track_record: Track = db.get_or_404(Track, track_id)
    track_title: str = track_record.title
    try:
        db.session.delete(track_record)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        flash("Unable to delete track due to a database error.", "danger")
        return redirect(url_for("tracks.detail_track", track_id=track_id))

    flash(f'Track "{track_title}" deleted.', "warning")
    return redirect(url_for("tracks.list_tracks"))
