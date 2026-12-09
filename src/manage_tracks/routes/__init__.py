"""Blueprint registration for Manage Tracks."""

from __future__ import annotations

from flask import Flask

from manage_tracks.routes.copy import copy_bp
from manage_tracks.routes.dedup import dedup_bp
from manage_tracks.routes.process import process_bp
from manage_tracks.routes.reports import reports_bp
from manage_tracks.routes.scan import scan_bp
from manage_tracks.routes.tracks import tracks_bp


def register_blueprints(app: Flask) -> None:
    """Register all application Blueprints on the Flask app."""
    app.register_blueprint(scan_bp)
    app.register_blueprint(process_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(dedup_bp)
    app.register_blueprint(copy_bp)
    app.register_blueprint(tracks_bp)
