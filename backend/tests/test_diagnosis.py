"""Tests for diagnosis and bugs (M3 exit gate): reproduction, probe normalisation, EIG and Bayes, unknown fallback,
revision, counterexamples, and the model path with fixture replies.

Pipeline part: diagnosis tests. Talks to app.diagnosis, app.bugs (executable rules and counterexamples run in its
bounded worker), app.verify (oracle-mode verification of the text labels in eval/cases/*/label.yaml) and the fixture
model replies in tests/fixtures/diagnosis/. No live model calls: the provider here is a local fake.
"""

import math
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import groq
import httpx
import pytest
import yaml
from pydantic import BaseModel, ValidationError

from app.bugs import UnapprovedFunction, find_counterexample, run_bug
from app.diagnosis import (
    NOT_SURE,
    SLIP_ID,
    SOMETHING_ELSE,
    UNKNOWN_ID,
    HYPOTHESES_MAX_TOKENS,
    BreakAddress,
    BreakLocation,
    Cause,
    Certainty,
    Diagnosis,
    LibraryError,
    LocationKind,
    Probe,
    ReproductionStatus,
    Source,
    add_student_cause,
    bayes_update,
    candidate_probes,
    diagnose,
    entropy,
    expected_information_gain,
    likelihood_row,
    load_library,
    load_prerequisites,
    probe_from_spec,
    record_probe_answer,
    reject_hypothesis,
    select_probe,
    should_stop_probing,
)
from app.llm import GroqProvider, LLMInvalidOutput, LLMUnavailable, failure_detail
from app.schemas import Stage
from app.verify import LineStatus, StudentLine, verify_attempt

CASES = Path(__file__).resolve().parents[2] / "eval" / "cases"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "diagnosis"
P0_IDS = {
    "QE_MINUS_B", "QE_DIVIDE_BY_X", "QE_SQRT_ONE_ROOT", "QE_DISC_PLUS", "QE_DENOM_PARTIAL", "QE_FACTOR_SIGN",
    "POLY_SQUARE_SUM", "LIN_TRANSPOSE_SIGN", "AP_NTH_A_PLUS_ND", "AP_D_REVERSED", "AP_SETUP_D_AS_A",
    "AP_SUM_FOR_TERM", "PROB_ONE_PRIME", "PROB_COMPLEMENT", "PROB_OVER_ONE", "ENC_WRONG_QUANTITY", "ENC_DOMAIN",
}  # fmt: skip
EXPECTED_BUGS = {
    "D01": "QE_DIVIDE_BY_X",
    "D02": "QE_MINUS_B",
    "D03": "QE_SQRT_ONE_ROOT",
    "D04": "POLY_SQUARE_SUM",
    "D05": "QE_DISC_PLUS",
    "D10": "AP_NTH_A_PLUS_ND",
    "D13": "PROB_ONE_PRIME",
}


def load_case(case_id: str) -> tuple[str, list[StudentLine], dict]:
    """The question, confirmed lines and expected facts of one eval label."""
    label = yaml.safe_load((CASES / case_id / "label.yaml").read_text(encoding="utf-8"))
    lines = [
        StudentLine(line["id"], line["text"], LineStatus(line["status"]), tuple(line.get("depends_on", ())))
        for line in label["lines"]
    ]
    return label["question"], lines, label["expected"]


def diagnose_case(case_id: str, **options: object) -> Diagnosis:
    """Verify a label's lines (oracle mode) and diagnose its first break."""
    question, lines, _ = load_case(case_id)
    diagnosis = diagnose(question, lines, verify_attempt(question, lines), **options)  # type: ignore[arg-type]
    assert diagnosis is not None
    return diagnosis


def diagnose_lines(question: str, *texts: str) -> Diagnosis:
    """Diagnose active lines L1, L2, ... where each follows the one before."""
    lines = [StudentLine(f"L{number}", text) for number, text in enumerate(texts, start=1)]
    diagnosis = diagnose(question, lines, verify_attempt(question, lines))
    assert diagnosis is not None
    return diagnosis


