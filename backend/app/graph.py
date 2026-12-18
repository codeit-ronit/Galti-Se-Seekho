"""Thinking Map: builds the map of a student's steps from the confirmed lines and the verifier's result, applies the
versioned intent events, replays from the last safe checkpoint, and projects the map into the student's view.

Pipeline part: graph. Used by session.py (the reducer calls the event functions; the view calls project_graph).
Talks to: verify.py (verify_attempt checks typed replay lines; identity_relation recognises "divide both sides"),
parser.py (the safe parser, to read the shape of a line), reference.py (the question's equation), schemas.py (the
student projection and the size limits), backend/data/templates.yaml (card wording by operation type, D22), and,
for photo sessions (M5), llm.py with backend/app/prompts/intent.md (model-written card wording; templates and the
student's own words remain the fallback).

Rules kept here (IMPLEMENTATION.md 4.4 to 4.7, 6.6 and 7.4):
- Nodes come from written lines only. A node may hold several lines (a margin note joins the step it sits beside;
  a line starting with "=" joins the line it continues), but no unwritten step is shown: naming one needs the
  model (M5), so this builder makes no inferred nodes. Crossed-out work is an abandoned branch kept as evidence.
- Active dependencies are acyclic, and the map is bounded (MAX_LINES written lines, MAX_REPLAY_LINES typed ones).
- Everything is immutable: each event function returns a new map and leaves the old one as it was, so the session
  commits atomically, and neither the notebook nor the original map is ever rewritten.
- An interpretation is a proposal until the student confirms it. When only an interpretation changes, the maths
  verification is kept. After two failed interpretation attempts the card is left open.
- Card wording is picked from the shape of the written line, never from its verdict, so it cannot hint at a mistake.
  Model wording (M5) sees the lines and their shape, never a verdict, and passes a guard (first person, no judgement,
  only numbers from the evidence, cited line ids) or the template stays.
- Verdicts stay server-side. Statuses appear in the projection only once a replay has started; starting one is the
  policy's decision (M4). The one exception: a line the student could not read shows "not checked" from the start.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Any

import yaml
from pydantic import BaseModel, ConfigDict, Field
from sympy import Add, Basic, Expr, FiniteSet, Integer, Mul, Pow, Symbol

from app.llm import LLMError, LLMProvider
from app.parser import PROBABILITY, Statement, UnsupportedSyntax, parse_statement
from app.reference import QuestionKind, QuestionModel, Relation, parse_question
from app.schemas import (
    MAX_INTENT_TEXT,
    MAX_LINE_TEXT,
    MAX_LINES,
    MAX_REPLAY_LINES,
    Branch,
    CardAskView,
    GraphView,
    IntentStatus,
    IntentView,
    Language,
    LineMark,
    LineView,
    MoveType,
    NodeStatus,
    NodeView,
    Reply,
)
from app.verify import (
    AttemptResult,
    GlobalStatus,
    LineResult,
    LineStatus,
    LocalStatus,
    StudentLine,
    identity_relation,
    verify_attempt,
)

TEMPLATES_PATH = Path(__file__).resolve().parents[1] / "data" / "templates.yaml"
QUESTION = "Q"  # the verifier's name for the question when it is a line's input
MAX_FAILED_INTERPRETATIONS = 2  # spec 4.5: "After two failed interpretation attempts, use open/unknown label"
ALL_REPLIES = (Reply.CONFIRM, Reply.NOT_QUITE, Reply.UNSURE)  # "I don't remember" on every card (D19)
REVISION_REPLIES = (Reply.CONFIRM, Reply.NOT_QUITE)
_LINE_ID = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,9}$")
_REPLAY_ID = re.compile(r"^T\d+$")  # T1, T2, ...: kept for lines typed in a replay
_AP_TERM = re.compile(r"^[atT]_(\d+|n)$")  # a_10, t_n: a term of an AP, as the parser names it
_MARKS = {LineStatus.ACTIVE: LineMark.MAIN, LineStatus.CROSSED_OUT: LineMark.CROSSED_OUT, LineStatus.MARGIN: LineMark.MARGIN}


class GraphError(ValueError):
    """An input or event the map cannot accept: a stale or closed card, a bad dependency or a broken bound.

    Messages never quote the student's writing.
    """


class Operation(StrEnum):
    """What a step does, read from the shape of the written line; it picks the card's wording (D22)."""

    RESTATE = "restate"  # the question's equation copied out
    COEFFICIENTS = "coefficients"  # a, b and c named for an equation
    GIVEN_VALUES = "given_values"  # other named values, such as an AP's a and d
    OUTCOMES = "outcomes"  # sets of outcomes, such as S = {1, 2, ..., 6}
    DISCRIMINANT = "discriminant"  # D = ...
    FORMULA = "formula"  # x = (... ± ...)/..., once a, b, c or D are named
    SQUARE_ROOT = "square_root"  # x = ±... or x = √... without the formula
    NTH_TERM = "nth_term"  # a_n = ... or a_10 = ...
    PROBABILITY = "probability"  # P(E) = ...
    DIVIDE = "divide"  # both sides divided by the same letter or whole number
    FACTORISE = "factorise"  # a product of brackets = 0
    MOVE_TERMS = "move_terms"  # ... = 0 from an equation with no zero side
    WORK_OUT = "work_out"  # values of the unknown, before the last line
    RESULT = "result"  # the last line of the working
    STEP = "step"  # anything else
    MARGIN = "margin"  # a margin note with a card of its own


_SETUP = frozenset({Operation.RESTATE, Operation.COEFFICIENTS, Operation.GIVEN_VALUES, Operation.OUTCOMES})


class NodeKind(StrEnum):
    """The role of a node (spec 4.4: setup, an operation, a final interpretation, a margin dependency)."""

    SETUP = "setup"
    OPERATION = "operation"
    FINAL = "final"  # holds the last line of the active working
    MARGIN = "margin"
    ABANDONED = "abandoned"
    REPLAY = "replay"


class EdgeKind(StrEnum):
    """How a written line is linked to what it was built from."""

    STEP = "step"  # active working
    MARGIN = "margin"  # a margin note
    ABANDONED = "abandoned"  # crossed-out work
    REPLAY = "replay"  # a line typed when trying again


