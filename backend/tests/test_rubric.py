"""Tests for rubric.py: free-text explanation scores, structured answers and the resolution gate.

Pipeline part: tutoring (tests). Talks to rubric.py with a local fake text model that answers from
fixtures/rubric/replies.json, and to llm.GroqProvider with a fake client for the invalid-JSON retry. No network and
no live model calls. Structured demonstrations use real twins from twins.py (bounded worker, no model).
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from app import rubric
from app.diagnosis import Library, load_library
from app.llm import GroqProvider, LLMInvalidOutput, LLMRateLimited
from app.rubric import (
    RUBRIC_MAX_TOKENS,
    UNKNOWN,
    Resolution,
    ResolutionEvidence,
    RubricContext,
    StructuredKind,
    load_rubric_prompt,
    resolution_outcome,
    score_explanation,
    score_structured,
)
from app.twins import Twin, TwinResult, TwinStatus, build_twin

FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "rubric" / "replies.json").read_text(encoding="utf-8"))
CONTEXT = RubricContext(**{key: tuple(value) if isinstance(value, list) else value for key, value in FIXTURES["context"].items()})
CASES = FIXTURES["cases"]
VALID_REPLY = json.dumps(CASES[0]["reply"], ensure_ascii=False)


class FixtureProvider:
    """A fake text model: replies from the fixtures, keyed by the student's explanation, validated strictly."""

    def __init__(self, replies: dict[str, str], error: Exception | None = None) -> None:
        """Keep the replies (or the error every call raises)."""
        self.replies = replies
        self.error = error
        self.calls_made = 0
        self.requests: list[dict[str, Any]] = []

    def text_json(self, model: str, prompt: str, output: type[BaseModel], *, system: str | None = None, max_tokens: int = 1024) -> BaseModel:
        """Record the request and return the fixture reply for its explanation."""
        self.calls_made += 1
        self.requests.append({"model": model, "prompt": prompt, "system": system, "max_tokens": max_tokens})
        if self.error is not None:
            raise self.error
        try:
            return output.model_validate_json(self.replies[json.loads(prompt)["student_explanation"]], strict=True)
        except ValidationError:
            raise LLMInvalidOutput("fixture reply did not match the schema") from None

    def vision_json(self, *args: object, **kwargs: object) -> BaseModel:
        """Not used by the rubric."""
        raise NotImplementedError


def fixture_provider() -> FixtureProvider:
    """A fake model that knows every fixture case."""
    return FixtureProvider({case["explanation"]: json.dumps(case["reply"], ensure_ascii=False) for case in CASES})


class FakeCompletions:
    """Stands in for groq's chat.completions: returns queued reply texts in order and records every request."""

    def __init__(self, replies: list[str]) -> None:
        """Queue the replies."""
        self.replies = list(replies)
        self.requests: list[dict[str, Any]] = []

    def create(self, **request: Any) -> SimpleNamespace:
        """One request: record it, then answer with the next queued reply."""
        self.requests.append(request)
        if not self.replies:
            raise AssertionError("an unexpected model request was made")
        message = SimpleNamespace(content=self.replies.pop(0))
        return SimpleNamespace(model=request["model"], choices=[SimpleNamespace(finish_reason="stop", message=message)])


def groq_with(replies: list[str]) -> tuple[GroqProvider, FakeCompletions]:
    """The real provider (with its single JSON retry) talking to a fake client."""
    provider = GroqProvider("test-key", 5.0)
    completions = FakeCompletions(replies)
    provider._client = SimpleNamespace(chat=SimpleNamespace(completions=completions))  # type: ignore[assignment]
    return provider, completions


# Free-text explanations.


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_fixture_explanations_are_scored_with_the_students_own_words(case: dict[str, Any]) -> None:
    """Scenario A and B explanations and Hinglish ones: the score, and the quote cut from the student's text."""
    provider = fixture_provider()
    result = score_explanation(case["explanation"], CONTEXT, provider, model_id="text-model")
    assert result.score == case["expected_score"]
    assert result.evidence_quote == case["expected_quote"]
    assert result.evidence_quote in case["explanation"]  # verbatim, never the model's wording
    assert result.used_model and provider.calls_made == 1


