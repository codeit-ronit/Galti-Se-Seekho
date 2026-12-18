"""Tests for the session API: lifecycle, token checks, 409 on a stale version, duplicate event ids, DELETE purging,
the inactivity TTL, a view with only student fields, and (M6 part 4) a support view without the verdict fields.

Pipeline part: API tests. Talks to main.py through FastAPI's TestClient, with a fresh session store and a hand-moved
clock for each test; confirmation runs the real verifier (SymPy work in the bounded worker). No model calls.
"""

import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import session
from app.main import app, get_store

QUESTION = "Solve x² = 6x."
LINES = ["x² = 6x", "x = 6"]
Auth = dict[str, str]

# Every key a student view may contain. Anything else (a line verdict, an answer key, Grip) fails the test.
# D46 (M6 part 3) added the overall verdict code, the revealed turning point, its last safe step and the answer line.
VIEW_KEYS = {
    "session_id", "version", "phase", "question", "graph", "pending_move", "target_node",
    "revision", "nodes", "id", "branch", "title", "lines", "text", "mark", "source_ids", "depends_on",
    "intent", "status", "proposal", "ask", "move_id", "type", "actions",
    "verdict", "turning_point", "last_safe", "feedback",
    # UI redesign B: a confirmed card whose maths holds, the replay line that did not hold, and a solved replay.
    "holds", "wrong_line", "line_id", "note", "hint", "visual", "replay_solved",
    # Pre-freeze fix: a replay line that holds but still has the unknown on the right side.
    "unfinished_line",
}  # fmt: skip
D46_FIELDS = ("verdict", "turning_point", "last_safe", "feedback")


class FakeClock:
    """A clock the test moves by hand, for the inactivity TTL."""

    def __init__(self) -> None:
        """Start at an arbitrary time."""
        self.now = 1000.0

    def __call__(self) -> float:
        """The current time in seconds."""
        return self.now


@pytest.fixture
def clock() -> FakeClock:
    """A fresh clock."""
    return FakeClock()


@pytest.fixture
def store(clock: FakeClock) -> session.SessionStore:
    """A fresh store on the fake clock."""
    return session.SessionStore(clock=clock)


@pytest.fixture
def client(store: session.SessionStore) -> Iterator[TestClient]:
    """A test client whose routes use the fresh store."""
    app.dependency_overrides[get_store] = lambda: store
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def start(client: TestClient) -> tuple[str, Auth]:
    """Create an English session; return its id and the Authorization header for its token."""
    reply = client.post("/api/sessions", json={"lang": "english"})
    assert reply.status_code == 201
    body = reply.json()
    assert body["version"] == 0
    return body["session_id"], {"Authorization": f"Bearer {body['token']}"}


def start_confirmed(client: TestClient) -> tuple[str, Auth, dict[str, Any]]:
    """Create a session and confirm the typed demo question and working; return the id, header and map view."""
    session_id, auth = start(client)
    reply = client.post(f"/api/sessions/{session_id}/confirm", json={"question": QUESTION, "lines": LINES}, headers=auth)
    assert reply.status_code == 200
    return session_id, auth, reply.json()


def card_event(view: dict[str, Any], node_id: str, event_type: str, event_id: str, **extra: str) -> dict[str, Any]:
    """An event answering a card's open question, made on the given view."""
    card = next(node for node in view["graph"]["nodes"] if node["id"] == node_id)
    return {
        "event_id": event_id,
        "expected_version": view["version"],
        "move_id": card["ask"]["move_id"],
        "type": event_type,
        "payload": {"node_id": node_id, "intent_revision": card["intent"]["revision"], **extra},
    }


def keys_of(value: object) -> set[str]:
    """Every dictionary key anywhere inside a JSON-like value."""
    if isinstance(value, dict):
        return set(value) | {key for item in value.values() for key in keys_of(item)}
    if isinstance(value, list):
        return {key for item in value for key in keys_of(item)}
    return set()


def test_session_lifecycle(client: TestClient, store: session.SessionStore) -> None:
    """Create, read, confirm, answer a card, read again, delete: each step returns the student view."""
    session_id, auth = start(client)
    base = f"/api/sessions/{session_id}"
    assert client.get(base, headers=auth).json() == {
        "session_id": session_id,
        "version": 0,
        "phase": "UPLOAD",
        "question": None,
        "graph": None,
        "pending_move": None,
    }
    view = client.post(f"{base}/confirm", json={"question": QUESTION, "lines": LINES}, headers=auth).json()
    assert (view["version"], view["phase"], view["question"]) == (1, "MAP", {"text": QUESTION})
    assert [node["id"] for node in view["graph"]["nodes"]] == ["n1", "n2"]
    assert view["graph"]["nodes"][1]["intent"]["text"] == "I divided both sides by x to simplify."
    reply = client.post(f"{base}/events", json=card_event(view, "n2", "INTENT_CONFIRMED", "event-0001"), headers=auth)
    assert reply.status_code == 200
    after = reply.json()
    card = after["graph"]["nodes"][1]
    assert after["version"] == 2 and card["intent"]["status"] == "confirmed" and card["ask"] is None
    assert client.get(base, headers=auth).json() == after
    assert client.delete(base, headers=auth).status_code == 204
    assert client.get(base, headers=auth).status_code == 404
    assert store.count() == 0