_EDGE_KINDS = {LineStatus.ACTIVE: EdgeKind.STEP, LineStatus.MARGIN: EdgeKind.MARGIN, LineStatus.CROSSED_OUT: EdgeKind.ABANDONED}


# Card wording (backend/data/templates.yaml).


class _Wording(BaseModel):
    """One piece of wording in both languages."""

    model_config = ConfigDict(extra="forbid")

    english: str = Field(min_length=1)
    hinglish: str = Field(min_length=1)


class _OperationWording(BaseModel):
    """A step title and a tentative first-person interpretation (none for a margin note)."""

    model_config = ConfigDict(extra="forbid")

    title: _Wording
    intent: _Wording | None


class _Labels(BaseModel):
    """Fixed wording that is not tied to an operation."""

    model_config = ConfigDict(extra="forbid")

    open_intent: _Wording


class Templates(BaseModel):
    """The validated templates file."""

    model_config = ConfigDict(extra="forbid")

    operations: dict[Operation, _OperationWording]
    labels: _Labels
    moves: dict[str, Any] = {}  # M4 tutoring wording; graph ignores it, tutor.py validates it


@lru_cache(maxsize=1)
def load_templates(path: Path = TEMPLATES_PATH) -> Templates:
    """Read and validate templates.yaml once; every operation must have wording."""
    with path.open(encoding="utf-8") as handle:
        templates = Templates.model_validate(yaml.safe_load(handle))  # safe_load: the file is data, never code
    missing = sorted(set(Operation) - set(templates.operations))
    if missing:
        raise ValueError("templates.yaml has no wording for: " + ", ".join(missing))
    return templates


def _say(wording: _Wording, language: Language, factor: str = "") -> str:
    """The wording in the session's language with {factor} filled in (a plain replacement, never str.format)."""
    text: str = getattr(wording, language)
    return text.replace("{factor}", factor)


# The map's data. Every type is frozen: a change makes a new value.


@dataclass(frozen=True)
class WrittenLine:
    """One line exactly as the student wrote or typed it, and how it appears on the page."""

    id: str
    text: str
    mark: LineMark


@dataclass(frozen=True)
class MapNode:
    """One card: the written lines it holds, the step it shows and the nodes it depends on."""

    id: str
    kind: NodeKind
    branch: Branch
    operation: Operation | None  # None for crossed-out work and typed lines
    title: str | None
    lines: tuple[WrittenLine, ...]
    depends_on: tuple[str, ...]  # node ids


@dataclass(frozen=True)
class MapEdge:
    """The check of one written line against its inputs, kept server-side (spec 7.4: statuses live on edges)."""

    id: str  # the verifier's edge id, e.g. "L1->L3"
    kind: EdgeKind
    line_id: str
    inputs: tuple[str, ...]  # the lines (or "Q") the line was built from
    node_id: str  # the node that holds the line
    check: LineResult  # relation, local and global status, conditions, provenance


@dataclass(frozen=True)
class CardQuestion:
    """The question a card asks now: one move id, its type and the replies it accepts."""

    move_id: str
    type: MoveType  # CONFIRM_INTENT or CONFIRM_REVISION
    replies: tuple[Reply, ...]


@dataclass(frozen=True)
class IntentVersion:
    """One entry in an interpretation's history, which only ever grows."""

    revision: int
    text: str
    status: IntentStatus
    proposal: str | None
    event: str  # what produced it: BUILT, MODEL_WORDED, an event type, or REOPENED
    student_words: str | None = None  # after "Not quite" with a model rewording: what the student actually wrote


@dataclass(frozen=True)
class IntentState:
    """A node's interpretation now, the question its card asks, and every earlier version."""

    text: str
    status: IntentStatus
    proposal: str | None  # revised wording waiting for the student to confirm it
    revision: int
    failed_attempts: int  # revised interpretations the student rejected
    ask: CardQuestion | None
    history: tuple[IntentVersion, ...]


@dataclass(frozen=True)
class Replay:
    """Trying again from the last safe checkpoint: a new branch, checked line by line; the original map is unchanged."""

    checkpoint: str  # the verifier's checkpoint: "Q", a line id, or merged ids such as "L1+M1"
    anchors: tuple[str, ...]  # the checkpoint's line ids (empty when it is the question)
    from_node: str | None  # the node the branch follows; None means the question itself
    turning_point: str | None  # the node holding the first break, if there is one
    invalidated_edges: frozenset[str]  # the break's edge and every edge built on it, and nothing else
    dependent_nodes: frozenset[str]  # original nodes built on the break, shown as based on the earlier result
    safe_lines: tuple[StudentLine, ...]  # the verified route up to the checkpoint, with explicit dependencies
    lines: tuple[StudentLine, ...]  # typed lines T1, T2, ...
    nodes: tuple[MapNode, ...]
    edges: tuple[MapEdge, ...]
    result: AttemptResult | None  # the verifier's result for the safe route plus the typed lines (server-only)


@dataclass(frozen=True)
class ThinkingMap:
    """The whole map: the confirmed notebook, its verification, the original nodes and edges, and what has changed."""

    question: str
    language: Language
    lines: tuple[StudentLine, ...]  # the confirmed notebook, never rewritten
    attempt: AttemptResult  # verification of the original attempt (server-only)
    nodes: tuple[MapNode, ...]  # the original map, immutable for comparison
    edges: tuple[MapEdge, ...]
    intents: Mapping[str, IntentState]  # read-only; an event makes a new mapping
    revision: int = 1
    replay: Replay | None = None
    unreadable: frozenset[str] = frozenset()  # lines the student could not read: never checked (M5)


# Building the original map.


