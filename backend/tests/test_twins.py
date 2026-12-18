"""Tests for twins.py: worked, faded, diagnostic and practice twins, and checking a student's twin work.

Pipeline part: tutoring (tests). Talks to twins.py, which runs the real library rules (bugs.py), the reference and
the verifier in the bounded worker. No model calls. Restricted libraries (one entry with narrowed twin parameters)
pin a twin down so its checks can be written out by hand. Also checks the tutoring wording in data/templates.yaml
for every library entry that can apply (through tutor.load_move_templates), and the stateless next-day practice
route in main.py.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient
from sympy import FiniteSet, Integer, Rational

from app import main, tutor, twins
from app.bugs import find_counterexample
from app.diagnosis import Library, load_library
from app.twins import Twin, TwinError, TwinKind, TwinStatus, build_twin, check_twin, twin_view

EQUATION_Q = "Solve 2x² − 7x + 3 = 0 using the quadratic formula."  # b < 0, roots 3 and 1/2
AP_Q = "Find the 10th term of the AP 3, 7, 11, …"  # 39
DIE_Q = "A die is thrown once. Find the probability of getting a prime number."  # 1/2
LOST_ROOT_Q = "Solve x² = 6x."  # scenarios A and B
SAMPLE_QUESTIONS = {"equation": EQUATION_Q, "ap_nth_term": AP_Q, "probability": DIE_Q}

# The 15 entries whose templates have a generator; PROB_COMPLEMENT and ENC_DOMAIN need a reading the reference does
# not have (complements, word problems). AP_SETUP_D_AS_A uses a listed-terms AP; PROB_OVER_ONE the integer-range form.
WITH_TWINS = {
    "QE_MINUS_B", "QE_DIVIDE_BY_X", "QE_SQRT_ONE_ROOT", "QE_DISC_PLUS", "QE_DENOM_PARTIAL", "QE_FACTOR_SIGN",
    "POLY_SQUARE_SUM", "LIN_TRANSPOSE_SIGN", "AP_NTH_A_PLUS_ND", "AP_D_REVERSED", "AP_SETUP_D_AS_A", "AP_SUM_FOR_TERM",
    "PROB_ONE_PRIME", "PROB_OVER_ONE", "ENC_WRONG_QUANTITY",
}  # fmt: skip
EVEN_DIE_Q = "A die is thrown once. Find the probability of getting an even number."  # 1/2


def only(bug_id: str, twin: dict[str, Any]) -> Library:
    """A library with one entry whose twin template parameters are narrowed (rules and hypotheses unchanged)."""
    entry = next(entry for entry in load_library().entries if entry.id == bug_id)
    return Library(entries=(entry.model_copy(update={"twin": twin}),))


def lost_root_twin(kind: str = "diagnostic") -> Twin:
    """The spec's twin for the lost zero root: y² = −5y (roots 0 and −5)."""
    library = only("QE_DIVIDE_BY_X", {"template": "monic_no_constant", "params": {"variables": ["y"], "k": [-5, -5]}})
    twin = build_twin("QE_DIVIDE_BY_X", LOST_ROOT_Q, kind, 0, library=library)
    assert twin is not None
    return twin


# Choosing twins: B != C, rejections, determinism.


def test_every_library_twin_separates_the_faulty_rule_from_correct_maths() -> None:
    """For every entry with a twin, each faulty alternative's answer B is defined and differs from C."""
    built = {}
    for entry in load_library().entries:
        twin = build_twin(entry.id, SAMPLE_QUESTIONS[entry.topic], "diagnostic", 0)
        if twin is None:
            continue
        built[entry.id] = twin
        assert twin.diagnostic and twin.kind is TwinKind.DIAGNOSTIC and twin.bug_id == entry.id
        assert twin.faulty_answers, entry.id
        assert twin.answer not in twin.faulty_answers, entry.id
        assert twin.question_text not in SAMPLE_QUESTIONS.values()
    assert set(built) == WITH_TWINS


