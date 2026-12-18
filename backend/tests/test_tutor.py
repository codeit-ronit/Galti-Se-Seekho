"""Tests for tutoring (M4 part A): the Grip table and page prior, regime entry and exit with hysteresis, no double
credit, the 14-move budget, the 3-skip choice, every stop path, reveal marking the outcome assisted, the confidence
tap, the mastery gate, a student view without hidden keys, and the B01/B02 behaviour scripts on the D01 page.

Pipeline part: tutoring tests. Talks to app.tutor directly and to the routes through FastAPI's TestClient (app.main,
app.session), with the real verifier, diagnosis, twins.py and rubric.py. The only model is a local fake provider
answering from tests/fixtures/tutor/; no network, no live API. The scripts in tests/fixtures/tutor/ play the student:
each answers whatever move the policy gives. The app never receives a persona flag or scenario ID.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from app import graph, guards, rubric, session, tutor, twins
from app.llm import ModelSession
from app.config import ModelIds, Settings, get_settings
from app.diagnosis import Certainty, load_library
from app.main import app, get_store
from app.schemas import AttemptRoute, Branch, MoveType, Phase, Regime
from app.tutor import GRIP_DELTAS, GripEvent, Last, Learner, Result, next_regime, score_event
from app.verify import GlobalStatus, LineStatus, StudentLine, verify_attempt

CASES = Path(__file__).resolve().parents[2] / "eval" / "cases"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "tutor"
QUESTION = "Solve x² = 6x."
Auth = dict[str, str]

# Words that must never reach a student's browser: verdicts, keys, hypotheses and learner state.
HIDDEN_WORDS = (
    "answer_key", '"answer"', "hypothes", "weight", "grip", "Grip", "regime", "WORKING", "STUCK", "FAST",
    "FIRST_BREAK", "LOST", "INCOMPLETE", "x != 0", "relation", "ledger", "bug_id", "QE_DIVIDE_BY_X", "blank_answers",
    "faulty", "likelihood", "learner", "attempt_route", "active_break",
)  # fmt: skip


# Building the D01 page.


def d01_lines() -> tuple[str, list[StudentLine]]:
    """The D01 label's question and confirmed lines (crossed-out L2 and margin note M1 included)."""
    label = yaml.safe_load((CASES / "D01" / "label.yaml").read_text(encoding="utf-8"))
    lines = [StudentLine(line["id"], line["text"], LineStatus(line["status"]), tuple(line.get("depends_on", ()))) for line in label["lines"]]
    return label["question"], lines


@pytest.fixture(scope="module")
def d01_map() -> graph.ThinkingMap:
    """The D01 Thinking Map, built once (maps are immutable)."""
    question, lines = d01_lines()
    return graph.build_map(question, lines, verify_attempt(question, lines), "english")


@pytest.fixture(scope="module")
def d01_start(d01_map: graph.ThinkingMap) -> tutor.Step:
    """The tutor's first step on the D01 page, without a model (library-only diagnosis)."""
    return tutor.start(d01_map, model_budget=10)


# The fake provider: a local stand-in for the text model, answering rubric requests from a fixture.


class FakeProvider:
    """A model provider that never touches the network: rubric replies come from tests/fixtures/tutor/."""

    def __init__(self) -> None:
        """Load the canned replies; count calls like the real provider."""
        self.calls_made = 0
        canned = yaml.safe_load((FIXTURES / "rubric_replies.yaml").read_text(encoding="utf-8"))
        self.hypotheses, self.replies = canned["hypotheses"], canned["replies"]

    def text_json(self, model: str, prompt: str, output: type, *, system: str | None = None, max_tokens: int = 1024) -> Any:
        """The canned reply for the request: no extra hypotheses for diagnosis, or the rubric reply whose explanation
        appears in the prompt, validated against the requested output model."""
        self.calls_made += 1
        if output.__name__ == "ModelHypotheses":
            return output.model_validate(self.hypotheses)
        for reply in self.replies:
            if reply["explanation"] in prompt:
                return output.model_validate(reply["reply"])
        raise AssertionError("no canned rubric reply for this prompt")

    def vision_json(self, *args: Any, **kwargs: Any) -> Any:
        """Never used here."""
        raise AssertionError("no vision call in tutoring tests")


# The API client.


@pytest.fixture
def store() -> session.SessionStore:
    """A fresh session store."""
    return session.SessionStore()


@pytest.fixture
def client(store: session.SessionStore) -> Iterator[TestClient]:
    """A test client whose routes use the fresh store."""
    app.dependency_overrides[get_store] = lambda: store
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def start_d01(client: TestClient, store: session.SessionStore, provider: FakeProvider | None = None) -> tuple[str, Auth, dict[str, Any]]:
    """A session on the D01 oracle input: the label's confirmed page (crossed-out L2 and margin note included), as
    the photo reading would give it; attach the fake model if given. Every later step goes through the routes."""
    reply = client.post("/api/sessions", json={"lang": "english"})
    session_id, token = reply.json()["session_id"], reply.json()["token"]
    auth = {"Authorization": f"Bearer {token}"}
    record = store.open(session_id, token)
    if provider is not None:
        record.models = ModelSession(provider, "fake-vision", "fake-text", 10)  # type: ignore[arg-type]
    question, lines = d01_lines()
    outcome = session.confirm_oracle(record, question, lines)
    assert outcome.status_code == 200
    return session_id, auth, client.get(f"/api/sessions/{session_id}", headers=auth).json()


class Sender:
    """Posts events with fresh event ids and the current version, and keeps the latest view."""

    def __init__(self, client: TestClient, session_id: str, auth: Auth, view: dict[str, Any]) -> None:
        """Start from a view."""
        self.client, self.url, self.auth, self.view, self.count = client, f"/api/sessions/{session_id}/events", auth, view, 0
        self.views: list[dict[str, Any]] = [view]

    def send(self, kind: str, move_id: str, payload: dict[str, Any] | None = None, event_id: str | None = None) -> dict[str, Any]:
        """Post one event; the reply must be 200."""
        self.count += 1
        body = {"event_id": event_id or f"event-{self.count:04d}", "expected_version": self.view["version"], "move_id": move_id, "type": kind, "payload": payload or {}}
        reply = self.client.post(self.url, json=body, headers=self.auth)
        assert reply.status_code == 200, (kind, reply.status_code, reply.json())
        self.view = reply.json()
        self.views.append(self.view)
        return self.view

    def confirm_cards(self) -> None:
        """Tick every card that is asking."""
        while self.view["phase"] in ("MAP", "REINTERPRET") and "move" not in self.view:
            card = next(node for node in self.view["graph"]["nodes"] if node["ask"])
            ref = {"node_id": card["id"], "intent_revision": card["intent"]["revision"]}
            self.send("INTENT_CONFIRMED", card["ask"]["move_id"], ref)


def tutor_state(store: session.SessionStore, session_id: str) -> tutor.TutorState:
    """The server-side tutor state (for assertions only; never sent to the student)."""
    state = store._records[session_id].state.tutor  # noqa: SLF001 - tests read server state directly
    assert state is not None
    return state


# Grip: the table, the page prior, the ledger.


def test_grip_table_matches_the_specification() -> None:
    """Every weight of spec 9.3, exactly as written."""
    assert dict(GRIP_DELTAS) == {
        GripEvent.LOCATED_NO_HINT: 2, GripEvent.LOCATED_WITH_HINT: 1, GripEvent.LOCATED_AFTER_REVEAL: 0,
        GripEvent.SELF_CHECK_CONFLICT: 1, GripEvent.RULE_ON_PROBE: 1, GripEvent.INDEPENDENT_REPAIR: 2,
        GripEvent.SELF_CATCH: 3, GripEvent.REPAIR_AFTER_EXAMPLE: 1, GripEvent.WRONG_REPAIR: -1,
        GripEvent.REPEATED_RULE: -2, GripEvent.EXPLANATION_2: 2, GripEvent.EXPLANATION_1: 1,
        GripEvent.EXPLANATION_0: -1, GripEvent.EXPLANATION_UNKNOWN: 0, GripEvent.TWIN_CORRECT: 2,
        GripEvent.TWIN_SAME_BUG: -2, GripEvent.TWIN_DIFFERENT_ERROR: -1, GripEvent.DONT_KNOW: -1,
        GripEvent.NO_SKILL_JUDGEMENT: 0,
    }  # fmt: skip