def build_map(question: str, lines: Sequence[StudentLine], attempt: AttemptResult, language: Language) -> ThinkingMap:
    """Build the original map from the confirmed lines and the verifier's result for exactly those lines."""
    notebook = tuple(lines)
    if not 1 <= len(notebook) <= MAX_LINES:
        raise GraphError(f"an attempt has 1 to {MAX_LINES} lines")
    if [result.line_id for result in attempt.lines] != [line.id for line in notebook]:
        raise GraphError("the verifier's result is for different lines")
    inputs = written_inputs(notebook)
    groups = _group(notebook, inputs)
    node_ids = _node_ids(groups)
    node_of = {line.id: node_id for group, node_id in zip(groups, node_ids, strict=True) for line in group}
    last_active = next((line.id for line in reversed(notebook) if line.status is LineStatus.ACTIVE), None)
    question_model = _wording_question(parse_question(question))
    templates = load_templates()
    texts = {line.id: line.text for line in notebook}

    nodes: list[MapNode] = []
    intents: dict[str, IntentState] = {}
    before: list[Operation] = []  # operations of the working's earlier nodes, for wording that depends on them
    for group, node_id in zip(groups, node_ids, strict=True):
        main = _main_line(group)
        depends_on = _node_dependencies(group, node_id, inputs, node_of)
        written = tuple(WrittenLine(line.id, line.text, _MARKS[line.status]) for line in group)
        if main.status is LineStatus.CROSSED_OUT:
            nodes.append(MapNode(node_id, NodeKind.ABANDONED, Branch.ABANDONED, None, None, written, depends_on))
            continue
        is_last = any(line.id == last_active for line in group)
        if main.status is LineStatus.MARGIN:
            operation, factor, kind = Operation.MARGIN, "", NodeKind.MARGIN
        else:
            operation, factor = _classify(main, inputs[main.id], texts, question_model, is_last, before)
            kind = NodeKind.FINAL if is_last else NodeKind.SETUP if operation in _SETUP else NodeKind.OPERATION
            before.append(operation)
        wording = templates.operations[operation]
        nodes.append(MapNode(node_id, kind, Branch.ORIGINAL, operation, _say(wording.title, language), written, depends_on))
        if wording.intent is not None:
            intents[node_id] = _first_intent(node_id, _say(wording.intent, language, factor))
    _check_acyclic(nodes)

    edges = tuple(
        MapEdge(check.edge_id, _EDGE_KINDS[line.status], line.id, inputs[line.id], node_of[line.id], check)
        for line, check in ((line, attempt.line(line.id)) for line in notebook)
    )
    return ThinkingMap(question, language, notebook, attempt, tuple(nodes), edges, MappingProxyType(intents))


def written_inputs(lines: Sequence[StudentLine]) -> dict[str, tuple[str, ...]]:
    """Each line's inputs as the verifier reads them: its depends_on, else the line before it ("Q" for the first)."""
    inputs: dict[str, tuple[str, ...]] = {}
    previous = QUESTION
    for line in lines:
        if line.id == QUESTION or not _LINE_ID.match(line.id) or _REPLAY_ID.match(line.id) or line.id in inputs:
            raise GraphError("line ids must be short and unique, and T1, T2, ... are kept for replay lines")
        line_inputs = tuple(line.depends_on) or (previous,)
        if any(name != QUESTION and name not in inputs for name in line_inputs):
            raise GraphError("a line can depend only on the question or on earlier lines")
        inputs[line.id] = line_inputs
        previous = line.id
    return inputs


def _group(lines: tuple[StudentLine, ...], inputs: Mapping[str, tuple[str, ...]]) -> list[tuple[StudentLine, ...]]:
    """Gather lines into cards in page order: one per line, except that a margin note joins the step it sits beside
    and a line starting with "=" joins the line it continues."""
    targets = _margin_targets(lines, inputs)
    groups: list[list[StudentLine]] = []
    group_of: dict[str, int] = {}
    previous: StudentLine | None = None  # the last line placed in page order
    for line in lines:
        if line.id in targets:
            continue  # placed just before the step it belongs to
        members = [note for note in lines if targets.get(note.id) == line.id] + [line]
        if previous is not None and _continues(line, previous, inputs):
            index = group_of[previous.id]
            groups[index].extend(members)
        else:
            index = len(groups)
            groups.append(members)
        for member in members:
            group_of[member.id] = index
        previous = line
    return [tuple(group) for group in groups]


def _margin_targets(lines: tuple[StudentLine, ...], inputs: Mapping[str, tuple[str, ...]]) -> dict[str, str]:
    """Where each margin note goes: to the one active line that uses it, or, if no line uses it, to the next active
    line built from the same inputs (the step it sits beside). Any other note keeps a card of its own.
    These two rules cannot create a cycle: nothing else depends on a note that joins a step."""
    targets: dict[str, str] = {}
    for position, note in enumerate(lines):
        if note.status is not LineStatus.MARGIN:
            continue
        users = [line for line in lines if note.id in inputs[line.id]]
        if users:
            if len(users) == 1 and users[0].status is LineStatus.ACTIVE:
                targets[note.id] = users[0].id
            continue
        beside = next(
            (line for line in lines[position + 1 :] if line.status is LineStatus.ACTIVE and inputs[line.id] == inputs[note.id]),
            None,
        )
        if beside is not None:
            targets[note.id] = beside.id
    return targets


def _continues(line: StudentLine, previous: StudentLine, inputs: Mapping[str, tuple[str, ...]]) -> bool:
    """True for a line such as "= 43" that carries on the equality chain of the line placed just before it."""
    return line.text.lstrip().startswith("=") and line.status is previous.status and inputs[line.id] == (previous.id,)


def _node_ids(groups: Sequence[tuple[StudentLine, ...]]) -> list[str]:
    """Node ids in page order: a1, a2, ... for crossed-out work, n1, n2, ... for everything else."""
    ids: list[str] = []
    counts = {"a": 0, "n": 0}
    for group in groups:
        prefix = "a" if _main_line(group).status is LineStatus.CROSSED_OUT else "n"
        counts[prefix] += 1
        ids.append(f"{prefix}{counts[prefix]}")
    return ids


def _main_line(group: tuple[StudentLine, ...]) -> StudentLine:
    """The line a card is about: its first line that is not a margin note (or the note, if it is alone)."""
    return next((line for line in group if line.status is not LineStatus.MARGIN), group[0])


def _node_dependencies(
    group: tuple[StudentLine, ...], node_id: str, inputs: Mapping[str, tuple[str, ...]], node_of: Mapping[str, str]
) -> tuple[str, ...]:
    """The nodes holding the inputs of a card's lines, in order, leaving out the card itself and the question."""
    found: list[str] = []
    for line in group:
        for name in inputs[line.id]:
            if name != QUESTION and node_of[name] != node_id and node_of[name] not in found:
                found.append(node_of[name])
    return tuple(found)


