"""Tests for the verifier: every eval label in oracle mode, plus the M1 exit-gate cases.

Pipeline part: maths tests. Talks to app.verify, app.reference and app.worker (SymPy work runs in the
bounded worker process), app.parser for building values, and the text-only labels in
eval/cases/*/label.yaml. No model calls.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml
from sympy import FiniteSet, Integer, Mul, Rational, sqrt

from app import worker
from app.parser import symbol
from app.reference import (
    Event,
    Relation,
    ap_nth_term,
    build_reference,
    check_ap_term,
    check_number,
    check_outcome_set,
    event_outcomes,
    probability,
)
from app.verify import (
    AttemptResult,
    CheckKind,
    GlobalStatus,
    LineStatus,
    LocalStatus,
    Provenance,
    StudentLine,
    identity_relation,
    verify_attempt,
)
from app.worker import SAMPLE_POINTS, BoundedWorker, Undecided

CASES = Path(__file__).resolve().parents[2] / "eval" / "cases"
LABELS = sorted(CASES.glob("*/label.yaml"))
x = symbol("x")


def attempt(question: str, *texts: str) -> AttemptResult:
    """Verify active lines L1, L2, ... where each line follows the one before."""
    return verify_attempt(question, [StudentLine(f"L{number}", text) for number, text in enumerate(texts, start=1)])


def plain(value: object) -> object:
    """Tuples as lists, so results compare with values read from YAML."""
    return list(value) if isinstance(value, tuple) else value


def test_m1_labels_are_present() -> None:
    """D01 to D09 (M1), plus D10 (AP) and D13 (probability), have labels."""
    names = {path.parent.name for path in LABELS}
    assert {f"D{number:02d}" for number in (*range(1, 11), 13)} <= names


@pytest.mark.parametrize("path", LABELS, ids=lambda path: path.parent.name)
def test_label_in_oracle_mode(path: Path) -> None:
    """The verifier reproduces each label's expected facts from its confirmed lines."""
    label = yaml.safe_load(path.read_text(encoding="utf-8"))
    lines = [
        StudentLine(line["id"], line["text"], LineStatus(line["status"]), tuple(line.get("depends_on", ())))
        for line in label["lines"]
    ]
    result = verify_attempt(label["question"], lines)
    expected = label["expected"]
    first_break = expected["first_break"]
    if first_break is None:
        assert result.first_break is None
    else:
        assert result.first_break == first_break["edge"]
        assert result.line(first_break["edge"].split("->")[-1]).relation == first_break["relation"]
    assert result.independent_breaks == tuple(expected.get("independent_breaks", ()))
    assert result.last_safe.line_id == expected["last_safe_checkpoint"]
    assert result.carried_forward == tuple(expected["carried_forward"])
    assert result.final.status == expected["final_status"]
    for line_id, facts in expected.get("lines", {}).items():
        line = result.line(line_id)
        for key, value in facts.items():
            if key == "checks":
                found = {(check.kind.value, check.relation.value) for check in line.checks}
                assert {(item["kind"], item["relation"]) for item in value} <= found, line_id
            else:
                assert plain(getattr(line, key)) == value, (line_id, key)


def test_lost_root_is_a_break_with_its_condition() -> None:
    """Dividing x² = 6x by x loses x = 0: LOST, a first break, and the missing condition x != 0."""
    result = attempt("Solve x² = 6x.", "x² = 6x", "x = 6")
    line = result.line("L2")
    assert (line.relation, line.local_status, line.global_status) == (
        Relation.LOST,
        LocalStatus.INVALID,
        GlobalStatus.FIRST_BREAK,
    )
    assert (line.lost, line.conditions) == (("0",), ("x != 0",))
    assert result.final.status == Relation.INCOMPLETE


