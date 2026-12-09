"""Task 05: Track deduplication rubric engine and report builder."""

from __future__ import annotations

import random
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from manage_tracks.metadata import _EXTENSION_PRECEDENCES
from manage_tracks.models import ProcessRun, ProcessRunTrack, Track, db

REASON_LABELS: dict[str, str] = {
    "unique": "Single Entry",
    "extension_precedence": "Extension Precedence",
    "samplerate": "Sample Rate",
    "bitrate": "Bit Rate",
    "bitdepth": "Bit Depth",
    "random": "Random Tie-Breaker",
    "duplicate": "Duplicate",
}


def extension_precedence_for(extension: str | None) -> int:
    """Return the precedence score for an audio extension (higher is better)."""
    if not extension:
        return -1
    clean = extension.lstrip(".").lower()
    return _EXTENSION_PRECEDENCES.get(clean, -1)


def select_golden_track(
    candidates: list[ProcessRunTrack],
    *,
    rng: random.Random | None = None,
) -> tuple[ProcessRunTrack, str]:
    """Select the golden track from a list of tracks sharing the same hash.

    Rubric order:
    1. Higher extension precedence
    2. Higher sample rate
    3. Higher bit rate
    4. Higher bit depth
    5. Random choice if all metrics tie
    """
    if not candidates:
        raise ValueError("Cannot select a golden track from an empty list.")
    if len(candidates) == 1:
        return candidates[0], "unique"

    rubric = (
        ("extension_precedence", lambda t: extension_precedence_for(t.extension)),
        ("samplerate", lambda t: int(t.samplerate or 0)),
        ("bitrate", lambda t: float(t.bitrate or 0.0)),
        ("bitdepth", lambda t: int(t.bitdepth or 0)),
    )

    remaining = list(candidates)
    for reason, key_fn in rubric:
        best_val = max(key_fn(item) for item in remaining)
        remaining = [item for item in remaining if key_fn(item) == best_val]
        if len(remaining) == 1:
            return remaining[0], reason

    chooser = rng if rng is not None else random
    return chooser.choice(remaining), "random"


def deduplicate_run(
    run: ProcessRun,
    *,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """Group all tracks in ``run`` by hash, mark golden tracks in DB, return report."""
    grouped: dict[str, list[ProcessRunTrack]] = defaultdict(list)
    for run_track in run.tracks:
        grouped[run_track.track_hash].append(run_track)

    for _track_hash, candidates in grouped.items():
        winner, reason = select_golden_track(candidates, rng=rng)
        for item in candidates:
            is_winner = item is winner
            item.is_golden = is_winner
            item.golden_reason = reason if is_winner else "duplicate"

            if item.track_id is not None:
                db_track = db.session.get(Track, item.track_id)
                if db_track is not None:
                    db_track.is_golden = is_winner

    run.deduplicated_at = datetime.now(UTC)

    try:
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        raise ValueError(f"Database error during deduplication: {exc}") from exc

    return build_dedup_report(run)


def build_dedup_report(run: ProcessRun) -> dict[str, Any]:
    """Build the deduplication report summary for a processed run."""
    grouped: dict[str, list[ProcessRunTrack]] = defaultdict(list)
    for run_track in run.tracks:
        grouped[run_track.track_hash].append(run_track)

    groups: list[dict[str, Any]] = []
    golden_count = 0
    duplicate_count = 0
    clash_group_count = 0

    for track_hash, items in sorted(grouped.items()):
        sorted_items = sorted(items, key=lambda t: (not t.is_golden, t.file_location))
        is_clash = len(sorted_items) > 1
        if is_clash:
            clash_group_count += 1

        winner = next((t for t in sorted_items if t.is_golden), None)
        reason_code = (winner.golden_reason if winner else None) or (
            "unique" if not is_clash else ""
        )

        for item in sorted_items:
            if item.is_golden:
                golden_count += 1
            elif run.deduplicated_at is not None:
                duplicate_count += 1

        groups.append(
            {
                "track_hash": track_hash,
                "tracks": sorted_items,
                "golden_track": winner,
                "is_clash": is_clash,
                "reason_code": reason_code,
                "reason_label": REASON_LABELS.get(reason_code, "Pending"),
            }
        )

    # Show clash groups first so users can immediately inspect resolved duplicates
    groups.sort(key=lambda g: (not g["is_clash"], g["track_hash"].lower()))

    return {
        "run": run,
        "groups": groups,
        "total_tracks": len(run.tracks),
        "unique_hash_count": len(groups),
        "golden_count": golden_count,
        "duplicate_count": duplicate_count,
        "clash_group_count": clash_group_count,
    }
