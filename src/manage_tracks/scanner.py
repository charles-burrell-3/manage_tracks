"""Recursive audio file scanner, directory browser, and JSON file-tree exporter."""

from __future__ import annotations

import json
import os
from pathlib import Path

from manage_tracks.types import (
    AudioFileRecord,
    DirectoryListing,
    DirectoryOption,
    DirectoryShortcut,
)

ELIGIBLE_EXTENSIONS: frozenset[str] = frozenset({".mp3", ".m4a", ".wav", ".ogg"})


def _resolve_existing_directory(
    directory_path: str | Path,
    *,
    required_message: str,
    missing_prefix: str,
    not_dir_prefix: str,
) -> Path:
    """Validate that ``directory_path`` exists and is a directory."""
    raw_path: str = str(directory_path).strip()
    if not raw_path:
        raise ValueError(required_message)

    candidate: Path = Path(raw_path).expanduser()
    if not candidate.exists():
        raise ValueError(f"{missing_prefix}: {candidate}")
    if not candidate.is_dir():
        raise ValueError(f"{not_dir_prefix}: {candidate}")
    return candidate.resolve()


def _validate_single_path_name(name: str, *, empty_message: str, label: str) -> str:
    """Ensure a user-supplied filename or folder name has no path separators."""
    cleaned_name: str = name.strip()
    if not cleaned_name:
        raise ValueError(empty_message)
    if (
        "/" in cleaned_name
        or "\\" in cleaned_name
        or cleaned_name in {".", ".."}
        or Path(cleaned_name).name != cleaned_name
    ):
        raise ValueError(f"{label} must be a valid name without directory separators.")
    return cleaned_name


def build_output_path(dest_dir: str | Path, filename: str) -> Path:
    """Validate destination directory and filename, returning the output path."""
    resolved_directory: Path = _resolve_existing_directory(
        dest_dir,
        required_message="Destination directory is required.",
        missing_prefix="Destination directory does not exist",
        not_dir_prefix="Destination path is not a directory",
    )
    cleaned_filename: str = _validate_single_path_name(
        filename,
        empty_message="JSON filename is required.",
        label="Filename",
    )

    if not Path(cleaned_filename).suffix:
        cleaned_filename = f"{cleaned_filename}.json"

    return resolved_directory / cleaned_filename


def create_directory(parent_path: str | Path, folder_name: str) -> Path:
    """Create a new subdirectory inside ``parent_path`` and return its resolved path."""
    resolved_parent: Path = _resolve_existing_directory(
        parent_path,
        required_message="Parent directory is required.",
        missing_prefix="Parent directory does not exist",
        not_dir_prefix="Parent path is not a directory",
    )
    cleaned_folder_name: str = _validate_single_path_name(
        folder_name,
        empty_message="Folder name is required.",
        label="Folder name",
    )

    target_directory: Path = resolved_parent / cleaned_folder_name
    if target_directory.exists():
        raise ValueError(
            f"A file or folder named '{cleaned_folder_name}' already exists."
        )

    try:
        target_directory.mkdir(parents=False, exist_ok=False)
    except OSError as error:
        raise ValueError(
            f"Unable to create folder '{cleaned_folder_name}': {error}"
        ) from error

    return target_directory.resolve()


def _build_directory_shortcuts() -> list[DirectoryShortcut]:
    """Return quick-navigation shortcuts for the web directory picker."""
    shortcuts: list[DirectoryShortcut] = [{"label": "Home", "path": str(Path.home())}]
    volumes_path: Path = Path("/Volumes")
    try:
        if volumes_path.exists() and volumes_path.is_dir():
            shortcuts.append({"label": "Drives (/Volumes)", "path": str(volumes_path)})
    except OSError:
        pass
    shortcuts.append({"label": "Root (/)", "path": "/"})
    return shortcuts


def list_directories(
    target_path: str | Path | None = None,
    *,
    include_hidden: bool = False,
) -> DirectoryListing:
    """Return subdirectories and quick shortcuts for the web directory picker."""
    current_directory: Path
    if target_path is None or not str(target_path).strip():
        current_directory = Path.home().resolve()
    else:
        current_directory = _resolve_existing_directory(
            target_path,
            required_message="Directory path is required.",
            missing_prefix="Directory does not exist",
            not_dir_prefix="Path is not a directory",
        )

    parent_directory: Path | None = (
        current_directory.parent
        if current_directory.parent != current_directory
        else None
    )

    subdirectories: list[DirectoryOption] = []
    permission_error: str | None = None
    entries: list[Path]
    try:
        entries = sorted(
            current_directory.iterdir(),
            key=lambda entry_path: entry_path.name.lower(),
        )
    except PermissionError:
        entries = []
        permission_error = f"Permission denied reading {current_directory}."

    for entry_path in entries:
        if not include_hidden and entry_path.name.startswith("."):
            continue
        try:
            if entry_path.is_dir():
                subdirectories.append(
                    {"name": entry_path.name, "path": str(entry_path)}
                )
        except OSError:
            continue

    return {
        "current_path": str(current_directory),
        "parent_path": str(parent_directory) if parent_directory is not None else None,
        "directories": subdirectories,
        "shortcuts": _build_directory_shortcuts(),
        "error": permission_error,
    }


def scan_audio_files(source_dir: str | Path) -> list[AudioFileRecord]:
    """Recursively collect eligible audio files under ``source_dir``.

    Returns a sorted list of ``{"filename": ..., "filepath": ...}`` dicts.
    """
    resolved_root: Path = _resolve_existing_directory(
        source_dir,
        required_message="Source directory is required.",
        missing_prefix="Source directory does not exist",
        not_dir_prefix="Source path is not a directory",
    )
    discovered_files: list[AudioFileRecord] = []

    for current_dir, subdirectory_names, file_names in os.walk(resolved_root):
        subdirectory_names.sort()
        for file_name in sorted(file_names):
            candidate_file: Path = Path(current_dir) / file_name
            if (
                candidate_file.suffix.lower() in ELIGIBLE_EXTENSIONS
                and candidate_file.is_file()
            ):
                discovered_files.append(
                    {
                        "filename": candidate_file.name,
                        "filepath": str(candidate_file),
                    }
                )

    return discovered_files


def save_file_tree_json(files: list[AudioFileRecord], output_path: str | Path) -> Path:
    """Write the discovered file list to ``output_path`` in JSON format."""
    raw_output_path: str = str(output_path).strip()
    if not raw_output_path:
        raise ValueError("Output file path is required.")

    target_file: Path = Path(raw_output_path).expanduser()
    if target_file.exists() and target_file.is_dir():
        raise ValueError(f"Output path is a directory, not a file: {target_file}")

    try:
        target_file.parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, list[AudioFileRecord]] = {"files": files}
        target_file.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    except OSError as error:
        raise ValueError(
            f"Unable to write output file {target_file}: {error}"
        ) from error

    return target_file.resolve()


def scan_and_export(
    source_dir: str | Path, output_path: str | Path
) -> tuple[list[AudioFileRecord], Path]:
    """Scan ``source_dir`` for eligible audio files and save the JSON file tree."""
    discovered_files: list[AudioFileRecord] = scan_audio_files(source_dir)
    saved_json_path: Path = save_file_tree_json(discovered_files, output_path)
    return discovered_files, saved_json_path
