"""Maths verification: MathContext checks along a student's route, statuses, last safe checkpoint and final answer.

Pipeline part: maths. Used by the eval cases now, and by the graph, diagnosis and tutoring modules later.
Talks to: parser.py (safe parsing into SymPy objects), reference.py (question reading, the independent
reference, and the AP and probability checks) and worker.py (solving, identity decisions and coefficient
extraction in the bounded worker; a timeout gives UNKNOWN, never a guess).

What it decides (IMPLEMENTATION.md sections 7.1 to 7.4):
- equation to equation by exact real solution sets: EQUIVALENT, LOST, GAINED, DIFFERENT, UNKNOWN.
  GAINED is a valid conditional step (squaring, multiplying by x) whose new candidates must be
  checked later, so it is never an error by itself;
- named values (a, b, c, D; the AP's a, d, n, a_n; probability S, events, P(E)) against their
  definitions, and exact rational arithmetic and expression identity inside equality chains;
- per line: local status (the step on its own inputs) and global status (taint from an earlier
  break, so later correct work is CARRIED_FORWARD), then the last safe checkpoint and final answer.
- a main line that explicitly depends on a margin note whose arithmetic is wrong, and copies the note's written
  result, is checked against that result: it inherits the margin's error (CARRIED_FORWARD) rather than making a
  second one. Without an explicit dependency nothing is inferred (spec: link margin to main; do not infer).
Numerical evaluation may show that two things differ; it never establishes that they are equal.
Everything here is server-side and includes answer keys.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from itertools import pairwise

from sympy import Basic, Expr, FiniteSet, Integer, S, Set, Symbol, sqrt, sstr

from app import worker
from app.parser import PROBABILITY, Statement, UnsupportedSyntax, parse_statement, symbol
from app.reference import (
    QuestionKind,
    QuestionModel,
    Reference,
    Relation,
    as_outcomes,
    build_reference,
    check_number,
    check_outcome_set,
    event_outcomes,
    parse_question,
    probability,
    solution_set,
)

# Names with a fixed meaning: quadratic coefficients and discriminant, AP terms, the sample space.
A, B, C, DISCRIMINANT = symbol("a"), symbol("b"), symbol("c"), symbol("D")
DIFFERENCE, TERM_NUMBER = symbol("d"), symbol("n")
SAMPLE_SPACE = symbol("S")
_TERM_NAME = re.compile(r"^[atT]_(\d+|n)$")  # a_10, t_10, T_n: a term of an AP


# Result types.


class LocalStatus(StrEnum):
    """Validity of one step judged on its own inputs, ignoring earlier breaks."""

    VALID = "VALID"
    VALID_CONDITIONAL = "VALID_CONDITIONAL"  # valid, but its new candidates must be checked later
    INVALID = "INVALID"
    UNKNOWN = "UNKNOWN"
    UNVERIFIED = "UNVERIFIED"


class GlobalStatus(StrEnum):
    """Where a step stands on the route, once earlier breaks are taken into account (spec 7.4)."""

    SAFE = "SAFE"  # verified all the way from the question
    FIRST_BREAK = "FIRST_BREAK"  # the first locally invalid step
    INDEPENDENT_BREAK = "INDEPENDENT_BREAK"  # another locally invalid step after the first break
    CARRIED_FORWARD = "CARRIED_FORWARD"  # locally valid, but built on a broken step
    UNVERIFIED = "UNVERIFIED"  # could not be checked
    OFF_ROUTE = "OFF_ROUTE"  # crossed-out or margin work that the active route does not use


class CheckKind(StrEnum):
    """Which kind of check produced a relation."""

    EQUATION = "equation"
    FORMULA = "formula"  # roots from the quadratic formula and the named a, b, D
    ASSIGNMENT = "assignment"  # a, b, c or D against their definitions
    ARITHMETIC = "arithmetic"
    IDENTITY = "identity"
    CONDITIONAL = "conditional"
    AP = "ap"
    PROBABILITY = "probability"
    NONE = "none"


class Provenance(StrEnum):
    """How a result was established."""

    EXACT_ARITHMETIC = "exact_arithmetic"
    SYMBOLIC = "symbolic"
    FINITE_ENUMERATION = "finite_enumeration"
    TYPED_CALCULATOR = "typed_calculator"
    NUMERIC_COUNTEREXAMPLE = "numeric_counterexample"  # can only ever show a difference
    NONE = "none"


class LineStatus(StrEnum):
    """How a line appears in the notebook."""

    ACTIVE = "active"
    CROSSED_OUT = "crossed_out"
    MARGIN = "margin"


@dataclass(frozen=True)
class StudentLine:
    """One confirmed line of the student's work (oracle mode: text a person has checked)."""

    id: str
    text: str
    status: LineStatus = LineStatus.ACTIVE
    depends_on: tuple[str, ...] = ()  # empty means the line before (the question "Q" for the first line)


@dataclass(frozen=True)
class SubCheck:
    """One claim checked inside a line, e.g. one "=" of a chain or a named value's definition."""

    kind: CheckKind
    relation: Relation
    detail: str
    provenance: Provenance


@dataclass(frozen=True)
class LineResult:
    """The verdict for one line: the edge from its input context, with local and global status."""

    line_id: str
    edge_id: str  # "<input>-><line>"; the input is the last line that changed the context, or "Q"
    status: LineStatus
    kind: CheckKind
    relation: Relation
    local_status: LocalStatus
    global_status: GlobalStatus
    conditions: tuple[str, ...] = ()  # e.g. "x != 0" for a lost root, "check x = -2" for a new candidate
    lost: tuple[str, ...] = ()
    gained: tuple[str, ...] = ()
    checks: tuple[SubCheck, ...] = ()
    provenance: Provenance = Provenance.NONE
    reason: str = ""  # why a line is UNVERIFIED or UNKNOWN


@dataclass(frozen=True)
class Checkpoint:
    """The last safe checkpoint: a verified context, which may be named values rather than one equation."""

    line_id: str
    equation: str | None
    bindings: Mapping[str, str]


@dataclass(frozen=True)
class FinalResult:
    """The final answer compared with the reference."""

    status: Relation
    candidates: tuple[str, ...] = ()
    failing: tuple[str, ...] = ()  # candidates that do not satisfy the question's equation
    open_obligations: tuple[str, ...] = ()  # candidates from conditional steps that were never checked
    reason: str = ""
    unfinished: bool = False  # the last line is about the unknown but the unknown is still on the right side


