# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Semantic Versioning Overview

Version numbers follow the `MAJOR.MINOR.PATCH` format (e.g., `v1.2.3`):

- **MAJOR** (`X.0.0`): Incremented for incompatible or breaking changes (such as removing features, changing JSON schemas, or altering required APIs).
- **MINOR** (`0.Y.0`): Incremented when adding new, backward-compatible functionality (e.g., new web UI features, routes, or options).
- **PATCH** (`0.0.Z`): Incremented for backward-compatible bug fixes, documentation updates, and minor internal improvements.
- **Pre-1.0 (`0.Y.Z`)**: While the major version is `0`, the project is in initial development and anything may change at any time.

When tagging a new release (`git tag vX.Y.Z`), move relevant items from `[Unreleased]` into a dated `## [vX.Y.Z] - YYYY-MM-DD` section grouped under `Added`, `Changed`, `Deprecated`, `Removed`, `Fixed`, or `Security`.

## [Unreleased]

## [v0.12.0] - 2026-12-19 — "Last" (Pre-Release)

### Added
- Task 13: Separate **Apple Music Favorite Statuses** view (`/favorites/` and `/favorites/frame`) backed by fast bulk JXA sync (`itunes_favorites.py`, `ItunesTrackFavorite` model, `FavoriteSyncJobManager` with live progress indicator and disabled sync button), featuring a **Favorite Status Overview** (KPIs, distribution bar, per-status breakdown for Favorited, Disliked, and Unmarked) displayed above the filterable **Song Listings**.
- Task 12: Separate **iTunes Groupings Report** (`/groupings/` and `/groupings/frame`) powered by macOS's native `iTunesLibrary` framework via a cached compiled Swift helper (`itunes_groupings.py`, `ItunesTrackGrouping` model, `GroupingSyncJobManager` with live progress indicator, elapsed timer, and disabled sync button while syncing), supporting both global and per-run scoped views linked from the navbar and Run Reports.

## [v0.11.0] - 2026-12-16 — "Kiwi" (Pre-Release)

### Changed
- Added option to delete existing run reports (`POST /reports/<run_id>/delete`) with Bootstrap confirmation modals on `/reports/` and `/reports/<run_id>`.
- Task 11: Initial directory scan runs and processed track outputs are now stored exclusively in SQLAlchemy (`ScanRun` with unique `name`, `ScanRunFile`, `Track`, `ProcessRun`, `ProcessRunArtist`, and `ProcessRunTrack`) with all JSON file-tree export/import processing paths removed, live (`/api/scans/check-name`) and server-side duplicate run-name alerts, and DB-backed track processing (`process_scan_run()`).

## [v0.10.0] - 2026-12-16 — "Joy of My Life" (Pre-Release)

### Changed
- Task 10: Refactored all application modules (`src/manage_tracks/`) for clean code readability, decomposed single-responsibility helpers, centralized `TypedDict` definitions in `types.py`, and explicit type annotations on standalone variables, function inputs, and outputs.

## [v0.9.0] - 2026-12-14 — "I Got Heaven" (Pre-Release)

### Added
- Task 09: Option to execute the planned `Artist / Release (Album) / Disc` directory structure on disk (`POST /copy/<run_id>/execute-plan`, `execute_directory_plan()`) without copying any audio files, with `directories_created_at` persistence and **Folders Created** status badges.

## [v0.8.0] - 2026-12-12 — "Head Underwater" (Pre-Release)

### Added
- Added a **Scanned** date/time column (`YYYY-MM-DD HH:MM`) to the Recent Scans and Previously Scanned Paths tables.

## [v0.7.0] - 2026-12-11 — "Groove is in the Heart" (Pre-Release)

### Added
- Task 07: Compact I-Frame report architecture (`report_embed_base.html`, `report_iframe` macro, `.report-compact` styling, live light/dark iframe theme sync) for Run Reports, Deduplication Reports, and Copy Plan Reports.
- Release year extraction (`release_year` on `Track` and `ProcessRunTrack`) and per-run **Top 10 Groups**, **Top 10 Genres**, and **Top 10 Release Years** summary tables in Run Reports.

## [v0.6.0] - 2026-12-09 — "Fat Bottomed Girls" (Pre-Release)