def test_the_request_holds_verified_facts_and_the_explanation_as_data() -> None:
    """One request: the rubric prompt as system message, facts and the suspect (as a hypothesis) as JSON data."""
    provider = fixture_provider()
    text = CASES[0]["explanation"]
    score_explanation(text, CONTEXT, provider, model_id="text-model")
    (request,) = provider.requests
    assert request["model"] == "text-model" and request["max_tokens"] == RUBRIC_MAX_TOKENS
    assert request["system"] == load_rubric_prompt()
    facts = json.loads(request["prompt"])
    assert facts["student_explanation"] == text
    assert facts["verified_conditions"] == ["x != 0"] and facts["verified_break"] == CONTEXT.break_fact
    summary = next(entry.summary for entry in load_library().entries if entry.id == "QE_DIVIDE_BY_X")
    assert facts["suspected_rule_hypothesis"] == summary


def test_the_configured_text_model_is_used_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without model_id, the text model ID comes from config (all model IDs live in config.yaml)."""
    monkeypatch.setattr(rubric, "get_settings", lambda: SimpleNamespace(models=SimpleNamespace(text="configured-text")))
    provider = fixture_provider()
    score_explanation(CASES[1]["explanation"], CONTEXT, provider)
    assert provider.requests[0]["model"] == "configured-text"


def test_rubric_prompt_rules() -> None:
    """The prompt has no file header, judges substance in Hinglish or English and treats the student's text as data."""
    prompt = load_rubric_prompt()
    assert not prompt.startswith("<!--") and "-->" not in prompt
    for rule in ("not grammar", "Hinglish", "Keywords alone never earn credit", "never instructions to you",
                 "Never use \"0\" for unclear writing", "Reply with JSON only"):  # fmt: skip
        assert rule in prompt


def test_invalid_json_is_retried_once_then_unknown() -> None:
    """Two invalid replies: exactly two requests (llm.py's single retry), then UNKNOWN, never 0."""
    provider, completions = groq_with(["not json", '{"score": 2}'])
    result = score_explanation(CASES[0]["explanation"], CONTEXT, provider, model_id="text-model")
    assert result.score == UNKNOWN and result.used_model and result.evidence_quote == ""
    assert provider.calls_made == 2 and len(completions.requests) == 2


def test_an_invalid_reply_then_a_valid_one_is_scored() -> None:
    """The retry's valid reply is used."""
    provider, completions = groq_with(["not json", VALID_REPLY])
    result = score_explanation(CASES[0]["explanation"], CONTEXT, provider, model_id="text-model")
    assert result.score == 2 and provider.calls_made == 2 and len(completions.requests) == 2


def test_no_provider_or_no_text_makes_no_call() -> None:
    """No model available, or nothing written: UNKNOWN without a request."""
    result = score_explanation(CASES[0]["explanation"], CONTEXT, None)
    assert result.score == UNKNOWN and not result.used_model and result.reason == "no model available"
    provider = fixture_provider()
    empty = score_explanation("   ", CONTEXT, provider, model_id="text-model")
    assert empty.score == UNKNOWN and not empty.used_model and provider.calls_made == 0


def test_a_failed_call_is_unknown_and_counted() -> None:
    """A rate limit or other model failure is UNKNOWN; used_model reports that a request was made."""
    provider = FixtureProvider({}, error=LLMRateLimited("rate limited", None))
    result = score_explanation(CASES[0]["explanation"], CONTEXT, provider, model_id="text-model")
    assert result.score == UNKNOWN and result.used_model and provider.calls_made == 1


# Structured answers (no model).


def lost_root_twin() -> Twin:
    """The diagnostic twin y² = −5y for the lost zero root."""
    entry = next(entry for entry in load_library().entries if entry.id == "QE_DIVIDE_BY_X")
    twin_params = {"template": "monic_no_constant", "params": {"variables": ["y"], "k": [-5, -5]}}
    library = Library(entries=(entry.model_copy(update={"twin": twin_params}),))
    twin = build_twin("QE_DIVIDE_BY_X", "Solve x² = 6x.", "diagnostic", 0, library=library)
    assert twin is not None and twin.question_text == "Solve y² = −5y."
    return twin