@dataclass(frozen=True)
class AttemptResult:
    """Everything the verifier found for one attempt (server-side; never sent to the student as is)."""

    question_kind: QuestionKind
    lines: tuple[LineResult, ...]
    first_break: str | None  # edge id
    independent_breaks: tuple[str, ...]  # edge ids
    carried_forward: tuple[str, ...]  # line ids
    last_safe: Checkpoint
    final: FinalResult

    def line(self, line_id: str) -> LineResult:
        """The result for one line id."""
        for result in self.lines:
            if result.line_id == line_id:
                return result
        raise KeyError(line_id)


@dataclass(frozen=True)
class MathContext:
    """What is known at one point of a route: the active equation, named values and taint (spec 7.3)."""

    line_id: str  # the last line that changed this context ("Q" for the question)
    question: QuestionModel
    equations: tuple[Expr, ...] = ()  # active equation(s), each meaning expression = 0; several mean "or"
    sides: tuple[Expr, Expr] | None = None  # both sides, when the active equation is a single one
    solutions: Basic | None = None  # exact real solution set of the active equation; None if unknown
    coefficients: tuple[Expr, Expr, Expr] | None = None  # (a, b, c) when the active equation is quadratic
    orientation: int = 0  # +1 or -1: which way round a, b, c are read off (0 until known)
    bindings: Mapping[Basic, Basic] = field(default_factory=dict)  # named by the student: a, D, a_10, E, P(E)
    head: Basic | None = None  # what the last chain was about (x, D, a_10, P(E)); None for plain equations
    last_values: tuple[Basic, ...] = ()  # the values written last, which a "= ..." line continues
    last_kind: str = ""  # "equation", "binding" or "rewrite": what a continuation line extends
    formula_ready: bool = False  # a, b, c or D were named after the active equation was written
    obligations: tuple[Basic, ...] = ()  # candidates from conditional steps that still need checking
    tainted: bool = False  # this context was reached through a break


@dataclass(frozen=True)
class _Outcome:
    """What one line's checks found, before taint from earlier lines is applied."""

    kind: CheckKind
    relation: Relation
    local_status: LocalStatus
    checks: tuple[SubCheck, ...] = ()
    conditions: tuple[str, ...] = ()
    lost: tuple[str, ...] = ()
    gained: tuple[str, ...] = ()
    provenance: Provenance = Provenance.NONE
    reason: str = ""


@dataclass(frozen=True)
class _ClauseReading:
    """How one clause about the unknown reads: its equations, internal checks and claimed values."""

    equations: tuple[Expr, ...]
    checks: tuple[SubCheck, ...]
    about_unknown: bool  # written as "x = ...": the last values are claimed values of x
    roots: tuple[Basic, ...] | None  # those values, when they are all numbers
    sides: tuple[Expr, Expr] | None
    last_values: tuple[Basic, ...]


# Exact comparisons.

_WRONG = frozenset(
    {Relation.LOST, Relation.DIFFERENT, Relation.VALUE_WRONG, Relation.VERIFIED_DIFFERENT, Relation.INVALID}
)
_UNDECIDED = frozenset({Relation.UNKNOWN, Relation.UNVERIFIED})
_PROVENANCE_ORDER = (
    Provenance.NUMERIC_COUNTEREXAMPLE,
    Provenance.SYMBOLIC,
    Provenance.FINITE_ENUMERATION,
    Provenance.EXACT_ARITHMETIC,
)


def _decide_equal(left: Basic, right: Basic) -> tuple[bool | None, Provenance]:
    """Whether two values are equal: directly for numbers, fractions and sets, otherwise in the worker."""
    if isinstance(left, Set) or isinstance(right, Set):
        return left == right, Provenance.FINITE_ENUMERATION
    if left == right:
        return True, Provenance.EXACT_ARITHMETIC if left.is_Rational else Provenance.SYMBOLIC
    if left.is_Rational and right.is_Rational:
        return False, Provenance.EXACT_ARITHMETIC
    try:
        verdict, method = worker.compute("is_zero", left - right)  # type: ignore[misc]
    except worker.Undecided:
        return None, Provenance.NONE
    return verdict, Provenance(method)


def identity_relation(left: Basic, right: Basic) -> tuple[Relation, Provenance]:
    """Expression identity: VERIFIED_EQUAL only by exact algebra; VERIFIED_DIFFERENT by algebra or a counterexample."""
    verdict, provenance = _decide_equal(left, right)
    relation = {True: Relation.VERIFIED_EQUAL, False: Relation.VERIFIED_DIFFERENT, None: Relation.UNKNOWN}
    return relation[verdict], provenance


def _weakest(provenances: Iterable[Provenance]) -> Provenance:
    """The least exact method that was used (a numeric counterexample ranks below exact algebra)."""
    used = set(provenances)
    return next((provenance for provenance in _PROVENANCE_ORDER if provenance in used), Provenance.NONE)


def _find_match(value: Basic, candidates: Sequence[Basic]) -> tuple[bool | None, list[Provenance]]:
    """Whether the value equals one of the candidates; None if some comparison was undecided."""
    undecided, used = False, []
    for candidate in candidates:
        verdict, provenance = _decide_equal(value, candidate)
        used.append(provenance)
        if verdict:
            return True, [provenance]
        if verdict is None:
            undecided = True
    return (None if undecided else False), used


def _found(value: Basic, candidates: Sequence[Basic]) -> bool:
    """Whether the value is proved equal to one of the candidates."""
    return _find_match(value, candidates)[0] is True


def _same_values(left: Sequence[Basic], right: Sequence[Basic]) -> tuple[bool | None, Provenance]:
    """Whether two lists of values hold the same values (as sets); None if undecided."""
    undecided, used = False, []
    for values, others in ((left, right), (right, left)):
        for value in values:
            verdict, provenances = _find_match(value, others)
            used += provenances
            if verdict is False:
                return False, _weakest(provenances) if provenances else Provenance.EXACT_ARITHMETIC
            if verdict is None:
                undecided = True
    if undecided:
        return None, Provenance.NONE
    return True, _weakest(used) if used else Provenance.EXACT_ARITHMETIC


def _compare_solution_sets(old: Basic | None, new: Basic | None) -> tuple[Relation, tuple[Basic, ...], tuple[Basic, ...]]:
    """Relation of a new real solution set to an old one, with the values lost and gained."""
    if old is None or new is None:
        return Relation.UNKNOWN, (), ()
    if old == new:
        return Relation.EQUIVALENT, (), ()
    if old == S.Reals or new == S.Reals:  # == rather than is: values may come back from the worker as copies
        return (Relation.LOST if old == S.Reals else Relation.GAINED), (), ()
    lost: list[Basic] = []
    gained: list[Basic] = []
    for values, others, missing in ((tuple(old), tuple(new), lost), (tuple(new), tuple(old), gained)):
        for value in values:
            verdict, _ = _find_match(value, others)
            if verdict is None:
                return Relation.UNKNOWN, (), ()
            if not verdict:
                missing.append(value)
    if lost and gained:
        return Relation.DIFFERENT, tuple(lost), tuple(gained)
    if lost:
        return Relation.LOST, tuple(lost), ()
    if gained:
        return Relation.GAINED, (), tuple(gained)
    return Relation.EQUIVALENT, (), ()


