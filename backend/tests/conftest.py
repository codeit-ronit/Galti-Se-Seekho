"""Shared test setup: every test starts with no model access, so no test can reach the live Groq API.

Pipeline part: tests (all of them). Talks to app.main's get_model_factory dependency only.
Typed and photo sessions both get the model through get_model_factory when a key is configured (D33's change), and
the developer's .env may hold a real key. This autouse fixture replaces the factory with one that gives no model;
a test that needs a model sets its own fake on top (test_reader.py's factory override, test_tutor.py's FakeProvider).
Tests stay offline through the fake provider, not by session type.
"""

from collections.abc import Iterator

import pytest

from app.main import app, get_model_factory


@pytest.fixture(autouse=True)
def no_live_models() -> Iterator[None]:
    """Give every session no model unless the test installs a fake; restore the factory afterwards."""
    app.dependency_overrides[get_model_factory] = lambda: (lambda: None)
    try:
        yield
    finally:
        app.dependency_overrides.pop(get_model_factory, None)