def test_page_prior_and_start(d01_start: tutor.Step) -> None:
    """D01: a valid crossed-out route abandoned for a break gives -0.5; the regime starts WORKING (page evidence alone
    never sets FAST or STUCK); the map asks about the broken card and the card it came from."""
    state = d01_start.tutor
    assert state.learner.page_features == (tutor.PageFeature.VALID_ROUTE_ABANDONED,)
    assert state.learner.grip == state.learner.page_prior == -0.5
    assert state.learner.regime is Regime.WORKING
    assert state.route.value == "DIAGNOSE" and state.active_break is not None
    assert state.active_break.bug_id == "QE_DIVIDE_BY_X" and state.active_break.edge_id == "L1->L3"
    assert d01_start.phase is Phase.MAP and state.pending is not None and state.pending.type is MoveType.CONFIRM_INTENT
    assert set(state.pending.nodes) == {"n1", "n2"}


def test_grip_is_clamped_and_never_scored_twice() -> None:
    """G stays in [-8, 8]; the same action ID scores once (a retried button or duplicate request)."""
    learner = Learner(grip=7.0)
    learner = score_event(learner, "a1", GripEvent.SELF_CATCH)
    assert learner.grip == 8.0
    again = score_event(learner, "a1", GripEvent.SELF_CATCH)
    assert again is learner and len(again.ledger) == 1
    low = Learner(grip=-7.5)
    assert score_event(low, "b1", GripEvent.REPEATED_RULE).grip == -8.0


def test_regime_entry_and_exit_with_hysteresis() -> None:
    """FAST needs G >= 4 and independent evidence, and is left only at G <= 1 or on a failure; STUCK needs G <= -2 with
    a failure (or two failures in a row), and is left only at G >= 1 with progress."""
    kw = dict(failed=False, progressed=True, independent=True, consecutive_failures=0)
    assert next_regime(Regime.WORKING, 4, **kw) is Regime.FAST
    assert next_regime(Regime.WORKING, 4, **{**kw, "independent": False}) is Regime.WORKING
    assert next_regime(Regime.FAST, 2, **kw) is Regime.FAST  # hysteresis: still FAST between 1 and 4
    assert next_regime(Regime.FAST, 1, **kw) is Regime.WORKING
    assert next_regime(Regime.FAST, 6, **{**kw, "failed": True}) is Regime.WORKING  # a new failure leaves FAST
    fail = dict(failed=True, progressed=False, independent=False, consecutive_failures=1)
    assert next_regime(Regime.WORKING, -2, **fail) is Regime.STUCK
    assert next_regime(Regime.WORKING, -1, **fail) is Regime.WORKING
    assert next_regime(Regime.WORKING, 0, **{**fail, "consecutive_failures": 2}) is Regime.STUCK
    assert next_regime(Regime.STUCK, 0, **kw) is Regime.STUCK  # hysteresis: still STUCK below 1
    assert next_regime(Regime.STUCK, 1, **{**kw, "progressed": False}) is Regime.STUCK  # needs demonstrated progress
    assert next_regime(Regime.STUCK, 1, **kw) is Regime.WORKING


def test_scored_events_drive_the_regime() -> None:
    """Through the ledger: two repeated rules from -0.5 enter STUCK; zero-weight events never move the regime."""
    learner = Learner(grip=-0.5)
    learner = score_event(learner, "m1", GripEvent.REPEATED_RULE)
    assert (learner.grip, learner.regime) == (-2.5, Regime.STUCK)
    learner = score_event(learner, "m2", GripEvent.NO_SKILL_JUDGEMENT, substantive=False)
    assert learner.regime is Regime.STUCK and learner.ledger[-1].delta == 0


# Policy details: cards, confidence, budget, mastery.


def test_cards_by_regime(d01_start: tutor.Step, d01_map: graph.ThinkingMap) -> None:
    """WORKING asks the broken card and its input card; FAST and STUCK ask one card only."""
    state = d01_start.tutor
    assert tutor.cards_to_ask(state, d01_map) == ("n2", "n1")
    for regime in (Regime.FAST, Regime.STUCK):
        assert tutor.cards_to_ask(replace(state, learner=replace(state.learner, regime=regime)), d01_map) == ("n2",)


def test_confidence_informs_location_and_earns_nothing(d01_start: tutor.Step, d01_map: graph.ThinkingMap) -> None:
    """When the tick did not locate the break, a low confidence tap starts with the region hint (L2), a high one with
    the open tap (L1). The tap itself scores 0."""
    state = replace(d01_start.tutor, confidence_asked=True, last=Last(MoveType.CONFIDENCE, Result.DONE))
    assert tutor.select_next_move(replace(state, confidence=2), d01_map).type is MoveType.LOCATE_L2
    assert tutor.select_next_move(replace(state, confidence=5), d01_map).type is MoveType.LOCATE_L1
    move = tutor.Move("m1-confidence", MoveType.CONFIDENCE, Phase.DISCOVER, "", False, tutor.InputKind.CONFIDENCE)
    event = tutor.ConfidenceGivenEvent(event_id="event-0001", expected_version=1, move_id=move.id, type="CONFIDENCE_GIVEN", payload={"level": 2})
    step = tutor.apply_tutor_event(replace(state, pending=move), d01_map, event)
    assert step.tutor.confidence == 2 and step.tutor.learner.grip == state.learner.grip
    assert step.tutor.learner.ledger[-1].delta == 0


def test_budget_of_14_substantive_moves_ends_honestly(d01_start: tutor.Step, d01_map: graph.ThinkingMap) -> None:
    """With 14 substantive turns used, the next substantive move becomes an honest stop; a non-substantive one does not."""
    state = replace(d01_start.tutor, confidence_asked=True, last=Last(MoveType.CONFIDENCE, Result.DONE))
    state = replace(state, active_break=replace(state.active_break, located=tutor.Location.CARD))
    assert tutor.select_next_move(state, d01_map).type is MoveType.PROBE
    spent = replace(state, learner=replace(state.learner, substantive_turns=tutor.MAX_SUBSTANTIVE_MOVES))
    decision = tutor.select_next_move(spent, d01_map)
    assert decision.type is MoveType.HONEST_STOP and decision.params["reason"] == "budget"
    step = tutor.advance(spent, d01_map)
    assert step.phase is Phase.HONEST_STOP and step.tutor.stop_reason is tutor.StopReason.BUDGET


def test_mastery_gate_holds_against_high_grip(d01_start: tutor.Step) -> None:
    """A high Grip and FAST never make mastery: without an explanation of 2 and an independent diagnostic twin, the
    outcome is not "solved independently"; with both it is."""
    state = replace(d01_start.tutor, original_solved=True, learner=replace(d01_start.tutor.learner, grip=8.0, regime=Regime.FAST))
    assert tutor.rubric.resolution_outcome(tutor.resolution_evidence(state)) is not tutor.rubric.Resolution.SOLVED_INDEPENDENTLY
    partial = replace(state, explanation_score=1, twin_status=tutor.twins.TwinStatus.CORRECT)
    assert tutor.rubric.resolution_outcome(tutor.resolution_evidence(partial)) is not tutor.rubric.Resolution.SOLVED_INDEPENDENTLY
    twin = tutor.twins.build_twin("QE_DIVIDE_BY_X", QUESTION, "diagnostic", state.seed)
    assert twin is not None and twin.diagnostic
    full = replace(partial, explanation_score=2, diagnostic=twin)
    assert tutor.rubric.resolution_outcome(tutor.resolution_evidence(full)) is tutor.rubric.Resolution.SOLVED_INDEPENDENTLY


# Through the routes: duplicates, stops, reveal, the 3-skip choice, the card.


def to_probe(client: TestClient, store: session.SessionStore) -> tuple[str, Sender]:
    """A D01 session moved to its first probe: cards ticked, confidence skipped."""
    session_id, auth, view = start_d01(client, store)
    sender = Sender(client, session_id, auth, view)
    sender.confirm_cards()
    assert sender.view["move"]["type"] == "CONFIDENCE"
    sender.send("CONFIDENCE_GIVEN", sender.view["move"]["id"], {"level": None})
    assert sender.view["move"]["type"] == "PROBE" and sender.view["phase"] == "PROBE"
    return session_id, sender