def test_worked_twin_steps_verify_for_every_template() -> None:
    """Every worked twin's steps check out from the question to the correct answer before it is shown."""
    for bug_id in sorted(WITH_TWINS):
        topic = next(entry.topic for entry in load_library().entries if entry.id == bug_id)
        twin = build_twin(bug_id, SAMPLE_QUESTIONS[topic], "worked", 0)
        assert twin is not None, bug_id
        assert twin.steps and not any(step.blank for step in twin.steps)
        assert check_twin(twin, [step.text for step in twin.steps]).status is TwinStatus.CORRECT, bug_id


def test_wrong_numerator_sign_twin_flips_the_sign_of_b() -> None:
    """Spec 11.1: for the wrong quadratic numerator sign, the twin's b has the opposite sign to the original's."""
    for question, expected in ((EQUATION_Q, 1), ("Solve 2x² + 7x + 3 = 0 using the quadratic formula.", -1)):
        for seed in range(3):
            twin = build_twin("QE_MINUS_B", question, "diagnostic", seed)
            assert twin is not None
            original = twins._read_original(twin.question_text)
            assert original is not None and original.b_sign == expected


def test_lost_zero_root_twin_is_y_squared_equals_minus_five_y() -> None:
    """Spec 11.1 example: y² = −5y; correct {0, −5}, cancelling y gives {−5}."""
    twin = lost_root_twin()
    assert twin.question_text == "Solve y² = −5y."
    assert twin.answer == FiniteSet(0, -5)
    assert twin.faulty_answers == (FiniteSet(-5),)
    assert twin.diagnostic


def test_prime_range_rejects_ranges_where_a_faulty_rule_agrees() -> None:
    """2–10 is rejected (prime-as-odd also gives 4/9), as are 2–11 to 2–14; 2–15 separates both explanations."""
    library = only("PROB_ONE_PRIME", {"template": "integer_range_prime", "params": {"low": [2, 2], "high": [10, 15]}})
    reasons = set()
    for seed in range(10):
        twin = build_twin("PROB_ONE_PRIME", DIE_Q, "diagnostic", seed, library=library)
        assert twin is not None
        assert twin.question_text.startswith("A number is chosen at random from the integers 2 to 15.")
        assert twin.answer == Rational(3, 7)
        assert set(twin.faulty_answers) == {Rational(5, 14), Rational(1, 2)}  # 1 prime and 2 not; prime as odd
        reasons.update(reason for _, reason in twin.rejected)
    assert "the faulty rule agrees with correct maths here" in reasons
    assert reasons <= {"the faulty rule agrees with correct maths here", "same answer as the original question"}  # 2–11, 2–13: 1/2
    narrow = only("PROB_ONE_PRIME", {"template": "integer_range_prime", "params": {"low": [2, 2], "high": [10, 14]}})
    assert build_twin("PROB_ONE_PRIME", DIE_Q, "diagnostic", 0, library=narrow) is None
    one_to_ten = only("PROB_ONE_PRIME", {"template": "integer_range_prime", "params": {"low": [1, 1], "high": [10, 10]}})
    assert build_twin("PROB_ONE_PRIME", DIE_Q, "diagnostic", 0, library=one_to_ten) is None  # both give 4/10


