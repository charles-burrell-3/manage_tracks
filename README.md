# Manage Tracks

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
