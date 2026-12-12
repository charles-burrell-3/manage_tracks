"""Unit tests for Task 05: deduplication rubric, DB persistence, and /dedup routes."""

from __future__ import annotations

import random

import pytest
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy.exc import SQLAlchemyError

from manage_tracks.deduplication import (
    deduplicate_run,
    extension_precedence_for,
    select_golden_track,
)
from manage_tracks.models import ProcessRun, ProcessRunTrack, Track, db


def _make_candidate(
    *,
    file_location: str = "/music/a.mp3",
    extension: str = "mp3",
    samplerate: int = 44100,
    bitrate: float = 320.0,
    bitdepth: int = 16,
    track_hash: str = "Artist::Album::01-01-Song",
) -> ProcessRunTrack:
    """Create an unsaved ProcessRunTrack for rubric unit testing."""
    return ProcessRunTrack(
        process_run_id=1,
        artist="Artist",
        album="Album",
        title="Song",
        disc=1,
        track_number=1,
        extension=extension,
        samplerate=samplerate,
        bitrate=bitrate,
        bitdepth=bitdepth,
        file_location=file_location,
        track_hash=track_hash,
    )


def test_extension_precedence_for() -> None:
    """Extension precedence handles leading dots, casing, and unknown extensions."""
    assert extension_precedence_for("mp3") == 10
    assert extension_precedence_for(".M4A") == 7
    assert extension_precedence_for("wav") == 6
    assert extension_precedence_for("ogg") == 5
    assert extension_precedence_for("flac") == -1
    assert extension_precedence_for(None) == -1


def test_select_golden_track_full_rubric_chain() -> None:
    """Rubric resolves clashes: ext -> samplerate -> bitrate -> bitdepth -> random."""
    with pytest.raises(ValueError, match="empty"):
        select_golden_track([])

    # 0. Single entry -> unique
    single = _make_candidate(file_location="/music/only.ogg", extension="ogg")
    winner, reason = select_golden_track([single])
    assert winner is single
    assert reason == "unique"

    # 1. Higher extension precedence (mp3 > m4a)
    t_mp3 = _make_candidate(
        file_location="/music/a.mp3", extension="mp3", samplerate=22050
    )
    t_m4a = _make_candidate(
        file_location="/music/a.m4a", extension="m4a", samplerate=96000
    )
    winner, reason = select_golden_track([t_m4a, t_mp3])
    assert winner is t_mp3
    assert reason == "extension_precedence"

    # 2. Same extension -> higher sample rate
    t_low_sr = _make_candidate(
        file_location="/music/low_sr.mp3", samplerate=44100, bitrate=320.0
    )
    t_high_sr = _make_candidate(
        file_location="/music/high_sr.mp3", samplerate=48000, bitrate=128.0
    )
    winner, reason = select_golden_track([t_low_sr, t_high_sr])
    assert winner is t_high_sr
    assert reason == "samplerate"

    # 3. Same ext & sample rate -> higher bit rate
    t_low_br = _make_candidate(
        file_location="/music/low_br.mp3", bitrate=192.0, bitdepth=24
    )
    t_high_br = _make_candidate(
        file_location="/music/high_br.mp3", bitrate=320.0, bitdepth=16
    )
    winner, reason = select_golden_track([t_low_br, t_high_br])
    assert winner is t_high_br
    assert reason == "bitrate"

    # 4. Same ext, sample rate & bit rate -> higher bit depth
    t_16 = _make_candidate(
        file_location="/music/16bit.wav", extension="wav", bitdepth=16
    )
    t_24 = _make_candidate(
        file_location="/music/24bit.wav", extension="wav", bitdepth=24
    )
    winner, reason = select_golden_track([t_16, t_24])
    assert winner is t_24
    assert reason == "bitdepth"

    # 5. All identical -> random tie-breaker
    t_r1 = _make_candidate(file_location="/music/copy1.mp3")
    t_r2 = _make_candidate(file_location="/music/copy2.mp3")
    winner, reason = select_golden_track([t_r1, t_r2], rng=random.Random(42))
    assert winner in (t_r1, t_r2)
    assert reason == "random"