def test_collisions_with_the_original_are_rejected() -> None:
    """The identical original question and any twin with the original's answer are never chosen."""
    def ap_library(a: list[int], d: list[int], n: list[int]) -> Library:
        """AP_NTH_A_PLUS_ND with narrowed AP parameters."""
        return only("AP_NTH_A_PLUS_ND", {"template": "ap_nth_term", "params": {"a": a, "d": d, "n": n}})

    identical = ap_library([3, 3], [4, 4], [10, 10])  # 3, 7, 11, … 10th term: the original itself
    same_answer = ap_library([4, 4], [5, 5], [8, 8])  # 4, 9, 14, … 8th term = 39, the original's answer
    assert build_twin("AP_NTH_A_PLUS_ND", AP_Q, "diagnostic", 0, library=identical) is None
    assert build_twin("AP_NTH_A_PLUS_ND", AP_Q, "diagnostic", 0, library=same_answer) is None
    # One colliding candidate and one valid one each; over ten seeds the colliding one comes first at least once.
    for library, valid, reason in (
        (ap_library([3, 3], [4, 4], [10, 11]), Integer(43), "identical to the original question"),
        (ap_library([3, 3], [6, 6], [7, 8]), Integer(45), "same answer as the original question"),  # 3 + 6×6 = 39
    ):
        reasons = set()
        for seed in range(10):
            twin = build_twin("AP_NTH_A_PLUS_ND", AP_Q, "diagnostic", seed, library=library)
            assert twin is not None and twin.answer == valid
            reasons.update(found for _, found in twin.rejected)
        assert reasons == {reason}


def test_the_same_seed_gives_the_same_twin() -> None:
    """The seeded tie-break is deterministic (replay); different seeds can choose different twins."""
    for bug_id, question in (("QE_DIVIDE_BY_X", LOST_ROOT_Q), ("AP_D_REVERSED", AP_Q), ("PROB_ONE_PRIME", DIE_Q)):
        assert build_twin(bug_id, question, "diagnostic", 7) == build_twin(bug_id, question, "diagnostic", 7)
    texts = {build_twin("QE_DIVIDE_BY_X", LOST_ROOT_Q, "diagnostic", seed).question_text for seed in range(5)}  # type: ignore[union-attr]
    assert len(texts) > 1


def test_worked_faded_and_diagnostic_twins_are_distinct() -> None:
    """With earlier twins avoided, no later twin shares a question or an answer (no prior reveal counts)."""
    worked = build_twin("QE_DIVIDE_BY_X", LOST_ROOT_Q, "worked", 1)
    assert worked is not None
    faded = build_twin("QE_DIVIDE_BY_X", LOST_ROOT_Q, "faded", 1, avoid=[worked])
    assert faded is not None
    diagnostic = build_twin("QE_DIVIDE_BY_X", LOST_ROOT_Q, "diagnostic", 1, avoid=[worked, faded])
    assert diagnostic is not None
    chosen = (worked, faded, diagnostic)
    assert [twin.kind for twin in chosen] == [TwinKind.WORKED, TwinKind.FADED, TwinKind.DIAGNOSTIC]
    assert len({twin.question_text for twin in chosen}) == 3 and len({twin.answer for twin in chosen}) == 3
    assert not faded.steps[0].blank and all(step.blank for step in faded.steps[1:])
    assert len(faded.blank_answers) == len(faded.steps) - 1
    library = only("QE_DIVIDE_BY_X", {"template": "monic_no_constant", "params": {"variables": ["y"], "k": [-5, -5]}})
    first = build_twin("QE_DIVIDE_BY_X", LOST_ROOT_Q, "worked", 0, library=library)
    assert first is not None
    assert build_twin("QE_DIVIDE_BY_X", LOST_ROOT_Q, "diagnostic", 0, avoid=[first], library=library) is None


def test_unknown_bug_gets_a_non_diagnostic_practice_task() -> None:
    """No bug, or one outside the library: a verified task of the question's shape, never claimed to discriminate."""
    for bug_id in (None, "NOT_IN_THE_LIBRARY"):
        twin = build_twin(bug_id, LOST_ROOT_Q, "diagnostic", 0)
        assert twin is not None
        assert twin.kind is TwinKind.PRACTICE and not twin.diagnostic and twin.bug_id is None
        assert twin.faulty_answers == ()
        assert twin.answer != FiniteSet(0, 6)
    practice = build_twin(None, DIE_Q, "practice", 0)
    assert practice is not None and not practice.diagnostic
    assert practice.question_text.endswith("Find the probability that it is a prime number.")