def rivals(diagnosis: Diagnosis) -> list[str]:
    """IDs of the rival hypotheses (everything except UNKNOWN)."""
    return [h.id for h in diagnosis.hypotheses if h.id != UNKNOWN_ID]


class FakeProvider:
    """A stand-in for llm.GroqProvider that replies from fixture text and counts calls. Never touches a network."""

    def __init__(self, reply: str = "", error: Exception | None = None) -> None:
        """Keep the fixture reply (or the error to raise)."""
        self.reply = reply
        self.error = error
        self.calls_made = 0
        self.prompts: list[str] = []
        self.max_tokens: list[int] = []

    def text_json(self, model: str, prompt: str, output: type[BaseModel], *, system: str | None = None, max_tokens: int = 1024) -> BaseModel:
        """Validate the fixture strictly, as llm.py does, or raise the configured error."""
        self.calls_made += 1
        self.prompts.append(prompt)
        self.max_tokens.append(max_tokens)
        if self.error is not None:
            raise self.error
        try:
            return output.model_validate_json(self.reply, strict=True)
        except ValidationError:
            raise LLMInvalidOutput("fixture reply did not match the schema") from None

    def vision_json(self, *args: object, **kwargs: object) -> BaseModel:
        """Not used by diagnosis."""
        raise NotImplementedError


# Library data.


def test_library_has_the_17_p0_entries_with_every_field() -> None:
    """All 17 P0 entries load, every reference is checked, and the five prerequisite chains exist."""
    library = load_library()
    assert {entry.id for entry in library.entries} == P0_IDS
    for entry in library.entries:
        assert entry.hypotheses and entry.probes and entry.counterexample.candidates, entry.id
        assert entry.representations and entry.repair_templates and entry.twin, entry.id
    assert {chain.id for chain in load_prerequisites().chains} == {
        "CHAIN_CANCELLING_X", "CHAIN_QUADRATIC_FORMULA", "CHAIN_BINOMIAL_SQUARE", "CHAIN_AP", "CHAIN_PROBABILITY",
    }  # fmt: skip


def test_library_refuses_unapproved_functions(tmp_path: Path) -> None:
    """Only IDs in the approved registry may appear; anything else (even a Python builtin) fails to load."""
    source = (Path(__file__).resolve().parents[1] / "data" / "misconceptions.yaml").read_text(encoding="utf-8")
    bad = tmp_path / "misconceptions.yaml"
    bad.write_text(source.replace("{function: QE_MINUS_B, params: {}}", "{function: eval, params: {}}"), encoding="utf-8")
    with pytest.raises(LibraryError):
        load_library(bad)
    with pytest.raises(UnapprovedFunction):
        run_bug("__import__", diagnose_case("D01").context)


# Reproduction on the eval labels.


@pytest.mark.parametrize("case_id", sorted(EXPECTED_BUGS))
def test_reproduction_on_labels(case_id: str) -> None:
    """The library rule, run on the verified context, reproduces the observed invalid line and ranks first."""
    diagnosis = diagnose_case(case_id)
    _, _, expected = load_case(case_id)
    bug_id = EXPECTED_BUGS[case_id]
    reproduced = [h for h in diagnosis.hypotheses if h.bug_id == bug_id]
    assert reproduced and all(h.reproduction.status is ReproductionStatus.REPRODUCED for h in reproduced)
    assert all(f"repro:{h.id}" in diagnosis.evidence_for(h.id) for h in reproduced)
    assert diagnosis.ranked()[0][0].bug_id == bug_id
    assert diagnosis.address.location.edge_id == expected["first_break"]["edge"]
    assert 2 <= len(rivals(diagnosis)) <= 4
    assert diagnosis.hypotheses[-1].id == UNKNOWN_ID
    assert diagnosis.notes == ("library-only fallback: no model provider",)
    assert diagnosis.model_calls == 0


