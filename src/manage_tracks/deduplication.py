"""Task 05: Track deduplication rubric engine and report builder."""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy.exc import SQLAlchemyError

from manage_tracks.metadata import _EXTENSION_PRECEDENCES
from manage_tracks.models import ProcessRun, ProcessRunTrack, Track, db
from manage_tracks.types import DeduplicationGroup, DeduplicationReportData

REASON_LABELS: dict[str, str] = {
    "unique": "Single Entry",
    "extension_precedence": "Extension Precedence",
    "samplerate": "Sample Rate",
    "bitrate": "Bit Rate",
    "bitdepth": "Bit Depth",
    "random": "Random Tie-Breaker",
    "duplicate": "Duplicate",
}

RubricScorer = Callable[[ProcessRunTrack], int | float]


def extension_precedence_for(extension: str | None) -> int:
    """Return the precedence score for an audio extension (higher is better)."""
    if not extension:
        return -1
    normalized_extension: str = extension.lstrip(".").lower()
    return _EXTENSION_PRECEDENCES.get(normalized_extension, -1)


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

    rubric_steps: tuple[tuple[str, RubricScorer], ...] = (
        (
            "extension_precedence",
            lambda candidate: extension_precedence_for(candidate.extension),
        ),
        ("samplerate", lambda candidate: int(candidate.samplerate or 0)),
        ("bitrate", lambda candidate: float(candidate.bitrate or 0.0)),
        ("bitdepth", lambda candidate: int(candidate.bitdepth or 0)),
    )

    remaining_candidates: list[ProcessRunTrack] = list(candidates)
    for reason_code, score_function in rubric_steps:
        highest_score: int | float = max(
            score_function(candidate) for candidate in remaining_candidates
        )
        remaining_candidates = [
            candidate
            for candidate in remaining_candidates
            if score_function(candidate) == highest_score
        ]
        if len(remaining_candidates) == 1:
            return remaining_candidates[0], reason_code

    random_chooser = rng if rng is not None else random
    selected_candidate: ProcessRunTrack = random_chooser.choice(remaining_candidates)
    return selected_candidate, "random"


def deduplicate_run(
    run: ProcessRun,
    *,
    rng: random.Random | None = None,
) -> DeduplicationReportData:
    """Group all tracks in ``run`` by hash, mark golden tracks in DB, return report."""
    tracks_by_hash: dict[str, list[ProcessRunTrack]] = defaultdict(list)
    for run_track in run.tracks:
        tracks_by_hash[run_track.track_hash].append(run_track)

    for candidates in tracks_by_hash.values():
        golden_track: ProcessRunTrack
        winning_reason: str
        golden_track, winning_reason = select_golden_track(candidates, rng=rng)

        for candidate in candidates:
            is_winner: bool = candidate is golden_track
            candidate.is_golden = is_winner
            candidate.golden_reason = winning_reason if is_winner else "duplicate"

            if candidate.track_id is not None:
                linked_track: Track | None = db.session.get(Track, candidate.track_id)
                if linked_track is not None:
                    linked_track.is_golden = is_winner

    run.deduplicated_at = datetime.now(UTC)

    try:
        db.session.commit()
    except SQLAlchemyError as error:
        db.session.rollback()
        raise ValueError(f"Database error during deduplication: {error}") from error

    return build_dedup_report(run)


def build_dedup_report(run: ProcessRun) -> DeduplicationReportData:
    """Build the deduplication report summary for a processed run."""
    tracks_by_hash: dict[str, list[ProcessRunTrack]] = defaultdict(list)
    for run_track in run.tracks:
        tracks_by_hash[run_track.track_hash].append(run_track)

    report_groups: list[DeduplicationGroup] = []
    golden_count: int = 0
    duplicate_count: int = 0
    clash_group_count: int = 0

    for track_hash, group_tracks in sorted(tracks_by_hash.items()):
        ordered_tracks: list[ProcessRunTrack] = sorted(
            group_tracks,
            key=lambda track_item: (not track_item.is_golden, track_item.file_location),
        )
        is_clash: bool = len(ordered_tracks) > 1
        if is_clash:
            clash_group_count += 1

        golden_track: ProcessRunTrack | None = next(
            (track_item for track_item in ordered_tracks if track_item.is_golden),
            None,
        )
        reason_code: str = (golden_track.golden_reason if golden_track else None) or (
            "unique" if not is_clash else ""
        )

        for track_item in ordered_tracks:
            if track_item.is_golden:
                golden_count += 1
            elif run.deduplicated_at is not None:
                duplicate_count += 1

        report_groups.append(
            {
                "track_hash": track_hash,
                "tracks": ordered_tracks,
                "golden_track": golden_track,
                "is_clash": is_clash,
                "reason_code": reason_code,
                "reason_label": REASON_LABELS.get(reason_code, "Pending"),
            }
        )

    report_groups.sort(
        key=lambda group: (not group["is_clash"], group["track_hash"].lower())
    )

    return {
        "run": run,
        "groups": report_groups,
        "total_tracks": len(run.tracks),
        "unique_hash_count": len(report_groups),
        "golden_count": golden_count,
        "duplicate_count": duplicate_count,
        "clash_group_count": clash_group_count,
    }
