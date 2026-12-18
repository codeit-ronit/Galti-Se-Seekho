"""Twin problems for transfer (IMPLEMENTATION.md 11.1): worked, faded, unseen diagnostic and next-day practice twins.

Pipeline part: tutoring. Used by tutor.py and session.py (M4 part A), and by main.py's stateless next-day practice
check (check_practice, which stores nothing). Talks to:
- bugs.py: the faulty rule's output B on each candidate, run in its bounded worker;
- reference.py: reads each generated question back and solves it, so the correct output C is checked twice (the
  template's own arithmetic and the reference); also the typed probability calculator;
- verify.py: checks worked steps and the student's twin lines; diagnosis.py: reproduces the twin's bug at a break;
- data/misconceptions.yaml: each entry's twin template and parameters (keys a template does not use, such as
  form and note, are descriptive only).
How a twin is chosen: a template generates every candidate in its parameter ranges, the candidates are put in a
seeded, deterministic order with those of the wanted difficulty first (harder, comparable or accessible next to the
original, by how heavy the arithmetic is), and the first one that passes every check wins (with rivals, the one
separating most still-plausible bugs among the first few valid ones). Checks: not heavy arithmetic, not the identical original
question, not the original's answer, not a twin already used, read back by the reference with the same answer,
B defined and different from C for every explanation of the bug (no complex roots, no zero denominators), and for
worked and faded twins every step verified. An unknown bug gets a practice task labelled non-diagnostic.
Answers, faulty-rule answers and blank answers are private: twin_view is the only form a student's browser receives.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from fractions import Fraction
from itertools import pairwise
from typing import Any, Literal

from pydantic import Field
from sympy import Add, Basic, Expr, FiniteSet, Integer, Pow, Rational, Symbol, expand, sstr
from sympy import Poly as SymPoly
from sympy.polys.polyerrors import PolynomialError

from app import worker
from app.bugs import N, BugContext, Prediction, run_bug
from app.diagnosis import Library, LibraryEntry, ReproductionStatus, bug_context, load_library, observe, reproduce
from app.parser import PROBABILITY, UnsupportedSyntax, parse_statement
from app.reference import (
    Event,
    QuestionKind,
    QuestionModel,
    Relation,
    as_outcomes,
    build_reference,
    event_outcomes,
    parse_question,
    probability,
    solution_set,
)
from app.schemas import MAX_LINES, MAX_QUESTION_TEXT, LineText, Schema
from app.verify import AttemptResult, FinalResult, LocalStatus, StudentLine, verify_attempt

MAX_NUMBER = 200  # heavy arithmetic: no number the student must handle may be larger than this (a prototype choice)
MAX_TRIES = 30  # candidates fully checked per twin (each check runs the worker), in seeded order
MAX_RIVAL_SCORED = 6  # valid candidates compared when rival bugs should be separated
MAX_REJECTED_KEPT = 12  # rejections kept for the inspector
MINUS = "\u2212"  # the minus sign students and the case labels use


class TwinKind(StrEnum):
    """What a twin is for: worked and faded help, the unseen diagnostic check, or next-day practice."""

    DIAGNOSTIC = "diagnostic"
    WORKED = "worked"
    FADED = "faded"
    PRACTICE = "practice"


class Difficulty(StrEnum):
    """How hard a twin should be next to the original (spec 9.4 transfer row: FAST, WORKING, STUCK); the caller
    chooses it by regime."""

    HARDER = "harder"  # unseen harder diagnostic variant
    COMPARABLE = "comparable"  # comparable difficulty
    ACCESSIBLE = "accessible"  # accessible but independent variant


class TwinStatus(StrEnum):
    """Result of checking a student's twin work."""

    CORRECT = "CORRECT"
    SAME_BUG = "SAME_BUG"
    DIFFERENT_ERROR = "DIFFERENT_ERROR"
    UNVERIFIED = "UNVERIFIED"


class TwinError(ValueError):
    """Twin template data is invalid (an unknown requirement name), which is a data error, not a student one."""


@dataclass(frozen=True)
class TwinStep:
    """One line of a worked or faded twin. A blank step has empty text; what it stands for is private."""

    text: str
    rule: str  # what the step does (collect, factorise, roots, ...): a key for wording, never an answer
    blank: bool = False


@dataclass(frozen=True)
class Twin:
    """A verified twin problem. Fields after steps are private (server-only) and never reach the student."""

    id: str
    kind: TwinKind
    bug_id: str | None
    diagnostic: bool  # True only when the faulty rule's output differs from the correct output (B != C)
    question_text: str
    steps: tuple[TwinStep, ...] = ()  # worked and faded twins only
    answer: Basic | None = field(default=None, repr=False)  # C: the solution set, or the asked value
    faulty_answers: tuple[Basic, ...] = field(default=(), repr=False)  # B: one per alternative of the faulty rule
    blank_answers: tuple[str, ...] = field(default=(), repr=False)  # the text each blank stands for, in order
    rejected: tuple[tuple[str, str], ...] = field(default=(), repr=False)  # (candidate, why), for the inspector


@dataclass(frozen=True)
class TwinResult:
    """Outcome of check_twin. The reason is short and answer-free, for the inspector."""

    status: TwinStatus
    reason: str = ""
    first_break: str | None = None  # edge id of the first verified break in the student's twin work
    answer_only: bool = False  # a correct answer with no working shown; the policy decides what that earns


# Candidates: generated by a template from its parameters, before any verification.


@dataclass(frozen=True)
class _Candidate:
    """One generated twin question. Its answer comes from the template's own exact arithmetic."""

    key: str  # stable identity for the seeded tie-break
    text: str  # the question as the student sees it
    answer: tuple[Fraction, ...]  # C: the roots of an equation, or the one asked value
    is_set: bool  # the answer is a solution set (equations), not one value
    numbers: tuple[int, ...]  # every integer the student must handle, for the heavy-arithmetic check
    steps: tuple[tuple[str, str], ...]  # a worked solution as (text, rule); verified before it is ever shown
    structure: tuple[Any, ...]  # the question's structure, for the identical-question check
    readable: bool = True  # the reference reads this question (False for the integer-range probability form)