def test_slips_use_other_evidence_not_reproduction() -> None:
    """The generic slip is not executable: no reproduction factor, so only probes or the student's words move it."""
    diagnosis = diagnose_case("D01")
    slip = diagnosis.hypothesis(SLIP_ID)
    assert (slip.cause, slip.source, slip.reproduction.status) == (Cause.SLIP, Source.GENERIC, ReproductionStatus.NOT_EXECUTABLE)
    assert diagnosis.evidence_for(SLIP_ID) == () and diagnosis.evidence_against(SLIP_ID) == ()
    weights = diagnosis.weights()
    assert math.isclose(weights["QE_DIVIDE_BY_X.cancel_rule"], 0.6)  # 1 x2 reproduced x1.5 signature, of 3 + 1 + 1
    assert math.isclose(weights[SLIP_ID], 0.2) and math.isclose(weights[UNKNOWN_ID], 0.2)


def test_non_reproducing_and_contradicted_rivals_are_down_weighted() -> None:
    """D02: the partial-denominator rule does not reproduce (x0.3); b² + 4ac also contradicts the verified D = 25 (x0.1)."""
    diagnosis = diagnose_case("D02")
    partial = diagnosis.hypothesis("QE_DENOM_PARTIAL.fraction_bar")
    assert partial.reproduction.status is ReproductionStatus.NOT_REPRODUCED
    assert "repro:QE_DENOM_PARTIAL.fraction_bar" in diagnosis.evidence_against(partial.id)
    assert any(item.startswith("QE_DISC_PLUS.formula_recall") for item in diagnosis.dropped)  # cap is reported
    assert len(rivals(diagnosis)) == 4


def test_break_address_keeps_fact_and_belief_apart() -> None:
    """The lost root is a verified fact about the step; stage and cause stay tentative or unknown."""
    address = diagnose_case("D01").address
    assert address.location == BreakLocation("L1->L3", "L3", LocationKind.EDGE)
    assert "LOST" in address.fact and "x != 0" in address.fact
    assert (address.stage_certainty, address.cause, address.cause_certainty) == (
        Certainty.TENTATIVE,
        Cause.UNKNOWN,
        Certainty.UNKNOWN,
    )
    with pytest.raises(ValueError):
        replace(address, cause=Cause.WRONG_RULE, cause_certainty=Certainty.VERIFIED)
    with pytest.raises(ValueError):
        BreakAddress(address.location, Stage.PROCESS, Certainty.VERIFIED, Cause.UNKNOWN, Certainty.UNKNOWN, "f", "symbolic")


# Probes, EIG and Bayes.


def test_every_probe_row_is_normalised() -> None:
    """.80 to the predicted choice, .10 to not sure, .10 shared by the rest; uniform without a prediction."""
    for entry in load_library().entries:
        for spec in entry.probes:
            probe = probe_from_spec(spec, entry.id)
            assert probe.options[-2:] == (NOT_SURE, SOMETHING_ELSE)
            for predicted in (*spec.predictions.values(), None, NOT_SURE):
                row = likelihood_row(probe.options, predicted)
                assert set(row) == set(probe.options) and math.isclose(sum(row.values()), 1.0)
            predicted = spec.options[0]
            row = likelihood_row(probe.options, predicted)
            rest = [option for option in probe.options if option not in (predicted, NOT_SURE)]
            assert math.isclose(row[predicted], 0.8) and math.isclose(row[NOT_SURE], 0.1)
            assert all(math.isclose(row[option], 0.1 / len(rest)) for option in rest)
    options = ("a", "b", NOT_SURE, SOMETHING_ELSE)
    assert likelihood_row(options, None) == {option: 0.25 for option in options}
    assert math.isclose(likelihood_row(options, NOT_SURE)[NOT_SURE], 0.9)


# Hand-computed case: weights h1 .5, h2 .3, UNKNOWN .2; options A, B, not sure, something else.
# h1 predicts A: (.80, .05, .10, .05); h2 predicts B: (.05, .80, .10, .05); UNKNOWN is uniform (.25 each).
HAND_WEIGHTS = {"h1": 0.5, "h2": 0.3, "u": 0.2}
HAND_OPTIONS = ("A", "B", NOT_SURE, SOMETHING_ELSE)
HAND_MATRIX = {
    "h1": {"A": 0.80, "B": 0.05, NOT_SURE: 0.10, SOMETHING_ELSE: 0.05},
    "h2": {"A": 0.05, "B": 0.80, NOT_SURE: 0.10, SOMETHING_ELSE: 0.05},
    "u": {"A": 0.25, "B": 0.25, NOT_SURE: 0.25, SOMETHING_ELSE: 0.25},
}


