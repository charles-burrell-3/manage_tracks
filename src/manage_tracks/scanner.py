"""Recursive audio file scanner, directory browser, and JSON file-tree exporter."""

from __future__ import annotations

import json
import os
from pathlib import Path

ELIGIBLE_EXTENSIONS: frozenset[str] = frozenset({".mp3", ".m4a", ".wav", ".ogg"})


def build_output_path(dest_dir: str | Path, filename: str) -> Path:
    """Validate destination directory and filename, returning the output path."""
    raw_dir = str(dest_dir).strip()
    if not raw_dir:
        raise ValueError("Destination directory is required.")

    directory = Path(raw_dir).expanduser()
    if not directory.exists():
        raise ValueError(f"Destination directory does not exist: {directory}")
    if not directory.is_dir():
        raise ValueError(f"Destination path is not a directory: {directory}")

    clean_name = filename.strip()
    if not clean_name:
        raise ValueError("JSON filename is required.")
    if (
        "/" in clean_name
        or "\\" in clean_name
        or clean_name in {".", ".."}
        or Path(clean_name).name != clean_name
    ):
        raise ValueError(
            "Filename must be a valid file name without directory separators."
        )

    if not Path(clean_name).suffix:
        clean_name = f"{clean_name}.json"

    return directory.resolve() / clean_name


def create_directory(parent_path: str | Path, folder_name: str) -> Path:
    """Create a new subdirectory inside ``parent_path`` and return its resolved path."""
    raw_parent = str(parent_path).strip()
    if not raw_parent:
        raise ValueError("Parent directory is required.")

    parent = Path(raw_parent).expanduser()
    if not parent.exists():
        raise ValueError(f"Parent directory does not exist: {parent}")
    if not parent.is_dir():
        raise ValueError(f"Parent path is not a directory: {parent}")

    clean_name = folder_name.strip()
    if not clean_name:
        raise ValueError("Folder name is required.")
    if (
        "/" in clean_name
        or "\\" in clean_name
        or clean_name in {".", ".."}
        or Path(clean_name).name != clean_name
    ):
        raise ValueError(
            "Folder name must be a valid name without directory separators."
        )

    target = parent.resolve() / clean_name
    if target.exists():
        raise ValueError(f"A file or folder named '{clean_name}' already exists.")

    try:
        target.mkdir(parents=False, exist_ok=False)
    except OSError as exc:
        raise ValueError(f"Unable to create folder '{clean_name}': {exc}") from exc

    return target.resolve()


def list_directories(
    target_path: str | Path | None = None,
    *,
    include_hidden: bool = False,
) -> dict[str, object]:
    """Return subdirectories and quick shortcuts for the web directory picker."""
    if target_path is None or not str(target_path).strip():
        current = Path.home().resolve()
    else:
        candidate = Path(str(target_path).strip()).expanduser()
        if not candidate.exists():
            raise ValueError(f"Directory does not exist: {candidate}")
        if not candidate.is_dir():
            raise ValueError(f"Path is not a directory: {candidate}")
        current = candidate.resolve()

    parent = current.parent if current.parent != current else None

    directories: list[dict[str, str]] = []
    permission_error: str | None = None
    try:
        entries = sorted(current.iterdir(), key=lambda p: p.name.lower())
    except PermissionError:
        entries = []
        permission_error = f"Permission denied reading {current}."

    for entry in entries:
        if not include_hidden and entry.name.startswith("."):
            continue
        try:
            if entry.is_dir():
                directories.append({"name": entry.name, "path": str(entry)})
        except OSError:
            continue

    shortcuts: list[dict[str, str]] = [{"label": "Home", "path": str(Path.home())}]
    volumes = Path("/Volumes")
    try:
        if volumes.exists() and volumes.is_dir():
            shortcuts.append({"label": "Drives (/Volumes)", "path": str(volumes)})
    except OSError:
        pass
    shortcuts.append({"label": "Root (/)", "path": "/"})

    return {
        "current_path": str(current),
        "parent_path": str(parent) if parent is not None else None,
        "directories": directories,
        "shortcuts": shortcuts,
        "error": permission_error,
    }


def scan_audio_files(source_dir: str | Path) -> list[dict[str, str]]:
    """Recursively collect eligible audio files under ``source_dir``.

    Returns a sorted list of ``{"filename": ..., "filepath": ...}`` dicts.
    """
    raw = str(source_dir).strip()
    if not raw:
        raise ValueError("Source directory is required.")

    root = Path(raw).expanduser()
    if not root.exists():
        raise ValueError(f"Source directory does not exist: {root}")
    if not root.is_dir():
        raise ValueError(f"Source path is not a directory: {root}")

    resolved_root = root.resolve()
    discovered: list[dict[str, str]] = []

    for dirpath, dirnames, filenames in os.walk(resolved_root):
        dirnames.sort()
        for name in sorted(filenames):
            candidate = Path(dirpath) / name
            if candidate.suffix.lower() in ELIGIBLE_EXTENSIONS and candidate.is_file():
                discovered.append(
                    {
                        "filename": candidate.name,
                        "filepath": str(candidate),
                    }
                )

    return discovered


def save_file_tree_json(files: list[dict[str, str]], output_path: str | Path) -> Path:
    """Write the discovered file list to ``output_path`` in JSON format."""
    raw = str(output_path).strip()
    if not raw:
        raise ValueError("Output file path is required.")

    target = Path(raw).expanduser()
    if target.exists() and target.is_dir():
        raise ValueError(f"Output path is a directory, not a file: {target}")

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {"files": files}
        target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"Unable to write output file {target}: {exc}") from exc

    return target.resolve()


def scan_and_export(
    source_dir: str | Path, output_path: str | Path
) -> tuple[list[dict[str, str]], Path]:
    """Scan ``source_dir`` for eligible audio files and save the JSON file tree."""
    files = scan_audio_files(source_dir)
    saved_path = save_file_tree_json(files, output_path)
    return files, saved_path
