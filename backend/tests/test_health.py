"""Tests for GET /api/health: reports readiness and whether a key is configured, never the key.

Pipeline part: API tests. Talks to main.py through FastAPI's TestClient. No network, no live model calls.
Most tests inject settings with dependency_overrides, so the developer's real .env cannot change results.
Deployment: also tests config.py's environment overrides (REQUEST_TIMEOUT_SECONDS, ALLOWED_ORIGINS) on a throwaway
config file, and that the test-only fixture switch is off unless GSS_E2E_FIXTURE_REPLIES is exactly "1" (checked in
fresh interpreters, because config.py reads the switch once, at import).
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import ALLOWED_ORIGINS_ENV, E2E_FIXTURE_ENV, REQUEST_TIMEOUT_ENV, ModelIds, Settings, env_seconds, get_settings, load_settings
from app.main import app

FAKE_KEY = "test-key-not-real-0123456789"


def make_settings(key: str | None) -> Settings:
    """Build test settings with the given fake key, or none."""
    return Settings(
        models=ModelIds(vision="vision-model-under-test", text="text-model-under-test"),
        request_timeout_seconds=5,
        max_model_calls_per_session=10,
        groq_api_key=SecretStr(key) if key is not None else None,
    )


def get_health_with(key: str | None) -> tuple[int, dict, str]:
    """Call the health route with injected settings; return status code, JSON body and raw text."""
    app.dependency_overrides[get_settings] = lambda: make_settings(key)
    try:
        response = TestClient(app).get("/api/health")
    finally:
        app.dependency_overrides.clear()
    return response.status_code, response.json(), response.text


def test_health_without_key_reports_not_configured() -> None:
    """No key: the service is up and the key is reported as not configured."""
    status, body, _ = get_health_with(None)
    assert status == 200
    assert body == {"status": "ok", "groq_key_configured": False}


def test_health_with_blank_key_reports_not_configured() -> None:
    """A whitespace-only key does not count as configured."""
    _, body, _ = get_health_with("   ")
    assert body["groq_key_configured"] is False


def test_health_with_key_never_returns_the_key() -> None:
    """A key is present: reported as configured, and the key never appears in the response."""
    status, body, text = get_health_with(FAKE_KEY)
    assert status == 200
    assert body == {"status": "ok", "groq_key_configured": True}
    assert FAKE_KEY not in text


def test_health_loads_the_real_config_file() -> None:
    """Without overrides the route reads the repository's config.yaml; any real key stays private."""
    get_settings.cache_clear()
    response = TestClient(app).get("/api/health")
    assert response.status_code == 200
    assert set(response.json()) == {"status", "groq_key_configured"}
    real_key = os.environ.get("GROQ_API_KEY", "").strip()
    if real_key:
        assert real_key not in response.text


BACKEND_DIR = Path(__file__).resolve().parents[1]
TEST_CONFIG = """
models: {vision: vision-model-under-test, text: text-model-under-test}
request_timeout_seconds: 30
max_model_calls_per_session: 10
allowed_origins: [http://localhost:5173]
"""


def load_test_settings(tmp_path: Path) -> Settings:
    """Load settings from a throwaway config.yaml and no .env, with whatever environment the test has set."""
    config = tmp_path / "config.yaml"
    config.write_text(TEST_CONFIG, encoding="utf-8")
    return load_settings(config_path=config, env_path=tmp_path / "no.env")


def test_without_deployment_variables_config_yaml_is_used(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Unset (or blank) variables change nothing: the timeout and origins are config.yaml's."""
    monkeypatch.delenv(REQUEST_TIMEOUT_ENV, raising=False)
    monkeypatch.setenv(ALLOWED_ORIGINS_ENV, " ")
    settings = load_test_settings(tmp_path)
    assert settings.request_timeout_seconds == 30
    assert settings.allowed_origins == ["http://localhost:5173"]


def test_deployment_variables_set_the_timeout_and_add_origins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """REQUEST_TIMEOUT_SECONDS replaces the timeout; ALLOWED_ORIGINS adds trimmed origins after config.yaml's, once each."""
    monkeypatch.setenv(REQUEST_TIMEOUT_ENV, "45")
    monkeypatch.setenv(ALLOWED_ORIGINS_ENV, " https://app.example.org , http://localhost:5173,,https://app.example.org")
    settings = load_test_settings(tmp_path)
    assert settings.request_timeout_seconds == 45
    assert settings.allowed_origins == ["http://localhost:5173", "https://app.example.org"]


@pytest.mark.parametrize("value", ["abc", "0", "-3", "inf", "nan"])
def test_an_invalid_timeout_stops_start_up(value: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A timeout that is not a positive, finite number raises instead of being silently ignored."""
    monkeypatch.setenv(REQUEST_TIMEOUT_ENV, value)
    with pytest.raises(ValueError, match=REQUEST_TIMEOUT_ENV):
        env_seconds(REQUEST_TIMEOUT_ENV)
    with pytest.raises(ValueError, match=REQUEST_TIMEOUT_ENV):
        load_test_settings(tmp_path)


def fixture_switch_in_fresh_process(value: str | None) -> str:
    """Import config.py in a new interpreter with the switch set to value (None: unset); return what it reports."""
    env = {name: text for name, text in os.environ.items() if name != E2E_FIXTURE_ENV}
    if value is not None:
        env[E2E_FIXTURE_ENV] = value
    code = "from app.config import e2e_fixture_replies; print(e2e_fixture_replies() is not None)"
    result = subprocess.run([sys.executable, "-c", code], cwd=BACKEND_DIR, env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def test_fixture_switch_is_off_unless_its_variable_is_exactly_one() -> None:
    """Unset or any other value: model calls go to Groq as normal. Only "1" turns the test-only switch on."""
    assert fixture_switch_in_fresh_process(None) == "False"
    assert fixture_switch_in_fresh_process("true") == "False"
    assert fixture_switch_in_fresh_process("1") == "True"
