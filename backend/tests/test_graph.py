"""Tests for the Thinking Map: building it from the D01 and D02 labels, the intent events (tick, not quite, unsure,
revision confirmed and rejected, two failed attempts), dependent-only invalidation, replay line checking, and a
student projection with no hidden fields.

Pipeline part: graph tests. Talks to app.graph, app.verify (the real verifier; SymPy work runs in the bounded worker
process) and the text-only labels in eval/cases/*/label.yaml. No model calls, no network.
Maps are immutable, so the module-level D01 and D02 maps are shared safely between tests.
"""

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from app import graph
from app.graph import ALL_REPLIES, EdgeKind, GraphError, IntentState, MapNode, NodeKind, Operation, ThinkingMap
from app.reference import Relation
from app.schemas import Branch, IntentStatus, Language, LineMark, MoveType, NodeStatus, Reply
from app.verify import LineStatus, LocalStatus, StudentLine, verify_attempt

CASES = Path(__file__).resolve().parents[2] / "eval" / "cases"

# Every key the graph projection may contain. Anything else (a relation, a verdict, an answer key) fails the test.
GRAPH_VIEW_KEYS = {
    "revision", "nodes", "id", "branch", "title", "lines", "text", "mark", "source_ids", "depends_on",
    "intent", "status", "proposal", "ask", "move_id", "type", "actions",
    "holds",  # UI redesign B: always False here; session.py sets it once tutoring has started
}  # fmt: skip
# Words from the verifier's private results that must never reach the browser.
HIDDEN_WORDS = (
    "FIRST_BREAK", "CARRIED_FORWARD", "OFF_ROUTE", "EQUIVALENT", "LOST", "INVALID", "VALUE_WRONG", "INCOMPLETE",
    "CORRECT", "x != 0", "relation", "local_status", "global_status", "condition", "provenance", "checkpoint",
    "reference", "answer", "hypothes", "grip", "learner", "attempt_route", "active_break",
)  # fmt: skip


def load_case(case: str) -> tuple[str, list[StudentLine]]:
    """The question and confirmed lines of an eval label."""
    label = yaml.safe_load((CASES / case / "label.yaml").read_text(encoding="utf-8"))
    lines = [
        StudentLine(line["id"], line["text"], LineStatus(line["status"]), tuple(line.get("depends_on", ())))
        for line in label["lines"]
    ]
    return label["question"], lines


def build(case: str, language: Language = "english") -> ThinkingMap:
    """Verify a label's lines and build its map."""
    question, lines = load_case(case)
    return graph.build_map(question, lines, verify_attempt(question, lines), language)


@pytest.fixture(scope="module")
def d01() -> ThinkingMap:
    """x² = 6x → x = 6, with a crossed-out line and a margin note (the shared demo page)."""
    return build("D01")


@pytest.fixture(scope="module")
def d02() -> ThinkingMap:
    """The quadratic formula with a sign error at L3; L4 and L5 are carried forward."""
    return build("D02")


def node(thinking_map: ThinkingMap, node_id: str) -> MapNode:
    """One original node by id."""
    return next(candidate for candidate in thinking_map.nodes if candidate.id == node_id)


def intent(thinking_map: ThinkingMap, node_id: str) -> IntentState:
    """One node's interpretation."""
    return thinking_map.intents[node_id]


def answer(thinking_map: ThinkingMap, node_id: str, event: Any, *extra: str) -> ThinkingMap:
    """Apply an intent event to the card's open question, at the version the student sees."""
    state = intent(thinking_map, node_id)
    assert state.ask is not None
    return event(thinking_map, node_id, state.revision, state.ask.move_id, *extra)


def keys_of(value: object) -> set[str]:
    """Every dictionary key anywhere inside a JSON-like value."""
    if isinstance(value, dict):
        return set(value) | {key for item in value.values() for key in keys_of(item)}
    if isinstance(value, list):
        return {key for item in value for key in keys_of(item)}
    return set()


# Building.


