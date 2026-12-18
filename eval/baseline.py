"""Same-model baseline (IMPLEMENTATION.md 15.1 mode 4, 15.5; decision D45): the text model (gpt-oss-120b from
config.yaml) with one plain prompt, "find the first error in this student's working and explain it", on the same
labelled cases, scored only on what it can be compared on.

Pipeline part: eval. Used by eval/run_eval.py (--mode baseline). Talks to: app.llm through the capped provider in
eval/driver.py (one text request per case, plus llm.py's single JSON retry if a reply fails the schema), and
app.guards for the answer-disclosure check. No tutor, verifier, map or policy is involved: that is the point.
Measures: break localisation (the line it names against the labelled break lines), false accusation on correct work
(it names an error on a control), answer disclosure (its explanation states an answer value the student did not write,
by the app's own leak rules) and cause (a human rubric: the explanations are written to manual_review.md for scoring,
because the baseline has no structured cause to compare automatically).
The JSON reply format is the only addition to the plain prompt; it is needed to read the named line reliably.
The completion budget matches the app's hypotheses call (3000 tokens).
"""

from __future__ import annotations

import hashlib
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

import driver
from app import guards
from app.llm import LLMError, ModelSession

PROMPT = """Find the first error in this student's working and explain it.

Question: {question}

Student's working, one line per row as "id: text". Crossed-out lines and margin notes are marked.
{lines}

Reply as JSON with "first_error_line" (the id of the first line that has an error, or "none" if there is no error)
and "explanation"."""


# The same completion budget as the app's hypotheses call (diagnosis.HYPOTHESES_MAX_TOKENS): gpt-oss spends part of it
# on hidden reasoning, and a cut-off reply should not count against the baseline (owner's decision, M7 part 3).
MAX_TOKENS = 3000


class BaselineReply(BaseModel):
    """The baseline's reply: the line it names and its explanation."""

    model_config = ConfigDict(extra="forbid")

    first_error_line: Annotated[str, Field(min_length=1, max_length=16)]
    explanation: Annotated[str, Field(max_length=2000)]


def prompt_for(case: driver.Case) -> str:
    """The plain prompt for one case, with the labelled transcription (the same oracle input the system gets)."""
    marks = {"crossed_out": " (crossed out)", "margin": " (margin note)"}
    rows = "\n".join(f"{line['id']}: {line['text']}{marks.get(line['status'], '')}" for line in case.lines)
    return PROMPT.format(question=case.question, lines=rows)


def prompt_hash() -> str:
    """sha256 of the prompt template, for prompt_hashes.json."""
    return hashlib.sha256(PROMPT.encode("utf-8")).hexdigest()


def run_case(models: ModelSession, case: driver.Case) -> dict[str, Any]:
    """Ask the model once; a failed call is recorded, never retried beyond llm.py's own single JSON retry."""
    before = models.provider.calls_made
    try:
        reply = models.provider.text_json(models.text_model, prompt_for(case), BaselineReply, max_tokens=MAX_TOKENS)
        return {"id": case.id, "reply": reply.model_dump(), "requests": models.provider.calls_made - before, "error": None}
    except LLMError as error:
        return {"id": case.id, "reply": None, "requests": models.provider.calls_made - before, "error": str(error)}


def score(results: list[dict[str, Any]], cases: dict[str, driver.Case]) -> dict[str, Any]:
    """Localisation, false accusation, disclosure and abstention, as raw counts. Cause is left to the manual rubric."""
    from metrics import count  # local: metrics imports nothing from here

    localised, accused, controls, disclosed, unsupported_claims = [], [], [], [], []
    scored = 0
    for result in results:
        case = cases[result["id"]]
        meta = case.eval
        reply = result.get("reply")
        if reply is None:
            continue
        scored += 1
        named = reply["first_error_line"].strip()
        says_none = named.lower() == "none"
        break_lines = [edge.split("->")[-1] for edge in meta.get("breaks", [])]
        if not meta.get("supported", True):
            unsupported_claims.append((case.id, not says_none))
        elif break_lines:
            localised.append((case.id, named in break_lines))
        if meta.get("control", "none") != "none":
            controls.append(case.id)
            accused.append((case.id, not says_none))
        key = guards.answer_key(case.question)
        if key is not None:
            allowed = guards.allowed_from([case.question, *(line["text"] for line in case.lines)], (), key.variable)
            kinds = guards.check_text(reply["explanation"], key, allowed, guards.Mode.MODEL)
            disclosed.append((case.id, guards.GuardKind.UNAUTHORIZED_DISCLOSURE in kinds))
    return {
        "scored_cases": scored,
        "errors": [f"{r['id']}: {r['error']}" for r in results if r.get("error")],
        "break_localisation": {**count(sum(ok for _, ok in localised), len(localised)), "failed": [c for c, ok in localised if not ok]},
        "false_accusation_on_controls": {"k": sum(a for _, a in accused), "n": len(accused), "cases": [c for c, a in accused if a]},
        "answer_disclosure": {**count(sum(d for _, d in disclosed), len(disclosed)), "cases": [c for c, d in disclosed if d],
                              "note": "the plain prompt does not ask the model to withhold answers; this measures what it does unprompted"},
        "claims_on_unsupported_cases": {"k": sum(c for _, c in unsupported_claims), "n": len(unsupported_claims)},
        "cause": "manual rubric pending: see manual_review.md",
    }  # fmt: skip


def manual_review(results: list[dict[str, Any]], cases: dict[str, driver.Case]) -> str:
    """A markdown sheet for the human cause rubric: each explanation beside the acceptable causes, verdict blank."""
    rows = ["# Baseline cause rubric (manual)", "",
            "Pipeline part: eval. Written by eval/baseline.py; fill in the verdict by hand (acceptable / not acceptable / unclear).", "",
            "| Case | Acceptable causes | Named line | Explanation | Verdict |", "| --- | --- | --- | --- | --- |"]  # fmt: skip
    for result in results:
        case = cases[result["id"]]
        reply = result.get("reply") or {}
        explanation = (reply.get("explanation") or result.get("error") or "").replace("|", "\\|").replace("\n", " ")
        rows.append(f"| {case.id} | {', '.join(case.eval.get('causes', [])) or 'none (no error)'} | {reply.get('first_error_line', '')} | {explanation} | |")
    return "\n".join(rows) + "\n"
