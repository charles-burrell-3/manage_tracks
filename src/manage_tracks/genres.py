"""Global artist genre cache, best-effort genre lookup, and Task 03/07 run reports."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from flask import current_app
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from manage_tracks.models import ArtistGenre, LookupGenreRule, ProcessRun, Track, db
from manage_tracks.types import (
    GenreLookupStatistics,
    RunArtistRow,
    RunReportData,
    RunTrackRow,
    TopGenreEntry,
    TopGroupEntry,
    TopReleaseYearEntry,
)

UNKNOWN_GENRE: str = "unknown"
_USER_AGENT: str = "companyB/0.9 (+https://github.com/charles-burrell-3/manage_tracks)"
_LOOKUP_TIMEOUT_SECONDS: float = 5.0


def _is_unknown(genre: str | None) -> bool:
    """Return True when a genre value is missing or explicitly 'unknown'."""
    return not genre or genre.strip().lower() == UNKNOWN_GENRE


def get_genre_cache_file_path() -> Path:
    """Return the configured path to the external JSON genre cache file."""
    configured_path: object = current_app.config.get("GENRE_CACHE_FILE")
    if configured_path:
        return Path(str(configured_path)).expanduser()
    return Path(current_app.instance_path) / "genre_cache.json"


def export_genre_cache_to_json(cache_path: str | Path | None = None) -> Path:
    """Write the current DB ``ArtistGenre`` table to the external JSON cache file."""
    target_path: Path = (
        Path(cache_path).expanduser()
        if cache_path is not None
        else get_genre_cache_file_path()
    )
    cached_entries: list[ArtistGenre] = list(
        db.session.scalars(select(ArtistGenre).order_by(ArtistGenre.artist.asc())).all()
    )
    serialized_genres: dict[str, dict[str, str]] = {
        entry.artist: {"genre": entry.genre, "source": entry.source}
        for entry in cached_entries
    }
    payload: dict[str, dict[str, dict[str, str]]] = {"genres": serialized_genres}
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return target_path.resolve()


def import_genre_cache_from_json(cache_path: str | Path | None = None) -> int:
    """Load artist genres from the external JSON cache file into the DB."""
    source_path: Path = (
        Path(cache_path).expanduser()
        if cache_path is not None
        else get_genre_cache_file_path()
    )
    if not source_path.exists() or not source_path.is_file():
        return 0

    raw_payload: Any
    try:
        raw_payload = json.loads(source_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0

    if not isinstance(raw_payload, dict):
        return 0

    genres_mapping: Any = raw_payload.get("genres", raw_payload)
    if not isinstance(genres_mapping, dict):
        return 0

    existing_by_artist: dict[str, ArtistGenre] = {
        row.artist: row for row in db.session.scalars(select(ArtistGenre)).all()
    }
    imported_count: int = 0

    for raw_artist, raw_entry in genres_mapping.items():
        artist_name: str = str(raw_artist).strip()
        if not artist_name:
            continue

        genre_value: str
        source_value: str
        if isinstance(raw_entry, dict):
            genre_value = str(raw_entry.get("genre", "")).strip() or UNKNOWN_GENRE
            source_value = str(raw_entry.get("source", "cache")).strip() or "cache"
        elif isinstance(raw_entry, str):
            genre_value = raw_entry.strip() or UNKNOWN_GENRE
            source_value = "cache"
        else:
            continue

        existing_entry: ArtistGenre | None = existing_by_artist.get(artist_name)
        if existing_entry is None:
            new_entry: ArtistGenre = ArtistGenre(
                artist=artist_name, genre=genre_value, source=source_value
            )
            db.session.add(new_entry)
            existing_by_artist[artist_name] = new_entry
            imported_count += 1
        elif _is_unknown(existing_entry.genre) and not _is_unknown(genre_value):
            existing_entry.genre = genre_value
            existing_entry.source = source_value
            imported_count += 1

    if imported_count > 0:
        try:
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            return 0

    return imported_count


def init_genre_cache_file() -> Path:
    """Initialize the external JSON genre cache on app launch.

    If the JSON file does not exist, create it from the DB. If it already exists,
    hydrate the DB from it (so a fresh DB inherits cached genres) and sync back.
    """
    cache_file_path: Path = get_genre_cache_file_path()
    if cache_file_path.exists() and cache_file_path.is_file():
        import_genre_cache_from_json(cache_file_path)
        sync_artist_genre_cache()
        return export_genre_cache_to_json(cache_file_path)
    sync_artist_genre_cache()
    return export_genre_cache_to_json(cache_file_path)


def get_existing_genres() -> list[str]:
    """Return sorted distinct known genres from the global cache and tracks table."""
    known_genres_by_key: dict[str, str] = {}

    cached_genres: list[str] = list(db.session.scalars(select(ArtistGenre.genre)).all())
    for genre_value in cached_genres:
        if not _is_unknown(genre_value):
            cleaned_genre: str = genre_value.strip()
            known_genres_by_key.setdefault(cleaned_genre.lower(), cleaned_genre)

    track_genres: list[str | None] = list(db.session.scalars(select(Track.genre)).all())
    for track_genre in track_genres:
        if not _is_unknown(track_genre):
            assert track_genre is not None
            cleaned_genre = track_genre.strip()
            known_genres_by_key.setdefault(cleaned_genre.lower(), cleaned_genre)

    return sorted(known_genres_by_key.values(), key=str.lower)


def list_lookup_genre_rules() -> list[LookupGenreRule]:
    """Return all user-configured genre names that trigger auto-lookup."""
    select_statement = select(LookupGenreRule).order_by(
        LookupGenreRule.genre_name.asc()
    )
    return list(db.session.scalars(select_statement).all())


def add_lookup_genre_rule(genre_name: str) -> LookupGenreRule:
    """Add a genre name to the user-configured auto-lookup list."""
    cleaned_name: str = genre_name.strip()
    if not cleaned_name:
        raise ValueError("Genre name is required.")

    existing_rules: list[LookupGenreRule] = list(
        db.session.scalars(select(LookupGenreRule)).all()
    )
    for existing_rule in existing_rules:
        if existing_rule.genre_name.lower() == cleaned_name.lower():
            return existing_rule

    new_rule: LookupGenreRule = LookupGenreRule(genre_name=cleaned_name)
    db.session.add(new_rule)
    try:
        db.session.commit()
    except SQLAlchemyError as error:
        db.session.rollback()
        raise ValueError(f"Unable to save lookup genre rule: {error}") from error
    return new_rule


def delete_lookup_genre_rule(rule_id: int) -> None:
    """Remove a user-configured auto-lookup genre rule."""
    rule: LookupGenreRule = db.get_or_404(LookupGenreRule, rule_id)
    try:
        db.session.delete(rule)
        db.session.commit()
    except SQLAlchemyError as error:
        db.session.rollback()
        raise ValueError(f"Unable to delete lookup genre rule: {error}") from error


def _fetch_json(url: str, timeout: float = _LOOKUP_TIMEOUT_SECONDS) -> Any:
    """Perform a polite HTTP GET request and parse JSON."""
    request_object: urllib.request.Request = urllib.request.Request(
        url,
        headers={"User-Agent": _USER_AGENT, "Accept": "application/json"},
    )
    with urllib.request.urlopen(request_object, timeout=timeout) as response:  # noqa: S310
        return json.loads(response.read().decode("utf-8"))


def _lookup_itunes_genre(artist: str) -> str | None:
    """Query the public iTunes Search API for an artist's primary genre."""
    encoded_artist: str = urllib.parse.quote(artist)
    request_url: str = (
        f"https://itunes.apple.com/search?term={encoded_artist}"
        "&entity=musicArtist&limit=1"
    )
    response_data: Any
    try:
        response_data = _fetch_json(request_url)
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None

    results: Any = (
        response_data.get("results") if isinstance(response_data, dict) else None
    )
    if not isinstance(results, list) or not results:
        return None
    primary_genre: Any = results[0].get("primaryGenreName")
    if isinstance(primary_genre, str) and not _is_unknown(primary_genre):
        return primary_genre.strip()
    return None


