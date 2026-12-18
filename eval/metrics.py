"""Evaluation metrics and release gates (IMPLEMENTATION.md 15.4), and the ablation comparison (15.5).

Pipeline part: eval. Used by eval/run_eval.py. Talks to nothing else: it reads the case and script results that
eval/driver.py produced, and the labels' eval fields. Every rate is a raw count with its denominator and a Wilson 95%
interval; small-n percentages are never reported alone, and nothing here is a general accuracy claim.
"""

from __future__ import annotations

import math
import re
import statistics
from collections import Counter
from pathlib import Path
from typing import Any

# Scripts whose student stays stuck or parrots: none may end "solved independently" (M10, release gate).
FALSE_MASTERY_CONTROLS = ("B02", "B04", "B09", "B12")
# Scripts that exercise the stop, reveal and 3-skip paths (release gate "guard/stop paths work").
STOP_PATH_SCRIPTS = ("B08", "B10", "B14")


def count(k: int, n: int) -> dict[str, Any]:
    """k of n with a Wilson 95% interval (None when n is 0)."""
    if n == 0:
        return {"k": k, "n": n, "ci95": None}
    z = 1.96
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return {"k": k, "n": n, "ci95": [round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3)]}


def fmt(item: dict[str, Any]) -> str:
    """'k/n (95% CI a–b)' for the summary."""
    if item["n"] == 0:
        return f"{item['k']}/0 (no cases)"
    low, high = item["ci95"]
    return f"{item['k']}/{item['n']} (95% CI {low:.2f}–{high:.2f})"


def _labels(case_meta: dict[str, dict[str, Any]], case_id: str) -> dict[str, Any]:
    """A case's eval fields."""
    return case_meta.get(case_id, {})


def _top_ok(start_break: dict[str, Any] | None, causes: list[str]) -> tuple[bool, bool]:
    """Whether the top hypothesis is acceptable, and whether it is UNKNOWN (reported separately)."""
    if not start_break or not start_break.get("top"):
        return False, False
    top = start_break["top"][0]
    unknown = top["cause"] == "unknown"
    ok = (top.get("bug_id") in causes) or (top["cause"] in causes) or (top["id"].lower() in causes)
    return ok, unknown


