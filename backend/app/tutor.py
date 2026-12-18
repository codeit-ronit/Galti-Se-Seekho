"""Tutoring: Grip, the help ladder, the teaching policy and the final card (IMPLEMENTATION.md 4.6-4.8, 9, 10, 11).

Pipeline part: tutoring. Used by session.py: the reducer hands each student event here, the view asks for the open
move and which cards ask, and GET .../card asks for the card. Talks to:
- graph.py: the Thinking Map (which cards are asking, replay branches from the last safe checkpoint);
- verify.py and reference.py: attempt routing, replay results, and the answer set only after a confirmed reveal;
- diagnosis.py: break address, rival hypotheses, EIG probes and Bayes updates; bugs.py: counterexamples;
- twins.py and rubric.py (M4 part B): twins and their checks, explanation scoring and the resolution outcome;
- llm.py: only through diagnosis.py and rubric.py, and only within the session's model-call budget;
- data/templates.yaml (its moves: section) and data/prerequisites.yaml: wording and step-down probes;
- data/misconceptions.yaml (through diagnosis.load_library): each mistake's counterexample options and private
  answer, and the representations (options, private answer, optional visual). Nothing here is specific to one
  mistake, question or scenario.

Rules kept here:
- The policy is the pure function select_next_move(state, thinking_map): the state machine of spec 10, the move
  catalogue, the help ladder R0-R5 plus STOP and the FAST/WORKING/STUCK table. Models never choose a move or change
  state: a model only proposes hypotheses (diagnosis.py) or a rubric score (rubric.py). Every move has a
  deterministic fallback, and a move whose wording, counterexample or twin is unavailable is skipped, not invented.
- Grip is a hand-tuned assistance heuristic: a page prior, then one ledger entry per unique action ID with the
  specification's weights, so a retried button or a duplicate request never scores twice. It changes how much help is
  given, never a label. Mastery is rubric.resolution_outcome's decision, separate from Grip.
- The student view gets only a move's approved facts, its template wording and its option IDs: never an answer key,
  hypothesis, weight, Grip, regime, twin answer or future replay step.
M4 follow-up: all seven page-prior features; a verified self-catch skips discovery; a different error on the twin
opens a new diagnosis (Twin -> Discover); after a source correction (session.py rebuilds the map) the tutor re-routes
and keeps or re-diagnoses the break; twins get the regime's difficulty; inspector_records feeds the evaluator
inspector with sanitized decision records and a log of the tutor's model calls.
M6 part 3 (D46): view_fields adds to the student view (through session.py) the verdict on the verified original, the
turning point and its last safe step once the break is revealed, and one approved plain line after a probe or
counterexample answer (templates.yaml feedback: and named:). The policy, diagnosis and scoring are unchanged.
M7 fix-ups: a move whose student-facing text names an answer value the student has not written (guards.py's
assisted candidate, spec 11.2) marks the outcome assisted; a verified final value (AP term, probability) counts as a
correct final answer for routing and for a solved replay, as a correct root set does.
UI redesign B (owner's decision): a new error in a replay line keeps the student in the replay: no locate move and no
probes for it; the line is kept for the view with one explanation (the library's named step, else a plain line) and one
hint from that mistake's library entry (counterexample, representation or a plain nudge, screened by guards.py), and the
next line is asked for again. Events are recorded as before, and repeating the same rule still goes to the ladder. The
view also gets the cards the student confirmed whose maths holds, a status for every typed line, and whether the
replay reached a verified complete answer; the card gets a "How to avoid this next time" tip and "Try these" practice.
UI part B follow-up: the card also gets "Why it doesn't work" (the named invalid step of the original break, when a
library rule reproduces it) and "What helped": every help move the student answered (probe, counterexample, picture,
worked or faded example; not skipped, not asked another way) and every counterexample or picture hint shown under a
replay line, in order, each with one approved line on what it showed. Recording them changes no policy or scoring.
Pre-freeze fix (owner review): a replay is solved only when its last line states explicit values of the unknown (none
on the right side) and that set matches the reference (verify.py). A line that holds but still has the unknown on the
right ("x = √(6x)") keeps the replay open: the view gets it as unfinished_line, with one approved note (true, but not
an answer yet), one hint toward a route that keeps every solution and the request for the next line.
"""

from __future__ import annotations

import time
import zlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from functools import lru_cache
from types import MappingProxyType
from typing import Annotated, Any, Literal, Union, get_args

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sympy import FiniteSet, sstr

from app import graph, guards, rubric, twins
from app.bugs import find_counterexample
from app.diagnosis import (
    NOT_SURE,
    SOMETHING_ELSE,
    Cause,
    Diagnosis,
    EvidenceKind,
    Probe,
    ReproductionStatus,
    add_student_cause,
    candidate_probes,
    diagnose,
    load_library,
    load_prerequisites,
    record_probe_answer,
    select_probe,
    should_stop_probing,
)
from app.llm import LLMProvider
from app.parser import UnsupportedSyntax, parse_statement
from app.reference import QuestionKind, Relation, build_reference, parse_question
from app.schemas import (
    MAX_INTENT_TEXT,
    MAX_REPLAY_LINES,
    AttemptRoute,
    Branch,
    EventBase,
    IntentStatus,
    Language,
    LineMark,
    MoveType,
    NodeStatus,
    PendingMove,
    Phase,
    Regime,
    Schema,
    SessionEvent,
    SourceCorrectedEvent,
    Stage,
    TutoringViewFields,
    Verdict,
    WrongLineView,
)
from app.schemas import (
    InspectorBreak,
    InspectorEvidence,
    InspectorFeature,
    InspectorGrip,
    InspectorHypothesis,
    InspectorLedgerEntry,
    InspectorModelCall,
    InspectorMove,
    InspectorRejection,
    InspectorTwin,
)
from app.verify import AttemptResult, CheckKind, GlobalStatus, LineStatus, LocalStatus, StudentLine, verify_attempt

# Budgets and thresholds, as written in IMPLEMENTATION.md 9.2-9.4.
MAX_SUBSTANTIVE_MOVES = 14  # substantive moves per problem
MAX_FAILED_PER_RUNG = 2  # failed attempts per rung before the ladder moves on
SKIPS_BEFORE_CHOICE = 3  # consecutive skips, stop requests or unknown replies before a choice or exit
GRIP_LIMIT = 8.0  # G is clamped to [-8, 8]
PRIOR_LIMIT = 2.0  # the page prior is clamped to [-2, 2]
FAST_ENTRY, FAST_EXIT = 4.0, 1.0  # enter at G >= 4 (with independent evidence), leave at G <= 1
STUCK_ENTRY, STUCK_EXIT = -2.0, 1.0  # enter at G <= -2 (with failure evidence), leave at G >= 1 (with progress)
FAILS_IN_A_ROW_FOR_STUCK = 2  # or two failed substantive attempts in a row
PROBES_PER_BREAK = {Regime.FAST: 1, Regime.WORKING: 2, Regime.STUCK: 2}
CARDS_PER_REGIME = {Regime.FAST: 1, Regime.WORKING: 3, Regime.STUCK: 1}  # FAST: the broken card; STUCK: one node
TWIN_DIFFICULTY = {Regime.FAST: twins.Difficulty.HARDER, Regime.WORKING: twins.Difficulty.COMPARABLE,
                   Regime.STUCK: twins.Difficulty.ACCESSIBLE}  # fmt: skip
STUCK_MAX_BURDEN = 2  # STUCK asks only low-burden probes
LOW_CONFIDENCE = 2  # a confidence tap of 1 or 2 starts location with a region hint
MAX_POLICY_STEPS = 12  # a chosen strategy can turn out unavailable; the policy then picks again, a bounded number of times

TEMPLATE_STAGES = {stage.value for stage in Stage}


class TutorError(graph.GraphError):
    """An event the tutor cannot accept now (wrong move, wrong input). A GraphError, so the routes answer 409."""


# Grip (spec 9.2 and 9.3).


class GripEvent(StrEnum):
    """A unique observed event with its Grip weight. Zero-weight events are kept in the ledger for the record."""

    LOCATED_NO_HINT = "LOCATED_NO_HINT"
    LOCATED_WITH_HINT = "LOCATED_WITH_HINT"
    LOCATED_AFTER_REVEAL = "LOCATED_AFTER_REVEAL"
    SELF_CHECK_CONFLICT = "SELF_CHECK_CONFLICT"  # a counterexample or self-check where the student notices the conflict
    RULE_ON_PROBE = "RULE_ON_PROBE"  # the correct choice on a discriminating probe
    INDEPENDENT_REPAIR = "INDEPENDENT_REPAIR"
    SELF_CATCH = "SELF_CATCH"  # a verified maths repair made while confirming the transcription
    REPAIR_AFTER_EXAMPLE = "REPAIR_AFTER_EXAMPLE"  # repaired after a worked or faded twin
    WRONG_REPAIR = "WRONG_REPAIR"
    REPEATED_RULE = "REPEATED_RULE"  # the same faulty rule again after an intervention (replaces WRONG_REPAIR)
    EXPLANATION_2 = "EXPLANATION_2"
    EXPLANATION_1 = "EXPLANATION_1"
    EXPLANATION_0 = "EXPLANATION_0"
    EXPLANATION_UNKNOWN = "EXPLANATION_UNKNOWN"  # the grader is unsure: no penalty
    TWIN_CORRECT = "TWIN_CORRECT"  # unassisted and verified
    TWIN_SAME_BUG = "TWIN_SAME_BUG"
    TWIN_DIFFERENT_ERROR = "TWIN_DIFFERENT_ERROR"
    DONT_KNOW = "DONT_KNOW"  # "I don't know" to a substantive task
    NO_SKILL_JUDGEMENT = "NO_SKILL_JUDGEMENT"  # intents, OCR, "got it", skips, confidence, wrong locate taps


GRIP_DELTAS: Mapping[GripEvent, float] = MappingProxyType(
    {
        GripEvent.LOCATED_NO_HINT: 2,
        GripEvent.LOCATED_WITH_HINT: 1,
        GripEvent.LOCATED_AFTER_REVEAL: 0,
        GripEvent.SELF_CHECK_CONFLICT: 1,
        GripEvent.RULE_ON_PROBE: 1,
        GripEvent.INDEPENDENT_REPAIR: 2,
        GripEvent.SELF_CATCH: 3,
        GripEvent.REPAIR_AFTER_EXAMPLE: 1,
        GripEvent.WRONG_REPAIR: -1,
        GripEvent.REPEATED_RULE: -2,
        GripEvent.EXPLANATION_2: 2,
        GripEvent.EXPLANATION_1: 1,
        GripEvent.EXPLANATION_0: -1,
        GripEvent.EXPLANATION_UNKNOWN: 0,
        GripEvent.TWIN_CORRECT: 2,
        GripEvent.TWIN_SAME_BUG: -2,
        GripEvent.TWIN_DIFFERENT_ERROR: -1,
        GripEvent.DONT_KNOW: -1,
        GripEvent.NO_SKILL_JUDGEMENT: 0,
    }
)
_FAILURES = frozenset({GripEvent.WRONG_REPAIR, GripEvent.REPEATED_RULE, GripEvent.TWIN_SAME_BUG, GripEvent.TWIN_DIFFERENT_ERROR, GripEvent.EXPLANATION_0, GripEvent.DONT_KNOW})
_INDEPENDENT = frozenset({GripEvent.INDEPENDENT_REPAIR, GripEvent.SELF_CATCH, GripEvent.EXPLANATION_2})


class PageFeature(StrEnum):
    """A page-prior feature the verifier can confirm on the written page (spec 9.2)."""

    SUPPORTED_SLIP = "SUPPORTED_SLIP"  # diagnosis settles the first break's cause as a slip: +1
    SUPPORTED_WRONG_RULE = "SUPPORTED_WRONG_RULE"  # ... as a wrong rule or a misconception: -1
    VISIBLE_SELF_CHECK = "VISIBLE_SELF_CHECK"  # a valid arithmetic line putting a written value back in the question: +0.5
    SELF_CORRECTION = "SELF_CORRECTION"  # a crossed-out invalid line replaced by valid working: +0.5
    VALID_ROUTE_ABANDONED = "VALID_ROUTE_ABANDONED"  # a crossed-out valid line, then a break: -0.5 (weak signal)
    MULTIPLE_BREAKS = "MULTIPLE_BREAKS"  # more than one independent break: -1
    SAME_BUG_REPEATED = "SAME_BUG_REPEATED"  # the first break's library rule also reproduces a later break: -0.5


PAGE_WEIGHTS: Mapping[PageFeature, float] = MappingProxyType(
    {
        PageFeature.SUPPORTED_SLIP: 1.0, PageFeature.SUPPORTED_WRONG_RULE: -1.0, PageFeature.VISIBLE_SELF_CHECK: 0.5,
        PageFeature.SELF_CORRECTION: 0.5, PageFeature.VALID_ROUTE_ABANDONED: -0.5, PageFeature.MULTIPLE_BREAKS: -1.0,
        PageFeature.SAME_BUG_REPEATED: -0.5,
    }
)  # fmt: skip


@dataclass(frozen=True)
class LedgerEntry:
    """One scored event: its unique action ID, what it was, its delta and the Grip and regime after it."""

    action_id: str
    event: GripEvent
    delta: float
    grip_after: float
    regime_after: Regime
    note: str = ""


@dataclass(frozen=True)
class Learner:
    """Assistance state for this problem. Evidence-driven, never a label, never sent to the student."""

    grip: float
    page_prior: float = 0.0
    page_features: tuple[PageFeature, ...] = ()
    regime: Regime = Regime.WORKING
    rung: int = 0
    substantive_turns: int = 0  # substantive student turns, the budget counter
    interactions: int = 0  # every student event the tutor handled, counted separately
    engagement: int = 0  # consecutive explicit skips, stop requests or unknown replies
    disengaged: bool = False  # reached SKIPS_BEFORE_CHOICE at least once; separate from STUCK
    consecutive_failures: int = 0
    independent_evidence: bool = False  # an independent repair or a sound, independently expressed rule
    ledger: tuple[LedgerEntry, ...] = ()


def clamp(value: float, limit: float) -> float:
    """value clamped to [-limit, limit]."""
    return max(-limit, min(limit, value))


def page_prior(
    thinking_map: graph.ThinkingMap, diagnosis: Diagnosis | None = None, lines: Sequence[StudentLine] | None = None
) -> tuple[float, tuple[PageFeature, ...]]:
    """G0 = clamp(sum(page features), -2, +2), from confirmed page evidence only (spec 9.2). Unknown contributes 0,
    and unfinished work, legibility, crossed-out quantity, speed and language are never features.
    diagnosis: the first break's diagnosis, for the supported-cause and same-bug features (none without it).
    lines: the lines as checked (unreadable ones without text), for diagnosing later breaks; default the notebook."""
    attempt = thinking_map.attempt
    features: list[PageFeature] = []
    # "Supported" means diagnosis settled the cause (its stop rule held); a tentative top hypothesis is not enough.
    cause = diagnosis.address.cause if diagnosis is not None else Cause.UNKNOWN
    if cause is Cause.SLIP:
        features.append(PageFeature.SUPPORTED_SLIP)
    elif cause in (Cause.WRONG_RULE, Cause.MISCONCEPTION):
        features.append(PageFeature.SUPPORTED_WRONG_RULE)
    if _visible_self_check(thinking_map):
        features.append(PageFeature.VISIBLE_SELF_CHECK)
    crossed = [line for line in attempt.lines if line.status is LineStatus.CROSSED_OUT]
    if attempt.first_break is not None and any(line.local_status is LocalStatus.VALID for line in crossed):
        features.append(PageFeature.VALID_ROUTE_ABANDONED)
    if attempt.first_break is None and any(line.local_status is LocalStatus.INVALID for line in crossed):
        features.append(PageFeature.SELF_CORRECTION)
    if attempt.independent_breaks:
        features.append(PageFeature.MULTIPLE_BREAKS)
        if _same_bug_repeated(thinking_map, diagnosis, lines if lines is not None else thinking_map.lines):
            features.append(PageFeature.SAME_BUG_REPEATED)
    return clamp(sum(PAGE_WEIGHTS[feature] for feature in features), PRIOR_LIMIT), tuple(features)


def _visible_self_check(thinking_map: graph.ThinkingMap) -> bool:
    """A self-check the student wrote: a locally valid arithmetic line (not crossed out, not unreadable) with a side
    equal to one side of the question's equation at a value they wrote earlier, e.g. "6² = 6·6" after "x = 6"."""
    question = parse_question(thinking_map.question)
    if question.variable is None or question.sides is None:
        return False
    written: list[Any] = []  # values the student wrote for the unknown so far, in page order
    for line in thinking_map.lines:
        statement = _parsed(line.text)
        if statement is None or line.id in thinking_map.unreadable:
            continue
        check = thinking_map.attempt.line(line.id)
        arithmetic_ok = check.kind is CheckKind.ARITHMETIC and check.local_status is LocalStatus.VALID
        if written and arithmetic_ok and line.status is not LineStatus.CROSSED_OUT:
            targets = [side.subs(question.variable, value) for value in written for side in question.sides]
            parts = [part for clause in statement.clauses for options in clause.parts for part in options]
            if any(_same_number(part, target) for part in parts for target in targets):
                return True
        written += [value for clause in statement.clauses if len(clause.parts) >= 2 and clause.parts[0] == (question.variable,)
                    for value in clause.parts[-1] if getattr(value, "is_number", False)]  # fmt: skip
    return False


def _parsed(text: str) -> Any:
    """The safe parser's reading of a line, or None outside its grammar (never eval or sympify)."""
    try:
        return parse_statement(text)
    except UnsupportedSyntax:
        return None