def test_eig_and_bayes_match_a_hand_computed_likelihood_matrix() -> None:
    """P(A) = .465, P(B) = .315, P(unsure) = .13, P(else) = .09; EIG = H(w) − sum P(o) H(w|o) = 0.5164 bits."""
    assert likelihood_row(HAND_OPTIONS, "A") == pytest.approx(HAND_MATRIX["h1"])
    assert likelihood_row(HAND_OPTIONS, "B") == pytest.approx(HAND_MATRIX["h2"])
    posterior_a = bayes_update(HAND_WEIGHTS, HAND_MATRIX, "A")
    assert posterior_a == pytest.approx({"h1": 0.40 / 0.465, "h2": 0.015 / 0.465, "u": 0.05 / 0.465})
    by_hand = {
        "A": (0.465, (0.40, 0.015, 0.05)),
        "B": (0.315, (0.025, 0.24, 0.05)),
        NOT_SURE: (0.13, (0.05, 0.03, 0.05)),
        SOMETHING_ELSE: (0.09, (0.025, 0.015, 0.05)),
    }
    expected = entropy(HAND_WEIGHTS.values()) - sum(
        chance * entropy(joint / chance for joint in joints) for chance, joints in by_hand.values()
    )
    assert math.isclose(entropy(HAND_WEIGHTS.values()), 1.485475, abs_tol=1e-6)
    assert math.isclose(expected, 0.51641, abs_tol=1e-5)  # 0.5164113 exactly; first hand pass rounded to 0.516401
    assert math.isclose(expected_information_gain(HAND_WEIGHTS, HAND_MATRIX, HAND_OPTIONS), expected, abs_tol=1e-12)
    identical = {"h1": HAND_MATRIX["h1"], "h2": HAND_MATRIX["h1"], "u": HAND_MATRIX["h1"]}
    assert expected_information_gain(HAND_WEIGHTS, identical, HAND_OPTIONS) == pytest.approx(0.0, abs=1e-12)


def test_recorded_answer_is_the_bayes_update_and_counted_once() -> None:
    """A probe answer multiplies each weight by P(o|h); the same event ID a second time changes nothing."""
    diagnosis = diagnose_case("D01")
    probe = next(p for p in candidate_probes(diagnosis) if p.id == "qe_divide_nonzero")
    matrix = {h.id: likelihood_row(probe.options, h.predictions.get(probe.id)) for h in diagnosis.hypotheses}
    after = record_probe_answer(diagnosis, probe, "no_value", "e1")
    assert after.weights() == pytest.approx(bayes_update(diagnosis.weights(), matrix, "no_value"))
    assert record_probe_answer(after, probe, "no_value", "e1").weights() == after.weights()
    assert should_stop_probing(after)  # .48 / .54 = .889 >= .75, with reproduction and the answer as evidence
    assert (after.address.cause, after.address.cause_certainty) == (Cause.WRONG_RULE, Certainty.TENTATIVE)
    assert should_stop_probing(diagnosis, probes_left=0) and not should_stop_probing(diagnosis)


def test_probe_selection_by_eig_and_tie_break() -> None:
    """D13 asks the probe that separates the two prime rules; near-ties favour self-discovery, then low burden."""
    diagnosis = diagnose_case("D13")
    choice = select_probe(diagnosis, candidate_probes(diagnosis))
    assert choice is not None and choice.probe.id == "prob_nine_prime" and choice.eig > 0
    pattern = {SLIP_ID: "b"} | {h.id: "a" for h in diagnosis.hypotheses if h.bug_id}
    hypotheses = tuple(
        replace(h, predictions={name: pattern[h.id] for name in ("p_hard", "p_told", "p_easy")}) if h.id in pattern else h
        for h in diagnosis.hypotheses
    )
    tied = replace(diagnosis, hypotheses=hypotheses)
    options = ("a", "b", NOT_SURE, SOMETHING_ELSE)
    probes = [
        Probe("p_hard", "X", "", options, "a", "discriminate", 3, True),
        Probe("p_told", "X", "", options, "a", "discriminate", 1, False),
        Probe("p_easy", "X", "", options, "a", "discriminate", 1, True),
    ]
    picked = select_probe(tied, probes)
    assert picked is not None and picked.probe.id == "p_easy"


