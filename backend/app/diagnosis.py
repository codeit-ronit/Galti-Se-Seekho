"""Diagnosis: break address, executable misconception bugs, rival hypotheses, and probes chosen by information gain.

Pipeline part: diagnosis (IMPLEMENTATION.md sections 7.5, 8.1 to 8.4). Used by the tutoring policy and session
reducer (M4). Talks to:
- verify.py: the verified attempt (first break, line results, last safe checkpoint) and exact identity checks;
- reference.py: question reading, exact solution sets and the die-event calculator;
- parser.py: the safe parser, for the confirmed break line and the checkpoint's values (never eval or sympify);
- bugs.py: the approved executable rules and counterexample generators, run in their own bounded worker;
- worker.py: the verifier's bounded worker, for quadratic coefficients of the checkpoint equation;
- llm.py: optional rival hypotheses from the text model (prompts/hypotheses.md), validated by Pydantic;
- data/misconceptions.yaml and data/prerequisites.yaml: the P0 library and the prerequisite chains.

Rules kept here:
- A verified mathematical fact (a lost root) is never a verified belief: causes and stages are only ever
  tentative or unknown. The break's location and maths fact are the only verified parts.
- Executable rules are the handwritten functions in bugs.py's approved registry. Nothing a model or a student
  writes is executed; a model may only name an approved function ID.
- Reproduction applies a rule to the verified context and compares its output with the observed invalid line.
  Slips and intentions are not executable; they use other evidence (probe answers, the student's own words).
- Weights are heuristic ranking aids, not probabilities: equal priors, x2 reproduced, x0.3 not reproduced,
  x0.1 direct contradiction, x1.5 matching verified signature, Bayes updates from probe answers. Each piece of
  evidence has an ID and is counted once. UNKNOWN is always kept, and no cause is forced.
Everything here is server-side (probe answers are private keys).
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sympy import Add, Basic, Expr, FiniteSet, Integer, Mul, Pow, S, Set, Symbol, degree, expand, sstr

from app import worker
from app.bugs import (
    APPROVED_COUNTEREXAMPLE_IDS,
    APPROVED_FUNCTION_IDS,
    N,
    BugContext,
    Prediction,
    ap_first_and_difference,
    formula_inputs,
    quadratic_abc,
    run_bug,
    square_and_constant,
)
from app.llm import LLMError, LLMProvider, failure_detail
from app.parser import PROBABILITY, UnsupportedSyntax, parse_statement, symbol
from app.reference import Event, QuestionKind, Relation, parse_question, solution_set
from app.schemas import Stage
from app.verify import AttemptResult, CheckKind, LineResult, LineStatus, StudentLine, identity_relation

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
LIBRARY_PATH = DATA_DIR / "misconceptions.yaml"
PREREQUISITES_PATH = DATA_DIR / "prerequisites.yaml"
PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "hypotheses.md"

# Ranking factors (spec 8.1). Heuristic, configurable here, never shown to a student as a percentage.
DEFAULT_PRIOR = 1.0  # equal priors: library presence is retrieval convenience, not known prevalence
REPRODUCED_FACTOR = 2.0
NOT_REPRODUCED_FACTOR = 0.3
CONTRADICTION_FACTOR = 0.1
SIGNATURE_FACTOR = 1.5
MAX_RIVALS = 4  # 2-4 meaningful rivals, plus UNKNOWN
# Completion budget for the hypotheses call. gpt-oss spends part of it on hidden reasoning; at llm.py's default of
# 1024 every live call in the first frozen eval batch failed Groq's schema check (M7 part 3), so it matches the
# raised budgets of the other gpt-oss calls (rubric 2000, card wording 3000).
HYPOTHESES_MAX_TOKENS = 3000
# Probes (spec 8.3).
PREDICTED_SHARE, UNSURE_SHARE, REST_SHARE = 0.80, 0.10, 0.10
NOT_SURE, SOMETHING_ELSE = "not_sure", "something_else"  # added to every probe
STOP_WEIGHT = 0.75  # stop cause probes at top weight >= .75 when relevant evidence exists (not calibrated accuracy)
NEGLIGIBLE_EIG_BITS = 0.01  # below this a probe would only fill a turn
SLIP_ID, UNKNOWN_ID = "SLIP", "UNKNOWN"
MAX_STUDENT_TEXT = 300  # characters of a student's own explanation kept as qualitative evidence


class LibraryError(ValueError):
    """The misconception library or prerequisite data failed validation."""


# Diagnosis types.



class Cause(StrEnum):
    """Suspected cause of a break (spec 7.5)."""

    SLIP = "slip"
    WRONG_RULE = "wrong_rule"
    MISCONCEPTION = "misconception"
    MISREAD = "misread"
    UNSUITABLE_STRATEGY = "unsuitable_strategy"
    UNKNOWN = "unknown"
    MULTIPLE = "multiple"


class Certainty(StrEnum):
    """How settled one part of a break address is. Beliefs are never VERIFIED."""

    VERIFIED = "verified"  # only the location and the mathematical fact
    TENTATIVE = "tentative"
    UNKNOWN = "unknown"


class LocationKind(StrEnum):
    """Where a break sits (spec 7.5). M1's verifier yields edges, setup lines and margin links."""

    EDGE = "edge"
    SETUP = "setup"
    MARGIN_LINK = "margin_link"
    OMITTED_OPERATION = "omitted_operation"
    FINAL_ENCODING = "final_encoding"
    IMPASSE = "impasse"


class Source(StrEnum):
    """Where a hypothesis came from."""

    LIBRARY = "library"
    MODEL = "model"
    GENERIC = "generic"  # the generic slip hypothesis
    STUDENT = "student"  # the student's own explanation
    UNKNOWN = "unknown"


class ReproductionStatus(StrEnum):
    """Result of running an executable rule on the verified context."""

    REPRODUCED = "reproduced"  # the rule's output matches the observed invalid line
    NOT_REPRODUCED = "not_reproduced"  # same kind of output, different value
    NOT_APPLICABLE = "not_applicable"  # the rule predicts a different kind of thing, or does not apply here
    NOT_EXECUTABLE = "not_executable"  # slips, intentions and other unobservable explanations
    UNDECIDED = "undecided"  # timeout or an undecided comparison


class EvidenceKind(StrEnum):
    """What one evidence record is."""

    REPRODUCED = "reproduced"
    NOT_REPRODUCED = "not_reproduced"
    CONTRADICTION = "contradiction"  # the student's own verified work contradicts the rule's prediction
    SIGNATURE = "signature"
    PROBE_ANSWER = "probe_answer"
    STUDENT_REJECTED = "student_rejected"
    STUDENT_CAUSE = "student_cause"


@dataclass(frozen=True)
class BreakLocation:
    """The verified place of a break: an edge of the route and the line it ends at."""

    edge_id: str
    line_id: str
    kind: LocationKind


@dataclass(frozen=True)
class BreakAddress:
    """BreakAddress = location x stage x cause, with explicit uncertainty (spec 7.5)."""

    location: BreakLocation
    stage: Stage
    stage_certainty: Certainty
    cause: Cause
    cause_certainty: Certainty
    fact: str  # the verified mathematical fact, e.g. "L1->L3: LOST; lost 0; needs x != 0"
    fact_provenance: str
    candidate_causes: tuple[Cause, ...] = ()

    def __post_init__(self) -> None:
        """A verified lost root is not a verified belief: stage and cause can never be VERIFIED."""
        if Certainty.VERIFIED in (self.stage_certainty, self.cause_certainty):
            raise ValueError("a stage or cause is never verified, only tentative or unknown")
        if (self.cause is Cause.UNKNOWN) != (self.cause_certainty is Certainty.UNKNOWN):
            raise ValueError("an unknown cause has unknown certainty, and only then")