def _coefficients(expression: Expr, variable: Symbol) -> tuple[Expr, Expr, Expr] | None:
    """(a, b, c) of a quadratic "expression = 0", from the worker; None if it is not a quadratic."""
    try:
        coefficients = worker.compute("quadratic_coefficients", expression, variable)
    except worker.Undecided:
        return None
    return coefficients if isinstance(coefficients, tuple) else None


def _link_check(left: Sequence[Basic], right: Sequence[Basic], label: str = "") -> SubCheck:
    """Check one "=" in a chain: exact arithmetic for numbers, symbolic identity for expressions."""
    verdict, provenance = _same_values(left, right)
    numeric = all(isinstance(value, Set) or value.is_number for value in (*left, *right))
    if numeric:
        kind = CheckKind.ARITHMETIC
        relation = {True: Relation.VALUE_OK, False: Relation.VALUE_WRONG, None: Relation.UNKNOWN}[verdict]
    else:
        kind = CheckKind.IDENTITY
        relation = {True: Relation.VERIFIED_EQUAL, False: Relation.VERIFIED_DIFFERENT, None: Relation.UNKNOWN}[verdict]
    prefix = f"{label}: " if label else ""
    return SubCheck(kind, relation, f"{prefix}{_show_values(left)} = {_show_values(right)}", provenance)


def _value_check(kind: CheckKind, claimed: Basic, expected: Basic, detail: str) -> SubCheck:
    """Compare a written value with the value its name requires (VALUE_OK/WRONG; VERIFIED/INVALID for AP)."""
    verdict, provenance = _decide_equal(claimed, expected)
    if kind in (CheckKind.AP, CheckKind.PROBABILITY):
        relation = {True: Relation.VERIFIED, False: Relation.INVALID, None: Relation.UNKNOWN}[verdict]
        provenance = Provenance.TYPED_CALCULATOR if verdict is not None else provenance
    else:
        relation = {True: Relation.VALUE_OK, False: Relation.VALUE_WRONG, None: Relation.UNKNOWN}[verdict]
    return SubCheck(kind, relation, detail, provenance)


# Verifying an attempt.


def verify_attempt(question_text: str, lines: Sequence[StudentLine]) -> AttemptResult:
    """Check every line of an attempt (oracle mode: confirmed text) against the question and the reference."""
    question = parse_question(question_text)
    reference = build_reference(question_text)
    dependencies = _dependencies(lines)
    route = _route(lines, dependencies)
    contexts: dict[str, MathContext] = {"Q": _question_context(question)}
    incoming: dict[str, MathContext] = {}
    results: list[LineResult] = []
    margin_claims: dict[str, tuple[Basic, Basic]] = {}  # margin note -> (its computed value, the value it wrote)
    for line in lines:
        before = _merge([contexts[name] for name in dependencies[line.id]])
        outcome, after = _check_line(line, before)
        claims = [margin_claims[name] for name in line.depends_on if name in margin_claims]  # explicit links only
        if outcome.local_status is LocalStatus.INVALID and line.status is LineStatus.ACTIVE and claims:
            outcome, after = _check_with_margin(line, before, claims) or (outcome, after)
        if line.status is LineStatus.MARGIN and outcome.kind is CheckKind.ARITHMETIC and outcome.local_status is LocalStatus.INVALID:
            claim = _margin_claim(line, before)
            if claim is not None:
                margin_claims[line.id] = claim
        if outcome.local_status is LocalStatus.INVALID:
            after = replace(after, tainted=True)
        contexts[line.id], incoming[line.id] = after, before
        results.append(_line_result(line, before, outcome, line.id in route))
    return _summarise(question, reference, results, contexts, incoming)


def _margin_claim(line: StudentLine, context: MathContext) -> tuple[Basic, Basic] | None:
    """A margin calculation that does not hold, such as 9 + 7 = 15: its computed value and the value it wrote
    (16, 15). None unless the note is one chain of single numbers."""
    try:
        statement = parse_statement(line.text)
    except UnsupportedSyntax:
        return None
    if len(statement.clauses) != 1:
        return None
    parts = _substitute_parts(statement.clauses[0].parts, _evaluation_bindings(context))
    if any(len(part) != 1 or isinstance(part[0], Set) or not part[0].is_number for part in parts):
        return None
    computed, written = parts[0][0], parts[-1][0]
    return (computed, written) if _decide_equal(computed, written)[0] is False else None


def _check_with_margin(
    line: StudentLine, before: MathContext, claims: Sequence[tuple[Basic, Basic]]
) -> tuple[_Outcome, MathContext] | None:
    """A main line that copies a margin note's written result, checked against that result: valid against the
    equation as the note says it is, so it inherits the note's error. None if no note explains the line."""
    for claim in claims:
        as_written = _as_the_margin_says(before, claim)
        if as_written is None:
            continue
        outcome, after = _check_line(line, as_written)
        if outcome.local_status in (LocalStatus.VALID, LocalStatus.VALID_CONDITIONAL):
            return outcome, after
    return None


def _as_the_margin_says(context: MathContext, claim: tuple[Basic, Basic]) -> MathContext | None:
    """The active equation with a margin note's computed value replaced by the value the note wrote: 2x = 16
    becomes 2x = 15 after 9 + 7 = 15. None when the equation does not hold that value as one side's number."""
    computed, written = claim
    variable = context.question.variable
    if context.sides is None or variable is None:
        return None
    left, right = (side.xreplace({computed: written}) for side in context.sides)
    if (left, right) == context.sides:
        return None
    equation = left - right
    return replace(
        context,
        equations=(equation,),
        sides=(left, right),
        solutions=solution_set((equation,), variable),
        coefficients=_coefficients(equation, variable),
        orientation=_orientation((left, right)),
    )


def _dependencies(lines: Sequence[StudentLine]) -> dict[str, tuple[str, ...]]:
    """Each line's inputs: its depends_on, or else the line before it (the question "Q" for the first)."""
    result: dict[str, tuple[str, ...]] = {}
    previous = "Q"
    for line in lines:
        if line.id in result or line.id == "Q":
            raise ValueError("line ids must be unique")
        inputs = line.depends_on or (previous,)
        if any(name != "Q" and name not in result for name in inputs):
            raise ValueError("a line can depend only on the question or on earlier lines")
        result[line.id] = tuple(inputs)
        previous = line.id
    return result


