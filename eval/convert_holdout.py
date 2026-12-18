"""Convert the hand-written holdout (eval/holdout/holdout.md) into case labels for run_eval.py --holdout.

Pipeline part: eval. Run once, in the final frozen run only (decision D16: no build session opens eval/holdout/
before then). This file was written without reading holdout.md, so it states the format it expects and refuses
anything else rather than guessing:
- each case is one fenced ```yaml block in holdout.md, in the same format as eval/cases/*/label.yaml: id, question,
  lines (id, text, status, optional depends_on) and an eval block (domain, supported, control, breaks,
  independent_breaks, stages, causes, reproducible_bug, routes, rationale); an expected block is optional;
- text outside the fenced blocks is ignored.
Output: eval/holdout/cases/<id>/case.yaml (case.yaml, so backend/tests/test_verify.py never reads holdout cases).
Existing case files are never overwritten. Talks to nothing else; YAML is read with safe_load only.
Usage: backend/.venv/bin/python eval/convert_holdout.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
SOURCE = REPO / "eval" / "holdout" / "holdout.md"
TARGET = REPO / "eval" / "holdout" / "cases"
BLOCK = re.compile(r"```ya?ml\s*\n(.*?)```", re.DOTALL)
REQUIRED = ("id", "question", "lines", "eval")
REQUIRED_EVAL = ("supported", "control", "breaks", "causes", "routes")
STATUSES = {"active", "crossed_out", "margin"}


def problems_in(case: dict) -> list[str]:
    """What is missing or malformed in one case."""
    found = [f"missing {key}" for key in REQUIRED if key not in case]
    for line in case.get("lines") or []:
        if not {"id", "text", "status"} <= set(line) or line["status"] not in STATUSES:
            found.append(f"bad line {line}")
    found += [f"missing eval.{key}" for key in REQUIRED_EVAL if key not in (case.get("eval") or {})]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,20}", str(case.get("id", ""))):
        found.append("id must be 1-20 letters, digits, - or _")
    return found


def main() -> int:
    """Parse every block, check it, and write the cases; stop without writing anything if any block is bad."""
    if not SOURCE.exists():
        print(f"{SOURCE.relative_to(REPO)} not found.")
        return 1
    blocks = BLOCK.findall(SOURCE.read_text(encoding="utf-8"))
    if not blocks:
        print("No ```yaml blocks found. Expected one fenced yaml block per case, in the eval/cases label format (see this file's docstring).")
        return 1
    cases, errors = [], []
    for number, block in enumerate(blocks, start=1):
        try:
            case = yaml.safe_load(block)
        except yaml.YAMLError as error:
            errors.append(f"block {number}: not YAML ({error.__class__.__name__})")
            continue
        if not isinstance(case, dict):
            errors.append(f"block {number}: not a mapping")
            continue
        errors += [f"block {number} ({case.get('id')}): {problem}" for problem in problems_in(case)]
        cases.append(case)
    ids = [case.get("id") for case in cases]
    errors += [f"duplicate id {case_id}" for case_id in sorted({i for i in ids if ids.count(i) > 1})]
    clashes = [case_id for case_id in ids if (TARGET / str(case_id) / "case.yaml").exists()]
    errors += [f"{case_id} already converted (never overwritten)" for case_id in clashes]
    if errors:
        print("Nothing written:\n  " + "\n  ".join(errors))
        return 1
    for case in cases:
        folder = TARGET / case["id"]
        folder.mkdir(parents=True, exist_ok=False)
        header = (f"# Holdout case {case['id']}, converted from eval/holdout/holdout.md by eval/convert_holdout.py.\n"
                  "# Pipeline part: eval. Read by eval/run_eval.py --holdout only.\n")  # fmt: skip
        (folder / "case.yaml").write_text(header + yaml.safe_dump(case, allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(f"Wrote {len(cases)} holdout cases to {TARGET.relative_to(REPO)}/: {', '.join(ids)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
