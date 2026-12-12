UNIT_TIMEOUT ?= 60
FAST_UNIT_TIMEOUT ?= 30

# Full offline verification (no network or credentials required).
# Called by land.sh outside the merge lock and after pushing to main.
verify: lint test e2e frontend-verify

# Quick verification that runs inside the merge lock (must stay under 1 minute).
# Called by land.sh inside the merge lock before pushing to main.
verify-fast: lint
	uv run pytest -q --timeout=$(FAST_UNIT_TIMEOUT) tests/unit
	$(MAKE) smoke
	$(MAKE) frontend-fast

lint:
	uv run ruff check src tests
	uv run python -c "import pathlib, sys; roots = [pathlib.Path('src'), pathlib.Path('tests'), pathlib.Path('frontend/src')]; exts = {'.py', '.ts', '.tsx', '.js', '.jsx', '.css', '.html'}; bad = [f'{p} ({len(p.read_text(encoding=\"utf-8\", errors=\"ignore\").splitlines())} lines)' for r in roots if r.exists() for p in r.rglob('*') if p.is_file() and p.suffix in exts and len(p.read_text(encoding='utf-8', errors='ignore').splitlines()) > 800]; bad and (print('Files over 800 lines (split by responsibility):\n' + '\n'.join(bad)) or sys.exit(1))"

test:
	uv run pytest -q --timeout=$(UNIT_TIMEOUT) tests/unit

smoke:
	uv run pytest -q --timeout=30 tests/e2e/test_smoke.py

e2e:
	uv run pytest -q --timeout=120 tests/e2e

frontend-lint:
	npm --prefix frontend run lint

frontend-test:
	npm --prefix frontend run test

frontend-build:
	npm --prefix frontend run build

frontend-fast: frontend-lint frontend-test

frontend-verify: frontend-lint frontend-test frontend-build

# Live checks against real LLM / Stripe sandbox APIs (requires .env credentials).
# Not part of `make verify`; run when changes touch model/API behavior.
verify-live:
	uv run python -c "import subprocess, sys; r = subprocess.run(['uv', 'run', 'pytest', '-q', '-m', 'live', 'tests']).returncode; sys.exit(0 if r in (0, 5) else r)"

run:
	uv run uvicorn travel_planner.app:app --reload --port 8000

.PHONY: verify verify-fast verify-live lint test smoke e2e frontend-lint frontend-test frontend-build frontend-fast frontend-verify run
