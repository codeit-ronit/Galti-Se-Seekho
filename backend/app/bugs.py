"""Executable misconception bugs: the 17 approved rules, their counterexample generators and the worker that runs them.

Pipeline part: diagnosis. Used by diagnosis.py (reproduction tests, library validation) and the tests.
Talks to: worker.py (the BoundedWorker class; these rules run in their own bounded worker process, separate
from the verifier's), parser.py (symbol), reference.py (die events) and SymPy inside the worker.
Python functions here are handwritten and reviewed; never execute LLM-generated code. A model or a library
entry may only name an approved function ID, and run_bug refuses any other ID. Each rule is
bug_transform(context, params) -> alternative predictions, or None when it does not apply in that context.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sympy import Add, Basic, Expr, FiniteSet, Integer, Pow, Rational, S, Symbol, cancel, expand, isprime, solveset, sqrt, sstr

from app import worker
from app.parser import symbol
from app.reference import Event, QuestionKind, event_outcomes

if TYPE_CHECKING:
    from app.diagnosis import LibraryEntry

N = symbol("n")  # the term number in an AP's general term


class UnapprovedFunction(ValueError):
    """A function ID that is not in the approved registry of handwritten functions."""


@dataclass(frozen=True)
class BugContext:
    """The verified context an executable rule runs on: the last safe checkpoint plus the question's facts."""

    topic: str  # a QuestionKind value
    variable: Symbol | None = None
    sides: tuple[Expr, Expr] | None = None  # the last safe equation (or the question's)
    coefficients: tuple[Expr, Expr, Expr] | None = None  # (a, b, c) when that equation is quadratic
    bindings: Mapping[str, Basic] = field(default_factory=dict)  # verified named values at the checkpoint
    ap_first: Expr | None = None
    ap_difference: Expr | None = None
    ap_n: int = 0
    sample_space: frozenset[int] = frozenset()
    event: str | None = None
    complement_asked: bool = False  # no P0 question reading sets this yet
    positive_domain: bool = False  # set only from a confirmed problem model (word problems are P1)
    break_is_final: bool = False  # the break line is the last active line


@dataclass(frozen=True)
class Prediction:
    """What a rule predicts: roots, equations (each "expression = 0", joined by "or") and named values."""

    roots: tuple[Basic, ...] | None = None
    equations: tuple[Expr, ...] | None = None
    values: Mapping[str, Basic] = field(default_factory=dict)  # keys: D, a, d, term, event, P


@dataclass(frozen=True)
class Counterexample:
    """A small-number case where the faulty rule and correct maths disagree, plus the candidates skipped."""

    entry_id: str
    params: Mapping[str, Any]
    correct: str
    faulty: str
    rejected: tuple[tuple[str, str], ...] = ()  # (candidate, why it was skipped)


# Executable bugs: handwritten, reviewed functions bug_transform(context, params) -> alternative predictions.
# They run only inside the bounded worker (_BUG_WORKER below). None means "does not apply in this context".

BugFunction = Callable[[BugContext, Mapping[str, Any]], tuple[Prediction, ...] | None]


def _number(value: object) -> Expr | None:
    """The value if it is an explicit number, else None."""
    return value if isinstance(value, Expr) and value.is_number else None


def quadratic_abc(context: BugContext) -> tuple[Expr, Expr, Expr] | None:
    """Quadratic a, b, c: the student's verified named values if all three exist, else the equation's."""
    named = [_number(context.bindings.get(name)) for name in ("a", "b", "c")]
    if all(value is not None for value in named):
        return named[0], named[1], named[2]  # type: ignore[return-value]
    return context.coefficients


def _discriminant(context: BugContext, a: Expr, b: Expr, c: Expr) -> Expr:
    """The verified named D if the student wrote one, otherwise b² − 4ac."""
    named = _number(context.bindings.get("D"))
    return named if named is not None else b**2 - 4 * a * c


