# Task 01

## Overview
Build a clean, minimal Bootstrap-based web interface to recursively scan a user-specified disk or external hard drive location for eligible audio files and export the resulting file tree to a user-specified local JSON file.

## Requirements
- **UI & Styling**:
  - Develop all CSS using Bootstrap 5 as much as possible.
  - Keep the interface clean and minimal, supporting both light and dark themes on desktop and mobile viewports.
  - Perform all user interaction exclusively through the web interface.
- **Directory Scanning**:
  - Allow the user to select the source directory on a local disk or external hard drive via a web-based directory picker.
  - Recursively traverse all subdirectories under the specified location.
  - Collect all eligible audio files ending with `.mp3`, `.m4a`, `.wav`, or `.ogg` (case-insensitive).
- **JSON Export**:
  - Allow the user to select the destination directory via a web-based directory picker (with the ability to create a new folder directly in the picker) and specify the name of the generated JSON file.
  - Save the discovered file tree to that file in JSON format:
    ```json
    {
      "files": [
        {
          "filename": "",
          "filepath": ""
        }
      ]
    }
    ```
- **Completion Feedback**:
  - Upon completion of the scan and file save, display a popup (Bootstrap modal) showing the total number of eligible files read.


# Task 02

## Overview
Process a JSON list of audio file paths (generated in Task 01), extract audio metadata into a structured `Track` dataclass, clean titles, normalize artist names, and persist tracks in SQLAlchemy—with a web UI option to start processing for paths that have already been scanned.

## Requirements
- **JSON Input & Web Trigger**:
  - Load audio file paths from a Task 01 JSON file (`{"files": [{"filename": ..., "filepath": ...}]}`).
  - Provide a web interface option (`/process` and directly from the Recent Scans table on `/`) to start processing for paths that have already been scanned, or for a custom JSON file path.
- **Track Dataclass & Metadata**:
  - Populate a `Track` dataclass with `artist`, `album`, `title`, `track_number`, `extension`, `file_location`, `track_hash`, `bitrate`, `bitdepth`, `samplerate`, and `disc` (defaulting to `1`).
  - Clean track titles via `clean_title` (replacing `,` with `-` and `"` with `'`).
  - Support extension precedence ordering: `mp3` (10) > `mp2` (9) > `mp1` (8) > `m4a` (7) > `wav` (6) > `ogg` (5) > other (`-1`).
- **Artist Normalization**:
  - Store canonical artist constants in `normalization/keys.py`, explicit mappings in `normalization/mapping.py`, and collaborating/featured artist strip names in `normalization/strips.py`.
  - Normalize artists via `normalize_artist()` (mapping lookup followed by `_normalize_featuring()`).
- **Persistence & Feedback**:
  - Extract audio metadata and file hashes concurrently using a thread pool (`ThreadPoolExecutor`), with max worker threads configurable via the `PROCESS_MAX_THREADS` environment variable (default `10`).
  - Upsert processed tracks into SQLAlchemy (keyed by `file_location`).
  - Disable the **Process** button for a JSON file while it is actively processing and display a live-updating Bootstrap progress bar (percentage, file count, current file, and created/updated/skipped counts) followed by a completion modal.
  - Provide a `make reset-db` target (`flask reset-db`) to cleanly drop and recreate the database.


# Task 03

## Overview
Group all artists for each processed run, maintain a global artist genre cache across all artists in the database, generate a report for each processed run, and allow the user to provide a genre whenever an artist's genre is `"unknown"`.

## Requirements
- **Grouped Artists per Processed Run**:
  - Record each completed Task 02 run (`ProcessRun`) along with its grouped artist summaries (`ProcessRunArtist`: artist name, track count, and album count).
- **Global Artist Genre Cache**:
  - Maintain a global `ArtistGenre` table covering all artists in the database, populated from audio file genre tags (defaulting to `"unknown"` when missing) and shared across all runs.
  - Preserve user-provided (`manual`) genre assignments across subsequent processing runs and cache syncs.