@dataclass(frozen=True)
class Observation:
    """What the student's break line says, after substituting verified named values."""

    line_id: str
    roots: tuple[Basic, ...] | None = None
    equations: tuple[Expr, ...] | None = None
    named: Mapping[str, tuple[Basic, ...]] = field(default_factory=dict)  # every value of a named chain

    def kinds(self) -> set[str]:
        """Observable kinds, matched against each library entry's trigger.observes."""
        kinds = {key.split("@")[0] for key in self.named}
        if self.roots or self.equations:
            kinds.add("solutions")
        return kinds


@dataclass(frozen=True)
class Reproduction:
    """Outcome of the reproduction test for one hypothesis."""

    status: ReproductionStatus
    detail: str = ""
    predicted: str = ""
    contradiction: str = ""  # set when the student's own verified work contradicts the rule's prediction


@dataclass(frozen=True)
class Hypothesis:
    """One rival explanation of the break (spec 8.1)."""

    id: str
    cause: Cause
    stage: Stage
    rule: str  # the student's rule or action, as a short statement
    source: Source
    bug_id: str | None = None  # library entry whose approved function makes this executable
    params: Mapping[str, Any] = field(default_factory=dict)
    reproduction: Reproduction = Reproduction(ReproductionStatus.NOT_EXECUTABLE)
    predictions: Mapping[str, str] = field(default_factory=dict)  # probe ID -> predicted option ID
    notes: tuple[str, ...] = ()  # labelled qualitative evidence (model or student words); never scored
    prior: float = DEFAULT_PRIOR


@dataclass(frozen=True)
class Evidence:
    """One evidence record. Each ID is counted once; factors multiply the weights of the named hypotheses."""

    id: str
    kind: EvidenceKind
    factors: Mapping[str, float]  # hypothesis ID -> factor (for a probe answer: P(option | hypothesis))
    default_factor: float = 1.0  # for hypotheses not named in factors (a probe answer: the uniform share)
    supports: tuple[str, ...] = ()
    contradicts: tuple[str, ...] = ()
    detail: str = ""


@dataclass(frozen=True)
class Probe:
    """A diagnostic question. Options are IDs (independent of language); the answer is a private key."""

    id: str
    entry_id: str
    summary: str
    options: tuple[str, ...]  # always ends with "not_sure" and "something_else"
    answer: str
    kind: str  # "discriminate" or "self_check"
    burden: int  # 1 (low) to 3 (high)
    self_discovery: bool


@dataclass(frozen=True)
class ProbeChoice:
    """The selected probe, with its expected information gain and likelihood matrix (for the inspector)."""

    probe: Probe
    eig: float
    likelihoods: Mapping[str, Mapping[str, float]]


@dataclass(frozen=True)
class Diagnosis:
    """Server-side diagnosis state for one break: address, hypotheses and the evidence ledger."""

    address: BreakAddress
    context: BugContext
    observation: Observation
    hypotheses: tuple[Hypothesis, ...]
    evidence: tuple[Evidence, ...] = ()
    dropped: tuple[str, ...] = ()  # rivals left out by the cap, with their weights (no silent caps)
    notes: tuple[str, ...] = ()
    model_calls: int = 0

    def hypothesis(self, hypothesis_id: str) -> Hypothesis:
        """The hypothesis with this ID."""
        for hypothesis in self.hypotheses:
            if hypothesis.id == hypothesis_id:
                return hypothesis
        raise KeyError(hypothesis_id)

    def weights(self) -> dict[str, float]:
        """Normalised heuristic weights: priors times every recorded factor, each evidence ID once."""
        return _weights(self.hypotheses, self.evidence)

    def ranked(self) -> list[tuple[Hypothesis, float]]:
        """Hypotheses by weight, highest first (ties by ID for a stable order)."""
        weights = self.weights()
        return sorted(((h, weights[h.id]) for h in self.hypotheses), key=lambda pair: (-pair[1], pair[0].id))

    def evidence_for(self, hypothesis_id: str) -> tuple[str, ...]:
        """IDs of evidence supporting a hypothesis."""
        return tuple(record.id for record in self.evidence if hypothesis_id in record.supports)

    def evidence_against(self, hypothesis_id: str) -> tuple[str, ...]:
        """IDs of evidence contradicting a hypothesis."""
        return tuple(record.id for record in self.evidence if hypothesis_id in record.contradicts)


def _weights(hypotheses: Sequence[Hypothesis], evidence: Sequence[Evidence]) -> dict[str, float]:
    """Multiply priors by each evidence record's factors once, then normalise positive finite values."""
    raw: dict[str, float] = {}
    seen: set[str] = set()
    for hypothesis in hypotheses:
        raw[hypothesis.id] = hypothesis.prior
    for record in evidence:
        if record.id in seen:
            continue  # never double-count one observation
        seen.add(record.id)
        for hypothesis in hypotheses:
            raw[hypothesis.id] *= record.factors.get(hypothesis.id, record.default_factor)
    usable = {key: value for key, value in raw.items() if math.isfinite(value) and value > 0}
    total = sum(usable.values())
    if total <= 0:
        return {key: 1.0 / len(raw) for key in raw} if raw else {}
    return {key: usable.get(key, 0.0) / total for key in raw}


# Library data (backend/data/*.yaml), validated on load.


class _Data(BaseModel):
    """Base for library data: unknown fields are rejected."""

    model_config = ConfigDict(extra="forbid", frozen=True)


Param = int | str | list[int]


class Signature(_Data):
    """Verified facts of a break that match an entry (x1.5): check kinds, relations and required sub-checks."""

    check_kinds: tuple[str, ...]
    relations: tuple[str, ...]
    sub_checks: tuple[str, ...] = ()  # "kind:RELATION", e.g. "identity:VERIFIED_DIFFERENT"


class Trigger(_Data):
    """What the rule predicts (observes) and the verified signature it matches."""

    observes: tuple[str, ...]
    signature: Signature


class BugTransform(_Data):
    """bug_transform(context, params): an approved function ID and its default parameters."""

    function: str
    params: dict[str, Param] = {}


class LibraryHypothesis(_Data):
    """A rival explanation an entry supports; several may share one executable rule."""

    key: str
    cause: Cause
    rule: str
    params: dict[str, Param] = {}


class CounterexampleSpec(_Data):
    """An approved counterexample generator and its small candidate parameters, tried in order. options and answer
    (M4 follow-up A2) are the "run your rule" question's option IDs and its private answer, read by tutor.py."""

    function: str
    candidates: tuple[dict[str, Param], ...]
    options: tuple[str, ...] = ()
    answer: str | None = None  # private: never sent to the student


class RepresentationSpec(_Data):
    """A concrete representation (M4 follow-up A2): option IDs, the private answer and an optional structured visual
    payload (drawn by the frontend; never the answer). Read and checked by tutor.py."""

    options: tuple[str, ...]
    answer: str  # private: never sent to the student
    visual: dict[str, Any] | None = None


class ProbeSpec(_Data):
    """A diagnostic probe as stored in the library (without "not sure" and "something else")."""

    id: str
    summary: str
    options: tuple[str, ...]
    answer: str
    burden: int = Field(ge=1, le=3)
    self_discovery: bool
    kind: Literal["discriminate", "self_check"]
    predictions: dict[str, str]