def _same_number(left: Any, right: Any) -> bool:
    """Whether two exact numbers are equal (both must be numbers; an expression in a letter never matches)."""
    if not (getattr(left, "is_number", False) and getattr(right, "is_number", False)):
        return False
    return bool((left - right).equals(0))


def _same_bug_repeated(thinking_map: graph.ThinkingMap, diagnosis: Diagnosis | None, lines: Sequence[StudentLine]) -> bool:
    """Whether the library rule that reproduces the first break also reproduces an independent break (library-only,
    no model call). Each later break is diagnosed as if it were first, so its rule is run at the page's last safe
    checkpoint: a weak signal, as the specification's -0.5 says."""
    bug_id = _reproduced_bug(diagnosis)
    if bug_id is None:
        return False
    attempt = thinking_map.attempt
    for edge_id in attempt.independent_breaks:
        later = diagnose(thinking_map.question, lines, replace(attempt, first_break=edge_id))
        if _reproduced_bug(later) == bug_id:
            return True
    return False


def score_event(
    learner: Learner,
    action_id: str,
    event: GripEvent,
    note: str = "",
    *,
    substantive: bool = True,
    failed: bool | None = None,
    succeeded: bool | None = None,
) -> Learner:
    """Add one event to the ledger and move Grip, unless this action ID has already been scored (no double credit).
    The regime is recomputed only after a substantive response. failed/succeeded override what the weight implies,
    for zero-weight outcomes such as a missed tap (a failed attempt) or a right concrete answer (progress)."""
    if any(entry.action_id == action_id for entry in learner.ledger):
        return learner
    delta = GRIP_DELTAS[event]
    grip = clamp(learner.grip + delta, GRIP_LIMIT)
    failed = event in _FAILURES if failed is None else failed
    succeeded = delta > 0 if succeeded is None else succeeded
    failures = learner.consecutive_failures + 1 if failed else (0 if succeeded else learner.consecutive_failures)
    learner = replace(learner, grip=grip, consecutive_failures=failures,
                      independent_evidence=learner.independent_evidence or event in _INDEPENDENT)  # fmt: skip
    regime = learner.regime
    if substantive:
        regime = next_regime(regime, grip, failed=failed, progressed=delta > 0, independent=learner.independent_evidence,
                             consecutive_failures=failures)  # fmt: skip
    entry = LedgerEntry(action_id, event, delta, grip, regime, note)
    return replace(learner, regime=regime, ledger=learner.ledger + (entry,))


def next_regime(
    regime: Regime, grip: float, *, failed: bool, progressed: bool, independent: bool, consecutive_failures: int
) -> Regime:
    """The regime after one substantive response, with hysteresis (spec 9.3): FAST is entered at G >= 4 and left at
    G <= 1 or on a new failure; STUCK is entered at G <= -2 with a failure, or after two failures in a row, and left
    only at G >= 1 with demonstrated progress. A regime that was just left is not re-entered in the same step."""
    if regime is Regime.FAST:
        if grip > FAST_EXIT and not failed:
            return Regime.FAST
        regime = Regime.WORKING
    elif regime is Regime.STUCK:
        if grip >= STUCK_EXIT and progressed:
            return Regime.WORKING
        return Regime.STUCK
    if (grip <= STUCK_ENTRY and failed) or consecutive_failures >= FAILS_IN_A_ROW_FOR_STUCK:
        return Regime.STUCK
    if grip >= FAST_ENTRY and independent and not failed:
        return Regime.FAST
    return regime


# The tutor's state. Everything is frozen: each event makes a new state and the session commits it atomically.


class Location(StrEnum):
    """How the break was found: the student's tick on the broken card, a tap with or without a hint, or a reveal."""

    CARD = "card"
    NO_HINT = "no_hint"
    HINT = "hint"
    REVEALED = "revealed"
    TWIN = "twin"  # the break is in the student's own twin lines, off the map: nothing to tap, no credit either way
    REPLAY = "replay"  # UI redesign B: a new error in a replay line, marked on that line: nothing to tap, no credit


class Result(StrEnum):
    """How the student's response to the last move turned out."""

    DONE = "done"  # answered, nothing to judge (a card, confidence, an acknowledged worked example)
    CORRECT = "correct"
    WRONG = "wrong"
    SAME_BUG = "same_bug"
    NEW_BREAK = "new_break"
    SOLVED = "solved"
    SCORED = "scored"  # an explanation was scored (the score is in detail)
    SKIPPED = "skipped"
    DONT_KNOW = "dont_know"
    ANOTHER_WAY = "another_way"


class StopReason(StrEnum):
    """Why tutoring ended before or instead of the card."""

    STUDENT = "student"  # the student stopped
    BUDGET = "budget"  # the substantive-move budget was spent
    LADDER_DONE = "ladder_done"  # no help left for this break (after worked and faded practice)
    REVEALED = "revealed"  # the student confirmed the solution reveal


class InputKind(StrEnum):
    """What a move expects back."""

    CARDS = "cards"  # card replies on the map
    CONFIDENCE = "confidence"  # 1-5 or skip
    NODE = "node"  # tap a card
    CHOICE = "choice"  # an option ID, with optional words
    LINES = "lines"  # typed lines (replay, faded and unseen twins)
    TEXT = "text"  # an explanation in the student's words
    ACK = "ack"  # acknowledge a worked example
    NONE = "none"  # the card: nothing more to answer


@dataclass(frozen=True)
class Last:
    """The last resolved move and how it turned out; the policy reads this to choose what comes next."""

    move: MoveType
    result: Result
    detail: str = ""


@dataclass(frozen=True)
class BreakState:
    """The break being worked on: where it is, its diagnosis (server-only) and the help already tried for it."""

    index: int  # 1 for the original break; a new independent break during replay gets the next number
    branch: Branch | None  # None: a break in the student's twin lines (spec 10: Twin -> Discover on a new error)
    edge_id: str
    line_id: str
    node_id: str | None
    diagnosis: Diagnosis | None
    bug_id: str | None  # the library rule that reproduces the break, if one does
    located: Location | None = None
    locate_level: int = 0
    probes_asked: tuple[str, ...] = ()
    rule_shown: bool = False  # the student gave the key answer or noticed the conflict
    tried: tuple[str, ...] = ()  # strategies used for this break, e.g. "counterexample", "represent:zero_groups"
    failed_at_rung: Mapping[int, int] = MappingProxyType({})
    used_example: bool = False  # a worked or faded twin was shown for this break
    repaired: bool = False
    variable: str | None = None  # a twin break's unknown (twins may use another letter); None: the question's
    question: str | None = None  # a twin break's question; None: the original question


@dataclass(frozen=True)
class HelpRecord:
    """UI part B follow-up: one help the student went through, for the card's "What helped": its kind (probe,
    counterexample, picture, worked, faded) and the key of its line in the help_steps wording. Never an answer."""

    kind: str
    key: str


@dataclass(frozen=True)
class WrongLine:
    """UI redesign B: the last replay line the student typed, when it did not hold, kept for the view until they type
    the next one. bug_id names the library rule that reproduces it (its named wording explains the line). After a new
    error, hint is the wording key of one inline hint ("run_your_rule.ID", "represent.NAME" or "replay_fix.hint"), with
    its approved facts and the representation's visual. Also holds an unfinished line (true, but the unknown is still
    on the right side), with bug_id None and the hint "replay_fix.unfinished_hint"."""

    line_id: str
    text: str
    bug_id: str | None
    hint: str | None = None
    hint_facts: Mapping[str, str] = MappingProxyType({})
    visual: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class Move:
    """One move, server-side. Only move_view's projection reaches the student; answer, probe and twin stay here."""

    id: str
    type: MoveType
    phase: Phase
    rule: str  # the policy rule that chose it (for the inspector)
    substantive: bool
    input: InputKind
    rung: int | None = None
    target_node: str | None = None
    wording: str = ""  # the templates key
    facts: Mapping[str, str] = MappingProxyType({})  # approved facts the wording may use
    options: tuple[str, ...] = ()
    nodes: tuple[str, ...] = ()  # the cards that ask (map) or can be tapped (locate)
    answer: str | None = None  # private key
    probe: Probe | None = None
    twin: twins.Twin | None = None
    visual: Mapping[str, Any] | None = None  # a structured representation payload; drawing it is M6
    strategy: str | None = None
    actions: tuple[str, ...] = ("stop",)


@dataclass(frozen=True)
class Decision:
    """What select_next_move chose: a move type, its phase and rung, the rule behind it and its parameters."""

    type: MoveType
    phase: Phase
    rule: str
    rung: int | None = None
    strategy: str | None = None
    params: Mapping[str, Any] = MappingProxyType({})


@dataclass(frozen=True)
class ModelCall:
    """One model call the tutor made, for the inspector: what for, which model, how many requests, how long."""

    purpose: str  # "diagnosis", "twin diagnosis" or "rubric"
    model: str
    requests: int
    latency_ms: int


@dataclass(frozen=True)
class ModelAccess:
    """The session's text model, given only while the session's call budget allows another call."""

    provider: LLMProvider
    text_model: str


@dataclass(frozen=True)
class TutorState:
    """Server-only tutoring state for one problem."""

    question: str
    variable: str
    route: AttemptRoute
    seed: int
    learner: Learner
    model_budget: int  # max_model_calls_per_session from config.yaml (D3)
    model_calls: int = 0  # model requests the tutor made (diagnosis and rubric)
    active_break: BreakState | None = None
    closed_breaks: tuple[BreakState, ...] = ()
    pending: Move | None = None
    last: Last | None = None
    move_count: int = 0
    trace: tuple[MoveType, ...] = ()  # every move offered, in order
    confidence: int | None = None
    confidence_asked: bool = False
    worked: twins.Twin | None = None
    faded: twins.Twin | None = None
    diagnostic: twins.Twin | None = None
    twin_status: twins.TwinStatus | None = None
    explanation: str | None = None  # the student's own words, kept verbatim for the card
    explanation_score: rubric.Score | None = None  # best score so far
    original_solved: bool = False
    solved_lines: tuple[str, ...] = ()
    replay_attempts: tuple[graph.Replay, ...] = ()  # earlier replay branches, kept as evidence
    replays_opened: int = 0
    revealed: bool = False
    candidate_disclosed: bool = False  # M7: a move named an answer value the student had not written (guards.py)
    reveal_pending: bool = False
    interrupted: Move | None = None  # the move a reveal request interrupted, restored on cancel
    stop_reason: StopReason | None = None
    interpretation_edits: int = 0  # "Not quite" and rejected revisions: their own bounded counter (graph caps each card at 2)
    revised_words: Mapping[str, str] = MappingProxyType({})
    unavailable: tuple[str, ...] = ()  # moves or strategies that could not be built (no counterexample, no twin)
    model_log: tuple[ModelCall, ...] = ()  # every model call the tutor made, in order (inspector metadata)
    wrong_line: WrongLine | None = None  # UI redesign B: the last replay line, when it did not hold (view only)
    inline_hints: tuple[str, ...] = ()  # UI redesign B: hints shown under a wrong replay line, for the card's help line
    help_log: tuple[HelpRecord, ...] = ()  # UI part B follow-up: help moves answered and replay hints shown, in order
    unfinished_line: WrongLine | None = None  # pre-freeze fix: the last replay line, when it holds but is no answer yet


@dataclass(frozen=True)
class Step:
    """What the session commits after the tutor has handled an event: the tutor state, the map, phase and move."""

    tutor: TutorState
    thinking_map: graph.ThinkingMap
    phase: Phase
    pending_move: PendingMove | None


# Wording (templates.yaml, moves: section). Templates use only a move's approved facts; no model call (D2).


class _Text(BaseModel):
    """One piece of wording in both languages."""

    model_config = ConfigDict(extra="forbid")

    english: str = Field(min_length=1)
    hinglish: str = Field(min_length=1)


class _Choice(BaseModel):
    """A move's question and the label of each option ID."""

    model_config = ConfigDict(extra="forbid")

    text: _Text
    options: dict[str, _Text] = {}


class MoveTemplates(BaseModel):
    """The validated moves: section of templates.yaml."""

    model_config = ConfigDict(extra="forbid")

    common: dict[str, _Text]
    moves: dict[str, _Choice]
    probes: dict[str, _Choice]
    run_your_rule: dict[str, _Choice]
    represent: dict[str, _Choice]
    step_down: dict[str, _Choice]
    stages: dict[str, _Text]
    causes: dict[str, _Text]
    open_issues: dict[str, _Text]
    card: dict[str, _Text]
    # M6 part 3 (D46): the line after a probe or counterexample answer, by what the answer shows; and, once the answer
    # found the key fact, the invalid operation named per library entry. Optional, so older wording still loads.
    feedback: dict[str, _Text] = {}
    named: dict[str, _Text] = {}
    # UI redesign B: wording for a replay line that did not hold (line: the plain explanation, hint: the plain hint,
    # again: the replay's question after it), and one "How to avoid this next time" tip per library entry that can
    # apply, for the card. Optional, so older wording still loads.
    replay_fix: dict[str, _Choice] = {}
    tips: dict[str, _Text] = {}
    # UI part B follow-up: one short line per help step on the card ("What helped"), by kind and what the answer showed.
    help_steps: dict[str, _Text] = {}


@lru_cache(maxsize=1)
def load_move_templates() -> MoveTemplates:
    """The moves: section of templates.yaml, validated once."""
    return MoveTemplates.model_validate(graph.load_templates().moves)


def say(text: _Text, language: Language, facts: Mapping[str, str]) -> str:
    """Wording in the session's language with {name} placeholders filled from approved facts (plain replacement)."""
    words: str = getattr(text, language)
    for name, value in facts.items():
        words = words.replace("{" + name + "}", value)
    return words


# Per-mistake help data, loaded from data/misconceptions.yaml (each entry's counterexample options and answer, and the
# top-level representations) and checked against its wording in templates.yaml. tutor.py holds nothing specific to
# one mistake. Private answers stay here, server-side, and never reach the student view or the inspector.


class HelpDataError(ValueError):
    """The help data does not fit its wording: missing wording, different option IDs, or an answer not among them."""


@dataclass(frozen=True)
class Representation:
    """A concrete representation: its optional structured visual payload (drawn by the frontend), option IDs and
    private answer."""

    visual: Mapping[str, Any] | None
    options: tuple[str, ...]
    answer: str


def _check_help(name: str, options: Sequence[str], answer: str | None, wording: _Choice | None) -> None:
    """Help data must have wording with exactly its option IDs, at least two options, and an answer among them."""
    if wording is None:
        raise HelpDataError(f"{name}: no wording in templates.yaml")
    if len(options) < 2 or len(set(options)) != len(options) or set(options) != set(wording.options):
        raise HelpDataError(f"{name}: option IDs differ from the wording's")
    if answer not in options:
        raise HelpDataError(f"{name}: the answer is not one of the options")


@lru_cache(maxsize=1)
def load_representations() -> Mapping[str, Representation]:
    """The library's representations, each checked against its templates.yaml wording."""
    worded = load_move_templates().represent
    loaded: dict[str, Representation] = {}
    for name, spec in load_library().representations.items():
        _check_help(f"representation {name}", spec.options, spec.answer, worded.get(name))
        visual = MappingProxyType(dict(spec.visual)) if spec.visual is not None else None
        loaded[name] = Representation(visual, tuple(spec.options), spec.answer)
    return MappingProxyType(loaded)


@lru_cache(maxsize=1)
def load_counterexample_keys() -> Mapping[str, tuple[tuple[str, ...], str]]:
    """Each library entry's "run your rule" option IDs and private answer (the option that notices the conflict),
    checked against its templates.yaml wording. Entries without options get no counterexample move."""
    worded = load_move_templates().run_your_rule
    keys: dict[str, tuple[tuple[str, ...], str]] = {}
    for entry in load_library().entries:
        spec = entry.counterexample
        if not spec.options and spec.answer is None:
            continue
        _check_help(f"counterexample {entry.id}", spec.options, spec.answer, worded.get(entry.id))
        assert spec.answer is not None  # checked above
        keys[entry.id] = (tuple(spec.options), spec.answer)
    return MappingProxyType(keys)


# Attempt routing (spec 7.6) and the cards to ask (spec 9.4 table: 1-3 relevant nodes).


# A correct final answer: exactly the reference roots (CORRECT), or the asked AP term or probability (VERIFIED).
_CORRECT_FINAL = frozenset({Relation.CORRECT, Relation.VERIFIED})


def attempt_route(thinking_map: graph.ThinkingMap) -> AttemptRoute:
    """How the verified attempt is routed. A route never comes from a scenario ID, a name or an image."""
    attempt = thinking_map.attempt
    if attempt.question_kind is QuestionKind.UNSUPPORTED:
        return AttemptRoute.UNSUPPORTED
    active = [line for line in attempt.lines if line.status is LineStatus.ACTIVE]
    if attempt.first_break is not None:
        if len(active) == 1:
            return AttemptRoute.ONLY_ANSWER
        return AttemptRoute.CORRECT_ANSWER_TRAP if attempt.final.status in _CORRECT_FINAL else AttemptRoute.DIAGNOSE
    if attempt.final.status in _CORRECT_FINAL:
        return AttemptRoute.CORRECT
    if any(line.global_status is GlobalStatus.UNVERIFIED for line in active) or thinking_map.unreadable:
        return AttemptRoute.MISSING_OR_UNCERTAIN
    return AttemptRoute.PARTIAL_VALID


def _node_of(thinking_map: graph.ThinkingMap, line_id: str) -> str | None:
    """The original or replay node holding a line."""
    nodes = thinking_map.nodes + (thinking_map.replay.nodes if thinking_map.replay is not None else ())
    return next((node.id for node in nodes if any(line.id == line_id for line in node.lines)), None)