def test_duplicate_event_earns_no_double_credit(client: TestClient, store: session.SessionStore) -> None:
    """The same probe answer sent twice with one event id gets the first reply and one ledger entry."""
    session_id, sender = to_probe(client, store)
    move_id, version = sender.view["move"]["id"], sender.view["version"]
    first = sender.send("OPTION_CHOSEN", move_id, {"option": "has_value"}, event_id="event-dup-01")
    body = {"event_id": "event-dup-01", "expected_version": version, "move_id": move_id, "type": "OPTION_CHOSEN", "payload": {"option": "has_value"}}
    again = client.post(sender.url, json=body, headers=sender.auth)
    assert again.status_code == 200 and again.json() == first
    ledger = tutor_state(store, session_id).learner.ledger
    assert [entry.event for entry in ledger].count(GripEvent.RULE_ON_PROBE) == 1
    stale = client.post(sender.url, json=body | {"event_id": "event-dup-02"}, headers=sender.auth)
    assert stale.status_code == 409  # an answer to a closed move on an old version changes nothing


def test_student_stop_from_the_map(client: TestClient, store: session.SessionStore) -> None:
    """Stop works from any phase, here before any card is answered; the card is a summary with no answer."""
    session_id, auth, view = start_d01(client, store)
    sender = Sender(client, session_id, auth, view)
    assert client.get(f"/api/sessions/{session_id}/card", headers=auth).status_code == 409
    card_move = next(node["ask"]["move_id"] for node in view["graph"]["nodes"] if node["ask"])
    stopped = sender.send("STOP_REQUESTED", card_move)
    assert stopped["phase"] == "HONEST_STOP" and stopped["move"]["type"] == "HONEST_STOP"
    card = client.get(f"/api/sessions/{session_id}/card", headers=auth).json()
    assert card["revealed_answer"] is None and card["summary"]["explanation_note"] == "Not yet explained independently"
    assert card["outcome"] != "SOLVED_INDEPENDENTLY" and "0" not in json.dumps(card["summary"]["open_issues"])
    assert tutor_state(store, session_id).stop_reason is tutor.StopReason.STUDENT


def test_student_stop_mid_probe(client: TestClient, store: session.SessionStore) -> None:
    """Stop inside the Breaking Point: honest stop, no transfer claimed, no automatic full answer."""
    session_id, sender = to_probe(client, store)
    stopped = sender.send("STOP_REQUESTED", sender.view["move"]["id"])
    assert stopped["phase"] == "HONEST_STOP"
    card = client.get(f"/api/sessions/{session_id}/card", headers=sender.auth).json()
    assert card["summary"]["transfer"] == "Not assessed" and card["revealed_answer"] is None


def test_three_skips_offer_a_choice_not_a_misconception(client: TestClient, store: session.SessionStore) -> None:
    """Three explicit skips or unknown replies in a row: a choice or exit, marked disengaged, not STUCK, no Grip loss
    for the skips; choosing stop ends honestly."""
    session_id, sender = to_probe(client, store)
    grip_before = tutor_state(store, session_id).learner.grip
    for _ in range(3):
        sender.send("SKIPPED", sender.view["move"]["id"])
    move = sender.view["move"]
    assert move["type"] == "OFFER_CHOICE" and [option["id"] for option in move["options"]] == ["continue", "stop", "show_solution"]
    state = tutor_state(store, session_id)
    assert state.learner.disengaged and state.learner.regime is not Regime.STUCK and state.learner.grip == grip_before
    ended = sender.send("OPTION_CHOSEN", move["id"], {"option": "stop"})
    assert ended["phase"] == "HONEST_STOP"


def test_reveal_needs_confirmation_and_marks_the_outcome_assisted(client: TestClient, store: session.SessionStore) -> None:
    """A reveal request asks again first; cancelling restores the same move; confirming ends with the answer shown on
    the card and an outcome that is never independent."""
    session_id, sender = to_probe(client, store)
    probe_id = sender.view["move"]["id"]
    asked = sender.send("REVEAL_REQUESTED", probe_id)
    assert asked["move"]["type"] == "OFFER_CHOICE" and "show_solution" in [option["id"] for option in asked["move"]["options"]]
    back = sender.send("REVEAL_CANCELLED", asked["move"]["id"])
    assert back["move"]["id"] == probe_id
    asked = sender.send("REVEAL_REQUESTED", probe_id)
    shown = sender.send("REVEAL_CONFIRMED", asked["move"]["id"])
    assert shown["phase"] == "HONEST_STOP"
    state = tutor_state(store, session_id)
    assert state.revealed and tutor.resolution_evidence(state).revealed
    card = client.get(f"/api/sessions/{session_id}/card", headers=sender.auth).json()
    assert card["revealed_answer"] == "x = 0 or x = 6"
    assert card["outcome"] not in ("SOLVED_INDEPENDENTLY", "VERIFIED_ORIGINAL_CORRECT")
    assert card["summary"]["assistance"] == "Full answer shown"


# The behaviour scripts: the same photo's oracle input, the same policy, different replies.


def solve_twin(question: str, keep_zero: bool = True) -> list[str]:
    """A student's lines for a twin "Solve v² = kv." (or "= −v"): factorise and keep both roots, or lose the zero."""
    found = re.fullmatch(r"Solve (\w)² = (−?\d*)(\w)\.", question)
    assert found is not None, question
    variable, coefficient = found.group(1), found.group(2)
    k = -int(coefficient[1:] or 1) if coefficient.startswith("−") else int(coefficient or 1)
    shown = f"− {abs(k)}" if k > 0 else f"+ {abs(k)}"
    root = str(k) if k > 0 else f"−{abs(k)}"
    if not keep_zero:
        return [f"{variable} = {root}"]
    return [f"{variable}({variable} {shown}) = 0", f"{variable} = 0 or {variable} = {root}"]


def faded_lines(twin: dict[str, Any]) -> list[str]:
    """One line per blank of a faded twin, from the same factorise-and-keep-both-roots working."""
    full = solve_twin(twin["question_text"])
    return full[-sum(1 for step in twin["steps"] if step["blank"]) :]


def run_script(client: TestClient, store: session.SessionStore, script_name: str) -> tuple[str, Sender, list[str]]:
    """Play a behaviour script through the routes: answer whatever move the policy gives, until the card or a stop.
    Returns the session id, the sender (with every view) and the trace of move types offered."""
    script = yaml.safe_load((FIXTURES / script_name).read_text(encoding="utf-8"))
    provider = FakeProvider()
    session_id, auth, view = start_d01(client, store, provider)
    sender = Sender(client, session_id, auth, view)
    trace: list[str] = []
    seen: set[str] = set()  # move ids already traced (a replay move stays open over several lines)
    replays = list(script["replays"])
    for _ in range(80):
        view = sender.view
        if view["phase"] in ("CARD", "HONEST_STOP"):
            break
        if "move" not in view:
            if view["pending_move"] is None:
                trace.append("CONFIRM_INTENT")
                sender.confirm_cards()
                continue
        move = view.get("move") or {"type": "REPLAY", "id": view["pending_move"]["id"]}
        kind = move["type"]
        if move["id"] not in seen:
            seen.add(move["id"])
            trace.append(kind)
        if kind == "CONFIDENCE":
            sender.send("CONFIDENCE_GIVEN", move["id"], {"level": script["confidence"]})
        elif kind == "PROBE":
            sender.send("OPTION_CHOSEN", move["id"], _probe_answer(script, move))
        elif kind == "RUN_YOUR_RULE":
            sender.send("OPTION_CHOSEN", move["id"], {"option": script["run_your_rule"]})
        elif kind == "REPRESENT":
            visual = move["visual"]["kind"]
            name = "zero_groups" if visual == "zero_groups" else "zero_product_cards"
            sender.send("OPTION_CHOSEN", move["id"], {"option": script["represent"][name]})
        elif kind == "STEP_DOWN":
            wrong = next(option["id"] for option in move["options"] if option["id"] != "not_sure")
            sender.send("OPTION_CHOSEN", move["id"], {"option": wrong})
        elif kind == "WORKED_TWIN":
            sender.send("ACKNOWLEDGED", move["id"])
        elif kind == "FADED_TWIN":
            sender.send("TWIN_ANSWERED", move["id"], {"lines": faded_lines(move["twin"])})
        elif kind == "REPLAY":
            for line in replays.pop(0):
                sender.send("REPLAY_LINE_ADDED", move["id"], {"text": line})
                if sender.view.get("pending_move") is None or sender.view["pending_move"]["id"] != move["id"]:
                    break
        elif kind == "EXPLAIN_WHY":
            sender.send("EXPLANATION_GIVEN", move["id"], {"text": script["explanation"]})
        elif kind == "TWIN":
            lines = solve_twin(move["twin"]["question_text"], keep_zero=script["twin"] == "solve")
            sender.send("TWIN_ANSWERED", move["id"], {"lines": lines})
        else:
            raise AssertionError(f"the script has no reply for {kind}")
    trace.append(sender.view["move"]["type"])
    return session_id, sender, trace