def _route(lines: Sequence[StudentLine], dependencies: Mapping[str, tuple[str, ...]]) -> set[str]:
    """Active lines plus every line they depend on, directly or not (margin work can feed the route)."""
    route: set[str] = set()
    pending = [line.id for line in lines if line.status is LineStatus.ACTIVE]
    while pending:
        name = pending.pop()
        if name != "Q" and name not in route:
            route.add(name)
            pending.extend(dependencies[name])
    return route


def _merge(contexts: Sequence[MathContext]) -> MathContext:
    """Combine the contexts of several inputs: the first one's equation, and everyone's names and taint."""
    if len(contexts) == 1:
        return contexts[0]
    bindings: dict[Basic, Basic] = {}
    for context in contexts:
        bindings.update(context.bindings)
    return replace(
        contexts[0],
        line_id="+".join(context.line_id for context in contexts),
        bindings=bindings,
        tainted=any(context.tainted for context in contexts),
        formula_ready=any(context.formula_ready for context in contexts),
        obligations=tuple(dict.fromkeys(value for context in contexts for value in context.obligations)),
    )


def _question_context(question: QuestionModel) -> MathContext:
    """The context at the start of the route ("Q"): the question's equation and nothing named yet."""
    if question.kind is not QuestionKind.EQUATION or question.sides is None or question.variable is None:
        return MathContext("Q", question)
    left, right = question.sides
    expression = left - right
    return MathContext(
        "Q",
        question,
        equations=(expression,),
        sides=question.sides,
        solutions=solution_set((expression,), question.variable),
        coefficients=_coefficients(expression, question.variable),
        orientation=_orientation(question.sides),
    )


def _check_line(line: StudentLine, context: MathContext) -> tuple[_Outcome, MathContext]:
    """Check one line against its input context; return the outcome and the context after the line."""
    try:
        statement = parse_statement(line.text)
    except UnsupportedSyntax as error:
        return _unverified(f"unsupported syntax ({error})"), context
    try:
        if statement.continued:
            outcome, after = _check_continuation(statement, context, line.id)
        else:
            outcome, after = _check_statement(statement, context, line.id)
    except (TypeError, ValueError, ArithmeticError, RecursionError):
        return _unverified("this line could not be checked"), context
    if outcome.local_status in (LocalStatus.UNKNOWN, LocalStatus.UNVERIFIED):
        return outcome, context  # nothing verified to build on: later lines are checked against the earlier context
    return outcome, after


def _check_statement(statement: Statement, context: MathContext, line_id: str) -> tuple[_Outcome, MathContext]:
    """Route a line by what its clauses are about: the unknown, named values, or plain calculations."""
    kinds = {_clause_kind(clause.parts, context.question) for clause in statement.clauses}
    if kinds == {"equation"}:
        return _check_equation_line(statement, context, line_id)
    if kinds == {"binding"}:
        return _check_binding_line(statement, context, line_id)
    if kinds == {"rewrite"}:
        return _check_rewrite_line(statement, context, line_id)
    if kinds == {"bare"}:
        return _unverified("no equation or value to check"), context
    return _unverified("mixes different kinds of statement"), context


def _clause_kind(parts: tuple[tuple[Basic, ...], ...], question: QuestionModel) -> str:
    """"bare" (no =), "binding" (a named value), "equation" (about the unknown) or "rewrite" (a calculation)."""
    if len(parts) == 1:
        return "bare"
    head = parts[0]
    if len(head) == 1 and _is_name(head[0]) and head[0] != question.variable:
        return "binding"
    variable = question.variable
    if variable is not None and any(
        not isinstance(value, Set) and variable in value.free_symbols for part in parts for value in part
    ):
        return "equation"
    return "rewrite"


def _is_name(value: Basic) -> bool:
    """Whether a value is a plain name (x, D, a_10) or a probability P(E)."""
    return isinstance(value, Symbol) or value.func == PROBABILITY


def _check_equation_line(statement: Statement, context: MathContext, line_id: str) -> tuple[_Outcome, MathContext]:
    """Check a line about the unknown (an equation, an "or" list or roots) against the active equation."""
    variable = context.question.variable
    if variable is None or not context.equations:
        return _unverified("there is no earlier equation to compare with"), context
    bindings = _evaluation_bindings(context)
    readings: list[_ClauseReading] = []
    for clause in statement.clauses:
        parts = _substitute_parts(clause.parts, bindings)
        values = [value for part in parts for value in part]
        if any(isinstance(value, Set) for value in values) or _unknown_names(values, {variable}):
            return _unverified("uses names that are not defined here"), context
        readings.append(_read_equation_clause(parts, variable))
    equations = tuple(equation for reading in readings for equation in reading.equations)
    links = [check for reading in readings for check in reading.checks]
    claimed = [reading.roots for reading in readings]
    roots = None if any(values is None for values in claimed) else tuple(v for values in claimed if values for v in values)
    solutions = solution_set(equations, variable)
    relation, lost, gained = _compare_solution_sets(context.solutions, solutions)
    single = len(readings) == 1 and len(equations) == 1
    sides = readings[0].sides if single else None
    if context.formula_ready and roots:
        outcome, obligations = _formula_outcome(roots, bindings, relation, links), context.obligations
    else:
        outcome, obligations = _equation_outcome(relation, lost, gained, links, context, sides)
    after = replace(
        context,
        line_id=line_id,
        equations=equations,
        sides=sides,
        solutions=solutions,
        coefficients=_coefficients(equations[0], variable) if single and not readings[0].about_unknown else None,
        orientation=_orientation(sides),
        head=variable if all(reading.about_unknown for reading in readings) else None,
        last_values=readings[-1].last_values,
        last_kind="equation",
        formula_ready=False,
        obligations=obligations,
    )
    return outcome, after


def _read_equation_clause(parts: tuple[tuple[Basic, ...], ...], variable: Symbol) -> _ClauseReading:
    """Read "x = e1 = e2" (claimed values of x) or "e0 = e1 = ... = ek" (rewrites, then one equation)."""
    if parts[0] == (variable,):
        values = parts[-1]
        return _ClauseReading(
            equations=tuple(variable - value for value in values),
            checks=tuple(_link_check(left, right) for left, right in pairwise(parts[1:])),
            about_unknown=True,
            roots=values if all(value.is_number for value in values) else None,
            sides=(variable, values[0]) if len(values) == 1 else None,
            last_values=values,
        )
    lefts, rights = parts[-2], parts[-1]
    return _ClauseReading(
        equations=tuple(left - right for left in lefts for right in rights),
        checks=tuple(_link_check(left, right) for left, right in pairwise(parts[:-1])),
        about_unknown=False,
        roots=None,
        sides=(lefts[0], rights[0]) if len(lefts) == len(rights) == 1 else None,
        last_values=rights,
    )