def cards_to_ask(state: TutorState | None, thinking_map: graph.ThinkingMap) -> tuple[str, ...]:
    """The 1-3 most informative cards for the regime: the broken card, then the cards its line was built from, then
    the steps built on it (FAST: only the broken card; STUCK: one card). Without a break: operation cards first."""
    with_intent = [node for node in thinking_map.nodes if node.id in thinking_map.intents]
    regime = state.learner.regime if state is not None else Regime.WORKING
    limit = CARDS_PER_REGIME[regime]
    broken = next((edge for edge in thinking_map.edges if edge.id == thinking_map.attempt.first_break), None)
    if broken is None:
        ordered = [node.id for node in with_intent if node.kind is graph.NodeKind.OPERATION or node.kind is graph.NodeKind.FINAL]
        ordered += [node.id for node in with_intent if node.id not in ordered]
        return tuple(ordered[:limit])
    by_id = {node.id: node for node in thinking_map.nodes}
    first = broken.node_id
    inputs = [node_id for node_id in by_id[first].depends_on] if first in by_id else []
    after = [node.id for node in thinking_map.nodes if first in node.depends_on]
    ordered = [node_id for node_id in dict.fromkeys([first, *inputs, *after]) if node_id in thinking_map.intents]
    return tuple(ordered[:limit])


def _asking(thinking_map: graph.ThinkingMap, cards: Sequence[str]) -> list[str]:
    """The cards among these whose question is still open."""
    return [node_id for node_id in cards if (intent := thinking_map.intents.get(node_id)) is not None and intent.ask is not None]


# Starting a problem.


def start(
    thinking_map: graph.ThinkingMap,
    *,
    model_budget: int,
    models: ModelAccess | None = None,
    maths_repairs: Sequence[tuple[str, str]] = (),
) -> Step:
    """Start tutoring a confirmed map: route it, open the original break (diagnosis, one model call at most), set
    the page prior (after diagnosis, which the supported-cause features need), score any verified self-catch from
    the Confirm screen, and choose the first move."""
    question_model = parse_question(thinking_map.question)
    state = TutorState(
        question=thinking_map.question,
        variable=str(question_model.variable) if question_model.variable is not None else "x",
        route=attempt_route(thinking_map),
        seed=zlib.crc32(thinking_map.question.encode("utf-8")),  # a seeded tie-break that replays identically
        learner=Learner(grip=0.0),
        model_budget=model_budget,
    )
    lines = _checked_lines(thinking_map)
    if thinking_map.attempt.first_break is not None:
        state = _open_break(state, thinking_map, lines, thinking_map.attempt, Branch.ORIGINAL, models)
    prior, features = page_prior(thinking_map, state.active_break.diagnosis if state.active_break else None, lines)
    state = replace(state, learner=replace(state.learner, grip=prior, page_prior=prior, page_features=features))
    state = _score_self_catch(state, thinking_map, maths_repairs)
    return advance(state, thinking_map, models)


def _checked_lines(thinking_map: graph.ThinkingMap) -> tuple[StudentLine, ...]:
    """The notebook as the verifier checked it: an unreadable line has no text, so nothing is read into it."""
    return tuple(replace(line, text="") if line.id in thinking_map.unreadable else line for line in thinking_map.lines)


def _score_self_catch(state: TutorState, thinking_map: graph.ThinkingMap, repairs: Sequence[tuple[str, str]]) -> TutorState:
    """+3 for a genuine self-catch on the Confirm screen: the repair is on the first break's line and, verified in
    place of the written line, removes that break. Transcription corrections never earn anything."""
    brk = state.active_break
    if brk is None or brk.branch is not Branch.ORIGINAL:
        return state
    for line_id, text in repairs:
        if line_id != brk.line_id:
            continue
        repaired = tuple(replace(line, text=text) if line.id == line_id else line for line in thinking_map.lines)
        result = verify_attempt(thinking_map.question, repaired)
        if result.first_break != thinking_map.attempt.first_break:
            learner = score_event(state.learner, f"self-catch:{line_id}", GripEvent.SELF_CATCH, "verified repair on the Confirm screen")
            return replace(state, learner=learner, active_break=replace(brk, repaired=True, located=Location.NO_HINT))
    return state


def _open_break(
    state: TutorState,
    thinking_map: graph.ThinkingMap,
    lines: Sequence[StudentLine],
    result: AttemptResult,
    branch: Branch,
    models: ModelAccess | None,
) -> TutorState:
    """Diagnose the first break of these lines and make it the active break. The model proposes hypotheses only when
    the budget allows; otherwise diagnosis uses the library alone (its deterministic fallback)."""
    provider, model_id = _provider(state, models)
    before, started = (provider.calls_made if provider is not None else 0), time.monotonic()
    diagnosis = diagnose(state.question, lines, result, provider=provider, model_id=model_id)
    calls = (provider.calls_made - before) if provider is not None else 0
    return _set_break(_logged(state, "diagnosis", model_id, calls, started), thinking_map, result, diagnosis, branch)


def _set_break(state: TutorState, thinking_map: graph.ThinkingMap, result: AttemptResult, diagnosis: Diagnosis | None, branch: Branch) -> TutorState:
    """Make the first break of a result the active break; any earlier break is closed and kept for the card."""
    if result.first_break is None:
        return state
    line_id = result.first_break.split("->")[-1]
    index = (state.active_break.index if state.active_break is not None else len(state.closed_breaks)) + 1
    closed = state.closed_breaks + ((state.active_break,) if state.active_break is not None else ())
    brk = BreakState(
        index=index,
        branch=branch,
        edge_id=result.first_break,
        line_id=line_id,
        node_id=_node_of(thinking_map, line_id),
        diagnosis=diagnosis,
        bug_id=_reproduced_bug(diagnosis),
    )
    learner = replace(state.learner, rung=0, consecutive_failures=0)
    return replace(state, active_break=brk, closed_breaks=closed, learner=learner)


def _reproduced_bug(diagnosis: Diagnosis | None) -> str | None:
    """The library rule whose reproduction matches the break, highest weight first; None if no rule reproduces."""
    if diagnosis is None:
        return None
    for hypothesis, _ in diagnosis.ranked():
        if hypothesis.bug_id and hypothesis.reproduction.status is ReproductionStatus.REPRODUCED:
            return hypothesis.bug_id
    return None


def _logged(state: TutorState, purpose: str, model_id: str | None, calls: int, started: float) -> TutorState:
    """Count the requests a model call made against the tutor's budget and log it for the inspector (only when a
    request was actually sent)."""
    if calls <= 0 or model_id is None:
        return state
    entry = ModelCall(purpose, model_id, calls, round((time.monotonic() - started) * 1000))
    return replace(state, model_calls=state.model_calls + calls, model_log=state.model_log + (entry,))


def _provider(state: TutorState, models: ModelAccess | None) -> tuple[LLMProvider | None, str | None]:
    """The provider and model ID if the tutor's own count and the session budget allow another call, else None."""
    if models is None or state.model_calls >= state.model_budget:
        return None, None
    return models.provider, models.text_model


# The policy: a pure function of the state and the map (spec 10). No model call, no randomness, no side effects.


def select_next_move(state: TutorState, thinking_map: graph.ThinkingMap) -> Decision:
    """Choose the next move. Global rules come first (stop, reveal confirmation, the 3-skip choice, the budget), then
    the state machine: Map -> Discover -> Probe -> Repair/Ladder -> Replay -> Explain -> Twin -> Card."""
    if state.stop_reason is not None:
        return Decision(MoveType.HONEST_STOP, Phase.HONEST_STOP, f"stopped: {state.stop_reason.value}")
    if state.reveal_pending:
        return Decision(MoveType.OFFER_CHOICE, _phase_of(state), "a solution reveal needs a separate confirmation", params={"kind": "reveal"})
    if state.learner.engagement >= SKIPS_BEFORE_CHOICE:
        return Decision(MoveType.OFFER_CHOICE, _phase_of(state), "three skips or unknown replies in a row: offer a choice or exit", params={"kind": "choice"})
    decision = _flow(state, thinking_map)
    if _is_substantive(decision.type) and state.learner.substantive_turns >= MAX_SUBSTANTIVE_MOVES:
        return Decision(MoveType.HONEST_STOP, Phase.HONEST_STOP, "substantive-move budget spent", params={"reason": StopReason.BUDGET.value})
    return decision


def _phase_of(state: TutorState) -> Phase:
    """The phase of the open move, or MAP before any move."""
    return state.pending.phase if state.pending is not None else Phase.MAP


def _flow(state: TutorState, thinking_map: graph.ThinkingMap) -> Decision:
    """The state machine, read from the last resolved move and how it turned out."""
    last = state.last
    if last is None or last.move in (MoveType.CONFIRM_INTENT, MoveType.CONFIRM_REVISION):
        cards = _asking(thinking_map, cards_to_ask(state, thinking_map))
        if cards:
            waiting = any(thinking_map.intents[node_id].proposal is not None for node_id in cards)
            phase = Phase.REINTERPRET if waiting else Phase.MAP
            return Decision(MoveType.CONFIRM_INTENT, phase, "confirm the 1-3 most informative cards", params={"cards": tuple(cards)})
        return _after_map(state)
    if last.move is MoveType.CONFIDENCE:
        return _discover(state)
    if last.move in (MoveType.LOCATE_L1, MoveType.LOCATE_L2):
        return _discover(state)
    if last.move is MoveType.PROBE:
        return _probe_or_repair(state)
    if last.move in (MoveType.RUN_YOUR_RULE, MoveType.REPRESENT, MoveType.STEP_DOWN):
        if last.result is Result.CORRECT:
            return _back_to_work(state, "help worked: back to the student's own work")
        if last.move is MoveType.STEP_DOWN and last.result is Result.WRONG and (step := _next_step_down(state)) is not None:
            return step
        return _ladder_or_stop(state, "help did not land yet: next rung")
    if last.move is MoveType.WORKED_TWIN:
        if state.active_break is not None and "faded" not in state.active_break.tried:
            return Decision(MoveType.FADED_TWIN, Phase.LADDER, "worked -> faded -> yours", rung=5, strategy="faded")
        return _back_to_work(state, "worked example seen: back to the original")
    if last.move is MoveType.FADED_TWIN:
        if last.result is Result.CORRECT:
            return _back_to_work(state, "faded practice done: return to the original")
        return _ladder_or_stop(state, "faded practice not yet right")
    if last.move is MoveType.REPLAY:
        if last.result is Result.SOLVED:
            return Decision(MoveType.EXPLAIN_WHY, Phase.EXPLAIN, "original complete: ask for the rule in the student's words")
        if last.result is Result.NEW_BREAK:
            # UI redesign B (owner's decision): a new error found during the fix keeps the student in the replay. The
            # line is marked with one explanation and one hint, and the next line is asked for again: no locate move
            # and no probes for it. Repeating the same rule still goes to the help ladder (below).
            return Decision(MoveType.REPLAY, Phase.REPLAY, "a new error in the replay: explain the line, one hint, ask again",
                            rung=state.learner.rung, params={"again": True})  # fmt: skip
        return _ladder_or_stop(state, "the same rule came back in the replay: change the help")
    if last.move is MoveType.EXPLAIN_WHY:
        return _after_explanation(state, last)
    if last.move is MoveType.TWIN:
        if last.result is Result.SAME_BUG:
            return _ladder_or_stop(state, "the unseen twin repeats the rule")
        if last.result is Result.NEW_BREAK:
            return _discover(state)  # spec 10: Twin -> Discover on a new error
        return Decision(MoveType.CARD, Phase.CARD, "transfer checked: show the card")
    return _after_map(state)


def _after_map(state: TutorState) -> Decision:
    """The cards are answered: route the attempt (spec 7.6)."""
    route = state.route
    if route is AttemptRoute.CORRECT:
        return Decision(MoveType.CARD, Phase.CARD, "verified correct original: confirm valid work, no invented mistake")
    if route is AttemptRoute.UNSUPPORTED:
        return Decision(MoveType.CARD, Phase.CARD, "no reliable verifier for this question: state the limit")
    if route in (AttemptRoute.PARTIAL_VALID, AttemptRoute.MISSING_OR_UNCERTAIN, AttemptRoute.ONLY_ANSWER) or state.active_break is None:
        return Decision(MoveType.REPLAY, Phase.REPLAY, "no error to claim: continue from the last safe point", rung=0, strategy="scaffold")
    if state.active_break.repaired and not state.original_solved:
        # Spec 9.4: skip redundant discovery when the student already identified it (a verified self-catch).
        return _back_to_work(state, "the student already found and repaired this break: skip discovery, replay to confirm")
    if not state.confidence_asked:
        return Decision(MoveType.CONFIDENCE, Phase.DISCOVER, "optional confidence tap before the Breaking Point")
    return _discover(state)


def _discover(state: TutorState) -> Decision:
    """Discover: skip the location game when the tick already identified the broken card; otherwise locate with a
    region hint as soon as the regime or a low confidence tap calls for it, and reveal after the bounded attempts."""
    brk = state.active_break
    if brk is None:
        return _after_map(state)
    if brk.repaired and not state.original_solved:
        return _back_to_work(state, "already repaired by the student: replay to confirm")
    if brk.located is not None:
        return _probe_or_repair(state)
    level = brk.locate_level or (2 if state.learner.regime is Regime.STUCK or (state.confidence or 5) <= LOW_CONFIDENCE else 1)
    move = MoveType.LOCATE_L1 if level == 1 else MoveType.LOCATE_L2
    return Decision(move, Phase.DISCOVER, "invite the student to find where it changes", rung=1, params={"level": level})


def _probe_or_repair(state: TutorState) -> Decision:
    """Diagnose with the probe of highest EIG until the cause is supported, the student has shown the rule, or the
    regime's probe budget is spent; then repair."""
    brk = state.active_break
    assert brk is not None
    diagnosis = brk.diagnosis
    limit = PROBES_PER_BREAK[state.learner.regime]
    if diagnosis is not None and not brk.rule_shown and len(brk.probes_asked) < limit and not should_stop_probing(diagnosis, limit - len(brk.probes_asked)):
        choice = select_probe(diagnosis, _eligible_probes(state, diagnosis), asked=brk.probes_asked)
        if choice is not None:
            return Decision(MoveType.PROBE, Phase.PROBE, f"highest EIG ({choice.eig:.3f} bits)", rung=2, params={"probe": choice.probe.id})
    return _repair(state)


def _eligible_probes(state: TutorState, diagnosis: Diagnosis) -> tuple[Probe, ...]:
    """Probes that have student wording; STUCK keeps low-burden ones, and a low confidence tap prefers burden 1."""
    worded = load_move_templates().probes
    probes = tuple(probe for probe in candidate_probes(diagnosis) if probe.id in worded)
    if state.learner.regime is Regime.STUCK:
        probes = tuple(probe for probe in probes if probe.burden <= STUCK_MAX_BURDEN)
    if state.confidence is not None and state.confidence <= LOW_CONFIDENCE and any(probe.burden == 1 for probe in probes):
        probes = tuple(probe for probe in probes if probe.burden == 1)
    return probes


def _repair(state: TutorState) -> Decision:
    """Cause-specific repair (spec 9.4): the student showed the rule or a slip is supported -> replay with a minimal
    nudge; a wrong rule -> run your rule (counterexample); otherwise the next rung of the ladder."""
    brk = state.active_break
    assert brk is not None
    cause = _cause(brk)
    if brk.rule_shown or (cause is Cause.SLIP and not brk.failed_at_rung):
        return _back_to_work(state, "evidence supports a repair: minimal nudge, then replay")
    return _ladder_or_stop(state, f"cause {cause.value}: choose the next help")


def _cause(brk: BreakState) -> Cause:
    """The settled cause, else the top hypothesis's cause; UNKNOWN without a diagnosis."""
    if brk.diagnosis is None:
        return Cause.UNKNOWN
    if brk.diagnosis.address.cause is not Cause.UNKNOWN:
        return brk.diagnosis.address.cause
    return brk.diagnosis.ranked()[0][0].cause


def _back_to_work(state: TutorState, rule: str) -> Decision:
    """Return to the student's own work: replay the original, or (once it is solved) explain again."""
    if state.original_solved:
        return Decision(MoveType.EXPLAIN_WHY, Phase.EXPLAIN, rule + " (original already complete: explain)")
    return Decision(MoveType.REPLAY, Phase.REPLAY, rule, rung=state.learner.rung)


def _ladder_or_stop(state: TutorState, rule: str) -> Decision:
    """The next help on the ladder, or an honest stop when none is left (spec 9.4: after worked and faded practice)."""
    decision = ladder_next(state)
    if decision is None:
        return Decision(MoveType.HONEST_STOP, Phase.HONEST_STOP, rule + "; no help left", params={"reason": StopReason.LADDER_DONE.value})
    return decision


def ladder_next(state: TutorState) -> Decision | None:
    """The next untried help for the active break, by cause and regime. Not a linear checklist: R0-R2 are skipped
    once the cause is known, STUCK switches modality straight after a failure (one representation, then a worked
    example), and a rung with two failed attempts is passed over. None when nothing is left."""
    brk = state.active_break
    if brk is None:
        return None
    stuck = state.learner.regime is Regime.STUCK
    candidates: list[Decision] = []
    if brk.bug_id is not None and brk.bug_id in load_counterexample_keys():
        if not (stuck and state.learner.consecutive_failures > 0):
            candidates.append(Decision(MoveType.RUN_YOUR_RULE, Phase.REPAIR, "wrong rule: run it on a small counterexample", 3, "counterexample"))
    entry = _entry(brk.bug_id)
    tried_r4 = any(key.startswith(("represent:", "step_down:")) for key in brk.tried)
    for representation in entry.representations if entry is not None else ():
        if representation in load_representations():
            candidates.append(Decision(MoveType.REPRESENT, Phase.LADDER, "change representation", 4, f"represent:{representation}", {"representation": representation}))
    if not stuck and (step := _first_step_down(state)) is not None:
        candidates.append(step)
    candidates.append(Decision(MoveType.WORKED_TWIN, Phase.LADDER, "worked parallel example", 5, "worked"))
    for decision in candidates:
        if decision.strategy in brk.tried:
            continue
        if stuck and tried_r4 and decision.rung == 4:
            continue  # STUCK: one representation at most, then escalate
        if brk.failed_at_rung.get(decision.rung or 0, 0) >= MAX_FAILED_PER_RUNG:
            continue
        return decision
    return None