def _check_acyclic(nodes: Sequence[MapNode]) -> None:
    """Raise GraphError if the dependencies form a cycle (lines only use earlier lines, so they never should)."""
    remaining = {node.id: set(node.depends_on) for node in nodes}
    while remaining:
        ready = [node_id for node_id, needs in remaining.items() if not needs & remaining.keys()]
        if not ready:
            raise GraphError("the map's dependencies form a cycle")
        for node_id in ready:
            del remaining[node_id]


# Reading the operation from the written line (the shape only, never the verdict).


def _classify(
    line: StudentLine,
    line_inputs: tuple[str, ...],
    texts: Mapping[str, str],
    question: QuestionModel,
    is_last: bool,
    before: Sequence[Operation],
) -> tuple[Operation, str]:
    """The operation a line shows, judged from its shape and the line it came from, and the factor for "divide"."""
    fallback = Operation.RESULT if is_last else Operation.STEP
    statement = _parse(line.text)
    if statement is None or statement.continued:
        return fallback, ""
    sides = _sides(statement)
    if sides is not None:
        # The parser evaluates arithmetic, so "2x² − 6x − x + 3 = 0" has the question's structure; copying the
        # question also needs the line to come straight from it and to appear, as written, in its text.
        copied = line_inputs == (QUESTION,) and _compact(line.text) in _compact(question.text) and sides == question.sides
        if copied:
            return Operation.RESTATE, ""
        operation, factor = _equation_operation(sides, _input_sides(line_inputs, texts, question))
        if operation is not None:
            return operation, factor
    heads = _heads(statement)
    if heads is None:
        return fallback, ""
    return _named_operation(heads, statement, line.text, question, is_last, before), ""


def _wording_question(question: QuestionModel) -> QuestionModel:
    """The question as card wording reads it. The reference reads an equation only in a question such as "Solve ...",
    so a question typed as a bare equation ("x² = 6x") has no sides there, and a first line copying it was worded
    "Next step: from the line before" although no line came before. Such a question is read here as the equation it
    is, with one unknown, for wording only: verification keeps the reference's own reading."""
    if question.sides is not None:
        return question
    statement = _parse(question.text)
    sides = _sides(statement) if statement is not None and not statement.continued else None
    if sides is None:
        return question
    unknowns = sides[0].free_symbols | sides[1].free_symbols
    variable = next(iter(unknowns)) if len(unknowns) == 1 else None
    if not isinstance(variable, Symbol):
        return question
    return replace(question, kind=QuestionKind.EQUATION, variable=variable, sides=sides)


def _parse(text: str) -> Statement | None:
    """The safe parser's reading of a line, or None when it is outside the grammar (words, function names)."""
    try:
        return parse_statement(text)
    except UnsupportedSyntax:
        return None


def _sides(statement: Statement) -> tuple[Expr, Expr] | None:
    """Both sides of a line that is one equation between two expressions, such as "x² = 6x"; otherwise None."""
    if len(statement.clauses) != 1:
        return None
    parts = statement.clauses[0].parts
    if len(parts) != 2 or any(len(values) != 1 for values in parts):
        return None
    left, right = parts[0][0], parts[1][0]
    if not (isinstance(left, Expr) and isinstance(right, Expr)) or left.has(PROBABILITY) or right.has(PROBABILITY):
        return None
    return left, right


def _input_sides(line_inputs: tuple[str, ...], texts: Mapping[str, str], question: QuestionModel) -> tuple[Expr, Expr] | None:
    """Both sides of the equation a line was built from: the question's, or the one earlier line it depends on."""
    if len(line_inputs) != 1:
        return None
    name = line_inputs[0]
    if name == QUESTION:
        return question.sides
    statement = _parse(texts[name])
    return _sides(statement) if statement is not None and not statement.continued else None


def _compact(text: str) -> str:
    """Text without spaces and with one kind of minus sign, for comparing how two things were written."""
    return "".join(text.split()).replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")


def _equation_operation(sides: tuple[Expr, Expr], before: tuple[Expr, Expr] | None) -> tuple[Operation | None, str]:
    """Operations shown by an equation's form: factorising, moving every term to one side, dividing both sides."""
    zero = [side == 0 for side in sides]
    if any(zero) and not all(zero):
        other = sides[1] if zero[0] else sides[0]
        if _is_product(other):
            return Operation.FACTORISE, ""
        if before is not None and all(side != 0 for side in before):
            return Operation.MOVE_TERMS, ""
        return None, ""
    if before is not None:
        factor = _division_factor(before, sides)
        if factor is not None:
            return Operation.DIVIDE, _show_factor(factor)
    return None, ""


def _is_product(expression: Expr) -> bool:
    """True for a factorised form: a product of at least two non-constant factors, or a bracket raised to a power."""
    if isinstance(expression, Mul):
        return sum(1 for factor in expression.args if not factor.is_number) >= 2
    if isinstance(expression, Pow):
        return isinstance(expression.base, Add) and expression.exp.is_Integer is True and bool(expression.exp >= 2)
    return False


def _division_factor(before: tuple[Expr, Expr], after: tuple[Expr, Expr]) -> Basic | None:
    """The letter or whole number both sides were divided by, if exact algebra shows that is what happened."""
    (old_left, old_right), (new_left, new_right) = before, after
    if any(side == 0 for side in (*before, *after)):
        return None
    for candidate in (old_right / new_right, old_left / new_left):
        if _is_simple_factor(candidate) and _identical(old_left, candidate * new_left) and _identical(old_right, candidate * new_right):
            return candidate
    return None


def _is_simple_factor(value: Basic) -> bool:
    """A factor worth naming on a card: a letter, or a whole number other than 1 and -1."""
    return isinstance(value, Symbol) or (isinstance(value, Integer) and abs(int(value)) >= 2)


def _identical(left: Basic, right: Basic) -> bool:
    """True only when exact algebra (in the bounded worker) shows two expressions are identical."""
    relation, _ = identity_relation(left, right)
    return relation is Relation.VERIFIED_EQUAL


def _show_factor(value: Basic) -> str:
    """A factor as the card shows it: the letter itself, or the number with a true minus sign."""
    return str(value).replace("-", "\u2212")


def _heads(statement: Statement) -> list[Basic] | None:
    """What each clause names, as in "a = 2, b = -7" or "P(E) = 1/2": a letter or P(...); None if a clause names nothing."""
    heads: list[Basic] = []
    for clause in statement.clauses:
        if len(clause.parts) < 2 or len(clause.parts[0]) != 1:
            return None
        head = clause.parts[0][0]
        if not (isinstance(head, Symbol) or getattr(head, "func", None) is PROBABILITY):
            return None
        heads.append(head)
    return heads


