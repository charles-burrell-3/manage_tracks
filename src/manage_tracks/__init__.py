"""Flask application factory for Manage Tracks."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import click
from flask import Flask
from sqlalchemy import inspect, text

from manage_tracks.genres import init_genre_cache_file
from manage_tracks.models import db
from manage_tracks.routes import register_blueprints

_EXTRA_TABLE_COLUMNS: dict[str, dict[str, str]] = {
    "tracks": {
        "track_number": "INTEGER",
        "disc": "INTEGER NOT NULL DEFAULT 1",
        "extension": "VARCHAR(16)",
        "file_location": "VARCHAR(1024)",
        "destination_path": "VARCHAR(1024)",
        "track_hash": "VARCHAR(512)",
        "bitrate": "FLOAT",
        "bitdepth": "INTEGER",
        "samplerate": "INTEGER",
        "release_year": "INTEGER",
        "is_golden": "BOOLEAN NOT NULL DEFAULT 0",
    },
    "process_runs": {
        "deduplicated_at": "DATETIME",
        "copy_destination_root": "VARCHAR(1024)",
        "directories_created_at": "DATETIME",
    },
    "process_run_tracks": {
        "bitrate": "FLOAT",
        "bitdepth": "INTEGER",
        "samplerate": "INTEGER",
        "release_year": "INTEGER",
        "destination_path": "VARCHAR(1024)",
        "is_golden": "BOOLEAN NOT NULL DEFAULT 0",
        "golden_reason": "VARCHAR(32)",
    },
}


def _ensure_extra_columns() -> None:
    """Add new schema columns to existing local SQLite databases if missing."""
    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    statements: list[str] = []
    for table_name, columns in _EXTRA_TABLE_COLUMNS.items():
        if table_name not in tables:
            continue
        existing_cols = {col["name"] for col in inspector.get_columns(table_name)}
        for col_name, col_type in columns.items():
            if col_name not in existing_cols:
                statements.append(
                    f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_type}"
                )
    if not statements:
        return
    with db.engine.begin() as conn:
        for stmt in statements:
            conn.execute(text(stmt))


def create_app(test_config: Mapping[str, Any] | None = None) -> Flask:
    """Create and configure the Flask application instance."""
    app = Flask(__name__, instance_relative_config=True)

    default_db_path = Path(app.instance_path) / "manage_tracks.db"
    default_genre_cache = Path(app.instance_path) / "genre_cache.json"
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-key"),
        SQLALCHEMY_DATABASE_URI=os.environ.get(
            "DATABASE_URL", f"sqlite:///{default_db_path}"
        ),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        GENRE_CACHE_FILE=os.environ.get("GENRE_CACHE_FILE", str(default_genre_cache)),
    )

    if test_config is not None:
        app.config.from_mapping(test_config)

    Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    register_blueprints(app)

    with app.app_context():
        db.create_all()
        _ensure_extra_columns()
        init_genre_cache_file()

    @app.cli.command("reset-db")
    def reset_db_command() -> None:
        """Drop and recreate all database tables."""
        db.drop_all()
        db.create_all()
        click.echo("Database reset complete.")

    return app


def main() -> None:
    """Run the Flask development server via the console script entry point."""
    app = create_app()
    app.run(debug=True)