def test_no_twin_outside_what_can_be_verified() -> None:
    """Templates without a reading, a topic mismatch and an unsupported question give None, never a guess."""
    assert build_twin("PROB_COMPLEMENT", DIE_Q, "diagnostic", 0) is None
    assert build_twin("ENC_DOMAIN", EQUATION_Q, "diagnostic", 0) is None
    assert build_twin("QE_DIVIDE_BY_X", AP_Q, "diagnostic", 0) is None
    assert build_twin("QE_DIVIDE_BY_X", "A train covers 360 km at a uniform speed. Find its speed.", "worked", 0) is None


def _k(question: str) -> int:
    """k in a twin "Solve v² = kv." (the lost-zero-root template)."""
    found = re.fullmatch(r"Solve (\w)² = (−?\d*)(\w)\.", question)
    assert found is not None, question
    coefficient = found.group(2)
    return -int(coefficient[1:] or 1) if coefficient.startswith("−") else int(coefficient or 1)


def test_difficulty_puts_heavier_or_lighter_arithmetic_first() -> None:
    """x² = 6x has load 6: harder twins use |k| > 6, accessible ones |k| ≤ 6, comparable ones 3 ≤ |k| ≤ 12."""
    for seed in range(4):
        harder = build_twin("QE_DIVIDE_BY_X", LOST_ROOT_Q, "diagnostic", seed, difficulty="harder")
        accessible = build_twin("QE_DIVIDE_BY_X", LOST_ROOT_Q, "diagnostic", seed, difficulty="accessible")
        comparable = build_twin("QE_DIVIDE_BY_X", LOST_ROOT_Q, "diagnostic", seed)  # the default
        assert harder is not None and accessible is not None and comparable is not None
        assert abs(_k(harder.question_text)) > 6
        assert abs(_k(accessible.question_text)) <= 6
        assert 3 <= abs(_k(comparable.question_text)) <= 12
    # Nothing of the wanted difficulty passes: the others are still tried. k = 6 is the original itself (load 6), so
    # the only accessible candidate is rejected and k = 7 is used.
    library = only("QE_DIVIDE_BY_X", {"template": "monic_no_constant", "params": {"variables": ["y"], "k": [6, 7]}})
    fallback = build_twin("QE_DIVIDE_BY_X", LOST_ROOT_Q, "diagnostic", 0, library=library, difficulty="accessible")
    assert fallback is not None and fallback.question_text == "Solve y² = 7y."


def test_listed_ap_and_integer_range_twins_for_the_setup_and_denominator_rules() -> None:
    """AP_SETUP_D_AS_A gets a listed-terms AP twin; PROB_OVER_ONE an integer-range twin with the question's own event."""
    ap = build_twin("AP_SETUP_D_AS_A", AP_Q, "diagnostic", 0)
    assert ap is not None and re.fullmatch(r"Find the \d+\w\w term of the AP .+, …", ap.question_text)
    assert ap.faulty_answers and ap.answer not in ap.faulty_answers
    for question, event in ((DIE_Q, "prime"), (EVEN_DIE_Q, "even")):
        twin = build_twin("PROB_OVER_ONE", question, "diagnostic", 0)
        assert twin is not None and twin.question_text.startswith("A number is chosen at random from the integers ")
        assert twin.question_text.endswith(f" {event} number.")
        assert twin.answer != Rational(1, 2) and len(twin.faulty_answers) == 2  # odds and inverted, both differ
        assert twin.answer not in twin.faulty_answers


def test_unknown_requirement_in_twin_data_is_refused() -> None:
    """A typo in a template's requirements is a data error, not a silently ignored filter."""
    library = only("QE_DIVIDE_BY_X", {"template": "monic_no_constant", "params": {"k": [-5, -5], "require": ["typo"]}})
    with pytest.raises(TwinError):
        build_twin("QE_DIVIDE_BY_X", LOST_ROOT_Q, "diagnostic", 0, library=library)


