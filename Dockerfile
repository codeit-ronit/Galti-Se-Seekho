# One image for Galti Se Seekho: builds the React UI, then serves it and the FastAPI API on a single port
# ($PORT when the host sets it, as Render does; 8000 otherwise).
# Part of: packaging (M8). Talks to frontend/ (npm build), backend/ (FastAPI app, data, prompts) and config.yaml.
# The Groq key is never baked in: pass it at run time, e.g. `docker run -p 8000:8000 -e GROQ_API_KEY galti-se-seekho`.
# Build with `make docker`, or let Render build it from the repository (README, "Deploy on Render").

# Stage 1: build the UI with the locked npm packages (same Node major as development).
FROM node:24.14.1-slim AS ui
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: the API with the fully pinned Python packages (decision D10), plus the built UI.
FROM python:3.14.7-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY backend/requirements-lock.txt backend/
RUN pip install --no-cache-dir -r backend/requirements-lock.txt
# Same layout as the repo, so config.py finds config.yaml two levels above backend/app/.
COPY config.yaml ./
COPY backend/app backend/app
COPY backend/data backend/data
# main.py serves this build at "/" (and /assets) beside the API when frontend/dist exists.
COPY --from=ui /build/frontend/dist frontend/dist

RUN useradd --create-home --uid 10001 app
USER app
WORKDIR /srv/backend
EXPOSE 8000
# Shell form so ${PORT:-8000} expands; exec makes uvicorn the main process, so it receives the stop signal.
# --proxy-headers and --forwarded-allow-ips: behind the host's proxy, uvicorn takes the scheme and client address from
# the forwarded headers. The rate limits read X-Forwarded-For themselves and count its last entry (main.py).
CMD exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips="*"