@dataclass(frozen=True)
class _Original:
    """The session's question: its reading, its private answer key, structure and shape."""

    model: QuestionModel
    answer: Basic  # the reference's solution set or value (private)
    structure: tuple[Any, ...] | None
    b_sign: int  # sign of b in the original quadratic written with a > 0; 0 when there is none
    template: str | None  # the template matching its shape, for practice when the bug is unknown


@dataclass(frozen=True)
class _Valid:
    """A candidate that passed every check, with its exact answers and the context the bugs ran on."""

    candidate: _Candidate
    answer: Basic
    faulty: tuple[Basic, ...]
    context: BugContext


# Writing numbers and terms the way a student would.


def _num(value: int | Fraction) -> str:
    """A number as written: −5, 1/3, −2/3."""
    value = Fraction(value)
    sign = MINUS if value < 0 else ""
    value = abs(value)
    return f"{sign}{value.numerator}" if value.denominator == 1 else f"{sign}{value.numerator}/{value.denominator}"


def _term(coefficient: int, name: str) -> str:
    """A leading term: 5y, −y, y (or the number itself when there is no name)."""
    if not name:
        return _num(coefficient)
    if coefficient in (1, -1):
        return name if coefficient == 1 else f"{MINUS}{name}"
    return f"{_num(coefficient)}{name}"


def _plus(coefficient: int, name: str = "") -> str:
    """A following term with its sign: " + 5y", " − y", " − 3"; empty when the coefficient is 0."""
    if coefficient == 0:
        return ""
    sign = " + " if coefficient > 0 else f" {MINUS} "
    size = abs(coefficient)
    return sign + (name if size == 1 and name else f"{size}{name}")


def _polynomial(a: int, b: int, c: int, name: str) -> str:
    """ax² + bx + c with clean signs, e.g. 3x² + 5x − 2."""
    return f"{_term(a, name + '²')}{_plus(b, name)}{_plus(c)}"


def _factor(name: str, root: int) -> str:
    """The factor that is zero at a root: x for 0, (x − 2) for 2."""
    return name if root == 0 else f"({name}{_plus(-root)})"


def _ordinal(n: int) -> str:
    """1st, 2nd, 3rd, 4th, 11th, 12th, 21st, ..."""
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


_SUBSCRIPT = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")


def _set_text(values: Sequence[int]) -> str:
    """{2, 3, 5} as written."""
    return "{" + ", ".join(_num(value) for value in values) + "}"