# What the student's browser receives.


def test_twin_view_has_no_private_fields() -> None:
    """The view holds no answers, faulty answers, blank answers, bug ID or rejections; repr hides them too."""
    faded = lost_root_twin("faded")
    view = twin_view(faded)
    assert set(view) == {"id", "kind", "diagnostic", "question_text", "steps"}
    assert [step["blank"] for step in view["steps"]] == [False, True, True]
    assert view["steps"][0]["text"] == "y² + 5y = 0" and view["steps"][1]["text"] == view["steps"][2]["text"] == ""
    dumped = json.dumps(view, ensure_ascii=False)
    assert faded.blank_answers == ("y(y + 5) = 0", "y = 0 or y = −5")
    assert not any(answer in dumped for answer in faded.blank_answers)
    assert "QE_DIVIDE_BY_X" not in dumped and "rejected" not in dumped
    shown = repr(faded)
    assert all(name not in shown for name in ("answer=", "faulty_answers", "blank_answers", "rejected"))


# Checking the student's twin work.


def test_check_twin_on_the_lost_root_twin() -> None:
    """Correct work, an answer alone, the same bug, a different error and unreadable or empty work."""
    twin = lost_root_twin()
    correct = check_twin(twin, ["y² + 5y = 0", "y(y + 5) = 0", "y = 0 or y = −5"])
    assert correct.status is TwinStatus.CORRECT and not correct.answer_only
    answer = check_twin(twin, ["y = 0 or y = −5"])
    assert answer.status is TwinStatus.CORRECT and answer.answer_only
    assert check_twin(twin, ["y = −5"]).status is TwinStatus.SAME_BUG
    slip = check_twin(twin, ["y² + 5y = 0", "y(y − 5) = 0", "y = 0 or y = 5"])
    assert slip.status is TwinStatus.DIFFERENT_ERROR and slip.first_break is not None
    assert check_twin(twin, ["I am not sure"]).status is TwinStatus.UNVERIFIED
    assert check_twin(twin, []).status is TwinStatus.UNVERIFIED
    assert check_twin(twin, ["   "]).status is TwinStatus.UNVERIFIED


def test_check_twin_on_a_faded_twin() -> None:
    """One entry per blank, checked with the given step; the wrong number of entries is not checked."""
    twin = lost_root_twin("faded")
    assert check_twin(twin, ["y(y + 5) = 0", "y = 0 or y = −5"]).status is TwinStatus.CORRECT
    assert check_twin(twin, ["y(y + 5) = 0", "y = −5"]).status is TwinStatus.SAME_BUG
    short = check_twin(twin, ["y = 0 or y = −5"])
    assert short.status is TwinStatus.UNVERIFIED and short.reason == "expected 2 entries, one per blank"


def test_check_twin_finds_the_wrong_numerator_sign_again() -> None:
    """3x² + 5x − 2 = 0: (5 ± 7)/6 is the faulty rule's numerator; (−5 ± 7)/6 is correct."""
    library = only("QE_MINUS_B", {"template": "quadratic_formula",
                                  "params": {"a": [3, 3], "b": [5, 5], "c": [-2, -2], "require": ["b_nonzero"]}})  # fmt: skip
    twin = build_twin("QE_MINUS_B", EQUATION_Q, "worked", 0, library=library)
    assert twin is not None and twin.question_text == "Solve 3x² + 5x − 2 = 0 using the quadratic formula."
    setup = ["a = 3, b = 5, c = −2", "D = b² − 4ac = 25 + 24 = 49"]
    assert check_twin(twin, [*setup, "x = (−5 ± 7)/6", "x = 1/3 or x = −2"]).status is TwinStatus.CORRECT
    assert check_twin(twin, [*setup, "x = (5 ± 7)/6", "x = 2 or x = −1/3"]).status is TwinStatus.SAME_BUG


