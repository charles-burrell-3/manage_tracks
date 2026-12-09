"""Global artist genre cache, best-effort genre lookup, and Task 03 run reports."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from manage_tracks.models import ArtistGenre, LookupGenreRule, ProcessRun, Track, db

UNKNOWN_GENRE = "unknown"
_USER_AGENT = "ManageTracks/0.2 (+https://github.com/charles-burrell-3/manage_tracks)"
_LOOKUP_TIMEOUT_SECONDS = 5.0


def _is_unknown(genre: str | None) -> bool:
    """Return True when a genre value is missing or explicitly 'unknown'."""
    return not genre or genre.strip().lower() == UNKNOWN_GENRE


def get_existing_genres() -> list[str]:
    """Return sorted distinct known genres from the global cache and tracks table."""
    seen: dict[str, str] = {}

    for genre in db.session.scalars(select(ArtistGenre.genre)).all():
        if not _is_unknown(genre):
            clean = genre.strip()
            seen.setdefault(clean.lower(), clean)

    for genre in db.session.scalars(select(Track.genre)).all():
        if not _is_unknown(genre):
            assert genre is not None
            clean = genre.strip()
            seen.setdefault(clean.lower(), clean)

    return sorted(seen.values(), key=str.lower)


def list_lookup_genre_rules() -> list[LookupGenreRule]:
    """Return all user-configured genre names that trigger auto-lookup."""
    stmt = select(LookupGenreRule).order_by(LookupGenreRule.genre_name.asc())
    return list(db.session.scalars(stmt).all())


def add_lookup_genre_rule(genre_name: str) -> LookupGenreRule:
    """Add a genre name to the user-configured auto-lookup list."""
    clean = genre_name.strip()
    if not clean:
        raise ValueError("Genre name is required.")

    existing = db.session.scalars(select(LookupGenreRule)).all()
    for rule in existing:
        if rule.genre_name.lower() == clean.lower():
            return rule

    rule = LookupGenreRule(genre_name=clean)
    db.session.add(rule)
    try:
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        raise ValueError(f"Unable to save lookup genre rule: {exc}") from exc
    return rule


def delete_lookup_genre_rule(rule_id: int) -> None:
    """Remove a user-configured auto-lookup genre rule."""
    rule = db.get_or_404(LookupGenreRule, rule_id)
    try:
        db.session.delete(rule)
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        raise ValueError(f"Unable to delete lookup genre rule: {exc}") from exc


def _fetch_json(url: str, timeout: float = _LOOKUP_TIMEOUT_SECONDS) -> Any:
    """Perform a polite HTTP GET request and parse JSON."""
    req = urllib.request.Request(
        url,
        headers={"User-Agent": _USER_AGENT, "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return json.loads(resp.read().decode("utf-8"))


def _lookup_itunes_genre(artist: str) -> str | None:
    """Query the public iTunes Search API for an artist's primary genre."""
    encoded = urllib.parse.quote(artist)
    url = f"https://itunes.apple.com/search?term={encoded}&entity=musicArtist&limit=1"
    try:
        data = _fetch_json(url)
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None

    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list) or not results:
        return None
    primary = results[0].get("primaryGenreName")
    if isinstance(primary, str) and not _is_unknown(primary):
        return primary.strip()
    return None


def _lookup_musicbrainz_genre(artist: str) -> str | None:
    """Query the public MusicBrainz API for an artist's highest-voted tag."""
    query = urllib.parse.quote(f'artist:"{artist}"')
    url = f"https://musicbrainz.org/ws/2/artist/?query={query}&fmt=json&limit=1"
    try:
        data = _fetch_json(url)
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None

    artists = data.get("artists") if isinstance(data, dict) else None
    if not isinstance(artists, list) or not artists:
        return None
    tags = artists[0].get("tags")
    if not isinstance(tags, list) or not tags:
        return None

    valid_tags = [
        t
        for t in tags
        if isinstance(t, dict)
        and isinstance(t.get("name"), str)
        and not _is_unknown(t.get("name"))
    ]
    if not valid_tags:
        return None

    best = max(valid_tags, key=lambda t: int(t.get("count", 0)))
    return str(best["name"]).strip().title()


def lookup_artist_genre(artist: str) -> str | None:
    """Make a best-faith effort to look up an artist's genre via public APIs."""
    clean = artist.strip()
    if not clean or clean.lower() == "unknown artist":
        return None
    return _lookup_itunes_genre(clean) or _lookup_musicbrainz_genre(clean)


def sync_artist_genre_cache() -> dict[str, ArtistGenre]:
    """Build or refresh the global ``ArtistGenre`` cache for all artists in the DB.

    Manual overrides set by the user are always preserved across runs.
    """
    tracks = db.session.scalars(select(Track)).all()
    artist_genres_seen: dict[str, Counter[str]] = defaultdict(Counter)
    all_artists: set[str] = set()

    for track in tracks:
        artist = (track.artist or "").strip()
        if not artist:
            continue
        all_artists.add(artist)
        if not _is_unknown(track.genre):
            assert track.genre is not None
            artist_genres_seen[artist][track.genre.strip()] += 1

    existing_rows = db.session.scalars(select(ArtistGenre)).all()
    cache: dict[str, ArtistGenre] = {row.artist: row for row in existing_rows}

    changed = False
    for artist in sorted(all_artists):
        counts = artist_genres_seen.get(artist)
        discovered: str | None = None
        if counts:
            discovered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))[
                0
            ][0]

        entry = cache.get(artist)
        if entry is None:
            new_entry = ArtistGenre(
                artist=artist,
                genre=discovered or UNKNOWN_GENRE,
                source="tag" if discovered else "unknown",
            )
            db.session.add(new_entry)
            cache[artist] = new_entry
            changed = True
        elif entry.source != "manual" and _is_unknown(entry.genre) and discovered:
            entry.genre = discovered
            entry.source = "tag"
            changed = True

    if changed:
        try:
            db.session.commit()
        except SQLAlchemyError as exc:
            db.session.rollback()
            raise ValueError(f"Unable to update global genre cache: {exc}") from exc

    return cache


