"""Blueprint registration for Manage Tracks."""

from __future__ import annotations

from flask import Flask

from manage_tracks.routes.copy import copy_blueprint
from manage_tracks.routes.dedup import dedup_blueprint
from manage_tracks.routes.favorites import favorites_blueprint
from manage_tracks.routes.groupings import groupings_blueprint
from manage_tracks.routes.process import process_blueprint
from manage_tracks.routes.reports import reports_blueprint
from manage_tracks.routes.scan import scan_blueprint
from manage_tracks.routes.tracks import tracks_blueprint


def register_blueprints(app: Flask) -> None:
    """Register all application Blueprints on the Flask app."""
    app.register_blueprint(scan_blueprint)
    app.register_blueprint(process_blueprint)
    app.register_blueprint(reports_blueprint)
    app.register_blueprint(groupings_blueprint)
    app.register_blueprint(favorites_blueprint)
    app.register_blueprint(dedup_blueprint)
    app.register_blueprint(copy_blueprint)
    app.register_blueprint(tracks_blueprint)