def _entry(bug_id: str | None) -> Any:
    """The library entry for a bug ID, or None."""
    if bug_id is None:
        return None
    try:
        return load_library().entry(bug_id)
    except KeyError:
        return None


def _chain_steps(bug_id: str | None) -> tuple[str, ...]:
    """The prerequisite steps that return to this bug, most advanced first (stepping down goes back along the chain)."""
    entry = _entry(bug_id)
    if entry is None:
        return ()
    worded = load_move_templates().step_down
    return tuple(step for step in reversed(entry.prerequisites) if step in worded)


def _first_step_down(state: TutorState) -> Decision | None:
    """The most advanced prerequisite not yet asked for this break."""
    brk = state.active_break
    steps = _chain_steps(brk.bug_id if brk else None)
    asked = {key.split(":", 1)[1] for key in (brk.tried if brk else ()) if key.startswith("step_down:")}
    for step in steps:
        if step not in asked:
            return Decision(MoveType.STEP_DOWN, Phase.LADDER, "step down to a prerequisite", 4, f"step_down:{step}", {"step": step})
    return None


def _next_step_down(state: TutorState) -> Decision | None:
    """After a missed prerequisite, the next more basic one, while the rung still has attempts left."""
    brk = state.active_break
    if brk is None or brk.failed_at_rung.get(4, 0) >= MAX_FAILED_PER_RUNG:
        return None
    return _first_step_down(state)


def _after_explanation(state: TutorState, last: Last) -> Decision:
    """Explain -> Twin when the rule is demonstrated or a test is useful (score 2 or 1, or an unsure grade, which gets
    one alternative demonstration instead of a penalty); Explain -> Ladder when a gap remains; after worked and
    faded practice, an honest stop instead of more of the same."""
    score = last.detail
    if (last.result is Result.SCORED and score in ("2", "1", rubric.UNKNOWN)) or last.result is Result.SKIPPED:
        if MoveType.TWIN.value in state.unavailable:
            return Decision(MoveType.CARD, Phase.CARD, "no verified twin for this rule: transfer not assessed")
        return Decision(MoveType.TWIN, Phase.TWIN, "explanation given or skipped: unseen diagnostic twin", params={"kind": "diagnostic"})
    brk = state.active_break
    if brk is not None and brk.used_example:
        return Decision(MoveType.HONEST_STOP, Phase.HONEST_STOP, "rule still unexplained after worked and faded practice", params={"reason": StopReason.LADDER_DONE.value})
    return _ladder_or_stop(state, "a gap remains in the explanation")


def _is_substantive(move: MoveType) -> bool:
    """Whether a move asks for substantive work and so uses the budget (intents, confidence, choices and the card do not)."""
    return move in _SUBSTANTIVE


_SUBSTANTIVE = frozenset(
    {
        MoveType.SELF_CHECK, MoveType.LOCATE_L1, MoveType.LOCATE_L2, MoveType.LOCATE_L3, MoveType.PROBE,
        MoveType.RUN_YOUR_RULE, MoveType.REPAIR_SLIP, MoveType.REPRESENT, MoveType.STEP_DOWN,
        MoveType.WORKED_TWIN, MoveType.FADED_TWIN, MoveType.REPLAY, MoveType.EXPLAIN_WHY, MoveType.TWIN,
    }
)  # fmt: skip


# Turning a decision into a move (deterministic code: counterexamples, twins, replay branches).


def advance(state: TutorState, thinking_map: graph.ThinkingMap, models: ModelAccess | None = None) -> Step:
    """Choose and build the next move. A strategy that turns out unavailable (no counterexample, no verified twin) is
    marked as tried and the policy chooses again, a bounded number of times; a deterministic stop ends it."""
    for _ in range(MAX_POLICY_STEPS):
        decision = select_next_move(state, thinking_map)
        state, thinking_map, move = _build(decision, state, thinking_map)
        if move is not None:
            return _offer(state, thinking_map, move)
        state = _mark_tried(state, decision.strategy or decision.type.value)
    decision = Decision(MoveType.HONEST_STOP, Phase.HONEST_STOP, "no move could be built")
    return _offer(state, thinking_map, _terminal_move(state, decision))


def _offer(state: TutorState, thinking_map: graph.ThinkingMap, move: Move) -> Step:
    """Record the move as pending, extend the trace and project the move for the session."""
    state = replace(state, pending=move, trace=state.trace + (move.type,))
    if not state.candidate_disclosed and _names_a_candidate(state, thinking_map):
        state = replace(state, candidate_disclosed=True)  # spec 11.2: independent repair is downgraded to assisted
    pending = PendingMove(id=move.id, type=move.type, target_node=move.target_node)
    return Step(state, thinking_map, move.phase, pending)


def _names_a_candidate(state: TutorState, thinking_map: graph.ThinkingMap) -> bool:
    """Whether the open move, as the student will see it, names an answer value they have not written: the
    answer-leak guard's assisted candidate (guards.py), checked on the same payload session.py screens."""
    key = guards.answer_key(thinking_map.question)
    view = move_view(state, thinking_map.language)
    if key is None or view is None or state.pending is None:
        return False
    texts = _student_texts(state, thinking_map)
    context = guards.context_for(key, texts, tuple(state.pending.facts.values()), state.revealed, thinking_map.language)
    _, records = guards.screen_payload({"move": view, **view_fields(state, thinking_map)}, context)
    return any(record.startswith(guards.GuardKind.ASSISTED_CANDIDATE.value) for record in records)


def _student_texts(state: TutorState, thinking_map: graph.ThinkingMap) -> list[str]:
    """The student's own text, as session.py gives it to the guard: the question, every written, replayed and typed
    line, their words after "Not quite" and their explanation. Model rewordings are not the student's text."""
    texts = [thinking_map.question, *(line.text for line in thinking_map.lines)]
    if thinking_map.replay is not None:
        texts += [line.text for line in thinking_map.replay.lines]
    for intent in thinking_map.intents.values():
        for version in intent.history:
            if version.student_words:
                texts.append(version.student_words)
            elif version.event == "INTENT_CORRECTED" and version.proposal:
                texts.append(version.proposal)
    texts += list(state.solved_lines)
    texts += [line.text for replay in state.replay_attempts for line in replay.lines]
    if state.explanation:
        texts.append(state.explanation)
    return texts


def _next_id(state: TutorState, kind: MoveType) -> tuple[TutorState, str]:
    """A fresh move ID: one per move, so an answer to an old move is refused as stale."""
    count = state.move_count + 1
    return replace(state, move_count=count), f"m{count}-{kind.value.lower()}"


def _variable_for(state: TutorState) -> str:
    """The unknown the wording names: a twin break's own letter, else the question's."""
    brk = state.active_break
    return brk.variable if brk is not None and brk.variable else state.variable


def _build(decision: Decision, state: TutorState, thinking_map: graph.ThinkingMap) -> tuple[TutorState, graph.ThinkingMap, Move | None]:
    """Build the move for a decision; the move is None if its content is unavailable."""
    templates = load_move_templates()
    facts = {"var": _variable_for(state)}
    kind = decision.type
    common = dict(phase=decision.phase, rule=decision.rule, substantive=_is_substantive(kind), rung=decision.rung, strategy=decision.strategy)
    if kind is MoveType.CONFIRM_INTENT:
        cards = tuple(decision.params.get("cards", ()))
        move_id = f"cards-{thinking_map.revision}"
        return state, thinking_map, Move(move_id, kind, input=InputKind.CARDS, nodes=cards, target_node=cards[0] if cards else None, **common)
    state, move_id = _next_id(state, kind)
    brk = state.active_break
    if kind is MoveType.CONFIDENCE:
        state = replace(state, confidence_asked=True)
        return state, thinking_map, Move(move_id, kind, input=InputKind.CONFIDENCE, wording="confidence", options=("1", "2", "3", "4", "5"), **common)
    if kind in (MoveType.LOCATE_L1, MoveType.LOCATE_L2):
        nodes = _locate_choices(thinking_map, brk, int(decision.params.get("level", 1)))
        if brk is None or brk.node_id is None or brk.node_id not in nodes:
            # Nothing sensible to tap: treat the location as revealed (no credit) and move on.
            return (replace(state, active_break=replace(brk, located=Location.REVEALED)) if brk else state), thinking_map, None
        state = replace(state, active_break=replace(brk, locate_level=int(decision.params.get("level", 1))))
        wording = "locate_l1" if kind is MoveType.LOCATE_L1 else "locate_l2"
        return state, thinking_map, Move(move_id, kind, input=InputKind.NODE, wording=wording, nodes=nodes, answer=brk.node_id,
                                         actions=("skip", "stop", "reveal"), **common)  # fmt: skip
    if kind is MoveType.PROBE:
        assert brk is not None and brk.diagnosis is not None
        probe = next(probe for probe in candidate_probes(brk.diagnosis) if probe.id == decision.params["probe"])
        return state, thinking_map, Move(move_id, kind, input=InputKind.CHOICE, target_node=brk.node_id, wording=f"probes.{probe.id}", facts=facts,
                                         options=probe.options, answer=probe.answer, probe=probe, actions=("skip", "stop", "another_way", "reveal"), **common)  # fmt: skip
    if kind is MoveType.RUN_YOUR_RULE:
        assert brk is not None and brk.bug_id is not None
        counterexample = find_counterexample(load_library().entry(brk.bug_id))
        if counterexample is None:
            return state, thinking_map, None
        options, answer = load_counterexample_keys()[brk.bug_id]
        cx_facts = {**facts, **{name: str(value) for name, value in counterexample.params.items()}}
        return state, thinking_map, Move(move_id, kind, input=InputKind.CHOICE, target_node=brk.node_id, wording=f"run_your_rule.{brk.bug_id}",
                                         facts=cx_facts, options=(*options, NOT_SURE), answer=answer, actions=("skip", "stop", "another_way", "reveal"), **common)  # fmt: skip
    if kind is MoveType.REPRESENT:
        name = str(decision.params["representation"])
        representation = load_representations()[name]
        return state, thinking_map, Move(move_id, kind, input=InputKind.CHOICE, wording=f"represent.{name}", facts=facts,
                                         options=(*representation.options, NOT_SURE), answer=representation.answer,
                                         visual=representation.visual, actions=("skip", "stop", "another_way", "reveal"), **common)  # fmt: skip
    if kind is MoveType.STEP_DOWN:
        step_id = str(decision.params["step"])
        step = _prerequisite(step_id)
        return state, thinking_map, Move(move_id, kind, input=InputKind.CHOICE, wording=f"step_down.{step_id}", facts=facts,
                                         options=(*step.probe.options, NOT_SURE), answer=step.probe.answer,
                                         visual={"kind": step.representation}, actions=("skip", "stop", "another_way", "reveal"), **common)  # fmt: skip
    if kind in (MoveType.WORKED_TWIN, MoveType.FADED_TWIN, MoveType.TWIN):
        return _build_twin_move(decision, state, thinking_map, move_id, common)
    if kind is MoveType.REPLAY:
        state, thinking_map, target = _open_replay(state, thinking_map)
        wording = "replay_nudge" if decision.strategy != "scaffold" and brk is not None and brk.rule_shown else "replay"
        if decision.params.get("again"):
            state, hint_facts = _with_inline_hint(state, thinking_map)
            facts, wording = {**facts, **hint_facts}, "replay_fix.again"
        return state, thinking_map, Move(f"replay-{state.replays_opened}", kind, input=InputKind.LINES, target_node=target, wording=wording,
                                         facts=facts, actions=("dont_know", "stop", "reveal"), **common)  # fmt: skip
    if kind is MoveType.EXPLAIN_WHY:
        return state, thinking_map, Move(move_id, kind, input=InputKind.TEXT, wording="explain_why", facts=facts, actions=("dont_know", "skip", "stop"), **common)
    if kind is MoveType.OFFER_CHOICE:
        if decision.params.get("kind") == "reveal":
            return state, thinking_map, Move(move_id, kind, input=InputKind.CHOICE, wording="reveal_confirm", options=("show_solution", "keep_trying"), actions=(), **common)
        return state, thinking_map, Move(move_id, kind, input=InputKind.CHOICE, wording="offer_choice", options=("continue", "stop", "show_solution"), actions=(), **common)
    state = replace(state, stop_reason=state.stop_reason or _stop_from(decision))
    return state, thinking_map, _terminal_move(state, decision, move_id)


def _stop_from(decision: Decision) -> StopReason | None:
    """The stop reason a terminal decision carries, if any."""
    reason = decision.params.get("reason")
    return StopReason(reason) if reason else None


def _terminal_move(state: TutorState, decision: Decision, move_id: str = "end") -> Move:
    """The card or the honest stop: nothing more to answer; GET .../card has the summary."""
    kind = MoveType.CARD if decision.type is MoveType.CARD else MoveType.HONEST_STOP
    phase = Phase.CARD if kind is MoveType.CARD else Phase.HONEST_STOP
    return Move(move_id, kind, phase, decision.rule, substantive=False, input=InputKind.NONE, wording=kind.value.lower(), actions=())


def _build_twin_move(decision: Decision, state: TutorState, thinking_map: graph.ThinkingMap, move_id: str, common: dict[str, Any]) -> tuple[TutorState, graph.ThinkingMap, Move | None]:
    """A worked, faded or unseen diagnostic twin from twins.py, distinct from every twin already shown."""
    brk = state.active_break
    bug_id = brk.bug_id if brk is not None else None
    kind = {MoveType.WORKED_TWIN: twins.TwinKind.WORKED, MoveType.FADED_TWIN: twins.TwinKind.FADED, MoveType.TWIN: twins.TwinKind.DIAGNOSTIC}[decision.type]
    shown = tuple(twin for twin in (state.worked, state.faded, state.diagnostic) if twin is not None)
    difficulty = TWIN_DIFFICULTY[state.learner.regime]  # spec 9.4 transfer row: harder, comparable or accessible
    twin = twins.build_twin(bug_id, state.question, kind, state.seed, avoid=shown, rivals=_rivals(brk), difficulty=difficulty)
    if twin is None:
        return state, thinking_map, None
    if decision.type is MoveType.WORKED_TWIN:
        state = replace(state, worked=twin)
        return state, thinking_map, Move(move_id, decision.type, input=InputKind.ACK, wording="worked_twin", twin=twin, actions=("stop", "another_way"), **common)
    if decision.type is MoveType.FADED_TWIN:
        state = replace(state, faded=twin)
        return state, thinking_map, Move(move_id, decision.type, input=InputKind.LINES, wording="faded_twin", twin=twin, actions=("dont_know", "skip", "stop"), **common)
    state = replace(state, diagnostic=twin)
    return state, thinking_map, Move(move_id, decision.type, input=InputKind.LINES, wording="twin", twin=twin, actions=("dont_know", "skip", "stop"), **common)


def _rivals(brk: BreakState | None) -> tuple[str, ...]:
    """Library rules still plausible for this break (a twin should separate them)."""
    if brk is None or brk.diagnosis is None:
        return ()
    return tuple(dict.fromkeys(h.bug_id for h, weight in brk.diagnosis.ranked() if h.bug_id and weight > 0))


def _locate_choices(thinking_map: graph.ThinkingMap, brk: BreakState | None, level: int) -> tuple[str, ...]:
    """Cards the student can tap: every step on the break's branch (L1), or the broken step and the one before (L2)."""
    if brk is None:
        return ()
    if brk.branch is Branch.REPLAY and thinking_map.replay is not None:
        nodes = [node.id for node in thinking_map.replay.nodes]
        if thinking_map.replay.from_node:
            nodes.insert(0, thinking_map.replay.from_node)
    else:
        nodes = [node.id for node in thinking_map.nodes if node.branch is Branch.ORIGINAL and node.kind is not graph.NodeKind.MARGIN]
    if level >= 2 and brk.node_id in nodes:
        position = nodes.index(brk.node_id)
        nodes = nodes[max(0, position - 1) : position + 1]
    return tuple(nodes)


def _prerequisite(step_id: str) -> Any:
    """A prerequisite step from prerequisites.yaml."""
    for chain in load_prerequisites().chains:
        for step in chain.steps:
            if step.id == step_id:
                return step
    raise KeyError(step_id)


def _open_replay(state: TutorState, thinking_map: graph.ThinkingMap) -> tuple[TutorState, graph.ThinkingMap, str | None]:
    """Open a fresh replay branch from the last safe checkpoint. An earlier branch is kept as evidence, and its lines
    that were verified safe are carried into the new branch, so no work is lost; the original map never changes."""
    earlier = thinking_map.replay
    carried: tuple[str, ...] = ()
    attempts = state.replay_attempts
    if earlier is not None:
        attempts += (earlier,)
        for line in earlier.lines:
            check = earlier.result.line(line.id) if earlier.result is not None else None
            if check is None or check.global_status is not GlobalStatus.SAFE:
                break
            carried += (line.text,)
    fresh = graph.start_replay(replace(thinking_map, replay=None))
    for text in carried:
        fresh = graph.add_replay_line(fresh, text)
    replay = fresh.replay
    target = replay.from_node if replay is not None else None
    return replace(state, replay_attempts=attempts, replays_opened=state.replays_opened + 1), fresh, target


