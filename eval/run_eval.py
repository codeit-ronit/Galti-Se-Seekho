"""Run the evaluation (IMPLEMENTATION.md 15) in one of four explicitly labelled modes and write a results folder.

Pipeline part: eval. Started by the Makefile (eval-oracle, eval-live, eval-baseline). Talks to eval/driver.py
(sessions through the real API routes, the behaviour scripts), eval/metrics.py (15.4 metrics and release gates),
eval/baseline.py (the same-model baseline) and, only in the live modes, the Groq API through app.llm.
Modes:
  1 e2e          real photo + live models (only cases whose label lists photos); with --photo, the chosen behaviour
                 scripts are played from that one photo, read live and confirmed exactly as read
  2 oracle-live  labelled transcription + live models
  3 fixture      labelled transcription + labelled fixture replies: fully offline, 0 model calls; also runs the
                 ablations (Grip off, EIG off, reproduction ranking off) against the full system
  4 baseline     the same text model with one plain prompt, on the same cases
Live modes first print the expected number of model requests, then stop unless --yes is given; during the run every
request counts against eval_max_model_requests in config.yaml (or a lower --cap), and the run stops cleanly when it is
spent. The parser/cross-session security probes run only in mode 3: in mode 2 they would start two extra live sessions
(M7 part 3), and they need no model.
Results: eval/results/<run-id>/ with results.json, summary.md, transcripts/, config.yaml, model_ids.json,
prompt_hashes.json and git_commit.txt ("uncommitted" plus a hash of the code). A run folder is never overwritten.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import shutil
import sys
import time
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import driver  # sets up the backend import path
import metrics
from app import diagnosis as diagnosis_module
from app import tutor
from app.config import get_settings
from app.diagnosis import ProbeChoice, expected_information_gain, likelihood_matrix
from app.schemas import Regime

REPO = driver.REPO
RESULTS = REPO / "eval" / "results"
MODES = {
    "e2e": "mode 1: E2E real image + live models",
    "oracle-live": "mode 2: oracle transcription + live inference",
    "fixture": "mode 3: deterministic replay fixtures (offline)",
    "baseline": "mode 4: same-model baseline",
}
ABLATIONS = {
    "grip_off": "Grip off: the regime is fixed at WORKING (Grip is still scored but never changes the help)",
    "eig_off": "EIG off: a random eligible discriminating probe (seeded per break and probes asked) instead of the highest EIG",
    "repro_off": "Reproduction ranking off: reproduced / not-reproduced evidence weighs 1.0 (signature and contradiction kept)",
}
CODE_GLOBS = ("backend/app/**/*.py", "backend/app/prompts/*.md", "backend/data/*.yaml", "eval/*.py", "eval/scripts/*.yaml",
              "eval/cases/*/*.yaml", "eval/fixtures/*.yaml", "config.yaml")  # fmt: skip


# Ablations: patches over the running app's own functions and constants, inside this process only.


def _random_probe(seed: int) -> Any:
    """select_probe's replacement: any eligible discriminating probe at random. Eligible means what select_probe
    itself requires (not asked yet, separates at least two live hypotheses); the negligible-EIG rule is dropped."""

    def select(diagnosis: Any, probes: Any, asked: Any = ()) -> ProbeChoice | None:
        """One random eligible probe, seeded by the break and the probes already asked."""
        done = set(asked)
        eligible = [p for p in probes if p.id not in done and p.kind == "discriminate"
                    and len({h.predictions[p.id] for h in diagnosis.hypotheses if p.id in h.predictions}) >= 2]  # fmt: skip
        if not eligible:
            return None
        rng = random.Random(f"{seed}|{diagnosis.address.fact}|{','.join(sorted(done))}")
        probe = rng.choice(sorted(eligible, key=lambda p: p.id))
        matrix = likelihood_matrix(probe, diagnosis.hypotheses)
        return ProbeChoice(probe, expected_information_gain(diagnosis.weights(), matrix, probe.options), matrix)

    return select


@contextmanager
def ablation(name: str | None, seed: int) -> Iterator[None]:
    """Apply one ablation for the duration of a variant; None is the full system."""
    with ExitStack() as stack:
        if name == "grip_off":
            stack.enter_context(patch.object(tutor, "next_regime", lambda *args, **kwargs: Regime.WORKING))
        elif name == "eig_off":
            stack.enter_context(patch.object(tutor, "select_probe", _random_probe(seed)))
        elif name == "repro_off":
            stack.enter_context(patch.object(diagnosis_module, "REPRODUCED_FACTOR", 1.0))
            stack.enter_context(patch.object(diagnosis_module, "NOT_REPRODUCED_FACTOR", 1.0))
        yield


# Running sessions.


def run_variant(make_models: Any, cases: list[driver.Case], scripts: list[dict[str, Any]], *, security: bool) -> dict[str, Any]:
    """The diagnosis pass over every case and every behaviour script, on a fresh store."""
    harness = driver.Harness(make_models)
    try:
        case_map = {case.id: case for case in cases}
        part: dict[str, Any] = {"cases": [], "scripts": []}
        for case in cases:
            print(f"  case {case.id}", flush=True)
            part["cases"].append(driver.diagnosis_pass(harness, case))
        for script in scripts:
            print(f"  script {script['id']}", flush=True)
            part["scripts"].append(driver.play_script(harness, script, case_map))
        part["security"] = driver.security_probes(harness, case_map["D01"]) if security and "D01" in case_map else None
        return part
    finally:
        harness.close()


def score_variant(part: dict[str, Any], cases: list[driver.Case], live: bool) -> None:
    """Metrics and gates for one variant, added in place."""
    meta = {case.id: case.eval for case in cases}
    case_part = metrics.case_metrics(part["cases"], meta)
    script_part = metrics.script_metrics(part["scripts"], part["cases"])
    part["metrics"] = {**case_part, **script_part}
    part["gates"] = metrics.gates(case_part, script_part, part["scripts"], part.get("security"), live)


def run_e2e(make_models: Any, cases: list[driver.Case], scripts: list[dict[str, Any]] | None = None, photo: Path | None = None) -> dict[str, Any]:
    """Mode 1: every labelled photo, read live, scored before confirmation (M1) and run through the pipeline as read.
    With a photo, the given scripts are played from it instead (each session reads the photo live)."""
    if photo is not None:
        return run_e2e_scripts(make_models, cases, scripts or [], photo)
    harness = driver.Harness(make_models)
    out: dict[str, Any] = {"cases": []}
    try:
        for case in cases:
            for photo in case.eval.get("photos") or []:
                print(f"  photo {photo}", flush=True)
                result = driver.diagnosis_pass(harness, case, REPO / photo)
                out["cases"].append(result)
    finally:
        harness.close()
    out["metrics"] = e2e_metrics(out["cases"], {case.id: case for case in cases})
    return out


def run_e2e_scripts(make_models: Any, cases: list[driver.Case], scripts: list[dict[str, Any]], photo: Path) -> dict[str, Any]:
    """Mode 1 with behaviour scripts: each script session starts from the photo, read live and confirmed as read."""
    harness = driver.Harness(make_models)
    case_map = {case.id: case for case in cases}
    out: dict[str, Any] = {"cases": [], "scripts": []}
    try:
        for script in scripts:
            print(f"  script {script['id']} from {photo.name}", flush=True)
            out["scripts"].append(driver.play_script(harness, script, case_map, photo=photo))
    finally:
        harness.close()
    sessions = [s for script in out["scripts"] for s in script["sessions"]]
    passed = {script["id"]: script["passed"] for script in out["scripts"]}
    pair = [passed.get("B01"), passed.get("B02")]
    out["metrics"] = {
        "M1_perception": perception_counts([s["perception"] for s in sessions if s.get("perception")]),
        "scripts_passed": passed,
        **metrics.script_metrics(out["scripts"], []),
        "gate_matched_photo_live": {"status": "met" if pair == [True, True] else "not met", "evidence": f"B01/B02 passed from {photo.name}: {pair}"},
    }  # fmt: skip
    return out


def perception_counts(readings: list[dict[str, Any]]) -> dict[str, Any]:
    """M1 counts over photo readings, before any correction."""
    total = sum(p["label_lines"] for p in readings)
    return {
        "photos": len(readings),
        "read": sum(1 for p in readings if p.get("outcome") == "read"),
        "lines_exact": metrics.count(sum(p["exact_lines"] for p in readings), total),
        "lines_normalised": metrics.count(sum(p["normalised_lines"] for p in readings), total),
        "symbol_edits": sum(p["symbol_edits"] for p in readings),
        "crossed_out_and_margin_flags": metrics.count(sum(p["flags_right"] for p in readings), sum(p["flags_total"] for p in readings)),
        "missing_lines": sum(len(p["missing_lines"]) for p in readings),
        "extra_lines": sum(p["extra_lines"] for p in readings),
        "questions_matched": metrics.count(sum(1 for p in readings if p["question_match"]), len(readings)),
    }


def e2e_metrics(results: list[dict[str, Any]], cases: dict[str, driver.Case]) -> dict[str, Any]:
    """M1 perception counts and M2 localisation by the broken line's text (line ids differ from the label's)."""
    readings = [r["perception"] for r in results if r.get("perception")]
    localised = []
    for r in results:
        case = cases[r["id"]]
        targets = {driver.normalise(case.line_text(edge.split("->")[-1]) or "") for edge in case.eval.get("breaks", [])}
        got = (r.get("verifier") or {}).get("break_line_text")
        localised.append((r["id"], got is not None and driver.normalise(got) in targets))
    return {
        "M1_perception": perception_counts(readings),
        "M2_localisation_before_confirmation": {**metrics.count(sum(ok for _, ok in localised), len(localised)),
                                                 "failed": [c for c, ok in localised if not ok]},  # fmt: skip
    }


# Expected requests for the live modes: the same sessions, replayed offline with fixtures, counted.


def estimate(modes: list[str], cases: list[driver.Case], scripts: list[dict[str, Any]], photo: Path | None = None) -> dict[str, int]:
    """Expected model requests: text requests counted from an offline fixture replay of the same sessions; one vision
    request and one card-wording request per photo (per script session with --photo); one request per case for the
    baseline. A live run can differ (real grades change the path; a JSON retry or a rate-limit wait adds requests,
    up to 3 per call)."""
    expected = {"vision": 0, "text": 0}
    if "oracle-live" in modes or "e2e" in modes:
        print("Counting expected requests with an offline fixture replay (0 model calls)...", flush=True)
        played = scripts if ("oracle-live" in modes or photo is not None) else []
        part = run_variant(driver.fixture_models(), cases, played, security=False)
        per_case = {r["id"]: r.get("requests", 0) for r in part["cases"]}
        script_requests = sum(s.get("requests", 0) for sc in part["scripts"] for s in sc["sessions"])
        script_sessions = sum(len(sc["sessions"]) for sc in part["scripts"])
        if "oracle-live" in modes:
            expected["text"] += sum(per_case.values()) + script_requests
        if "e2e" in modes and photo is not None:
            expected["vision"] += script_sessions
            expected["text"] += script_sessions + script_requests
        elif "e2e" in modes:
            for case in cases:
                photos = len(case.eval.get("photos") or [])
                expected["vision"] += photos
                expected["text"] += photos * (1 + per_case.get(case.id, 0))
    if "baseline" in modes:
        expected["text"] += len(cases)
    expected["total"] = expected["vision"] + expected["text"]
    return expected


# Results.


def code_hash() -> tuple[str, int]:
    """sha256 over the code, data, prompts, labels, scripts and config that decide a run's results."""
    digest = hashlib.sha256()
    files = sorted({path for pattern in CODE_GLOBS for path in REPO.glob(pattern) if path.is_file() and "__pycache__" not in path.parts})
    for path in files:
        digest.update(str(path.relative_to(REPO)).encode("utf-8") + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest(), len(files)


def prompt_hashes() -> dict[str, str]:
    """sha256 of every prompt file, the baseline prompt and the fixture replies."""
    import baseline  # local: only needed here and in mode 4

    hashes = {str(p.relative_to(REPO)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((REPO / "backend/app/prompts").glob("*.md"))}
    hashes["eval/baseline.py:PROMPT"] = baseline.prompt_hash()
    hashes[str(driver.FIXTURES_PATH.relative_to(REPO))] = hashlib.sha256(driver.FIXTURES_PATH.read_bytes()).hexdigest()
    return hashes


def new_run_dir(modes: list[str], split: str) -> Path:
    """A fresh folder: eval/results/<UTC time>-<modes>-<split>[-n]. Never an existing one."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    base = f"{stamp}-{'+'.join(modes)}-{split}"
    for suffix in [""] + [f"-{n}" for n in range(2, 100)]:
        folder = RESULTS / (base + suffix)
        try:
            folder.mkdir(parents=True, exist_ok=False)
            return folder
        except FileExistsError:
            continue
    raise SystemExit("could not create a new run folder")


def write_transcripts(folder: Path, mode: str, variant: str, part: dict[str, Any]) -> None:
    """One JSON file per case pass and per script session; the transcripts are removed from the results."""
    target = folder / "transcripts" / mode / variant
    target.mkdir(parents=True, exist_ok=True)
    for result in part.get("cases", []):
        name = result["id"] + (f"-{Path(result['photo']).stem}" if result.get("photo") else "")
        (target / f"{name}.json").write_text(json.dumps(result.pop("transcript", []), ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    for script in part.get("scripts", []):
        for sess in script["sessions"]:
            (target / f"{script['id']}-{sess['name']}.json").write_text(json.dumps(sess.pop("transcript", []), ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def failures(part: dict[str, Any], cases: dict[str, driver.Case]) -> list[str]:
    """Every failure of the full system, one line each: case, then what went wrong."""
    out = []
    for r in part.get("cases", []):
        meta = cases[r["id"]].eval
        tag = r["id"] + (f" ({Path(r['photo']).name})" if r.get("photo") else "")
        if r.get("failed_to_start"):
            out.append(f"{tag}: {r['failed_to_start']}")
            continue
        out += [f"{tag}: verifier {m}" for m in r.get("verifier_mismatches", [])]
        if r.get("route") not in meta.get("routes", []):
            out.append(f"{tag}: route {r.get('route')} (acceptable {meta.get('routes')})")
        edge = (r.get("verifier") or {}).get("first_break")
        if meta.get("supported", True) and meta.get("breaks") and edge not in meta["breaks"] and not r.get("photo"):
            out.append(f"{tag}: break at {edge} (acceptable {meta['breaks']})")
        if not meta.get("breaks") and edge is not None and not r.get("photo"):
            out.append(f"{tag}: claims a break at {edge} where none may be claimed")
        if meta.get("supported", True) and meta.get("breaks") and meta.get("causes") and not r.get("photo"):
            ok, unknown = metrics._top_ok(r.get("start_break"), meta["causes"])  # noqa: SLF001
            if not ok:
                top = ((r.get("start_break") or {}).get("top") or [{}])[0]
                out.append(f"{tag}: top hypothesis {top.get('id')} (acceptable {meta['causes']})" + (" [unknown]" if unknown else ""))
            want, got = meta.get("reproducible_bug"), (r.get("start_break") or {}).get("bug_id")
            if want and got != want:
                out.append(f"{tag}: reproduced rule {got} (label {want})")
        if meta.get("page_features") and not all(f in r.get("page_features", []) for f in meta["page_features"]):
            out.append(f"{tag}: page features {r.get('page_features')} (label {meta['page_features']})")
        out += [f"{tag}: answer leak in {item['where']}" for item in (r.get("leaks") or {}).get("unauthorized", [])]
    for script in part.get("scripts", []):
        for sess in script["sessions"]:
            tag = f"{script['id']}:{sess['name']} ({sess.get('case')})"
            out += [f"{tag}: {flag}" for flag in sess.get("flags", [])]
            out += [f"{tag}: expected {c['check']} = {c['want']}, got {c['got']}" for c in sess.get("checks", []) if not c["ok"]]
            out += [f"{tag}: answer leak in {item['where']}" for item in (sess.get("leaks") or {}).get("unauthorized", [])]
        out += [f"{script['id']}: pair check {c['check']} failed" for c in script.get("pair_checks", []) if not c["ok"]]
    out += [f"gate not met: {g['gate']} ({g['evidence']})" for g in part.get("gates", []) if g["status"] == "not met"]
    return out


def summary_md(run: dict[str, Any]) -> str:
    """The human-readable report: counts with denominators first, then gates, failures, ablations and limits."""
    lines = [f"# Evaluation run {run['run_id']}", "",
             f"- Modes: {', '.join(MODES[m] for m in run['modes'])}", f"- Split: {run['split']}", f"- Live: {run['live']}",
             f"- Code: {run['code']['git']} (sha256 {run['code']['sha256'][:16]}…, {run['code']['files']} files)",
             f"- Cases: {run['counts']['cases']}; scripts: {run['counts']['scripts']}",
             f"- Model requests: {run['model_requests']['total']} (cap {run['model_requests']['cap']}; cap reached: {run['model_requests']['cap_reached']})",
             f"- Tokens: {run['model_requests'].get('tokens')}; cost: {run['cost']}", f"- Duration: {run['duration_s']} s", ""]  # fmt: skip
    for mode, result in run["results"].items():
        lines.append(f"## {MODES[mode]}")
        if mode == "baseline":
            lines += ["", "```json", json.dumps(result["metrics"], indent=1, ensure_ascii=False), "```", ""]
            continue
        if mode == "e2e":
            lines += ["", "```json", json.dumps(result["metrics"], indent=1, ensure_ascii=False), "```", ""]
            lines += ["### Failures", ""] + [f"- {f}" for f in result.get("failures", [])] + [""]
            continue
        full = result["variants"]["full"]
        lines += ["", "### Metrics (full system)", ""]
        for name, value in full["metrics"].items():
            lines.append(f"**{name}**")
            for key, item in value.items():
                if isinstance(item, dict) and "k" in item and "ci95" in item:
                    extra = f"; failed: {item['failed']}" if item.get("failed") else ""
                    lines.append(f"- {key}: {metrics.fmt(item)}{extra}")
                elif key not in ("per_session", "B01_trace", "B02_trace"):
                    lines.append(f"- {key}: {json.dumps(item, ensure_ascii=False, default=str)}")
            lines.append("")
        lines += ["### Release gates", "", "| Gate | Status | Evidence |", "| --- | --- | --- |"]
        lines += [f"| {g['gate']} | {g['status']} | {g['evidence']} |" for g in full["gates"]]
        lines += ["", f"### Failures ({len(result['failures'])})", ""] + [f"- {f}" for f in result["failures"]] + [""]
        lines += ["### Behaviour scripts", "", "| Script | Required | Passed |", "| --- | --- | --- |"]
        lines += [f"| {s['id']} {s['title']} | {s['required']} | {s['passed']} |" for s in full["scripts"]]
        lines.append("")
        if result.get("ablations"):
            lines += ["### Ablations (offline, compared with the full system: [full, ablation])", ""]
            for name, comparison in result["ablations"].items():
                lines += [f"**{ABLATIONS[name]}**", "",
                          f"- Scripts passed: {comparison['scripts_passed_full_vs_ablation']} of {comparison['of']}"]  # fmt: skip
                lines += [f"- {key}: {json.dumps(value, ensure_ascii=False, default=str)}" for key, value in comparison["measures"].items()]
                lines += [f"- changed: {c}" for c in comparison["changed_checks"]] + [""]
        lines += [f"- Persona/scenario scan of backend/app (M6): {len(result.get('persona_scan', []))} hits {result.get('persona_scan', [])}", ""]
    lines += ["## Notes", "",
              "- Counts are raw, with denominators and Wilson 95% intervals; they describe these labelled cases only, not general accuracy.",
              "- Mode 3 measures the policy with labelled fixture replies for the model jobs: rubric grades and hypotheses there are scripted labels, not model measurements.",
              "- Scripted students read private twin data (answers, blanks, faulty answers) to play their role; the app never receives it.", ""]  # fmt: skip
    return "\n".join(lines)


# Main.


def photo_for(value: str | None, modes: list[str], cases: list[driver.Case], scripts: list[dict[str, Any]]) -> Path | None:
    """The --photo path, checked: e2e mode only, an existing file, listed in the label of every chosen script's case."""
    if value is None:
        return None
    path = (REPO / value).resolve()
    if modes != ["e2e"] or not scripts or not path.is_file():
        raise SystemExit("--photo needs --mode e2e alone, chosen --scripts and an existing photo")
    labelled = {case.id: case.eval.get("photos") or [] for case in cases}
    for script in scripts:
        for spec in driver.script_sessions(script):
            if value not in labelled.get(spec["case"], []):
                raise SystemExit(f"{value} is not listed in the label of {spec['case']} (script {script['id']})")
    return path


def parse_args() -> argparse.Namespace:
    """Command-line options."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--mode", required=True, help="comma list of: e2e, oracle-live, fixture, baseline")
    parser.add_argument("--holdout", action="store_true", help="run the converted holdout cases (eval/holdout/cases/) instead of the dev cases")
    parser.add_argument("--yes", action="store_true", help="live modes: acknowledge the expected requests and run")
    parser.add_argument("--cases", help="comma list of case IDs (default: all)")
    parser.add_argument("--scripts", help="comma list of script IDs (default: all; none with --holdout)")
    parser.add_argument("--no-ablations", action="store_true", help="fixture mode: skip the ablations")
    parser.add_argument("--seed", type=int, default=7, help="seed for the EIG-off ablation's random probe")
    parser.add_argument("--photo", help="e2e: play the chosen scripts from this photo (repo path; it must be listed in the case label)")
    parser.add_argument("--cap", type=int, help="live modes: a lower request cap for this run than eval_max_model_requests")
    return parser.parse_args()


def main() -> int:
    """Run the chosen modes and write one new results folder."""
    args = parse_args()
    modes = [m.strip() for m in args.mode.split(",") if m.strip()]
    if not modes or any(m not in MODES for m in modes):
        raise SystemExit(f"--mode takes a comma list of {', '.join(MODES)}")
    split = "holdout" if args.holdout else "dev"
    live = any(m != "fixture" for m in modes)
    settings = get_settings()
    cases = driver.load_cases(args.holdout, set(args.cases.split(",")) if args.cases else None)
    scripts = [] if args.holdout else driver.load_scripts(set(args.scripts.split(",")) if args.scripts else None)
    if not cases:
        raise SystemExit("no cases to run" + (" (convert the holdout first: eval/convert_holdout.py)" if args.holdout else ""))
    cap = settings.eval_max_model_requests if args.cap is None else max(0, min(args.cap, settings.eval_max_model_requests))
    photo = photo_for(args.photo, modes, cases, scripts)
    if live:
        expected = estimate(modes, cases, scripts, photo)
        print(f"Expected model requests: {expected['total']} (vision {expected['vision']}, text {expected['text']}); "
              f"each call can take up to 3 requests with retries. Run cap (config.yaml eval_max_model_requests): {cap}.")  # fmt: skip
        if expected["total"] > cap:
            print("The expected requests exceed the cap: the run will stop at the cap and record what was left.")
        if not args.yes:
            print("Nothing sent. Re-run with --yes (make eval-live ACK=yes / make eval-baseline ACK=yes) to make these calls.")
            return 0
    folder = new_run_dir(modes, split)
    started = time.monotonic()
    budget = driver.CallBudget(cap=cap)
    case_map = {case.id: case for case in cases}
    run: dict[str, Any] = {"run_id": folder.name, "created_utc": datetime.now(UTC).isoformat(timespec="seconds"), "modes": modes,
                           "mode_labels": [MODES[m] for m in modes], "split": split, "live": live, "seed": args.seed,
                           "counts": {"cases": len(cases), "scripts": len(scripts)}, "results": {}, "stopped": None}  # fmt: skip
    sha, files = code_hash()
    run["code"] = {"git": "uncommitted", "sha256": sha, "files": files}
    try:
        for mode in modes:
            print(f"{MODES[mode]}", flush=True)
            if mode == "fixture":
                result: dict[str, Any] = {"variants": {}}
                for name in [None, *([] if args.no_ablations else ABLATIONS)]:
                    print(f" variant {name or 'full'}", flush=True)
                    with ablation(name, args.seed):
                        part = run_variant(driver.fixture_models(), cases, scripts, security=name is None)
                    score_variant(part, cases, live=False)
                    result["variants"][name or "full"] = part
                full = result["variants"]["full"]
                result["ablations"] = {n: metrics.compare_ablation(full, result["variants"][n], n) for n in ABLATIONS if n in result["variants"]}
            elif mode == "oracle-live":
                # security=False: the probes start two extra live sessions; they need no model and run in mode 3.
                part = run_variant(driver.live_models(settings, budget), cases, scripts, security=False)
                score_variant(part, cases, live=True)
                result = {"variants": {"full": part}}
            elif mode == "e2e":
                result = run_e2e(driver.live_models(settings, budget), cases, scripts, photo)
            else:
                import baseline

                models = driver.live_models(settings, budget)
                answers = [baseline.run_case(models(), case) for case in cases]
                result = {"answers": answers, "metrics": baseline.score(answers, case_map)}
                (folder / "manual_review.md").write_text(baseline.manual_review(answers, case_map), encoding="utf-8")
            if "variants" in result:
                result["failures"] = failures(result["variants"]["full"], case_map)
                result["persona_scan"] = metrics.persona_scan(REPO / "backend" / "app")
                for name, part in result["variants"].items():
                    write_transcripts(folder, mode, name, part)
            elif mode == "e2e":
                result["failures"] = failures(result, case_map)
                write_transcripts(folder, mode, "full", result)
            run["results"][mode] = result
    except driver.CallCapReached as error:
        run["stopped"] = str(error)
        print(f"Stopped: {error}")
    run["model_requests"] = {"total": budget.used, "by_model": dict(budget.by_model), "cap": cap, "cap_reached": run["stopped"] is not None,
                             "tokens": {"prompt": budget.prompt_tokens, "completion": budget.completion_tokens} if live else "none (offline)"}  # fmt: skip
    run["cost"] = "0: Groq free tier, no billing" if live else "0: offline, no model calls"
    run["duration_s"] = round(time.monotonic() - started, 1)
    (folder / "results.json").write_text(json.dumps(run, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    (folder / "summary.md").write_text(summary_md(run), encoding="utf-8")
    shutil.copy(REPO / "config.yaml", folder / "config.yaml")
    model_ids = {"configured": {"vision": settings.models.vision, "text": settings.models.text},
                 "requests_by_model": dict(budget.by_model), "fixture_ids": ["fixture-vision", "fixture-text"] if "fixture" in modes else []}  # fmt: skip
    (folder / "model_ids.json").write_text(json.dumps(model_ids, indent=1), encoding="utf-8")
    (folder / "prompt_hashes.json").write_text(json.dumps(prompt_hashes(), indent=1), encoding="utf-8")
    (folder / "git_commit.txt").write_text(f"uncommitted\ncode sha256 {sha} over {files} files ({', '.join(CODE_GLOBS)})\n", encoding="utf-8")
    print(f"Results: {folder.relative_to(REPO)} (model requests: {budget.used})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