def test_check_twin_on_an_ap_twin() -> None:
    """4, 9, 14, … 12th term: 59 is correct; a + nd gives 64; an arithmetic slip is a different error."""
    library = only("AP_NTH_A_PLUS_ND", {"template": "ap_nth_term", "params": {"a": [4, 4], "d": [5, 5], "n": [12, 12]}})
    twin = build_twin("AP_NTH_A_PLUS_ND", AP_Q, "diagnostic", 0, library=library)
    assert twin is not None and twin.question_text == "Find the 12th term of the AP 4, 9, 14, …"
    assert twin.answer == Integer(59) and Integer(64) in twin.faulty_answers
    correct = ["a = 4, d = 5", "aₙ = a + (n − 1)d", "a₁₂ = 4 + 11 × 5", "= 59"]
    assert check_twin(twin, correct).status is TwinStatus.CORRECT
    assert check_twin(twin, ["a = 4, d = 5", "aₙ = a + nd", "a₁₂ = 4 + 12 × 5", "= 64"]).status is TwinStatus.SAME_BUG
    assert check_twin(twin, [*correct[:3], "= 60"]).status is TwinStatus.DIFFERENT_ERROR


def test_check_twin_on_an_integer_range_twin() -> None:
    """2 to 15, prime: 6/14 = 3/7; leaving 2 out gives 5/14 (same bug); other slips and wrong sets are other errors."""
    library = only("PROB_ONE_PRIME", {"template": "integer_range_prime", "params": {"low": [2, 2], "high": [15, 15]}})
    twin = build_twin("PROB_ONE_PRIME", DIE_Q, "diagnostic", 0, library=library)
    assert twin is not None
    space = "S = {2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15}"
    correct = check_twin(twin, [space, "E = {2, 3, 5, 7, 11, 13}", "P(E) = 6/14 = 3/7"])
    assert correct.status is TwinStatus.CORRECT
    assert check_twin(twin, ["E = {3, 5, 7, 11, 13}", "P(E) = 5/14"]).status is TwinStatus.SAME_BUG
    assert check_twin(twin, ["P(E) = 6/15 = 2/5"]).status is TwinStatus.DIFFERENT_ERROR
    assert check_twin(twin, ["E = {2, 3, 5, 7, 11}", "P(E) = 6/14"]).status is TwinStatus.DIFFERENT_ERROR
    assert check_twin(twin, ["I am not sure"]).status is TwinStatus.UNVERIFIED


# The next-day practice check (POST /api/practice/check): stateless.


def test_practice_check_route_checks_lines_and_stores_nothing() -> None:
    """Correct work, a wrong answer, an answer alone on an integer-range question, an unsupported question and an
    empty body; the session store is untouched and the reply carries no answer."""
    client = TestClient(main.app)
    before = len(main._STORE._records)

    def check(question: str, lines: Sequence[str]) -> dict[str, Any]:
        """POST one practice check and return the JSON reply."""
        reply = client.post("/api/practice/check", json={"question": question, "lines": list(lines)})
        assert reply.status_code == 200
        return reply.json()

    lost_root = "Solve y² = −5y."
    assert check(lost_root, ["y² + 5y = 0", "y(y + 5) = 0", "y = 0 or y = −5"]) == {"status": "CORRECT", "answer_only": False}
    assert check(lost_root, ["y = −5"]) == {"status": "INCORRECT", "answer_only": False}
    prime_range = "A number is chosen at random from the integers 2 to 15. Find the probability that it is a prime number."
    assert check(prime_range, ["P(E) = 6/14 = 3/7"]) == {"status": "CORRECT", "answer_only": True}
    assert check("A train covers 360 km at a uniform speed. Find its speed.", ["x = 4"])["status"] == "UNVERIFIED"
    assert client.post("/api/practice/check", json={"question": lost_root, "lines": []}).status_code == 422
    assert len(main._STORE._records) == before