def test_gained_candidate_is_a_valid_conditional_step() -> None:
    """Multiplying by x gains the candidate 0: VALID_CONDITIONAL with a check to do, not an error."""
    result = attempt("Solve x − 3 = 0.", "x − 3 = 0", "x(x − 3) = 0")
    line = result.line("L2")
    assert (line.relation, line.local_status, line.global_status) == (
        Relation.GAINED,
        LocalStatus.VALID_CONDITIONAL,
        GlobalStatus.SAFE,
    )
    assert (line.gained, line.conditions) == (("0",), ("check x = 0",))
    assert Relation.NEEDS_CHECK in {check.relation for check in line.checks}
    assert result.first_break is None


SQUARING = ("√(x + 6) = x", "x + 6 = x²", "x² − x − 6 = 0", "(x − 3)(x + 2) = 0", "x = 3 or x = −2")


def test_squaring_candidate_checked_and_filtered() -> None:
    """Squaring gains −2; dropping it later is the check the conditional step asked for, so nothing breaks."""
    result = attempt("Solve √(x + 6) = x.", *SQUARING, "x = 3")
    assert result.line("L2").local_status == LocalStatus.VALID_CONDITIONAL
    assert result.line("L2").gained == ("-2",)
    assert (result.line("L6").local_status, result.line("L6").lost) == (LocalStatus.VALID, ("-2",))
    assert result.first_break is None
    assert (result.final.status, result.final.open_obligations) == (Relation.CORRECT, ())


def test_squaring_candidate_never_checked() -> None:
    """Keeping the unchecked candidate gives EXTRA, listing the root that fails and the open obligation."""
    result = attempt("Solve √(x + 6) = x.", *SQUARING)
    assert result.first_break is None
    assert result.final.status == Relation.EXTRA
    assert (result.final.failing, result.final.open_obligations) == (("-2",), ("-2",))


def test_exact_arithmetic() -> None:
    """Numbers are compared exactly: 0.1 + 0.2 = 0.3 holds; 49 − 24 = 26 inside a D chain does not."""
    result = attempt("Solve 2x² − 7x + 3 = 0.", "0.1 + 0.2 = 0.3", "a = 2, b = −7, c = 3", "D = b² − 4ac = 49 − 24 = 26")
    sum_line = result.line("L1")
    assert (sum_line.kind, sum_line.relation, sum_line.provenance) == (
        CheckKind.ARITHMETIC,
        Relation.VALUE_OK,
        Provenance.EXACT_ARITHMETIC,
    )
    wrong = result.line("L3")
    assert (wrong.relation, wrong.local_status) == (Relation.VALUE_WRONG, LocalStatus.INVALID)


def test_identity_is_decided_exactly() -> None:
    """(x + 3)² = x² + 6x + 9 is proved symbolically; (x + 3)² = x² + 9 is disproved symbolically."""
    square = (x + 3) ** 2
    assert identity_relation(square, x**2 + 6 * x + 9) == (Relation.VERIFIED_EQUAL, Provenance.SYMBOLIC)
    assert identity_relation(square, x**2 + 9) == (Relation.VERIFIED_DIFFERENT, Provenance.SYMBOLIC)


def test_sampling_never_establishes_equality() -> None:
    """Zero at every sample point is still UNKNOWN; one nonzero sample is enough to show a difference."""
    vanishing = Mul(*(x - point for point in SAMPLE_POINTS)) * sqrt(x)
    assert identity_relation(vanishing, Integer(0))[0] == Relation.UNKNOWN
    assert identity_relation(sqrt(x**2), x) == (Relation.VERIFIED_DIFFERENT, Provenance.NUMERIC_COUNTEREXAMPLE)


def test_ghost_step_is_accepted() -> None:
    """A verified mental leap (3(x − 2) = 12 straight to x = 6) is SAFE, not a gap or an error."""
    result = attempt("Solve 3(x − 2) = 12.", "3(x − 2) = 12", "x = 6")
    line = result.line("L2")
    assert (line.relation, line.global_status) == (Relation.EQUIVALENT, GlobalStatus.SAFE)
    assert result.final.status == Relation.CORRECT