- **Run Report, Editing, Autocomplete & Best-Effort Lookup**:
  - Provide a **Reports** web view (`/reports` and `/reports/<run_id>`) displaying grouped artists, track/album counts, genre breakdown, and `Unknown` / `Needs Lookup` filters.
  - Allow providing genres for `"unknown"` artists and editing existing genres for any artist on both the Run Report and Global Genre Cache pages—including mass inline edits (**Save All Changes**) and bulk assignment to selected artists (**Apply to Selected**)—with HTML5 `<datalist>` autocomplete populated from existing known genres in the database.
  - Provide a **Global Genre Cache** page (`/reports/genres`) to inspect, sync, edit, and manage a user-provided list of genres (`LookupGenreRule`, e.g., `Other`, `Misc`) that should also trigger best-effort auto-lookup.
  - Perform best-effort genre lookup (`POST /reports/genres/lookup` via iTunes Search API with MusicBrainz fallback) for any artist whose genre is `"unknown"` or belongs to the user-provided lookup list.


# Task 04

## Overview
Persist the global genre cache in an external JSON file that survives fresh databases, generate standardized deduplication track hashes stored in the DB and shown on run reports, and persist all processed runs and their tracks in the DB with clear UI indicators and re-processing support.

## Requirements
- **External JSON Genre Cache**:
  - On application launch (`create_app`), create an external JSON genre cache file (`GENRE_CACHE_FILE`, defaulting to `instance/genre_cache.json`) from the DB if not present; if already present, hydrate the DB from it so even a brand-new DB retains cached genres.
  - Whenever genre edits or reports are saved, update the database first and then reload/rewrite the JSON cache file from the DB.
- **Deduplication Track Hashes**:
  - Compute each track's deduplication hash as `{artist}::{album}::{disc}-{track_number}-{title}`, zero-padding both `disc` and `track_number` when less than `10` (e.g., `01-03`).
  - Store `track_hash` in the database (`tracks` and `process_run_tracks`) and display it on the Run Report (`/reports/<run_id>`) with duplicate hash highlighting.
- **Saved Past Runs & Re-Processing**:
  - Store every processed run (`ProcessRun`) and all of its processed tracks (`ProcessRunTrack`) in SQLAlchemy so past runs do not need to be reprocessed.
  - Clearly indicate saved past runs on `/`, `/process`, and `/reports/` with direct links to their saved reports and a **Re-process** option to re-run any past run on demand.


# Task 05

## Overview
Allow the user to select a processed run for deduplication, group tracks in that run by deduplication hash, mark golden tracks in the database using a deterministic quality rubric (with random tie-breaking), and present a deduplication report.

## Requirements
- **Run Selection**:
  - Provide a web interface (`/dedup/`) allowing the user to select any saved processed run for deduplication (plus a **Deduplicate** shortcut on each Run Report).
- **Hash Grouping & Golden Track Rubric**:
  - Group all tracks in the selected run by `track_hash`.
  - For single-entry hashes, mark the track as `is_golden = True` (`Single Entry`).
  - For clashing hashes (2+ tracks sharing a hash), select the golden track by moving down the rubric chain:
    1. Higher extension precedence (`mp3 > mp2 > mp1 > m4a > wav > ogg > other`)
    2. Higher sample rate
    3. Higher bit rate
    4. Higher bit depth
    5. Random choice if all metrics tie
- **Database Persistence & Report**:
  - Persist `is_golden` on both `tracks` and `process_run_tracks` (plus `golden_reason` and `ProcessRun.deduplicated_at`).
  - Present a Deduplication Report (`/dedup/<run_id>`) showing Total Tracks, Golden Tracks, Duplicates, Clashing Groups, filters (`All Groups`, `Clashes Only`, `Golden Only`), and the winning rubric reason for each group.


# Task 06

## Overview
Plan copying golden tracks from their original file paths into a structured folder hierarchy underneath a user-specified base folder, save the planned destination paths in the database, and present a preview report without copying any files yet.

## Requirements
- **Destination Folder Selection**:
  - Provide a web interface (`/copy/`) allowing the user to select a deduplicated run and pick (or create) a destination root folder via the Bootstrap directory picker.