### Added
- Task 06: Golden-track copy planner (`copy_planner.py`) building `Artist / Release (Album) / Disc / [tracks]` destinations, persisting `destination_path` in SQLAlchemy (`tracks` & `process_run_tracks`) without copying files, and presenting the `/copy` planner and `/copy/<run_id>` hierarchical preview report UI.
- MIT `LICENSE`, SPDX license metadata in `pyproject.toml`, and license badge in `README.md`.
- GitHub Actions CI workflow (`.github/workflows/ci.yml`) running `ruff` lint/format checks, `pytest` (>= 80% coverage), and `uv build`, plus status and stack badges in `README.md`.

## [v0.5.0] - 2026-12-09 — "Earthshine" (Pre-Release)

### Added
- Task 05: Track deduplication engine (`deduplication.py`) grouping run tracks by `track_hash`, selecting golden tracks via the quality rubric (extension precedence → sample rate → bit rate → bit depth → random), persisting `is_golden` in SQLAlchemy (`tracks` & `process_run_tracks`), and presenting the `/dedup` run selector and `/dedup/<run_id>` deduplication report UI.

## [v0.4.0] - 2026-12-09 — "Dance Hall Days" (Pre-Release)

### Added
- Task 04: External JSON genre cache (`GENRE_CACHE_FILE`, created on launch from DB, hydrated into fresh DBs, and reloaded from DB after every genre save).
- Deduplication track hash format `{artist}::{album}::{disc:02d}-{track:02d}-{title}` stored in `tracks` and `process_run_tracks` and displayed on Run Reports with duplicate highlighting.
- Persistent `ProcessRunTrack` storage per run, **Saved** indicators on `/`, `/process`, and `/reports/`, and one-click **Re-process** controls for past runs.

## [v0.3.0] - 2026-12-09 — "Chameleon" (Pre-Release)

### Added
- Mass genre editing on Run Reports and Global Genre Cache (`POST /reports/genres/bulk-update`), supporting **Save All Changes** across inline rows and **Apply to Selected** for checkbox-selected artists.
- Editing existing artist genres on both Run Reports and Global Genre Cache, HTML5 autocomplete (`<datalist>` + `/reports/genres/suggestions`) populated from existing known genres, user-configurable auto-lookup genre list (`LookupGenreRule`), and best-effort genre lookup (`POST /reports/genres/lookup` via iTunes Search API with MusicBrainz fallback).
- Task 03: Grouped artist summaries per processed run (`ProcessRun` / `ProcessRunArtist`), global `ArtistGenre` cache shared across all runs, `/reports` and `/reports/<run_id>` run report pages, `/reports/genres` global genre cache UI, and inline genre assignment for `"unknown"` artists.

## [v0.2.0] - 2026-12-09 — "Beat My Guest" (Pre-Release)

### Added
- Live elapsed and total processing time display in the track-processing progress view and completion modal.
- Multi-threaded track metadata extraction (`ThreadPoolExecutor`) configurable via `PROCESS_MAX_THREADS` (default `10`).
- Live-updating Bootstrap progress bar and automatic button disabling while processing a JSON file (`POST /api/process/start`, `GET /api/process/status/<job_id>`, `static/js/process_progress.js`).
- `make reset-db` target backed by the `flask reset-db` CLI command to drop and recreate all database tables cleanly.
- Task 02: Audio metadata extraction (`tinytag`), `Track` dataclass with `clean_title` and `extension_precedence`, artist normalization (`normalization/keys.py`, `mapping.py`, `strips.py`), SQLAlchemy batch upsert processor, and `/process` web UI (plus one-click **Process** button on previously scanned paths).

## [v0.1.0] - 2026-12-09 — "Acid Raindrops" (Pre-Release)

### Added
- Tracked git pre-commit hook (`.githooks/pre-commit`) that runs `ruff` lint/format checks and `pytest` (>= 80% coverage) before each commit.
- Ability to create a new destination folder directly inside the directory picker modal (`POST /api/browse/mkdir`).
- Web-based Bootstrap directory picker modal (`/api/browse`) for selecting source and destination directories, plus customizable JSON output filename.
- Task 01: Recursive audio file scanner (`.mp3`, `.m4a`, `.wav`, `.ogg`) with JSON file-tree export, `ScanRun` history model, Bootstrap completion popup modal, and `REQUIREMENTS.md`.
- Initial Flask application factory (`create_app`) and Blueprint structure managed with `uv`.
- SQLAlchemy `Track` model with full CRUD routes (list, create, view, edit, delete).
- Responsive Bootstrap 5 UI with reusable Jinja2 templates and macros.
- Light and dark theme switcher persisted in `localStorage` with OS preference detection.
- `Makefile`, `README.md`, `CHANGELOG.md`, `ruff` linting, and `pytest` suite enforcing >= 80% coverage.
