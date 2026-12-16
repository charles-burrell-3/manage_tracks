"""Unit tests for Task 03: grouped run reports and global artist genre cache."""

from __future__ import annotations

import json
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy.exc import SQLAlchemyError
from tinytag import TinyTag

from manage_tracks import create_app
from manage_tracks import genres as genres_mod
from manage_tracks.genres import (
    UNKNOWN_GENRE,
    add_lookup_genre_rule,
    build_run_report,
    bulk_set_artist_genres,
    get_existing_genres,
    lookup_artist_genre,
    resolve_missing_or_listed_genres,
    set_artist_genre,
    sync_artist_genre_cache,
)
from manage_tracks.models import (
    ArtistGenre,
    LookupGenreRule,
    ProcessRun,
    ScanRun,
    ScanRunFile,
    Track,
    db,
)
from manage_tracks.processor import process_scan_run


def _create_wav(path: Path) -> None:
    """Write a minimal valid WAV file."""
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(b"\x00\x00" * 40)


def test_sync_global_genre_cache_and_manual_override(app: Flask) -> None:
    """Global genre cache builds from all DB tracks and preserves manual overrides."""
    with app.app_context():
        db.session.add_all(
            [
                Track(title="T1", artist="The Beatles", genre="Rock"),
                Track(title="T2", artist="The Beatles", genre="Rock"),
                Track(title="T3", artist="The Beatles", genre="Pop"),
                Track(title="T4", artist="Mystery Band", genre=None),
            ]
        )
        db.session.commit()

        cache = sync_artist_genre_cache()
        assert cache["The Beatles"].genre == "Rock"
        assert cache["The Beatles"].source == "tag"
        assert cache["Mystery Band"].genre == UNKNOWN_GENRE
        assert cache["Mystery Band"].source == "unknown"
        assert "ArtistGenre" in repr(cache["Mystery Band"])

        # User supplies a genre for the unknown artist
        updated = set_artist_genre("Mystery Band", "Ambient")
        assert updated.genre == "Ambient"
        assert updated.source == "manual"

        # Track with missing genre is backfilled
        refreshed_track = db.session.query(Track).filter_by(artist="Mystery Band").one()
        assert refreshed_track.genre == "Ambient"

        # Re-syncing preserves the manual override even if new tracks have other tags
        db.session.add(Track(title="T5", artist="Mystery Band", genre="Electronic"))
        db.session.commit()
        cache_after = sync_artist_genre_cache()
        assert cache_after["Mystery Band"].genre == "Ambient"
        assert cache_after["Mystery Band"].source == "manual"


