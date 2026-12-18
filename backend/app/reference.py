"""Independent reference: reads the question alone and solves it; also the typed AP and probability checks.

Pipeline part: maths. Used by verify.py for the final-answer check and to check named values.
Talks to: parser.py (safe parsing) and worker.py (exact solving in the bounded worker). It never sees the
student's lines. Supported questions: one equation in one unknown, the nth term of a listed AP, and one
throw of a die with a prime, even or odd event. Anything else, such as a word problem that needs a model,
is UNSUPPORTED for now. The reference is a private answer key and stays server-side.
Relation, the outcome names of the verification table, is defined here because verify.py uses it too.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from itertools import pairwise

from sympy import Basic, Expr, FiniteSet, Rational, S, Set, Symbol, isprime

from app import worker
from app.parser import PROBABILITY, UnsupportedSyntax, parse_statement

MAX_QUESTION_LENGTH = 1000  # characters


# Result types: the outcome names shared with verify.py, the question's structure and the answer key.


class Relation(StrEnum):
    """Outcome of one check, named as in the specification's verification table (section 7.3)."""

    EQUIVALENT = "EQUIVALENT"  # equation to equation: the same real solutions
    LOST = "LOST"  # some solutions are gone
    GAINED = "GAINED"  # new candidates appeared: a conditional step, not an error by itself
    DIFFERENT = "DIFFERENT"  # solutions both lost and gained
    VERIFIED_EQUAL = "VERIFIED_EQUAL"  # an expression identity holds
    VERIFIED_DIFFERENT = "VERIFIED_DIFFERENT"  # an expression identity fails
    VALUE_OK = "VALUE_OK"  # arithmetic or a named value is right
    VALUE_WRONG = "VALUE_WRONG"  # arithmetic or a named value is wrong
    VERIFIED = "VERIFIED"  # an AP or probability calculator agrees
    INVALID = "INVALID"  # an AP or probability calculator disagrees
    NEEDS_CHECK = "NEEDS_CHECK"  # candidates from a conditional step still have to be checked
    CORRECT = "CORRECT"  # final roots: exactly the reference set
    INCOMPLETE = "INCOMPLETE"  # final roots: some reference roots are missing
    EXTRA = "EXTRA"  # final roots: every reference root plus others
    WRONG = "WRONG"  # final roots: anything else
    UNKNOWN = "UNKNOWN"  # could not be decided (timeout, solution set out of scope)
    UNVERIFIED = "UNVERIFIED"  # nothing checkable: unknown syntax or undefined names
    UNSUPPORTED = "UNSUPPORTED"  # the reference needs a model (word problems)


class QuestionKind(StrEnum):
    """Structured question types the reference can solve without a model."""

    EQUATION = "equation"
    AP_NTH_TERM = "ap_nth_term"
    PROBABILITY = "probability"
    UNSUPPORTED = "unsupported"


class Event(StrEnum):
    """Approved events for one throw of a die."""

    PRIME = "prime"
    EVEN = "even"
    ODD = "odd"


@dataclass(frozen=True)
class QuestionModel:
    """The structure read from a question, without solving it: what is given and what is asked."""

    text: str
    kind: QuestionKind
    reason: str = ""
    variable: Symbol | None = None  # the unknown of an equation question
    sides: tuple[Expr, Expr] | None = None  # the equation's left and right sides
    ap_terms: tuple[Rational, ...] = ()  # the listed terms of an AP question
    ap_n: int = 0  # which term is asked for
    sample_space: frozenset[int] = frozenset()  # outcomes of one throw of a die
    event: Event | None = None


@dataclass(frozen=True)
class Reference:
    """The private answer key, built from the question alone. Never serialised to the student."""

    kind: QuestionKind
    status: Relation  # VERIFIED when solved, otherwise UNKNOWN or UNSUPPORTED
    solutions: Basic | None = None  # exact real solution set of an equation question
    value: Rational | None = None  # the asked AP term or probability
    favourable: frozenset[int] = frozenset()  # outcomes in the asked event
    reason: str = ""


# Typed AP and finite-probability calculators (spec 7.3: VERIFIED, INVALID or UNKNOWN).


def ap_nth_term(first: Rational, difference: Rational, n: int) -> Rational:
    """The nth term a + (n - 1)d of an arithmetic progression."""
    return Rational(first + (n - 1) * difference)


def check_number(claimed: Basic, expected: Rational) -> Relation:
    """VERIFIED if claimed is exactly the expected number, INVALID if it is another number, else UNKNOWN."""
    if not (isinstance(claimed, Expr) and claimed.is_Rational):
        return Relation.UNKNOWN
    return Relation.VERIFIED if claimed == expected else Relation.INVALID