def _with_inline_hint(state: TutorState, thinking_map: graph.ThinkingMap) -> tuple[TutorState, dict[str, str]]:
    """UI redesign B: one hint under a replay line that made a new error, from that mistake's library entry: its
    counterexample, else a representation, else a plain nudge; the first whose wording passes the answer-leak guard
    (spec 11.2: an approved deterministic fallback, never the answer). It is stored on the wrong line for the view, and
    its facts are returned to go with the replay move as approved facts. Nothing is scored and no strategy is marked
    as tried, so the help ladder is unchanged if the student repeats the rule."""
    wrong = state.wrong_line
    if wrong is None:
        return state, {}
    for key, facts, visual, strategy in _hint_candidates(state.active_break, _variable_for(state)):
        if _hint_safe(state, thinking_map, key, facts):
            hinted = replace(wrong, hint=key, hint_facts=MappingProxyType(dict(facts)), visual=visual)
            state = replace(state, wrong_line=hinted, inline_hints=state.inline_hints + (strategy,))
            # "What helped" lists a counterexample or picture hint (owner's choice); the plain nudge is left out.
            shown = ("counterexample", "hint_counterexample") if strategy == "counterexample" else ("picture", "hint_picture")
            if strategy != "nudge":
                state = replace(state, help_log=state.help_log + (HelpRecord(*shown),))
            return state, facts
    return state, {}


def _hint_candidates(brk: BreakState | None, variable: str) -> Any:
    """Inline hints in ladder order, lazily (a counterexample is computed only if it is reached): (wording key, facts,
    visual, strategy)."""
    templates = load_move_templates()
    bug_id = brk.bug_id if brk is not None else None
    if bug_id is not None and bug_id in load_counterexample_keys() and bug_id in templates.run_your_rule:
        counterexample = find_counterexample(load_library().entry(bug_id))
        if counterexample is not None:
            params = {name: str(value) for name, value in counterexample.params.items()}
            yield f"run_your_rule.{bug_id}", {"var": variable, **params}, None, "counterexample"
    entry = _entry(bug_id)
    for name in entry.representations if entry is not None else ():
        if name in load_representations() and name in templates.represent:
            yield f"represent.{name}", {"var": variable}, load_representations()[name].visual, f"represent:{name}"
    yield "replay_fix.hint", {"var": variable}, None, "nudge"


def _hint_safe(state: TutorState, thinking_map: graph.ThinkingMap, key: str, facts: Mapping[str, str]) -> bool:
    """Whether a hint's wording, as the student would see it, states no answer value and offers no candidate for the
    unknown that the student has not written (guards.py, the same evidence session.py screens with)."""
    wording = _wording(load_move_templates(), key)
    if wording is None:
        return False
    answer = guards.answer_key(thinking_map.question)
    if answer is None:
        return True
    text = say(wording.text, thinking_map.language, facts)
    context = guards.context_for(answer, _student_texts(state, thinking_map), tuple(facts.values()), state.revealed, thinking_map.language)
    found = guards.check_text(text, answer, context.allowed)
    return guards.GuardKind.UNAUTHORIZED_DISCLOSURE not in found and guards.GuardKind.ASSISTED_CANDIDATE not in found


def _mark_tried(state: TutorState, strategy: str) -> TutorState:
    """Mark a strategy as unavailable, and as used for the active break, so the policy does not choose it again."""
    state = replace(state, unavailable=state.unavailable + ((strategy,) if strategy not in state.unavailable else ()))
    brk = state.active_break
    if brk is None or strategy in brk.tried:
        return state
    return replace(state, active_break=replace(brk, tried=brk.tried + (strategy,)))


# Handling events. Each handler validates the event against the pending move, updates evidence and Grip, then the
# policy chooses again. Model output is a proposal only (a hypothesis or a rubric score), never a state change.


class _Empty(Schema):
    """No payload."""


class ConfidencePayload(Schema):
    """A confidence tap: 1-5, or None to skip."""

    level: int | None = Field(default=None, ge=1, le=5)


class LocatePayload(Schema):
    """The card the student tapped."""

    node_id: str = Field(min_length=1, max_length=16)


class OptionPayload(Schema):
    """An option ID (independent of language), with the student's optional words."""

    option: str = Field(pattern=r"^[a-z0-9_]{1,40}$")
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_INTENT_TEXT)] | None = None


class ExplanationPayload(Schema):
    """An explanation in the student's own words (typed, or an edited voice transcript in M6)."""

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_INTENT_TEXT)]


LineText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class LinesPayload(Schema):
    """Typed lines for a faded or unseen twin."""

    lines: list[LineText] = Field(min_length=1, max_length=MAX_REPLAY_LINES)


class ConfidenceGivenEvent(EventBase):
    """CONFIDENCE: the tap, or a skip. Informs question choice; earns no Grip."""

    type: Literal["CONFIDENCE_GIVEN"]
    payload: ConfidencePayload


class LocateTappedEvent(EventBase):
    """LOCATE_L1/L2: the card where the student thinks it changes."""

    type: Literal["LOCATE_TAPPED"]
    payload: LocatePayload


class OptionChosenEvent(EventBase):
    """PROBE, RUN_YOUR_RULE, REPRESENT, STEP_DOWN and OFFER_CHOICE: an option."""

    type: Literal["OPTION_CHOSEN"]
    payload: OptionPayload


class ExplanationGivenEvent(EventBase):
    """EXPLAIN_WHY: the student's explanation."""

    type: Literal["EXPLANATION_GIVEN"]
    payload: ExplanationPayload


class TwinAnsweredEvent(EventBase):
    """FADED_TWIN or TWIN: the student's lines."""

    type: Literal["TWIN_ANSWERED"]
    payload: LinesPayload


class AcknowledgedEvent(EventBase):
    """WORKED_TWIN: the student has read the worked example."""

    type: Literal["ACKNOWLEDGED"]
    payload: _Empty = _Empty()


class SkippedEvent(EventBase):
    """Skip the open move. No Grip; counts towards the 3-skip choice."""

    type: Literal["SKIPPED"]
    payload: _Empty = _Empty()


class DontKnowEvent(EventBase):
    """"I don't know" to a substantive task: -1, and counts towards the 3-skip choice."""

    type: Literal["DONT_KNOW"]
    payload: _Empty = _Empty()


class AnotherWayEvent(EventBase):
    """"Show me another way": the current help is set aside without counting as a failure."""

    type: Literal["ANOTHER_WAY"]
    payload: _Empty = _Empty()


class StopRequestedEvent(EventBase):
    """The student stops, from any phase. The card follows: a summary, never an automatic full answer."""

    type: Literal["STOP_REQUESTED"]
    payload: _Empty = _Empty()


class RevealRequestedEvent(EventBase):
    """The student asks to see the solution: a separate confirmation follows."""

    type: Literal["REVEAL_REQUESTED"]
    payload: _Empty = _Empty()


class RevealConfirmedEvent(EventBase):
    """The student confirms the reveal: the outcome becomes assisted or unassessed, never independent."""

    type: Literal["REVEAL_CONFIRMED"]
    payload: _Empty = _Empty()


class RevealCancelledEvent(EventBase):
    """The student keeps trying instead: the interrupted move comes back."""

    type: Literal["REVEAL_CANCELLED"]
    payload: _Empty = _Empty()


TutorEvent = (
    ConfidenceGivenEvent | LocateTappedEvent | OptionChosenEvent | ExplanationGivenEvent | TwinAnsweredEvent
    | AcknowledgedEvent | SkippedEvent | DontKnowEvent | AnotherWayEvent | StopRequestedEvent
    | RevealRequestedEvent | RevealConfirmedEvent | RevealCancelledEvent
)  # fmt: skip
TUTOR_EVENT_TYPES = get_args(TutorEvent)
# Every event the events route accepts: the M2 events, unchanged, plus the tutoring events above, plus a source
# correction from the map (session.py reduces it: it changes the evidence and the map, then calls the tutor).
ACCEPTED_EVENT_TYPES = get_args(get_args(SessionEvent)[0]) + TUTOR_EVENT_TYPES + (SourceCorrectedEvent,)
AnyEvent = Annotated[Union[ACCEPTED_EVENT_TYPES], Field(discriminator="type")]  # noqa: UP007


def after_map_event(state: TutorState, before: graph.ThinkingMap, after: graph.ThinkingMap, event: SessionEvent, models: ModelAccess | None = None) -> Step | None:
    """After a card event (confirm, unsure, not quite, revision): record it (no Grip: interpretation is not skill),
    feed a confirmed revision on the broken card to diagnosis as the student's own cause, and choose again while the
    map is the open move. None when the event is not the tutor's (a replay the tutor did not open)."""
    move = state.pending
    if move is None:
        return None
    if event.type == "REPLAY_LINE_ADDED":
        if move.type is not MoveType.REPLAY or event.move_id != move.id:
            return None  # a replay opened outside the policy (session.open_replay, kept for tests)
        return _after_replay_line(state, after, event.event_id, models)
    if move.type is not MoveType.CONFIRM_INTENT:
        return None
    learner = replace(state.learner, interactions=state.learner.interactions + 1)
    edits = state.interpretation_edits + (1 if event.type in ("INTENT_CORRECTED", "REVISION_REJECTED") else 0)
    learner = score_event(learner, f"{event.move_id}:{event.type}", GripEvent.NO_SKILL_JUDGEMENT, event.type, substantive=False)
    if event.type == "INTENT_UNSURE":
        learner = replace(learner, engagement=learner.engagement + 1)
        learner = replace(learner, disengaged=learner.disengaged or learner.engagement >= SKIPS_BEFORE_CHOICE)
    elif event.type in ("INTENT_CONFIRMED", "REVISION_CONFIRMED"):
        learner = replace(learner, engagement=0)
    state = replace(state, learner=learner, interpretation_edits=edits)
    state = _student_cause_from_revision(state, before, after, event)
    brk = state.active_break
    node_id = getattr(event.payload, "node_id", None)
    if brk is not None and node_id == brk.node_id and brk.located is None:
        status = after.intents[node_id].status if node_id in after.intents else None
        if status is IntentStatus.CONFIRMED:
            state = replace(state, active_break=replace(brk, located=Location.CARD))  # the tick identified the node
    if _asking(after, cards_to_ask(state, after)) and state.learner.engagement < SKIPS_BEFORE_CHOICE:
        return advance(replace(state, last=None), after, models)
    return advance(replace(state, last=Last(MoveType.CONFIRM_INTENT, Result.DONE)), after, models)


def check_source_correction(state: TutorState, thinking_map: graph.ThinkingMap, event: SourceCorrectedEvent) -> None:
    """A source correction is accepted while tutoring is open and before any replay (the replay is built on the
    lines as they were), and must name the open move or one of the map's open card questions; TutorError if not."""
    move = state.pending
    if move is None or move.type in (MoveType.CARD, MoveType.HONEST_STOP):
        raise TutorError("tutoring has ended")
    if thinking_map.replay is not None or state.replay_attempts or state.original_solved:
        raise TutorError("the working can be corrected only before trying again")
    _check_move(move, event, allow_cards=thinking_map)


def after_source_correction(
    state: TutorState,
    before: graph.ThinkingMap,
    after: graph.ThinkingMap,
    line_id: str,
    action_id: str,
    models: ModelAccess | None = None,
    maths_repairs: Sequence[tuple[str, str]] = (),
) -> Step:
    """After a source correction (the map is already re-verified and rebuilt by session.py): no Grip (a zero-weight
    ledger entry for the record), the route and page prior recomputed from the corrected page, and the break kept
    when it is the same edge and the corrected line is neither its line nor one of its inputs; otherwise the misread
    break is dropped and the corrected page's first break, if any, is diagnosed afresh. Then the policy chooses again
    from the map, so confirmed cards that were kept stay confirmed."""
    brk = state.active_break
    keep = (
        brk is not None
        and brk.branch is Branch.ORIGINAL
        and after.attempt.first_break == brk.edge_id
        and line_id not in _edge_lines(brk.edge_id)
    )
    learner = _counted(state.learner, substantive=False)
    learner = score_event(learner, f"source:{action_id}", GripEvent.NO_SKILL_JUDGEMENT, "source corrected", substantive=False)
    state = replace(state, learner=learner, route=attempt_route(after), pending=None, last=None, interrupted=None, reveal_pending=False)
    lines = _checked_lines(after)
    if keep and brk is not None:
        state = replace(state, active_break=replace(brk, node_id=_node_of(after, brk.line_id)))
    else:
        state = replace(state, active_break=None)  # the misread break was never the student's: nothing to close
        if after.attempt.first_break is not None:
            state = _open_break(state, after, lines, after.attempt, Branch.ORIGINAL, models)
    diagnosis = state.active_break.diagnosis if state.active_break is not None else None
    prior, features = page_prior(after, diagnosis, lines)
    # Swap the old page prior for the new one; the events scored since stay as they were.
    grip = clamp(state.learner.grip - state.learner.page_prior + prior, GRIP_LIMIT)
    state = replace(state, learner=replace(state.learner, grip=grip, page_prior=prior, page_features=features))
    state = _score_self_catch(state, after, maths_repairs)
    return advance(state, after, models)


def _edge_lines(edge_id: str) -> set[str]:
    """The line ids an edge names: its inputs (which may be merged, e.g. "L1+M1") and its line."""
    inputs, _, line = edge_id.partition("->")
    return set(inputs.split("+")) | {line}


def _student_cause_from_revision(state: TutorState, before: graph.ThinkingMap, after: graph.ThinkingMap, event: SessionEvent) -> TutorState:
    """A confirmed revision on the broken card is the student's own account of the step: diagnosis keeps it, in their
    words, as a hypothesis (spec 4.4: "No | Invalid": reconsider the suspected cause, keep the verified break)."""
    brk = state.active_break
    node_id = getattr(event.payload, "node_id", None)
    if event.type != "REVISION_CONFIRMED" or brk is None or brk.diagnosis is None or node_id != brk.node_id:
        return state
    words = after.intents[node_id].text
    diagnosis = add_student_cause(brk.diagnosis, words, event.event_id)
    return replace(state, active_break=replace(brk, diagnosis=diagnosis), revised_words=MappingProxyType({**state.revised_words, node_id: words}))


def apply_tutor_event(state: TutorState, thinking_map: graph.ThinkingMap, event: Any, models: ModelAccess | None = None) -> Step:
    """Handle one tutoring event against the pending move; TutorError if it does not fit the move or the phase."""
    move = state.pending
    if move is None:
        raise TutorError("no move is open")
    if isinstance(event, StopRequestedEvent):
        _check_move(move, event, allow_cards=thinking_map)
        learner = _counted(state.learner, substantive=False)
        return advance(replace(state, learner=learner, stop_reason=StopReason.STUDENT, reveal_pending=False), thinking_map, models)
    if move.type in (MoveType.CARD, MoveType.HONEST_STOP):
        raise TutorError("tutoring has ended")
    if isinstance(event, RevealRequestedEvent):
        _check_move(move, event, allow_cards=thinking_map)
        if move.type is MoveType.OFFER_CHOICE:
            raise TutorError("answer the open choice first")
        learner = _counted(state.learner, substantive=False)
        return advance(replace(state, learner=learner, reveal_pending=True, interrupted=move), thinking_map, models)
    _check_move(move, event)
    learner = state.learner
    if isinstance(event, (RevealConfirmedEvent, RevealCancelledEvent)):
        if move.wording != "reveal_confirm":
            raise TutorError("no reveal is waiting for confirmation")
        if isinstance(event, RevealConfirmedEvent):
            return advance(replace(state, revealed=True, reveal_pending=False, stop_reason=StopReason.REVEALED), thinking_map, models)
        return _restore(replace(state, reveal_pending=False), thinking_map)
    if isinstance(event, SkippedEvent):
        if "skip" not in move.actions:
            raise TutorError("this move cannot be skipped")
        return advance(_after_skip(state, move, event), thinking_map, models)
    if isinstance(event, DontKnowEvent):
        if not move.substantive:
            raise TutorError('"I don\'t know" answers a substantive task')
        learner = _counted(learner, substantive=True)
        learner = score_event(learner, f"{move.id}:dont_know", GripEvent.DONT_KNOW, move.type.value)
        learner = _engaged(learner, skipped=True)
        state = _helped(replace(state, learner=learner), move.type, "not_sure")
        return advance(_failed(state, move, Result.DONT_KNOW), thinking_map, models)
    if isinstance(event, AnotherWayEvent):
        if "another_way" not in move.actions:
            raise TutorError("no other way is offered here")
        state = replace(state, learner=_counted(learner, substantive=False))
        if move.strategy:
            state = _mark_tried(state, move.strategy)
        if move.type is MoveType.PROBE and move.probe is not None and state.active_break is not None:
            state = replace(state, active_break=replace(state.active_break, probes_asked=state.active_break.probes_asked + (move.probe.id,)))
        return advance(replace(state, last=Last(move.type, Result.ANOTHER_WAY)), thinking_map, models)
    handler = _HANDLERS.get((move.input, type(event)))
    if handler is None:
        raise TutorError("this event does not answer the open move")
    return handler(state, thinking_map, move, event, models)


def _check_move(move: Move, event: Any, allow_cards: graph.ThinkingMap | None = None) -> None:
    """The event must name the open move (or, for stop and reveal requests on the map, one of its open cards)."""
    if event.move_id == move.id:
        return
    if allow_cards is not None and move.type is MoveType.CONFIRM_INTENT:
        open_asks = {intent.ask.move_id for node_id in move.nodes if (intent := allow_cards.intents.get(node_id)) and intent.ask}
        if event.move_id in open_asks:
            return
    raise TutorError("that move is not open")


def _restore(state: TutorState, thinking_map: graph.ThinkingMap) -> Step:
    """Bring back the move a reveal request interrupted, unchanged (same ID), so no work is lost."""
    move = state.interrupted
    state = replace(state, interrupted=None)
    if move is None:
        return advance(state, thinking_map)
    return _offer(state, thinking_map, move)