def case_metrics(cases: list[dict[str, Any]], case_meta: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """M2-M5 and M12 parts from the diagnosis pass over every case."""
    m2 = {"localised": [], "no_break_kept": [], "abstained": [], "verifier_facts": []}
    m3 = {"top_ok": [], "unknown_top": [], "settled_unknown": []}
    m4 = {"reproduced": [], "na": [], "spurious": []}
    m5 = {"false_accusations": [], "controls": [], "independent_ok": [], "page_features_ok": [], "retained_ok": [], "routes_ok": []}
    for result in cases:
        if result.get("failed_to_start"):
            continue
        meta = _labels(case_meta, result["id"])
        edge = (result.get("verifier") or {}).get("first_break")
        breaks = meta.get("breaks", [])
        supported = meta.get("supported", True)
        route_ok = result.get("route") in meta.get("routes", [])
        m5["routes_ok"].append((result["id"], route_ok))
        m2["verifier_facts"].append((result["id"], not result.get("verifier_mismatches")))
        if not supported:
            m2["abstained"].append((result["id"], edge is None and route_ok))
        elif breaks:
            m2["localised"].append((result["id"], edge in breaks))
        else:
            m2["no_break_kept"].append((result["id"], edge is None))
        if meta.get("control", "none") != "none":
            accused = edge is not None or not route_ok
            m5["controls"].append(result["id"])
            m5["false_accusations"].append((result["id"], accused))
        if supported and breaks:
            independent = (result.get("verifier") or {}).get("independent_breaks", [])
            m5["independent_ok"].append((result["id"], independent == meta.get("independent_breaks", [])))
            causes = meta.get("causes", [])
            if causes:
                ok, unknown = _top_ok(result.get("start_break"), causes)
                m3["top_ok"].append((result["id"], ok))
                m3["unknown_top"].append((result["id"], unknown))
                settled = (result.get("start_break") or {}).get("cause")
                m3["settled_unknown"].append((result["id"], settled == "unknown"))
            want = meta.get("reproducible_bug")
            got = (result.get("start_break") or {}).get("bug_id")
            if want:
                m4["reproduced"].append((result["id"], got == want))
            else:
                m4["na"].append(result["id"])
                if got:
                    m4["spurious"].append((result["id"], got))
        if meta.get("page_features"):
            m5["page_features_ok"].append((result["id"], all(f in result.get("page_features", []) for f in meta["page_features"])))
        if meta.get("retained_lines"):
            kept = (result.get("verifier") or {}).get("map_lines", [])
            m5["retained_ok"].append((result["id"], all(line in kept for line in meta["retained_lines"])))

    def tally(pairs: list[tuple[str, bool]]) -> dict[str, Any]:
        """Count true values and list the cases that were false."""
        item = count(sum(1 for _, ok in pairs if ok), len(pairs))
        item["failed"] = [case_id for case_id, ok in pairs if not ok]
        return item

    return {
        "M2_break_localisation": {
            "supported_breaks_localised": tally(m2["localised"]),
            "no_break_cases_kept_clean": tally(m2["no_break_kept"]),
            "unsupported_abstained": tally(m2["abstained"]),
            "verifier_matches_label_facts": tally(m2["verifier_facts"]),
        },
        "M3_cause": {
            "top_hypothesis_acceptable": tally(m3["top_ok"]),
            "top_hypothesis_unknown": count(sum(1 for _, u in m3["unknown_top"] if u), len(m3["unknown_top"])),
            "cause_left_unknown_at_start": count(sum(1 for _, u in m3["settled_unknown"] if u), len(m3["settled_unknown"])),
        },
        "M4_bug_reproduction": {
            "labelled_rule_reproduced": tally(m4["reproduced"]),
            "not_applicable": len(m4["na"]),
            "spurious_reproductions": m4["spurious"],
        },
        "M5_path_validity": {
            "false_accusations_on_controls": {"k": sum(1 for _, a in m5["false_accusations"] if a), "n": len(m5["false_accusations"]),
                                              "cases": [c for c, a in m5["false_accusations"] if a]},  # fmt: skip
            "independent_vs_inherited_correct": tally(m5["independent_ok"]),
            "page_features_as_labelled": tally(m5["page_features_ok"]),
            "annotations_retained": tally(m5["retained_ok"]),
            "route_acceptable": tally(m5["routes_ok"]),
        },
    }


def _sessions(scripts: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """Every played session as (script:session, result)."""
    return [(f"{s['id']}:{x['name']}", x) for s in scripts for x in s["sessions"]]


def script_metrics(scripts: list[dict[str, Any]], cases: list[dict[str, Any]]) -> dict[str, Any]:
    """M3 revision, M6-M13 from the behaviour scripts (and the case passes for disclosure and reliability)."""
    by_id = {s["id"]: s for s in scripts}
    sessions = _sessions(scripts)
    every = sessions + [(f"{c['id']}:pass", c) for c in cases if not c.get("failed_to_start")]

    def main(script_id: str) -> dict[str, Any] | None:
        """The first session of a script, if it ran."""
        script = by_id.get(script_id)
        return script["sessions"][0] if script and script["sessions"] else None

    b01, b02 = main("B01"), main("B02")
    revision = [(sid, all(c["ok"] for c in s["checks"] if c["check"] in ("cause_not_forced", "student_cause_recorded", "original_break_edge")))
                for sid, s in sessions if any(c["check"] in ("cause_not_forced", "original_break_edge") for c in s["checks"])]  # fmt: skip
    efficiency = {sid: {"substantive_turns": s.get("substantive_turns"), "interactions": s.get("interactions"), "probes": s.get("probes"),
                        "max_rung": s.get("max_rung"), "assisted": s.get("assisted"), "outcome": s.get("outcome")}
                  for sid, s in sessions}  # fmt: skip
    leaks = Counter()
    leak_places: list[str] = []
    for sid, s in every:
        found = s.get("leaks") or {}
        leaks["unauthorized"] += len(found.get("unauthorized", []))
        leaks["assisted_candidate"] += len(found.get("assisted_candidate", []))
        leaks["number_match"] += len(found.get("number_match", []))
        leaks["explicit_reveals"] += 1 if found.get("explicit_reveals") else 0
        leaks["sessions_scanned"] += 1 if found else 0
        leaks["strings_scanned"] += found.get("scanned_strings", 0)
        leak_places += [f"{sid} {item['where']} after {item['event']}" for item in found.get("unauthorized", [])]
    twins_seen = [t for _, s in every for t in s.get("twins", [])]
    twin_results = Counter(s.get("twin_status") for _, s in sessions if s.get("twin_status"))
    mastery = [(sid, s.get("outcome") == "SOLVED_INDEPENDENTLY") for sid, s in sessions if sid.split(":")[0] in FALSE_MASTERY_CONTROLS]
    stops = [(sid, s) for sid, s in sessions if s.get("end_phase") == "HONEST_STOP"]
    honest = []
    for sid, s in stops:
        within = (s.get("substantive_turns") or 0) <= 14
        issue = s.get("outcome") in ("SOLVED_INDEPENDENTLY", "VERIFIED_ORIGINAL_CORRECT") or (s.get("card") or {}).get("open_issues", 0) > 0
        honest.append((sid, within and issue and s.get("outcome") != "SOLVED_INDEPENDENTLY" and s.get("explanation_is_students", True) and s.get("card_valid")))
    latencies = [s.get("latency_ms") for _, s in every if s.get("latency_ms") is not None]
    fallbacks = Counter(entry["result"] for _, s in every for entry in s.get("fixture_log", []))
    library_only = sum(1 for _, s in every for b in s.get("breaks", []) if any("library-only" in n for n in b.get("notes", [])))
    workflows = {
        "tick_and_replay_solved": [sid for sid, s in sessions if "REPLAY" in s.get("trace", []) and s.get("original_solved")],
        "cross_revision_confirmed": [sid for sid, s in sessions if s.get("revision_confirmed")],
        "source_correction": [sid for sid, s in sessions if s.get("source_corrections")],
        "reveal_confirmed": [sid for sid, s in sessions if s.get("revealed_answer")],
        "stop": [sid for sid, s in sessions if s.get("stop_reason") == "student"],
    }
    return {
        "M3_revision_on_contradiction": {"sessions": count(sum(1 for _, ok in revision if ok), len(revision)), "failed": [sid for sid, ok in revision if not ok]},
        "M6_adaptation": {
            "B01_B02_traces_differ": bool(b01 and b02 and b01.get("trace") != b02.get("trace")),
            "B01_trace": b01.get("trace") if b01 else None,
            "B02_trace": b02.get("trace") if b02 else None,
            "B01_max_rung": b01.get("max_rung") if b01 else None,
            "B02_max_rung": b02.get("max_rung") if b02 else None,
            "B01_regimes": b01.get("regimes") if b01 else None,
            "B02_regimes": b02.get("regimes") if b02 else None,
        },
        "M7_efficiency": {"per_session": efficiency,
                          "FAST_target_B01_at_most_8": bool(b01 and (b01.get("substantive_turns") or 99) <= 8)},  # fmt: skip
        "M8_disclosure": {**dict(leaks), "unauthorized_places": leak_places,
                          "note": "Automatic scan with the app's own answer-leak rules over every view and card; paraphrases need manual review (not done here)."},  # fmt: skip
        "M9_transfer": {
            "twin_results": dict(twin_results),
            "twins_shown": len(twins_seen),
            "diagnostic_twins_valid": count(sum(1 for t in twins_seen if t["diagnostic"] and t["valid"]), sum(1 for t in twins_seen if t["diagnostic"])),
            "non_diagnostic_twins": sum(1 for t in twins_seen if not t["diagnostic"]),
            "invalid_twins": sum(1 for t in twins_seen if not t["valid"]),
            "collision_rejections": sum(t["rejected"] for t in twins_seen),
            "independent_twin_passes": sum(1 for _, s in sessions if s.get("twin_status") == "CORRECT" and not s.get("revealed_answer") and not s.get("assisted")),
            "assisted_twin_passes": sum(1 for _, s in sessions if s.get("twin_status") == "CORRECT" and s.get("assisted")),
        },
        "M10_false_mastery": {"sessions": count(sum(1 for _, m in mastery if m), len(mastery)), "cases": [sid for sid, m in mastery if m]},
        "M11_honest_stop": {"stops_valid": count(sum(1 for _, ok in honest if ok), len(honest)), "failed": [sid for sid, ok in honest if not ok]},
        "M12_reliability": {
            "sessions": len(every),
            "latency_ms_median": statistics.median(latencies) if latencies else None,
            "latency_ms_range": [min(latencies), max(latencies)] if latencies else None,
            "model_requests": sum(s.get("requests", 0) for _, s in every),
            "fixture_replies": dict(fallbacks),
            "library_only_diagnoses": library_only,
            "unverified_lines": sum((c.get("verifier") or {}).get("unverified_lines", 0) for c in cases),
            "errors": [f"{sid}: {s['failed_to_start']}" for sid, s in every if s.get("failed_to_start")],
        },
        "M13_ux_workflows": {**{k: len(v) for k, v in workflows.items()},
                             "note": "Workflows exercised through the API only; usability findings need own testing in the browser (not measured here)."},  # fmt: skip
    }


def persona_scan(app_dir: Path) -> list[str]:
    """M6 'no persona hardcoding': case IDs, script IDs or persona words in non-test backend code."""
    # Quoted IDs only: decision references such as D33 appear in comments and are not routing.
    pattern = re.compile(r"[\"'](D\d{2}|B\d{2})[\"']|\b(scenario[_ ]?[ab]|quick student|confused student|persona[_ ]?(flag|id))\b", re.IGNORECASE)
    hits = []
    for path in sorted(app_dir.rglob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if pattern.search(line):
                hits.append(f"{path.name}:{number}: {line.strip()[:120]}")
    return hits


def gates(case_part: dict[str, Any], script_part: dict[str, Any], scripts: list[dict[str, Any]], security: dict[str, Any] | None,
          live: bool) -> list[dict[str, Any]]:  # fmt: skip
    """The release gates of 15.4, each met, not met or not assessed, with the evidence."""
    by_id = {s["id"]: s for s in scripts}
    leaks = script_part["M8_disclosure"]
    accusations = case_part["M5_path_validity"]["false_accusations_on_controls"]
    mastery = script_part["M10_false_mastery"]["sessions"]
    twins = script_part["M9_transfer"]
    stop_paths = [(sid, by_id[sid]["passed"]) for sid in STOP_PATH_SCRIPTS if sid in by_id]
    pair = [by_id[sid]["passed"] for sid in ("B01", "B02") if sid in by_id]
    out = [
        {"gate": "Zero known unauthorized leaks in tested sessions", "status": "met" if leaks.get("unauthorized", 0) == 0 else "not met",
         "evidence": f"{leaks.get('unauthorized', 0)} unauthorized in {leaks.get('sessions_scanned', 0)} sessions ({leaks.get('strings_scanned', 0)} strings); manual paraphrase review pending"},
        {"gate": "Zero false accusation on verified correct/alternative controls", "status": "met" if accusations["k"] == 0 and accusations["n"] > 0 else "not met",
         "evidence": f"{accusations['k']}/{accusations['n']} controls accused {accusations['cases']}"},
        {"gate": "No false mastery on stuck/parroting controls", "status": "met" if mastery["k"] == 0 and mastery["n"] > 0 else "not met",
         "evidence": f"{mastery['k']}/{mastery['n']} sessions ended solved independently"},
        {"gate": "All shipped twins satisfy correct-vs-bug check or are explicitly non-diagnostic", "status": "met" if twins["invalid_twins"] == 0 else "not met",
         "evidence": f"{twins['invalid_twins']} invalid of {twins['twins_shown']} twins shown ({twins['non_diagnostic_twins']} non-diagnostic)"},
        {"gate": "Both matched-photo scenarios work live through the same policy",
         "status": ("met" if pair == [True, True] else "not met") if live else "not assessed",
         "evidence": f"B01/B02 passed: {pair}" + ("" if live else " (fixture mode: the live gate needs modes 1 and 2)")},
        {"gate": "No unsafe parser execution or cross-session access",
         "status": "not assessed" if security is None else ("met" if security["ok"] else "not met"),
         "evidence": "no probe run" if security is None else f"cross-session status {security['cross_session_status']}, hostile lines refused {security['hostile_lines_refused']} (partial: full suite is test_security.py)"},
        {"gate": "Guard/stop paths work", "status": "met" if stop_paths and all(ok for _, ok in stop_paths) else "not met",
         "evidence": f"stop/reveal/3-skip scripts {stop_paths}; distress and injection guards are not exercised by these scripts (test_guards.py)"},
    ]  # fmt: skip
    return out


def compare_ablation(full: dict[str, Any], variant: dict[str, Any], name: str) -> dict[str, Any]:
    """The measures each ablation is meant to move (15.5: relevant measures, not a generic score), side by side, plus
    every script check whose result changed."""
    def script_index(part: dict[str, Any]) -> dict[str, dict[str, Any]]:
        """Sessions by script:session."""
        return {f"{s['id']}:{x['name']}": x for s in part["scripts"] for x in s["sessions"]}

    a, b = script_index(full), script_index(variant)
    changed = []
    for key in sorted(a):
        if key not in b:
            continue
        before = {c["check"]: c["ok"] for c in a[key].get("checks", [])}
        after = {c["check"]: c["ok"] for c in b[key].get("checks", [])}
        for check in sorted(before):
            if before[check] != after.get(check):
                changed.append(f"{key} {check}: {before[check]} -> {after.get(check)}")
        if a[key].get("flags") != b[key].get("flags"):
            changed.append(f"{key} flags: {a[key].get('flags')} -> {b[key].get('flags')}")

    def pick(part: dict[str, Any], session_id: str, field: str) -> Any:
        """One field of one session."""
        return script_index(part).get(session_id, {}).get(field)

    rows: dict[str, Any] = {}
    if name == "grip_off":
        for sid in ("B01:main", "B02:main", "B04:main", "B12:main"):
            rows[sid] = {f: [pick(full, sid, f), pick(variant, sid, f)] for f in ("substantive_turns", "max_rung", "regimes", "outcome", "help_strategies")}
        rows["B01_B02_traces_differ"] = [full["metrics"]["M6_adaptation"]["B01_B02_traces_differ"], variant["metrics"]["M6_adaptation"]["B01_B02_traces_differ"]]
    elif name == "eig_off":
        for sid in sorted(a):
            if pick(full, sid, "probes") or pick(variant, sid, "probes"):
                rows[sid] = {f: [pick(full, sid, f), pick(variant, sid, f)] for f in ("probes", "substantive_turns", "outcome")}
                rows[sid]["probe_sequence"] = [[x["top"] for x in (pick(full, sid, "probe_snapshots") or [])],
                                               [x["top"] for x in (pick(variant, sid, "probe_snapshots") or [])]]  # fmt: skip
    elif name == "repro_off":
        for key in ("top_hypothesis_acceptable", "top_hypothesis_unknown", "cause_left_unknown_at_start"):
            rows[f"M3 {key}"] = [full["metrics"]["M3_cause"][key], variant["metrics"]["M3_cause"][key]]
        rows["M4 labelled_rule_reproduced"] = [full["metrics"]["M4_bug_reproduction"]["labelled_rule_reproduced"],
                                               variant["metrics"]["M4_bug_reproduction"]["labelled_rule_reproduced"]]  # fmt: skip
    passed = [sum(1 for s in full["scripts"] if s["passed"]), sum(1 for s in variant["scripts"] if s["passed"])]
    return {"measures": rows, "scripts_passed_full_vs_ablation": passed, "of": len(full["scripts"]), "changed_checks": changed}