def _formula_outcome(
    roots: tuple[Basic, ...], bindings: Mapping[Basic, Basic], relation: Relation, links: list[SubCheck]
) -> _Outcome:
    """Roots written right after naming a, b, c or D: check the quadratic formula with those values."""
    formula = _formula_check(roots, bindings)
    deciding = [formula.relation, *(check.relation for check in links)]
    compared = SubCheck(CheckKind.EQUATION, relation, "roots compared with the active equation", Provenance.SYMBOLIC)
    return _Outcome(
        CheckKind.FORMULA,
        _worst(deciding),
        _local_status(deciding),
        (formula, *links, compared),
        provenance=formula.provenance,
    )


def _formula_check(roots: tuple[Basic, ...], bindings: Mapping[Basic, Basic]) -> SubCheck:
    """Compare claimed roots with the quadratic formula applied to the student's own a, b and D."""
    expected = _formula_roots(bindings)
    if expected is None:
        return SubCheck(CheckKind.FORMULA, Relation.UNKNOWN, "a, b and D do not give formula values", Provenance.NONE)
    if expected:
        verdict, provenance = _same_values(roots, expected)
    else:
        verdict, provenance = False, Provenance.EXACT_ARITHMETIC  # D < 0: the formula gives no real roots
    relation = {True: Relation.VALUE_OK, False: Relation.VALUE_WRONG, None: Relation.UNKNOWN}[verdict]
    shown = _show_values(expected) if expected else "no real roots"
    return SubCheck(CheckKind.FORMULA, relation, f"(-b ± √D)/(2a) gives {shown}", provenance)


def _formula_roots(bindings: Mapping[Basic, Basic]) -> tuple[Basic, ...] | None:
    """(-b ± √D)/(2a) from the named values (D = b² - 4ac if D was not named); None if not computable."""
    a, b, discriminant = bindings.get(A), bindings.get(B), bindings.get(DISCRIMINANT)
    if not (isinstance(a, Expr) and isinstance(b, Expr) and isinstance(discriminant, Expr)):
        return None
    if not (a.is_number and b.is_number and discriminant.is_number) or a == 0:
        return None
    if discriminant.is_negative:
        return ()
    if discriminant.is_negative is None:
        return None
    root = sqrt(discriminant)
    return ((-b + root) / (2 * a), (-b - root) / (2 * a))


def _equation_outcome(
    relation: Relation,
    lost: tuple[Basic, ...],
    gained: tuple[Basic, ...],
    links: list[SubCheck],
    context: MathContext,
    sides: tuple[Expr, Expr] | None,
) -> tuple[_Outcome, tuple[Basic, ...]]:
    """Decide an equation step from its solution-set relation, tracking candidates from conditional steps."""
    variable = context.question.variable
    checks = list(links)
    conditions: tuple[str, ...] = ()
    obligations = context.obligations
    acceptable = relation in (Relation.EQUIVALENT, Relation.GAINED)
    if relation is Relation.LOST and lost and all(_found(value, obligations) for value in lost):
        # Dropping candidates that an earlier conditional step introduced is the check that step asked for.
        obligations = tuple(value for value in obligations if not _found(value, lost))
        acceptable = True
    elif relation is Relation.GAINED:
        obligations = obligations + gained
        conditions = tuple(f"check {variable} = {_show(value)}" for value in _ordered(gained))
        checks.append(
            SubCheck(
                CheckKind.CONDITIONAL,
                Relation.NEEDS_CHECK,
                "new candidates must be checked in the earlier equation",
                Provenance.SYMBOLIC,
            )
        )
    elif relation in (Relation.LOST, Relation.DIFFERENT):
        if relation is Relation.LOST:
            conditions = tuple(f"{variable} != {_show(value)}" for value in _ordered(lost))
        located = _side_check(context.sides, sides)
        if located is not None:
            checks.append(located)  # where the change is; informational, the relation already decides
    link_relations = [check.relation for check in links]
    deciding = [Relation.EQUIVALENT if acceptable else relation, *link_relations]
    reported = relation
    if acceptable:
        reported = next((link for link in link_relations if link in _WRONG), relation)
    status = _local_status(deciding, conditional=relation is Relation.GAINED)
    outcome = _Outcome(
        CheckKind.EQUATION, reported, status, tuple(checks), conditions, _shown(lost), _shown(gained), Provenance.SYMBOLIC
    )
    return outcome, obligations


def _side_check(before: tuple[Expr, Expr] | None, after: tuple[Expr, Expr] | None) -> SubCheck | None:
    """If one side of the equation is unchanged, check the rewrite of the other side (where the change is)."""
    if before is None or after is None:
        return None
    if before[1] == after[1] and before[0] != after[0]:
        return _link_check((before[0],), (after[0],), "left side")
    if before[0] == after[0] and before[1] != after[1]:
        return _link_check((before[1],), (after[1],), "right side")
    return None


def _orientation(sides: tuple[Expr, Expr] | None) -> int:
    """How a, b, c are read off: +1 when the right side is 0, -1 when the left side is 0, else not yet known."""
    if sides is None:
        return 0
    if sides[1] == 0:
        return 1
    if sides[0] == 0:
        return -1
    return 0


def _check_binding_line(statement: Statement, context: MathContext, line_id: str) -> tuple[_Outcome, MathContext]:
    """Check named values (a = 2, D = b² - 4ac = 25, a_10 = ..., E = {...}, P(E) = ...) against their meaning."""
    bindings = _evaluation_bindings(context)
    named = dict(context.bindings)
    orientation = context.orientation
    checks: list[SubCheck] = []
    deciding: list[Relation] = []
    head: Basic | None = None
    value: Basic | None = None
    for clause in statement.clauses:
        head = clause.parts[0][0]
        parts = _substitute_parts(clause.parts[1:], bindings)
        if any(len(part) != 1 for part in parts):
            return _unverified("a named value must have a single value"), context
        values = [part[0] for part in parts]
        if _unknown_names(values, {TERM_NUMBER} if _is_general_term(head) else set()):
            return _unverified("uses names that are not defined here"), context
        definition = _definition_check(head, values[0], context, bindings, named, orientation)
        if definition is None:
            return _unverified("this name has no definition to check against"), context
        check, orientation = definition
        links = [_link_check((left,), (right,)) for left, right in pairwise(values)]
        checks += [check, *links]
        deciding += [check.relation, *(link.relation for link in links)]
        value = values[-1]
        named[head] = value
        bindings[head] = value  # later clauses on the same line use this value
    heads = {clause.parts[0][0] for clause in statement.clauses}
    names_formula_values = context.question.kind is QuestionKind.EQUATION and bool(heads & {A, B, C, DISCRIMINANT})
    after = replace(
        context,
        line_id=line_id,
        bindings=named,
        orientation=orientation,
        head=head,
        last_values=(value,) if value is not None else (),
        last_kind="binding",
        formula_ready=context.formula_ready or names_formula_values,
    )
    outcome = _Outcome(
        checks[0].kind, _worst(deciding), _local_status(deciding), tuple(checks), provenance=checks[0].provenance
    )
    return outcome, after