- **Target Folder Hierarchy**:
  - Construct each golden track's planned destination path underneath the chosen base folder using:
    ```text
    <base_folder>/
    └── Artist/
        └── Release (Album)/
            └── Disc <NN>/
                └── <track_filename>
    ```
  - Sanitize filesystem-unsafe characters and fall back to `Unknown Artist` / `Unknown Album` when metadata is absent.
- **Dry-Run Report & Database Persistence**:
  - Do **not** copy any audio files or create track subdirectories on disk during this step.
  - Save the planned `destination_path` for all golden tracks in SQLAlchemy (`tracks.destination_path`, `process_run_tracks.destination_path`, and `process_runs.copy_destination_root`).
  - Present a hierarchical Copy Plan Report (`/copy/<run_id>`) displaying `Artist` → `Release (Album)` → `Disc` → `[tracks]` with original and planned destination paths.


# Task 07

## Overview
Clean up the report UI by embedding every report inside its own scrollable compact I-Frame with smaller typography, and add a Top 10 summary (Groups, Genres, and Release Years) for every processed run.

## Requirements
- **Compact I-Frame Reports**:
  - Embed all reports—Run Report (`/reports/<run_id>` → `/reports/<run_id>/frame`), Deduplication Report (`/dedup/<run_id>` → `/dedup/<run_id>/frame`), and Copy Plan Report (`/copy/<run_id>` → `/copy/<run_id>/frame`)—inside their own scrollable `<iframe>` so users do not need to scroll the entire outer page.
  - Use a dedicated compact embedded layout (`report_embed_base.html` + `.report-compact` CSS) with smaller text and dense Bootstrap tables so all details fit cleanly without widening the screen, while syncing light/dark theme changes with the parent page.
- **Run Top 10 Report**:
  - Capture `release_year` from audio metadata (`TinyTag.year`) and persist it in SQLAlchemy (`tracks.release_year` and `process_run_tracks.release_year`).
  - For each processed run, compute and display:
    - **Top 10 Groups** (artists ranked by track count)
    - **Top 10 Genres** (ranked by track count using the global genre cache)
    - **Top 10 Release Years** (ranked by track count)


# Task 09

## Overview
After presenting the Copy Plan Report, allow the user to execute the planned directory structure on disk without copying any audio files.

## Requirements
- **Execute Directory Plan Option**:
  - Add an **Execute Directory Plan (No Copy)** action (`POST /copy/<run_id>/execute-plan`) on the Copy Plan Report (`/copy/<run_id>`).
  - Create all planned `<base>/<Artist>/<Release (Album)>/<Disc NN>` directories on disk.
  - Do **not** copy any audio files during this step.
- **Persistence & Status Feedback**:
  - Record `ProcessRun.directories_created_at` in SQLAlchemy when executed.
  - Display execution feedback (created vs already-existing folder counts), show a **Directory Plan Executed** banner in the report iframe, and mark runs with a **Folders Created** badge on `/copy/`.


# Task 10

## Overview
Refactor the codebase to adhere to clean code standards with human-readable function, parameter, and attribute names, decomposed single-responsibility helpers, and explicit type annotations on standalone variables, function inputs, and function outputs.

## Requirements
- **Shared Explicit Types**:
  - Centralize structured `TypedDict` definitions in `src/manage_tracks/types.py` (replacing untyped `dict[str, Any]` / `dict[str, object]` payloads across services and routes).
- **Clean Code & Human-Readable Naming**:
  - Use clear, descriptive names for functions, parameters, and local variables throughout `src/manage_tracks/`.
  - Extract cohesive helper functions (`_resolve_existing_directory`, `_validate_single_path_name`, `_upsert_track_record`, `_build_process_run_record`, `_build_top_groups`, `_build_top_genres`, `_build_top_release_years`, and route render helpers) to eliminate duplication.
- **Explicit Type Annotations**:
  - Annotate standalone local variables, function parameters, and return types across all application modules while keeping 100% test compatibility and >= 80% coverage.


# Task 11

## Overview
Store initial directory scan runs and processed track outputs exclusively in the database (instead of exporting or reading JSON track files), require a unique user-assigned name for each run alongside the input directory, alert the user immediately in the UI if a desired run name already exists, and allow deleting saved run reports.

