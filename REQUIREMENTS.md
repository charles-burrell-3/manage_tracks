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