class LibraryEntry(_Data):
    """One misconception library entry (spec 8.2)."""

    id: str
    topic: Literal["equation", "ap_nth_term", "probability"]
    stage: Stage
    summary: str
    trigger: Trigger
    bug_transform: BugTransform
    applicability: tuple[str, ...]
    hypotheses: tuple[LibraryHypothesis, ...] = Field(min_length=1)
    counterexample: CounterexampleSpec
    probes: tuple[ProbeSpec, ...] = Field(min_length=1)
    prerequisites: tuple[str, ...]
    representations: tuple[str, ...]
    repair_templates: tuple[str, ...]
    twin: dict[str, Any]  # template parameters only; generation is M4


class Library(_Data):
    """The validated library."""

    entries: tuple[LibraryEntry, ...]
    representations: dict[str, RepresentationSpec] = {}  # by the IDs entries list in `representations`

    def entry(self, entry_id: str) -> LibraryEntry:
        """The entry with this ID."""
        for entry in self.entries:
            if entry.id == entry_id:
                return entry
        raise KeyError(entry_id)


class PrerequisiteProbe(_Data):
    """A tiny checked probe for one prerequisite; answer is the private key."""

    summary: str
    options: tuple[str, ...]
    answer: str


class PrerequisiteStep(_Data):
    """One prerequisite in a chain."""

    id: str
    concept: str
    probe: PrerequisiteProbe
    representation: str


class PrerequisiteChain(_Data):
    """A small, explicit chain of prerequisites with its return edge to the original break (returns_to)."""

    id: str
    name: str
    returns_to: tuple[str, ...]
    steps: tuple[PrerequisiteStep, ...] = Field(min_length=1)


class Prerequisites(_Data):
    """All prerequisite chains."""

    chains: tuple[PrerequisiteChain, ...]

    def step_ids(self) -> set[str]:
        """Every prerequisite ID."""
        return {step.id for chain in self.chains for step in chain.steps}


def _read_yaml(path: Path) -> Any:
    """Read a data file with safe_load: data is never code."""
    with path.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


@lru_cache(maxsize=4)
def load_prerequisites(path: Path = PREREQUISITES_PATH) -> Prerequisites:
    """Load and validate the prerequisite chains."""
    try:
        prerequisites = Prerequisites.model_validate(_read_yaml(path))
    except ValidationError as error:
        raise LibraryError(f"prerequisites.yaml is invalid ({error.error_count()} problems)") from None
    ids = [step.id for chain in prerequisites.chains for step in chain.steps]
    if len(ids) != len(set(ids)):
        raise LibraryError("prerequisite IDs must be unique")
    for chain in prerequisites.chains:
        for step in chain.steps:
            if step.probe.answer not in step.probe.options:
                raise LibraryError(f"{step.id}: the probe answer is not one of its options")
    return prerequisites


@lru_cache(maxsize=4)
def load_library(path: Path = LIBRARY_PATH, prerequisites_path: Path = PREREQUISITES_PATH) -> Library:
    """Load the library and check every ID: functions, constraints, keys, probes and prerequisites."""
    try:
        library = Library.model_validate(_read_yaml(path))
    except ValidationError as error:
        raise LibraryError(f"misconceptions.yaml is invalid ({error.error_count()} problems)") from None
    prerequisites = load_prerequisites(prerequisites_path)
    entry_ids = [entry.id for entry in library.entries]
    if len(entry_ids) != len(set(entry_ids)):
        raise LibraryError("library entry IDs must be unique")
    probe_ids: set[str] = set()
    for entry in library.entries:
        _check_entry(entry, prerequisites.step_ids(), probe_ids)
    for chain in prerequisites.chains:
        if not set(chain.returns_to) <= set(entry_ids):
            raise LibraryError(f"{chain.id}: returns_to names an unknown library entry")
    return library


def _check_entry(entry: LibraryEntry, prerequisite_ids: set[str], probe_ids: set[str]) -> None:
    """Validate one entry's references against the approved registries and the other data."""
    if entry.bug_transform.function not in APPROVED_FUNCTION_IDS:
        raise LibraryError(f"{entry.id}: bug_transform is not an approved function")
    if entry.counterexample.function not in APPROVED_COUNTEREXAMPLE_IDS:
        raise LibraryError(f"{entry.id}: counterexample is not an approved generator")
    if not set(entry.applicability) <= set(_CONSTRAINTS):
        raise LibraryError(f"{entry.id}: unknown applicability constraint")
    if not set(entry.trigger.observes) <= OBSERVABLES:
        raise LibraryError(f"{entry.id}: unknown observable")
    if not set(entry.prerequisites) <= prerequisite_ids:
        raise LibraryError(f"{entry.id}: unknown prerequisite ID")
    keys = [hypothesis.key for hypothesis in entry.hypotheses]
    if len(keys) != len(set(keys)) or {SLIP_ID, UNKNOWN_ID} & set(keys):
        raise LibraryError(f"{entry.id}: hypothesis keys must be unique and not SLIP or UNKNOWN")
    for spec in entry.probes:
        if spec.id in probe_ids:
            raise LibraryError(f"{spec.id}: probe IDs must be unique across the library")
        probe_ids.add(spec.id)
        if len(set(spec.options)) != len(spec.options) or {NOT_SURE, SOMETHING_ELSE} & set(spec.options):
            raise LibraryError(f"{spec.id}: options must be unique; not_sure and something_else are added by code")
        if spec.answer not in spec.options:
            raise LibraryError(f"{spec.id}: the answer is not one of the options")
        if not set(spec.predictions) <= {*keys, SLIP_ID} or not set(spec.predictions.values()) <= set(spec.options):
            raise LibraryError(f"{spec.id}: predictions must name this entry's hypotheses and options")


OBSERVABLES = frozenset({"solutions", "D", "a", "d", "term", "event", "P"})


# Applicability constraints: cheap structural checks on already verified values (no solving), run in process.


def _has_square_of_sum(context: BugContext, observation: Observation) -> bool:
    """Whether a side of the safe equation contains (p + q)² with the unknown inside."""
    if context.sides is None or context.variable is None:
        return False
    return any(
        isinstance(base, Add) and context.variable in base.free_symbols
        for side in context.sides
        for base, exponent in ((power.base, power.exp) for power in side.atoms(Pow))
        if exponent == 2
    )


def _is_factor_product(expression: Expr, variable: Symbol | None) -> bool:
    """Whether an expression is written as a product of at least two factors containing the unknown."""
    return isinstance(expression, Mul) and sum(1 for factor in expression.args if variable in factor.free_symbols) >= 2


def _factoring_step(context: BugContext, observation: Observation) -> bool:
    """Whether the safe equation or the break line is written in factorised form."""
    written = [*(context.sides or ()), *(observation.equations or ())]
    return any(_is_factor_product(expression, context.variable) for expression in written)


def _linear_equation(context: BugContext, observation: Observation) -> bool:
    """Whether the safe equation is linear in the unknown."""
    if context.sides is None or context.variable is None:
        return False
    try:
        return degree(expand(context.sides[0] - context.sides[1]), context.variable) == 1
    except (TypeError, ValueError, ArithmeticError):
        return False


def _real_discriminant(context: BugContext, observation: Observation) -> bool:
    """Whether the formula inputs give a nonnegative D."""
    return formula_inputs(context) is not None


def _zero_root_factor(context: BugContext, observation: Observation) -> bool:
    """Whether the unknown is a common factor (so cancelling it can lose x = 0)."""
    if context.sides is None or context.variable is None:
        return False
    expression = context.sides[0] - context.sides[1]
    return expand(expression) != 0 and expression.xreplace({context.variable: 0}) == 0