def _named_operation(
    heads: list[Basic], statement: Statement, text: str, question: QuestionModel, is_last: bool, before: Sequence[Operation]
) -> Operation:
    """Operations shown by what a line names: coefficients, D, a term, a probability, outcomes or values of x."""
    names = {str(head) for head in heads}
    previous = before[-1] if before else None
    if any(getattr(head, "func", None) is PROBABILITY for head in heads):
        return Operation.PROBABILITY
    if question.kind is QuestionKind.EQUATION and names <= {"a", "b", "c"}:
        return Operation.COEFFICIENTS
    if names == {"D"}:
        return Operation.DISCRIMINANT
    if all(_AP_TERM.match(name) for name in names):
        return Operation.WORK_OUT if previous is Operation.NTH_TERM else Operation.NTH_TERM
    if question.variable is not None and all(head == question.variable for head in heads):
        if _has_plus_minus(statement) or "\u221a" in text or "sqrt" in text.lower():
            if previous is Operation.FORMULA:
                return Operation.WORK_OUT
            if Operation.COEFFICIENTS in before or Operation.DISCRIMINANT in before:
                return Operation.FORMULA
            return Operation.SQUARE_ROOT
        return Operation.RESULT if is_last else Operation.WORK_OUT
    if all(isinstance(value, FiniteSet) for clause in statement.clauses for value in clause.parts[-1]):
        return Operation.OUTCOMES
    return Operation.GIVEN_VALUES


def _has_plus_minus(statement: Statement) -> bool:
    """True when a ± gave one expression two values (values joined by "or" do not count)."""
    return not statement.disjunctive and any(len(values) > 1 for clause in statement.clauses for values in clause.parts)


# Intent events (D19). Each checks that it answers the card's open question at the version the student saw.


def _first_intent(node_id: str, text: str) -> IntentState:
    """A new, unanswered interpretation and the card's first question."""
    version = IntentVersion(1, text, IntentStatus.PENDING, None, "BUILT")
    return IntentState(text, IntentStatus.PENDING, None, 1, 0, _ask_intent(node_id, 1), (version,))


def _ask_intent(node_id: str, revision: int) -> CardQuestion:
    """"Does this describe your approach?" with all three replies."""
    return CardQuestion(f"{node_id}-intent-{revision}", MoveType.CONFIRM_INTENT, ALL_REPLIES)


def _ask_revision(node_id: str, revision: int) -> CardQuestion:
    """The same question about a revised interpretation."""
    return CardQuestion(f"{node_id}-revision-{revision}", MoveType.CONFIRM_REVISION, REVISION_REPLIES)


def _open_card(thinking_map: ThinkingMap, node_id: str, intent_revision: int, move_id: str, expected: MoveType) -> IntentState:
    """The interpretation an event answers, if the event matches the card's open question; otherwise GraphError."""
    intent = thinking_map.intents.get(node_id)
    if intent is None:
        raise GraphError("that card has no interpretation")
    if intent.ask is None or intent.ask.type is not expected or intent.ask.move_id != move_id:
        raise GraphError("that question is not open on this card")
    if intent.revision != intent_revision:
        raise GraphError("the interpretation changed after the event was made")
    return intent


def _next(intent: IntentState, event: str, **changes: Any) -> IntentState:
    """The interpretation after one event: one revision later, with that version added to its history."""
    updated = replace(intent, revision=intent.revision + 1, **changes)
    version = IntentVersion(updated.revision, updated.text, updated.status, updated.proposal, event)
    return replace(updated, history=intent.history + (version,))


def _with_intents(thinking_map: ThinkingMap, changed: Mapping[str, IntentState], revision: int | None = None) -> ThinkingMap:
    """A new map with some interpretations replaced (and maybe a new graph revision); maths and lines stay as they were."""
    intents = dict(thinking_map.intents)
    intents.update(changed)
    return replace(thinking_map, intents=MappingProxyType(intents), revision=revision or thinking_map.revision)


def confirm_intent(thinking_map: ThinkingMap, node_id: str, intent_revision: int, move_id: str) -> ThinkingMap:
    """"That's my thinking": the interpretation is confirmed as the student's intent (evidence, not proof of cause)."""
    intent = _open_card(thinking_map, node_id, intent_revision, move_id, MoveType.CONFIRM_INTENT)
    return _with_intents(thinking_map, {node_id: _next(intent, "INTENT_CONFIRMED", status=IntentStatus.CONFIRMED, ask=None)})


def mark_unsure(thinking_map: ThinkingMap, node_id: str, intent_revision: int, move_id: str) -> ThinkingMap:
    """"I don't remember": recorded as unsure. Nothing is inferred from uncertainty (spec 4.4)."""
    intent = _open_card(thinking_map, node_id, intent_revision, move_id, MoveType.CONFIRM_INTENT)
    return _with_intents(thinking_map, {node_id: _next(intent, "INTENT_UNSURE", status=IntentStatus.UNSURE, ask=None)})


def correct_intent(thinking_map: ThinkingMap, node_id: str, intent_revision: int, move_id: str, text: str) -> ThinkingMap:
    """"Not quite": the student's own words become a revised interpretation, to confirm before it counts (D22).
    The notebook lines are not touched."""
    intent = _open_card(thinking_map, node_id, intent_revision, move_id, MoveType.CONFIRM_INTENT)
    words = _clean(text, MAX_INTENT_TEXT)
    ask = _ask_revision(node_id, intent.revision + 1)
    return _with_intents(thinking_map, {node_id: _next(intent, "INTENT_CORRECTED", proposal=words, ask=ask)})


def confirm_revision(thinking_map: ThinkingMap, node_id: str, intent_revision: int, move_id: str) -> ThinkingMap:
    """The student confirms the revised wording. Only the interpretation changes, so the maths verification is kept;
    unresolved interpretations downstream are asked again and unrelated ones are left as they are (spec 4.5)."""
    intent = _open_card(thinking_map, node_id, intent_revision, move_id, MoveType.CONFIRM_REVISION)
    changed = {
        node_id: _next(intent, "REVISION_CONFIRMED", text=intent.proposal, status=IntentStatus.CONFIRMED, proposal=None, ask=None)
    }
    for other in _downstream(thinking_map.nodes, node_id):
        state = thinking_map.intents.get(other)
        if state is not None and state.status is IntentStatus.UNSURE:
            changed[other] = _next(state, "REOPENED", status=IntentStatus.PENDING, ask=_ask_intent(other, state.revision + 1))
    return _with_intents(thinking_map, changed, revision=thinking_map.revision + 1)