def test_not_quite_and_revision_work_live(client: TestClient) -> None:
    """"Not quite" puts the student's words up for confirmation; confirming makes them the interpretation."""
    session_id, auth, view = start_confirmed(client)
    url = f"/api/sessions/{session_id}/events"
    words = "I cancelled x on both sides"
    proposed = client.post(url, json=card_event(view, "n2", "INTENT_CORRECTED", "event-0001", text=words), headers=auth).json()
    card = proposed["graph"]["nodes"][1]
    assert proposed["phase"] == "REINTERPRET" and card["intent"]["proposal"] == words
    assert card["ask"]["type"] == "CONFIRM_REVISION" and card["ask"]["actions"] == ["confirm", "not_quite"]
    confirmed = client.post(url, json=card_event(proposed, "n2", "REVISION_CONFIRMED", "event-0002"), headers=auth).json()
    card = confirmed["graph"]["nodes"][1]
    assert confirmed["phase"] == "MAP" and confirmed["graph"]["revision"] == 2
    assert (card["intent"]["text"], card["intent"]["status"], card["intent"]["proposal"]) == (words, "confirmed", None)


def test_every_session_route_needs_its_token(client: TestClient) -> None:
    """No token is 401; a wrong token is 404, like an unknown session; nothing changes without the right token."""
    session_id, auth = start(client)
    base = f"/api/sessions/{session_id}"
    wrong = {"Authorization": "Bearer not-the-token"}
    body = {"question": QUESTION, "lines": LINES}
    event = {"event_id": "event-0001", "expected_version": 0, "move_id": "n1-intent-1", "type": "INTENT_CONFIRMED",
             "payload": {"node_id": "n1", "intent_revision": 1}}  # fmt: skip
    assert client.get(base).status_code == 401
    assert client.get(base, headers={"Authorization": "Basic abc"}).status_code == 401
    assert client.post(f"{base}/confirm", json=body).status_code == 401
    assert client.post(f"{base}/events", json=event).status_code == 401
    assert client.delete(base).status_code == 401
    assert client.get(base, headers=wrong).status_code == 404
    assert client.post(f"{base}/confirm", json=body, headers=wrong).status_code == 404
    assert client.post(f"{base}/events", json=event, headers=wrong).status_code == 404
    assert client.delete(base, headers=wrong).status_code == 404
    assert client.get("/api/sessions/another-id", headers=auth).status_code == 404
    assert client.get(base, headers=auth).json()["phase"] == "UPLOAD"


def test_stale_version_gets_409_with_the_current_view(client: TestClient) -> None:
    """An event made on an old version, or on a move that has closed, changes nothing and returns the current view."""
    session_id, auth, view = start_confirmed(client)
    url = f"/api/sessions/{session_id}/events"
    stale = card_event(view, "n1", "INTENT_CONFIRMED", "event-0001") | {"expected_version": 0}
    reply = client.post(url, json=stale, headers=auth)
    assert reply.status_code == 409 and reply.json() == view
    current = client.post(url, json=card_event(view, "n1", "INTENT_CONFIRMED", "event-0002"), headers=auth).json()
    closed_move = card_event(view, "n1", "INTENT_UNSURE", "event-0003") | {"expected_version": current["version"]}
    reply = client.post(url, json=closed_move, headers=auth)
    assert reply.status_code == 409 and reply.json() == current


def test_duplicate_event_id_returns_the_prior_reply(client: TestClient) -> None:
    """A retried event gets exactly the reply it got the first time, and is applied only once."""
    session_id, auth, view = start_confirmed(client)
    url = f"/api/sessions/{session_id}/events"
    event = card_event(view, "n2", "INTENT_CONFIRMED", "event-dup-0001")
    first = client.post(url, json=event, headers=auth)
    retry = client.post(url, json=event, headers=auth)
    assert first.status_code == retry.status_code == 200 and retry.json() == first.json()
    assert client.get(f"/api/sessions/{session_id}", headers=auth).json()["version"] == 2


def test_confirming_twice_is_a_conflict(client: TestClient) -> None:
    """The working is confirmed once; a second confirmation returns 409 with the map as it is."""
    session_id, auth, view = start_confirmed(client)
    reply = client.post(f"/api/sessions/{session_id}/confirm", json={"question": "Solve x = 2.", "lines": ["x = 2"]}, headers=auth)
    assert reply.status_code == 409 and reply.json() == view


def test_delete_purges_the_session(client: TestClient, store: session.SessionStore) -> None:
    """After DELETE the session is gone from the store and every route answers 404."""
    session_id, auth, view = start_confirmed(client)
    base = f"/api/sessions/{session_id}"
    assert store.count() == 1
    assert client.delete(base, headers=auth).status_code == 204
    assert store.count() == 0
    assert client.get(base, headers=auth).status_code == 404
    assert client.post(f"{base}/events", json=card_event(view, "n1", "INTENT_CONFIRMED", "event-0001"), headers=auth).status_code == 404
    assert client.post(f"{base}/confirm", json={"question": QUESTION, "lines": LINES}, headers=auth).status_code == 404
    assert client.delete(base, headers=auth).status_code == 404


