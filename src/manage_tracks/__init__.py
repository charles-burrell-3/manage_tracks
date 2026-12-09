"""Flask application factory for Manage Tracks."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from flask import Flask

from manage_tracks.models import db
from manage_tracks.routes import register_blueprints


def create_app(test_config: Mapping[str, Any] | None = None) -> Flask:
    """Create and configure the Flask application instance."""
    app = Flask(__name__, instance_relative_config=True)

    default_db_path = Path(app.instance_path) / "manage_tracks.db"
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-key"),
        SQLALCHEMY_DATABASE_URI=os.environ.get(
            "DATABASE_URL", f"sqlite:///{default_db_path}"
        ),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
    )

    if test_config is not None:
        app.config.from_mapping(test_config)

    Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    register_blueprints(app)

    with app.app_context():
        db.create_all()

    return app


def main() -> None:
    """Run the Flask development server via the console script entry point."""
    app = create_app()
    app.run(debug=True)