def _counted(learner: Learner, *, substantive: bool) -> Learner:
    """Count one interaction, and one substantive turn if it was one."""
    return replace(learner, interactions=learner.interactions + 1, substantive_turns=learner.substantive_turns + (1 if substantive else 0))


def _engaged(learner: Learner, *, skipped: bool) -> Learner:
    """The engagement counter: consecutive skips, stop requests and unknown replies; any real answer resets it."""
    if not skipped:
        return replace(learner, engagement=0)
    engagement = learner.engagement + 1
    return replace(learner, engagement=engagement, disengaged=learner.disengaged or engagement >= SKIPS_BEFORE_CHOICE)


def _after_skip(state: TutorState, move: Move, event: Any) -> TutorState:
    """A skip: no Grip, no misconception. The skipped item is set aside (a probe counts as asked, a strategy as tried,
    a location as revealed, an explanation as not given) and the engagement counter rises."""
    learner = score_event(_counted(state.learner, substantive=False), f"{move.id}:skip", GripEvent.NO_SKILL_JUDGEMENT, "skip", substantive=False)
    state = replace(state, learner=_engaged(learner, skipped=True))
    brk = state.active_break
    if brk is not None:
        if move.type is MoveType.PROBE and move.probe is not None:
            brk = replace(brk, probes_asked=brk.probes_asked + (move.probe.id,))
        if move.type in (MoveType.LOCATE_L1, MoveType.LOCATE_L2):
            brk = replace(brk, located=Location.REVEALED)
        if move.strategy:
            brk = replace(brk, tried=brk.tried + (move.strategy,))
        state = replace(state, active_break=brk)
    return replace(state, last=Last(move.type, Result.SKIPPED))


# UI part B follow-up: the help moves that go on the card's "What helped", by the kind part A shows.
HELP_KINDS: Mapping[MoveType, str] = MappingProxyType({
    MoveType.PROBE: "probe",
    MoveType.RUN_YOUR_RULE: "counterexample",
    MoveType.REPRESENT: "picture",
    MoveType.STEP_DOWN: "picture",  # a prerequisite step down is drawn as a representation too
    MoveType.WORKED_TWIN: "worked",
    MoveType.FADED_TWIN: "faded",
})  # fmt: skip


def _helped(state: TutorState, move_type: MoveType, key: str) -> TutorState:
    """Record a help move the student answered (not skipped, not asked another way) for the card, in order. Nothing
    is scored here; any other move type is ignored."""
    kind = HELP_KINDS.get(move_type)
    if kind is None:
        return state
    return replace(state, help_log=state.help_log + (HelpRecord(kind, key),))


def _failed(state: TutorState, move: Move, result: Result) -> TutorState:
    """Record a failed attempt at the move's rung, and set it as the last result."""
    brk = state.active_break
    if brk is not None:
        rung = move.rung if move.rung is not None else state.learner.rung
        counts = dict(brk.failed_at_rung)
        counts[rung] = counts.get(rung, 0) + 1
        tried = brk.tried + ((move.strategy,) if move.strategy and move.strategy not in brk.tried else ())
        brk = replace(brk, failed_at_rung=MappingProxyType(counts), tried=tried)
        if move.type is MoveType.PROBE and move.probe is not None:
            brk = replace(brk, probes_asked=brk.probes_asked + (move.probe.id,))
        if move.type in (MoveType.LOCATE_L1, MoveType.LOCATE_L2):
            brk = replace(brk, located=Location.REVEALED)
    return replace(state, active_break=brk, last=Last(move.type, result))


def _on_confidence(state: TutorState, thinking_map: graph.ThinkingMap, move: Move, event: ConfidenceGivenEvent, models: ModelAccess | None) -> Step:
    """CONFIDENCE: stored to inform question choice; no Grip, and a skip here is not counted as disengagement."""
    learner = score_event(_counted(state.learner, substantive=False), f"{move.id}:confidence", GripEvent.NO_SKILL_JUDGEMENT, "confidence", substantive=False)
    state = replace(state, learner=learner, confidence=event.payload.level, last=Last(MoveType.CONFIDENCE, Result.DONE))
    return advance(state, thinking_map, models)


def _on_locate(state: TutorState, thinking_map: graph.ThinkingMap, move: Move, event: LocateTappedEvent, models: ModelAccess | None) -> Step:
    """A tap: +2 without a hint, +1 with the region hint. A miss narrows the region (FAST: one chance, then reveal)."""
    brk = state.active_break
    assert brk is not None
    if event.payload.node_id not in move.nodes:
        raise TutorError("that card is not one of the choices")
    learner = _engaged(_counted(state.learner, substantive=True), skipped=False)
    if event.payload.node_id == move.answer:
        hinted = move.type is MoveType.LOCATE_L2
        grip_event = GripEvent.LOCATED_WITH_HINT if hinted else GripEvent.LOCATED_NO_HINT
        learner = score_event(learner, f"locate:{brk.index}", grip_event, move.type.value)
        brk = replace(brk, located=Location.HINT if hinted else Location.NO_HINT)
        return advance(replace(state, learner=learner, active_break=brk, last=Last(move.type, Result.CORRECT)), thinking_map, models)
    learner = score_event(learner, f"{move.id}:miss", GripEvent.NO_SKILL_JUDGEMENT, "tap on another card", failed=True)
    reveal = move.type is MoveType.LOCATE_L2 or state.learner.regime is Regime.FAST
    brk = replace(brk, locate_level=2, located=Location.REVEALED if reveal else None)
    if reveal:
        learner = score_event(learner, f"locate:{brk.index}", GripEvent.LOCATED_AFTER_REVEAL, "revealed after the bounded attempts")
    return advance(replace(state, learner=learner, active_break=brk, last=Last(move.type, Result.WRONG)), thinking_map, models)


def _on_option(state: TutorState, thinking_map: graph.ThinkingMap, move: Move, event: OptionChosenEvent, models: ModelAccess | None) -> Step:
    """An option for a probe, a help move or a choice."""
    option = event.payload.option
    if option not in move.options:
        raise TutorError("not one of the options")
    if move.type is MoveType.OFFER_CHOICE:
        return _on_choice(state, thinking_map, move, option, models)
    learner = _counted(state.learner, substantive=move.substantive)
    brk = state.active_break
    assert brk is not None
    if option == NOT_SURE:
        learner = score_event(_engaged(learner, skipped=True), f"{move.id}:dont_know", GripEvent.DONT_KNOW, move.type.value)
        state = _helped(replace(state, learner=learner), move.type, "not_sure")
        return advance(_failed(state, move, Result.DONT_KNOW), thinking_map, models)
    learner = _engaged(learner, skipped=False)
    if move.type is MoveType.PROBE:
        assert move.probe is not None and brk.diagnosis is not None
        diagnosis = record_probe_answer(brk.diagnosis, move.probe, option, event.event_id)
        if option == SOMETHING_ELSE and event.payload.text:
            diagnosis = add_student_cause(diagnosis, event.payload.text, event.event_id)
        correct = option == move.answer
        if correct:
            learner = score_event(learner, move.id, GripEvent.RULE_ON_PROBE, move.probe.id)
        else:
            learner = score_event(learner, move.id, GripEvent.NO_SKILL_JUDGEMENT, f"{move.probe.id}: {option}")
        brk = replace(brk, diagnosis=diagnosis, probes_asked=brk.probes_asked + (move.probe.id,), rule_shown=brk.rule_shown or correct)
        state = _helped(state, MoveType.PROBE, "probe_key" if correct else ("probe_own" if option == SOMETHING_ELSE else "probe_other"))
        return advance(replace(state, learner=learner, active_break=brk, last=Last(MoveType.PROBE, Result.CORRECT if correct else Result.WRONG)), thinking_map, models)
    correct = option == move.answer
    strategy_tried = brk.tried + ((move.strategy,) if move.strategy and move.strategy not in brk.tried else ())
    brk = replace(brk, tried=strategy_tried)
    learner = replace(learner, rung=max(learner.rung, move.rung or 0))
    if move.type is MoveType.RUN_YOUR_RULE:
        grip_event = GripEvent.SELF_CHECK_CONFLICT if correct else GripEvent.REPEATED_RULE
        learner = score_event(learner, move.id, grip_event, "counterexample")
        brk = replace(brk, rule_shown=brk.rule_shown or correct)
    else:
        # A concrete representation or prerequisite answered: progress is recorded, never declared understanding.
        learner = score_event(learner, move.id, GripEvent.NO_SKILL_JUDGEMENT, f"{move.type.value}: {'progress' if correct else 'missed'}",
                              failed=not correct, succeeded=correct)  # fmt: skip
    state = replace(state, learner=learner, active_break=brk)
    shown = "rule" if move.type is MoveType.RUN_YOUR_RULE else "picture"
    state = _helped(state, move.type, f"{shown}_key" if correct else f"{shown}_other")
    if correct:
        return advance(replace(state, last=Last(move.type, Result.CORRECT)), thinking_map, models)
    return advance(_failed(state, move, Result.WRONG), thinking_map, models)


def _on_choice(state: TutorState, thinking_map: graph.ThinkingMap, move: Move, option: str, models: ModelAccess | None) -> Step:
    """OFFER_CHOICE: reveal confirmation, or continue, stop or show the solution after three skips."""
    learner = _counted(state.learner, substantive=False)
    if move.wording == "reveal_confirm":
        if option == "show_solution":
            return advance(replace(state, learner=learner, revealed=True, reveal_pending=False, stop_reason=StopReason.REVEALED), thinking_map, models)
        return _restore(replace(state, learner=learner, reveal_pending=False), thinking_map)
    if option == "stop":
        return advance(replace(state, learner=learner, stop_reason=StopReason.STUDENT), thinking_map, models)
    if option == "show_solution":
        return advance(replace(state, learner=replace(learner, engagement=0), reveal_pending=True, interrupted=None), thinking_map, models)
    return advance(replace(state, learner=replace(learner, engagement=0), last=state.last), thinking_map, models)


def _on_ack(state: TutorState, thinking_map: graph.ThinkingMap, move: Move, event: AcknowledgedEvent, models: ModelAccess | None) -> Step:
    """A worked example has been read: assistance is tracked, no Grip."""
    learner = score_event(_engaged(_counted(state.learner, substantive=True), skipped=False), move.id, GripEvent.NO_SKILL_JUDGEMENT, "worked example seen", substantive=False)
    learner = replace(learner, rung=max(learner.rung, 5))
    brk = state.active_break
    if brk is not None:
        brk = replace(brk, used_example=True, tried=brk.tried + (("worked",) if "worked" not in brk.tried else ()))
    state = _helped(state, MoveType.WORKED_TWIN, "worked")
    return advance(replace(state, learner=learner, active_break=brk, last=Last(MoveType.WORKED_TWIN, Result.DONE)), thinking_map, models)


def _on_lines(state: TutorState, thinking_map: graph.ThinkingMap, move: Move, event: TwinAnsweredEvent, models: ModelAccess | None) -> Step:
    """Lines for a faded or unseen twin, checked by twins.check_twin."""
    if move.type not in (MoveType.FADED_TWIN, MoveType.TWIN) or move.twin is None:
        raise TutorError("this move takes replay lines, not twin lines")
    result = twins.check_twin(move.twin, list(event.payload.lines))
    learner = _engaged(_counted(state.learner, substantive=True), skipped=False)
    brk = state.active_break
    if move.type is MoveType.FADED_TWIN:
        if brk is not None:
            brk = replace(brk, used_example=True, tried=brk.tried + (("faded",) if "faded" not in brk.tried else ()))
        correct = result.status is twins.TwinStatus.CORRECT
        if result.status is twins.TwinStatus.SAME_BUG:
            learner = score_event(learner, move.id, GripEvent.REPEATED_RULE, "faded twin")
        else:
            learner = score_event(learner, move.id, GripEvent.NO_SKILL_JUDGEMENT, f"faded twin: {result.status.value} (assisted)", failed=not correct)
        state = _helped(replace(state, learner=learner, active_break=brk), MoveType.FADED_TWIN, "faded_key" if correct else "faded_other")
        if correct:
            return advance(replace(state, last=Last(MoveType.FADED_TWIN, Result.CORRECT)), thinking_map, models)
        return advance(_failed(state, move, Result.WRONG), thinking_map, models)
    grip_event = {
        twins.TwinStatus.CORRECT: GripEvent.TWIN_CORRECT,
        twins.TwinStatus.SAME_BUG: GripEvent.TWIN_SAME_BUG,
        twins.TwinStatus.DIFFERENT_ERROR: GripEvent.TWIN_DIFFERENT_ERROR,
    }.get(result.status, GripEvent.NO_SKILL_JUDGEMENT)
    if result.status is twins.TwinStatus.CORRECT and result.answer_only:
        grip_event = GripEvent.NO_SKILL_JUDGEMENT  # spec 9.3: verify the result *and* sufficient working
    learner = score_event(learner, move.id, grip_event, f"unseen twin: {result.status.value}")
    state = replace(state, learner=learner, twin_status=result.status)
    if result.status is twins.TwinStatus.SAME_BUG:
        return advance(_failed(state, move, Result.SAME_BUG), thinking_map, models)
    if result.status is twins.TwinStatus.DIFFERENT_ERROR and state.learner.substantive_turns < MAX_SUBSTANTIVE_MOVES:
        opened = _open_twin_break(state, move.twin, event.payload.lines, models)
        if opened is not None:  # spec 9.3: a different error triggers a separate diagnosis
            return advance(replace(opened, last=Last(MoveType.TWIN, Result.NEW_BREAK)), thinking_map, models)
    return advance(replace(state, last=Last(MoveType.TWIN, Result.DONE)), thinking_map, models)


def _open_twin_break(state: TutorState, twin: twins.Twin, texts: Sequence[str], models: ModelAccess | None) -> TutorState | None:
    """Diagnose the first break in the student's twin lines and make it the active break (the original break is
    closed and kept for the card). The break is off the map, so there is nothing to tap: location is skipped. None
    when the verifier finds no break to diagnose (for example an unfinished answer), so the card follows as before."""
    lines = tuple(StudentLine(f"L{number}", text.strip()) for number, text in enumerate((t for t in texts if t.strip()), start=1))
    result = verify_attempt(twin.question_text, lines)
    if result.first_break is None:
        return None
    provider, model_id = _provider(state, models)
    before, started = (provider.calls_made if provider is not None else 0), time.monotonic()
    diagnosis = diagnose(twin.question_text, lines, result, provider=provider, model_id=model_id)
    calls = (provider.calls_made - before) if provider is not None else 0
    state = _logged(state, "twin diagnosis", model_id, calls, started)
    variable = parse_question(twin.question_text).variable
    index = (state.active_break.index if state.active_break is not None else len(state.closed_breaks)) + 1
    closed = state.closed_breaks + ((state.active_break,) if state.active_break is not None else ())
    brk = BreakState(
        index=index,
        branch=None,
        edge_id=result.first_break,
        line_id=result.first_break.split("->")[-1],
        node_id=None,
        diagnosis=diagnosis,
        bug_id=_reproduced_bug(diagnosis),
        located=Location.TWIN,
        variable=str(variable) if variable is not None else None,
        question=twin.question_text,
    )
    learner = replace(state.learner, rung=0, consecutive_failures=0)  # as for any new break (_set_break)
    return replace(state, active_break=brk, closed_breaks=closed, learner=learner)


def _on_text(state: TutorState, thinking_map: graph.ThinkingMap, move: Move, event: ExplanationGivenEvent, models: ModelAccess | None) -> Step:
    """EXPLAIN_WHY: scored by rubric.py against the verified facts (one model call when the budget allows, else
    UNKNOWN, never a language penalty). The student's own words are kept verbatim for the card."""
    text = event.payload.text
    provider, model_id = _provider(state, models)
    before, started = (provider.calls_made if provider is not None else 0), time.monotonic()
    result = rubric.score_explanation(text, _rubric_context(state, thinking_map), provider, model_id=model_id)
    calls = (provider.calls_made - before) if provider is not None else 0
    state = _logged(state, "rubric", model_id, calls, started)
    grip_event = {2: GripEvent.EXPLANATION_2, 1: GripEvent.EXPLANATION_1, 0: GripEvent.EXPLANATION_0}.get(result.score, GripEvent.EXPLANATION_UNKNOWN)  # type: ignore[call-overload]
    learner = _engaged(_counted(state.learner, substantive=True), skipped=False)
    learner = score_event(learner, move.id, grip_event, f"rubric {result.score}")
    best = _best_score(state.explanation_score, result.score)
    state = replace(state, learner=learner, explanation=text, explanation_score=best)
    return advance(replace(state, last=Last(MoveType.EXPLAIN_WHY, Result.SCORED, str(result.score))), thinking_map, models)


def _best_score(current: rubric.Score | None, new: rubric.Score) -> rubric.Score:
    """The better of two rubric scores; a number beats UNKNOWN."""
    if current is None or current == rubric.UNKNOWN:
        return new
    if new == rubric.UNKNOWN:
        return current
    return max(current, new)  # type: ignore[type-var]


def _rubric_context(state: TutorState, thinking_map: graph.ThinkingMap) -> rubric.RubricContext:
    """Verified facts for the rubric: the break's fact and conditions, the student's own lines, the suspected rule
    (a hypothesis), the question the student was shown and what the tutor already said."""
    brk = state.active_break or (state.closed_breaks[-1] if state.closed_breaks else None)
    conditions: tuple[str, ...] = ()
    fact = ""
    if brk is not None and brk.diagnosis is not None:
        fact = brk.diagnosis.address.fact
        if brk.branch is Branch.ORIGINAL:
            conditions = thinking_map.attempt.line(brk.line_id).conditions
    templates = load_move_templates()
    facts = {"var": state.variable}
    asked = say(templates.moves["explain_why"].text, thinking_map.language, facts)
    # What the tutor already said: the probes asked and the help shown, in the words the student saw.
    said = [templates.probes[probe_id].text for probe_id in (brk.probes_asked if brk else ()) if probe_id in templates.probes]
    said += [templates.run_your_rule[brk.bug_id].text] if brk is not None and "counterexample" in brk.tried and brk.bug_id in templates.run_your_rule else []
    hints = tuple(say(text, thinking_map.language, facts) for text in said)
    return rubric.RubricContext(
        question=state.question,
        break_fact=fact,
        conditions=conditions,
        original_lines=tuple(line.text for line in thinking_map.lines if line.status is not LineStatus.CROSSED_OUT),
        repaired_lines=state.solved_lines,
        bug_id=brk.bug_id if brk is not None else None,
        asked=asked,
        hints=hints,
    )