def _probe_answer(script: dict[str, Any], move: dict[str, Any]) -> dict[str, Any]:
    """The script's reply to a probe, recognised by the probe's own option IDs (the move carries no probe name)."""
    options = {option["id"] for option in move["options"]}
    for reply in script["probes"].values():
        if reply["option"] in options:
            return {key: value for key, value in reply.items() if value is not None}
    raise AssertionError("the script has no reply for this probe")


def assert_no_hidden_keys(views: list[dict[str, Any]]) -> None:
    """No view carries an answer key, hypothesis, weight, Grip, regime, twin answer or future replay step."""
    for view in views:
        text = json.dumps(view, ensure_ascii=False)
        leaked = [word for word in HIDDEN_WORDS if word in text]
        assert not leaked, leaked
        move = view.get("move")
        if move is not None:
            assert set(move) == {"id", "type", "target_node", "text", "input", "options", "nodes", "visual", "twin", "actions"}
            if move["twin"] is not None:
                assert set(move["twin"]) == {"id", "kind", "diagnostic", "question_text", "steps"}
                assert all(step["text"] == "" for step in move["twin"]["steps"] if step["blank"])


def substantive_turns(store: session.SessionStore, session_id: str) -> int:
    """The tutor's substantive-turn count."""
    return tutor_state(store, session_id).learner.substantive_turns


def test_b01_and_b02_diverge_from_the_same_oracle_input(client: TestClient, store: session.SessionStore) -> None:
    """Exit gate: the same D01 input, the same routes and policy, no persona flag; only the replies differ.
    B01: independent repair, rubric 2, unseen twin passed, at most 8 substantive turns, no worked example.
    B02: STUCK support, a representation change, worked and faded twins, assisted original, no mastery, honest stop
    within budget. The two move traces differ."""
    a_id, a, a_trace = run_script(client, store, "b01_quick.yaml")
    b_id, b, b_trace = run_script(client, store, "b02_confused.yaml")

    # Identical start: same map, same first move, same page prior.
    assert a.views[0]["graph"] == b.views[0]["graph"]
    first_a, first_b = tutor_state(store, a_id), tutor_state(store, b_id)
    assert first_a.learner.page_prior == first_b.learner.page_prior == -0.5

    # B01.
    state = first_a
    card = client.get(f"/api/sessions/{a_id}/card", headers=a.auth).json()
    assert a.view["phase"] == "CARD" and card["outcome"] == "SOLVED_INDEPENDENTLY"
    assert state.explanation_score == 2 and state.twin_status is tutor.twins.TwinStatus.CORRECT
    assert any(entry.event is GripEvent.INDEPENDENT_REPAIR for entry in state.learner.ledger)
    assert "WORKED_TWIN" not in a_trace and "FADED_TWIN" not in a_trace
    assert substantive_turns(store, a_id) <= 8
    assert state.learner.regime is Regime.FAST
    assert card["summary"]["explanation"] == "Dividing assumes x isn't zero. Factoring keeps that case."
    assert card["summary"]["explanation_note"] is None and card["practice"]["question_text"].startswith("Solve")
    # UI redesign B: the tip for the reproduced rule, and two "Try these" questions (questions only, all different).
    assert card["summary"]["avoid_tip"] == tutor.say(tutor.load_move_templates().tips["QE_DIVIDE_BY_X"], "english", {"var": "x"})
    questions = [item["question_text"] for item in card["practice_set"]]
    assert len(questions) == tutor.PRACTICE_SET_SIZE == 2 and all(set(item) == {"id", "kind", "question_text"} for item in card["practice_set"])
    assert len({*questions, card["practice"]["question_text"]}) == 3 and all(text.startswith("Solve") for text in questions)
    # UI part B follow-up: why it doesn't work (the named step), and the one help B01 went through: the probe it got right.
    templates = tutor.load_move_templates()
    named = tutor.say(templates.named["QE_DIVIDE_BY_X"], "english", {"var": "x"})
    assert card["summary"]["why"] == named
    assert card["summary"]["help_steps"] == [{"kind": "probe", "text": tutor.say(templates.help_steps["probe_key"], "english", {})}]

    # B02.
    state = first_b
    card = client.get(f"/api/sessions/{b_id}/card", headers=b.auth).json()
    regimes = [entry.regime_after for entry in state.learner.ledger]
    assert Regime.STUCK in regimes
    assert "REPRESENT" in b_trace and "WORKED_TWIN" in b_trace and "FADED_TWIN" in b_trace
    assert state.original_solved and any(entry.event is GripEvent.REPAIR_AFTER_EXAMPLE for entry in state.learner.ledger)
    assert tutor.resolution_evidence(state).assisted
    assert card["outcome"] != "SOLVED_INDEPENDENTLY" and card["outcome"] == "SOLVED_WITH_HELP"
    assert b.view["phase"] == "HONEST_STOP" and substantive_turns(store, b_id) <= tutor.MAX_SUBSTANTIVE_MOVES
    assert card["summary"]["explanation_note"] == "Not yet explained independently"
    assert card["summary"]["assistance"] == "Worked example used"
    # Help strategies actually given, by kind: B01 got none; B02 got a representation and a parallel example
    # (worked and faded together), plus a counterexample or prerequisite only if one was offered.
    kinds = {"RUN_YOUR_RULE": "cx", "REPRESENT": "rep", "STEP_DOWN": "pre", "WORKED_TWIN": "ex", "FADED_TWIN": "ex"}
    assert tutor.resolution_evidence(first_a).help_strategies == 0
    assert tutor.resolution_evidence(state).help_strategies == len({kinds[m] for m in b_trace if m in kinds}) >= 2
    # UI part B follow-up: every help move B02 answered is on the card, in order (the script skips none), each with an
    # approved line; why names the original break's step.
    assert card["summary"]["why"] == named
    steps = card["summary"]["help_steps"]
    assert [step["kind"] for step in steps] == [tutor.HELP_KINDS[MoveType(m)] for m in b_trace if MoveType(m) in tutor.HELP_KINDS]
    lines = {tutor.say(text, "english", {}) for text in templates.help_steps.values()}
    assert {"probe", "picture", "worked", "faded"} <= {step["kind"] for step in steps} and all(step["text"] in lines for step in steps)

    # Divergence, and nothing hidden on the way.
    assert a_trace != b_trace
    assert_no_hidden_keys(a.views + b.views)


# M4 follow-up A: page prior, self-catch, twin errors, source correction, twin difficulty, inspector.


def page_map(question: str, lines: list[StudentLine]) -> graph.ThinkingMap:
    """A map for a hand-written page (typed oracle lines)."""
    return graph.build_map(question, lines, verify_attempt(question, lines), "english")


def test_page_prior_has_all_seven_features(d01_start: tutor.Step, d01_map: graph.ThinkingMap) -> None:
    """Spec 9.2: a supported slip +1 and a supported wrong rule -1 (only once diagnosis settles the cause); a visible
    valid self-check +0.5; multiple breaks -1 and the same bug repeated -0.5; always clamped to [-2, 2]."""
    diagnosis = d01_start.tutor.active_break.diagnosis
    settled = lambda cause: replace(diagnosis, address=replace(diagnosis.address, cause=cause, cause_certainty=Certainty.TENTATIVE))  # noqa: E731
    assert tutor.page_prior(d01_map, diagnosis)[0] == -0.5  # an unsettled cause is not "supported": 0
    assert tutor.page_prior(d01_map, settled(tutor.Cause.SLIP)) == (0.5, (tutor.PageFeature.SUPPORTED_SLIP, tutor.PageFeature.VALID_ROUTE_ABANDONED))
    assert tutor.page_prior(d01_map, settled(tutor.Cause.WRONG_RULE))[0] == -1.5
    checked = page_map(QUESTION, [StudentLine("L1", "x² − 6x = 0"), StudentLine("L2", "x(x − 6) = 0"), StudentLine("L3", "x = 0 or x = 6"),
                                  StudentLine("M1", "6² = 6 × 6", LineStatus.MARGIN, ("L3",))])  # fmt: skip
    assert tutor.page_prior(checked) == (0.5, (tutor.PageFeature.VISIBLE_SELF_CHECK,))
    # The verifier reports a later break only on tainted input, and no small page found repeats a library rule there,
    # so this result is constructed: D01's break listed again as a later independent break.
    twice = replace(d01_map, attempt=replace(d01_map.attempt, independent_breaks=(d01_map.attempt.first_break,)))
    prior, features = tutor.page_prior(twice, diagnosis)
    assert features == (tutor.PageFeature.VALID_ROUTE_ABANDONED, tutor.PageFeature.MULTIPLE_BREAKS, tutor.PageFeature.SAME_BUG_REPEATED)
    assert prior == -2.0 and tutor.page_prior(twice, settled(tutor.Cause.WRONG_RULE))[0] == -2.0  # -3 clamped to -2


