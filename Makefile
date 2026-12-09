.PHONY: update run test lint format build clean reset-db

update:
	uv sync
	git config core.hooksPath .githooks

run:
	@(sleep 1.5 && open http://127.0.0.1:5000) &
	uv run flask --app manage_tracks run --debug

test:
	uv run pytest --cov=src --cov-report=term-missing --cov-fail-under=80

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff format .
	uv run ruff check --fix .

build:
	uv build

clean:
	rm -rf dist build .pytest_cache .ruff_cache .coverage htmlcov

reset-db:
	uv run flask --app manage_tracks reset-db