def reject_revision(thinking_map: ThinkingMap, node_id: str, intent_revision: int, move_id: str) -> ThinkingMap:
    """The revised wording is still not right: one failed attempt. The card asks again, and after the second failed
    attempt it is left open with a neutral label rather than another guess (spec 4.5)."""
    intent = _open_card(thinking_map, node_id, intent_revision, move_id, MoveType.CONFIRM_REVISION)
    failed = intent.failed_attempts + 1
    if failed >= MAX_FAILED_INTERPRETATIONS:
        label = _say(load_templates().labels.open_intent, thinking_map.language)
        changes: dict[str, Any] = {"text": label, "status": IntentStatus.OPEN, "ask": None}
    else:
        changes = {"ask": _ask_intent(node_id, intent.revision + 1)}
    return _with_intents(thinking_map, {node_id: _next(intent, "REVISION_REJECTED", proposal=None, failed_attempts=failed, **changes)})


def _downstream(nodes: Sequence[MapNode], start: str) -> set[str]:
    """Every node that depends on a node, directly or through others."""
    found: set[str] = set()
    frontier = {start}
    while frontier:
        frontier = {node.id for node in nodes if node.id not in found and node.id != start and frontier & set(node.depends_on)}
        found |= frontier
    return found


def _clean(text: str, limit: int) -> str:
    """Text with runs of white space collapsed; GraphError if nothing is left or it is too long."""
    words = " ".join(text.split())
    if not words or len(words) > limit:
        raise GraphError(f"text must have 1 to {limit} characters")
    return words


# Photo sessions (M5): lines the student could not read, and model-written wording (D22) behind a guard.

INTENT_PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "intent.md"
WORDING_MAX_TOKENS = 3000  # gpt-oss spends part of this budget on hidden reasoning
MAX_WORDING_TEXT = 160  # characters in one model-written interpretation
_FIRST_PERSON = {"english": ("I ", "I'", "I\u2019"), "hinglish": ("Main ", "Maine ", "Mujhe ", "Mera ", "Meri ", "Mere ")}
# Words that judge a step or teach a rule; wording that uses one keeps its template instead.
_JUDGEMENT = re.compile(
    r"\b(wrong|mistakes?|errors?|incorrect\w*|correct\w*|careless\w*|should|must|forg[eo]t\w*|missed|lost|"
    r"galat\w*|galti\w*|sahi|bhool\w*|bhul\w*)\b",
    re.IGNORECASE,
)
_WORDING_CHARS = re.compile(r"[A-Za-z0-9 .,;:'\u2019!?()+\-\u2212\u00d7\u00f7=/\u00b2\u00b3\u221a\u00b1]+")
_DIGITS = re.compile(r"[0-9]+")
_SUPERSCRIPT_DIGITS = str.maketrans("\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079", "0123456789")


class _CardWording(BaseModel):
    """One card's model-written interpretation and the ids of the lines it rests on."""

    model_config = ConfigDict(extra="forbid")

    node_id: str = Field(min_length=1, max_length=16)
    text: str = Field(min_length=1, max_length=300)
    evidence: list[Annotated[str, Field(min_length=1, max_length=16)]] = Field(max_length=12)


class _CardWordings(BaseModel):
    """The model's reply for a whole map: one interpretation per card."""

    model_config = ConfigDict(extra="forbid")

    cards: list[_CardWording] = Field(max_length=MAX_LINES)


class _Rewording(BaseModel):
    """The model's rewording of what the student said after "Not quite"."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=300)
    evidence: list[Annotated[str, Field(min_length=1, max_length=16)]] = Field(max_length=12)


def mark_unreadable(thinking_map: ThinkingMap, line_ids: Collection[str]) -> ThinkingMap:
    """Record the lines the student could not read ("I can't read this", spec 4.3). The verifier was given no text
    for them, so its checks abstained; here their cards get neutral wording, since nothing should be read into an
    unreadable step, and show "not checked"."""
    unreadable = frozenset(line_ids) & {line.id for line in thinking_map.lines}
    if not unreadable:
        return thinking_map
    templates = load_templates()
    nodes: list[MapNode] = []
    changed: dict[str, IntentState] = {}
    for node in thinking_map.nodes:
        main = next((line for line in node.lines if line.mark is not LineMark.MARGIN), node.lines[0])
        if main.id in unreadable and node.operation is not None and node.operation is not Operation.MARGIN:
            operation = Operation.RESULT if node.kind is NodeKind.FINAL else Operation.STEP
            wording = templates.operations[operation]
            node = replace(node, operation=operation, title=_say(wording.title, thinking_map.language))
            if node.id in thinking_map.intents and wording.intent is not None:
                changed[node.id] = _first_intent(node.id, _say(wording.intent, thinking_map.language))
        nodes.append(node)
    return replace(_with_intents(thinking_map, changed), nodes=tuple(nodes), unreadable=unreadable)


@lru_cache(maxsize=1)
def load_intent_prompt(path: Path = INTENT_PROMPT_PATH) -> str:
    """The wording instructions (prompts/intent.md), read once, without the file's header comment."""
    text = path.read_text(encoding="utf-8")
    if text.startswith("<!--"):
        text = text[text.index("-->") + len("-->") :]
    return text.strip()