def _lookup_musicbrainz_genre(artist: str) -> str | None:
    """Query the public MusicBrainz API for an artist's highest-voted tag."""
    encoded_query: str = urllib.parse.quote(f'artist:"{artist}"')
    request_url: str = (
        f"https://musicbrainz.org/ws/2/artist/?query={encoded_query}&fmt=json&limit=1"
    )
    response_data: Any
    try:
        response_data = _fetch_json(request_url)
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None

    matched_artists: Any = (
        response_data.get("artists") if isinstance(response_data, dict) else None
    )
    if not isinstance(matched_artists, list) or not matched_artists:
        return None
    artist_tags: Any = matched_artists[0].get("tags")
    if not isinstance(artist_tags, list) or not artist_tags:
        return None

    valid_tags: list[dict[str, Any]] = [
        tag_entry
        for tag_entry in artist_tags
        if isinstance(tag_entry, dict)
        and isinstance(tag_entry.get("name"), str)
        and not _is_unknown(tag_entry.get("name"))
    ]
    if not valid_tags:
        return None

    top_tag: dict[str, Any] = max(
        valid_tags, key=lambda tag_entry: int(tag_entry.get("count", 0))
    )
    return str(top_tag["name"]).strip().title()


def lookup_artist_genre(artist: str) -> str | None:
    """Make a best-faith effort to look up an artist's genre via public APIs."""
    cleaned_artist: str = artist.strip()
    if not cleaned_artist or cleaned_artist.lower() == "unknown artist":
        return None
    return _lookup_itunes_genre(cleaned_artist) or _lookup_musicbrainz_genre(
        cleaned_artist
    )