def formula_inputs(context: BugContext) -> tuple[Expr, Expr, Expr] | None:
    """(a, b, D) for formula rules, when a is nonzero and D is a nonnegative number."""
    abc = quadratic_abc(context)
    if abc is None or abc[0] == 0:
        return None
    a, b, c = abc
    discriminant = _discriminant(context, a, b, c)
    if not discriminant.is_number or discriminant.is_negative is not False:
        return None
    return a, b, discriminant


def _pick(alternatives: Sequence[tuple[str, Prediction]], params: Mapping[str, Any]) -> tuple[Prediction, ...]:
    """All named alternatives, or only the one params["variant"] names."""
    wanted = params.get("variant")
    return tuple(prediction for name, prediction in alternatives if wanted in (None, name))


def bug_qe_minus_b(context: BugContext, params: Mapping[str, Any]) -> tuple[Prediction, ...] | None:
    """Quadratic formula with b instead of −b: x = (b ± √D)/(2a)."""
    inputs = formula_inputs(context)
    if inputs is None:
        return None
    a, b, discriminant = inputs
    root = sqrt(discriminant)
    return (Prediction(roots=((b + root) / (2 * a), (b - root) / (2 * a))),)


def bug_qe_disc_plus(context: BugContext, params: Mapping[str, Any]) -> tuple[Prediction, ...] | None:
    """Discriminant as b² + 4ac, and the roots the formula then gives."""
    abc = quadratic_abc(context)
    if abc is None or abc[0] == 0:
        return None
    a, b, c = abc
    wrong = b**2 + 4 * a * c
    roots = None
    if wrong.is_number and wrong.is_negative is False:
        roots = ((-b + sqrt(wrong)) / (2 * a), (-b - sqrt(wrong)) / (2 * a))
    return (Prediction(roots=roots, values={"D": wrong}),)


def bug_qe_denom_partial(context: BugContext, params: Mapping[str, Any]) -> tuple[Prediction, ...] | None:
    """Only √D is divided by 2a: x = −b ± √D/(2a)."""
    inputs = formula_inputs(context)
    if inputs is None:
        return None
    a, b, discriminant = inputs
    part = sqrt(discriminant) / (2 * a)
    return (Prediction(roots=(-b + part, -b - part)),)


def bug_qe_factor_sign(context: BugContext, params: Mapping[str, Any]) -> tuple[Prediction, ...] | None:
    """Wrong signs in the factor pair: both rational roots change sign."""
    inputs = formula_inputs(context)
    if inputs is None:
        return None
    a, b, discriminant = inputs
    roots = ((-b + sqrt(discriminant)) / (2 * a), (-b - sqrt(discriminant)) / (2 * a))
    if not all(root.is_Rational for root in roots):
        return None  # factor pairs with signs are a rational-roots method
    return (Prediction(roots=tuple(-root for root in roots)),)


def bug_qe_divide_by_x(context: BugContext, params: Mapping[str, Any]) -> tuple[Prediction, ...] | None:
    """Cancel the variable from both sides without the case x = 0."""
    if context.sides is None or context.variable is None:
        return None
    left, right = context.sides
    variable = context.variable
    if expand(left - right) == 0 or (left - right).xreplace({variable: 0}) != 0:
        return None  # x is not a common factor to cancel
    return (Prediction(equations=(expand(cancel(left / variable) - cancel(right / variable)),)),)


def square_and_constant(context: BugContext) -> tuple[Expr, Expr] | None:
    """(base, k) when the equation reads base² = k with k a nonnegative number (either way round)."""
    if context.sides is None or context.variable is None:
        return None
    for square, other in (context.sides, context.sides[::-1]):
        if (
            isinstance(square, Pow)
            and square.exp == 2
            and context.variable in square.free_symbols
            and other.is_number
            and other.is_negative is False
        ):
            return square.base, other
    abc = context.coefficients
    if abc is not None and abc[0] != 0 and abc[1] == 0 and (-abc[2] / abc[0]).is_negative is False:
        return context.variable, -abc[2] / abc[0]  # ax² + c = 0 written another way
    return None