Constraint = Callable[[BugContext, Observation], bool]
_CONSTRAINTS: dict[str, Constraint] = {
    "quadratic": lambda context, observation: context.coefficients is not None and context.coefficients[0] != 0,
    "formula_values_named": lambda context, observation: {"a", "b"} <= set(context.bindings),
    "real_discriminant": _real_discriminant,
    "zero_root_factor": _zero_root_factor,
    "square_equals_constant": lambda context, observation: square_and_constant(context) is not None,
    "contains_square_of_sum": _has_square_of_sum,
    "factoring_step": _factoring_step,
    "linear_equation": _linear_equation,
    "ap_context": lambda context, observation: ap_first_and_difference(context) is not None,
    "probability_context": lambda context, observation: bool(context.sample_space),
    "prime_event": lambda context, observation: context.event == Event.PRIME.value,
    "complement_asked": lambda context, observation: context.complement_asked,
    "break_is_final": lambda context, observation: context.break_is_final,
    "positive_domain": lambda context, observation: context.positive_domain,
}


# The verified context and the observed break line.

_SIMPLE_NAME = re.compile(r"^[A-Za-z](?:_(?:\d+|[A-Za-z]))?$")
_TERM_NAME = re.compile(r"^[atT]_(\d+|n)$")


def canonical_name(name: str) -> str:
    """The comparison key for a named value: D, a, d, term (a_n), term@10 (a_10), event, P or S."""
    match = _TERM_NAME.match(name)
    if match:
        return "term" if match.group(1) == "n" else f"term@{match.group(1)}"
    if name.startswith("P(") and name.endswith(")"):
        return "P"
    if len(name) == 1 and name.isupper() and name not in ("S", "D", "P"):
        return "event"
    return name


def _single_value(text: str) -> Basic | None:
    """The one value a checkpoint text holds (safe parser), or None."""
    try:
        statement = parse_statement(text)
    except UnsupportedSyntax:
        return None
    if len(statement.clauses) != 1 or len(statement.clauses[0].parts) != 1 or len(statement.clauses[0].parts[0]) != 1:
        return None
    return statement.clauses[0].parts[0][0]


def _equation_sides(text: str | None) -> tuple[Expr, Expr] | None:
    """Both sides of a single checkpoint equation such as "x**2 = 6*x" (safe parser), or None."""
    if not text:
        return None
    try:
        statement = parse_statement(text)
    except UnsupportedSyntax:
        return None
    parts = statement.clauses[0].parts if len(statement.clauses) == 1 else ()
    if len(parts) != 2 or any(len(values) != 1 for values in parts):
        return None
    left, right = parts[0][0], parts[1][0]
    return (left, right) if isinstance(left, Expr) and isinstance(right, Expr) else None


def bug_context(question_text: str, result: AttemptResult, lines: Sequence[StudentLine]) -> BugContext:
    """Build the verified context at the last safe checkpoint, where executable rules are applied."""
    question = parse_question(question_text)
    checkpoint = result.last_safe
    bindings = {name: value for name, text in checkpoint.bindings.items() if (value := _single_value(text)) is not None}
    sides = _equation_sides(checkpoint.equation) or question.sides
    coefficients = None
    if sides is not None and question.variable is not None:
        try:
            found = worker.compute("quadratic_coefficients", sides[0] - sides[1], question.variable)
            coefficients = found if isinstance(found, tuple) else None
        except worker.Undecided:
            coefficients = None
    active = [line.id for line in lines if line.status is LineStatus.ACTIVE]
    break_line = result.first_break.split("->")[-1] if result.first_break else None
    terms = question.ap_terms
    return BugContext(
        topic=question.kind.value,
        variable=question.variable,
        sides=sides,
        coefficients=coefficients,
        bindings=bindings,
        ap_first=terms[0] if len(terms) >= 2 else None,
        ap_difference=terms[1] - terms[0] if len(terms) >= 2 else None,
        ap_n=question.ap_n,
        sample_space=question.sample_space,
        event=question.event.value if question.event is not None else None,
        break_is_final=bool(active) and break_line == active[-1],
    )


def _substitutions(context: BugContext, keep: Basic | None = None) -> dict[Symbol, Basic]:
    """Verified meanings for names: the student's checkpoint values, else the question's (a, b, c, D; AP a, d)."""
    values: dict[str, Basic] = {}
    abc = context.coefficients
    if context.topic == QuestionKind.EQUATION.value and abc is not None:
        values.update(zip(("a", "b", "c"), abc))
    if context.topic == QuestionKind.AP_NTH_TERM.value and context.ap_first is not None and context.ap_difference is not None:
        values.update({"a": context.ap_first, "d": context.ap_difference})
    values.update(context.bindings)
    named = quadratic_abc(context)
    if context.topic == QuestionKind.EQUATION.value and named is not None and "D" not in values:
        values["D"] = named[1] ** 2 - 4 * named[0] * named[2]
    result = {symbol(name): value for name, value in values.items() if _SIMPLE_NAME.match(name) and isinstance(value, Expr)}
    for name in (context.variable, keep):
        result.pop(name, None)  # type: ignore[arg-type]  # the unknown and the line's own name stay as written
    return result


def _substituted(value: Basic, substitutions: Mapping[Symbol, Basic]) -> Basic:
    """Replace verified named values inside a value; sets and P(E) are left as written."""
    return value if isinstance(value, Set) else value.xreplace(dict(substitutions))


def observe(line_id: str, text: str, context: BugContext) -> Observation:
    """Read the break line with the safe parser: roots, equations in the unknown, or named values."""
    try:
        statement = parse_statement(text)
    except UnsupportedSyntax:
        return Observation(line_id)  # nothing comparable: rules become NOT_APPLICABLE, never a guess
    variable = context.variable
    roots: list[Basic] = []
    equations: list[Expr] = []
    named: dict[str, tuple[Basic, ...]] = {}
    for clause in statement.clauses:
        parts = clause.parts
        if len(parts) < 2:
            continue
        head = parts[0]
        if variable is not None and head == (variable,):
            values = [_substituted(value, _substitutions(context)) for value in parts[-1]]
            if all(isinstance(value, Expr) and value.is_number for value in values):
                roots += values
            else:
                equations += [variable - value for value in values if isinstance(value, Expr)]
        elif len(head) == 1 and (isinstance(head[0], Symbol) or head[0].func == PROBABILITY):
            substitutions = _substitutions(context, keep=head[0])
            key = canonical_name(sstr(head[0]))
            named[key] = tuple(_substituted(value, substitutions) for part in parts[1:] for value in part)
        elif variable is not None:
            substitutions = _substitutions(context)
            lefts, rights = parts[-2], parts[-1]
            equations += [
                _substituted(left, substitutions) - _substituted(right, substitutions)
                for left in lefts
                for right in rights
                if isinstance(left, Expr) and isinstance(right, Expr)
            ]
    return Observation(line_id, tuple(roots) or None, tuple(equations) or None, named)


# Reproduction test: apply the executable rule to the verified context, compare with the observed line.


def _equal(left: Basic, right: Basic) -> bool | None:
    """Exact equality: sets by their elements, expressions by exact identity (sampling never proves equality)."""
    if isinstance(left, Set) or isinstance(right, Set):
        return left == right
    relation, _ = identity_relation(left, right)
    return {Relation.VERIFIED_EQUAL: True, Relation.VERIFIED_DIFFERENT: False}.get(relation)