def sync_artist_genre_cache() -> dict[str, ArtistGenre]:
    """Build or refresh the global ``ArtistGenre`` cache for all artists in the DB.

    Manual overrides set by the user are always preserved across runs.
    """
    all_tracks: list[Track] = list(db.session.scalars(select(Track)).all())
    genres_by_artist: dict[str, Counter[str]] = defaultdict(Counter)
    discovered_artists: set[str] = set()

    for track in all_tracks:
        artist_name: str = (track.artist or "").strip()
        if not artist_name:
            continue
        discovered_artists.add(artist_name)
        if not _is_unknown(track.genre):
            assert track.genre is not None
            genres_by_artist[artist_name][track.genre.strip()] += 1

    existing_rows: list[ArtistGenre] = list(
        db.session.scalars(select(ArtistGenre)).all()
    )
    cache_by_artist: dict[str, ArtistGenre] = {row.artist: row for row in existing_rows}

    has_changes: bool = False
    for artist_name in sorted(discovered_artists):
        genre_counts: Counter[str] | None = genres_by_artist.get(artist_name)
        dominant_genre: str | None = None
        if genre_counts:
            ranked_genres: list[tuple[str, int]] = sorted(
                genre_counts.items(),
                key=lambda item: (-item[1], item[0].lower()),
            )
            dominant_genre = ranked_genres[0][0]

        cached_entry: ArtistGenre | None = cache_by_artist.get(artist_name)
        if cached_entry is None:
            new_entry: ArtistGenre = ArtistGenre(
                artist=artist_name,
                genre=dominant_genre or UNKNOWN_GENRE,
                source="tag" if dominant_genre else "unknown",
            )
            db.session.add(new_entry)
            cache_by_artist[artist_name] = new_entry
            has_changes = True
        elif (
            cached_entry.source != "manual"
            and _is_unknown(cached_entry.genre)
            and dominant_genre
        ):
            cached_entry.genre = dominant_genre
            cached_entry.source = "tag"
            has_changes = True

    if has_changes:
        try:
            db.session.commit()
        except SQLAlchemyError as error:
            db.session.rollback()
            raise ValueError(f"Unable to update global genre cache: {error}") from error
        export_genre_cache_to_json()

    return cache_by_artist


def set_artist_genre(artist: str, genre: str) -> ArtistGenre:
    """Set or edit an artist's genre in the global cache and update their tracks."""
    cleaned_artist: str = artist.strip()
    cleaned_genre: str = genre.strip()
    if not cleaned_artist:
        raise ValueError("Artist name is required.")
    if not cleaned_genre:
        raise ValueError("Genre is required.")

    cached_entry: ArtistGenre | None = db.session.scalars(
        select(ArtistGenre).where(ArtistGenre.artist == cleaned_artist)
    ).first()
    if cached_entry is None:
        cached_entry = ArtistGenre(
            artist=cleaned_artist, genre=cleaned_genre, source="manual"
        )
        db.session.add(cached_entry)
    else:
        cached_entry.genre = cleaned_genre
        cached_entry.source = "manual"

    artist_tracks: list[Track] = list(
        db.session.scalars(select(Track).where(Track.artist == cleaned_artist)).all()
    )
    for track in artist_tracks:
        track.genre = cleaned_genre

    try:
        db.session.commit()
    except SQLAlchemyError as error:
        db.session.rollback()
        raise ValueError(
            f"Unable to save genre for '{cleaned_artist}': {error}"
        ) from error

    export_genre_cache_to_json()
    return cached_entry