def test_grouped_run_report_and_global_cache_across_runs(
    app: Flask, client: FlaskClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Processed runs group artists, share the global genre cache, and allow edits."""
    f1 = tmp_path / "beatles_1.wav"
    f2 = tmp_path / "beatles_2.wav"
    f3 = tmp_path / "unknown_artist.wav"
    for f in (f1, f2, f3):
        _create_wav(f)

    tags_by_name = {
        "beatles_1.wav": SimpleNamespace(
            artist="Beatles",
            album="Abbey Road",
            title="Come Together",
            genre="Rock",
            track="1",
            disc="1",
            bitrate=1411.0,
            bitdepth=16,
            samplerate=44100,
        ),
        "beatles_2.wav": SimpleNamespace(
            artist="The Beatles",
            album="Let It Be",
            title="Let It Be",
            genre="Rock",
            track="6",
            disc="1",
            bitrate=1411.0,
            bitdepth=16,
            samplerate=44100,
        ),
        "unknown_artist.wav": SimpleNamespace(
            artist="Mysterious Duo",
            album="Lost Tapes",
            title="Signal",
            genre=None,
            track="1",
            disc="1",
            bitrate=1411.0,
            bitdepth=16,
            samplerate=44100,
        ),
    }
    monkeypatch.setattr(TinyTag, "get", lambda p: tags_by_name[Path(p).name])

    with app.app_context():
        scan1 = ScanRun(
            name="Report Run 1",
            source_path=str(tmp_path),
            files_count=3,
        )
        scan1.files.extend(
            [
                ScanRunFile(filename=f1.name, filepath=str(f1)),
                ScanRunFile(filename=f2.name, filepath=str(f2)),
                ScanRunFile(filename=f3.name, filepath=str(f3)),
            ]
        )
        scan2 = ScanRun(
            name="Report Run 2",
            source_path=str(tmp_path),
            files_count=1,
        )
        scan2.files.append(ScanRunFile(filename=f3.name, filepath=str(f3)))
        db.session.add_all([scan1, scan2])
        db.session.commit()

        s1 = process_scan_run(scan1)
        s2 = process_scan_run(scan2)
        assert s1.run_id is not None
        assert s2.run_id is not None
        run1_id = s1.run_id
        run2_id = s2.run_id

        run1 = db.session.get(ProcessRun, run1_id)
        assert run1 is not None
        assert "ProcessRun" in repr(run1)
        assert "ProcessRunArtist" in repr(run1.artists[0])

        report1 = build_run_report(run1)
        assert report1["total_artists"] == 2
        assert report1["known_genre_count"] == 1
        assert report1["unknown_genre_count"] == 1
        by_artist = {row["artist"]: row for row in report1["artists"]}
        assert by_artist["The Beatles"]["track_count"] == 2
        assert by_artist["The Beatles"]["album_count"] == 2
        assert by_artist["The Beatles"]["genre"] == "Rock"
        assert by_artist["Mysterious Duo"]["is_unknown"] is True

    # Reports index lists both runs
    list_resp = client.get("/reports/")
    assert list_resp.status_code == 200
    list_body = list_resp.get_data(as_text=True)
    assert "Run Reports" in list_body
    assert "1 unknown" in list_body

    # Run 1 outer page embeds the report in an iframe
    outer_resp = client.get(f"/reports/{run1_id}")
    assert outer_resp.status_code == 200
    assert f"/reports/{run1_id}/frame" in outer_resp.get_data(as_text=True)

    # Run 1 iframe renders compact report with inline genre input and Top 10 tables
    detail_resp = client.get(f"/reports/{run1_id}/frame")
    assert detail_resp.status_code == 200
    detail_body = detail_resp.get_data(as_text=True)
    assert "report-compact" in detail_body
    assert "Top 10 Groups" in detail_body
    assert "Top 10 Genres" in detail_body
    assert "Top 10 Release Years" in detail_body
    assert "Mysterious Duo" in detail_body
    assert "Provide genre..." in detail_body

    # Unknown-only filter hides known artists in the artists table inside the iframe
    unknown_resp = client.get(f"/reports/{run1_id}/frame?filter=unknown")
    assert unknown_resp.status_code == 200
    unknown_body = unknown_resp.get_data(as_text=True)
    assert 'value="Mysterious Duo"' in unknown_body
    assert 'value="The Beatles"' not in unknown_body

    # User provides a genre for Mysterious Duo from Run 1's report
    update_resp = client.post(
        "/reports/genres/update",
        data={
            "artist": "Mysterious Duo",
            "genre": "Synthwave",
            "next": f"/reports/{run1_id}/frame",
        },
        follow_redirects=True,
    )
    assert update_resp.status_code == 200
    assert "Synthwave" in update_resp.get_data(as_text=True)

    # Because the genre cache is global, Run 2's report immediately shows Synthwave too
    run2_resp = client.get(f"/reports/{run2_id}/frame")
    assert run2_resp.status_code == 200
    run2_body = run2_resp.get_data(as_text=True)
    assert "Synthwave" in run2_body
    assert "Provide genre..." not in run2_body


def test_global_genre_cache_routes_and_error_handling(
    app: Flask, client: FlaskClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Global genre cache page, sync, validation, and DB error paths work cleanly."""
    with app.app_context():
        db.session.add(Track(title="Solo", artist="No Tag Artist", genre=None))
        db.session.commit()

    cache_resp = client.get("/reports/genres")
    assert cache_resp.status_code == 200
    assert "No Tag Artist" in cache_resp.get_data(as_text=True)

    unknown_cache_resp = client.get("/reports/genres?filter=unknown")
    assert unknown_cache_resp.status_code == 200
    assert "No Tag Artist" in unknown_cache_resp.get_data(as_text=True)

    sync_resp = client.post("/reports/genres/sync", follow_redirects=True)
    assert sync_resp.status_code == 200
    assert "Global genre cache synced" in sync_resp.get_data(as_text=True)

    # Empty genre shows error flash and ignores external next URL
    bad_update = client.post(
        "/reports/genres/update",
        data={"artist": "No Tag Artist", "genre": "   ", "next": "https://evil.test"},
        follow_redirects=True,
    )
    assert bad_update.status_code == 200
    assert "Genre is required" in bad_update.get_data(as_text=True)

    with app.app_context():
        with pytest.raises(ValueError, match="Artist name is required"):
            set_artist_genre("", "Jazz")

        def _boom() -> None:
            raise SQLAlchemyError("commit failed")

        monkeypatch.setattr(db.session, "commit", _boom)
        with pytest.raises(ValueError, match="Unable to save genre"):
            set_artist_genre("No Tag Artist", "Jazz")

        db.session.add(Track(title="New", artist="Brand New Artist", genre="Funk"))
        with pytest.raises(ValueError, match="Unable to update global genre cache"):
            sync_artist_genre_cache()

        assert (
            db.session.query(ArtistGenre).filter_by(artist="No Tag Artist").count() == 1
        )


def test_edit_existing_genre_and_autocomplete_suggestions(
    app: Flask, client: FlaskClient
) -> None:
    """Existing genres can be edited and power autocomplete datalists/suggestions."""
    with app.app_context():
        db.session.add_all(
            [
                Track(title="T1", artist="The Beatles", genre="Rock"),
                Track(title="T2", artist="Miles Davis", genre="Jazz"),
                Track(title="T3", artist="Mystery", genre=None),
            ]
        )
        db.session.commit()
        sync_artist_genre_cache()

        assert get_existing_genres() == ["Jazz", "Rock"]

    sug_resp = client.get("/reports/genres/suggestions")
    assert sug_resp.status_code == 200
    assert sug_resp.get_json() == {"genres": ["Jazz", "Rock"]}

    page_resp = client.get("/reports/genres")
    body = page_resp.get_data(as_text=True)
    assert '<datalist id="existing-genres-list">' in body
    assert '<option value="Jazz"></option>' in body
    assert '<option value="Rock"></option>' in body

    edit_resp = client.post(
        "/reports/genres/update",
        data={
            "artist": "The Beatles",
            "genre": "Classic Rock",
            "next": "/reports/genres",
        },
        follow_redirects=True,
    )
    assert edit_resp.status_code == 200
    assert "Classic Rock" in edit_resp.get_data(as_text=True)

    with app.app_context():
        entry = db.session.query(ArtistGenre).filter_by(artist="The Beatles").one()
        assert entry.genre == "Classic Rock"
        assert entry.source == "manual"
        track = db.session.query(Track).filter_by(artist="The Beatles").one()
        assert track.genre == "Classic Rock"


def test_lookup_genre_rules_and_best_effort_lookup(
    app: Flask, client: FlaskClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Best-effort lookup resolves unknown artists and user-listed genre artists."""
    with app.app_context():
        db.session.add_all(
            [
                Track(title="A", artist="Unknown Tag Band", genre=None),
                Track(title="B", artist="Generic Tag Band", genre="Other"),
                Track(title="C", artist="Known Band", genre="Jazz"),
            ]
        )
        db.session.commit()
        sync_artist_genre_cache()

    add_resp = client.post(
        "/reports/genres/lookup-rules",
        data={"genre_name": "Other", "next": "/reports/genres"},
        follow_redirects=True,
    )
    assert add_resp.status_code == 200
    assert "to auto-lookup genres." in add_resp.get_data(as_text=True)

    with app.app_context():
        r1 = add_lookup_genre_rule("other")
        assert "LookupGenreRule" in repr(r1)
        assert db.session.query(LookupGenreRule).count() == 1
        rule_id = r1.id

    filter_resp = client.get("/reports/genres?filter=lookup")
    filter_body = filter_resp.get_data(as_text=True)
    assert "Unknown Tag Band" in filter_body
    assert "Generic Tag Band" in filter_body
    assert "Known Band" not in filter_body

    fake_results = {
        "Unknown Tag Band": "Indie Rock",
        "Generic Tag Band": "Funk",
    }
    monkeypatch.setattr(
        genres_mod, "lookup_artist_genre", lambda name: fake_results.get(name)
    )

    with app.app_context():
        stats = resolve_missing_or_listed_genres(
            lookup_fn=lambda name: fake_results.get(name)
        )
        assert stats == {"attempted": 2, "resolved": 2, "unresolved": 0}
        assert (
            db.session.query(ArtistGenre)
            .filter_by(artist="Unknown Tag Band")
            .one()
            .genre
            == "Indie Rock"
        )
        assert (
            db.session.query(ArtistGenre)
            .filter_by(artist="Generic Tag Band")
            .one()
            .genre
            == "Funk"
        )
        assert (
            db.session.query(Track).filter_by(artist="Generic Tag Band").one().genre
            == "Funk"
        )

    route_lookup = client.post(
        "/reports/genres/lookup",
        data={"next": "/reports/genres"},
        follow_redirects=True,
    )
    assert route_lookup.status_code == 200
    assert "No unknown or auto-lookup genres needed resolution." in (
        route_lookup.get_data(as_text=True)
    )

    del_resp = client.post(
        f"/reports/genres/lookup-rules/{rule_id}/delete",
        data={"next": "/reports/genres"},
        follow_redirects=True,
    )
    assert del_resp.status_code == 200
    assert "Removed genre from auto-lookup list." in del_resp.get_data(as_text=True)


def test_lookup_artist_genre_itunes_and_musicbrainz_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """lookup_artist_genre tries iTunes first and falls back to MusicBrainz."""
    assert lookup_artist_genre("Unknown Artist") is None

    def _itunes_hit(url: str, timeout: float = 5.0) -> object:
        assert "itunes.apple.com" in url
        return {"results": [{"primaryGenreName": "Alternative"}]}

    monkeypatch.setattr(genres_mod, "_fetch_json", _itunes_hit)
    assert lookup_artist_genre("Radiohead") == "Alternative"

    def _mb_fallback(url: str, timeout: float = 5.0) -> object:
        if "itunes.apple.com" in url:
            return {"results": []}
        return {
            "artists": [
                {
                    "tags": [
                        {"count": 2, "name": "pop"},
                        {"count": 10, "name": "post-punk"},
                    ]
                }
            ]
        }

    monkeypatch.setattr(genres_mod, "_fetch_json", _mb_fallback)
    assert lookup_artist_genre("Algiers") == "Post-Punk"


def test_bulk_update_artist_genres_save_all_and_apply_selected(
    app: Flask, client: FlaskClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mass edits support saving all changed inline rows and applying to selected."""
    with app.app_context():
        db.session.add_all(
            [
                Track(title="T1", artist="Artist A", genre="Rock"),
                Track(title="T2", artist="Artist B", genre=None),
                Track(title="T3", artist="Artist C", genre=None),
            ]
        )
        db.session.commit()
        sync_artist_genre_cache()

    # Save all changed inline rows (Artist A unchanged, Artist B & C updated)
    resp_save = client.post(
        "/reports/genres/bulk-update",
        data={
            "action": "save_all",
            "next": "/reports/genres",
            "artists": ["Artist A", "Artist B", "Artist C"],
            "original_genres": ["Rock", "", ""],
            "genres": ["Rock", "Ambient", "Funk"],
        },
        follow_redirects=True,
    )
    assert resp_save.status_code == 200
    assert "Updated global genres for 2 artists." in resp_save.get_data(as_text=True)

    with app.app_context():
        assert (
            db.session.query(ArtistGenre).filter_by(artist="Artist A").one().source
            == "tag"
        )
        assert (
            db.session.query(ArtistGenre).filter_by(artist="Artist B").one().genre
            == "Ambient"
        )
        assert (
            db.session.query(ArtistGenre).filter_by(artist="Artist C").one().genre
            == "Funk"
        )
        assert (
            db.session.query(Track).filter_by(artist="Artist B").one().genre
            == "Ambient"
        )

    # Submitting with no changes reports cleanly
    resp_noop = client.post(
        "/reports/genres/bulk-update",
        data={
            "action": "save_all",
            "next": "/reports/genres",
            "artists": ["Artist A"],
            "original_genres": ["Rock"],
            "genres": ["Rock"],
        },
        follow_redirects=True,
    )
    assert "No genre changes detected." in resp_noop.get_data(as_text=True)

    # Apply one genre to multiple checkbox-selected artists
    resp_apply = client.post(
        "/reports/genres/bulk-update",
        data={
            "action": "apply_selected",
            "next": "/reports/genres",
            "selected_artists": ["Artist A", "Artist C"],
            "bulk_genre": "Electronic",
        },
        follow_redirects=True,
    )
    assert resp_apply.status_code == 200
    assert "Updated global genres for 2 artists." in resp_apply.get_data(as_text=True)

    with app.app_context():
        assert (
            db.session.query(ArtistGenre).filter_by(artist="Artist A").one().genre
            == "Electronic"
        )
        assert (
            db.session.query(ArtistGenre).filter_by(artist="Artist C").one().genre
            == "Electronic"
        )

    # Validation warnings for apply_selected
    resp_no_sel = client.post(
        "/reports/genres/bulk-update",
        data={"action": "apply_selected", "bulk_genre": "Jazz"},
        follow_redirects=True,
    )
    assert "Select at least one artist" in resp_no_sel.get_data(as_text=True)

    resp_no_genre = client.post(
        "/reports/genres/bulk-update",
        data={"action": "apply_selected", "selected_artists": ["Artist A"]},
        follow_redirects=True,
    )
    assert "Enter a genre to apply" in resp_no_genre.get_data(as_text=True)

    # DB rollback check
    with app.app_context():
        assert bulk_set_artist_genres([]) == 0

        def _boom() -> None:
            raise SQLAlchemyError("bulk commit failed")

        monkeypatch.setattr(db.session, "commit", _boom)
        with pytest.raises(ValueError, match="Unable to save bulk genre updates"):
            bulk_set_artist_genres([("Artist A", "Blues")])


def test_external_json_genre_cache_persists_across_fresh_db(tmp_path: Path) -> None:
    """External JSON genre cache is created on launch and survives a fresh DB."""
    cache_file = tmp_path / "genre_cache.json"
    db1 = tmp_path / "db1.sqlite"
    app1 = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db1}",
            "GENRE_CACHE_FILE": str(cache_file),
        }
    )
    assert cache_file.exists()

    with app1.app_context():
        set_artist_genre("The Beatles", "Classic Rock")
        db.session.remove()
        db.engine.dispose()

    saved_json = json.loads(cache_file.read_text(encoding="utf-8"))
    assert saved_json["genres"]["The Beatles"]["genre"] == "Classic Rock"
    assert saved_json["genres"]["The Beatles"]["source"] == "manual"

    # Launch with a totally brand-new DB pointing at the same JSON cache file
    db2 = tmp_path / "db2.sqlite"
    app2 = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db2}",
            "GENRE_CACHE_FILE": str(cache_file),
        }
    )
    with app2.app_context():
        restored = db.session.query(ArtistGenre).filter_by(artist="The Beatles").one()
        assert restored.genre == "Classic Rock"
        assert restored.source == "manual"
        db.session.remove()
        db.engine.dispose()