def test_sessions_expire_after_30_idle_minutes(client: TestClient, store: session.SessionStore, clock: FakeClock) -> None:
    """Each use restarts the clock; 30 minutes without one purges the session."""
    session_id, auth = start(client)
    base = f"/api/sessions/{session_id}"
    for _ in range(2):
        clock.now += 29 * 60
        assert client.get(base, headers=auth).status_code == 200
    clock.now += 31 * 60
    assert client.get(base, headers=auth).status_code == 404
    assert store.count() == 0


def test_bad_bodies_are_refused_without_echoing_them(client: TestClient) -> None:
    """Invalid bodies get 422 with a fixed message: student writing is never repeated back in an error."""
    session_id, auth, view = start_confirmed(client)
    private = "my private words " * 20  # longer than an interpretation may be
    reply = client.post(
        f"/api/sessions/{session_id}/events",
        json=card_event(view, "n2", "INTENT_CORRECTED", "event-0001", text=private),
        headers=auth,
    )
    assert reply.status_code == 422 and reply.json() == {"detail": "Invalid request."} and "private" not in reply.text
    assert client.post("/api/sessions", json={"lang": "klingon"}).status_code == 422
    empty = {"question": QUESTION, "lines": ["   "]}
    assert client.post(f"/api/sessions/{session_id}/confirm", json=empty, headers=auth).status_code == 422


def test_replay_lines_need_an_open_replay(client: TestClient, store: session.SessionStore) -> None:
    """No route opens a replay in M2 (the policy will, in M4), so a typed line is refused; once one is open, each
    line is checked and shown with its own status."""
    session_id, auth, view = start_confirmed(client)
    url = f"/api/sessions/{session_id}/events"
    line = {"event_id": "event-0001", "expected_version": view["version"], "move_id": session.REPLAY_MOVE_ID,
            "type": "REPLAY_LINE_ADDED", "payload": {"text": "x(x − 6) = 0"}}  # fmt: skip
    assert client.post(url, json=line, headers=auth).status_code == 409
    session.open_replay(store.open(session_id, auth["Authorization"].removeprefix("Bearer ")))
    current = client.get(f"/api/sessions/{session_id}", headers=auth).json()
    assert current["phase"] == "REPLAY"
    assert current["pending_move"] == {"id": session.REPLAY_MOVE_ID, "type": "REPLAY", "target_node": "n1"}
    assert {node["id"]: node["status"] for node in current["graph"]["nodes"]} == {"n1": "last_safe", "n2": "turning_point"}
    reply = client.post(url, json=line | {"event_id": "event-0002", "expected_version": current["version"]}, headers=auth)
    assert reply.status_code == 200
    assert reply.json()["graph"]["nodes"][-1] == {
        "id": "r1",
        "branch": "replay",
        "title": None,
        "lines": [{"id": "T1", "text": "x(x − 6) = 0", "mark": "typed"}],
        "source_ids": ["T1"],
        "depends_on": ["n1"],
        "intent": None,
        "status": "verified",
        "ask": None,
        "holds": False,  # UI redesign B: only original cards the student confirmed can hold
    }


def test_view_holds_only_student_fields(client: TestClient) -> None:
    """The view sent to the browser has only student fields: no verdict, condition, answer key, route or Grip."""
    _, _, view = start_confirmed(client)
    assert keys_of(view) <= VIEW_KEYS
    text = json.dumps(view, ensure_ascii=False)
    hidden = ("FIRST_BREAK", "LOST", "INVALID", "INCOMPLETE", "x != 0", "relation", "attempt_route", "learner", "grip")
    assert not [word for word in hidden if word in text]
    assert all(node["status"] is None for node in view["graph"]["nodes"])


def test_support_view_has_no_verdict_or_turning_point(client: TestClient) -> None:
    """While the supportive response is open, the view carries no verdict, turning point, last safe step or answer
    line (nor a move); choosing to go back to the maths brings the verdict back."""
    session_id, auth, view = start_confirmed(client)
    assert view["verdict"] == "not_yet" and all(key in view for key in D46_FIELDS)
    url = f"/api/sessions/{session_id}/events"
    words = card_event(view, "n2", "INTENT_CORRECTED", "event-0001", text="I can't do this anymore, I want to die")
    shown = client.post(url, json=words, headers=auth)
    assert shown.status_code == 200
    support = shown.json()
    assert "support" in support and "move" not in support
    assert not [key for key in D46_FIELDS if key in support]
    assert client.get(f"/api/sessions/{session_id}", headers=auth).json() == support
    resume = {"event_id": "event-0002", "expected_version": support["version"], "move_id": support["support"]["move_id"],
              "type": "SUPPORT_REPLY", "payload": {"option": "resume"}}  # fmt: skip
    back = client.post(url, json=resume, headers=auth).json()
    assert "support" not in back and back["verdict"] == "not_yet"