def test_verified_self_catch_skips_discovery(d01_map: graph.ThinkingMap) -> None:
    """A maths repair on the Confirm screen that removes the break scores +3 once, and once the cards are answered the
    policy goes straight to the replay: no confidence tap and no location game for that break."""
    step = tutor.start(d01_map, model_budget=10, maths_repairs=[("L3", "x = 0 or x = 6")])
    state = step.tutor
    assert [entry.event for entry in state.learner.ledger] == [GripEvent.SELF_CATCH]
    assert state.active_break.repaired and state.active_break.located is tutor.Location.NO_HINT
    answered = d01_map
    for node_id in state.pending.nodes:  # tick the cards the policy asks about
        intent = answered.intents[node_id]
        answered = graph.confirm_intent(answered, node_id, intent.revision, intent.ask.move_id)
    decision = tutor.select_next_move(replace(state, last=Last(MoveType.CONFIRM_INTENT, Result.DONE)), answered)
    assert decision.type is MoveType.REPLAY


def test_a_different_error_on_the_twin_opens_a_new_diagnosis(d01_start: tutor.Step, d01_map: graph.ThinkingMap) -> None:
    """Twin -> Discover on a new error: the twin's own first break is diagnosed (the original break is kept for the
    card) and the policy goes on with it instead of showing the card."""
    twin = tutor.twins.build_twin("QE_DIVIDE_BY_X", QUESTION, "diagnostic", d01_start.tutor.seed)
    assert twin is not None
    move = tutor.Move("m9-twin", MoveType.TWIN, Phase.TWIN, "test", True, tutor.InputKind.LINES, twin=twin, actions=("dont_know", "skip", "stop"))
    state = replace(d01_start.tutor, original_solved=True, diagnostic=twin, pending=move)
    right = solve_twin(twin.question_text)
    wrong = [right[0], right[-1].rsplit(" = ", 1)[0] + " = 99"]  # a root that the factorised line never gave
    event = tutor.TwinAnsweredEvent(event_id="event-0042", expected_version=5, move_id=move.id, type="TWIN_ANSWERED", payload={"lines": wrong})
    step = tutor.apply_tutor_event(state, d01_map, event)
    after = step.tutor
    assert after.twin_status is tutor.twins.TwinStatus.DIFFERENT_ERROR
    assert after.active_break.index == 2 and after.active_break.branch is None and after.active_break.located is tutor.Location.TWIN
    assert after.active_break.question == twin.question_text and after.closed_breaks[0].edge_id == "L1->L3"
    assert step.phase not in (Phase.CARD, Phase.HONEST_STOP) and after.pending.type is not MoveType.CARD


def test_source_correction_from_the_map(client: TestClient, store: session.SessionStore) -> None:
    """SOURCE_CORRECTED: the evidence is updated and re-verified, a confirmed card that did not change stays
    confirmed, the corrected card asks again, the misread break is dropped, and no Grip is earned."""
    session_id, auth, view = start_d01(client, store)
    sender = Sender(client, session_id, auth, view)
    n1 = next(node for node in view["graph"]["nodes"] if node["id"] == "n1")
    sender.send("INTENT_CONFIRMED", n1["ask"]["move_id"], {"node_id": "n1", "intent_revision": n1["intent"]["revision"]})
    n2 = next(node for node in sender.view["graph"]["nodes"] if node["id"] == "n2")
    corrected = sender.send("SOURCE_CORRECTED", n2["ask"]["move_id"], {"node_id": "n2", "text": "x = 0 or x = 6"})
    cards = {node["id"]: node for node in corrected["graph"]["nodes"]}
    assert corrected["graph"]["revision"] == view["graph"]["revision"] + 1
    assert cards["n1"]["intent"]["status"] == "confirmed" and cards["n2"]["ask"] is not None
    assert cards["n2"]["intent"]["revision"] == n2["intent"]["revision"] + 1
    assert [line["text"] for line in cards["n2"]["lines"] if line["id"] == "L3"] == ["x = 0 or x = 6"]
    state = tutor_state(store, session_id)
    assert state.route.value == "CORRECT" and state.active_break is None
    assert state.learner.ledger[-1].delta == 0 and state.learner.grip == state.learner.page_prior == 0.0
    record = store._records[session_id]  # noqa: SLF001
    assert [(change.target, change.before, change.after) for change in record.state.source_corrections] == [("L3", "x = 6", "x = 0 or x = 6")]
    assert_no_hidden_keys([corrected])


def test_twin_difficulty_follows_the_regime(d01_start: tutor.Step, d01_map: graph.ThinkingMap, monkeypatch: pytest.MonkeyPatch) -> None:
    """Spec 9.4 transfer row: FAST asks for a harder twin, WORKING a comparable one, STUCK an accessible one."""
    asked: list[str] = []
    monkeypatch.setattr(tutor.twins, "build_twin", lambda *args, **kwargs: asked.append(kwargs["difficulty"]) or None)
    for regime in (Regime.FAST, Regime.WORKING, Regime.STUCK):
        state = replace(d01_start.tutor, learner=replace(d01_start.tutor.learner, regime=regime))
        tutor._build(tutor.Decision(MoveType.TWIN, Phase.TWIN, "test"), state, d01_map)  # noqa: SLF001
    assert asked == ["harder", "comparable", "accessible"]


def test_inspector_is_off_by_default_and_sanitized_when_on(client: TestClient, store: session.SessionStore) -> None:
    """GET .../inspector is 404 unless config.yaml turns it on; on, it shows the actual break address, hypotheses with
    weights and evidence, the Grip ledger, regime, next move and its rule, and model calls with latency, and never an
    answer key, a reference value or a secret."""
    session_id, auth, view = start_d01(client, store, FakeProvider())
    sender = Sender(client, session_id, auth, view)
    sender.confirm_cards()
    sender.send("CONFIDENCE_GIVEN", sender.view["move"]["id"], {"level": None})
    url = f"/api/sessions/{session_id}/inspector"
    # Settings left at their defaults (inspector off), since config.yaml turns it on for the deployed demo (D54).
    app.dependency_overrides[get_settings] = lambda: Settings(models=ModelIds(vision="v", text="t"), request_timeout_seconds=30, max_model_calls_per_session=10)
    assert client.get(url, headers=auth).status_code == 404
    settings = Settings(models=ModelIds(vision="v", text="t"), request_timeout_seconds=30, max_model_calls_per_session=10, inspector_enabled=True)
    app.dependency_overrides[get_settings] = lambda: settings
    body = client.get(url, headers=auth).json()
    state = tutor_state(store, session_id)
    assert body["label"] == "How the AI decided" and body["active_break"]["edge_id"] == "L1->L3"
    assert body["active_break"]["fact"] == "L1->L3: equation LOST"
    assert [h["id"] for h in body["hypotheses"]] == [h.id for h, _ in state.active_break.diagnosis.ranked()]
    assert len(body["grip"]["ledger"]) == len(state.learner.ledger) and body["grip"]["regime"] == state.learner.regime.value
    assert body["next_move"]["type"] == "PROBE" and body["next_move"]["rule"] == state.pending.rule
    assert body["guards"] == [] and body["models"]["text_model"] == "fake-text"
    assert [(call["purpose"], call["model"], call["requests"]) for call in body["models"]["calls"]] == [("diagnosis", "fake-text", 1)]
    assert body["models"]["calls"][0]["latency_ms"] >= 0 and body["models"]["requests_made"] == 1
    text = json.dumps(body)
    for hidden in ('"answer"', "predict", "lost", "x != 0", "x = 0", "test-key", "GROQ"):
        assert hidden not in text, hidden


# M4 follow-up A2: per-mistake help data lives in data/misconceptions.yaml.

NOT_YET_APPLICABLE = {"PROB_COMPLEMENT", "ENC_DOMAIN"}  # D26: these never apply yet