def test_no_probe_when_eig_is_negligible() -> None:
    """If every hypothesis predicts the same choice, nothing is learned: don't ask just to fill a turn."""
    diagnosis = diagnose_case("D05")
    assert select_probe(diagnosis, candidate_probes(diagnosis)) is not None
    same = tuple(replace(h, predictions={"qe_disc_formula": "minus_4ac"}) for h in diagnosis.hypotheses)
    assert select_probe(replace(diagnosis, hypotheses=same), candidate_probes(diagnosis)) is None


# Unknown fallback and revision.


def test_unknown_fallback_when_every_hypothesis_fails() -> None:
    """x² = 6x → x = 5: no executable rule reproduces the line, so UNKNOWN holds the top weight and no cause is named."""
    diagnosis = diagnose_lines("Solve x² = 6x.", "x² = 6x", "x = 5")
    executable = [h for h in diagnosis.hypotheses if h.bug_id]
    assert executable and all(h.reproduction.status is ReproductionStatus.NOT_REPRODUCED for h in executable)
    weights = diagnosis.weights()
    assert weights[UNKNOWN_ID] == max(weights.values())
    assert diagnosis.address.cause is Cause.UNKNOWN and not should_stop_probing(diagnosis)


def test_revision_on_contradictory_evidence() -> None:
    """Rejecting the top cause lowers it (x0.1, once); the student's own cause is added; nothing is forced."""
    diagnosis = diagnose_case("D01")
    fact = diagnosis.address.fact
    rejected = reject_hypothesis(diagnosis, "QE_DIVIDE_BY_X.cancel_rule", "e1")
    assert "reject:e1" in rejected.evidence_against("QE_DIVIDE_BY_X.cancel_rule")
    assert math.isclose(rejected.weights()["QE_DIVIDE_BY_X.cancel_rule"], 0.3 / 2.3)
    assert rejected.ranked()[0][0].id != "QE_DIVIDE_BY_X.cancel_rule"
    assert reject_hypothesis(rejected, "QE_DIVIDE_BY_X.cancel_rule", "e1").weights() == rejected.weights()
    words = "Mujhe laga zero answer nahi hota"
    revised = add_student_cause(rejected, words, "e2")
    added = revised.hypothesis("STUDENT.e2")
    assert (added.rule, added.cause, added.source) == (words, Cause.UNKNOWN, Source.STUDENT)
    assert revised.evidence_for("STUDENT.e2") == ("student:e2",)
    assert revised.hypotheses[-1].id == UNKNOWN_ID and revised.address.cause is Cause.UNKNOWN
    assert revised.address.fact == fact  # the maths fact never changes with the cause
    everything = revised
    for number, hypothesis in enumerate(h for h in revised.hypotheses if h.id != UNKNOWN_ID):
        everything = reject_hypothesis(everything, hypothesis.id, f"r{number}")
    assert everything.ranked()[0][0].id == UNKNOWN_ID and everything.address.cause is Cause.UNKNOWN
    named = add_student_cause(diagnosis, "x hamesha cancel hota hai", "e3", cause=Cause.WRONG_RULE, bug_id="QE_DIVIDE_BY_X")
    assert named.hypothesis("STUDENT.e3").reproduction.status is ReproductionStatus.REPRODUCED


def test_contradicting_probe_answer_moves_the_ranking() -> None:
    """D13: saying 9 is prime contradicts 'one is prime' and supports 'prime means odd'."""
    diagnosis = diagnose_case("D13")
    probe = next(p for p in candidate_probes(diagnosis) if p.id == "prob_nine_prime")
    after = record_probe_answer(diagnosis, probe, "prime", "e1")
    assert after.ranked()[0][0].id == "PROB_ONE_PRIME.prime_as_odd"
    assert "probe:e1" in after.evidence_against("PROB_ONE_PRIME.one_is_prime")