def bug_qe_sqrt_one_root(context: BugContext, params: Mapping[str, Any]) -> tuple[Prediction, ...] | None:
    """From base² = k keep only base = +√k."""
    found = square_and_constant(context)
    if found is None:
        return None
    base, constant = found
    return (Prediction(equations=(base - sqrt(constant),)),)


def _square_each_term(expression: Expr) -> Expr:
    """Replace every (p + q + ...)² by p² + q² + ...: the faulty expansion."""
    return expression.replace(
        lambda part: isinstance(part, Pow) and part.exp == 2 and isinstance(part.base, Add),
        lambda part: Add(*(term**2 for term in part.base.args)),
    )


def bug_poly_square_sum(context: BugContext, params: Mapping[str, Any]) -> tuple[Prediction, ...] | None:
    """(a + b)² written as a² + b² on either side of the equation."""
    if context.sides is None:
        return None
    left, right = (_square_each_term(side) for side in context.sides)
    if (left, right) == context.sides:
        return None
    return (Prediction(equations=(left - right,)),)


def bug_lin_transpose_sign(context: BugContext, params: Mapping[str, Any]) -> tuple[Prediction, ...] | None:
    """Move one term to the other side keeping its sign; one alternative per term (params["term"] picks one)."""
    if context.sides is None:
        return None
    left, right = context.sides
    alternatives: list[Prediction] = []
    for side, terms in enumerate((Add.make_args(left), Add.make_args(right))):
        for term in terms:
            if term == 0:
                continue
            moved = (left - term) - (right + term) if side == 0 else (left + term) - (right - term)
            alternatives.append(Prediction(equations=(expand(moved),)))
    if "term" in params:
        index = int(params["term"])
        return (alternatives[index],) if 0 <= index < len(alternatives) else None
    return tuple(alternatives) or None


def ap_first_and_difference(context: BugContext) -> tuple[Expr, Expr] | None:
    """The AP's verified first term and common difference (from the question)."""
    if context.ap_first is None or context.ap_difference is None:
        return None
    return context.ap_first, context.ap_difference


def bug_ap_nth_a_plus_nd(context: BugContext, params: Mapping[str, Any]) -> tuple[Prediction, ...] | None:
    """General term a + nd: n gaps instead of n − 1."""
    ap = ap_first_and_difference(context)
    return None if ap is None else (Prediction(values={"term": ap[0] + N * ap[1]}),)


def bug_ap_d_reversed(context: BugContext, params: Mapping[str, Any]) -> tuple[Prediction, ...] | None:
    """Common difference with the wrong sign, and the general term that follows from it."""
    ap = ap_first_and_difference(context)
    if ap is None:
        return None
    first, difference = ap
    return (Prediction(values={"d": -difference, "term": first + (N - 1) * (-difference)}),)


def bug_ap_setup_d_as_a(context: BugContext, params: Mapping[str, Any]) -> tuple[Prediction, ...] | None:
    """First term and common difference swapped when mapping words to symbols."""
    ap = ap_first_and_difference(context)
    if ap is None:
        return None
    first, difference = ap
    return (Prediction(values={"a": difference, "d": first, "term": difference + (N - 1) * first}),)


def bug_ap_sum_for_term(context: BugContext, params: Mapping[str, Any]) -> tuple[Prediction, ...] | None:
    """The sum of n terms, n/2 (2a + (n − 1)d), given for the nth term."""
    ap = ap_first_and_difference(context)
    if ap is None:
        return None
    first, difference = ap
    return (Prediction(values={"term": N * (2 * first + (N - 1) * difference) / 2}),)


def bug_enc_wrong_quantity(context: BugContext, params: Mapping[str, Any]) -> tuple[Prediction, ...] | None:
    """An intermediate value (a, d or n) stated as the asked term; params["which"] picks one."""
    ap = ap_first_and_difference(context)
    if ap is None:
        return None
    named = {"a": ap[0], "d": ap[1], "n": Integer(context.ap_n)}
    wanted = params.get("which")
    return tuple(Prediction(values={"term": value}) for name, value in named.items() if wanted in (None, name))