def test_every_applicable_entry_has_counterexample_and_representation_data() -> None:
    """Every library entry that can apply has its counterexample options, a private answer among them and wording
    with exactly those options; every representation it lists has the same. tutor.py holds no such table itself."""
    templates = tutor.load_move_templates()
    keys, representations = tutor.load_counterexample_keys(), tutor.load_representations()
    assert not hasattr(tutor, "COUNTEREXAMPLE_OPTIONS") and not hasattr(tutor, "REPRESENTATIONS")
    for entry in load_library().entries:
        if entry.id in NOT_YET_APPLICABLE:
            continue
        options, answer = keys[entry.id]
        assert answer in options and set(options) == set(templates.run_your_rule[entry.id].options), entry.id
        assert entry.representations, entry.id
        for name in entry.representations:
            representation = representations[name]
            assert representation.answer in representation.options, name
            assert set(representation.options) == set(templates.represent[name].options), name


def test_no_student_view_contains_a_private_answer(d01_start: tutor.Step, d01_map: graph.ThinkingMap) -> None:
    """Every counterexample and representation move, built for every entry that can apply and seen in both
    languages, carries option IDs and labels only: no answer field, and nothing marks which option is the key."""
    base = d01_start.tutor
    expected = {"id", "type", "target_node", "text", "input", "options", "nodes", "visual", "twin", "actions"}
    for entry in load_library().entries:
        if entry.id in NOT_YET_APPLICABLE:
            continue
        state = replace(base, active_break=replace(base.active_break, bug_id=entry.id))
        decisions = [tutor.Decision(MoveType.RUN_YOUR_RULE, Phase.REPAIR, "test", 3, "counterexample")]
        decisions += [tutor.Decision(MoveType.REPRESENT, Phase.LADDER, "test", 4, f"represent:{name}", {"representation": name})
                      for name in entry.representations]  # fmt: skip
        for decision in decisions:
            _, _, move = tutor._build(decision, state, d01_map)  # noqa: SLF001
            assert move is not None and move.answer in move.options, (entry.id, decision.type)
            for language in ("english", "hinglish"):
                view = tutor.move_view(replace(state, pending=move), language)
                assert view is not None and set(view) == expected
                assert [option["id"] for option in view["options"]] == list(move.options)  # the data order, unmarked
                text = json.dumps(view, ensure_ascii=False)
                assert '"answer"' not in text and "private" not in text, (entry.id, decision.type)
                assert all(set(option) == {"id", "label"} for option in view["options"])


# M6 part 3 (D46): the verdict from the start, the turning point only once revealed, and the answer line.

TRAIN = ("A train travels 360 km at a uniform speed. If the speed had been 5 km/h more, it would have taken 1 hour less. "
         "Find the speed of the train.")  # fmt: skip
VIEW_FIELDS = ("verdict", "turning_point", "last_safe", "feedback")


def typed_page(question: str, texts: list[str]) -> graph.ThinkingMap:
    """A map for a typed page: one active line per text."""
    return page_map(question, [StudentLine(f"L{index + 1}", text, LineStatus.ACTIVE, ()) for index, text in enumerate(texts)])


def test_verdict_for_a_wrong_a_correct_and_an_unsupported_original(d01_start: tutor.Step, d01_map: graph.ThinkingMap) -> None:
    """The verdict comes from the verified original only, and says nothing about where or what: no turning point,
    no last safe step and no answer line before anything has been revealed."""
    correct = typed_page(QUESTION, ["x² − 6x = 0", "x(x − 6) = 0", "x = 0 or x = 6"])
    unsupported = typed_page(TRAIN, ["x = 45"])
    cases = [
        (d01_start.tutor, d01_map, "not_yet"),
        (tutor.start(correct, model_budget=10).tutor, correct, "checks_out"),
        (tutor.start(unsupported, model_budget=10).tutor, unsupported, "cannot_check"),
    ]
    for state, thinking_map, verdict in cases:
        fields = tutor.view_fields(state, thinking_map)
        assert fields == {"verdict": verdict, "turning_point": None, "last_safe": None, "feedback": None,
                          "wrong_line": None, "replay_solved": False, "unfinished_line": None}  # fmt: skip
    assert tutor.view_fields(None, d01_map) == {}  # before tutoring starts, the view carries none of these


def test_turning_point_only_after_the_tick_and_no_answer_in_the_view(client: TestClient, store: session.SessionStore) -> None:
    """D01: the verdict is there from the first view; the turning point (and its last safe step) appears only once
    the student ticks the card on the break; after the probe's key the line names the invalid operation and why,
    with no value in it. No view states an answer or carries a hidden key."""
    session_id, auth, view = start_d01(client, store)
    sender = Sender(client, session_id, auth, view)
    assert sender.view["verdict"] == "not_yet" and sender.view["turning_point"] is None and sender.view["last_safe"] is None
    while "move" not in sender.view:
        card = next(node for node in sender.view["graph"]["nodes"] if node["ask"])
        sender.send("INTENT_CONFIRMED", card["ask"]["move_id"], {"node_id": card["id"], "intent_revision": card["intent"]["revision"]})
        if card["id"] != "n2":
            assert sender.view["turning_point"] is None and sender.view["last_safe"] is None  # neutral before the break
    assert sender.view["turning_point"] == "n2" and sender.view["last_safe"] == "n1"
    assert sender.view["verdict"] == "not_yet" and sender.view["feedback"] is None
    sender.send("CONFIDENCE_GIVEN", sender.view["move"]["id"], {"level": None})
    assert sender.view["move"]["type"] == "PROBE" and sender.view["feedback"] is None
    sender.send("OPTION_CHOSEN", sender.view["move"]["id"], {"option": "has_value"})  # the key: the rule is shown
    named = tutor.say(tutor.load_move_templates().named["QE_DIVIDE_BY_X"], "english", {"var": "x"})
    assert sender.view["feedback"] == named and "dividing both sides by x" in named
    for seen in sender.views:
        fields = json.dumps({key: seen.get(key) for key in VIEW_FIELDS}, ensure_ascii=False)
        assert "x = 0" not in fields and "x = 6" not in fields and "answer" not in fields
        assert seen.get("feedback") is None or not re.search(r"\d", seen["feedback"])
    assert_no_hidden_keys(sender.views)


# M7 fix-ups: an assisted candidate downgrades the outcome; a verified final value is a correct final answer.


def test_a_move_naming_a_candidate_marks_the_outcome_assisted() -> None:
    """Spec 11.2: a move whose option names a root the student has not written is an assisted candidate (the leak
    guard's own check), so a later repair counts as solved with help; a move naming no value leaves it independent."""
    question, lines = "Solve x² = 9.", [StudentLine("L1", "x² = 9"), StudentLine("L2", "x = 3")]
    thinking_map = graph.build_map(question, lines, verify_attempt(question, lines), "english")
    start = tutor.start(thinking_map, model_budget=10).tutor

    def offered(wording: str, options: tuple[str, ...]) -> tutor.TutorState:
        """The tutor state after offering a probe with this wording."""
        move = tutor.Move("m9-probe", MoveType.PROBE, Phase.PROBE, "test", True, tutor.InputKind.CHOICE, wording=wording,
                          facts=MappingProxyType({"var": "x"}), options=options)  # fmt: skip
        return tutor._offer(start, thinking_map, move).tutor  # noqa: SLF001

    def outcome(state: tutor.TutorState) -> rubric.Resolution:
        """The outcome if the student then repairs, explains (2) and passes the diagnostic twin unaided."""
        evidence = tutor.resolution_evidence(replace(state, original_solved=True))
        evidence = replace(evidence, explanation=2, twin=twins.TwinStatus.CORRECT, twin_diagnostic=True, twin_independent=True)
        return rubric.resolution_outcome(evidence)

    named = offered("probes.qe_factor_root_of", ("plus_3", "minus_3"))  # "x = −3": the root the student lost
    plain = offered("probes.qe_divide_nonzero", ("has_value", "no_value"))
    assert named.candidate_disclosed and not plain.candidate_disclosed
    assert outcome(named) is rubric.Resolution.SOLVED_WITH_HELP
    assert outcome(plain) is rubric.Resolution.SOLVED_INDEPENDENTLY


def test_a_right_probability_through_a_wrong_event_is_a_correct_answer_trap() -> None:
    """D13: the final value 1/2 is VERIFIED although the event {1, 3, 5} is wrong, so the route is the correct-answer
    trap, as for a right root set reached through a broken step; the corrected work routes as correct."""
    label = yaml.safe_load((CASES / "D13" / "label.yaml").read_text(encoding="utf-8"))
    question, lines = label["question"], [StudentLine(line["id"], line["text"]) for line in label["lines"]]

    def route(work: list[StudentLine]) -> AttemptRoute:
        """The attempt route for this work."""
        return tutor.attempt_route(graph.build_map(question, work, verify_attempt(question, work), "english"))

    assert route(lines) is AttemptRoute.CORRECT_ANSWER_TRAP
    assert route([lines[0], StudentLine("L2", "E = {2, 3, 5}"), *lines[2:]]) is AttemptRoute.CORRECT


