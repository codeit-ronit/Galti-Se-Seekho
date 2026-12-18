# Developer commands for Galti Se Seekho: install dependencies, run both dev servers, run tests, live smoke test, evaluation.
# Part of: repository tooling. Talks to backend/ (Python virtualenv, FastAPI, pytest), frontend/ (npm, Vite) and eval/.

PYTHON ?= python3
VENV := backend/.venv

.PHONY: install dev dev-backend dev-frontend test e2e smoke eval-oracle eval-live eval-baseline docker

# Create backend/.venv with the pinned Python packages, then install the locked npm packages.
install:
	@$(PYTHON) -c 'import sys; sys.exit("Python 3.11+ is needed; try: make install PYTHON=python3.11" if sys.version_info < (3, 11) else 0)'
	$(PYTHON) -m venv $(VENV)
	$(VENV)/bin/python -m pip install -r backend/requirements.txt
	cd frontend && npm ci

# API on http://127.0.0.1:8000 and Vite on http://localhost:5173 (proxies /api to 8000). Ctrl-C stops both.
dev:
	@$(MAKE) --no-print-directory -j 2 dev-backend dev-frontend

dev-backend:
	cd backend && .venv/bin/uvicorn app.main:app --reload --reload-dir app --port 8000

dev-frontend:
	cd frontend && npm run dev

# Backend unit tests (fixtures only, never the live API), then the frontend type check and component tests (Vitest).
test:
	cd backend && .venv/bin/python -m pytest -q tests
	cd frontend && npm run typecheck && npm test

# Browser smoke tests (spec 16.1, D36): Playwright (Chromium) starts its own API on 127.0.0.1:8787 with the test-only
# switch GSS_E2E_FIXTURE_REPLIES=1 (model calls answer from eval/fixtures; nothing is sent to Groq) and Vite on
# 127.0.0.1:5187, runs frontend/e2e at a desktop and a phone size, then stops both. A running `make dev` is not touched.
# Needs `make install`, and once: cd frontend && npx playwright install --only-shell chromium
# E2E_ARGS passes options to Playwright (for example E2E_ARGS=e2e/start.spec.ts).
e2e:
	cd frontend && npx playwright test $(E2E_ARGS)

# Exactly two live Groq calls, one per configured model. Needs GROQ_API_KEY in .env.
smoke:
	cd backend && .venv/bin/python smoke.py

# Evaluation (spec 15 and 16.1); results go to a new folder in eval/results/. EVAL_ARGS passes extra options
# (for example EVAL_ARGS="--cases D01,D02"). eval-oracle is mode 3: labelled transcriptions and fixture replies,
# fully offline (0 model calls), plus the ablations. eval-live is modes 1 and 2 and eval-baseline is mode 4: both use
# live models, print the expected requests first and send nothing unless ACK=yes; config.yaml caps every run.
eval-oracle:
	cd backend && .venv/bin/python ../eval/run_eval.py --mode fixture $(EVAL_ARGS)

eval-live:
	cd backend && .venv/bin/python ../eval/run_eval.py --mode e2e,oracle-live $(if $(filter yes,$(ACK)),--yes) $(EVAL_ARGS)

eval-baseline:
	cd backend && .venv/bin/python ../eval/run_eval.py --mode baseline $(if $(filter yes,$(ACK)),--yes) $(EVAL_ARGS)

# One image with the built UI and the API on port 8000 (Dockerfile). Run it with the key from your shell or .env:
#   docker run --rm -p 8000:8000 --env-file .env galti-se-seekho   then open http://localhost:8000
docker:
	docker build -t galti-se-seekho .