def _definition_check(
    head: Basic,
    claimed: Basic,
    context: MathContext,
    bindings: Mapping[Basic, Basic],
    named: Mapping[Basic, Basic],
    orientation: int,
) -> tuple[SubCheck, int] | None:
    """Check a named value against what that name means here; None if the name has no meaning to check."""
    kind = context.question.kind
    if kind is QuestionKind.EQUATION and head in (A, B, C):
        return _coefficient_check(head, claimed, context, orientation)
    check: SubCheck | None = None
    if kind is QuestionKind.EQUATION and head == DISCRIMINANT:
        check = _discriminant_check(claimed, bindings)
    elif kind is QuestionKind.AP_NTH_TERM:
        check = _ap_check(head, claimed, context.question, bindings, named)
    elif kind is QuestionKind.PROBABILITY:
        check = _probability_check(head, claimed, context.question, bindings, named)
    return (check, orientation) if check is not None else None


def _coefficient_check(
    head: Basic, claimed: Basic, context: MathContext, orientation: int
) -> tuple[SubCheck, int] | None:
    """Check a, b or c against the active quadratic equation, read either way round but consistently."""
    if context.coefficients is None:
        return None
    actual = context.coefficients[(A, B, C).index(head)]
    if orientation == 0 and actual != 0 and claimed in (actual, -actual):
        orientation = 1 if claimed == actual else -1  # the first coefficient read shows which way round
    expected = (orientation or 1) * actual
    detail = f"{_show(head)} from the equation is {_show(expected)}"
    return _value_check(CheckKind.ASSIGNMENT, claimed, expected, detail), orientation


def _discriminant_check(claimed: Basic, bindings: Mapping[Basic, Basic]) -> SubCheck | None:
    """Check D against b² - 4ac, using the student's a, b, c (or the active equation's)."""
    a, b, c = bindings.get(A), bindings.get(B), bindings.get(C)
    if not (isinstance(a, Expr) and isinstance(b, Expr) and isinstance(c, Expr)):
        return None
    expected = b**2 - 4 * a * c
    return _value_check(CheckKind.ASSIGNMENT, claimed, expected, f"D = b² - 4ac = {_show(expected)}")


def _ap_check(
    head: Basic, claimed: Basic, question: QuestionModel, bindings: Mapping[Basic, Basic], named: Mapping[Basic, Basic]
) -> SubCheck | None:
    """Check an AP's a, d, n, general term a_n or a particular term a_k against the AP's definition."""
    if not isinstance(head, Symbol):
        return None
    first, difference = bindings.get(A), bindings.get(DIFFERENCE)
    expected: Basic
    if head == A:
        expected, meaning = question.ap_terms[0], "the first term"
    elif head == DIFFERENCE:
        expected, meaning = question.ap_terms[1] - question.ap_terms[0], "the common difference"
    elif head == TERM_NUMBER:
        expected, meaning = Integer(question.ap_n), "the asked term number"
    else:
        match = _TERM_NAME.match(head.name)
        if match is None or not (isinstance(first, Expr) and isinstance(difference, Expr)):
            return None
        formula = _general_term(named)
        if match.group(1) == "n":
            # Substituted like the claimed value, so a student's earlier "n = 10" is applied to both.
            expected, meaning = _substitute(first + (TERM_NUMBER - 1) * difference, bindings), "a + (n - 1)d"
        elif formula is not None:
            term = Integer(int(match.group(1)))
            expected, meaning = formula.xreplace({TERM_NUMBER: term}), "the general term written earlier"
        else:
            expected, meaning = first + (int(match.group(1)) - 1) * difference, "a + (n - 1)d"
    return _value_check(CheckKind.AP, claimed, expected, f"{_show(head)}: {meaning} gives {_show(expected)}")


def _general_term(named: Mapping[Basic, Basic]) -> Basic | None:
    """The general term a_n (or t_n, T_n) the student wrote, if any."""
    return next((value for name, value in named.items() if _is_general_term(name)), None)


def _is_general_term(name: Basic | None) -> bool:
    """Whether a name is an AP's general term: a_n, t_n or T_n."""
    return isinstance(name, Symbol) and _TERM_NAME.match(name.name) is not None and name.name.endswith("_n")


def _probability_check(
    head: Basic, claimed: Basic, question: QuestionModel, bindings: Mapping[Basic, Basic], named: Mapping[Basic, Basic]
) -> SubCheck | None:
    """Check a sample space S, an event's outcomes or P(E) by exact enumeration of the outcomes."""
    space = as_outcomes(bindings.get(SAMPLE_SPACE))
    if not space or question.event is None:
        return None
    if isinstance(head, Symbol) and isinstance(claimed, Set):
        if head == SAMPLE_SPACE:
            return _outcome_check(claimed, question.sample_space, "the sample space")
        if len(head.name) == 1 and head.name.isupper():
            return _outcome_check(claimed, event_outcomes(space, question.event), f"outcomes that are {question.event}")
        return None
    if head.func == PROBABILITY and isinstance(claimed, Expr):
        event_name = head.args[0]
        favourable = as_outcomes(named[event_name]) if event_name in named else event_outcomes(space, question.event)
        if favourable is None:
            return None
        expected = probability(favourable, space)
        detail = f"P = {len(favourable & space)}/{len(space)} = {_show(expected)}"
        return SubCheck(CheckKind.PROBABILITY, check_number(claimed, expected), detail, Provenance.TYPED_CALCULATOR)
    return None


def _outcome_check(claimed: Basic, expected: frozenset[int], meaning: str) -> SubCheck:
    """Exact membership check of a listed set of outcomes."""
    relation = check_outcome_set(claimed, expected)
    outcomes = as_outcomes(claimed) or frozenset()
    detail = meaning
    if relation is Relation.INVALID:
        detail = f"{meaning}: wrongly included {sorted(outcomes - expected)}, missing {sorted(expected - outcomes)}"
    return SubCheck(CheckKind.PROBABILITY, relation, detail, Provenance.FINITE_ENUMERATION)