def _same_sets(left: Basic, right: Basic) -> bool | None:
    """Whether two solution sets hold the same values (each element proved equal to one in the other)."""
    if left == right:
        return True
    if not (isinstance(left, FiniteSet) and isinstance(right, FiniteSet)):
        return False if {left, right} & {S.Reals, S.EmptySet} else None
    undecided = False
    for values, others in ((left, right), (right, left)):
        for value in values:
            verdicts = [_equal(value, other) for other in others]
            if True in verdicts:
                continue
            if None in verdicts:
                undecided = True
                continue
            return False
    return None if undecided else True


def _solutions(roots: tuple[Basic, ...] | None, equations: tuple[Expr, ...] | None, variable: Symbol | None) -> Basic | None:
    """The real solution set of claimed roots or of "expression = 0" equations (solved in the worker)."""
    if roots is not None:
        return FiniteSet(*roots)
    if equations is None or variable is None:
        return None
    return solution_set(equations, variable)


def _predicted_value(prediction: Prediction, key: str, context: BugContext) -> Basic | None:
    """The prediction for one observed key (term@10 is the general term at n = 10), with verified names applied."""
    base, _, index = key.partition("@")
    value = prediction.values.get(base)
    if value is None:
        return None
    value = _substituted(value, _substitutions(context, keep=None))
    return value.xreplace({N: Integer(int(index))}) if index and isinstance(value, Expr) else value


def _compare(prediction: Prediction, observation: Observation, context: BugContext) -> ReproductionStatus:
    """REPRODUCED, NOT_REPRODUCED, NOT_APPLICABLE (different kind of output) or UNDECIDED."""
    if observation.named:
        verdicts = []
        for key, observed in observation.named.items():
            expected = _predicted_value(prediction, key, context)
            if expected is not None:
                found = [_equal(expected, value) for value in observed]
                verdicts.append(True if True in found else (None if None in found else False))
    elif observation.roots or observation.equations:
        if prediction.roots is None and prediction.equations is None:
            return ReproductionStatus.NOT_APPLICABLE
        observed_set = _solutions(observation.roots, observation.equations, context.variable)
        predicted_set = _solutions(prediction.roots, prediction.equations, context.variable)
        verdicts = [None if observed_set is None or predicted_set is None else _same_sets(observed_set, predicted_set)]
    else:
        return ReproductionStatus.NOT_APPLICABLE
    if not verdicts:
        return ReproductionStatus.NOT_APPLICABLE
    if False in verdicts:
        return ReproductionStatus.NOT_REPRODUCED
    return ReproductionStatus.REPRODUCED if all(verdicts) else ReproductionStatus.UNDECIDED


def _show_prediction(prediction: Prediction) -> str:
    """Plain text for a prediction, for the inspector."""
    shown = []
    if prediction.roots is not None:
        shown.append("roots " + " or ".join(sstr(root) for root in prediction.roots))
    if prediction.equations is not None:
        shown.append(" or ".join(f"{sstr(expression)} = 0" for expression in prediction.equations))
    shown += [f"{key} = {sstr(value)}" for key, value in prediction.values.items()]
    return "; ".join(shown)


def _contradiction(predictions: Sequence[Prediction], context: BugContext) -> str:
    """Text when every alternative predicts a named value that the student's own verified work contradicts."""
    verified = {canonical_name(name): value for name, value in context.bindings.items()}
    conflicts = []
    for prediction in predictions:
        found = [key for key, value in prediction.values.items() if key in verified and _equal(value, verified[key]) is False]
        if not found:
            return ""
        conflicts.append(f"verified {found[0]} = {sstr(verified[found[0]])}, rule gives {sstr(prediction.values[found[0]])}")
    return "; ".join(conflicts)


def reproduce(function_id: str, params: Mapping[str, Any], context: BugContext, observation: Observation) -> Reproduction:
    """Run an executable rule on the verified context and compare its output with the observed invalid line."""
    try:
        predictions = run_bug(function_id, context, params)
    except worker.Undecided:
        return Reproduction(ReproductionStatus.UNDECIDED, "the rule could not be run in time")
    if not predictions:
        return Reproduction(ReproductionStatus.NOT_APPLICABLE, "the rule does not apply in this context")
    contradiction = _contradiction(predictions, context)
    outcomes = [(prediction, _compare(prediction, observation, context)) for prediction in predictions]
    for status in (
        ReproductionStatus.REPRODUCED,
        ReproductionStatus.UNDECIDED,
        ReproductionStatus.NOT_REPRODUCED,
        ReproductionStatus.NOT_APPLICABLE,
    ):
        matching = [prediction for prediction, outcome in outcomes if outcome is status]
        if matching:
            shown = _show_prediction(matching[0])
            detail = {
                ReproductionStatus.REPRODUCED: "the rule's output matches the written line",
                ReproductionStatus.UNDECIDED: "the comparison could not be decided",
                ReproductionStatus.NOT_REPRODUCED: "the rule's output differs from the written line",
                ReproductionStatus.NOT_APPLICABLE: "the rule predicts a different kind of result than the line shows",
            }[status]
            return Reproduction(status, detail, shown, contradiction)
    return Reproduction(ReproductionStatus.NOT_APPLICABLE, "no prediction", contradiction=contradiction)


# Break address.

_SETUP_KINDS = frozenset({CheckKind.ASSIGNMENT, CheckKind.AP, CheckKind.PROBABILITY})


def address_break(result: AttemptResult, lines: Sequence[StudentLine]) -> BreakAddress | None:
    """The first break's address: verified location and fact; tentative stage; cause unknown until evidence."""
    if result.first_break is None:
        return None
    line = result.line(result.first_break.split("->")[-1])
    status = {item.id: item.status for item in lines}.get(line.line_id)
    if status is LineStatus.MARGIN:
        kind = LocationKind.MARGIN_LINK
    elif result.first_break.startswith("Q->") and line.kind in _SETUP_KINDS:
        kind = LocationKind.SETUP  # the very first written line misreads the question's givens
    else:
        kind = LocationKind.EDGE
    stage = Stage.TRANSFORMATION if kind is LocationKind.SETUP else Stage.PROCESS
    return BreakAddress(
        location=BreakLocation(result.first_break, line.line_id, kind),
        stage=stage,
        stage_certainty=Certainty.TENTATIVE,
        cause=Cause.UNKNOWN,
        cause_certainty=Certainty.UNKNOWN,
        fact=_fact(line),
        fact_provenance=line.provenance.value,
    )


def _fact(line: LineResult) -> str:
    """The verified mathematical fact about the break, as text (a fact about the step, not a belief)."""
    parts = [f"{line.edge_id}: {line.kind.value} {line.relation.value}"]
    if line.lost:
        parts.append("lost " + ", ".join(line.lost))
    if line.gained:
        parts.append("gained " + ", ".join(line.gained))
    if line.conditions:
        parts.append("needs " + ", ".join(line.conditions))
    failed = sorted({f"{check.kind.value} {check.relation.value}" for check in line.checks if check.relation is not line.relation})
    if failed:
        parts.append("checks: " + ", ".join(failed))
    return "; ".join(parts)


def settle_cause(diagnosis: Diagnosis) -> BreakAddress:
    """Name a tentative cause only when the stop rule holds for a non-unknown hypothesis; otherwise keep it unknown."""
    address = diagnosis.address
    ranked = diagnosis.ranked()
    candidates = tuple(dict.fromkeys(h.cause for h, _ in ranked if h.cause is not Cause.UNKNOWN))
    top, weight = ranked[0]
    if top.cause is not Cause.UNKNOWN and weight >= STOP_WEIGHT and diagnosis.evidence_for(top.id):
        return replace(
            address, stage=top.stage, cause=top.cause, cause_certainty=Certainty.TENTATIVE, candidate_causes=candidates
        )
    return replace(address, cause=Cause.UNKNOWN, cause_certainty=Certainty.UNKNOWN, candidate_causes=candidates)