def test_d01_cards_come_from_written_lines_only(d01: ThinkingMap) -> None:
    """Crossed-out work is an abandoned branch; the margin note joins the step it sits beside; nothing is invented."""
    assert [(n.id, n.branch, n.kind) for n in d01.nodes] == [
        ("n1", Branch.ORIGINAL, NodeKind.SETUP),
        ("a1", Branch.ABANDONED, NodeKind.ABANDONED),
        ("n2", Branch.ORIGINAL, NodeKind.FINAL),
    ]
    n1, a1, n2 = d01.nodes
    assert [(line.id, line.mark) for line in n1.lines] == [("L1", LineMark.MAIN)]
    assert [(line.id, line.mark) for line in a1.lines] == [("L2", LineMark.CROSSED_OUT)] and a1.depends_on == ("n1",)
    # One card may hold several written lines: the note "÷x both sides" and the step "x = 6" it describes.
    assert [(line.id, line.mark) for line in n2.lines] == [("M1", LineMark.MARGIN), ("L3", LineMark.MAIN)]
    assert n2.depends_on == ("n1",)
    assert sorted(line.text for n in d01.nodes for line in n.lines) == sorted(line.text for line in d01.lines)
    assert (n1.operation, n1.title) == (Operation.RESTATE, "Understand the question")
    assert (n2.operation, n2.title) == (Operation.DIVIDE, "Divide both sides")
    assert intent(d01, "n1").text == "I want every value that works."
    assert intent(d01, "n2").text == "I divided both sides by x to simplify."
    assert "a1" not in d01.intents  # crossed-out work is evidence, not a card to confirm


def test_d01_edges_keep_the_verifiers_checks(d01: ThinkingMap) -> None:
    """Each written line has one typed edge carrying its check; the first break is the edge into the divide step."""
    edges = {edge.line_id: edge for edge in d01.edges}
    assert {line_id: edge.kind for line_id, edge in edges.items()} == {
        "L1": EdgeKind.STEP,
        "L2": EdgeKind.ABANDONED,
        "M1": EdgeKind.MARGIN,
        "L3": EdgeKind.STEP,
    }
    assert edges["L3"].id == d01.attempt.first_break == "L1->L3"
    assert edges["L3"].check is d01.attempt.line("L3") and edges["L3"].node_id == "n2"


def test_d02_has_one_card_per_written_step(d02: ThinkingMap) -> None:
    """Five written steps, each with wording for its operation, a chain of dependencies and an open question."""
    assert [n.operation for n in d02.nodes] == [
        Operation.COEFFICIENTS,
        Operation.DISCRIMINANT,
        Operation.FORMULA,
        Operation.WORK_OUT,
        Operation.RESULT,
    ]
    assert [n.depends_on for n in d02.nodes] == [(), ("n1",), ("n2",), ("n3",), ("n4",)]
    assert [n.kind for n in d02.nodes] == [NodeKind.SETUP, *[NodeKind.OPERATION] * 3, NodeKind.FINAL]
    for node_id, state in d02.intents.items():
        assert state.status is IntentStatus.PENDING and state.ask is not None
        assert (state.ask.move_id, state.ask.type, state.ask.replies) == (f"{node_id}-intent-1", MoveType.CONFIRM_INTENT, ALL_REPLIES)


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("D07", [(["L1"], Operation.RESTATE), (["L2"], Operation.STEP), (["L3"], Operation.STEP),
                 (["L4"], Operation.FACTORISE), (["L5"], Operation.RESULT)]),
        ("D10", [(["L1"], Operation.GIVEN_VALUES), (["L2"], Operation.NTH_TERM), (["L3", "L4"], Operation.WORK_OUT)]),
        ("D13", [(["L1"], Operation.OUTCOMES), (["L2"], Operation.OUTCOMES), (["L3", "L4"], Operation.PROBABILITY)]),
    ],
)  # fmt: skip
def test_wording_follows_the_written_shape(case: str, expected: list[tuple[list[str], Operation]]) -> None:
    """Splitting the middle term reads as a plain step, not as the question again; a line starting with "=" joins
    the line it continues; AP and probability steps get their own wording."""
    thinking_map = build(case)
    assert [([line.id for line in n.lines], n.operation) for n in thinking_map.nodes] == expected