# Tutoring wording for the library (data/templates.yaml, read by tutor.py).

NOT_YET_APPLICABLE = {"PROB_COMPLEMENT", "ENC_DOMAIN"}  # D26: these never apply yet
_PLACEHOLDER = re.compile(r"\{(\w+)\}")
TEMPLATES_PATH = Path(__file__).resolve().parents[1] / "data" / "templates.yaml"
# Verb forms that assume the student's (or the speakers') gender: "karte ho", "karoge", "thak gaye ho", any "hum",
# "kitne sure ho". The future needs a stem of two letters or more, so "practice ... khatam hogi" (agreeing with
# "practice", not the student) is not flagged.
GENDERED = re.compile(r"\b\w+(?:te|ti|ta) ho\b|\b\w{2,}(?:oge|ogi)\b|\b(?:gaye|gayi|gaya) ho\b|\bhum\b|\b(?:kitne|kitni) \w+ ho\b", re.IGNORECASE)


def _check_text(text: Any, facts: set[str], name: str) -> None:
    """One piece of wording: both languages present, the same placeholders, all of them approved facts."""
    english, hinglish = text.english.strip(), text.hinglish.strip()
    assert english and hinglish, name
    assert set(_PLACEHOLDER.findall(english)) == set(_PLACEHOLDER.findall(hinglish)), name
    assert set(_PLACEHOLDER.findall(english)) <= facts, name


def _check_wording(choice: Any, option_ids: Sequence[str], facts: set[str], name: str) -> None:
    """A move's text and every option checked as wording; every option ID labelled; at least two options."""
    for text in (choice.text, *choice.options.values()):
        _check_text(text, facts, name)
    assert set(option_ids) <= set(choice.options), name
    assert len(choice.options) >= 2, name


def test_every_entry_that_can_apply_has_wording_in_both_languages() -> None:
    """Probes (every option), the counterexample, every representation, and the card's cause and open issue, for each
    entry except the two that never apply yet (so none falls back to the generic open issue). Probes,
    representations, causes and open issues use only {var}; a counterexample also uses its generator's parameters."""
    templates = tutor.load_move_templates()
    assert {"not_sure", "something_else"} <= set(templates.common)
    for entry in load_library().entries:
        if entry.id in NOT_YET_APPLICABLE:
            continue
        for probe in entry.probes:
            assert probe.id in templates.probes, probe.id
            _check_wording(templates.probes[probe.id], probe.options, {"var"}, probe.id)
        counterexample = find_counterexample(entry)
        assert counterexample is not None and entry.id in templates.run_your_rule, entry.id
        _check_wording(templates.run_your_rule[entry.id], (), {"var", *counterexample.params}, entry.id)
        for name in entry.representations:
            assert name in templates.represent, name
            _check_wording(templates.represent[name], (), {"var"}, name)
        assert entry.id in templates.causes and entry.id in templates.open_issues, entry.id
        _check_text(templates.causes[entry.id], {"var"}, entry.id)
        _check_text(templates.open_issues[entry.id], {"var"}, entry.id)


def _hinglish(node: Any) -> Iterator[str]:
    """Every Hinglish string in a templates.yaml tree."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "hinglish" and isinstance(value, str):
                yield value
            else:
                yield from _hinglish(value)
    elif isinstance(node, list):
        for value in node:
            yield from _hinglish(value)


def test_hinglish_wording_has_no_gendered_verb_forms() -> None:
    """Every Hinglish template (cards, labels and moves) addresses the student as "tum" without gendered verbs."""
    found = [text for text in _hinglish(yaml.safe_load(TEMPLATES_PATH.read_text(encoding="utf-8"))) if GENDERED.search(text)]
    assert not found, found