def _check_rewrite_line(statement: Statement, context: MathContext, line_id: str) -> tuple[_Outcome, MathContext]:
    """Check a plain calculation such as 49 - 24 = 25 or √D = 5: every "=" must hold exactly."""
    if len(statement.clauses) != 1:
        return _unverified("several separate calculations in one line"), context
    parts = _substitute_parts(statement.clauses[0].parts, _evaluation_bindings(context))
    if _unknown_names([value for part in parts for value in part], set()):
        return _unverified("uses names that are not defined here"), context
    links = [_link_check(left, right) for left, right in pairwise(parts)]
    relations = [link.relation for link in links]
    after = replace(context, line_id=line_id, head=None, last_values=parts[-1], last_kind="rewrite")
    outcome = _Outcome(links[0].kind, _worst(relations), _local_status(relations), tuple(links), provenance=links[0].provenance)
    return outcome, after


def _check_continuation(statement: Statement, context: MathContext, line_id: str) -> tuple[_Outcome, MathContext]:
    """Check a line starting with "=": it continues the last values written on the line it depends on."""
    if not context.last_values or len(statement.clauses) != 1:
        return _unverified("nothing to continue from"), context
    new_parts = _substitute_parts(statement.clauses[0].parts, _evaluation_bindings(context))
    allowed: set[Basic] = {TERM_NUMBER} if _is_general_term(context.head) else set()
    if context.last_kind == "equation" and context.question.variable is not None:
        allowed.add(context.question.variable)
    if _unknown_names([value for part in new_parts for value in part], allowed):
        return _unverified("uses names that are not defined here"), context
    links = [_link_check(left, right) for left, right in pairwise((context.last_values, *new_parts))]
    relations = [link.relation for link in links]
    values = new_parts[-1]
    after = replace(context, line_id=line_id, last_values=values)
    variable = context.question.variable
    if context.last_kind == "binding" and context.head is not None and len(values) == 1:
        after = replace(after, bindings={**context.bindings, context.head: values[0]})
    elif context.last_kind == "equation" and variable is not None and context.head == variable:
        equations = tuple(variable - value for value in values)
        after = replace(
            after,
            equations=equations,
            solutions=solution_set(equations, variable),
            coefficients=None,
            orientation=0,
            sides=(variable, values[0]) if len(values) == 1 else None,
        )
    outcome = _Outcome(links[0].kind, _worst(relations), _local_status(relations), tuple(links), provenance=links[0].provenance)
    return outcome, after


def _evaluation_bindings(context: MathContext) -> dict[Basic, Basic]:
    """Values to substitute: meanings from the question or the active equation, overridden by the student's."""
    question = context.question
    values: dict[Basic, Basic] = {}
    if question.kind is QuestionKind.EQUATION and context.coefficients is not None:
        sign = context.orientation or 1
        values.update(zip((A, B, C), (sign * coefficient for coefficient in context.coefficients)))
    elif question.kind is QuestionKind.AP_NTH_TERM:
        values.update({A: question.ap_terms[0], DIFFERENCE: question.ap_terms[1] - question.ap_terms[0]})
    elif question.kind is QuestionKind.PROBABILITY:
        values[SAMPLE_SPACE] = FiniteSet(*sorted(question.sample_space))
    values.update(context.bindings)
    a, b, c = values.get(A), values.get(B), values.get(C)
    is_quadratic = question.kind is QuestionKind.EQUATION
    if is_quadratic and DISCRIMINANT not in values and all(isinstance(v, Expr) for v in (a, b, c)):
        values[DISCRIMINANT] = b**2 - 4 * a * c  # type: ignore[operator]
    if question.variable is not None:
        values.pop(question.variable, None)  # the unknown itself is never replaced
    return values


def _substitute(value: Basic, bindings: Mapping[Basic, Basic]) -> Basic:
    """Replace named numbers and formulas inside a value (sets and P(E) are looked up, never substituted)."""
    if isinstance(value, Set):
        return value
    replacements = {name: bound for name, bound in bindings.items() if isinstance(name, Symbol) and isinstance(bound, Expr)}
    return value.xreplace(replacements) if replacements else value


def _substitute_parts(parts: tuple[tuple[Basic, ...], ...], bindings: Mapping[Basic, Basic]) -> tuple[tuple[Basic, ...], ...]:
    """Substitute named values into every alternative of every part of a chain."""
    return tuple(tuple(_substitute(value, bindings) for value in part) for part in parts)


def _unknown_names(values: Iterable[Basic], allowed: set[Basic]) -> bool:
    """Whether any value still contains a name with no value here (outside the allowed ones)."""
    return any(not isinstance(value, Set) and bool(value.free_symbols - allowed) for value in values)


def _worst(relations: Sequence[Relation]) -> Relation:
    """The relation that decides a line: the first failure, else the first undecided, else the first one."""
    for group in (_WRONG, _UNDECIDED):
        for relation in relations:
            if relation in group:
                return relation
    return relations[0]


def _local_status(relations: Sequence[Relation], conditional: bool = False) -> LocalStatus:
    """INVALID if any check failed, else UNKNOWN if any was undecided, else VALID (or VALID_CONDITIONAL)."""
    if any(relation in _WRONG for relation in relations):
        return LocalStatus.INVALID
    if any(relation in _UNDECIDED for relation in relations):
        return LocalStatus.UNKNOWN
    return LocalStatus.VALID_CONDITIONAL if conditional else LocalStatus.VALID


def _unverified(reason: str) -> _Outcome:
    """An outcome for a line with nothing checkable: never treated as a maths error."""
    return _Outcome(CheckKind.NONE, Relation.UNVERIFIED, LocalStatus.UNVERIFIED, reason=reason)


def _global_status(local: LocalStatus, input_tainted: bool, on_route: bool) -> GlobalStatus:
    """Apply taint: after a break, locally valid work is CARRIED_FORWARD and new invalid work is independent."""
    if not on_route:
        return GlobalStatus.OFF_ROUTE
    if local in (LocalStatus.UNKNOWN, LocalStatus.UNVERIFIED):
        return GlobalStatus.UNVERIFIED
    if local is LocalStatus.INVALID:
        return GlobalStatus.INDEPENDENT_BREAK if input_tainted else GlobalStatus.FIRST_BREAK
    return GlobalStatus.CARRIED_FORWARD if input_tainted else GlobalStatus.SAFE


def _line_result(line: StudentLine, before: MathContext, outcome: _Outcome, on_route: bool) -> LineResult:
    """Combine a line's outcome with its place on the route into the reported result."""
    return LineResult(
        line_id=line.id,
        edge_id=f"{before.line_id}->{line.id}",
        status=line.status,
        kind=outcome.kind,
        relation=outcome.relation,
        local_status=outcome.local_status,
        global_status=_global_status(outcome.local_status, before.tainted, on_route),
        conditions=outcome.conditions,
        lost=outcome.lost,
        gained=outcome.gained,
        checks=outcome.checks,
        provenance=outcome.provenance,
        reason=outcome.reason,
    )


