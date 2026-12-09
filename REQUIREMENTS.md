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