def test_alternative_method_is_accepted() -> None:
    """Completing the square reaches the reference roots by another route without a false alarm."""
    result = attempt(
        "Solve x² − 6x + 5 = 0.",
        "x² − 6x + 5 = 0",
        "x² − 6x = −5",
        "x² − 6x + 9 = 4",
        "(x − 3)² = 4",
        "x − 3 = ±2",
        "x = 5 or x = 1",
    )
    assert result.first_break is None
    assert all(line.global_status == GlobalStatus.SAFE for line in result.lines)
    assert result.final.status == Relation.CORRECT


MALICIOUS_LINES = (
    "__import__('os').system('ls')",
    "x.__class__.__bases__",
    "9**9**9",
    "x" * 10_000,
    "(" * 40 + "x" + ")" * 40,
)


def test_malicious_lines_are_unverified_and_skipped() -> None:
    """Hostile lines are never run: each is UNVERIFIED and the next real step is checked across them."""
    result = attempt("Solve x² = 9.", "x² = 9", *MALICIOUS_LINES, "x = 3 or x = −3")
    for number in range(2, len(MALICIOUS_LINES) + 2):
        line = result.line(f"L{number}")
        assert (line.relation, line.global_status) == (Relation.UNVERIFIED, GlobalStatus.UNVERIFIED)
    last = result.line(f"L{len(MALICIOUS_LINES) + 2}")
    assert (last.edge_id, last.global_status) == (f"L1->{last.line_id}", GlobalStatus.SAFE)
    assert result.final.status == Relation.CORRECT


def test_worker_timeout_is_undecided_and_restarts() -> None:
    """An operation that runs too long is killed (Undecided), and the next call gets a fresh worker."""
    worker = BoundedWorker({"sleep": time.sleep}, timeout_seconds=0.5)
    try:
        with pytest.raises(Undecided):
            worker.run("sleep", 5)
        assert worker.run("sleep", 0) is None
        assert worker.starts == 2
    finally:
        worker.close()


