# CLAUDE.md

Standing instructions for building **Galti Se Seekho** version 1. Read this at the start of every session.

## What we are building

A web prototype for a Class 10 maths take-home. A student uploads a photo of a question and their attempt. The app reads the notebook, checks the maths, shows a Thinking Map of the student's steps, finds the first real break, helps the student find and repair it, rebuilds the solution from the last safe step, checks a twin problem, and ends with a Thinking Diff card. The same interface serves every student; an evidence-driven Grip score changes how much help is given, never a label.

## Sources of truth

1. `IMPLEMENTATION.md`: the full specification. Follow it.
2. `notes/decisions.md`: decisions made after the specification. Where they differ, decisions win.
3. This file: how to work.

If something isn't covered by these, or you want to deviate in any way, small or large, stop and ask. Never decide silently.

## How to work

- One milestone per task. Build only what the current task asks. Don't start the next milestone.
- Version 1 first: the simplest implementation that meets the milestone's exit gate. No extra features, abstractions, config options or polish beyond the specification.
- Run only the tests and checks the milestone needs. No exploratory, adversarial, load or repeated runs. No long-running loops.
- Live model calls only when the task says so. Unit tests use fixtures, never the live API. Groq allows about 100 requests a day and 8K tokens a minute per model: count every call and report the count.
- Don't commit, push, create branches, change git config, install global tools, add paid services or spend money. Propose a commit message instead.
- Add only the dependencies the task needs, with pinned versions. Ask before adding anything else.
- Never put people's names in code, comments, docs, logs, UI text, fixtures or commit messages.
- Never put secrets in code or the repo. Keys come from `.env` (git-ignored); `.env.example` has placeholders only.
- Don't spawn reviewer agents or sub-agents, and don't run self-review loops, unless the task asks. Check your work by running the milestone's tests once.

## End of every task: report, log, stop

1. A short report: files created or changed, commands run with a summary of their actual output, tests passed and failed, live model calls made, anything that didn't work, proposed deviations, open questions.
2. Append an entry to `notes/build_log.md`: hypothesis, what was built, tests actually run, failures, changes and why.
3. Stop and wait for review.

## Code style

- Simple and readable over clever. Small functions with clear names. Type hints in Python; types in TypeScript.
- **Every file starts with a docstring or header comment** saying what the file does, which part of the pipeline it belongs to (perception, maths, graph, diagnosis, tutoring, safety, API, UI, eval) and what it talks to.
- Every function and class has a one-line docstring. Comment the non-obvious steps: say why, not what.
- Frontend: React state and one small API client. No state library, no UI kit beyond Tailwind.

## Folder structure (confirmed: flattened)

Create a file only when a milestone needs it.

```text
galti-se-seekho/
  CLAUDE.md  IMPLEMENTATION.md  README.md  Makefile  .env.example  .gitignore  config.yaml
  notes/        decisions.md  build_log.md
  backend/
    requirements.txt
    app/
      main.py        API routes
      config.py      loads config.yaml and .env
      schemas.py     typed models
      session.py     session store and event reducer
      reader.py      photo -> transcription
      parser.py      safe maths parser
      worker.py      bounded worker
      reference.py   independent reference, AP and probability checks
      verify.py      MathContext, step checks, statuses, last safe checkpoint, final-answer check
      graph.py       Thinking Map, revisions, replay
      diagnosis.py   break address, hypotheses, executable bugs, EIG probes
      bugs.py        handwritten executable bugs and counterexamples
      tutor.py       Grip, help ladder, policy, transfer, rubric, card
      twins.py       twin problems: worked, faded, diagnostic and practice
      rubric.py      explanation rubric and resolution outcome
      guards.py      answer-leak, distress, injection
      llm.py         model adapter
      prompts/       *.md
    data/          misconceptions.yaml  prerequisites.yaml  templates.yaml
    tests/         fixtures/
  frontend/src/
    main.tsx  App.tsx  api.ts  i18n.ts
    screens/       Upload.tsx  Confirm.tsx  Session.tsx  Card.tsx
    components/    ThinkingMap.tsx  BreakSheet.tsx  MathInput.tsx  ThinkingDiff.tsx  Inspector.tsx  Visuals.tsx
  eval/          cases/  scripts/  run_eval.py  results/
  demo/          photos/  shot_list.md
```

## Models (confirmed)

- Provider: Groq, through the official `groq` Python SDK. Open-weight models only.
- Photo reading: `qwen/qwen3.8-27b` (vision; a preview model that can be withdrawn at short notice).
- Interpretations, hypotheses, probes, explanation scoring: `openai/gpt-oss-120b`.
- Per-turn wording: bilingual templates in `backend/data/templates.yaml`. No model call.
- All model access goes through `llm.py`. Model IDs live in `config.yaml`.
- If a model is unavailable or rate-limited, report it. Don't switch models or providers without approval.

## Rules from the specification to keep in mind every milestone

- "The graph is the UI projection of session state. The controller owns transitions. Model outputs are proposals, never direct state mutations."
- "Never pass arbitrary model/student strings directly to Python `eval`, SymPy `sympify` or `parse_expr` with unrestricted namespaces; some parsers execute code."
- "Server stores independent reference and answer keys privately. Normal student DTO never serializes them or future replay branches, and inspector production output redacts them."
- "Recompute after every substantive response; never hardcode a scenario ID, student name or image hash into routing."
- "Python functions are handwritten/reviewed; never execute LLM-generated code."
- "Numerical sampling may find a counterexample but never establishes equality."

## UI and design

The product must look and feel like something that could ship: clean, calm, pretty, and easy for anyone to use the first time. Very few words on screen. One action at a time. No clutter.

- Name and tagline: Galti Se Seekho. "Find the turn. Fix the thought. Try again."
- "Use a warm light paper background, deep slate text, restrained indigo for actions, muted amber for a turning point, teal for verified repair, grey for carried-forward/unverified. Do not use colour alone. Icons plus text and line styles carry meaning."
- "No mascots, scores or progress pressure."
- "44px touch targets, keyboard navigation, labelled controls, focus management, reduced-motion preference, responsive typography and horizontally scrollable long equations rather than clipping."
- Mobile-first: one vertical column, bottom sheets. Desktop: question rail on the left, Thinking Map in the centre, optional inspector drawer on the right.
- Define colours, spacing and type once as Tailwind theme tokens and reuse them everywhere.
- KaTeX for maths, with trust disabled.
