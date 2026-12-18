"""Tests for GET /api/health: reports readiness and whether a key is configured, never the key.

Pipeline part: API tests. Talks to main.py through FastAPI's TestClient. No network, no live model calls.
Most tests inject settings with dependency_overrides, so the developer's real .env cannot change results.
"""

import os

from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import ModelIds, Settings, get_settings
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