def test_saved_runs_tracks_hashes_and_reprocess_ui(
    app: Flask, client: FlaskClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run tracks and dedup hashes are saved, shown on report, and indicated on UI."""
    f1 = tmp_path / "dup1.wav"
    f2 = tmp_path / "dup2.wav"
    _create_wav(f1)
    _create_wav(f2)

    same_tag = SimpleNamespace(
        artist="The Beatles",
        album="Abbey Road",
        title="Something",
        genre="Rock",
        track="2",
        disc="1",
        bitrate=1411.0,
        bitdepth=16,
        samplerate=44100,
    )
    monkeypatch.setattr(TinyTag, "get", lambda _p: same_tag)

    json_file = tmp_path / "saved_run.json"
    json_file.write_text(
        json.dumps(
            {
                "files": [
                    {"filename": f1.name, "filepath": str(f1)},
                    {"filename": f2.name, "filepath": str(f2)},
                ]
            }
        ),
        encoding="utf-8",
    )

    with app.app_context():
        scan = ScanRun(
            name="Dup Run",
            source_path=str(tmp_path),
            files_count=2,
        )
        scan.files.extend(
            [
                ScanRunFile(filename=f1.name, filepath=str(f1)),
                ScanRunFile(filename=f2.name, filepath=str(f2)),
            ]
        )
        db.session.add(scan)
        db.session.commit()
        summary = process_scan_run(scan)
        assert summary.run_id is not None
        run_id = summary.run_id
        run = db.session.get(ProcessRun, run_id)
        assert run is not None
        assert len(run.tracks) == 2
        assert "ProcessRunTrack" in repr(run.tracks[0])

    # Outer report page has Re-process Run button and iframe; iframe has dedup hash
    report_outer = client.get(f"/reports/{run_id}")
    outer_body = report_outer.get_data(as_text=True)
    assert "Re-process Run" in outer_body
    assert f"/reports/{run_id}/frame" in outer_body

    report_resp = client.get(f"/reports/{run_id}/frame")
    report_body = report_resp.get_data(as_text=True)
    assert "The Beatles::Abbey Road::01-02-Something" in report_body
    assert "Duplicate" in report_body

    # /process indicates the past run is saved and offers Re-process
    proc_resp = client.get("/process")
    proc_body = proc_resp.get_data(as_text=True)
    assert f"Saved (Run #{run_id})" in proc_body
    assert "Re-process" in proc_body


def test_run_report_top_10_groups_genres_and_release_years(
    app: Flask, client: FlaskClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run report computes and caps Top 10 groups, genres, and release years."""
    files_payload = []
    tags_by_name: dict[str, object] = {}
    for idx in range(12):
        wav = tmp_path / f"t_{idx}.wav"
        _create_wav(wav)
        files_payload.append({"filename": wav.name, "filepath": str(wav)})
        tags_by_name[wav.name] = SimpleNamespace(
            artist=f"Group {idx:02d}",
            album=f"Album {idx:02d}",
            title=f"Track {idx:02d}",
            genre=f"Genre {idx:02d}",
            year=f"{1990 + idx}-05-01",
            track=str(idx + 1),
            disc="1",
            bitrate=1411.0,
            bitdepth=16,
            samplerate=44100,
        )

    # Add two extra tracks for Group 00 / Genre 00 / Year 1990 so it ranks #1
    for extra in range(2):
        wav = tmp_path / f"extra_{extra}.wav"
        _create_wav(wav)
        files_payload.append({"filename": wav.name, "filepath": str(wav)})
        tags_by_name[wav.name] = SimpleNamespace(
            artist="Group 00",
            album="Album 00",
            title=f"Bonus {extra}",
            genre="Genre 00",
            year="1990",
            track=str(extra + 20),
            disc="1",
            bitrate=1411.0,
            bitdepth=16,
            samplerate=44100,
        )

    monkeypatch.setattr(TinyTag, "get", lambda p: tags_by_name[Path(p).name])

    with app.app_context():
        top10_scan = ScanRun(
            name="Top 10 Scan",
            source_path=str(tmp_path),
            files_count=len(files_payload),
        )
        top10_scan.files.extend(
            ScanRunFile(filename=item["filename"], filepath=item["filepath"])
            for item in files_payload
        )
        db.session.add(top10_scan)
        db.session.commit()

        summary = process_scan_run(top10_scan)
        assert summary.run_id is not None
        run_id = summary.run_id
        run = db.session.get(ProcessRun, run_id)
        assert run is not None
        report = build_run_report(run)

        assert len(report["top_groups"]) == 10
        assert report["top_groups"][0] == {
            "name": "Group 00",
            "count": 3,
            "albums": 1,
        }
        assert len(report["top_genres"]) == 10
        assert report["top_genres"][0] == {"name": "Genre 00", "count": 3}
        assert len(report["top_release_years"]) == 10
        assert report["top_release_years"][0] == {"year": 1990, "count": 3}

    frame_resp = client.get(f"/reports/{run_id}/frame")
    frame_body = frame_resp.get_data(as_text=True)
    assert "Group 00" in frame_body
    assert "Genre 00" in frame_body
    assert "1990" in frame_body


def test_delete_run_report_and_rollback(
    app: Flask, client: FlaskClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /reports/<run_id>/delete removes the run report and handles DB errors."""
    with app.app_context():
        run = ProcessRun(run_name="Disposable Run", total_files=1, created_count=1)
        db.session.add(run)
        db.session.commit()
        run_id = run.id

    # Unknown run returns 404
    assert client.post("/reports/9999/delete").status_code == 404

    # DB error rolls back cleanly
    def _boom() -> None:
        raise SQLAlchemyError("delete fail")

    monkeypatch.setattr(db.session, "commit", _boom)
    err_resp = client.post(f"/reports/{run_id}/delete", follow_redirects=True)
    assert err_resp.status_code == 200
    assert "Unable to delete run report" in err_resp.get_data(as_text=True)
    monkeypatch.undo()

    # Normal delete removes ProcessRun cleanly
    del_resp = client.post(f"/reports/{run_id}/delete", follow_redirects=True)
    assert del_resp.status_code == 200
    assert f"Deleted run report #{run_id}" in del_resp.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(ProcessRun, run_id) is None