def _after_replay_line(state: TutorState, thinking_map: graph.ThinkingMap, event_id: str, models: ModelAccess | None) -> Step:
    """A typed replay line, already checked by graph.add_replay_line against the accumulated verified context.
    Complete and correct -> the original is solved (credit depends on the help used). A break that reproduces the
    same rule -> repeated rule (-2). Any other break -> a wrong attempted repair (-1) and a new independent break.
    A valid but unfinished line keeps the replay open (one with the unknown still on the right side also gets a note,
    one hint and "write your next line"); an uncheckable one is not held against the student."""
    replay = thinking_map.replay
    move = state.pending
    assert replay is not None and replay.result is not None and move is not None
    learner = _engaged(_counted(state.learner, substantive=True), skipped=False)
    state = replace(state, learner=learner)
    result = replay.result
    last_line = replay.lines[-1]
    check = result.line(last_line.id)
    # UI redesign B and the pre-freeze fix: a new line replaces the last wrong or unfinished one in the view.
    state = replace(state, wrong_line=None, unfinished_line=None)
    if result.first_break is None:
        if result.final.status in _CORRECT_FINAL:
            return _replay_solved(state, thinking_map, move)
        if state.learner.substantive_turns >= MAX_SUBSTANTIVE_MOVES:
            return advance(replace(state, stop_reason=StopReason.BUDGET), thinking_map, models)
        if result.final.unfinished and check.global_status is GlobalStatus.SAFE:
            state = _with_unfinished_note(state, thinking_map, last_line)
        return Step(state, thinking_map, Phase.REPLAY, PendingMove(id=move.id, type=MoveType.REPLAY, target_node=move.target_node))
    if check.global_status not in (GlobalStatus.FIRST_BREAK, GlobalStatus.INDEPENDENT_BREAK):
        return Step(state, thinking_map, Phase.REPLAY, PendingMove(id=move.id, type=MoveType.REPLAY, target_node=move.target_node))
    lines = replay.safe_lines + replay.lines
    brk = state.active_break
    # Library-only diagnosis here (no model call): it decides whether the known rule came back.
    replay_diagnosis = diagnose(state.question, lines, result)
    same = brk is not None and (brk.bug_id is None or brk.bug_id == _reproduced_bug(replay_diagnosis))
    if same:
        grip_event = GripEvent.REPEATED_RULE if brk is not None and brk.bug_id else GripEvent.WRONG_REPAIR
        learner = score_event(state.learner, f"replay:{event_id}", grip_event, "replay repeats the rule")
        wrong = WrongLine(last_line.id, last_line.text, brk.bug_id if brk is not None else None)
        return advance(_failed(replace(state, learner=learner, wrong_line=wrong), move, Result.SAME_BUG), thinking_map, models)
    learner = score_event(state.learner, f"replay:{event_id}", GripEvent.WRONG_REPAIR, "a new independent break in the replay")
    state = _failed(replace(state, learner=learner), move, Result.NEW_BREAK)
    state = _set_break(state, thinking_map, result, replay_diagnosis, Branch.REPLAY)
    # UI redesign B: the new error is marked on the line itself, so there is nothing to tap (no locate move).
    new_break = state.active_break
    if new_break is not None and new_break.branch is Branch.REPLAY:
        wrong = WrongLine(last_line.id, last_line.text, new_break.bug_id)
        state = replace(state, active_break=replace(new_break, located=Location.REPLAY), wrong_line=wrong)
    return advance(replace(state, last=Last(MoveType.REPLAY, Result.NEW_BREAK)), thinking_map, models)


def _with_unfinished_note(state: TutorState, thinking_map: graph.ThinkingMap, line: StudentLine) -> TutorState:
    """Pre-freeze fix: a replay line that holds but still has the unknown on the right side ("x = √(6x)"). It is kept
    for the view with one approved note and one hint toward a route that keeps every solution (the library's
    PRE_FACTOR_KEEP_ROOTS: bring every term to one side and factorise), shown only if it passes the answer-leak guard.
    The open replay move then asks for the next line. Nothing is scored; the hint counts as help on the card."""
    move = state.pending
    assert move is not None
    variable = _variable_for(state)
    facts = {"var": variable}
    key = "replay_fix.unfinished_hint"
    hint = key if _hint_safe(state, thinking_map, key, facts) else None
    unfinished = WrongLine(line.id, line.text, None, hint=hint, hint_facts=MappingProxyType(dict(facts)))
    inline_hints = state.inline_hints + (("unfinished",) if hint is not None else ())
    pending = replace(move, wording="replay_fix.next", facts={**move.facts, **facts})
    return replace(state, unfinished_line=unfinished, inline_hints=inline_hints, pending=pending)


def _replay_solved(state: TutorState, thinking_map: graph.ThinkingMap, move: Move) -> Step:
    """The original is complete and every replay line checked. Credit: +2 when repaired independently (not again
    after a self-catch), +1 after a worked or faded example, nothing after a reveal."""
    brk = state.active_break
    replay = thinking_map.replay
    assert replay is not None
    learner = state.learner
    breaks = tuple(b for b in (*state.closed_breaks, brk) if b is not None)
    if any(b.used_example for b in breaks):
        learner = score_event(learner, "repair:original", GripEvent.REPAIR_AFTER_EXAMPLE, "after worked or faded practice")
    elif not state.revealed and not (brk is not None and brk.repaired and brk.located is Location.NO_HINT and any(e.event is GripEvent.SELF_CATCH for e in learner.ledger)):
        learner = score_event(learner, "repair:original", GripEvent.INDEPENDENT_REPAIR, "replay complete and verified")
    if brk is not None:
        brk = replace(brk, repaired=True)
    state = replace(state, learner=learner, active_break=brk, original_solved=True, solved_lines=tuple(line.text for line in replay.lines),
                    last=Last(MoveType.REPLAY, Result.SOLVED))  # fmt: skip
    return advance(state, thinking_map)


_HANDLERS: Mapping[tuple[InputKind, type], Any] = MappingProxyType(
    {
        (InputKind.CONFIDENCE, ConfidenceGivenEvent): _on_confidence,
        (InputKind.NODE, LocateTappedEvent): _on_locate,
        (InputKind.CHOICE, OptionChosenEvent): _on_option,
        (InputKind.ACK, AcknowledgedEvent): _on_ack,
        (InputKind.LINES, TwinAnsweredEvent): _on_lines,
        (InputKind.TEXT, ExplanationGivenEvent): _on_text,
    }
)


# The student's view of the open move.


class OptionView(Schema):
    """One option: its language-independent ID and its label."""

    id: str
    label: str


class MoveView(Schema):
    """The open move as the student sees it: wording, option labels, approved structured payloads, and the actions
    always allowed (stop, skip, another way, reveal request). No answer key, hypothesis, Grip or regime."""

    id: str
    type: MoveType
    target_node: str | None
    text: str
    input: InputKind
    options: list[OptionView]
    nodes: list[str]
    visual: dict[str, Any] | None
    twin: dict[str, Any] | None
    actions: list[str]


_CARD_MOVES = frozenset({MoveType.CONFIRM_INTENT, MoveType.CONFIRM_REVISION, MoveType.REINTERPRET})


def move_view(state: TutorState | None, language: Language) -> dict[str, Any] | None:
    """The open screen-level move for the student view; None when the cards carry the question (the map) or there is
    no tutor. The open move's answer, probe and twin internals never leave the server."""
    if state is None or state.pending is None or state.pending.type in _CARD_MOVES:
        return None
    move = state.pending
    templates = load_move_templates()
    wording = _wording(templates, move.wording)
    facts = dict(move.facts)
    options = [OptionView(id=option, label=_option_label(templates, wording, option, language, facts)) for option in move.options]
    view = MoveView(
        id=move.id,
        type=move.type,
        target_node=move.target_node,
        text=say(wording.text, language, facts) if wording is not None else "",
        input=move.input,
        options=options,
        nodes=list(move.nodes),
        visual=_plain(move.visual) if move.visual is not None else None,
        twin=twins.twin_view(move.twin) if move.twin is not None else None,
        actions=list(move.actions),
    )
    return view.model_dump(mode="json")


# The view fields of M6 part 3 (D46): verdict, revealed turning point and last safe step, and the line after an answer.

# The verdict on the verified original. Partial work, an answer alone, an unclear reading and an unsupported question
# all give "can't fully check": nothing there can be called right or wrong yet.
_VERDICTS: Mapping[AttemptRoute, Verdict] = MappingProxyType({
    AttemptRoute.DIAGNOSE: Verdict.NOT_YET,
    AttemptRoute.CORRECT_ANSWER_TRAP: Verdict.RIGHT_ANSWER_BROKEN_STEP,
    AttemptRoute.CORRECT: Verdict.CHECKS_OUT,
})  # fmt: skip

# How a break counts as revealed: the student's tick on its card, their tap (with or without a hint), or the policy's
# reveal after bounded attempts. A twin break is off the map, so it never marks a card.
_REVEALED = frozenset({Location.CARD, Location.NO_HINT, Location.HINT, Location.REVEALED})

# The moves whose answers get a line: a diagnostic probe and the counterexample ("run your rule").
_EXPLAINED = frozenset({MoveType.PROBE, MoveType.RUN_YOUR_RULE})


def verdict(state: TutorState) -> Verdict:
    """The verdict on the verified original, from its attempt route: never where the problem is or what the answer is."""
    return _VERDICTS.get(state.route, Verdict.CANNOT_CHECK)


def revealed_break(state: TutorState) -> BreakState | None:
    """The original break once it is revealed (ticked, located or shown by the policy), kept after it closes."""
    for brk in (*state.closed_breaks, state.active_break):
        if brk is not None and brk.branch is Branch.ORIGINAL and brk.node_id is not None and brk.located in _REVEALED:
            return brk
    return None


def _last_safe_node(thinking_map: graph.ThinkingMap, turning_point: str) -> str | None:
    """The card holding the verified last safe checkpoint, chosen as graph.start_replay chooses its start: the last
    checkpoint line that is not on the turning point. None when only the question is safe (a setup error)."""
    node_of = {line.id: node.id for node in thinking_map.nodes for line in node.lines}
    anchors = [name for name in thinking_map.attempt.last_safe.line_id.split("+") if name in node_of]
    return next((node_of[name] for name in reversed(anchors) if node_of[name] != turning_point), None)


def _last_probe_option(brk: BreakState | None) -> str | None:
    """The option of the last probe answer the diagnosis recorded ("probe_id: option"), read only."""
    if brk is None or brk.diagnosis is None:
        return None
    answers = [record for record in brk.diagnosis.evidence if record.kind is EvidenceKind.PROBE_ANSWER]
    return answers[-1].detail.partition(": ")[2] if answers else None


def answer_feedback(state: TutorState, language: Language) -> str | None:
    """One plain line about the last probe or counterexample answer, shown with the move that follows it. When the
    answer found the key fact (the evidence that sets rule_shown), the line names the invalid operation and why, from
    the library entry's approved wording; otherwise it says what the answer shows. Only approved wording and the
    {var} fact: it never states a value, a root or an answer the student has not found (spec 11.2)."""
    last, brk = state.last, state.active_break
    if last is None or last.move not in _EXPLAINED or state.pending is None:
        return None
    templates = load_move_templates()
    facts = {"var": brk.variable if brk is not None and brk.variable else state.variable}
    probe = last.move is MoveType.PROBE
    if last.result is Result.CORRECT:
        named = templates.named.get(brk.bug_id) if brk is not None and brk.bug_id is not None else None
        if named is not None:
            return say(named, language, facts)
        key = "probe_key" if probe else "rule_key"
    elif last.result is Result.DONT_KNOW:
        key = "not_sure"
    elif last.result is Result.WRONG:
        key = "something_else" if probe and _last_probe_option(brk) == SOMETHING_ELSE else ("probe_other" if probe else "rule_other")
    else:
        return None
    text = templates.feedback.get(key)
    return say(text, language, facts) if text is not None else None


def view_fields(state: TutorState | None, thinking_map: graph.ThinkingMap) -> dict[str, Any]:
    """The fields session.py adds to the student view once tutoring has started (D46): the verdict, the revealed
    turning point and its last safe step (None before the reveal), and the line after an answer. Nothing private."""
    if state is None:
        return {}
    brk = revealed_break(state)
    turning_point = brk.node_id if brk is not None else None
    fields = TutoringViewFields(
        verdict=verdict(state),
        turning_point=turning_point,
        last_safe=_last_safe_node(thinking_map, turning_point) if turning_point is not None else None,
        feedback=answer_feedback(state, thinking_map.language),
        wrong_line=wrong_line_view(state, thinking_map.language),  # UI redesign B
        replay_solved=state.original_solved,
        unfinished_line=unfinished_line_view(state, thinking_map.language),  # pre-freeze fix
    )
    return fields.model_dump(mode="json")


# UI redesign B: what the map shows about the student's own lines once tutoring has started.


def wrong_line_view(state: TutorState, language: Language) -> WrongLineView | None:
    """The last replay line, when it did not hold: the student's own text, one plain explanation (the library's named
    step when a rule reproduces it, else "This line doesn't follow from the one above.") and, after a new error, one
    hint. Approved wording and the hint's approved facts only: never a value the student has not found (spec 11.2)."""
    wrong = state.wrong_line
    if wrong is None:
        return None
    templates = load_move_templates()
    named = templates.named.get(wrong.bug_id) if wrong.bug_id is not None else None
    plain = templates.replay_fix.get("line")
    note_text = named if named is not None else (plain.text if plain is not None else None)
    hint_wording = _wording(templates, wrong.hint) if wrong.hint is not None else None
    return WrongLineView(
        line_id=wrong.line_id,
        text=wrong.text,
        note=say(note_text, language, {"var": _variable_for(state)}) if note_text is not None else "",
        hint=say(hint_wording.text, language, wrong.hint_facts) if hint_wording is not None else None,
        visual=_plain(wrong.visual) if wrong.visual is not None and hint_wording is not None else None,
    )


def unfinished_line_view(state: TutorState, language: Language) -> WrongLineView | None:
    """Pre-freeze fix: the last replay line when it holds but still has the unknown on the right side: the student's
    own text, one approved note (it is true, but not an answer yet) and one hint toward a route that keeps every
    solution. Approved wording only; no value (spec 11.2)."""
    unfinished = state.unfinished_line
    if unfinished is None:
        return None
    templates = load_move_templates()
    note = templates.replay_fix.get("unfinished")
    hint_wording = _wording(templates, unfinished.hint) if unfinished.hint is not None else None
    return WrongLineView(
        line_id=unfinished.line_id,
        text=unfinished.text,
        note=say(note.text, language, {"var": _variable_for(state)}) if note is not None else "",
        hint=say(hint_wording.text, language, unfinished.hint_facts) if hint_wording is not None else None,
        visual=None,
    )


def holding_cards(thinking_map: graph.ThinkingMap) -> frozenset[str]:
    """Original cards the student confirmed whose maths holds: every main line on the card verified safe from the
    question (spec 4.4: "optionally acknowledge valid maths separately"). Never a card before it is confirmed, the
    broken card, a card with a carried-forward, unverified or unreadable line, or crossed-out work."""
    holding: set[str] = set()
    for node in thinking_map.nodes:
        intent = thinking_map.intents.get(node.id)
        if node.branch is not Branch.ORIGINAL or intent is None or intent.status is not IntentStatus.CONFIRMED:
            continue
        main = [line.id for line in node.lines if line.mark is LineMark.MAIN]
        if main and all(_line_holds(thinking_map, line_id) for line_id in main):
            holding.add(node.id)
    return frozenset(holding)


def _line_holds(thinking_map: graph.ThinkingMap, line_id: str) -> bool:
    """A written line that is locally valid and safe on the route (not the break, not built on it, not unchecked)."""
    if line_id in thinking_map.unreadable:
        return False
    check = thinking_map.attempt.line(line_id)
    return check.global_status is GlobalStatus.SAFE and check.local_status in (LocalStatus.VALID, LocalStatus.VALID_CONDITIONAL)


def replay_line_statuses(thinking_map: graph.ThinkingMap) -> dict[str, NodeStatus]:
    """A status for every typed replay line, as each one is added: the map's own (holds as verified, not checked), and
    for the lines it leaves blank, does not hold (the line breaks), based on an earlier result (built on a broken line)
    or not checked (built on an unchecked line)."""
    replay = thinking_map.replay
    if replay is None:
        return {}
    statuses = dict(graph.revealed_statuses(thinking_map))
    found: dict[str, NodeStatus] = {}
    for edge in replay.edges:
        check = edge.check
        if edge.node_id in statuses:
            found[edge.node_id] = statuses[edge.node_id]
        elif check.local_status is LocalStatus.INVALID or check.global_status in (GlobalStatus.FIRST_BREAK, GlobalStatus.INDEPENDENT_BREAK):
            found[edge.node_id] = NodeStatus.DOES_NOT_HOLD
        elif check.global_status is GlobalStatus.CARRIED_FORWARD:
            found[edge.node_id] = NodeStatus.BASED_ON_EARLIER
        elif check.global_status is GlobalStatus.UNVERIFIED:
            found[edge.node_id] = NodeStatus.NOT_CHECKED
    return found