def check_ap_term(claimed: Basic, first: Rational, difference: Rational, n: int) -> Relation:
    """VERIFIED if claimed is the AP's nth term, INVALID if it is another number, otherwise UNKNOWN."""
    if n < 1:
        return Relation.UNKNOWN
    return check_number(claimed, ap_nth_term(first, difference, n))


def event_outcomes(sample_space: frozenset[int], event: Event) -> frozenset[int]:
    """The outcomes of the sample space that belong to the event (exact membership)."""
    return frozenset(outcome for outcome in sample_space if _in_event(outcome, event))


def probability(favourable: frozenset[int], sample_space: frozenset[int]) -> Rational:
    """Exact probability for equally likely outcomes: favourable outcomes over all outcomes."""
    return Rational(len(favourable & sample_space), len(sample_space))


def check_outcome_set(claimed: Basic, expected: frozenset[int]) -> Relation:
    """VERIFIED if claimed lists exactly the expected outcomes, INVALID if other whole numbers, else UNKNOWN."""
    outcomes = as_outcomes(claimed)
    if outcomes is None:
        return Relation.UNKNOWN
    return Relation.VERIFIED if outcomes == expected else Relation.INVALID


def _in_event(outcome: int, event: Event) -> bool:
    """Whether one outcome belongs to an approved event."""
    if event is Event.PRIME:
        return bool(isprime(outcome))
    return outcome % 2 == (0 if event is Event.EVEN else 1)


def as_outcomes(value: Basic | None) -> frozenset[int] | None:
    """The whole-number outcomes in a finite set, or None if the value is not such a set."""
    if value == S.EmptySet:
        return frozenset()
    if not isinstance(value, FiniteSet) or not all(element.is_Integer for element in value):
        return None
    return frozenset(int(element) for element in value)


# Reading the question (no solving).

_AP_QUESTION = re.compile(
    r"(\d+)\s*(?:st|nd|rd|th)\s+term\s+of\s+(?:the\s+|an\s+)?(?:A\.?\s?P\.?|arithmetic\s+progression)\s*[:,]?\s*(.*)",
    re.IGNORECASE | re.DOTALL,
)
_MATH_WORD = re.compile(r"[0-9A-Za-z.+\-−–*/×÷·^()\[\]=⁰¹²³⁴⁵⁶⁷⁸⁹√±]+")
_LETTER_RUN = re.compile(r"[A-Za-z]+")


def parse_question(text: str) -> QuestionModel:
    """Read a question's structure without solving it: an equation, an AP nth term or a die probability."""
    if len(text) > MAX_QUESTION_LENGTH:
        return _unsupported(text, "the question is too long")
    ap_match = _AP_QUESTION.search(text)
    if ap_match:
        return _ap_question(text, int(ap_match.group(1)), ap_match.group(2))
    lowered = text.lower()
    if re.search(r"\bdie\b", lowered) and "probability" in lowered:
        return _probability_question(text, lowered)
    if re.search(r"\b(?:solve|roots?|zeroe?s?)\b", lowered):
        return _equation_question(text)
    return _unsupported(text, "a word problem or unsupported question: reading it needs a model")


def _unsupported(text: str, reason: str) -> QuestionModel:
    """A question the reference cannot solve without a model."""
    return QuestionModel(text, QuestionKind.UNSUPPORTED, reason=reason)


def _ap_question(text: str, n: int, listed: str) -> QuestionModel:
    """An AP nth-term question: at least three listed terms with a common difference."""
    terms: list[Rational] = []
    for piece in listed.replace("…", ",").replace("...", ",").split(","):
        piece = piece.strip().rstrip(".?")
        if not piece:
            continue
        value = _single_number(piece)
        if value is None:
            break  # the list of terms has ended
        terms.append(value)
    if len(terms) < 3 or not 1 <= n <= 1000:
        return _unsupported(text, "an AP question needs three listed terms and a term number")
    if len({later - earlier for earlier, later in pairwise(terms)}) != 1:
        return _unsupported(text, "the listed terms do not have a common difference")
    return QuestionModel(text, QuestionKind.AP_NTH_TERM, ap_terms=tuple(terms), ap_n=n)