def bulk_set_artist_genres(updates: list[tuple[str, str]]) -> int:
    """Apply multiple artist genre updates atomically in the global cache and tracks."""
    normalized_updates: list[tuple[str, str]] = []
    for raw_artist, raw_genre in updates:
        cleaned_artist: str = raw_artist.strip()
        cleaned_genre: str = raw_genre.strip()
        if cleaned_artist and cleaned_genre:
            normalized_updates.append((cleaned_artist, cleaned_genre))

    if not normalized_updates:
        return 0

    existing_by_artist: dict[str, ArtistGenre] = {
        row.artist: row for row in db.session.scalars(select(ArtistGenre)).all()
    }
    updated_count: int = 0

    for cleaned_artist, cleaned_genre in normalized_updates:
        cached_entry: ArtistGenre | None = existing_by_artist.get(cleaned_artist)
        if cached_entry is None:
            cached_entry = ArtistGenre(
                artist=cleaned_artist, genre=cleaned_genre, source="manual"
            )
            db.session.add(cached_entry)
            existing_by_artist[cleaned_artist] = cached_entry
        else:
            cached_entry.genre = cleaned_genre
            cached_entry.source = "manual"

        artist_tracks: list[Track] = list(
            db.session.scalars(
                select(Track).where(Track.artist == cleaned_artist)
            ).all()
        )
        for track in artist_tracks:
            track.genre = cleaned_genre
        updated_count += 1

    try:
        db.session.commit()
    except SQLAlchemyError as error:
        db.session.rollback()
        raise ValueError(f"Unable to save bulk genre updates: {error}") from error

    export_genre_cache_to_json()
    return updated_count


def resolve_missing_or_listed_genres(
    *,
    artist_names: set[str] | None = None,
    lookup_fn: Callable[[str], str | None] = lookup_artist_genre,
) -> GenreLookupStatistics:
    """Attempt best-effort genre lookup for unknown or user-listed genre artists."""
    cache_by_artist: dict[str, ArtistGenre] = sync_artist_genre_cache()
    flagged_genre_names: set[str] = {
        rule.genre_name.strip().lower() for rule in list_lookup_genre_rules()
    }

    attempted_count: int = 0
    resolved_count: int = 0
    unresolved_count: int = 0

    for artist_name, cached_entry in sorted(cache_by_artist.items()):
        if artist_names is not None and artist_name not in artist_names:
            continue

        current_genre_lower: str = cached_entry.genre.strip().lower()
        needs_lookup: bool = (
            _is_unknown(cached_entry.genre)
            or current_genre_lower in flagged_genre_names
        )
        if not needs_lookup:
            continue

        attempted_count += 1
        looked_up_genre: str | None = lookup_fn(artist_name)
        if (
            looked_up_genre
            and not _is_unknown(looked_up_genre)
            and looked_up_genre.strip().lower() not in flagged_genre_names
        ):
            cleaned_genre: str = looked_up_genre.strip()
            cached_entry.genre = cleaned_genre
            cached_entry.source = "lookup"
            artist_tracks: list[Track] = list(
                db.session.scalars(
                    select(Track).where(Track.artist == artist_name)
                ).all()
            )
            for track in artist_tracks:
                if (
                    _is_unknown(track.genre)
                    or (track.genre or "").strip().lower() in flagged_genre_names
                ):
                    track.genre = cleaned_genre
            resolved_count += 1
        else:
            unresolved_count += 1

    if resolved_count > 0:
        try:
            db.session.commit()
        except SQLAlchemyError as error:
            db.session.rollback()
            raise ValueError(f"Unable to save looked-up genres: {error}") from error
        export_genre_cache_to_json()

    return {
        "attempted": attempted_count,
        "resolved": resolved_count,
        "unresolved": unresolved_count,
    }


def _build_top_groups(artist_rows: list[RunArtistRow]) -> list[TopGroupEntry]:
    """Return the Top 10 groups/artists ranked by track count."""
    ranked_artists: list[RunArtistRow] = sorted(
        artist_rows,
        key=lambda row: (-row["track_count"], row["artist"].lower()),
    )[:10]
    return [
        {
            "name": row["artist"],
            "count": row["track_count"],
            "albums": row["album_count"],
        }
        for row in ranked_artists
    ]


def _build_top_genres(
    run: ProcessRun,
    artist_rows: list[RunArtistRow],
    cache_by_artist: dict[str, ArtistGenre],
) -> list[TopGenreEntry]:
    """Return the Top 10 genres across the run ranked by track count."""
    genre_track_counts: Counter[str] = Counter()
    if run.tracks:
        for run_track in run.tracks:
            cached_entry: ArtistGenre | None = cache_by_artist.get(run_track.artist)
            genre_label: str = (
                cached_entry.genre if cached_entry is not None else UNKNOWN_GENRE
            )
            genre_track_counts[genre_label] += 1
    else:
        for row in artist_rows:
            genre_track_counts[row["genre"]] += row["track_count"]

    ranked_genres: list[tuple[str, int]] = sorted(
        genre_track_counts.items(),
        key=lambda item: (-item[1], item[0].lower()),
    )[:10]
    return [{"name": genre_name, "count": count} for genre_name, count in ranked_genres]