def propose_wording(provider: LLMProvider, model: str, thinking_map: ThinkingMap) -> ThinkingMap:
    """Model-written interpretations for every card still at its first, unanswered wording, in one batched call
    (D22). Each must pass the wording guard; a card whose wording fails, or every card if the call fails, keeps its
    template. Only wording changes: lines, maths and the cards' questions stay as they were."""
    cards = {node.id: node for node in thinking_map.nodes if _wordable(thinking_map, node)}
    if not cards:
        return thinking_map
    payload = {
        "task": "cards",
        "language": thinking_map.language,
        "question": thinking_map.question,
        "cards": [_card_payload(thinking_map, node) for node in cards.values()],
    }
    try:
        # The lines are the student's writing: they travel as JSON data, after the fixed instructions.
        reply = provider.text_json(
            model, json.dumps(payload, ensure_ascii=False), _CardWordings, system=load_intent_prompt(), max_tokens=WORDING_MAX_TOKENS
        )
    except LLMError:
        return thinking_map
    changed: dict[str, IntentState] = {}
    for wording in reply.cards:
        node = cards.get(wording.node_id)
        if node is None or node.id in changed:
            continue
        text = " ".join(wording.text.split())
        if _acceptable_wording(text, thinking_map, node, wording.evidence):
            version = IntentVersion(1, text, IntentStatus.PENDING, None, "MODEL_WORDED")
            changed[node.id] = replace(thinking_map.intents[node.id], text=text, history=(version,))
    return _with_intents(thinking_map, changed)


def reword_correction(provider: LLMProvider, model: str, thinking_map: ThinkingMap, node_id: str, words: str) -> str | None:
    """What the student wrote after "Not quite", reworded by the model as a first-person interpretation of the card
    for them to confirm (D22); None if the call fails or the wording fails the guard (the caller then echoes)."""
    node = next((candidate for candidate in thinking_map.nodes if candidate.id == node_id), None)
    if node is None or node_id not in thinking_map.intents:
        return None
    payload = {
        "task": "reword",
        "language": thinking_map.language,
        "question": thinking_map.question,
        "card": _card_payload(thinking_map, node),
        "student_words": words,
    }
    try:
        reply = provider.text_json(
            model, json.dumps(payload, ensure_ascii=False), _Rewording, system=load_intent_prompt(), max_tokens=WORDING_MAX_TOKENS
        )
    except LLMError:
        return None
    text = " ".join(reply.text.split())
    return text if _acceptable_wording(text, thinking_map, node, reply.evidence, extra=(words,)) else None


def correct_intent_reworded(
    thinking_map: ThinkingMap, node_id: str, intent_revision: int, move_id: str, words: str, proposal: str
) -> ThinkingMap:
    """"Not quite" with a model rewording: the rewording becomes the revised interpretation to confirm, and the
    student's own words are kept in the history. The notebook lines are not touched."""
    intent = _open_card(thinking_map, node_id, intent_revision, move_id, MoveType.CONFIRM_INTENT)
    said = _clean(words, MAX_INTENT_TEXT)
    reworded = _clean(proposal, MAX_INTENT_TEXT)
    updated = _next(intent, "INTENT_CORRECTED", proposal=reworded, ask=_ask_revision(node_id, intent.revision + 1))
    history = updated.history[:-1] + (replace(updated.history[-1], student_words=said),)
    return _with_intents(thinking_map, {node_id: replace(updated, history=history)})


def _wordable(thinking_map: ThinkingMap, node: MapNode) -> bool:
    """True for a card still at its first, unanswered interpretation, with every line readable."""
    intent = thinking_map.intents.get(node.id)
    return (
        intent is not None
        and intent.revision == 1
        and intent.status is IntentStatus.PENDING
        and not any(line.id in thinking_map.unreadable for line in node.lines)
    )


def _came_from(thinking_map: ThinkingMap, node: MapNode) -> tuple[WrittenLine, ...]:
    """The readable lines of the cards a card depends on: what its step was made from."""
    by_id = {candidate.id: candidate for candidate in thinking_map.nodes}
    return tuple(
        line for name in node.depends_on for line in by_id[name].lines if line.id not in thinking_map.unreadable
    )


def _card_payload(thinking_map: ThinkingMap, node: MapNode) -> dict[str, Any]:
    """A card as the model sees it: its lines, the lines it came from and its written shape. Never a verdict."""
    return {
        "node_id": node.id,
        "shape": node.operation.value if node.operation is not None else None,
        "lines": [{"id": line.id, "text": line.text, "kind": line.mark.value} for line in node.lines],
        "came_from": [{"id": line.id, "text": line.text, "kind": line.mark.value} for line in _came_from(thinking_map, node)],
    }


def _acceptable_wording(
    text: str, thinking_map: ThinkingMap, node: MapNode, cited: Sequence[str], extra: Sequence[str] = ()
) -> bool:
    """The wording guard: short, plain characters, first person, no judgement or rule, it cites the card's own lines,
    and every number in it appears in the evidence (so no answer or hidden step can slip in)."""
    lines = node.lines + _came_from(thinking_map, node)
    if not 8 <= len(text) <= MAX_WORDING_TEXT or not _WORDING_CHARS.fullmatch(text):
        return False
    if not text.startswith(_FIRST_PERSON[thinking_map.language]) or _JUDGEMENT.search(text):
        return False
    if not cited or not set(cited) <= {line.id for line in lines}:
        return False
    evidence = " ".join([line.text for line in lines] + [thinking_map.question, *extra]).translate(_SUPERSCRIPT_DIGITS)
    known = set(_DIGITS.findall(evidence))
    return all(number in known for number in _DIGITS.findall(text))


# Rewind and replay (spec 4.7). What starts a replay is the policy's decision (M4); these are the mechanics.


def start_replay(thinking_map: ThinkingMap) -> ThinkingMap:
    """Open a replay branch at the last safe checkpoint. The break's step becomes the turning point, the original steps
    built on it are marked as based on the earlier result, and nothing else changes."""
    if thinking_map.replay is not None:
        raise GraphError("a replay is already open")
    inputs = written_inputs(thinking_map.lines)
    node_of = {line.id: node.id for node in thinking_map.nodes for line in node.lines}
    checkpoint = thinking_map.attempt.last_safe.line_id
    anchors = tuple(name for name in checkpoint.split("+") if name != QUESTION)
    safe = _ancestors(anchors, inputs)
    broken = next((edge.line_id for edge in thinking_map.edges if edge.id == thinking_map.attempt.first_break), None)
    built_on_break = _built_on(broken, thinking_map.lines, inputs) if broken is not None else set()
    turning_point = node_of[broken] if broken is not None else None
    from_node = next((node_of[name] for name in reversed(anchors) if node_of[name] != turning_point), None)
    replay = Replay(
        checkpoint=checkpoint,
        anchors=anchors,
        from_node=from_node,
        turning_point=turning_point,
        invalidated_edges=frozenset(edge.id for edge in thinking_map.edges if edge.line_id in built_on_break),
        dependent_nodes=frozenset(node_of[name] for name in built_on_break) - {turning_point},
        # Explicit dependencies, so the safe route reads the same when replay lines are appended to it. A line the
        # student could not read goes in with no text, so the verifier abstains on it here too.
        safe_lines=tuple(
            StudentLine(line.id, "" if line.id in thinking_map.unreadable else line.text, line.status, inputs[line.id])
            for line in thinking_map.lines
            if line.id in safe
        ),
        lines=(),
        nodes=(),
        edges=(),
        result=None,
    )
    return replace(thinking_map, revision=thinking_map.revision + 1, replay=replay)