# Hypotheses: library retrieval, optional model candidates, the generic slip and UNKNOWN.


def retrieve(library: Library, context: BugContext, observation: Observation) -> list[LibraryEntry]:
    """Entries on this topic that predict what the line shows and whose constraints hold (retrieval only)."""
    kinds = observation.kinds()
    return [
        entry
        for entry in library.entries
        if entry.topic == context.topic
        and set(entry.trigger.observes) & kinds
        and all(_CONSTRAINTS[name](context, observation) for name in entry.applicability)
    ]


def _signature_matches(entry: LibraryEntry, line: LineResult) -> bool:
    """Whether the verified break matches the entry's signature: check kind, relation and sub-checks."""
    signature = entry.trigger.signature
    found = {f"{check.kind.value}:{check.relation.value}" for check in line.checks}
    return (
        line.kind.value in signature.check_kinds
        and line.relation.value in signature.relations
        and set(signature.sub_checks) <= found
    )


def _rule_evidence(hypothesis: Hypothesis, entry: LibraryEntry | None, line: LineResult | None) -> list[Evidence]:
    """Reproduction, contradiction and signature evidence for one hypothesis; IDs are fixed, so never doubled."""
    records: list[Evidence] = []
    reproduction = hypothesis.reproduction
    detail = f"{reproduction.detail} ({reproduction.predicted})" if reproduction.predicted else reproduction.detail
    if reproduction.status is ReproductionStatus.REPRODUCED:
        records.append(
            Evidence(f"repro:{hypothesis.id}", EvidenceKind.REPRODUCED, {hypothesis.id: REPRODUCED_FACTOR}, supports=(hypothesis.id,), detail=detail)
        )
    elif reproduction.status is ReproductionStatus.NOT_REPRODUCED:
        records.append(
            Evidence(f"repro:{hypothesis.id}", EvidenceKind.NOT_REPRODUCED, {hypothesis.id: NOT_REPRODUCED_FACTOR}, contradicts=(hypothesis.id,), detail=detail)
        )
    if reproduction.contradiction:
        records.append(
            Evidence(
                f"contra:{hypothesis.id}",
                EvidenceKind.CONTRADICTION,
                {hypothesis.id: CONTRADICTION_FACTOR},
                contradicts=(hypothesis.id,),
                detail=reproduction.contradiction,
            )
        )
    if entry is not None and line is not None and _signature_matches(entry, line):
        records.append(
            Evidence(f"sig:{hypothesis.id}", EvidenceKind.SIGNATURE, {hypothesis.id: SIGNATURE_FACTOR}, supports=(hypothesis.id,), detail=f"matches the verified signature of {entry.id}")
        )
    return records


def _library_hypotheses(entry: LibraryEntry, context: BugContext, observation: Observation) -> list[Hypothesis]:
    """One hypothesis per explanation the entry supports, each run through the reproduction test."""
    hypotheses = []
    for variant in entry.hypotheses:
        params = {**entry.bug_transform.params, **variant.params}
        predictions = {spec.id: spec.predictions[variant.key] for spec in entry.probes if variant.key in spec.predictions}
        hypotheses.append(
            Hypothesis(
                id=f"{entry.id}.{variant.key}",
                cause=variant.cause,
                stage=entry.stage,
                rule=variant.rule,
                source=Source.LIBRARY,
                bug_id=entry.id,
                params=params,
                reproduction=reproduce(entry.bug_transform.function, params, context, observation),
                predictions=predictions,
            )
        )
    return hypotheses


def _slip_hypothesis(entries: Sequence[LibraryEntry], stage: Stage) -> Hypothesis:
    """The generic slip: not executable, so it is weighed by other evidence (probe answers, the student's words)."""
    predictions = {spec.id: spec.predictions[SLIP_ID] for entry in entries for spec in entry.probes if SLIP_ID in spec.predictions}
    rule = "A one-off slip or oversight: the rule may be known but was not applied here."
    return Hypothesis(SLIP_ID, Cause.SLIP, stage, rule, Source.GENERIC, predictions=predictions)


def _unknown_hypothesis(stage: Stage) -> Hypothesis:
    """UNKNOWN: none of the listed explanations. Its mass is kept and it has no predictions."""
    return Hypothesis(UNKNOWN_ID, Cause.UNKNOWN, stage, "None of these explanations; the cause is not known yet.", Source.UNKNOWN)


def diagnose(
    question_text: str,
    lines: Sequence[StudentLine],
    result: AttemptResult,
    *,
    library: Library | None = None,
    provider: LLMProvider | None = None,
    model_id: str | None = None,
) -> Diagnosis | None:
    """Address the first break and build 2-4 rival hypotheses plus UNKNOWN (None when nothing is broken).

    With a provider and model ID the text model proposes candidates (one call); without them, or if the call
    fails, the library-only fallback is used. Model candidates are proposals: validated, then tested like the rest.
    """
    address = address_break(result, lines)
    if address is None:
        return None
    library = library or load_library()
    line = result.line(address.location.line_id)
    text = {item.id: item.text for item in lines}[line.line_id]
    context = bug_context(question_text, result, lines)
    observation = observe(line.line_id, text, context)
    entries = retrieve(library, context, observation)
    hypotheses = [hypothesis for entry in entries for hypothesis in _library_hypotheses(entry, context, observation)]
    notes: list[str] = []
    calls = 0
    if provider is not None and model_id is not None:
        before = provider.calls_made
        candidates, note = propose_with_model(provider, model_id, question_text, lines, line, address, entries)
        calls = provider.calls_made - before
        notes += [note] if note else []
        merged, model_notes = _from_model(candidates, library, entries, context, observation, address.stage, hypotheses)
        hypotheses, notes = merged, notes + model_notes
    else:
        notes.append("library-only fallback: no model provider")
    if not any(hypothesis.cause is Cause.SLIP for hypothesis in hypotheses):
        hypotheses.append(_slip_hypothesis(entries, address.stage))
    entries_by_id = {entry.id: entry for entry in library.entries}
    evidence = [record for h in hypotheses for record in _rule_evidence(h, entries_by_id.get(h.bug_id or ""), line)]
    weights = _weights(hypotheses, evidence)
    ranked = sorted(hypotheses, key=lambda h: (-weights[h.id], h.id))
    kept, left_out = ranked[:MAX_RIVALS], ranked[MAX_RIVALS:]
    kept_ids = {h.id for h in kept}
    hypotheses = [h for h in hypotheses if h.id in kept_ids] + [_unknown_hypothesis(address.stage)]
    diagnosis = Diagnosis(
        address=address,
        context=context,
        observation=observation,
        hypotheses=tuple(hypotheses),
        evidence=tuple(record for record in evidence if set(record.factors) <= kept_ids),
        dropped=tuple(f"{h.id} (weight {weights[h.id]:.3f} before the cap)" for h in left_out),
        notes=tuple(notes),
        model_calls=calls,
    )
    return replace(diagnosis, address=settle_cause(diagnosis))


# Model path: prompts/hypotheses.md plus one text-model call through llm.py, validated by Pydantic.

ShortText = Annotated[str, Field(min_length=1, max_length=200)]


class ModelPrediction(BaseModel):
    """A model's predicted option for one offered probe."""

    model_config = ConfigDict(extra="forbid")

    probe_id: str = Field(max_length=60)
    option_id: str = Field(max_length=60)


