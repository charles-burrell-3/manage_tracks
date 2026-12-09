# Manage Tracks

[![CI](https://github.com/charles-burrell-3/manage_tracks/actions/workflows/ci.yml/badge.svg)](https://github.com/charles-burrell-3/manage_tracks/actions/workflows/ci.yml)
[![Latest Tag](https://img.shields.io/github/v/tag/charles-burrell-3/manage_tracks?include_prereleases&label=version)](https://github.com/charles-burrell-3/manage_tracks/tags)
[![Last Commit](https://img.shields.io/github/last-commit/charles-burrell-3/manage_tracks)](https://github.com/charles-burrell-3/manage_tracks/commits/main)
[![Repo Size](https://img.shields.io/github/repo-size/charles-burrell-3/manage_tracks)](https://github.com/charles-burrell-3/manage_tracks)
[![License: MIT](https://img.shields.io/github/license/charles-burrell-3/manage_tracks)](LICENSE)

![Python 3.13+](https://img.shields.io/badge/python-3.13%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.x-000000?logo=flask&logoColor=white)
![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.x-D71F00?logo=sqlalchemy&logoColor=white)
![Bootstrap 5](https://img.shields.io/badge/Bootstrap-5.3-7952B3?logo=bootstrap&logoColor=white)
![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)
![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)
![Tests](https://img.shields.io/badge/tests-pytest%20%E2%89%A580%25%20cov-0A9EDC?logo=pytest&logoColor=white)

# Details

## Developer
Charles Burrell

## Email
deltafront@gmail.com

## Purpose

Manage Tracks is a Flask web application for organizing and managing tracks with full SQLAlchemy CRUD operations, reusable Jinja2 templates and macros, and a responsive Bootstrap 5 interface featuring light and dark themes for both desktop and mobile devices.

# Development

## Prerequisites

- Python 3.13+
- [uv](https://docs.astral.sh/uv/) (Python package and environment manager)
- `make`
- `git`

## Setup and Installation

1. Clone the repository from GitHub:
   ```bash
   git clone <repository-url>
   cd manage_tracks
   ```
2. Install dependencies and synchronize the local virtual environment:
   ```bash
   make update
   ```
3. (Optional) Configure environment variables:
   - `SECRET_KEY`: Flask session secret key.
   - `DATABASE_URL`: SQLAlchemy database URI (defaults to `instance/manage_tracks.db`).
   - `PROCESS_MAX_THREADS`: Max worker threads for parallel track metadata processing (defaults to `10`).
   - `GENRE_CACHE_FILE`: Path to the external JSON genre cache file (defaults to `instance/genre_cache.json`).

## Running locally

Start the local Flask development server with debug mode enabled (automatically opens [http://127.0.0.1:5000](http://127.0.0.1:5000) in your default browser):

```bash
make run
```

## Make Targets

| Target     | Description                                                                         |
|:-----------|:------------------------------------------------------------------------------------|
| `update`   | Install or update project dependencies via `uv sync` and enable git hooks           |
| `run`      | Run the local Flask development server in debug mode and open the site in a browser |
| `test`     | Run the `pytest` unit test suite and enforce >= 80% code coverage                   |
| `lint`     | Run `ruff` lint and formatting checks                                               |
| `format`   | Auto-format code and apply safe lint fixes with `ruff`                              |
| `build`    | Build source and wheel distributions via `uv build`                                 |
| `clean`    | Remove build, coverage, and tool cache artifacts                                    |
| `reset-db` | Drop and recreate all database tables cleanly                                       |