def test_hinglish_wording() -> None:
    """A Hinglish session gets Hinglish titles and interpretations from the same templates."""
    thinking_map = build("D01", "hinglish")
    assert node(thinking_map, "n1").title == "Sawaal samajhna"
    assert intent(thinking_map, "n2").text == "Maine simplify karne ke liye dono taraf x se divide kiya."


def test_bare_question_gets_the_same_cards_as_solve() -> None:
    """A question typed without "Solve": a first line copying it is "Understand the question", never "Next step ...
    from the line before" (there is no line before), and the last line still reads as the result."""
    lines = [
        StudentLine("L1", "x² = 6x", LineStatus.ACTIVE, ()),
        StudentLine("L2", "x² − 6x = 0", LineStatus.CROSSED_OUT, ("L1",)),
        StudentLine("M1", "÷x both sides", LineStatus.MARGIN, ("L1",)),
        StudentLine("L3", "x = 6", LineStatus.ACTIVE, ("L1", "M1")),
    ]
    for question in ("Solve x² = 6x", "x² = 6x"):
        thinking_map = graph.build_map(question, lines, verify_attempt(question, lines), "hinglish")
        assert [(n.id, n.operation) for n in thinking_map.nodes] == [
            ("n1", Operation.RESTATE), ("a1", None), ("n2", Operation.RESULT),
        ]  # fmt: skip
        assert node(thinking_map, "n1").title == "Sawaal samajhna"
        assert intent(thinking_map, "n1").text == "Mujhe har woh value chahiye jo sahi baithe."


def test_templates_cover_every_operation() -> None:
    """Every operation has a title in both languages, and an interpretation unless it is a margin note."""
    templates = graph.load_templates()
    assert set(templates.operations) == set(Operation)
    for operation, wording in templates.operations.items():
        assert (wording.intent is None) == (operation is Operation.MARGIN)


def test_size_is_bounded(d01: ThinkingMap, monkeypatch: pytest.MonkeyPatch) -> None:
    """At most 30 written lines, and at most MAX_REPLAY_LINES typed ones."""
    too_many = [StudentLine(f"L{number}", "x = 1") for number in range(1, 32)]
    with pytest.raises(GraphError):
        graph.build_map("Solve x = 1.", too_many, d01.attempt, "english")
    monkeypatch.setattr(graph, "MAX_REPLAY_LINES", 1)
    one_line = graph.add_replay_line(graph.start_replay(d01), "x(x − 6) = 0")
    with pytest.raises(GraphError):
        graph.add_replay_line(one_line, "x = 0 or 6")


# Intent events.


def test_tick_confirms_only_the_intent(d01: ThinkingMap) -> None:
    """"That's my thinking" confirms the interpretation; the maths, the other cards and the old map are untouched."""
    after = answer(d01, "n2", graph.confirm_intent)
    state = intent(after, "n2")
    assert state.status is IntentStatus.CONFIRMED and state.ask is None and state.revision == 2
    assert state.text == intent(d01, "n2").text
    assert [version.event for version in state.history] == ["BUILT", "INTENT_CONFIRMED"]
    assert after.edges == d01.edges and after.attempt is d01.attempt and after.nodes == d01.nodes
    assert after.revision == d01.revision and intent(after, "n1") == intent(d01, "n1")
    assert intent(d01, "n2").status is IntentStatus.PENDING


def test_unsure_records_only_uncertainty(d01: ThinkingMap) -> None:
    """"I don't remember" is recorded as unsure; no status or verdict appears."""
    after = answer(d01, "n2", graph.mark_unsure)
    assert intent(after, "n2").status is IntentStatus.UNSURE and intent(after, "n2").ask is None
    assert graph.revealed_statuses(after) == {} and after.edges == d01.edges


def test_not_quite_echoes_the_students_own_words(d01: ThinkingMap) -> None:
    """The student's words come back as a revised interpretation to confirm; nothing counts until then (D22)."""
    after = answer(d01, "n2", graph.correct_intent, "  I cancelled   x from both sides ")
    state = intent(after, "n2")
    assert state.proposal == "I cancelled x from both sides"
    assert state.text == intent(d01, "n2").text and state.status is IntentStatus.PENDING
    assert state.ask is not None and state.ask.type is MoveType.CONFIRM_REVISION
    assert (state.ask.move_id, state.ask.replies) == ("n2-revision-2", (Reply.CONFIRM, Reply.NOT_QUITE))
    assert after.lines == d01.lines and after.nodes == d01.nodes  # the notebook is never rewritten


