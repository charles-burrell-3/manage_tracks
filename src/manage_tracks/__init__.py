"""Flask application factory and CLI commands for Manage Tracks."""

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
    "scan_runs": {
        "name": "VARCHAR(150)",
    },
    "process_runs": {
        "scan_run_id": "INTEGER",
        "run_name": "VARCHAR(150)",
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
    existing_tables: set[str] = set(inspector.get_table_names())
    alter_statements: list[str] = []

    for table_name, required_columns in _EXTRA_TABLE_COLUMNS.items():
        if table_name not in existing_tables:
            continue
        existing_column_names: set[str] = {
            column_info["name"] for column_info in inspector.get_columns(table_name)
        }
        for column_name, column_definition in required_columns.items():
            if column_name not in existing_column_names:
                alter_statements.append(
                    f"ALTER TABLE {table_name} ADD COLUMN "
                    f"{column_name} {column_definition}"
                )

    with db.engine.begin() as connection:
        for alter_sql in alter_statements:
            connection.execute(text(alter_sql))
        if "scan_runs" in existing_tables:
            connection.execute(
                text(
                    "UPDATE scan_runs SET name = 'Scan #' || id "
                    "WHERE name IS NULL OR TRIM(name) = ''"
                )
            )


def _register_cli_commands(app: Flask) -> None:
    """Register Flask CLI commands on the application instance."""

    @app.cli.command("reset-db")
    def reset_db_command() -> None:
        """Drop and recreate all database tables."""
        db.drop_all()
        db.create_all()
        click.echo("Database reset complete.")


def create_app(test_config: Mapping[str, Any] | None = None) -> Flask:
    """Create and configure the Flask application instance."""
    application: Flask = Flask(__name__, instance_relative_config=True)

    default_database_path: Path = Path(application.instance_path) / "manage_tracks.db"
    default_genre_cache_path: Path = (
        Path(application.instance_path) / "genre_cache.json"
    )
    application.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-key"),
        SQLALCHEMY_DATABASE_URI=os.environ.get(
            "DATABASE_URL", f"sqlite:///{default_database_path}"
        ),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        GENRE_CACHE_FILE=os.environ.get(
            "GENRE_CACHE_FILE", str(default_genre_cache_path)
        ),
    )

    if test_config is not None:
        application.config.from_mapping(test_config)

    Path(application.instance_path).mkdir(parents=True, exist_ok=True)

    db.init_app(application)
    register_blueprints(application)
    _register_cli_commands(application)

    with application.app_context():
        db.create_all()
        _ensure_extra_columns()
        init_genre_cache_file()

    return application


def main() -> None:
    """Run the Flask development server via the console script entry point."""
    application: Flask = create_app()
    application.run(debug=True)