def _summarise(
    question: QuestionModel,
    reference: Reference,
    results: list[LineResult],
    contexts: Mapping[str, MathContext],
    incoming: Mapping[str, MathContext],
) -> AttemptResult:
    """Collect the route facts: first break, later breaks, carried-forward lines, checkpoint and final answer."""
    on_route = [result for result in results if result.global_status is not GlobalStatus.OFF_ROUTE]
    first = next((result for result in on_route if result.global_status is GlobalStatus.FIRST_BREAK), None)
    active = [result for result in results if result.status is LineStatus.ACTIVE]
    last = active[-1] if active else None
    if first is not None:
        safe = incoming[first.line_id]  # the verified context just before the break
    elif last is not None:
        safe = contexts[last.line_id]
    else:
        safe = contexts["Q"]
    final = _check_final(question, reference, last, contexts[last.line_id] if last is not None else None)
    return AttemptResult(
        question_kind=question.kind,
        lines=tuple(results),
        first_break=first.edge_id if first is not None else None,
        independent_breaks=tuple(r.edge_id for r in on_route if r.global_status is GlobalStatus.INDEPENDENT_BREAK),
        carried_forward=tuple(r.line_id for r in on_route if r.global_status is GlobalStatus.CARRIED_FORWARD),
        last_safe=_checkpoint(safe),
        final=final,
    )


def _checkpoint(context: MathContext) -> Checkpoint:
    """The verified context to rewind to, as text: the active equation and the named values."""
    if context.sides is not None:
        equation: str | None = f"{_show(context.sides[0])} = {_show(context.sides[1])}"
    elif context.equations:
        equation = " or ".join(f"{_show(expression)} = 0" for expression in context.equations)
    else:
        equation = None
    return Checkpoint(context.line_id, equation, {_show(name): _show(value) for name, value in context.bindings.items()})


_FINAL_STATUS = {
    Relation.EQUIVALENT: Relation.CORRECT,
    Relation.LOST: Relation.INCOMPLETE,
    Relation.GAINED: Relation.EXTRA,
    Relation.DIFFERENT: Relation.WRONG,
}


def _check_final(
    question: QuestionModel, reference: Reference, last: LineResult | None, context: MathContext | None
) -> FinalResult:
    """Compare the final answer with the reference: roots for equations, the value for AP and probability."""
    if last is None or context is None:
        return FinalResult(Relation.UNKNOWN, reason="there is no active work")
    if last.local_status in (LocalStatus.UNKNOWN, LocalStatus.UNVERIFIED):
        return FinalResult(Relation.UNKNOWN, reason="the last line could not be checked")
    if question.kind is QuestionKind.EQUATION:
        return _final_roots(question, reference, context)
    if question.kind in (QuestionKind.AP_NTH_TERM, QuestionKind.PROBABILITY):
        return _final_value(question, reference, context)
    return FinalResult(Relation.UNKNOWN, reason="the question is not supported yet")


def _final_roots(question: QuestionModel, reference: Reference, context: MathContext) -> FinalResult:
    """Substitute every candidate into the question and compare the complete set with the reference."""
    solutions = context.solutions
    if context.last_kind != "equation" or context.head != question.variable or not isinstance(solutions, FiniteSet):
        return FinalResult(Relation.UNKNOWN, reason="the work does not end with values of the unknown")
    if not _states_values(context, question.variable):
        # "x = √(6x)" has the right solution set, but it is a true step, not an answer.
        return FinalResult(Relation.UNKNOWN, reason="the unknown is still on the right side", unfinished=True)
    candidates = tuple(_ordered(solutions))
    failing = tuple(value for value in candidates if _satisfies(question, value) is False)
    open_obligations = tuple(value for value in context.obligations if _found(value, candidates))
    status = Relation.UNKNOWN
    if reference.status is Relation.VERIFIED:
        relation, _, _ = _compare_solution_sets(reference.solutions, solutions)
        status = _FINAL_STATUS.get(relation, Relation.UNKNOWN)
        if status is Relation.INCOMPLETE and not candidates:
            status = Relation.WRONG
    return FinalResult(status, _shown(candidates), _shown(failing), _shown(open_obligations), reference.reason)


def _states_values(context: MathContext, variable: Symbol) -> bool:
    """Whether every active equation reads "x = value" with no unknown in the value."""
    # Equations about the unknown are stored as x − value, so x − equation is the value itself.
    return all(not (variable - equation).free_symbols for equation in context.equations)


def _satisfies(question: QuestionModel, value: Basic) -> bool | None:
    """Whether a candidate satisfies the question's equation (exact; None if undecided)."""
    if question.sides is None or question.variable is None:
        return None
    point = {question.variable: value}
    return _decide_equal(question.sides[0].xreplace(point), question.sides[1].xreplace(point))[0]


def _final_value(question: QuestionModel, reference: Reference, context: MathContext) -> FinalResult:
    """Check the asked AP term or probability that the work ends with."""
    head = context.head
    if context.last_kind != "binding" or head is None or not _is_asked_value(head, question) or head not in context.bindings:
        return FinalResult(Relation.UNKNOWN, reason="the work does not end with the asked value")
    value = context.bindings[head]
    if reference.status is not Relation.VERIFIED or reference.value is None:
        return FinalResult(Relation.UNKNOWN, (_show(value),), reason=reference.reason)
    return FinalResult(check_number(value, reference.value), (_show(value),))


def _is_asked_value(head: Basic, question: QuestionModel) -> bool:
    """Whether a name is the asked quantity: the asked AP term (a_10, t_10) or a probability P(E)."""
    if question.kind is QuestionKind.PROBABILITY:
        return head.func == PROBABILITY
    match = _TERM_NAME.match(head.name) if isinstance(head, Symbol) else None
    return match is not None and match.group(1) == str(question.ap_n)


# Formatting for reports.


def _show(value: Basic) -> str:
    """Plain text for a SymPy value, e.g. 1/2, sqrt(73)/4 + 7/4 or {1, 3, 5}."""
    return sstr(value)


def _show_values(values: Sequence[Basic]) -> str:
    """Plain text for one value or several alternatives ("3 or 1/2")."""
    return " or ".join(_show(value) for value in values)


def _ordered(values: Iterable[Basic]) -> list[Basic]:
    """Values in increasing numeric order (text order for non-numbers), for stable reports."""

    def key(value: Basic) -> tuple[int, float, str]:
        """Sort key: numbers first by size, then anything else by text."""
        try:
            return (0, float(value), "")  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return (1, 0.0, _show(value))

    return sorted(values, key=key)


def _shown(values: Iterable[Basic]) -> tuple[str, ...]:
    """Values as sorted plain text."""
    return tuple(_show(value) for value in _ordered(values))