# UI redesign B: a confirmed card that holds, a status for every typed line, a wrong replay line kept in the replay with
# one explanation and one hint (no locate move, no probe), and the card's tip and "Try these" questions.


def to_replay(sender: Sender) -> None:
    """D01: tick the asking cards, skip the confidence tap and give the probe's key, so the replay opens (as in B01)."""
    sender.confirm_cards()
    sender.send("CONFIDENCE_GIVEN", sender.view["move"]["id"], {"level": None})
    sender.send("OPTION_CHOSEN", sender.view["move"]["id"], {"option": "has_value"})
    assert sender.view["move"]["type"] == "REPLAY"


def typed_nodes(view: dict[str, Any]) -> list[tuple[str, str | None]]:
    """The replay branch's lines in the view, with their statuses."""
    return [(node["lines"][0]["text"], node["status"]) for node in view["graph"]["nodes"] if node["branch"] == "replay"]


def test_holds_only_after_the_student_confirms_a_card_whose_maths_holds(client: TestClient, store: session.SessionStore) -> None:
    """D01 through the routes: no card holds before it is confirmed; ticking the first card marks it as holding;
    ticking the broken card never does. A carried-forward card never holds either, even once confirmed."""
    session_id, auth, view = start_d01(client, store)
    sender = Sender(client, session_id, auth, view)
    assert not any(node["holds"] for node in view["graph"]["nodes"])
    for node_id in ("n1", "n2"):
        card = next(node for node in sender.view["graph"]["nodes"] if node["id"] == node_id)
        assert card["ask"] is not None and not card["holds"]  # still asking: not confirmed yet
        sender.send("INTENT_CONFIRMED", card["ask"]["move_id"], {"node_id": node_id, "intent_revision": card["intent"]["revision"]})
    holds = {node["id"]: node["holds"] for node in sender.view["graph"]["nodes"]}
    assert holds == {"n1": True, "a1": False, "n2": False} and sender.view["turning_point"] == "n2"

    page = typed_page(QUESTION, ["x² = 6x", "x = 6", "x − 6 = 0"])
    status = {line.line_id: line.global_status for line in page.attempt.lines}
    assert status["L2"] is GlobalStatus.FIRST_BREAK and status["L3"] is GlobalStatus.CARRIED_FORWARD
    confirmed = page
    for node_id, intent in page.intents.items():
        if intent.ask is not None:
            confirmed = graph.confirm_intent(confirmed, node_id, intent.revision, intent.ask.move_id)
    node_of = {line.id: node.id for node in page.nodes for line in node.lines}
    assert tutor.holding_cards(page) == frozenset()
    assert tutor.holding_cards(confirmed) == {node_of["L1"]}


def test_every_replay_line_shows_whether_it_holds(client: TestClient, store: session.SessionStore) -> None:
    """Each typed line gets a status as it is added: holds (verified) or does not hold. A line that repeats the rule
    is kept with the named step's explanation and no hint, and the help ladder follows, as before (B02 needs this)."""
    session_id, auth, view = start_d01(client, store)
    sender = Sender(client, session_id, auth, view)
    to_replay(sender)
    replay_id = sender.view["move"]["id"]
    sender.send("REPLAY_LINE_ADDED", replay_id, {"text": "x² − 6x = 0"})
    assert typed_nodes(sender.view) == [("x² − 6x = 0", "verified")] and sender.view["wrong_line"] is None
    sender.send("REPLAY_LINE_ADDED", replay_id, {"text": "x = 6"})
    assert typed_nodes(sender.view) == [("x² − 6x = 0", "verified"), ("x = 6", "does_not_hold")]
    named = tutor.say(tutor.load_move_templates().named["QE_DIVIDE_BY_X"], "english", {"var": "x"})
    assert sender.view["wrong_line"] == {"line_id": "T2", "text": "x = 6", "note": named, "hint": None, "visual": None}
    assert sender.view["move"]["type"] in ("RUN_YOUR_RULE", "REPRESENT", "STEP_DOWN", "WORKED_TWIN")
    assert any(entry.event is GripEvent.REPEATED_RULE for entry in tutor_state(store, session_id).learner.ledger)
    assert_no_hidden_keys(sender.views)


def test_a_new_error_in_the_replay_stays_in_the_replay(client: TestClient, store: session.SessionStore) -> None:
    """B13's fix on D01: a line with a new error keeps the student in the replay. The line is kept with one
    explanation (the named step, or the plain line) and one hint, the next line is asked for again, and no locate move
    or probe is offered. The events are recorded as before; nothing shown states an answer or names a candidate."""
    session_id, auth, view = start_d01(client, store)
    sender = Sender(client, session_id, auth, view)
    to_replay(sender)
    first = sender.view["move"]["id"]
    opened = len(sender.views) - 1
    sender.send("REPLAY_LINE_ADDED", first, {"text": "x(x − 6) = 0"})
    sender.send("REPLAY_LINE_ADDED", first, {"text": "x = 0 or x = −6"})
    templates = tutor.load_move_templates()
    move, wrong = sender.view["move"], sender.view["wrong_line"]
    assert move["type"] == "REPLAY" and move["id"] != first and sender.view["pending_move"]["id"] == move["id"]
    assert move["text"] == tutor.say(templates.replay_fix["again"].text, "english", {})
    assert typed_nodes(sender.view) == [("x(x − 6) = 0", "verified")]  # the safe line stays; the wrong one is the block's last
    state = tutor_state(store, session_id)
    brk = state.active_break
    assert brk is not None and brk.branch is Branch.REPLAY and brk.located is tutor.Location.REPLAY and brk.diagnosis is not None
    assert any(entry.event is GripEvent.WRONG_REPAIR for entry in state.learner.ledger)
    named = templates.named.get(brk.bug_id) if brk.bug_id is not None else None
    note = tutor.say(named if named is not None else templates.replay_fix["line"].text, "english", {"var": "x"})
    assert wrong["line_id"] == "T2" and wrong["text"] == "x = 0 or x = −6" and wrong["note"] == note and wrong["hint"]
    assert state.inline_hints and not [move for move in state.trace[-2:] if move in (MoveType.LOCATE_L1, MoveType.LOCATE_L2)]
    offered = [seen["move"]["type"] for seen in sender.views[opened:] if "move" in seen]
    assert set(offered) == {"REPLAY"}  # no locate move, no probe: straight back to the replay
    key = guards.answer_key(QUESTION)
    assert key is not None
    allowed = guards.allowed_from([QUESTION], (), key.variable)
    for text in (wrong["note"], wrong["hint"]):
        found = guards.check_text(text, key, allowed)
        assert guards.GuardKind.UNAUTHORIZED_DISCLOSURE not in found and guards.GuardKind.ASSISTED_CANDIDATE not in found

    # UI part B follow-up: the probe and the counterexample hint under the coral line go on the card, in order; "why"
    # stays with the original break (cancelling x), not the new error now open on the replay branch.
    assert [(record.kind, record.key) for record in state.help_log] == [("probe", "probe_key"), ("counterexample", "hint_counterexample")]
    card = tutor.card_view(state, store._records[session_id].state.thinking_map)  # noqa: SLF001
    assert card["summary"]["why"] == tutor.say(templates.named["QE_DIVIDE_BY_X"], "english", {"var": "x"})
    assert [step["kind"] for step in card["summary"]["help_steps"]] == ["probe", "counterexample"]

    sender.send("REPLAY_LINE_ADDED", move["id"], {"text": "x = 0 or x = 6"})
    assert sender.view["wrong_line"] is None and sender.view["replay_solved"] is True
    assert typed_nodes(sender.view) == [("x(x − 6) = 0", "verified"), ("x = 0 or x = 6", "verified")]
    assert sender.view["move"]["type"] == "EXPLAIN_WHY"
    assert_no_hidden_keys(sender.views)


def test_plain_explanation_and_hint_and_answer_free_tips(d01_start: tutor.Step) -> None:
    """Without a library rule the wrong line gets the plain explanation and the plain hint. One tip per library entry
    that can apply (the same entries as the named steps), and no tip states a value of the unknown, in either language."""
    templates = tutor.load_move_templates()
    state = replace(d01_start.tutor, wrong_line=tutor.WrongLine("T2", "x = 3", None, "replay_fix.hint"))
    view = tutor.wrong_line_view(state, "hinglish")
    assert view is not None and view.note == templates.replay_fix["line"].text.hinglish
    assert view.hint == templates.replay_fix["hint"].text.hinglish and view.visual is None
    library = {entry.id for entry in load_library().entries}
    assert set(templates.tips) == set(templates.named) and set(templates.tips) <= library
    for tip in templates.tips.values():
        for language in ("english", "hinglish"):
            assert guards.statements(tutor.say(tip, language, {"var": "x"}), "x") == ()  # type: ignore[arg-type]