def _single_number(text: str) -> Rational | None:
    """The value of text that is one plain number, such as 3, -2 or 1/2; otherwise None."""
    try:
        statement = parse_statement(text)
    except UnsupportedSyntax:
        return None
    if statement.continued or len(statement.clauses) != 1 or len(statement.clauses[0].parts) != 1:
        return None
    values = statement.clauses[0].parts[0]
    if len(values) != 1 or not (isinstance(values[0], Expr) and values[0].is_Rational):
        return None
    return Rational(values[0])


def _probability_question(text: str, lowered: str) -> QuestionModel:
    """One throw of one die (the textbook's six-faced die, equally likely faces) and one event."""
    if not re.search(r"\b(?:thrown|rolled|tossed)\b", lowered) or re.search(r"\b(?:twice|two|three|dice)\b", lowered):
        return _unsupported(text, "only one throw of one die is supported")
    events = [event for event in Event if re.search(rf"\b{event.value}\b", lowered)]
    if len(events) != 1:
        return _unsupported(text, "the event must be one of: prime, even, odd")
    return QuestionModel(text, QuestionKind.PROBABILITY, sample_space=frozenset(range(1, 7)), event=events[0])


def _equation_question(text: str) -> QuestionModel:
    """An equation question: exactly one equation in one unknown among the words of the question."""
    runs: list[list[str]] = [[]]
    for raw in text.rsplit(":", 1)[-1].split():
        word = raw.rstrip(".,;?")
        if _is_math_word(word):
            runs[-1].append(word)
            if word != raw:
                runs.append([])  # punctuation ends a run: "Solve for x, x² = 6x" must not join x to the equation
        elif runs[-1]:
            runs.append([])
    equations = [" ".join(run) for run in runs if any("=" in word for word in run)]
    if len(equations) != 1:
        return _unsupported(text, "expected exactly one equation in the question")
    try:
        statement = parse_statement(equations[0])
    except UnsupportedSyntax:
        return _unsupported(text, "the equation could not be read")
    parts = statement.clauses[0].parts if len(statement.clauses) == 1 else ()
    if statement.continued or len(parts) != 2 or any(len(values) != 1 for values in parts):
        return _unsupported(text, "expected one equation with two sides")
    left, right = parts[0][0], parts[1][0]
    if not (isinstance(left, Expr) and isinstance(right, Expr)) or left.has(PROBABILITY) or right.has(PROBABILITY):
        return _unsupported(text, "expected an equation between expressions")
    unknowns = left.free_symbols | right.free_symbols
    if len(unknowns) != 1:
        return _unsupported(text, "expected an equation in one unknown")
    variable = unknowns.pop()
    if not isinstance(variable, Symbol):
        return _unsupported(text, "expected an equation in one unknown")
    return QuestionModel(text, QuestionKind.EQUATION, variable=variable, sides=(left, right))


def _is_math_word(word: str) -> bool:
    """Whether a word looks like maths: known characters and no letter run longer than one, except sqrt."""
    if not word or _MATH_WORD.fullmatch(word) is None:
        return False
    return all(len(run) == 1 or run.lower() == "sqrt" for run in _LETTER_RUN.findall(word))


# Solving: the independent reference.


def solution_set(equations: Sequence[Expr], variable: Symbol) -> Set | None:
    """Union of the exact real solution sets of "expression = 0" equations; None if any is unknown."""
    result: Set = S.EmptySet
    for expression in equations:
        try:
            part = worker.compute("solve", expression, variable)
        except worker.Undecided:
            return None
        if not isinstance(part, Set):
            return None
        result = result.union(part)
    return result


def build_reference(question_text: str) -> Reference:
    """Solve the question alone (it never sees the student's work): the private key for the final check."""
    question = parse_question(question_text)
    if question.kind is QuestionKind.AP_NTH_TERM:
        first, second = question.ap_terms[0], question.ap_terms[1]
        return Reference(question.kind, Relation.VERIFIED, value=ap_nth_term(first, second - first, question.ap_n))
    if question.kind is QuestionKind.PROBABILITY and question.event is not None:
        favourable = event_outcomes(question.sample_space, question.event)
        value = probability(favourable, question.sample_space)
        return Reference(question.kind, Relation.VERIFIED, value=value, favourable=favourable)
    if question.kind is QuestionKind.EQUATION and question.sides is not None and question.variable is not None:
        left, right = question.sides
        solutions = solution_set((left - right,), question.variable)
        if solutions is None:
            return Reference(question.kind, Relation.UNKNOWN, reason="the equation could not be solved exactly in time")
        return Reference(question.kind, Relation.VERIFIED, solutions=solutions)
    return Reference(question.kind, Relation.UNSUPPORTED, reason=question.reason)