def _faulty_primes(outcomes: Iterable[int], variant: str) -> frozenset[int]:
    """Outcomes counted as prime by a faulty rule: 1 in and 2 out, or every odd number."""
    if variant == "prime_as_odd":
        return frozenset(value for value in outcomes if value % 2 == 1)
    return frozenset(value for value in outcomes if value == 1 or (isprime(value) and value != 2))


def bug_prob_one_prime(context: BugContext, params: Mapping[str, Any]) -> tuple[Prediction, ...] | None:
    """The faulty prime event and its probability over the verified sample space."""
    if not context.sample_space:
        return None
    alternatives = []
    for variant in ("one_is_prime", "prime_as_odd"):
        event = _faulty_primes(context.sample_space, variant)
        probability = Rational(len(event), len(context.sample_space))
        alternatives.append((variant, Prediction(values={"event": FiniteSet(*sorted(event)), "P": probability})))
    return _pick(alternatives, params) or None


def _true_event(context: BugContext) -> frozenset[int] | None:
    """The question's event outcomes, by exact membership."""
    if not context.sample_space or context.event is None:
        return None
    return event_outcomes(context.sample_space, Event(context.event))


def bug_prob_complement(context: BugContext, params: Mapping[str, Any]) -> tuple[Prediction, ...] | None:
    """P(not E) as P(E) − 1 or as 1/P(E), when the question asks for a complement."""
    favourable = _true_event(context)
    if not context.complement_asked or favourable is None:
        return None
    probability = Rational(len(favourable), len(context.sample_space))
    alternatives = [("minus_one", Prediction(values={"P": probability - 1}))]
    if probability != 0:
        alternatives.append(("one_over", Prediction(values={"P": 1 / probability})))
    return _pick(alternatives, params) or None


def bug_prob_over_one(context: BugContext, params: Mapping[str, Any]) -> tuple[Prediction, ...] | None:
    """Wrong denominator: favourable over unfavourable (odds), or all outcomes over favourable (inverted)."""
    favourable = _true_event(context)
    if favourable is None:
        return None
    count, total = len(favourable), len(context.sample_space)
    alternatives = []
    if count != total:
        alternatives.append(("odds", Prediction(values={"P": Rational(count, total - count)})))
    if count != 0:
        alternatives.append(("inverted", Prediction(values={"P": Rational(total, count)})))
    return _pick(alternatives, params) or None


def bug_enc_domain(context: BugContext, params: Mapping[str, Any]) -> tuple[Prediction, ...] | None:
    """Every real root reported, including ones the stated positive constraint rules out."""
    if not context.positive_domain or context.sides is None or context.variable is None:
        return None
    roots = solveset(context.sides[0] - context.sides[1], context.variable, domain=S.Reals)
    if not isinstance(roots, FiniteSet):
        return None
    return (Prediction(roots=tuple(roots)),)


# Counterexample generators: (correct, faulty) for one small candidate, or None when the candidate is outside
# the valid domain or not clean (spec 8.4). They reuse the bug functions where the rule is the same.

CounterexampleFunction = Callable[[Mapping[str, Any]], tuple[Basic, Basic] | None]
_X = symbol("x")


def _quadratic_context(a: int, b: int, c: int) -> BugContext:
    """A context for ax² + bx + c = 0 with the coefficients named."""
    names = {"a": Integer(a), "b": Integer(b), "c": Integer(c)}
    return BugContext(
        QuestionKind.EQUATION.value, _X, (a * _X**2 + b * _X + c, Integer(0)), (Integer(a), Integer(b), Integer(c)), names
    )


def _clean_roots(a: int, b: int, c: int) -> FiniteSet | None:
    """The exact roots of ax² + bx + c = 0 when they are rational (clean Class 10 numbers)."""
    discriminant = b * b - 4 * a * c
    if a == 0 or discriminant < 0 or math.isqrt(discriminant) ** 2 != discriminant:
        return None
    root = math.isqrt(discriminant)
    return FiniteSet(Rational(-b + root, 2 * a), Rational(-b - root, 2 * a))