def add_replay_line(thinking_map: ThinkingMap, text: str) -> ThinkingMap:
    """Add one typed line to the replay branch and check it against the accumulated verified context.

    The verifier runs on the safe route plus every typed line, so each new line is judged in the context built by the
    verified lines before it. Nothing is copied into the original map, and no answer is filled in for the student.
    """
    replay = thinking_map.replay
    if replay is None:
        raise GraphError("no replay is open")
    if len(replay.lines) >= MAX_REPLAY_LINES:
        raise GraphError(f"a replay has at most {MAX_REPLAY_LINES} lines")
    words = _clean(text, MAX_LINE_TEXT)
    follows = (replay.lines[-1].id,) if replay.lines else (replay.anchors or (QUESTION,))
    lines = replay.lines + (StudentLine(f"T{len(replay.lines) + 1}", words, LineStatus.ACTIVE, follows),)
    result = verify_attempt(thinking_map.question, replay.safe_lines + lines)
    nodes: list[MapNode] = []
    edges: list[MapEdge] = []
    for index, line in enumerate(lines, start=1):
        node_id = f"r{index}"
        follows_node = f"r{index - 1}" if index > 1 else replay.from_node
        typed = (WrittenLine(line.id, line.text, LineMark.TYPED),)
        nodes.append(MapNode(node_id, NodeKind.REPLAY, Branch.REPLAY, None, None, typed, (follows_node,) if follows_node else ()))
        check = result.line(line.id)
        edges.append(MapEdge(check.edge_id, EdgeKind.REPLAY, line.id, line.depends_on, node_id, check))
    new_replay = replace(replay, lines=lines, nodes=tuple(nodes), edges=tuple(edges), result=result)
    return replace(thinking_map, revision=thinking_map.revision + 1, replay=new_replay)


def _ancestors(names: Sequence[str], inputs: Mapping[str, tuple[str, ...]]) -> set[str]:
    """The given lines and every line they were built from."""
    found: set[str] = set()
    pending = list(names)
    while pending:
        name = pending.pop()
        if name != QUESTION and name not in found:
            found.add(name)
            pending.extend(inputs[name])
    return found


def _built_on(broken: str, lines: Sequence[StudentLine], inputs: Mapping[str, tuple[str, ...]]) -> set[str]:
    """The broken line and every line built on it, directly or not. Crossed-out work is evidence and is left alone."""
    found = {broken}
    for line in lines:  # page order: a line's inputs always come before it
        if line.status is not LineStatus.CROSSED_OUT and found & set(inputs[line.id]):
            found.add(line.id)
    return found


# The student projection.


def project_graph(thinking_map: ThinkingMap) -> GraphView:
    """The student's view of the map: their own lines, the interpretations and open questions, and revealed statuses
    only. No edge check, verdict, condition or final-answer result is ever included."""
    statuses = revealed_statuses(thinking_map)
    views = [_node_view(node, thinking_map.intents.get(node.id), statuses.get(node.id)) for node in thinking_map.nodes]
    if thinking_map.replay is not None:
        views += [_node_view(node, None, statuses.get(node.id)) for node in thinking_map.replay.nodes]
    return GraphView(revision=thinking_map.revision, nodes=views)


def revealed_statuses(thinking_map: ThinkingMap) -> dict[str, NodeStatus]:
    """Statuses the student may see. Before a replay there are none, so no card looks wrong before discovery; during
    one: the last safe step, the turning point, the steps built on it, and how each typed line checked out. A card
    holding a line the student could not read shows "not checked" throughout: that is about reading, not maths."""
    replay = thinking_map.replay
    statuses = {
        node.id: NodeStatus.NOT_CHECKED
        for node in thinking_map.nodes
        if any(line.id in thinking_map.unreadable for line in node.lines)
    }
    if replay is None:
        return statuses
    if replay.from_node is not None:
        statuses[replay.from_node] = NodeStatus.LAST_SAFE
    if replay.turning_point is not None:
        statuses[replay.turning_point] = NodeStatus.TURNING_POINT
    for node_id in replay.dependent_nodes:
        statuses[node_id] = NodeStatus.BASED_ON_EARLIER
    for edge in replay.edges:
        status = _typed_line_status(edge.check)
        if status is not None:
            statuses[edge.node_id] = status
    return statuses


def _typed_line_status(check: LineResult) -> NodeStatus | None:
    """VERIFIED when a typed line holds on a verified route, NOT_CHECKED when it cannot be checked. A typed line that
    breaks, or builds on a new break, shows nothing yet: it is for a new discovery (M4), not a red mark."""
    if check.local_status in (LocalStatus.VALID, LocalStatus.VALID_CONDITIONAL) and check.global_status is GlobalStatus.SAFE:
        return NodeStatus.VERIFIED
    if check.local_status in (LocalStatus.UNKNOWN, LocalStatus.UNVERIFIED):
        return NodeStatus.NOT_CHECKED
    return None


def _node_view(node: MapNode, intent: IntentState | None, status: NodeStatus | None) -> NodeView:
    """One card as the student sees it."""
    ask = intent.ask if intent is not None else None
    return NodeView(
        id=node.id,
        branch=node.branch,
        title=node.title,
        lines=[LineView(id=line.id, text=line.text, mark=line.mark) for line in node.lines],
        source_ids=[line.id for line in node.lines],
        depends_on=list(node.depends_on),
        intent=(
            IntentView(text=intent.text, status=intent.status, proposal=intent.proposal, revision=intent.revision)
            if intent is not None
            else None
        ),
        status=status,
        ask=CardAskView(move_id=ask.move_id, type=ask.type, actions=list(ask.replies)) if ask is not None else None,
    )