def _build_top_release_years(
    run: ProcessRun,
) -> tuple[list[TopReleaseYearEntry], int]:
    """Return the Top 10 release years and count of tracks missing a release year."""
    year_counts: Counter[int] = Counter()
    unknown_year_count: int = 0
    for run_track in run.tracks:
        if run_track.release_year is not None:
            year_counts[run_track.release_year] += 1
        else:
            unknown_year_count += 1

    ranked_years: list[tuple[int, int]] = sorted(
        year_counts.items(),
        key=lambda item: (-item[1], -item[0]),
    )[:10]
    top_years: list[TopReleaseYearEntry] = [
        {"year": release_year, "count": count} for release_year, count in ranked_years
    ]
    return top_years, unknown_year_count


def build_run_report(run: ProcessRun) -> RunReportData:
    """Build the grouped artist, Top 10 summary, and track hash report for a run."""
    cache_by_artist: dict[str, ArtistGenre] = sync_artist_genre_cache()
    flagged_genre_names: set[str] = {
        rule.genre_name.strip().lower() for rule in list_lookup_genre_rules()
    }

    artist_rows: list[RunArtistRow] = []
    genre_counts: Counter[str] = Counter()
    unknown_count: int = 0
    lookup_eligible_count: int = 0

    for artist_summary in run.artists:
        cached_entry: ArtistGenre | None = cache_by_artist.get(artist_summary.artist)
        genre_value: str = (
            cached_entry.genre if cached_entry is not None else UNKNOWN_GENRE
        )
        source_value: str = (
            cached_entry.source if cached_entry is not None else "unknown"
        )
        is_unknown: bool = _is_unknown(genre_value)
        is_lookup_eligible: bool = (
            is_unknown or genre_value.strip().lower() in flagged_genre_names
        )
        if is_unknown:
            unknown_count += 1
        if is_lookup_eligible:
            lookup_eligible_count += 1
        genre_counts[genre_value] += 1
        artist_rows.append(
            {
                "artist": artist_summary.artist,
                "track_count": artist_summary.track_count,
                "album_count": artist_summary.album_count,
                "genre": genre_value,
                "source": source_value,
                "is_unknown": is_unknown,
                "is_lookup_eligible": is_lookup_eligible,
            }
        )

    genre_breakdown: list[tuple[str, int]] = sorted(
        genre_counts.items(),
        key=lambda item: (-item[1], item[0].lower()),
    )

    hash_counts: Counter[str] = Counter(
        run_track.track_hash for run_track in run.tracks
    )
    duplicate_hashes: set[str] = {
        track_hash for track_hash, count in hash_counts.items() if count > 1
    }
    track_rows: list[RunTrackRow] = [
        {
            "artist": run_track.artist,
            "album": run_track.album or "",
            "title": run_track.title,
            "disc": run_track.disc,
            "track_number": run_track.track_number,
            "extension": run_track.extension or "",
            "release_year": run_track.release_year,
            "file_location": run_track.file_location,
            "track_hash": run_track.track_hash,
            "is_duplicate": run_track.track_hash in duplicate_hashes,
        }
        for run_track in run.tracks
    ]

    top_groups: list[TopGroupEntry] = _build_top_groups(artist_rows)
    top_genres: list[TopGenreEntry] = _build_top_genres(
        run, artist_rows, cache_by_artist
    )
    top_release_years: list[TopReleaseYearEntry]
    unknown_year_count: int
    top_release_years, unknown_year_count = _build_top_release_years(run)

    return {
        "run": run,
        "artists": artist_rows,
        "tracks": track_rows,
        "total_artists": len(artist_rows),
        "total_tracks": len(track_rows),
        "duplicate_hash_count": len(duplicate_hashes),
        "known_genre_count": len(artist_rows) - unknown_count,
        "unknown_genre_count": unknown_count,
        "lookup_eligible_count": lookup_eligible_count,
        "genre_breakdown": genre_breakdown,
        "top_groups": top_groups,
        "top_genres": top_genres,
        "top_release_years": top_release_years,
        "unknown_year_count": unknown_year_count,
    }