def test_confirmed_revision_keeps_maths_and_reopens_only_downstream(d02: ThinkingMap) -> None:
    """Only the interpretation changes, so verification is kept; an unsure card after it is asked again, an unsure
    card before it stays as it was."""
    thinking_map = answer(d02, "n1", graph.mark_unsure)
    thinking_map = answer(thinking_map, "n4", graph.mark_unsure)
    thinking_map = answer(thinking_map, "n3", graph.correct_intent, "I used the formula with b as 7")
    thinking_map = answer(thinking_map, "n3", graph.confirm_revision)
    revised = intent(thinking_map, "n3")
    assert (revised.text, revised.status, revised.proposal, revised.ask) == (
        "I used the formula with b as 7",
        IntentStatus.CONFIRMED,
        None,
        None,
    )
    assert thinking_map.edges == d02.edges and thinking_map.attempt is d02.attempt
    assert thinking_map.revision == d02.revision + 1
    reopened = intent(thinking_map, "n4")
    assert reopened.status is IntentStatus.PENDING and reopened.history[-1].event == "REOPENED"
    assert reopened.ask is not None and reopened.ask.move_id == f"n4-intent-{reopened.revision}"
    assert intent(thinking_map, "n1").status is IntentStatus.UNSURE
    assert intent(thinking_map, "n5") == intent(d02, "n5")


def test_rejected_revision_asks_again(d01: ThinkingMap) -> None:
    """After one rejected revision the card is back to its first reading and all three replies."""
    thinking_map = answer(d01, "n2", graph.correct_intent, "I cancelled x")
    thinking_map = answer(thinking_map, "n2", graph.reject_revision)
    state = intent(thinking_map, "n2")
    assert (state.status, state.proposal, state.text, state.failed_attempts) == (
        IntentStatus.PENDING,
        None,
        intent(d01, "n2").text,
        1,
    )
    assert state.ask is not None and state.ask.type is MoveType.CONFIRM_INTENT and state.ask.replies == ALL_REPLIES


def test_two_failed_attempts_leave_the_card_open(d01: ThinkingMap) -> None:
    """After the second rejected revision the card shows the open label and asks nothing more (spec 4.5)."""
    thinking_map = d01
    for words in ("I cancelled x", "I made it simpler"):
        thinking_map = answer(thinking_map, "n2", graph.correct_intent, words)
        thinking_map = answer(thinking_map, "n2", graph.reject_revision)
    state = intent(thinking_map, "n2")
    assert (state.status, state.ask, state.failed_attempts) == (IntentStatus.OPEN, None, 2)
    assert state.text == "Still open. We'll look at what this step does."
    with pytest.raises(GraphError):
        graph.confirm_intent(thinking_map, "n2", state.revision, f"n2-intent-{state.revision}")


def test_events_must_answer_the_open_question(d01: ThinkingMap) -> None:
    """A stale version, another card's move, the wrong question, a card with no interpretation or a bad text is refused."""
    state = intent(d01, "n2")
    assert state.ask is not None
    move_id = state.ask.move_id
    with pytest.raises(GraphError):
        graph.confirm_intent(d01, "n2", state.revision + 1, move_id)
    with pytest.raises(GraphError):
        graph.confirm_intent(d01, "n2", state.revision, "n1-intent-1")
    with pytest.raises(GraphError):
        graph.confirm_revision(d01, "n2", state.revision, move_id)
    with pytest.raises(GraphError):
        graph.confirm_intent(d01, "a1", 1, "a1-intent-1")
    for text in ("   ", "x" * 301):
        with pytest.raises(GraphError):
            graph.correct_intent(d01, "n2", state.revision, move_id, text)


# Replay.