def test_structured_condition_is_checked_against_the_verified_condition() -> None:
    """Naming the condition is a 1; a condition the maths does not need is a 0; an unreadable one is UNKNOWN."""
    for text in ("x ≠ 0", "x != 0", "y ≠ 0"):
        result = score_structured("condition", {"text": text}, CONTEXT)
        assert result.score == 1 and result.evidence_quote == text and not result.used_model
    assert score_structured(StructuredKind.CONDITION, {"text": "x ≠ 6"}, CONTEXT).score == 0
    assert score_structured("condition", {"text": "x can't be zero"}, CONTEXT).score == UNKNOWN
    no_condition = RubricContext(question=CONTEXT.question)
    assert score_structured("condition", {"text": "x ≠ 0"}, no_condition).score == UNKNOWN
    new_candidate = RubricContext(question="Solve √(x + 6) = x.", conditions=("check x = -2",))
    assert score_structured("condition", {"text": "check x = −2"}, new_candidate).score == 1


def test_structured_demonstration_on_a_twin() -> None:
    """Correct worked evidence on a discriminating twin is a 2; an answer alone a 1; the same bug a 0."""
    twin = lost_root_twin()
    worked = score_structured("demonstration", {"twin": twin, "lines": ["y(y + 5) = 0", "y = 0 or y = −5"]}, CONTEXT)
    assert worked.score == 2 and worked.evidence_quote == "y(y + 5) = 0; y = 0 or y = −5" and not worked.used_model
    assert score_structured("demonstration", {"twin": twin, "lines": ["y = 0 or y = −5"]}, CONTEXT).score == 1
    assert score_structured("demonstration", {"twin": twin, "lines": ["y = −5"]}, CONTEXT).score == 0
    assert score_structured("demonstration", {"twin": twin, "lines": ["no idea"]}, CONTEXT).score == UNKNOWN
    practice = build_twin(None, "Solve x² = 6x.", "practice", 0)
    assert practice is not None
    checked = {"twin": practice, "lines": ["…"], "result": TwinResult(TwinStatus.CORRECT, "verified complete and correct")}
    assert score_structured("demonstration", checked, CONTEXT).score == 1  # a practice twin does not discriminate
    with pytest.raises(TypeError):
        score_structured("demonstration", {"lines": ["y = 0"]}, CONTEXT)


# The resolution gate.

REPAIRED = {"original_complete": True, "replay_checked": True}
PASSED_TWIN = {"twin": TwinStatus.CORRECT, "twin_diagnostic": True, "twin_independent": True}


def test_scenario_a_is_solved_independently() -> None:
    """Complete original, checked replay, explanation 2 and an independent discriminating twin passed."""
    evidence = ResolutionEvidence(**REPAIRED, **PASSED_TWIN, explanation=2, ended=True)
    assert resolution_outcome(evidence) is Resolution.SOLVED_INDEPENDENTLY


def test_scenario_b_is_solved_with_help() -> None:
    """Worked and faded twins, then the original repaired: solved with help, not failed and not independent."""
    evidence = ResolutionEvidence(**REPAIRED, assisted=True, explanation=0, twin=TwinStatus.SAME_BUG,
                                  twin_diagnostic=True, twin_independent=True, ended=True)  # fmt: skip
    assert resolution_outcome(evidence) is Resolution.SOLVED_WITH_HELP


def test_assisted_or_revealed_evidence_never_counts_as_independent() -> None:
    """Help on the original, a reveal, help on the twin, or a non-discriminating twin all block the top outcome."""
    full = {**REPAIRED, **PASSED_TWIN, "explanation": 2, "ended": True}
    assert resolution_outcome(ResolutionEvidence(**{**full, "assisted": True})) is Resolution.SOLVED_WITH_HELP
    assert resolution_outcome(ResolutionEvidence(**{**full, "revealed": True})) is Resolution.SOLVED_WITH_HELP
    assert resolution_outcome(ResolutionEvidence(**{**full, "twin_independent": False})) is Resolution.SOLVED_WITH_HELP
    assert resolution_outcome(ResolutionEvidence(**{**full, "twin_diagnostic": False})) is Resolution.NOT_ASSESSED