# Counterexamples.


def test_every_counterexample_disagrees_with_correct_maths() -> None:
    """Each entry yields a small case where the faulty rule and correct maths differ."""
    for entry in load_library().entries:
        found = find_counterexample(entry)
        assert found is not None and found.correct != found.faulty, entry.id


@pytest.mark.parametrize(
    ("entry_id", "params", "chosen", "correct", "faulty"),
    [
        ("POLY_SQUARE_SUM", None, {"p": 2, "q": 3}, "25", "13"),
        ("QE_DIVIDE_BY_X", None, {"k": 0, "p": 5, "q": 7}, "True", "False"),
        ("PROB_ONE_PRIME", None, {"low": 2, "high": 10}, "4/9", "1/3"),
        ("PROB_ONE_PRIME", {"variant": "prime_as_odd"}, {"low": 1, "high": 10, "variant": "prime_as_odd"}, "2/5", "1/2"),
    ],
)
def test_counterexamples_skip_cases_where_the_rule_agrees(
    entry_id: str, params: dict | None, chosen: dict, correct: str, faulty: str
) -> None:
    """(0 + 3)² = 0² + 3², cancelling a nonzero factor, and primes on 1 to 10 all agree, so they are skipped."""
    found = find_counterexample(load_library().entry(entry_id), params)
    assert found is not None
    assert (dict(found.params), found.correct, found.faulty) == (chosen, correct, faulty)
    if params is None:
        assert found.rejected and "agrees" in found.rejected[0][1]


# Model path (fixtures only).


def test_model_candidates_are_validated_then_tested() -> None:
    """One fixture call: unknown probes dropped, an approved rule merged, an unapproved ID never executed."""
    provider = FakeProvider((FIXTURES / "model_hypotheses_d01.json").read_text(encoding="utf-8"))
    diagnosis = diagnose_case("D01", provider=provider, model_id="openai/gpt-oss-120b")
    assert diagnosis.model_calls == provider.calls_made == 1
    belief = diagnosis.hypothesis("MODEL.1")
    assert (belief.source, belief.reproduction.status) == (Source.MODEL, ReproductionStatus.NOT_EXECUTABLE)
    assert belief.predictions == {"qe_divide_nonzero": "has_value", "qe_divide_zero_story": "becomes_false"}
    assert any(note.startswith("model support") for note in diagnosis.hypothesis("QE_DIVIDE_BY_X.cancel_rule").notes)
    unapproved = diagnosis.hypothesis("MODEL.3")
    assert (unapproved.bug_id, unapproved.reproduction.status) == (None, ReproductionStatus.NOT_EXECUTABLE)
    assert SLIP_ID not in rivals(diagnosis) and 2 <= len(rivals(diagnosis)) <= 4
    prompt = provider.prompts[0]
    assert "{{FACTS_JSON}}" not in prompt and '"answer"' not in prompt and "zero_story" in prompt


@pytest.mark.parametrize(
    "provider",
    [
        FakeProvider((FIXTURES / "model_hypotheses_invalid.json").read_text(encoding="utf-8")),
        FakeProvider(error=LLMUnavailable("no key")),
    ],
    ids=["invalid-reply", "unavailable"],
)
def test_model_failure_falls_back_to_library_and_unknown(provider: FakeProvider) -> None:
    """A reply that fails strict validation, or no model at all, gives the library-only hypotheses plus UNKNOWN."""
    diagnosis = diagnose_case("D01", provider=provider, model_id="openai/gpt-oss-120b")
    assert rivals(diagnosis) == ["QE_DIVIDE_BY_X.cancel_rule", SLIP_ID]
    assert diagnosis.hypotheses[-1].id == UNKNOWN_ID
    assert "library-only fallback used" in diagnosis.notes[0] and diagnosis.model_calls == 1