def _plain(value: Any) -> Any:
    """A structured payload as plain JSON data (read-only mappings and tuples become dicts and lists)."""
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _wording(templates: MoveTemplates, key: str) -> _Choice | None:
    """The wording for a key such as "probes.qe_divide_nonzero" or "explain_why"."""
    group, _, name = key.partition(".")
    if not name:
        return templates.moves.get(group)
    section: Mapping[str, _Choice] = getattr(templates, group, {})
    return section.get(name)


def _option_label(templates: MoveTemplates, wording: _Choice | None, option: str, language: Language, facts: Mapping[str, str]) -> str:
    """An option's label: the move's own wording, else the common labels (not sure, something else), else the ID."""
    if wording is not None and option in wording.options:
        return say(wording.options[option], language, facts)
    if option in templates.common:
        return say(templates.common[option], language, facts)
    return option


def hidden_card_asks(state: TutorState | None, thinking_map: graph.ThinkingMap, phase: Phase) -> set[str]:
    """Cards whose question the view should not show: cards outside the 1-3 the policy asks about, and every card
    once the map is no longer the open move."""
    if state is None:
        return set()
    asking = {node_id for node_id, intent in thinking_map.intents.items() if intent.ask is not None}
    if phase in (Phase.MAP, Phase.REINTERPRET) and state.pending is not None and state.pending.type is MoveType.CONFIRM_INTENT:
        return asking - set(cards_to_ask(state, thinking_map))
    return asking


def card_event_allowed(state: TutorState | None, thinking_map: graph.ThinkingMap, phase: Phase, node_id: str) -> bool:
    """Whether a card event may be applied now: only on a card the policy is asking about, while the map is open."""
    if state is None:
        return True
    return node_id not in hidden_card_asks(state, thinking_map, phase)


# The final card (spec 4.8).


class CardBreak(Schema):
    """Where the thinking turned: the card's title and lines, and the stage in plain words."""

    node_id: str | None
    title: str | None
    lines: list[str]
    stage: str


class HelpStepView(Schema):
    """One help step on the card: its kind and, in approved wording, what it showed. Never an answer."""

    kind: Literal["probe", "counterexample", "picture", "worked", "faded"]
    text: str


class CardSummary(Schema):
    """The summary fields of spec 4.8, in plain words, in the session's language."""

    break_point: CardBreak | None
    cause: str
    stayed_valid: list[str]
    repaired: list[str]
    assistance: str
    transfer: str
    open_issues: list[str]
    explanation: str | None  # the student's own words, never generated
    explanation_note: str | None  # "Not yet explained independently" when they did not explain
    avoid_tip: str | None = None  # UI redesign B: "How to avoid this next time", when a library rule reproduces the break
    # UI part B follow-up: "Why it doesn't work" (the named invalid step of the original break, when a library rule
    # reproduces it) and "What helped" (each help the student went through, in order, with one line on what it showed).
    why: str | None = None
    help_steps: list[HelpStepView] = Field(default_factory=list)


class CardDiff(Schema):
    """Original vs revised for the Thinking Diff: the student's own lines on both sides."""

    original: list[str]
    revised: list[str]
    turning_point: str | None
    last_safe: str | None


class CardView(Schema):
    """GET .../card: the outcome, the summary, the diff, one next-day practice question (question only) and, only
    after a confirmed reveal, the answer set."""

    outcome: rubric.Resolution
    outcome_label: str
    summary: CardSummary
    diff: CardDiff
    practice: dict[str, Any] | None
    revealed_answer: str | None
    practice_set: list[dict[str, Any]] = Field(default_factory=list)  # UI redesign B: "Try these", questions only


# "Try these" on the card (UI redesign B): this many practice questions, each from its own seed.
PRACTICE_SET_SIZE = 2


def card_available(phase: Phase) -> bool:
    """A card exists once tutoring has ended (the card or an honest stop)."""
    return phase in (Phase.CARD, Phase.HONEST_STOP)


def resolution_evidence(state: TutorState, ended: bool = True) -> rubric.ResolutionEvidence:
    """What the session has shown, for the resolution gate (separate from Grip)."""
    breaks = tuple(b for b in (*state.closed_breaks, state.active_break) if b is not None)
    diagnostic = state.diagnostic
    return rubric.ResolutionEvidence(
        supported=state.route is not AttemptRoute.UNSUPPORTED,
        original_correct=state.route is AttemptRoute.CORRECT,
        original_complete=state.original_solved or state.route is AttemptRoute.CORRECT,
        replay_checked=state.original_solved,
        explanation=state.explanation_score,
        twin=state.twin_status,
        twin_diagnostic=bool(diagnostic is not None and diagnostic.diagnostic),
        twin_independent=state.twin_status is not None and not state.revealed,
        assisted=any(b.used_example for b in breaks) or state.candidate_disclosed,
        revealed=state.revealed,
        ended=ended,
        help_strategies=help_strategies(state),
    )


# Help moves by kind of strategy (spec 9.4 rungs R3-R5). Worked and faded twins are one strategy, "worked -> faded ->
# yours"; another representation or another prerequisite is more of the same kind, not a different strategy.
_HELP_KINDS: Mapping[MoveType, str] = MappingProxyType(
    {
        MoveType.RUN_YOUR_RULE: "counterexample",
        MoveType.REPRESENT: "representation",
        MoveType.STEP_DOWN: "prerequisite",
        MoveType.WORKED_TWIN: "parallel example",
        MoveType.FADED_TWIN: "parallel example",
    }
)


def help_strategies(state: TutorState) -> int:
    """How many materially different help strategies the student was actually given. Counted from the moves offered
    (state.trace): a strategy that could not be built was never offered, so it does not count."""
    return len({_HELP_KINDS[move] for move in state.trace if move in _HELP_KINDS})


def card_view(state: TutorState, thinking_map: graph.ThinkingMap) -> dict[str, Any]:
    """The card data. Uses only the student's own lines, template wording and verified outcomes; the next-day
    practice twin is sent as its question only (checking it later is M6)."""
    language = thinking_map.language
    templates = load_move_templates()
    text = lambda key: say(templates.card[key], language, {"var": state.variable})  # noqa: E731
    outcome = rubric.resolution_outcome(resolution_evidence(state))
    brk = state.closed_breaks[0] if state.closed_breaks else state.active_break
    by_id = {node.id: node for node in thinking_map.nodes}
    break_view = None
    if brk is not None:
        node = by_id.get(brk.node_id or "")
        stage = brk.diagnosis.address.stage.value if brk.diagnosis is not None else Stage.PROCESS.value
        break_view = CardBreak(
            node_id=brk.node_id,
            title=node.title if node is not None else None,
            lines=[line.text for line in node.lines] if node is not None else [],
            stage=say(templates.stages[stage], language, {}),
        )
    cause = text("cause_unclear")
    if brk is not None and brk.diagnosis is not None and brk.diagnosis.address.cause is not Cause.UNKNOWN and brk.bug_id in templates.causes:
        cause = say(templates.causes[brk.bug_id], language, {"var": state.variable})
    replay = thinking_map.replay
    safe_ids = {line.id for line in replay.safe_lines} if replay is not None else _safe_line_ids(thinking_map)
    # Safe steps on the route, plus crossed-out work that was valid: both stayed valid and are worth naming.
    stayed = [line.text for line in thinking_map.lines if line.id in safe_ids or (line.status is LineStatus.CROSSED_OUT and _check_ok(thinking_map, line.id))]
    open_issues: list[str] = []
    if outcome not in (rubric.Resolution.SOLVED_INDEPENDENTLY, rubric.Resolution.VERIFIED_ORIGINAL_CORRECT) and brk is not None:
        open_issues.append(say(templates.open_issues.get(brk.bug_id or "", templates.open_issues["unknown"]), language, {"var": state.variable}))
    explained = state.explanation is not None and state.explanation_score not in (None, 0)
    tip = templates.tips.get(brk.bug_id) if brk is not None and brk.bug_id is not None else None
    # "Why it doesn't work" is about the original break, even when a later break (a new error in the replay) is open.
    original = next((b for b in (*state.closed_breaks, state.active_break) if b is not None and b.branch is Branch.ORIGINAL), None)
    named = templates.named.get(original.bug_id) if original is not None and original.bug_id is not None else None
    summary = CardSummary(
        break_point=break_view,
        cause=cause,
        stayed_valid=stayed,
        repaired=list(state.solved_lines),
        assistance=text(_assistance_key(state)),
        transfer=text(_transfer_key(state)),
        open_issues=open_issues,
        explanation=state.explanation,
        explanation_note=None if explained else text("not_explained"),
        avoid_tip=say(tip, language, {"var": state.variable}) if tip is not None else None,
        why=say(named, language, {"var": state.variable}) if named is not None else None,
        help_steps=[HelpStepView(kind=record.kind, text=say(templates.help_steps[record.key], language, {"var": state.variable}))  # type: ignore[arg-type]
                    for record in state.help_log if record.key in templates.help_steps],  # fmt: skip
    )
    diff = CardDiff(
        original=[line.text for line in thinking_map.lines],
        revised=list(state.solved_lines) or ([line.text for line in replay.lines] if replay is not None else []),
        turning_point=replay.turning_point if replay is not None else (brk.node_id if brk is not None else None),
        last_safe=replay.from_node if replay is not None else None,
    )
    shown = tuple(t for t in (state.worked, state.faded, state.diagnostic) if t is not None)
    practice = twins.build_twin(brk.bug_id if brk else None, state.question, twins.TwinKind.PRACTICE, state.seed, avoid=shown)
    view = CardView(
        outcome=outcome,
        outcome_label=text(f"outcome_{outcome.value.lower()}"),
        summary=summary,
        diff=diff,
        practice=_question_only(twins.twin_view(practice)) if practice is not None else None,
        revealed_answer=_revealed_answer(state) if state.revealed else None,
        practice_set=_practice_set(state, brk.bug_id if brk else None, shown + ((practice,) if practice is not None else ())),
    )
    return view.model_dump(mode="json")


def _practice_set(state: TutorState, bug_id: str | None, used: Sequence[twins.Twin]) -> list[dict[str, Any]]:
    """"Try these": practice twins for this mistake (the question's own shape when no rule reproduces it), each from
    its own seed and different from every twin already used, the next-day question and each other. Questions only:
    their answers stay server-side (spec 11.2)."""
    found: list[dict[str, Any]] = []
    avoid = list(used)
    for offset in range(1, PRACTICE_SET_SIZE + 1):
        twin = twins.build_twin(bug_id, state.question, twins.TwinKind.PRACTICE, state.seed + offset, avoid=tuple(avoid))
        if twin is not None:
            avoid.append(twin)
            found.append(_question_only(twins.twin_view(twin)))
    return found


def _question_only(view: Mapping[str, Any]) -> dict[str, Any]:
    """A practice twin for the card: its id and question only (checking it later is M6)."""
    return {key: value for key, value in view.items() if key in ("id", "kind", "question_text")}


def _safe_line_ids(thinking_map: graph.ThinkingMap) -> set[str]:
    """Active lines verified safe on the original route."""
    return {line.line_id for line in thinking_map.attempt.lines if line.global_status is GlobalStatus.SAFE and line.status is LineStatus.ACTIVE}


def _check_ok(thinking_map: graph.ThinkingMap, line_id: str) -> bool:
    """Whether a line is locally valid (crossed-out valid work is kept as evidence of what stayed valid)."""
    return thinking_map.attempt.line(line_id).local_status is LocalStatus.VALID


def _assistance_key(state: TutorState) -> str:
    """How much help was given: none, hints (locate hint, counterexample, representation, prerequisite, or a hint under
    a replay line that did not hold), a worked example, or the solution shown."""
    breaks = tuple(b for b in (*state.closed_breaks, state.active_break) if b is not None)
    if state.revealed:
        return "assistance_revealed"
    if any(b.used_example for b in breaks):
        return "assistance_worked"
    if state.candidate_disclosed or state.inline_hints or any(b.tried or b.located in (Location.HINT, Location.REVEALED) for b in breaks):
        return "assistance_hints"
    return "assistance_none"


def _transfer_key(state: TutorState) -> str:
    """The unseen twin's result in plain words; not assessed when it was never attempted."""
    if state.twin_status is twins.TwinStatus.CORRECT:
        return "transfer_passed"
    if state.twin_status in (twins.TwinStatus.SAME_BUG, twins.TwinStatus.DIFFERENT_ERROR):
        return "transfer_not_yet"
    return "transfer_not_assessed"


def _revealed_answer(state: TutorState) -> str | None:
    """The answer set from the private reference, shown only after the student confirmed the reveal."""
    reference = build_reference(state.question)
    if isinstance(reference.solutions, FiniteSet):
        return " or ".join(f"{state.variable} = {sstr(value)}" for value in sorted(reference.solutions, key=lambda v: float(v)))
    if reference.value is not None:
        return sstr(reference.value)
    return None


# The evaluator inspector (spec 4.9): sanitized decision records read from the actual tutor state. Nothing here is
# decorative: every value comes from the state. Never included: a move's or probe's answer key, a hypothesis's
# predicted option, a twin's answers or steps, the break fact's values (lost or gained roots, conditions), the
# reference, model-written wording (it could name a root) or model reasoning.


def inspector_records(state: TutorState) -> dict[str, Any]:
    """The tutor's part of GET .../inspector, as fields of schemas.InspectorView."""
    brk = state.active_break
    learner = state.learner
    return {
        "route": state.route.value,
        "active_break": _inspect_break(brk) if brk is not None else None,
        "closed_breaks": [_inspect_break(closed) for closed in state.closed_breaks],
        "hypotheses": _inspect_hypotheses(brk.diagnosis) if brk is not None and brk.diagnosis is not None else [],
        "grip": InspectorGrip(
            value=learner.grip,
            page_prior=learner.page_prior,
            page_features=[InspectorFeature(feature=feature.value, weight=PAGE_WEIGHTS[feature]) for feature in learner.page_features],
            regime=learner.regime.value,
            rung=learner.rung,
            substantive_turns=learner.substantive_turns,
            substantive_budget=MAX_SUBSTANTIVE_MOVES,
            engagement=learner.engagement,
            disengaged=learner.disengaged,
            ledger=[
                InspectorLedgerEntry(action_id=entry.action_id, event=entry.event.value, delta=entry.delta, grip_after=entry.grip_after,
                                     regime_after=entry.regime_after.value, note=entry.note)  # fmt: skip
                for entry in learner.ledger
            ],
        ),
        "next_move": _inspect_move(state.pending) if state.pending is not None else None,
        "twins": [
            InspectorTwin(role=role, kind=twin.kind.value, diagnostic=twin.diagnostic, question_text=twin.question_text,
                          rejected=[InspectorRejection(candidate=candidate, why=why) for candidate, why in twin.rejected])  # fmt: skip
            for role, twin in (("worked", state.worked), ("faded", state.faded), ("diagnostic", state.diagnostic))
            if twin is not None
        ],
        "unavailable": list(state.unavailable),
        "calls": [InspectorModelCall(purpose=c.purpose, model=c.model, requests=c.requests, latency_ms=c.latency_ms) for c in state.model_log],
    }


def _inspect_break(brk: BreakState) -> InspectorBreak:
    """A break address without values: the location, stage and cause (with certainty), and the edge's check kind and
    relation; the lost or gained roots and the conditions are left out (they come from the reference)."""
    address = brk.diagnosis.address if brk.diagnosis is not None else None
    return InspectorBreak(
        index=brk.index,
        branch=brk.branch.value if brk.branch is not None else None,
        edge_id=brk.edge_id,
        line_id=brk.line_id,
        node_id=brk.node_id,
        located=brk.located.value if brk.located is not None else None,
        bug_id=brk.bug_id,
        location_kind=address.location.kind.value if address is not None else None,
        stage=address.stage.value if address is not None else None,
        stage_certainty=address.stage_certainty.value if address is not None else None,
        cause=address.cause.value if address is not None else None,
        cause_certainty=address.cause_certainty.value if address is not None else None,
        candidate_causes=[cause.value for cause in address.candidate_causes] if address is not None else [],
        fact=address.fact.split(";")[0] if address is not None else None,  # "L1->L3: equation LOST": no values
        fact_provenance=address.fact_provenance if address is not None else None,
    )


def _inspect_hypotheses(diagnosis: Diagnosis) -> list[InspectorHypothesis]:
    """Rival hypotheses by heuristic weight, each with the evidence for and against it (predictions left out: a
    predicted option is a probe's answer key)."""
    records = {record.id: record for record in diagnosis.evidence}
    evidence = lambda ids: [InspectorEvidence(id=i, kind=records[i].kind.value, detail=records[i].detail) for i in ids]  # noqa: E731
    return [
        InspectorHypothesis(
            id=hypothesis.id,
            cause=hypothesis.cause.value,
            stage=hypothesis.stage.value,
            source=hypothesis.source.value,
            rule=None if hypothesis.source.value == "model" else hypothesis.rule,
            bug_id=hypothesis.bug_id,
            reproduction=hypothesis.reproduction.status.value,
            weight=round(weight, 4),
            evidence_for=evidence(diagnosis.evidence_for(hypothesis.id)),
            evidence_against=evidence(diagnosis.evidence_against(hypothesis.id)),
        )
        for hypothesis, weight in diagnosis.ranked()
    ]


def _inspect_move(move: Move) -> InspectorMove:
    """The open move: its type, phase, rung, strategy and the rule that chose it; option ids only."""
    return InspectorMove(
        id=move.id, type=move.type.value, phase=move.phase.value, rule=move.rule, rung=move.rung, strategy=move.strategy,
        target_node=move.target_node, options=list(move.options),
    )  # fmt: skip