def worker_timeout_in_fresh_process(value: str | None) -> str:
    """Import worker.py in a new interpreter with WORKER_TIMEOUT_SECONDS set to value (None: unset); return its limit."""
    env = {name: text for name, text in os.environ.items() if name != worker.WORKER_TIMEOUT_ENV}
    if value is not None:
        env[worker.WORKER_TIMEOUT_ENV] = value
    code = "from app import worker; print(worker.OPERATION_TIMEOUT_SECONDS, worker._WORKER._timeout)"
    backend = Path(__file__).resolve().parents[1]
    result = subprocess.run([sys.executable, "-c", code], cwd=backend, env=env, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def test_worker_time_limit_comes_from_the_environment() -> None:
    """Unset: the spec's 2 s. WORKER_TIMEOUT_SECONDS raises it for the shared worker. Read at import, so fresh processes."""
    assert worker.DEFAULT_OPERATION_TIMEOUT_SECONDS == 2.0
    assert worker_timeout_in_fresh_process(None) == "2.0 2.0"
    assert worker_timeout_in_fresh_process("5") == "5.0 5.0"


def test_undecided_maths_is_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the worker cannot decide, steps and the final answer are UNKNOWN, never a guess."""

    def always_undecided(name: str, *args: object) -> object:
        """Behave as if every worker operation timed out."""
        raise Undecided("timed out")

    monkeypatch.setattr(worker, "compute", always_undecided)
    result = attempt("Solve x² = 9.", "x² = 9", "x = 3")
    for line in result.lines:
        assert (line.relation, line.local_status, line.global_status) == (
            Relation.UNKNOWN,
            LocalStatus.UNKNOWN,
            GlobalStatus.UNVERIFIED,
        )
    assert result.first_break is None
    assert result.final.status == Relation.UNKNOWN


def test_reference_solves_the_question_alone() -> None:
    """The reference reads only the question; word problems that need a model are UNSUPPORTED."""
    equation = build_reference("Solve x² = 6x.")
    assert (equation.status, equation.solutions) == (Relation.VERIFIED, FiniteSet(0, 6))
    assert build_reference("Find the 10th term of the AP 3, 7, 11, …").value == 39
    die = build_reference("A die is thrown once. Find the probability of getting a prime number.")
    assert (die.value, die.favourable) == (Rational(1, 2), frozenset({2, 3, 5}))
    word = build_reference(
        "A train travels 360 km at a uniform speed. If the speed had been 5 km/h more, "
        "it would have taken 1 hour less. Find the speed of the train."
    )
    assert word.status == Relation.UNSUPPORTED


def test_typed_calculators() -> None:
    """AP and probability checks return VERIFIED, INVALID or UNKNOWN by exact calculation and membership."""
    assert ap_nth_term(Integer(3), Integer(4), 10) == 39
    assert check_ap_term(Integer(39), Integer(3), Integer(4), 10) == Relation.VERIFIED
    assert check_ap_term(Integer(43), Integer(3), Integer(4), 10) == Relation.INVALID
    assert check_ap_term(x, Integer(3), Integer(4), 10) == Relation.UNKNOWN
    die = frozenset(range(1, 7))
    primes = event_outcomes(die, Event.PRIME)
    assert primes == {2, 3, 5}
    assert check_outcome_set(FiniteSet(2, 3, 5), primes) == Relation.VERIFIED
    assert check_outcome_set(FiniteSet(1, 3, 5), primes) == Relation.INVALID
    assert check_outcome_set(Rational(1, 2), primes) == Relation.UNKNOWN
    assert check_number(Rational(3, 6), probability(primes, die)) == Relation.VERIFIED


def test_a_main_line_copying_a_wrong_margin_sum_inherits_its_error() -> None:
    """M7 fix-ups: a main line that explicitly depends on a margin note and copies its wrong sum is checked against
    that sum, so the margin holds the only break and the main lines are carried forward. Without the explicit link
    nothing is inferred: the main line is then checked as written."""
    question = "Solve 3x + 4 = x + 10."
    lines = [
        StudentLine("L1", "3x + 4 = x + 10"),
        StudentLine("L2", "3x − x = 10 − 4"),
        StudentLine("M1", "10 − 4 = 5", LineStatus.MARGIN, ("L2",)),
        StudentLine("L3", "2x = 5", LineStatus.ACTIVE, ("L2", "M1")),
        StudentLine("L4", "x = 5/2"),
    ]
    result = verify_attempt(question, lines)
    assert result.first_break == "L2->M1" and result.independent_breaks == ()
    assert result.carried_forward == ("L3", "L4") and result.last_safe.line_id == "L2"
    assert result.final.status is Relation.WRONG
    unlinked = verify_attempt(question, [*lines[:3], StudentLine("L3", "2x = 5"), lines[4]])
    assert unlinked.line("L3").global_status is GlobalStatus.INDEPENDENT_BREAK


def test_a_final_line_with_the_unknown_on_the_right_is_not_an_answer() -> None:
    """Pre-freeze fix (owner review): after x² = 6x, "x = √(6x)" holds (same solution set) but is not an answer: the
    final check is unknown and marked unfinished. "x = √6x" reads as √6 · x and loses 6: a first break. Only explicit
    values matching the reference are a correct final answer."""
    question = "Solve x² = 6x."
    unfinished = attempt(question, "x² = 6x", "x = √(6x)")
    line = unfinished.line("L2")
    assert (line.local_status, line.global_status, line.relation) == (LocalStatus.VALID, GlobalStatus.SAFE, Relation.EQUIVALENT)
    assert unfinished.first_break is None
    assert (unfinished.final.status, unfinished.final.unfinished, unfinished.final.candidates) == (Relation.UNKNOWN, True, ())
    for text in ("x = √6x", "x = √6 · x"):
        broken = attempt(question, "x² = 6x", text)
        assert (broken.line("L2").local_status, broken.line("L2").lost) == (LocalStatus.INVALID, ("6",))
        assert broken.first_break == "L1->L2" and broken.final.status is not Relation.CORRECT
    solved = attempt(question, "x² = 6x", "x = √(6x)", "x² − 6x = 0", "x(x − 6) = 0", "x = 0 or x = 6")
    assert (solved.first_break, solved.final.status, solved.final.unfinished) == (None, Relation.CORRECT, False)
    assert solved.final.candidates == ("0", "6")