def _roots_of(predictions: tuple[Prediction, ...] | None) -> FiniteSet | None:
    """The roots of the first prediction as a set."""
    if not predictions or predictions[0].roots is None:
        return None
    return FiniteSet(*predictions[0].roots)


def _cx_quadratic_roots(bug: BugFunction) -> CounterexampleFunction:
    """A generator comparing correct roots with the roots a formula bug gives."""

    def generate(params: Mapping[str, Any]) -> tuple[Basic, Basic] | None:
        """Correct and faulty roots for one (a, b, c)."""
        a, b, c = int(params["a"]), int(params["b"]), int(params["c"])
        correct = _clean_roots(a, b, c)
        faulty = _roots_of(bug(_quadratic_context(a, b, c), {}))
        return None if correct is None or faulty is None else (correct, faulty)

    return generate


def cx_qe_divide_by_x(params: Mapping[str, Any]) -> tuple[Basic, Basic] | None:
    """k·p = k·q is true; is p = q after cancelling k? (0 × 5 = 0 × 7 does not give 5 = 7.)"""
    k, p, q = int(params["k"]), int(params["p"]), int(params["q"])
    if k * p != k * q:
        return None  # the starting statement must be true
    return S.true, (S.true if p == q else S.false)


def cx_qe_sqrt_one_root(params: Mapping[str, Any]) -> tuple[Basic, Basic] | None:
    """Both square roots of k against the positive one only."""
    k = int(params["k"])
    if k < 0 or math.isqrt(k) ** 2 != k:
        return None
    root = Integer(math.isqrt(k))
    return FiniteSet(root, -root), FiniteSet(root)


def cx_qe_disc_plus(params: Mapping[str, Any]) -> tuple[Basic, Basic] | None:
    """b² − 4ac against b² + 4ac."""
    a, b, c = int(params["a"]), int(params["b"]), int(params["c"])
    predictions = bug_qe_disc_plus(_quadratic_context(a, b, c), {})
    if a == 0 or not predictions:
        return None
    return Integer(b * b - 4 * a * c), predictions[0].values["D"]


def cx_qe_factor_sign(params: Mapping[str, Any]) -> tuple[Basic, Basic] | None:
    """Roots r1, r2 of (x − r1)(x − r2) = 0 against the sign-flipped pair."""
    r1, r2 = int(params["r1"]), int(params["r2"])
    faulty = _roots_of(bug_qe_factor_sign(_quadratic_context(1, -(r1 + r2), r1 * r2), {}))
    return None if faulty is None else (FiniteSet(Integer(r1), Integer(r2)), faulty)


def cx_poly_square_sum(params: Mapping[str, Any]) -> tuple[Basic, Basic] | None:
    """(p + q)² against p² + q² for small numbers."""
    p, q = int(params["p"]), int(params["q"])
    return Integer((p + q) ** 2), Integer(p * p + q * q)


def cx_lin_transpose_sign(params: Mapping[str, Any]) -> tuple[Basic, Basic] | None:
    """mx + k = r: x = (r − k)/m against moving k without changing its sign, x = (r + k)/m."""
    m, k, r = int(params["m"]), int(params["k"]), int(params["r"])
    if m == 0:
        return None
    return Rational(r - k, m), Rational(r + k, m)


def _cx_ap_term(bug: BugFunction) -> CounterexampleFunction:
    """A generator comparing a + (n − 1)d with the term a faulty AP rule gives at the same n."""

    def generate(params: Mapping[str, Any]) -> tuple[Basic, Basic] | None:
        """Correct and faulty nth term for one (a, d, n)."""
        a, d, n = int(params["a"]), int(params["d"]), int(params["n"])
        context = BugContext(QuestionKind.AP_NTH_TERM.value, ap_first=Integer(a), ap_difference=Integer(d), ap_n=n)
        predictions = bug(context, {"which": params["which"]} if "which" in params else {})
        if n < 1 or not predictions:
            return None
        return Integer(a + (n - 1) * d), predictions[0].values["term"].xreplace({N: n})

    return generate