class ModelCandidate(BaseModel):
    """One rival explanation proposed by the model. A proposal only: validated and tested before use."""

    model_config = ConfigDict(extra="forbid")

    rule: str = Field(min_length=1, max_length=300)
    cause: Literal["slip", "wrong_rule", "misconception", "misread", "unsuitable_strategy"]
    stage: Literal["reading", "comprehension", "transformation", "process", "encoding"]
    bug_id: str | None
    supporting_evidence: list[ShortText] = Field(max_length=4)
    contradicting_evidence: list[ShortText] = Field(max_length=4)
    predictions: list[ModelPrediction] = Field(max_length=8)


class ModelHypotheses(BaseModel):
    """The model's reply: at most four candidates."""

    model_config = ConfigDict(extra="forbid")

    candidates: list[ModelCandidate] = Field(max_length=MAX_RIVALS)


def hypotheses_prompt(
    question_text: str, lines: Sequence[StudentLine], line: LineResult, address: BreakAddress, entries: Sequence[LibraryEntry]
) -> str:
    """The prompt: confirmed work, the verified break, the tentative stage and the relevant library entries.

    No reference answer, probe answer or check detail (which can contain computed roots) is included.
    """
    facts = {
        "question": question_text,
        "confirmed_lines": [{"id": item.id, "text": item.text, "status": item.status.value} for item in lines],
        "verified_break": {
            "edge": line.edge_id,
            "check": line.kind.value,
            "relation": line.relation.value,
            "lost": list(line.lost),
            "gained": list(line.gained),
            "conditions": list(line.conditions),
            "failed_checks": sorted({f"{c.kind.value}:{c.relation.value}" for c in line.checks}),
        },
        "tentative_stage": address.stage.value,
        "library_entries": [
            {
                "bug_id": entry.id,
                "summary": entry.summary,
                "explanations": [{"cause": h.cause.value, "rule": h.rule} for h in entry.hypotheses],
                "probes": [{"probe_id": p.id, "summary": p.summary, "options": [*p.options, NOT_SURE, SOMETHING_ELSE]} for p in entry.probes],
            }
            for entry in entries
        ],
        "approved_bug_ids": sorted(APPROVED_FUNCTION_IDS),
    }
    template = PROMPT_PATH.read_text(encoding="utf-8")
    return template.replace("{{FACTS_JSON}}", json.dumps(facts, ensure_ascii=False, indent=1))


def propose_with_model(
    provider: LLMProvider,
    model_id: str,
    question_text: str,
    lines: Sequence[StudentLine],
    line: LineResult,
    address: BreakAddress,
    entries: Sequence[LibraryEntry],
) -> tuple[list[ModelCandidate], str]:
    """Ask the text model for structured candidates; on any model failure return none and a short note."""
    prompt = hypotheses_prompt(question_text, lines, line, address, entries)
    try:
        reply = provider.text_json(model_id, prompt, ModelHypotheses, max_tokens=HYPOTHESES_MAX_TOKENS)
    except LLMError as error:
        # The note keeps the error class plus its content-free code and stop reason, so a failure can be traced.
        return [], f"model unavailable ({type(error).__name__}{failure_detail(error)}); library-only fallback used"
    return list(reply.candidates), ""


def _from_model(
    candidates: Sequence[ModelCandidate],
    library: Library,
    entries: Sequence[LibraryEntry],
    context: BugContext,
    observation: Observation,
    stage: Stage,
    hypotheses: list[Hypothesis],
) -> tuple[list[Hypothesis], list[str]]:
    """Turn validated candidates into hypotheses: approved bug IDs are reproduced; others stay non-executable."""
    offered = {spec.id: (*spec.options, NOT_SURE, SOMETHING_ELSE) for entry in entries for spec in entry.probes}
    library_ids = {entry.id for entry in library.entries}
    merged = list(hypotheses)
    notes: list[str] = []
    for number, candidate in enumerate(candidates, start=1):
        cause = Cause(candidate.cause)
        bug_id = candidate.bug_id
        if bug_id is not None and (bug_id not in library_ids or bug_id not in APPROVED_FUNCTION_IDS):
            notes.append(f"MODEL.{number}: bug_id is not approved, so it is treated as non-executable")
            bug_id = None
        quoted = tuple(f"model support: {text}" for text in candidate.supporting_evidence) + tuple(
            f"model against: {text}" for text in candidate.contradicting_evidence
        )
        same = next((h for h in merged if bug_id is not None and h.bug_id == bug_id and h.cause is cause), None)
        if same is not None:
            merged[merged.index(same)] = replace(same, notes=same.notes + quoted)
            notes.append(f"MODEL.{number}: merged into {same.id}")
            continue
        predictions = {p.probe_id: p.option_id for p in candidate.predictions if p.option_id in offered.get(p.probe_id, ())}
        reproduction = Reproduction(ReproductionStatus.NOT_EXECUTABLE)
        params: dict[str, Any] = {}
        if bug_id is not None:
            entry = library.entry(bug_id)
            params = dict(entry.bug_transform.params)
            reproduction = reproduce(entry.bug_transform.function, params, context, observation)
        merged.append(
            Hypothesis(
                id=f"MODEL.{number}",
                cause=cause,
                stage=Stage(candidate.stage),
                rule=candidate.rule,
                source=Source.MODEL,
                bug_id=bug_id,
                params=params,
                reproduction=reproduction,
                predictions=predictions,
                notes=quoted,
            )
        )
    return merged, notes


# Probes, likelihoods, expected information gain and Bayes updates (spec 8.3).


def probe_from_spec(spec: ProbeSpec, entry_id: str) -> Probe:
    """A probe with "Not sure" and "Something else" always added; no forced choice."""
    return Probe(spec.id, entry_id, spec.summary, (*spec.options, NOT_SURE, SOMETHING_ELSE), spec.answer, spec.kind, spec.burden, spec.self_discovery)


def candidate_probes(diagnosis: Diagnosis, library: Library | None = None) -> tuple[Probe, ...]:
    """Probes of the library entries behind the current hypotheses (template-based candidates)."""
    library = library or load_library()
    entry_ids = dict.fromkeys(h.bug_id for h in diagnosis.hypotheses if h.bug_id)
    return tuple(probe_from_spec(spec, entry.id) for entry in library.entries if entry.id in entry_ids for spec in entry.probes)


def likelihood_row(options: Sequence[str], predicted: str | None) -> dict[str, float]:
    """P(option | hypothesis): .80 to the predicted choice, .10 to not sure, .10 shared by the rest; normalised.

    No prediction (or one that is not an option) gives a uniform row: the hypothesis says nothing here.
    """
    if predicted is None or predicted not in options:
        return {option: 1.0 / len(options) for option in options}
    row = {option: 0.0 for option in options}
    row[predicted] += PREDICTED_SHARE
    row[NOT_SURE] += UNSURE_SHARE
    rest = [option for option in options if option not in (predicted, NOT_SURE)]
    for option in rest:
        row[option] += REST_SHARE / len(rest)
    total = sum(row.values())
    return {option: value / total for option, value in row.items()}


def likelihood_matrix(probe: Probe, hypotheses: Sequence[Hypothesis]) -> dict[str, dict[str, float]]:
    """One normalised row per hypothesis (UNKNOWN and hypotheses without a prediction are uniform)."""
    return {h.id: likelihood_row(probe.options, h.predictions.get(probe.id)) for h in hypotheses}


def entropy(weights: Iterable[float]) -> float:
    """Shannon entropy in bits."""
    return -sum(weight * math.log2(weight) for weight in weights if weight > 0)