def set_artist_genre(artist: str, genre: str) -> ArtistGenre:
    """Set or edit an artist's genre in the global cache and update their tracks."""
    clean_artist = artist.strip()
    clean_genre = genre.strip()
    if not clean_artist:
        raise ValueError("Artist name is required.")
    if not clean_genre:
        raise ValueError("Genre is required.")

    entry = db.session.scalars(
        select(ArtistGenre).where(ArtistGenre.artist == clean_artist)
    ).first()
    if entry is None:
        entry = ArtistGenre(artist=clean_artist, genre=clean_genre, source="manual")
        db.session.add(entry)
    else:
        entry.genre = clean_genre
        entry.source = "manual"

    tracks = db.session.scalars(select(Track).where(Track.artist == clean_artist)).all()
    for track in tracks:
        track.genre = clean_genre

    try:
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        raise ValueError(f"Unable to save genre for '{clean_artist}': {exc}") from exc

    return entry


def bulk_set_artist_genres(updates: list[tuple[str, str]]) -> int:
    """Apply multiple artist genre updates atomically in the global cache and tracks."""
    cleaned: list[tuple[str, str]] = []
    for artist, genre in updates:
        clean_artist = artist.strip()
        clean_genre = genre.strip()
        if clean_artist and clean_genre:
            cleaned.append((clean_artist, clean_genre))

    if not cleaned:
        return 0

    existing_entries = {
        row.artist: row for row in db.session.scalars(select(ArtistGenre)).all()
    }
    updated_count = 0

    for clean_artist, clean_genre in cleaned:
        entry = existing_entries.get(clean_artist)
        if entry is None:
            entry = ArtistGenre(artist=clean_artist, genre=clean_genre, source="manual")
            db.session.add(entry)
            existing_entries[clean_artist] = entry
        else:
            entry.genre = clean_genre
            entry.source = "manual"

        tracks = db.session.scalars(
            select(Track).where(Track.artist == clean_artist)
        ).all()
        for track in tracks:
            track.genre = clean_genre
        updated_count += 1

    try:
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        raise ValueError(f"Unable to save bulk genre updates: {exc}") from exc

    return updated_count


def resolve_missing_or_listed_genres(
    *,
    artist_names: set[str] | None = None,
    lookup_fn: Callable[[str], str | None] = lookup_artist_genre,
) -> dict[str, int]:
    """Attempt best-effort genre lookup for unknown or user-listed genre artists."""
    cache = sync_artist_genre_cache()
    rule_names = {rule.genre_name.strip().lower() for rule in list_lookup_genre_rules()}

    attempted = 0
    resolved = 0
    unresolved = 0

    for artist, entry in sorted(cache.items()):
        if artist_names is not None and artist not in artist_names:
            continue

        current_lower = entry.genre.strip().lower()
        needs_lookup = _is_unknown(entry.genre) or current_lower in rule_names
        if not needs_lookup:
            continue

        attempted += 1
        found = lookup_fn(artist)
        if found and not _is_unknown(found) and found.strip().lower() not in rule_names:
            clean_found = found.strip()
            entry.genre = clean_found
            entry.source = "lookup"
            tracks = db.session.scalars(
                select(Track).where(Track.artist == artist)
            ).all()
            for track in tracks:
                if (
                    _is_unknown(track.genre)
                    or (track.genre or "").strip().lower() in rule_names
                ):
                    track.genre = clean_found
            resolved += 1
        else:
            unresolved += 1

    if resolved > 0:
        try:
            db.session.commit()
        except SQLAlchemyError as exc:
            db.session.rollback()
            raise ValueError(f"Unable to save looked-up genres: {exc}") from exc

    return {
        "attempted": attempted,
        "resolved": resolved,
        "unresolved": unresolved,
    }


def build_run_report(run: ProcessRun) -> dict[str, Any]:
    """Build the grouped artist + global genre report for a processed run."""
    cache = sync_artist_genre_cache()
    rule_names = {rule.genre_name.strip().lower() for rule in list_lookup_genre_rules()}

    artist_rows: list[dict[str, Any]] = []
    genre_counts: Counter[str] = Counter()
    unknown_count = 0
    lookup_eligible_count = 0

    for item in run.artists:
        cached = cache.get(item.artist)
        genre_value = cached.genre if cached is not None else UNKNOWN_GENRE
        source_value = cached.source if cached is not None else "unknown"
        is_unknown = _is_unknown(genre_value)
        is_lookup_eligible = is_unknown or genre_value.strip().lower() in rule_names
        if is_unknown:
            unknown_count += 1
        if is_lookup_eligible:
            lookup_eligible_count += 1
        genre_counts[genre_value] += 1
        artist_rows.append(
            {
                "artist": item.artist,
                "track_count": item.track_count,
                "album_count": item.album_count,
                "genre": genre_value,
                "source": source_value,
                "is_unknown": is_unknown,
                "is_lookup_eligible": is_lookup_eligible,
            }
        )

    genre_breakdown = sorted(
        genre_counts.items(), key=lambda kv: (-kv[1], kv[0].lower())
    )

    return {
        "run": run,
        "artists": artist_rows,
        "total_artists": len(artist_rows),
        "known_genre_count": len(artist_rows) - unknown_count,
        "unknown_genre_count": unknown_count,
        "lookup_eligible_count": lookup_eligible_count,
        "genre_breakdown": genre_breakdown,
    }