def cx_ap_d_reversed(params: Mapping[str, Any]) -> tuple[Basic, Basic] | None:
    """The next term after t1, t2: with d = t2 − t1 against d = t1 − t2."""
    t1, t2 = int(params["t1"]), int(params["t2"])
    return Integer(t2 + (t2 - t1)), Integer(t2 + (t1 - t2))


def cx_prob_one_prime(params: Mapping[str, Any]) -> tuple[Basic, Basic] | None:
    """P(prime) on the integers low..high against the faulty rule (1 to 10 agrees; 2 to 10 does not)."""
    low, high = int(params["low"]), int(params["high"])
    if not 1 <= low <= high:
        return None
    space = frozenset(range(low, high + 1))
    context = BugContext(QuestionKind.PROBABILITY.value, sample_space=space, event=Event.PRIME.value)
    predictions = bug_prob_one_prime(context, {"variant": params.get("variant", "one_is_prime")})
    if not predictions:
        return None
    correct = Rational(len(event_outcomes(space, Event.PRIME)), len(space))
    return correct, predictions[0].values["P"]


def cx_prob_complement(params: Mapping[str, Any]) -> tuple[Basic, Basic] | None:
    """1 − P(E) against P(E) − 1 or 1/P(E)."""
    favourable, total = int(params["fav"]), int(params["total"])
    if not 0 <= favourable <= total or total == 0:
        return None
    probability = Rational(favourable, total)
    if params.get("variant") == "one_over":
        return (None if favourable == 0 else (1 - probability, 1 / probability))
    return 1 - probability, probability - 1


def cx_prob_over_one(params: Mapping[str, Any]) -> tuple[Basic, Basic] | None:
    """favourable/total against favourable/unfavourable (odds) or total/favourable (inverted)."""
    favourable, total = int(params["fav"]), int(params["total"])
    if not 0 <= favourable <= total or total == 0:
        return None
    if params.get("variant") == "inverted":
        return None if favourable == 0 else (Rational(favourable, total), Rational(total, favourable))
    return None if favourable == total else (Rational(favourable, total), Rational(favourable, total - favourable))


def cx_enc_domain(params: Mapping[str, Any]) -> tuple[Basic, Basic] | None:
    """Only the positive roots against every root."""
    roots = [Integer(value) for value in params["roots"]]
    allowed = [root for root in roots if root > 0]
    return (None if not allowed else (FiniteSet(*allowed), FiniteSet(*roots)))