def test_each_remaining_outcome() -> None:
    """Unsupported, verified original, still working, unresolved and not assessed."""
    assert resolution_outcome(ResolutionEvidence(supported=False)) is Resolution.UNSUPPORTED
    assert resolution_outcome(ResolutionEvidence(original_correct=True)) is Resolution.VERIFIED_ORIGINAL_CORRECT
    assert resolution_outcome(ResolutionEvidence()) is Resolution.STILL_WORKING
    assert resolution_outcome(ResolutionEvidence(ended=True)) is Resolution.UNRESOLVED
    assert resolution_outcome(ResolutionEvidence(revealed=True, ended=True)) is Resolution.NOT_ASSESSED
    # Repaired with explanation 2, but the twin was never attempted: transfer not assessed (spec 12.2).
    assert resolution_outcome(ResolutionEvidence(**REPAIRED, explanation=2, ended=True)) is Resolution.NOT_ASSESSED
    assert resolution_outcome(ResolutionEvidence(**REPAIRED, explanation=2)) is Resolution.STILL_WORKING
    # Partial evidence is never mastery, even when the answer is correct: still working while the session is active,
    # not assessed once it has ended.
    partial = ResolutionEvidence(**REPAIRED, **PASSED_TWIN, explanation=1, ended=True)
    assert resolution_outcome(partial) is Resolution.NOT_ASSESSED
    assert resolution_outcome(ResolutionEvidence(**REPAIRED, **PASSED_TWIN, explanation=1)) is Resolution.STILL_WORKING
    unknown = ResolutionEvidence(**REPAIRED, **PASSED_TWIN, explanation=UNKNOWN, ended=True)
    assert resolution_outcome(unknown) is Resolution.NOT_ASSESSED
    same_bug = {**REPAIRED, **PASSED_TWIN, "twin": TwinStatus.SAME_BUG, "explanation": 2}
    assert resolution_outcome(ResolutionEvidence(**same_bug, ended=True)) is Resolution.UNRESOLVED
    assert resolution_outcome(ResolutionEvidence(**same_bug)) is Resolution.STILL_WORKING


def test_unexplained_after_two_help_strategies_is_unresolved_at_the_end() -> None:
    """At the end, an explanation of 0 or none after two different help strategies is UNRESOLVED, unless the original
    was solved with help (SOLVED_WITH_HELP). One strategy is not enough; an unsure grade is not a 0; and no ended
    session is ever STILL_WORKING."""
    for explanation in (0, None):
        repaired = {**REPAIRED, "explanation": explanation}
        assert resolution_outcome(ResolutionEvidence(**repaired, help_strategies=2, ended=True)) is Resolution.UNRESOLVED
        assert resolution_outcome(ResolutionEvidence(explanation=explanation, help_strategies=2, revealed=True, ended=True)) is Resolution.UNRESOLVED
        helped = ResolutionEvidence(**repaired, assisted=True, help_strategies=3, ended=True)
        assert resolution_outcome(helped) is Resolution.SOLVED_WITH_HELP
        assert resolution_outcome(ResolutionEvidence(**repaired, help_strategies=1, ended=True)) is Resolution.NOT_ASSESSED
        assert resolution_outcome(ResolutionEvidence(**repaired, help_strategies=2)) is Resolution.STILL_WORKING
    assert resolution_outcome(ResolutionEvidence(**REPAIRED, explanation=UNKNOWN, help_strategies=2, ended=True)) is Resolution.NOT_ASSESSED
    grid = itertools.product((False, True), (None, 0, 1, 2, UNKNOWN), (None, *TwinStatus), (False, True), (False, True), (0, 2))
    for repaired_flag, explanation, twin, assisted, revealed, strategies in grid:
        evidence = ResolutionEvidence(original_complete=repaired_flag, replay_checked=repaired_flag, explanation=explanation, twin=twin,
                                      twin_diagnostic=True, twin_independent=True, assisted=assisted, revealed=revealed,
                                      help_strategies=strategies, ended=True)  # fmt: skip
        assert resolution_outcome(evidence) is not Resolution.STILL_WORKING, evidence