def test_dedup_routes_and_db_golden_marking(
    app: Flask, client: FlaskClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """/dedup selects a run, marks golden tracks in DB, and renders the report."""
    # Empty state when no runs exist
    empty_resp = client.get("/dedup/")
    assert empty_resp.status_code == 200
    assert "No processed runs available" in empty_resp.get_data(as_text=True)

    with app.app_context():
        t1 = Track(
            title="Song A",
            artist="Band",
            extension="mp3",
            samplerate=44100,
            bitrate=320.0,
            bitdepth=16,
            file_location="/music/a.mp3",
            track_hash="Band::Alb::01-01-Song A",
        )
        t2 = Track(
            title="Song A",
            artist="Band",
            extension="ogg",
            samplerate=44100,
            bitrate=192.0,
            bitdepth=16,
            file_location="/music/a.ogg",
            track_hash="Band::Alb::01-01-Song A",
        )
        t3 = Track(
            title="Unique Song",
            artist="Band",
            extension="wav",
            samplerate=44100,
            bitrate=1411.0,
            bitdepth=16,
            file_location="/music/unique.wav",
            track_hash="Band::Alb::01-02-Unique Song",
        )
        db.session.add_all([t1, t2, t3])
        db.session.flush()

        run = ProcessRun(json_path="/tmp/tree.json", total_files=3, created_count=3)
        run.tracks.extend(
            [
                ProcessRunTrack(
                    track_id=t1.id,
                    artist=t1.artist,
                    album="Alb",
                    title=t1.title,
                    disc=1,
                    track_number=1,
                    extension=t1.extension,
                    samplerate=t1.samplerate,
                    bitrate=t1.bitrate,
                    bitdepth=t1.bitdepth,
                    file_location=t1.file_location or "",
                    track_hash=t1.track_hash or "",
                ),
                ProcessRunTrack(
                    track_id=t2.id,
                    artist=t2.artist,
                    album="Alb",
                    title=t2.title,
                    disc=1,
                    track_number=1,
                    extension=t2.extension,
                    samplerate=t2.samplerate,
                    bitrate=t2.bitrate,
                    bitdepth=t2.bitdepth,
                    file_location=t2.file_location or "",
                    track_hash=t2.track_hash or "",
                ),
                ProcessRunTrack(
                    track_id=t3.id,
                    artist=t3.artist,
                    album="Alb",
                    title=t3.title,
                    disc=1,
                    track_number=2,
                    extension=t3.extension,
                    samplerate=t3.samplerate,
                    bitrate=t3.bitrate,
                    bitdepth=t3.bitdepth,
                    file_location=t3.file_location or "",
                    track_hash=t3.track_hash or "",
                ),
            ]
        )
        db.session.add(run)
        db.session.commit()
        run_id = run.id
        t1_id, t2_id, t3_id = t1.id, t2.id, t3.id

    # Run selection page lists the run
    sel_resp = client.get("/dedup/")
    assert sel_resp.status_code == 200
    assert f"Run #{run_id}" in sel_resp.get_data(as_text=True)

    # Validation errors on POST /dedup/run
    assert "Please select a run" in client.post(
        "/dedup/run", data={}, follow_redirects=True
    ).get_data(as_text=True)
    assert "Invalid run selection" in client.post(
        "/dedup/run", data={"run_id": "abc"}, follow_redirects=True
    ).get_data(as_text=True)
    assert "not found" in client.post(
        "/dedup/run", data={"run_id": "9999"}, follow_redirects=True
    ).get_data(as_text=True)

    # Run deduplication via POST /dedup/run -> outer page with iframe
    run_resp = client.post(
        "/dedup/run", data={"run_id": str(run_id)}, follow_redirects=True
    )
    assert run_resp.status_code == 200
    outer_body = run_resp.get_data(as_text=True)
    assert "Deduplication complete" in outer_body
    assert f"/dedup/{run_id}/frame" in outer_body

    frame_resp = client.get(f"/dedup/{run_id}/frame")
    assert frame_resp.status_code == 200
    body = frame_resp.get_data(as_text=True)
    assert "report-compact" in body
    assert "Extension Precedence" in body
    assert "Single Entry" in body
    assert "Golden" in body

    # Verify DB is_golden flags
    with app.app_context():
        assert db.session.get(Track, t1_id).is_golden is True
        assert db.session.get(Track, t2_id).is_golden is False
        assert db.session.get(Track, t3_id).is_golden is True

    # Filter views work cleanly inside the iframe
    clash_resp = client.get(f"/dedup/{run_id}/frame?filter=clashes")
    clash_body = clash_resp.get_data(as_text=True)
    assert "Band::Alb::01-01-Song A" in clash_body
    assert "Band::Alb::01-02-Unique Song" not in clash_body

    golden_resp = client.get(f"/dedup/{run_id}/frame?filter=golden")
    golden_body = golden_resp.get_data(as_text=True)
    assert "/music/a.mp3" in golden_body
    assert "/music/unique.wav" in golden_body
    assert "/music/a.ogg" not in golden_body

    # DB rollback check
    with app.app_context():
        run_obj = db.session.get(ProcessRun, run_id)
        assert run_obj is not None

        def _boom() -> None:
            raise SQLAlchemyError("dedup commit fail")

        monkeypatch.setattr(db.session, "commit", _boom)
        with pytest.raises(ValueError, match="Database error during deduplication"):
            deduplicate_run(run_obj)