# The approved registries: function ID -> handwritten function. Only these ever run.
_BUGS: dict[str, BugFunction] = {
    "QE_MINUS_B": bug_qe_minus_b,
    "QE_DIVIDE_BY_X": bug_qe_divide_by_x,
    "QE_SQRT_ONE_ROOT": bug_qe_sqrt_one_root,
    "QE_DISC_PLUS": bug_qe_disc_plus,
    "QE_DENOM_PARTIAL": bug_qe_denom_partial,
    "QE_FACTOR_SIGN": bug_qe_factor_sign,
    "POLY_SQUARE_SUM": bug_poly_square_sum,
    "LIN_TRANSPOSE_SIGN": bug_lin_transpose_sign,
    "AP_NTH_A_PLUS_ND": bug_ap_nth_a_plus_nd,
    "AP_D_REVERSED": bug_ap_d_reversed,
    "AP_SETUP_D_AS_A": bug_ap_setup_d_as_a,
    "AP_SUM_FOR_TERM": bug_ap_sum_for_term,
    "PROB_ONE_PRIME": bug_prob_one_prime,
    "PROB_COMPLEMENT": bug_prob_complement,
    "PROB_OVER_ONE": bug_prob_over_one,
    "ENC_WRONG_QUANTITY": bug_enc_wrong_quantity,
    "ENC_DOMAIN": bug_enc_domain,
}
_COUNTEREXAMPLES: dict[str, CounterexampleFunction] = {
    "QE_MINUS_B": _cx_quadratic_roots(bug_qe_minus_b),
    "QE_DIVIDE_BY_X": cx_qe_divide_by_x,
    "QE_SQRT_ONE_ROOT": cx_qe_sqrt_one_root,
    "QE_DISC_PLUS": cx_qe_disc_plus,
    "QE_DENOM_PARTIAL": _cx_quadratic_roots(bug_qe_denom_partial),
    "QE_FACTOR_SIGN": cx_qe_factor_sign,
    "POLY_SQUARE_SUM": cx_poly_square_sum,
    "LIN_TRANSPOSE_SIGN": cx_lin_transpose_sign,
    "AP_NTH_A_PLUS_ND": _cx_ap_term(bug_ap_nth_a_plus_nd),
    "AP_D_REVERSED": cx_ap_d_reversed,
    "AP_SETUP_D_AS_A": _cx_ap_term(bug_ap_setup_d_as_a),
    "AP_SUM_FOR_TERM": _cx_ap_term(bug_ap_sum_for_term),
    "PROB_ONE_PRIME": cx_prob_one_prime,
    "PROB_COMPLEMENT": cx_prob_complement,
    "PROB_OVER_ONE": cx_prob_over_one,
    "ENC_WRONG_QUANTITY": _cx_ap_term(bug_enc_wrong_quantity),
    "ENC_DOMAIN": cx_enc_domain,
}
APPROVED_FUNCTION_IDS = frozenset(_BUGS)
APPROVED_COUNTEREXAMPLE_IDS = frozenset(_COUNTEREXAMPLES)


def _op_bug(function_id: str, context: BugContext, params: Mapping[str, Any]) -> tuple[Prediction, ...] | None:
    """Worker operation: run one approved bug function (an unknown ID fails in the worker too)."""
    return _BUGS[function_id](context, params)


def _op_counterexample(function_id: str, params: Mapping[str, Any]) -> tuple[Basic, Basic] | None:
    """Worker operation: run one approved counterexample generator."""
    return _COUNTEREXAMPLES[function_id](params)


# Its own bounded worker (worker.py's shared one only runs the verifier's three operations).
_BUG_WORKER = worker.BoundedWorker({"bug": _op_bug, "counterexample": _op_counterexample})


def run_bug(function_id: str, context: BugContext, params: Mapping[str, Any] | None = None) -> tuple[Prediction, ...] | None:
    """Run an approved executable rule in the bounded worker; raises UnapprovedFunction or worker.Undecided."""
    if function_id not in _BUGS:
        raise UnapprovedFunction("not an approved bug function")
    result = _BUG_WORKER.run("bug", function_id, context, dict(params or {}))
    return result if isinstance(result, tuple) else None


def find_counterexample(entry: LibraryEntry, params: Mapping[str, Any] | None = None) -> Counterexample | None:
    """The first candidate (valid domain, small numbers) where the faulty rule disagrees with correct maths.

    Candidates where the rule accidentally agrees, or that are undefined, are skipped and reported.
    """
    function_id = entry.counterexample.function
    if function_id not in _COUNTEREXAMPLES:
        raise UnapprovedFunction("not an approved counterexample generator")
    rejected: list[tuple[str, str]] = []
    for candidate in entry.counterexample.candidates:
        merged = {**candidate, **(params or {})}
        shown = json.dumps(merged, sort_keys=True)
        try:
            outcome = _BUG_WORKER.run("counterexample", function_id, merged)
        except worker.Undecided:
            rejected.append((shown, "could not be computed in time"))
            continue
        if not isinstance(outcome, tuple):
            rejected.append((shown, "outside the valid domain or not clean numbers"))
            continue
        correct, faulty = outcome
        if correct == faulty:
            rejected.append((shown, "the faulty rule agrees with correct maths here"))
            continue
        return Counterexample(entry.id, merged, sstr(correct), sstr(faulty), tuple(rejected))
    return None