## Requirements
- **Database-Only Initial Runs & Processed Tracks**:
  - Persist each initial scan run (`ScanRun`) with a unique `name` and store all discovered eligible audio files as `ScanRunFile` rows in SQLAlchemy.
  - Persist all processed track outputs (`Track`, `ProcessRun`, `ProcessRunArtist`, and `ProcessRunTrack`) exclusively in SQLAlchemy directly from saved `ScanRun` records (`process_scan_run()`), with all legacy JSON file-tree export/import code paths removed.
  - Preserve the external JSON artist genre cache (`instance/genre_cache.json`) so genre mappings survive fresh database resets.
- **Unique Run Name & Duplicate Alert**:
  - Prompt the user for both **Run Name** and **Source Directory** on `/`.
  - Enforce case-insensitive uniqueness on `ScanRun.name` both server-side (`POST /` returning HTTP 400 with alert + inline validation error) and live in the browser (`GET /api/scans/check-name?name=...` displaying an immediate Bootstrap warning alert and disabling submit when a duplicate name is entered).
- **Delete Run Reports**:
  - Provide a delete action with confirmation modal (`POST /reports/<run_id>/delete`) on `/reports/` and `/reports/<run_id>` to remove saved run reports and their associated run tracks/artists.


# Task 12

## Overview
Read Apple Music / iTunes track groupings directly via macOS's native `iTunesLibrary` framework (`ITLibrary` via Swift, caching a compiled native helper binary for fast subsequent syncs), persist the synced snapshot in SQLAlchemy, and present a separate compact I-Frame **iTunes Groupings Report** supporting both a global view and per-run filtering.

## Requirements
- **Native `iTunesLibrary` Integration (`itunes_groupings.py`)**:
  - Query macOS `iTunesLibrary` (`ITLibrary(apiVersion: "1.0")`) via a compiled Swift helper cached in `instance/` (falling back to `swift -`), reading non-empty `grouping`, `artist` (normalized via `normalize_artist()`), `album`, `title`, and `location` as JSON with a configurable timeout (`MUSIC_LIBRARY_TIMEOUT`, default 120s).
  - Persist synced entries in `ItunesTrackGrouping` (`itunes_track_groupings`) via background job manager (`GroupingSyncJobManager`, `POST /groupings/api/sync/start`, `GET /groupings/api/sync/status/<job_id>`).
- **Separate Groupings Report (`/groupings/`)**:
  - Render in a compact Bootstrap 5 I-Frame (`groupings/index.html` + `groupings/report_frame.html`) with a live progress indicator + elapsed timer, disabled Sync button while syncing, summary metrics, an aggregated Groupings table (track/artist/album counts and top artists, clickable to filter), and a per-track table.
  - Support both **Global (All iTunes Groupings)** and **Per-Run** scope (`?run_id=<id>`, matching run tracks by resolved `file_location` or normalized `(artist, title)` fallback), linked from the main navbar and each Run Report.


# Task 13

## Overview
Retrieve Apple Music songs across all favorite statuses (**Favorited**, **Disliked**, and **Unmarked**) and display them in a separate compact I-Frame view with a **Favorite Status Overview** presented before the filterable **Song Listings**.

## Requirements
- **Fast Bulk JXA Sync (`itunes_favorites.py`)**:
  - Query Apple Music via bulk JXA (`osascript -l JavaScript`) for `name`, `artist` (normalized via `normalize_artist()`), `album`, `genre`, `favorited`, and `disliked`, persisting the snapshot in `ItunesTrackFavorite` (`itunes_track_favorites`).
  - Run syncs through `FavoriteSyncJobManager` (`POST /favorites/api/sync/start`, `GET /favorites/api/sync/status/<job_id>`) with a live progress indicator, elapsed timer, and disabled Sync button while syncing.
- **Separate Favorites View (`/favorites/`)**:
  - Present a **Favorite Status Overview** (summary KPI cards, stacked distribution bar, and per-status breakdown table with song count, `% of Library`, artist count, album count, and top artists) above the filterable **Song Listings** table (`All`, `Favorited`, `Disliked`, `Unmarked`).