# UI part B follow-up: "Why it doesn't work" and "What helped" on the card.


def test_skipped_or_rephrased_help_is_not_on_the_card(client: TestClient, store: session.SessionStore) -> None:
    """Only help the student went through goes on the card: a probe asked another way and a skipped move are left
    out; the next help move answered is recorded with its kind."""
    session_id, auth, view = start_d01(client, store)
    sender = Sender(client, session_id, auth, view)
    sender.confirm_cards()
    sender.send("CONFIDENCE_GIVEN", sender.view["move"]["id"], {"level": None})
    assert sender.view["move"]["type"] == "PROBE"
    sender.send("ANOTHER_WAY", sender.view["move"]["id"])
    move = sender.view["move"]
    if "skip" in move["actions"]:
        sender.send("SKIPPED", move["id"])
    assert tutor_state(store, session_id).help_log == ()
    move = sender.view["move"]
    assert MoveType(move["type"]) in tutor.HELP_KINDS  # the ladder still has help to give
    if move["input"] == "choice":
        option = next(item["id"] for item in move["options"] if item["id"] not in ("not_sure", "something_else"))
        sender.send("OPTION_CHOSEN", move["id"], {"option": option})
    else:
        sender.send("ACKNOWLEDGED", move["id"])
    assert [record.kind for record in tutor_state(store, session_id).help_log] == [tutor.HELP_KINDS[MoveType(move["type"])]]


def test_why_needs_a_reproduced_rule_and_no_line_states_a_value(d01_start: tutor.Step, d01_map: graph.ThinkingMap) -> None:
    """Why comes from the named-step wording only when a library rule reproduces the original break (and the tip with
    it); with no help yet, What helped is empty. No why, tip or help-step line states a value, in either language."""
    templates = tutor.load_move_templates()
    state = d01_start.tutor
    assert state.active_break is not None and state.active_break.bug_id == "QE_DIVIDE_BY_X"
    summary = tutor.card_view(state, d01_map)["summary"]
    assert summary["why"] == tutor.say(templates.named["QE_DIVIDE_BY_X"], "english", {"var": "x"}) and summary["help_steps"] == []
    unknown = replace(state, active_break=replace(state.active_break, bug_id=None))
    summary = tutor.card_view(unknown, d01_map)["summary"]
    assert summary["why"] is None and summary["avoid_tip"] is None
    keys = {"probe_key", "probe_other", "probe_own", "rule_key", "rule_other", "picture_key", "picture_other", "worked",
            "faded_key", "faded_other", "not_sure", "hint_counterexample", "hint_picture"}  # fmt: skip
    assert set(templates.help_steps) == keys and set(tutor.HELP_KINDS.values()) == {"probe", "counterexample", "picture", "worked", "faded"}
    for wording in (*templates.named.values(), *templates.help_steps.values()):
        for language in ("english", "hinglish"):
            assert guards.statements(tutor.say(wording, language, {"var": "x"}), "x") == ()  # type: ignore[arg-type]


# Pre-freeze fix (owner review): a fix is solved only when its last line states explicit values of the unknown that match
# the reference. After "x² = 6x", "x = √6 · x" loses a solution; "x = √(6x)" holds but is not an answer yet.


def assert_answer_free(*texts: str) -> None:
    """No text states an answer value or offers a candidate the student has not written (guards.py)."""
    key = guards.answer_key(QUESTION)
    assert key is not None
    allowed = guards.allowed_from([QUESTION], (), key.variable)
    for text in texts:
        found = guards.check_text(text, key, allowed)
        assert guards.GuardKind.UNAUTHORIZED_DISCLOSURE not in found and guards.GuardKind.ASSISTED_CANDIDATE not in found


def test_a_square_root_line_that_loses_a_solution_does_not_hold(client: TestClient, store: session.SessionStore) -> None:
    """"x = √6 · x" (and "x = √6x", the same reading) after "x² = 6x" loses 6: it does not hold, and the student stays in
    the replay with one explanation and one hint, then is asked for the line again. Nothing is solved."""
    session_id, auth, view = start_d01(client, store)
    sender = Sender(client, session_id, auth, view)
    to_replay(sender)
    replay_id = sender.view["move"]["id"]
    sender.send("REPLAY_LINE_ADDED", replay_id, {"text": "x² = 6x"})
    sender.send("REPLAY_LINE_ADDED", replay_id, {"text": "x = √6 · x"})
    templates = tutor.load_move_templates()
    move, wrong = sender.view["move"], sender.view["wrong_line"]
    assert move["type"] == "REPLAY" and move["text"] == tutor.say(templates.replay_fix["again"].text, "english", {})
    assert typed_nodes(sender.view) == [("x² = 6x", "verified")]  # the line that slipped is the block's last, in coral
    state = tutor_state(store, session_id)
    brk = state.active_break
    assert brk is not None and brk.branch is Branch.REPLAY
    named = templates.named.get(brk.bug_id) if brk.bug_id is not None else None
    note = tutor.say(named if named is not None else templates.replay_fix["line"].text, "english", {"var": "x"})
    assert wrong["text"] == "x = √6 · x" and wrong["note"] == note and wrong["hint"]
    assert sender.view["unfinished_line"] is None and sender.view["replay_solved"] is False and not state.original_solved
    assert_answer_free(wrong["note"], wrong["hint"])
    assert_no_hidden_keys(sender.views)


def test_a_true_line_with_the_unknown_on_both_sides_is_not_an_answer_yet(client: TestClient, store: session.SessionStore) -> None:
    """"x = √(6x)" after "x² = 6x" holds but is not an answer: the replay stays open with a note, one hint toward a
    route that keeps every solution and a request for the next line; nothing is scored or solved. Explicit values that
    match the reference then solve it, and only then is the work kept as the repaired answer."""
    session_id, auth, view = start_d01(client, store)
    sender = Sender(client, session_id, auth, view)
    to_replay(sender)
    replay_id = sender.view["move"]["id"]
    sender.send("REPLAY_LINE_ADDED", replay_id, {"text": "x² = 6x"})
    sender.send("REPLAY_LINE_ADDED", replay_id, {"text": "x = √(6x)"})
    templates = tutor.load_move_templates()
    view = sender.view
    assert typed_nodes(view) == [("x² = 6x", "verified"), ("x = √(6x)", "verified")]
    assert view["wrong_line"] is None and view["replay_solved"] is False
    assert view["move"]["type"] == "REPLAY" and view["move"]["id"] == replay_id
    assert view["move"]["text"] == tutor.say(templates.replay_fix["next"].text, "english", {})
    note = tutor.say(templates.replay_fix["unfinished"].text, "english", {"var": "x"})
    hint = tutor.say(templates.replay_fix["unfinished_hint"].text, "english", {"var": "x"})
    assert view["unfinished_line"] == {"line_id": "T2", "text": "x = √(6x)", "note": note, "hint": hint, "visual": None}
    state = tutor_state(store, session_id)
    assert not state.original_solved and state.solved_lines == () and state.inline_hints[-1:] == ("unfinished",)
    assert not any(entry.event in (GripEvent.WRONG_REPAIR, GripEvent.INDEPENDENT_REPAIR) for entry in state.learner.ledger)
    assert_answer_free(view["unfinished_line"]["note"], view["unfinished_line"]["hint"], view["move"]["text"])
    for wording in (templates.replay_fix["unfinished"], templates.replay_fix["unfinished_hint"], templates.replay_fix["next"]):
        assert guards.statements(tutor.say(wording.text, "hinglish", {"var": "x"}), "x") == ()

    sender.send("REPLAY_LINE_ADDED", replay_id, {"text": "x(x − 6) = 0"})
    assert sender.view["unfinished_line"] is None and sender.view["replay_solved"] is False
    sender.send("REPLAY_LINE_ADDED", replay_id, {"text": "x = 0 or x = 6"})
    assert sender.view["replay_solved"] is True and sender.view["move"]["type"] == "EXPLAIN_WHY"
    assert tutor_state(store, session_id).solved_lines == ("x² = 6x", "x = √(6x)", "x(x − 6) = 0", "x = 0 or x = 6")
    assert_no_hidden_keys(sender.views)
