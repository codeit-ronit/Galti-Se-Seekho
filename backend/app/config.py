"""Load runtime settings from config.yaml and the Groq key from the environment or .env.

Pipeline part: API (configuration). Used by main.py (health route) and smoke.py; later by llm.py callers.
Talks to: config.yaml at the repository root (no secrets) and the git-ignored .env file.
The key is held as a SecretStr, so it never shows up in logs, reprs or API responses.
M7: main.py also reads the API hardening settings here (allowed origins, rate limits, body size cap, session TTL).
M7 part 2b: the test-only switch for the browser smoke tests (GSS_E2E_FIXTURE_REPLIES, off by default; see the end of
this file). llm.py asks e2e_fixture_replies() whether model calls answer from eval/fixtures instead of Groq.
Deployment (Render): two environment variables adjust config.yaml without editing it. REQUEST_TIMEOUT_SECONDS replaces
the model request limit; ALLOWED_ORIGINS (comma-separated) adds CORS origins to the config.yaml list. worker.py reads
WORKER_TIMEOUT_SECONDS through env_seconds below.
"""

import logging
import math
import os
from functools import lru_cache
from pathlib import Path

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, SecretStr

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = REPO_ROOT / "config.yaml"
ENV_PATH = REPO_ROOT / ".env"
REQUEST_TIMEOUT_ENV = "REQUEST_TIMEOUT_SECONDS"  # optional: replaces config.yaml request_timeout_seconds
ALLOWED_ORIGINS_ENV = "ALLOWED_ORIGINS"  # optional, comma-separated: added to config.yaml allowed_origins


class ModelIds(BaseModel):
    """Model IDs for each job, as named in config.yaml."""

    model_config = ConfigDict(extra="forbid")

    vision: str = Field(min_length=1)
    text: str = Field(min_length=1)


class RateLimits(BaseModel):
    """Requests per minute from one client address (spec 13.4, M7). Every API route counts towards "api"; creating a
    session, uploading photos and the practice check also count towards their own, lower limit."""

    model_config = ConfigDict(extra="forbid")

    api: int = Field(default=120, gt=0)
    create_session: int = Field(default=20, gt=0)
    upload: int = Field(default=6, gt=0)  # each upload is a vision-model call, so this also protects the quota
    practice_check: int = Field(default=30, gt=0)


class Settings(BaseModel):
    """Validated settings: the config.yaml values plus the optional Groq key."""

    model_config = ConfigDict(extra="forbid")

    models: ModelIds
    request_timeout_seconds: float = Field(gt=0)
    max_model_calls_per_session: int = Field(gt=0)
    inspector_enabled: bool = False  # the evaluator inspector route (spec 4.9): off unless config.yaml turns it on
    groq_api_key: SecretStr | None = None
    # API hardening (spec 13.4 and 14, M7). Defaults match config.yaml, so settings built in tests stay valid.
    allowed_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]  # CORS: the app's own origin
    rate_limits: RateLimits = RateLimits()
    max_json_body_bytes: int = Field(default=64 * 1024, gt=0)  # every request body except photo uploads
    session_ttl_minutes: float = Field(default=30, gt=0)  # spec 14: purge after this much inactivity
    eval_max_model_requests: int = Field(default=60, gt=0)  # M7 eval: model requests one live eval run may make (eval/run_eval.py)

    @property
    def groq_key_configured(self) -> bool:
        """Whether a non-empty Groq key is present. Never returns the key itself."""
        return self.groq_api_key is not None and bool(self.groq_api_key.get_secret_value().strip())


def load_settings(config_path: Path = CONFIG_PATH, env_path: Path = ENV_PATH) -> Settings:
    """Read config.yaml and GROQ_API_KEY (a real environment variable wins over .env) into Settings."""
    load_dotenv(env_path, override=False)
    with config_path.open(encoding="utf-8") as handle:
        values = yaml.safe_load(handle) or {}  # safe_load: configuration is data, never code
    key = os.environ.get("GROQ_API_KEY", "").strip()
    # Passing the key as its own argument means a key written into config.yaml is rejected.
    return _apply_e2e_switch(Settings(**_env_overrides(values), groq_api_key=SecretStr(key) if key else None))


def env_seconds(name: str) -> float | None:
    """A positive, finite number of seconds from environment variable `name`, or None when it is unset or blank.
    Any other value raises, so a mistyped setting stops the server at start-up instead of being silently ignored."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{name} must be a number of seconds") from None
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a positive number of seconds")
    return value


def _env_overrides(values: dict[str, object]) -> dict[str, object]:
    """config.yaml values with the deployment's environment applied: REQUEST_TIMEOUT_SECONDS replaces the model request
    limit, and ALLOWED_ORIGINS adds origins after config.yaml's (duplicates dropped). Unset variables change nothing."""
    values = dict(values)
    timeout = env_seconds(REQUEST_TIMEOUT_ENV)
    if timeout is not None:
        values["request_timeout_seconds"] = timeout
    extra = [origin.strip() for origin in os.environ.get(ALLOWED_ORIGINS_ENV, "").split(",") if origin.strip()]
    if extra:
        base = values.get("allowed_origins", Settings.model_fields["allowed_origins"].default)
        values["allowed_origins"] = list(dict.fromkeys([*base, *extra]))  # type: ignore[misc]  # config.yaml gives a list
    return values


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load settings once per process. FastAPI routes depend on this, and tests override it."""
    return load_settings()


# M7 part 2b: a test-only switch for the browser smoke tests (make e2e). With GSS_E2E_FIXTURE_REPLIES=1 in the real
# process environment, llm.py answers every model call from the labelled replies in eval/fixtures/ instead of Groq, and
# load_settings lifts the rate limits (every browser request in make e2e arrives from 127.0.0.1). Off by default.
E2E_FIXTURE_ENV = "GSS_E2E_FIXTURE_REPLIES"
E2E_FIXTURE_PATH = REPO_ROOT / "eval" / "fixtures" / "model_replies.yaml"
E2E_RATE_LIMITS = RateLimits(api=10**9, create_session=10**9, upload=10**9, practice_check=10**9)
# Read once, when this module is first imported: that is before load_settings loads .env, so only the real process
# environment can turn the switch on, never .env or config.yaml. Only the exact value "1" counts.
_E2E_SWITCH_ON = os.environ.get(E2E_FIXTURE_ENV) == "1"


def e2e_fixture_replies() -> Path | None:
    """The fixture-reply file when the test-only switch is on, else None. On without the file (the Docker image has no
    eval/ folder), it raises, so the server refuses to start rather than run with no model at all."""
    if not _E2E_SWITCH_ON:
        return None
    if not E2E_FIXTURE_PATH.is_file():
        raise RuntimeError(f"{E2E_FIXTURE_ENV}=1 is a test-only switch and needs eval/fixtures/model_replies.yaml")
    return E2E_FIXTURE_PATH


def _apply_e2e_switch(settings: Settings) -> Settings:
    """Settings unchanged when the switch is off. When it is on: check the fixture file, say so in the server log, and
    lift the rate limits for this process only."""
    if e2e_fixture_replies() is None:
        return settings
    logging.getLogger(__name__).warning("%s=1: model calls answer from eval/fixtures (test only); rate limits lifted", E2E_FIXTURE_ENV)
    return settings.model_copy(update={"rate_limits": E2E_RATE_LIMITS})