def _primitive(coefficients: Sequence[int | Fraction]) -> tuple[int, ...]:
    """Coefficients scaled to coprime integers with a positive leading one: 2x² − 12x and x² − 6x look the same."""
    fractions = [Fraction(value) for value in coefficients]
    scale = math.lcm(*(value.denominator for value in fractions))
    integers = [int(value * scale) for value in fractions]
    divisor = math.gcd(*integers) or 1
    integers = [value // divisor for value in integers]
    leading = next((value for value in integers if value != 0), 0)
    return tuple(-value for value in integers) if leading < 0 else tuple(integers)


def _span(params: Mapping[str, Any], name: str) -> range:
    """An inclusive integer range from a [low, high] parameter."""
    low, high = params[name]
    return range(int(low), int(high) + 1)


def _requires(params: Mapping[str, Any], known: set[str]) -> set[str]:
    """The template's requirement names, refusing unknown ones (a typo in the data must not pass silently)."""
    wanted = set(params.get("require", ()))
    unknown = wanted - known
    if unknown:
        raise TwinError(f"unknown twin requirement: {sorted(unknown)}")
    return wanted


def _is_prime(value: int) -> bool:
    """Trial division: kept separate from the reference's isprime, so C is computed twice independently."""
    return value >= 2 and all(value % factor for factor in range(2, math.isqrt(value) + 1))


def _in_event(value: int, event: Event) -> bool:
    """Whether one outcome is in an approved event (template arithmetic)."""
    if event is Event.PRIME:
        return _is_prime(value)
    return value % 2 == (0 if event is Event.EVEN else 1)


# Templates (spec 11.1: typed problem templates with clean Class 10 numbers). Each returns every candidate in its
# parameter ranges that meets its own requirements; the spec's rejections happen later, in seeded order.

Generator = Callable[[Mapping[str, Any], "_Original"], list[_Candidate]]


def _monic_no_constant(params: Mapping[str, Any], original: _Original) -> list[_Candidate]:
    """v² = kv (losing the zero root by cancelling v): y² = −5y has roots 0 and −5."""
    _requires(params, set())
    excluded = {int(value) for value in params.get("exclude_k", ())}
    candidates = []
    for name in params.get("variables", ("x",)):
        for k in _span(params, "k"):
            if k == 0 or k in excluded:
                continue
            steps = (
                (f"{name}²{_plus(-k, name)} = 0", "collect"),
                (f"{name}({name}{_plus(-k)}) = 0", "factorise"),
                (f"{name} = 0 or {name} = {_num(k)}", "zero_product"),
            )
            candidates.append(
                _Candidate(f"{name}:{k}", f"Solve {name}² = {_term(k, name)}.", (Fraction(0), Fraction(k)), True, (k,),
                           steps, ("equation", _primitive((1, -k, 0))))  # fmt: skip
            )
    return candidates


def _square_equals_constant(params: Mapping[str, Any], original: _Original) -> list[_Candidate]:
    """x² = k with k a perfect square (always required: clean roots): x² = 49 has roots 7 and −7."""
    _requires(params, {"perfect_square"})
    candidates = []
    for name in params.get("variables", ("x",)):
        for k in _span(params, "k"):
            root = math.isqrt(k) if k > 0 else 0
            if root == 0 or root * root != k:
                continue
            steps = ((f"{name} = ±√{k}", "square_root"), (f"{name} = {root} or {name} = {_num(-root)}", "roots"))
            candidates.append(
                _Candidate(f"{name}:{k}", f"Solve {name}² = {k}.", (Fraction(root), Fraction(-root)), True, (k, root),
                           steps, ("equation", _primitive((1, 0, -k))))  # fmt: skip
            )
    return candidates


def _quadratic_formula(params: Mapping[str, Any], original: _Original) -> list[_Candidate]:
    """ax² + bx + c = 0 by the formula, with two distinct rational roots and coprime coefficients.

    flip: b_sign asks for b with the opposite sign to the original's b (spec 11.1: "flip sign of b").
    """
    requires = _requires(params, {"b_nonzero", "ac_nonzero", "rational_roots"})
    flip = params.get("flip") == "b_sign" and original.b_sign != 0
    candidates = []
    for a in _span(params, "a"):
        for b in _span(params, "b"):
            for c in _span(params, "c"):
                if a == 0 or ("b_nonzero" in requires and b == 0) or ("ac_nonzero" in requires and a * c == 0):
                    continue
                if math.gcd(a, b, c) != 1 or (flip and (b > 0) - (b < 0) != -original.b_sign):
                    continue
                discriminant = b * b - 4 * a * c
                root = math.isqrt(discriminant) if discriminant > 0 else 0
                if root == 0 or root * root != discriminant:
                    continue  # two distinct rational roots: clean numbers, no complex roots
                roots = (Fraction(-b + root, 2 * a), Fraction(-b - root, 2 * a))
                product = f"{b * b}{_plus(-4 * a * c)}" if a * c else ""
                steps = (
                    (f"a = {a}, b = {_num(b)}, c = {_num(c)}", "coefficients"),
                    (f"D = b² {MINUS} 4ac = {product + ' = ' if product else ''}{discriminant}", "discriminant"),
                    (f"x = ({_num(-b)} ± {root})/{2 * a}", "formula"),
                    (f"x = {_num(roots[0])} or x = {_num(roots[1])}", "roots"),
                )
                numbers = (a, b, c, b * b, 4 * a * c, discriminant, root, -b + root, -b - root, 2 * a)
                candidates.append(
                    _Candidate(f"{a}:{b}:{c}", f"Solve {_polynomial(a, b, c, 'x')} = 0 using the quadratic formula.",
                               roots, True, numbers, steps, ("equation", _primitive((a, b, c))))  # fmt: skip
                )
    return candidates


def _monic_factorable(params: Mapping[str, Any], original: _Original) -> list[_Candidate]:
    """x² − (r1 + r2)x + r1·r2 = 0 by factorisation, with distinct integer roots r1 < r2."""
    requires = _requires(params, {"roots_nonzero", "roots_not_opposite"})
    candidates = []
    for r1 in _span(params, "roots"):
        for r2 in _span(params, "roots"):
            if r1 >= r2 or ("roots_nonzero" in requires and 0 in (r1, r2)):
                continue
            if "roots_not_opposite" in requires and r1 == -r2:
                continue
            total, product = r1 + r2, r1 * r2
            steps = (
                (f"x²{_plus(-r1, 'x')}{_plus(-r2, 'x')}{_plus(product)} = 0", "split"),
                (f"x(x{_plus(-r1)}){_plus(-r2)}(x{_plus(-r1)}) = 0", "group"),
                (f"{_factor('x', r1)}{_factor('x', r2)} = 0", "factorise"),
                (f"x = {_num(r1)} or x = {_num(r2)}", "zero_product"),
            )
            candidates.append(
                _Candidate(f"{r1}:{r2}", f"Solve {_polynomial(1, -total, product, 'x')} = 0 by factorisation.",
                           (Fraction(r1), Fraction(r2)), True, (total, product, r1, r2), steps,
                           ("equation", _primitive((1, -total, product))))  # fmt: skip
            )
    return candidates


def _square_of_sum_equation(params: Mapping[str, Any], original: _Original) -> list[_Candidate]:
    """(x + s)² = m with m a perfect square (rational roots): (x + 2)² = 16 has roots 2 and −6."""
    _requires(params, {"rational_roots"})
    candidates = []
    for shift in _span(params, "shift"):
        for square in _span(params, "rhs_square"):
            root = math.isqrt(square) if square > 0 else 0
            if root == 0 or root * root != square:
                continue
            roots = sorted((root - shift, -root - shift), key=lambda value: (value != 0, value))  # a zero root first
            steps = (
                (f"x² + {2 * shift}x + {shift * shift} = {square}", "expand"),
                (f"x² + {2 * shift}x{_plus(shift * shift - square)} = 0", "collect"),
                (f"{_factor('x', roots[0])}{_factor('x', roots[1])} = 0", "factorise"),
                (f"x = {_num(roots[0])} or x = {_num(roots[1])}", "zero_product"),
            )
            numbers = (shift, square, 2 * shift, shift * shift, shift * shift - square, root, *roots)
            candidates.append(
                _Candidate(f"{shift}:{square}", f"Solve (x + {shift})² = {square}.", tuple(map(Fraction, roots)), True,
                           numbers, steps, ("equation", _primitive((1, 2 * shift, shift * shift - square))))  # fmt: skip
            )
    return candidates


def _linear_two_sided(params: Mapping[str, Any], original: _Original) -> list[_Candidate]:
    """mx + k = r with an integer root (a term to move to the other side)."""
    requires = _requires(params, {"k_nonzero", "integer_root"})
    candidates = []
    for m in _span(params, "m"):
        for k in _span(params, "k"):
            for r in _span(params, "r"):
                if m == 0 or ("k_nonzero" in requires and k == 0) or (r - k) % m:
                    continue  # integer roots only: clean numbers
                root = (r - k) // m
                steps = (
                    (f"{_term(m, 'x')} = {_num(r)}{_plus(-k)}", "transpose"),
                    (f"{_term(m, 'x')} = {_num(r - k)}", "evaluate"),
                    (f"x = {_num(root)}", "divide"),
                )
                candidates.append(
                    _Candidate(f"{m}:{k}:{r}", f"Solve {_term(m, 'x')}{_plus(k)} = {_num(r)}.", (Fraction(root),), True,
                               (m, k, r, r - k, root), steps, ("equation", _primitive((m, k - r))))  # fmt: skip
                )
    return candidates


def _ap_nth_term(params: Mapping[str, Any], original: _Original) -> list[_Candidate]:
    """The nth term of an AP given by its first three terms (the form the reference reads)."""
    _requires(params, {"answer_differs_from_inputs"})  # checked for every faulty alternative anyway (B != C)
    excluded = {int(value) for value in params.get("exclude_d", ())}
    candidates = []
    for a in _span(params, "a"):
        for d in _span(params, "d"):
            if d == 0 or d in excluded:
                continue  # d = 0 is a constant sequence, not a useful AP
            for n in _span(params, "n"):
                term = a + (n - 1) * d
                listed = ", ".join(_num(a + index * d) for index in range(3))
                steps = (
                    (f"a = {_num(a)}, d = {_num(d)}", "identify"),
                    (f"aₙ = a + (n {MINUS} 1)d", "general_term"),
                    (f"a{str(n).translate(_SUBSCRIPT)} = {_num(a)} + {n - 1} × {f'({_num(d)})' if d < 0 else d}", "substitute"),
                    (f"= {_num(term)}", "evaluate"),
                )
                candidates.append(
                    _Candidate(f"{a}:{d}:{n}", f"Find the {_ordinal(n)} term of the AP {listed}, …", (Fraction(term),),
                               False, (a, d, n, n - 1, (n - 1) * d, term, a + 2 * d), steps, ("ap", a, d, n))  # fmt: skip
                )
    return candidates


def _probability_steps(space: Sequence[int], favourable: Sequence[int]) -> tuple[tuple[str, str], ...]:
    """S, E, P(E) and, when the fraction reduces, its simplest form."""
    value = Fraction(len(favourable), len(space))
    steps = [
        (f"S = {_set_text(space)}", "sample_space"),
        (f"E = {_set_text(favourable)}", "event"),
        (f"P(E) = {len(favourable)}/{len(space)}", "probability"),
    ]
    if value.denominator != len(space):
        steps.append((f"= {_num(value)}", "simplify"))
    return tuple(steps)


_ARTICLE = {Event.PRIME: "a", Event.EVEN: "an", Event.ODD: "an"}
_RANGE_QUESTION = re.compile(
    r"^A number is chosen at random from the integers (\d+) to (\d+)\. "
    r"Find the probability that it is an? (prime|even|odd) number\.$"
)


def _integer_range(params: Mapping[str, Any], original: _Original) -> list[_Candidate]:
    """A number chosen at random from low..high, with an event (prime by default): 2 to 15 gives P(prime) = 3/7.

    The reference reads only one throw of a die, so these questions are read back and checked by _read_range
    and the reference's typed probability calculator instead.
    """
    _requires(params, {"faulty_differs_from_correct"})  # checked for every faulty alternative anyway (B != C)
    event = Event(params.get("event", Event.PRIME.value))
    candidates = []
    for low in _span(params, "low"):
        for high in _span(params, "high"):
            space = list(range(low, high + 1))
            favourable = [value for value in space if _in_event(value, event)]
            if low < 1 or not 0 < len(favourable) < len(space):
                continue  # P = 0 or 1 is not a useful check
            text = (f"A number is chosen at random from the integers {low} to {high}. "
                    f"Find the probability that it is {_ARTICLE[event]} {event.value} number.")  # fmt: skip
            candidates.append(
                _Candidate(f"{low}:{high}:{event.value}", text, (Fraction(len(favourable), len(space)),), False,
                           (low, high, len(space), len(favourable)), _probability_steps(space, favourable),
                           ("range", low, high, event.value), readable=False)  # fmt: skip
            )
    return candidates


def _die_event(params: Mapping[str, Any], original: _Original) -> list[_Candidate]:
    """One throw of a die and one event. Every P0 event (prime, even, odd) has probability 1/2."""
    _requires(params, set())
    candidates = []
    for name in params.get("events", ()):
        event = Event(name)
        space = list(range(1, 7))
        favourable = [value for value in space if _in_event(value, event)]
        text = f"A die is thrown once. Find the probability of getting {_ARTICLE[event]} {event.value} number."
        candidates.append(
            _Candidate(event.value, text, (Fraction(len(favourable), 6),), False, (6, len(favourable)),
                       _probability_steps(space, favourable), ("die", event.value))  # fmt: skip
        )
    return candidates


# Templates with a generator. The others in the library (die_complement, word_problem_positive) need a reading the
# reference does not have yet (complement events, word problems), so their entries get no twin.
_TEMPLATES: dict[str, Generator] = {
    "monic_no_constant": _monic_no_constant,
    "square_equals_constant": _square_equals_constant,
    "quadratic_formula": _quadratic_formula,
    "monic_factorable": _monic_factorable,
    "square_of_sum_equation": _square_of_sum_equation,
    "linear_two_sided": _linear_two_sided,
    "ap_nth_term": _ap_nth_term,
    "integer_range_prime": _integer_range,
    "die_event": _die_event,
}


# The session's question.


def _equation_coefficients(model: QuestionModel) -> tuple[Rational, ...] | None:
    """Rational coefficients of left − right, highest power first; None if it is not such a polynomial."""
    if model.sides is None or model.variable is None:
        return None
    try:
        coefficients = SymPoly(expand(model.sides[0] - model.sides[1]), model.variable).all_coeffs()
    except PolynomialError:
        return None
    return tuple(coefficients) if all(value.is_Rational for value in coefficients) else None


def _has_square_of_sum(model: QuestionModel) -> bool:
    """Whether a side of the question's equation contains (p + q)² with the unknown inside."""
    sides = model.sides or ()
    return any(
        power.exp == 2 and isinstance(power.base, Add) and model.variable in power.base.free_symbols
        for side in sides
        for power in side.atoms(Pow)
    )


def _shape_template(model: QuestionModel, coefficients: tuple[Rational, ...] | None) -> str | None:
    """The template whose questions look like this one (used for practice when the bug is unknown)."""
    if model.kind is QuestionKind.AP_NTH_TERM:
        return "ap_nth_term"
    if model.kind is QuestionKind.PROBABILITY:
        return "integer_range_prime"  # a die twin would always repeat the answer 1/2; the event is kept
    if model.kind is not QuestionKind.EQUATION or coefficients is None:
        return None
    if len(coefficients) == 2:
        return "linear_two_sided"
    if len(coefficients) != 3:
        return None
    a, b, c = coefficients
    if _has_square_of_sum(model):
        return "square_of_sum_equation"
    if c == 0:
        return "monic_no_constant"
    if b == 0:
        return "square_equals_constant"
    discriminant = b * b - 4 * a * c
    factorable = a == 1 and discriminant > 0 and _is_rational_square(discriminant)
    return "monic_factorable" if factorable else "quadratic_formula"


def _is_rational_square(value: Rational) -> bool:
    """Whether a nonnegative rational p/q (in lowest terms) is the square of a rational: p and q are squares."""
    numerator, denominator = int(value.p), int(value.q)
    return numerator >= 0 and math.isqrt(numerator) ** 2 == numerator and math.isqrt(denominator) ** 2 == denominator


def _read_original(text: str) -> _Original | None:
    """Read and solve the session's question; None when the reference cannot verify it (out of scope)."""
    model = parse_question(text)
    reference = build_reference(text)
    if reference.status is not Relation.VERIFIED:
        return None
    answer = reference.solutions if model.kind is QuestionKind.EQUATION else reference.value
    if answer is None:
        return None
    coefficients = _equation_coefficients(model) if model.kind is QuestionKind.EQUATION else None
    structure: tuple[Any, ...] | None = None
    b_sign = 0
    if coefficients is not None:
        structure = ("equation", _primitive([Fraction(int(value.p), int(value.q)) for value in coefficients]))
        if len(coefficients) == 3 and coefficients[1] != 0:
            b_sign = 1 if (coefficients[1] > 0) == (coefficients[0] > 0) else -1  # sign of b once a > 0
    elif model.kind is QuestionKind.AP_NTH_TERM:
        first, second = model.ap_terms[0], model.ap_terms[1]
        structure = ("ap", first, second - first, model.ap_n)
    elif model.kind is QuestionKind.PROBABILITY and model.event is not None:
        structure = ("die", model.event.value)
    return _Original(model, answer, structure, b_sign, _shape_template(model, coefficients))


# Checking one candidate: cheap checks first (no worker), then reading back, the faulty rule, and the worked steps.

_CORRECT_FINAL = frozenset({Relation.CORRECT, Relation.VERIFIED})


def _exact(values: tuple[Fraction, ...], is_set: bool) -> Basic:
    """The template's answer as an exact SymPy value: a solution set, or one rational."""
    rationals = [Rational(value.numerator, value.denominator) for value in values]
    return FiniteSet(*rationals) if is_set else rationals[0]


def _cheap_rejection(candidate: _Candidate, answer: Basic, original: _Original, avoid: Sequence[Twin]) -> str:
    """Why a candidate fails before any solving, or "" if it passes (spec 11.1 rejections that need no worker)."""
    parts = [*candidate.numbers, *(part for value in candidate.answer for part in (value.numerator, value.denominator))]
    if any(abs(number) > MAX_NUMBER for number in parts):
        return "heavy arithmetic"
    if candidate.structure == original.structure:
        return "identical to the original question"
    if answer == original.answer:
        return "same answer as the original question"
    if any(twin.question_text == candidate.text or twin.answer == answer for twin in avoid):
        return "the same as a twin already used in this session"
    return ""


def _question_context(model: QuestionModel) -> BugContext:
    """The twin question as the verified context the faulty rules run on (the question itself is the checkpoint)."""
    coefficients = None
    if model.sides is not None and model.variable is not None:
        found = worker.compute("quadratic_coefficients", model.sides[0] - model.sides[1], model.variable)
        coefficients = found if isinstance(found, tuple) else None
    terms = model.ap_terms
    return BugContext(
        topic=model.kind.value,
        variable=model.variable,
        sides=model.sides,
        coefficients=coefficients,
        ap_first=terms[0] if len(terms) >= 2 else None,
        ap_difference=terms[1] - terms[0] if len(terms) >= 2 else None,
        ap_n=model.ap_n,
        sample_space=model.sample_space,
        event=model.event.value if model.event is not None else None,
        break_is_final=True,
    )


def _read_range(text: str) -> tuple[frozenset[int], Event] | None:
    """Read back an integer-range probability question this module wrote: its outcomes and its event."""
    match = _RANGE_QUESTION.match(text)
    if match is None:
        return None
    low, high = int(match.group(1)), int(match.group(2))
    return (frozenset(range(low, high + 1)), Event(match.group(3))) if 1 <= low < high else None


def _read_back(candidate: _Candidate, answer: Basic) -> BugContext | None:
    """Read the generated question back and solve it independently; None unless that gives the template's answer.

    A different reading or answer means the wording is ambiguous or the template is wrong, so it is rejected.
    """
    if not candidate.readable:
        read = _read_range(candidate.text)
        if read is None or probability(event_outcomes(read[0], read[1]), read[0]) != answer:
            return None
        return BugContext(QuestionKind.PROBABILITY.value, sample_space=read[0], event=read[1].value, break_is_final=True)
    model = parse_question(candidate.text)
    reference = build_reference(candidate.text)
    solved = reference.solutions if model.kind is QuestionKind.EQUATION else reference.value
    if reference.status is not Relation.VERIFIED or solved != answer:
        return None
    return _question_context(model)


def _final_answer(prediction: Prediction, context: BugContext) -> Basic | None:
    """The final answer a faulty rule's prediction leads to: real roots, a solved equation, the term or P."""
    if prediction.roots is not None:
        real = all(isinstance(root, Expr) and root.is_real is True for root in prediction.roots)
        return FiniteSet(*prediction.roots) if real and prediction.roots else None
    if prediction.equations is not None:
        if context.variable is None:
            return None
        solved = solution_set(prediction.equations, context.variable)
        return solved if isinstance(solved, FiniteSet) and len(solved) > 0 else None  # no real answer: out of scope
    if "P" in prediction.values:
        return prediction.values["P"]
    term = prediction.values.get("term")
    if isinstance(term, Expr):
        value = term.xreplace({N: Integer(context.ap_n)})
        return value if value.is_number else None
    return None


def _faulty_answers(entry: LibraryEntry, context: BugContext) -> tuple[Basic, ...] | None:
    """B for every explanation of a library entry (each runs the approved rule); None if any is undefined here."""
    answers: list[Basic] = []
    for explanation in entry.hypotheses:
        params = {**entry.bug_transform.params, **explanation.params}
        predictions = run_bug(entry.bug_transform.function, context, params)
        if not predictions:
            return None
        for prediction in predictions:
            answer = _final_answer(prediction, context)
            if answer is None:
                return None
            answers.append(answer)
    return tuple(dict.fromkeys(answers))


def _steps_verified(candidate: _Candidate, answer: Basic) -> bool:
    """Whether every worked step checks out from the question to the correct answer (never show an unchecked step)."""
    texts = [text for text, _ in candidate.steps]
    if not candidate.readable:
        return _check_range(candidate.text, texts, answer, ()).status is TwinStatus.CORRECT
    lines = [StudentLine(f"T{number}", text) for number, text in enumerate(texts, start=1)]
    result = verify_attempt(candidate.text, lines)
    return (
        result.first_break is None
        and all(line.local_status is LocalStatus.VALID for line in result.lines)
        and result.final.status in _CORRECT_FINAL
    )


def _verify(candidate: _Candidate, answer: Basic, entry: LibraryEntry | None, needs_steps: bool) -> tuple[_Valid | None, str]:
    """The checks that solve: read back by the reference, B != C for every faulty alternative, then the steps."""
    try:
        context = _read_back(candidate, answer)
        if context is None:
            return None, "the reference reads or solves it differently"
        faulty: tuple[Basic, ...] = ()
        if entry is not None:
            found = _faulty_answers(entry, context)
            if found is None:
                return None, "the faulty rule is undefined here (no real answer, a zero denominator, or it does not apply)"
            if answer in found:
                return None, "the faulty rule agrees with correct maths here"
            faulty = found
        if needs_steps and not _steps_verified(candidate, answer):
            return None, "the worked steps did not verify"
    except worker.Undecided:
        return None, "could not be checked in time"
    return _Valid(candidate, answer, faulty, context), ""


# Choosing a twin.


def _entry(library: Library, bug_id: str | None) -> LibraryEntry | None:
    """The library entry for a bug ID; None for an unknown bug (no ID, or one outside the library)."""
    if bug_id is None:
        return None
    return next((entry for entry in library.entries if entry.id == bug_id), None)


def _tie_break(seed: int | str, kind: TwinKind, key: str) -> str:
    """A seeded, deterministic order: sha256, so it is the same in every process (Python's hash() is salted)."""
    return hashlib.sha256(f"{seed}|{kind.value}|{key}".encode()).hexdigest()


def _load(candidate: _Candidate) -> int:
    """How heavy a candidate's arithmetic is: the largest number the student must handle (a prototype measure)."""
    parts = [*candidate.numbers, *(part for value in candidate.answer for part in (value.numerator, value.denominator))]
    return max((abs(number) for number in parts), default=0)


def _fits(load: int, reference: int, difficulty: Difficulty) -> bool:
    """Whether a load suits the wanted difficulty next to the original's: heavier, within a factor of two, or no heavier."""
    if difficulty is Difficulty.HARDER:
        return load > reference
    if difficulty is Difficulty.ACCESSIBLE:
        return load <= reference
    return reference <= 2 * load and load <= 2 * reference


def _ordered(candidates: Sequence[_Candidate], original: _Original, difficulty: Difficulty, seed: int | str, kind: TwinKind) -> list[_Candidate]:
    """Candidates in seeded order, those of the wanted difficulty first. The rest follow, so a twin is still found
    when none of that difficulty passes the checks.

    The original's load is that of the template's own candidate with the original's structure (the same measure,
    intermediate numbers included); when the template does not generate the original, the median load stands in.
    """
    if not candidates:
        return []
    loads = [_load(candidate) for candidate in candidates]
    own = next((load for candidate, load in zip(candidates, loads, strict=True) if candidate.structure == original.structure), None)
    reference = own if own is not None else sorted(loads)[len(loads) // 2]
    seeded = sorted(zip(candidates, loads, strict=True), key=lambda pair: _tie_break(seed, kind, pair[0].key))
    # sorted() is stable: the seeded order is kept inside each group.
    return [candidate for candidate, load in sorted(seeded, key=lambda pair: not _fits(pair[1], reference, difficulty))]


def _practice_params(library: Library, template: str | None, original: _Original) -> dict[str, Any]:
    """Parameters for practice on an unknown bug: the first library entry using that template, plus the event."""
    params = next((dict(entry.twin.get("params", {})) for entry in library.entries if entry.twin.get("template") == template), {})
    if template == "integer_range_prime" and original.model.event is not None:
        params["event"] = original.model.event.value
    return params


def _first_valid(
    ordered: Sequence[_Candidate], entry: LibraryEntry | None, original: _Original, kind: TwinKind, avoid: Sequence[Twin], wanted: int
) -> tuple[list[_Valid], list[tuple[str, str]]]:
    """Check candidates in seeded order until enough are valid or the try budget is spent; keep the rejections."""
    valid: list[_Valid] = []
    rejected: list[tuple[str, str]] = []
    tries = 0
    needs_steps = kind in (TwinKind.WORKED, TwinKind.FADED)
    for candidate in ordered:
        if len(valid) >= wanted or tries >= MAX_TRIES:
            break
        answer = _exact(candidate.answer, candidate.is_set)
        reason = _cheap_rejection(candidate, answer, original, avoid)
        if not reason:
            tries += 1  # only checks that run the worker count against the budget
            found, reason = _verify(candidate, answer, entry, needs_steps)
            if found is not None:
                valid.append(found)
                continue
        if len(rejected) < MAX_REJECTED_KEPT:
            rejected.append((candidate.text, reason))
    return valid, rejected


def _separation(valid: _Valid, rivals: Sequence[str], target: str | None, library: Library) -> int:
    """How many other still-plausible bugs this twin tells apart: each gives its own answer, unlike C and the rest."""
    seen = {valid.answer, *valid.faulty}
    separated = 0
    for rival_id in dict.fromkeys(rivals):
        entry = _entry(library, rival_id)
        if entry is None or rival_id == target:
            continue
        try:
            answers = _faulty_answers(entry, valid.context)
        except worker.Undecided:
            continue
        if answers and seen.isdisjoint(answers):
            separated += 1
            seen.update(answers)
    return separated


def _make_twin(valid: _Valid, entry: LibraryEntry | None, kind: TwinKind, rejected: Sequence[tuple[str, str]]) -> Twin:
    """The twin itself: a worked twin shows every step; a faded one shows the first and leaves the rest blank."""
    candidate = valid.candidate
    steps: tuple[TwinStep, ...] = ()
    blanks: tuple[str, ...] = ()
    if kind is TwinKind.WORKED:
        steps = tuple(TwinStep(text, rule) for text, rule in candidate.steps)
    elif kind is TwinKind.FADED:
        (first, first_rule), *rest = candidate.steps
        steps = (TwinStep(first, first_rule), *(TwinStep("", rule, blank=True) for _, rule in rest))
        blanks = tuple(text for text, _ in rest)
    bug_id = entry.id if entry is not None else None
    digest = hashlib.sha256(f"{kind.value}|{bug_id}|{candidate.text}".encode()).hexdigest()[:12]
    return Twin(
        id=f"twin-{digest}",
        kind=kind,
        bug_id=bug_id,
        diagnostic=entry is not None,  # every faulty alternative was checked to differ from C
        question_text=candidate.text,
        steps=steps,
        answer=valid.answer,
        faulty_answers=valid.faulty,
        blank_answers=blanks,
        rejected=tuple(rejected),
    )


def build_twin(
    bug_id: str | None,
    question: str | QuestionModel,
    kind: TwinKind | str,
    seed: int | str,
    *,
    avoid: Sequence[Twin] = (),
    rivals: Sequence[str] = (),
    library: Library | None = None,
    difficulty: Difficulty | str = Difficulty.COMPARABLE,
) -> Twin | None:
    """A verified twin for this bug and question, chosen by a seeded tie-break; None when no candidate is valid.

    question: the session's confirmed question text (or the reference's reading of it).
    avoid: twins already used in this session, so worked, faded and diagnostic twins never share a question or
    an answer (no prior reveal counts toward independent transfer). rivals: other still-plausible bug IDs; among
    the first valid candidates, the one whose answer tells most of them apart is preferred.
    difficulty: "harder", "comparable" (default) or "accessible" next to the original; candidates of that
    difficulty are tried first, then the others.
    An unknown bug (None, or an ID outside the library) gets a twin of the question's own shape with
    diagnostic=False; asked for a diagnostic twin, it returns kind PRACTICE, because it cannot discriminate.
    None when the question is outside verified scope, the bug's topic differs from the question's, the template
    needs a reading the reference does not have yet (word problems, complements), or every candidate is rejected.
    """
    kind = TwinKind(kind)
    library = library or load_library()
    original = _read_original(question if isinstance(question, str) else question.text)
    if original is None:
        return None
    entry = _entry(library, bug_id)
    if entry is not None:
        if entry.topic != original.model.kind.value:
            return None  # a twin matches the question's concept and domain
        template, params = entry.twin.get("template"), dict(entry.twin.get("params", {}))
    else:
        kind = TwinKind.PRACTICE if kind is TwinKind.DIAGNOSTIC else kind
        template = original.template
        params = _practice_params(library, template, original)
    if template == "integer_range_prime" and original.model.event is not None:
        params.setdefault("event", original.model.event.value)  # the question's own event, unless the data names one
    generator = _TEMPLATES.get(template or "")
    if generator is None:
        return None
    ordered = _ordered(generator(params, original), original, Difficulty(difficulty), seed, kind)
    valid, rejected = _first_valid(ordered, entry, original, kind, avoid, MAX_RIVAL_SCORED if rivals else 1)
    if not valid:
        return None
    target = entry.id if entry is not None else None
    best = max(valid, key=lambda item: (_separation(item, rivals, target, library), -valid.index(item))) if rivals else valid[0]
    return _make_twin(best, entry, kind, rejected)


def twin_view(twin: Twin) -> dict[str, Any]:
    """The student-safe view of a twin: no answers, faulty answers, blank answers, bug ID or rejections."""
    return {
        "id": twin.id,
        "kind": twin.kind.value,
        "diagnostic": twin.diagnostic,
        "question_text": twin.question_text,
        "steps": [{"text": "" if step.blank else step.text, "rule": step.rule, "blank": step.blank} for step in twin.steps],
    }


# Checking the student's twin work.


def check_twin(twin: Twin, lines: Sequence[str | StudentLine]) -> TwinResult:
    """Check the student's twin work with the verifier: CORRECT, SAME_BUG, DIFFERENT_ERROR or UNVERIFIED.

    lines: the student's own lines, in order. For a faded twin, one entry per blank, in order; they are checked
    together with the given step. SAME_BUG means the final answer is the faulty rule's, or the rule run on the
    student's last safe step reproduces their first broken line.
    """
    texts = [line if isinstance(line, str) else line.text for line in lines]
    if twin.kind is TwinKind.FADED:
        blanks = sum(step.blank for step in twin.steps)
        if len(texts) != blanks:
            return TwinResult(TwinStatus.UNVERIFIED, f"expected {blanks} entries, one per blank")
        entries = iter(texts)
        texts = [next(entries) if step.blank else step.text for step in twin.steps]
    texts = [text.strip() for text in texts if text.strip()]
    if not texts:
        return TwinResult(TwinStatus.UNVERIFIED, "no working to check")
    if _read_range(twin.question_text) is not None:
        result = _check_range(twin.question_text, texts, twin.answer, twin.faulty_answers)
    else:
        result = _check_verified(twin, texts)
    answer_only = result.status is TwinStatus.CORRECT and twin.kind is not TwinKind.FADED and len(texts) == 1
    return TwinResult(result.status, result.reason, result.first_break, answer_only)


def _check_verified(twin: Twin, texts: Sequence[str]) -> TwinResult:
    """Twin work on a question the reference reads: verify_attempt decides; reproduction names the same bug."""
    lines = [StudentLine(f"L{number}", text) for number, text in enumerate(texts, start=1)]
    result = verify_attempt(twin.question_text, lines)
    if result.final.status in _CORRECT_FINAL and result.first_break is None:
        return TwinResult(TwinStatus.CORRECT, "verified complete and correct")
    if _matches(result.final, twin.faulty_answers) or _reproduced(twin, result, lines):
        return TwinResult(TwinStatus.SAME_BUG, "the twin's faulty rule reproduces this work", result.first_break)
    if result.first_break is None and result.final.status is Relation.UNKNOWN:
        return TwinResult(TwinStatus.UNVERIFIED, "no verified final answer")
    return TwinResult(TwinStatus.DIFFERENT_ERROR, "an error other than the twin's faulty rule", result.first_break)


def _matches(final: FinalResult, faulty: Sequence[Basic]) -> bool:
    """Whether the student's final answer is exactly one a faulty alternative gives (exact values, as written by sstr)."""
    if not final.candidates:
        return False
    written = set(final.candidates)
    return any(written == ({sstr(value) for value in answer} if isinstance(answer, FiniteSet) else {sstr(answer)})
               for answer in faulty)  # fmt: skip


def _reproduced(twin: Twin, result: AttemptResult, lines: Sequence[StudentLine]) -> bool:
    """Whether the twin's approved rule, run on the student's last safe step, reproduces their first broken line."""
    entry = _entry(load_library(), twin.bug_id)
    if entry is None or result.first_break is None:
        return False
    context = bug_context(twin.question_text, result, lines)
    line_id = result.first_break.split("->")[-1]
    observation = observe(line_id, {line.id: line.text for line in lines}[line_id], context)
    return any(
        reproduce(entry.bug_transform.function, {**entry.bug_transform.params, **explanation.params}, context, observation).status
        is ReproductionStatus.REPRODUCED
        for explanation in entry.hypotheses
    )


def _set_name(value: Basic) -> bool:
    """Whether a name holds a set of outcomes: S, or one capital letter naming an event (not P or D)."""
    return isinstance(value, Symbol) and len(value.name) == 1 and value.name.isupper() and value.name not in ("P", "D")


def _probability_name(value: Basic) -> bool:
    """Whether a name is a probability: P(E), or a plain P."""
    return value.func == PROBABILITY or (isinstance(value, Symbol) and value.name == "P")


def _check_range(question_text: str, texts: Sequence[str], answer: Basic | None, faulty: Sequence[Basic]) -> TwinResult:
    """Probability work on an integer-range question, by exact enumeration with the reference's typed calculator.

    The reference reads only die questions, so the question is read back by _read_range. Every written S, event
    set and calculation is checked; the final probability decides. Lines that cannot be read are not checked and
    are never counted as errors.
    """
    read = _read_range(question_text)
    if read is None:
        return TwinResult(TwinStatus.UNVERIFIED, "the question could not be read back")
    space, event = read
    final: Basic | None = None
    errors = 0
    for text in texts:
        try:
            statement = parse_statement(text)
        except UnsupportedSyntax:
            continue
        for clause in statement.clauses:
            if any(len(part) != 1 for part in clause.parts):
                continue  # ± alternatives are not probability work
            values = [part[0] for part in clause.parts]
            if not statement.continued and len(values) >= 2 and _set_name(values[0]):
                expected = space if values[0].name == "S" else event_outcomes(space, event)
                errors += as_outcomes(values[-1]) != expected
                continue
            if statement.continued and final is not None:
                values = [final, *values]
            elif len(values) >= 2 and _probability_name(values[0]):
                values = values[1:]
            if not all(isinstance(value, Expr) and value.is_number for value in values):
                continue
            errors += any(left != right for left, right in pairwise(values))
            final = values[-1]
    if final is None:
        return TwinResult(TwinStatus.UNVERIFIED, "no probability value to check")
    if final == answer and not errors:
        return TwinResult(TwinStatus.CORRECT, "verified by exact enumeration")
    if any(final == wrong for wrong in faulty):
        return TwinResult(TwinStatus.SAME_BUG, "the final probability is the faulty rule's")
    return TwinResult(TwinStatus.DIFFERENT_ERROR, "an error other than the twin's faulty rule")


# The next-day practice check (POST /api/practice/check): stateless, nothing is stored.


PracticeStatus = Literal["CORRECT", "INCORRECT", "UNVERIFIED"]


class PracticeCheckRequest(Schema):
    """Body of POST /api/practice/check: a practice question (as the card gave it) and the student's lines."""

    question: str = Field(min_length=1, max_length=MAX_QUESTION_TEXT)
    lines: list[LineText] = Field(min_length=1, max_length=MAX_LINES)


class PracticeCheckReply(Schema):
    """The check's result only: no answer, no line verdicts. CORRECT means complete and verified; INCORRECT means the
    work is checkable and not correct; UNVERIFIED means nothing could be checked (or the question is out of scope)."""

    status: PracticeStatus
    answer_only: bool  # a correct answer with no working shown


_PRACTICE_STATUS: dict[TwinStatus, PracticeStatus] = {
    TwinStatus.CORRECT: "CORRECT",
    TwinStatus.SAME_BUG: "INCORRECT",
    TwinStatus.DIFFERENT_ERROR: "INCORRECT",
    TwinStatus.UNVERIFIED: "UNVERIFIED",
}


def _practice_answer(question: str) -> Basic | None:
    """The question's answer, solved again here (the integer-range reading or the reference); None out of scope."""
    read = _read_range(question)
    if read is not None:
        return probability(event_outcomes(read[0], read[1]), read[0])
    original = _read_original(question)
    return original.answer if original is not None else None


def check_practice(question: str, lines: Sequence[str]) -> TwinResult:
    """Check next-day practice work with the reference and the verifier, as for a twin. Stateless: the question is
    read and solved again, nothing is kept. No bug is known here, so the result is never SAME_BUG."""
    answer = _practice_answer(question.strip())
    if answer is None:
        return TwinResult(TwinStatus.UNVERIFIED, "the question is outside what can be checked")
    practice = Twin(id="practice", kind=TwinKind.PRACTICE, bug_id=None, diagnostic=False, question_text=question.strip(), answer=answer)
    return check_twin(practice, lines)


def practice_reply(request: PracticeCheckRequest) -> PracticeCheckReply:
    """The route's reply for one practice check."""
    result = check_practice(request.question, request.lines)
    return PracticeCheckReply(status=_PRACTICE_STATUS[result.status], answer_only=result.answer_only)
