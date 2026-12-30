#!/bin/sh
# Lint, unit tests and the before/after evaluation. Needs no credentials.
set -e
cd "$(dirname "$0")/.."
uv run ruff check .
uv run pytest -q
uv run python -m evals