def test_hypotheses_call_has_room_for_reasoning_and_the_note_names_the_failure() -> None:
    """The hypotheses call asks for HYPOTHESES_MAX_TOKENS (3000), and a failure's note keeps its code and stop
    reason (M7 part 3: at 1024 tokens every live call failed Groq's schema check, with nothing saved to tell why)."""
    failing = FakeProvider(error=LLMInvalidOutput("schema", code="json_validate_failed", stop_reason="length"))
    diagnosis = diagnose_case("D01", provider=failing, model_id="openai/gpt-oss-120b")
    assert failing.max_tokens == [HYPOTHESES_MAX_TOKENS] == [3000]
    assert diagnosis.notes[0] == (
        "model unavailable (LLMInvalidOutput, code json_validate_failed, stop reason length); library-only fallback used"
    )
    plain = diagnose_case("D01", provider=FakeProvider(error=LLMUnavailable("no key")), model_id="openai/gpt-oss-120b")
    assert plain.notes[0] == "model unavailable (LLMUnavailable); library-only fallback used"


class _FakeCompletions:
    """Groq's chat.completions stand-in for a real GroqProvider: queued replies (text, finish reason) or SDK errors."""

    def __init__(self, replies: list[tuple[str, str] | Exception]) -> None:
        """Queue the replies in order."""
        self.replies = list(replies)
        self.requests = 0

    def create(self, **request: Any) -> SimpleNamespace:
        """One request: answer with the next queued reply or raise the next queued error."""
        self.requests += 1
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        text, finish = reply
        choice = SimpleNamespace(finish_reason=finish, message=SimpleNamespace(content=text))
        return SimpleNamespace(model=request["model"], choices=[choice])


class _Tiny(BaseModel):
    """A minimal output schema for the provider tests."""

    value: int


def _groq_with(replies: list[tuple[str, str] | Exception]) -> tuple[GroqProvider, _FakeCompletions]:
    """A real GroqProvider whose client is the fake above (no network)."""
    provider = GroqProvider("test-key", 5.0)
    completions = _FakeCompletions(replies)
    provider._client = SimpleNamespace(chat=SimpleNamespace(completions=completions))  # type: ignore[assignment]
    return provider, completions


def _schema_400(code: object, generation: str) -> groq.BadRequestError:
    """Groq's HTTP 400 for a generation that failed its JSON schema check, echoing the generation."""
    body = {"error": {"message": "Failed to validate JSON.", "type": "invalid_request_error", "code": code, "failed_generation": generation}}
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return groq.BadRequestError("schema", response=httpx.Response(400, request=request), body=body)


def test_llm_failures_carry_code_and_stop_reason_but_no_reply_text() -> None:
    """Groq's schema 400 keeps its code (twice: the first request and the JSON retry); a cut-off reply keeps
    stop reason length; a locally invalid reply keeps its finish reason; a code that isn't an identifier is dropped.
    The rejected generation never reaches the error's message or detail."""
    secret = "student wrote x = 6 here"
    provider, completions = _groq_with([_schema_400("json_validate_failed", secret), _schema_400("json_validate_failed", secret)])
    with pytest.raises(LLMInvalidOutput) as caught:
        provider.text_json("text-model", "prompt", _Tiny)
    assert (caught.value.code, caught.value.stop_reason, completions.requests) == ("json_validate_failed", None, 2)
    assert secret not in str(caught.value) and secret not in failure_detail(caught.value)
    assert failure_detail(caught.value) == ", code json_validate_failed"

    provider, completions = _groq_with([("{\"candidates\": [", "length")])
    with pytest.raises(LLMInvalidOutput) as caught:
        provider.text_json("text-model", "prompt", _Tiny)
    assert (caught.value.code, caught.value.stop_reason, completions.requests) == (None, "length", 1)

    provider, completions = _groq_with([("not json", "stop"), ("still not json", "stop")])
    with pytest.raises(LLMInvalidOutput) as caught:
        provider.text_json("text-model", "prompt", _Tiny)
    assert (caught.value.code, caught.value.stop_reason, completions.requests) == (None, "stop", 2)

    provider, _ = _groq_with([_schema_400("echo of " + secret, secret), _schema_400(["a list"], secret)])
    with pytest.raises(LLMInvalidOutput) as caught:
        provider.text_json("text-model", "prompt", _Tiny)
    assert caught.value.code is None and failure_detail(caught.value) == ""