def bayes_update(weights: Mapping[str, float], matrix: Mapping[str, Mapping[str, float]], option: str) -> dict[str, float]:
    """Posterior weights after one observed option: w(h) P(o|h), normalised."""
    joint = {h: weights[h] * matrix[h][option] for h in weights}
    total = sum(joint.values())
    return {h: value / total for h, value in joint.items()} if total > 0 else dict(weights)


def expected_information_gain(weights: Mapping[str, float], matrix: Mapping[str, Mapping[str, float]], options: Sequence[str]) -> float:
    """EIG(q) = H(w) − sum_o P(o) H(w|o), with P(o) = sum_h w(h) P(o|h)."""
    expected = 0.0
    for option in options:
        chance = sum(weights[h] * matrix[h][option] for h in weights)
        if chance > 0:
            expected += chance * entropy(bayes_update(weights, matrix, option).values())
    return max(0.0, entropy(weights.values()) - expected)


def select_probe(diagnosis: Diagnosis, probes: Sequence[Probe], asked: Iterable[str] = ()) -> ProbeChoice | None:
    """The discriminating probe with the highest EIG; ties favour self-discovery, then lower burden.

    Returns None when no probe separates two hypotheses or the best EIG is negligible: don't ask just to fill a turn.
    """
    weights = diagnosis.weights()
    done = set(asked)
    scored: list[tuple[float, Probe, dict[str, dict[str, float]]]] = []
    for probe in probes:
        if probe.id in done or probe.kind != "discriminate":
            continue
        predicted = {h.predictions[probe.id] for h in diagnosis.hypotheses if probe.id in h.predictions}
        if len(predicted) < 2:
            continue  # it must distinguish at least two live hypotheses
        matrix = likelihood_matrix(probe, diagnosis.hypotheses)
        scored.append((expected_information_gain(weights, matrix, probe.options), probe, matrix))
    if not scored:
        return None
    best = max(eig for eig, _, _ in scored)
    if best < NEGLIGIBLE_EIG_BITS:
        return None
    ties = [item for item in scored if best - item[0] <= 1e-9]
    eig, probe, matrix = min(ties, key=lambda item: (not item[1].self_discovery, item[1].burden, item[1].id))
    return ProbeChoice(probe, eig, matrix)


def record_probe_answer(diagnosis: Diagnosis, probe: Probe, option: str, event_id: str) -> Diagnosis:
    """Bayes-update the weights with the student's answer; the same event ID is never counted twice."""
    if option not in probe.options:
        raise ValueError("not an option of this probe")
    record_id = f"probe:{event_id}"
    if any(record.id == record_id for record in diagnosis.evidence):
        return diagnosis
    matrix = likelihood_matrix(probe, diagnosis.hypotheses)
    decisive = option not in (NOT_SURE, SOMETHING_ELSE)
    supports = tuple(h.id for h in diagnosis.hypotheses if decisive and h.predictions.get(probe.id) == option)
    contradicts = tuple(h.id for h in diagnosis.hypotheses if decisive and h.predictions.get(probe.id) not in (None, option))
    record = Evidence(
        record_id,
        EvidenceKind.PROBE_ANSWER,
        {h_id: row[option] for h_id, row in matrix.items()},
        default_factor=1.0 / len(probe.options),  # hypotheses added later had no prediction: uniform
        supports=supports,
        contradicts=contradicts,
        detail=f"{probe.id}: {option}",
    )
    return _with_evidence(diagnosis, record)


def should_stop_probing(diagnosis: Diagnosis, probes_left: int | None = None) -> bool:
    """Stop cause probes at top weight >= .75 with relevant evidence for it, or when the probe budget is spent."""
    if probes_left is not None and probes_left <= 0:
        return True
    top, weight = diagnosis.ranked()[0]
    return weight >= STOP_WEIGHT and bool(diagnosis.evidence_for(top.id))


# Revision: the student rejects a cause or gives their own. Hypotheses change; the maths fact never does.


def _with_evidence(diagnosis: Diagnosis, record: Evidence) -> Diagnosis:
    """Add one evidence record (ignored if its ID is already there), keep UNKNOWN, and re-settle the cause."""
    if any(existing.id == record.id for existing in diagnosis.evidence):
        return diagnosis
    hypotheses = diagnosis.hypotheses
    if not any(h.id == UNKNOWN_ID for h in hypotheses):
        hypotheses = hypotheses + (_unknown_hypothesis(diagnosis.address.stage),)
    updated = replace(diagnosis, hypotheses=hypotheses, evidence=diagnosis.evidence + (record,))
    return replace(updated, address=settle_cause(updated))


def reject_hypothesis(diagnosis: Diagnosis, hypothesis_id: str, event_id: str) -> Diagnosis:
    """The student says a cause is not what they thought: a direct contradiction (x0.1), never a forced diagnosis."""
    hypothesis = diagnosis.hypothesis(hypothesis_id)
    if hypothesis.id == UNKNOWN_ID:
        raise ValueError("UNKNOWN cannot be rejected")
    record = Evidence(
        f"reject:{event_id}",
        EvidenceKind.STUDENT_REJECTED,
        {hypothesis.id: CONTRADICTION_FACTOR},
        contradicts=(hypothesis.id,),
        detail="the student said this is not what they were thinking",
    )
    return _with_evidence(diagnosis, record)


def add_student_cause(
    diagnosis: Diagnosis,
    text: str,
    event_id: str,
    *,
    cause: Cause = Cause.UNKNOWN,
    bug_id: str | None = None,
    library: Library | None = None,
) -> Diagnosis:
    """Add the student's own explanation as a hypothesis, in their words (never rewritten or classified here).

    Its cause stays UNKNOWN unless the caller passes one from a structured choice. If it names an approved
    library rule, that rule is reproduced on the verified context like any other.
    """
    hypothesis_id = f"STUDENT.{event_id}"
    if any(h.id == hypothesis_id for h in diagnosis.hypotheses):
        return diagnosis
    library = library or load_library()
    hypothesis = Hypothesis(hypothesis_id, cause, diagnosis.address.stage, text.strip()[:MAX_STUDENT_TEXT], Source.STUDENT)
    if bug_id is not None:
        entry = library.entry(bug_id)  # KeyError for an unknown ID
        params = dict(entry.bug_transform.params)
        reproduction = reproduce(entry.bug_transform.function, params, diagnosis.context, diagnosis.observation)
        hypothesis = replace(hypothesis, bug_id=bug_id, params=params, reproduction=reproduction)
    rivals = [h for h in diagnosis.hypotheses if h.id != UNKNOWN_ID]
    dropped = diagnosis.dropped
    if len(rivals) >= MAX_RIVALS:
        weights = diagnosis.weights()
        lowest = min((h for h in rivals if h.source is not Source.STUDENT), key=lambda h: (weights[h.id], h.id))
        rivals.remove(lowest)
        dropped += (f"{lowest.id} (weight {weights[lowest.id]:.3f}, replaced by the student's explanation)",)
    unknown = [h for h in diagnosis.hypotheses if h.id == UNKNOWN_ID] or [_unknown_hypothesis(diagnosis.address.stage)]
    updated = replace(diagnosis, hypotheses=(*rivals, hypothesis, *unknown), dropped=dropped)
    # Reproduction and contradiction evidence only: the signature factor was decided when the break was addressed.
    records = _rule_evidence(hypothesis, None, None)
    statement = Evidence(
        f"student:{event_id}",
        EvidenceKind.STUDENT_CAUSE,
        {},
        supports=(hypothesis_id,),
        detail="the student's own explanation (qualitative, not scored)",
    )
    for record in (*records, statement):
        updated = _with_evidence(updated, record)
    return updated
