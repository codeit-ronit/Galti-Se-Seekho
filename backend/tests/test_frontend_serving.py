"""Test that the built UI is served beside the API on one port (M8) without changing any /api/* answer.

Pipeline part: API tests. Talks to main.py (app and mount_frontend) through FastAPI's TestClient, using a throwaway
build folder in tmp_path, so the result doesn't depend on whether frontend/dist exists. No network, no model calls.
"""

from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app, mount_frontend

UI_ROUTE_NAMES = {"ui_index", "ui_assets"}


def test_built_ui_is_served_beside_the_api(tmp_path: Path) -> None:
    """With a build: /api/health still answers, / serves index.html, assets load, unknown API paths stay JSON 404s."""
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>UI under test</title>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log('ui under test')", encoding="utf-8")

    saved = list(app.router.routes)
    # Drop any UI routes from a real local build, so this test's folder is the one served; restored afterwards.
    app.router.routes[:] = [route for route in saved if getattr(route, "name", None) not in UI_ROUTE_NAMES]
    try:
        assert mount_frontend(app, tmp_path / "missing") is False  # no build: nothing added
        assert mount_frontend(app, dist) is True
        client = TestClient(app)

        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        page = client.get("/")
        assert page.status_code == 200
        assert page.headers["content-type"].startswith("text/html")
        assert "UI under test" in page.text

        assert client.get("/assets/app.js").text == "console.log('ui under test')"

        unknown = client.get("/api/no-such-route")
        assert unknown.status_code == 404
        assert unknown.json() == {"detail": "Not Found"}
    finally:
        app.router.routes[:] = saved