def test_replay_invalidates_only_dependent_steps(d02: ThinkingMap) -> None:
    """The break and the steps built on it are marked; the safe steps and the original map are unchanged."""
    thinking_map = graph.start_replay(d02)
    replay = thinking_map.replay
    assert replay is not None
    assert (replay.from_node, replay.turning_point, replay.dependent_nodes) == ("n2", "n3", {"n4", "n5"})
    assert replay.invalidated_edges == {d02.attempt.line(line_id).edge_id for line_id in ("L3", "L4", "L5")}
    assert graph.revealed_statuses(thinking_map) == {
        "n2": NodeStatus.LAST_SAFE,
        "n3": NodeStatus.TURNING_POINT,
        "n4": NodeStatus.BASED_ON_EARLIER,
        "n5": NodeStatus.BASED_ON_EARLIER,
    }
    assert (thinking_map.nodes, thinking_map.edges, thinking_map.intents) == (d02.nodes, d02.edges, d02.intents)


def test_replay_leaves_crossed_out_and_margin_work_alone(d01: ThinkingMap) -> None:
    """Only the edge into the divide step is invalidated, not the crossed-out line or the margin note."""
    thinking_map = graph.start_replay(d01)
    replay = thinking_map.replay
    assert replay is not None
    assert (replay.from_node, replay.turning_point, replay.dependent_nodes) == ("n1", "n2", frozenset())
    assert replay.invalidated_edges == {"L1->L3"}
    assert graph.revealed_statuses(thinking_map) == {"n1": NodeStatus.LAST_SAFE, "n2": NodeStatus.TURNING_POINT}


def test_replay_lines_are_checked_against_the_safe_context(d01: ThinkingMap) -> None:
    """Each typed line is verified after the last safe step; the original map keeps its own lines and answer."""
    thinking_map = graph.add_replay_line(graph.start_replay(d01), "x(x − 6) = 0")
    thinking_map = graph.add_replay_line(thinking_map, "x = 0 or 6")
    replay = thinking_map.replay
    assert replay is not None and replay.result is not None
    assert [edge.id for edge in replay.edges] == ["L1->T1", "T1->T2"]
    assert [n.depends_on for n in replay.nodes] == [("n1",), ("r1",)]
    statuses = graph.revealed_statuses(thinking_map)
    assert (statuses["r1"], statuses["r2"]) == (NodeStatus.VERIFIED, NodeStatus.VERIFIED)
    assert replay.result.final.status is Relation.CORRECT  # server-side only
    assert (thinking_map.nodes, thinking_map.edges, thinking_map.lines) == (d01.nodes, d01.edges, d01.lines)
    assert thinking_map.attempt is d01.attempt


def test_replay_does_not_reveal_a_new_mistake(d01: ThinkingMap) -> None:
    """A typed line that breaks is found and kept server-side but shows no status; words cannot be checked."""
    thinking_map = graph.start_replay(d01)
    for text in ("x(x − 6) = 0", "x = 6", "so the answer is six"):
        thinking_map = graph.add_replay_line(thinking_map, text)
    replay = thinking_map.replay
    assert replay is not None
    assert {edge.line_id: edge.check.local_status for edge in replay.edges}["T2"] is LocalStatus.INVALID
    statuses = graph.revealed_statuses(thinking_map)
    assert "r2" not in statuses and statuses["r3"] is NodeStatus.NOT_CHECKED


# Projection.


def test_projection_has_no_hidden_fields(d01: ThinkingMap) -> None:
    """Before and during replay the view holds only student fields and the student's own lines; no verdict, check,
    condition or answer, and no status at all before discovery."""
    typed = "x(x − 6) = 0"
    replaying = graph.add_replay_line(graph.start_replay(d01), typed)
    written = {line.text for line in d01.lines} | {typed}
    for thinking_map in (d01, replaying):
        data = graph.project_graph(thinking_map).model_dump(mode="json")
        assert keys_of(data) <= GRAPH_VIEW_KEYS
        text = json.dumps(data, ensure_ascii=False)
        assert not [word for word in HIDDEN_WORDS if word in text]
        assert {line["text"] for n in data["nodes"] for line in n["lines"]} <= written
    assert all(n["status"] is None for n in graph.project_graph(d01).model_dump()["nodes"])
