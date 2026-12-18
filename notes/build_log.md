# Build log

Project notes (not pipeline code). One entry per milestone covering the hypothesis, what was built, tests actually run, failures, and changes with their reasons. Written at the end of each milestone and read during review and when writing the final README.

## M0: contract and setup (2026-12-17)

**Hypothesis.** A small, pinned skeleton is enough to meet the M0 exit gate ("`make dev` works; no secrets; actual model smoke test or documented blocker"). It needs:
- a FastAPI health route
- typed §13.3 schemas
- one Groq adapter
- a Vite + React + Tailwind upload screen that claims nothing it can't do yet

**What was built.**

- Root files:
  - `Makefile` with install, dev, test and smoke, plus the helpers dev-backend and dev-frontend that `make dev` runs in parallel.
  - `.gitignore`.
  - `.env.example`, with a placeholder only.
  - `config.yaml`, holding the D1 model IDs, a 30 s request timeout and `max_model_calls_per_session: 10` (D3).
  - A three-line `README.md`.
  - This log.
- Backend:
  - `requirements.txt` pins the nine requested packages.
  - `app/config.py` loads `config.yaml` and `.env`. The key is held as a secret value; only "configured or not" is exposed.
  - `app/main.py` serves `GET /api/health`, returning `{"status": "ok", "groq_key_configured": <bool>}`.
  - `app/schemas.py` holds Pydantic types for the §13.3 session: session, question, graph node, intent, maths status, active break, learner state and pending move. Unknown fields are rejected, and there is no logic.
  - `app/llm.py` is the provider interface (text or vision call, JSON-schema output, timeout) with a Groq implementation.
    - The SDK's hidden retries are off.
    - A call allows at most one re-ask after an invalid JSON reply and one wait on a 429 (using `retry-after`, up to 30 s), so it sends at most 3 requests.
    - Error messages never include model or student text.
  - `smoke.py` (`make smoke`):
    - one text call to `openai/gpt-oss-120b` for a tiny JSON object
    - one vision call to `qwen/qwen3.8-27b` on a Pillow-drawn PNG of `x^2 = 6x`
    - It prints the model ID, latency and result, or a blocker line. Retries are off, so it makes at most 2 requests. With no key it makes none and exits with code 2.
  - Tests: `tests/test_health.py` (4 tests), `tests/test_schemas.py` (15 tests) and the fixture `tests/fixtures/session_canonical.json`.
- Frontend:
  - Vite 8, React 19, TypeScript 7 and Tailwind 4, with exact pins and `package-lock.json`.
  - Colour, spacing and type tokens are defined once in `src/index.css`.
  - The header shows the name and tagline.
  - The upload screen (`src/screens/Upload.tsx`) has:
    - 1–2 photos, with thumbnails plus Replace and Remove. The camera button shows only on touch devices; the gallery picker is always there.
    - a typed-question field
    - a Hinglish/English choice
    - the privacy line
  - Continue stays disabled, with the note "Reading the photo arrives in the next build." There are no API calls and no fake results.
  - Vite proxies `/api` to port 8000.

**Tests actually run.**

- Before review, all offline:
  - `pip check` was clean.
  - Importing `app.llm` and `smoke` made no calls.
  - The smoke PNG renders `x^2 = 6x`.
  - `npm run typecheck` was clean.
  - A throwaway `vite build` (output to a temporary folder, since deleted) showed that the tokens compile and no default Tailwind colours remain.
- `make test`, run once on the final code:
  - backend: `19 passed, 1 warning in 0.22s`
  - frontend: `tsc --noEmit -p .` clean
  - exit code 0
- `make dev`, run once as the exit-gate check:
  - Both servers started together.
  - `GET /api/health` returned 200 `{"status":"ok","groq_key_configured":false}` both directly on port 8000 and through the Vite proxy on port 5173.
  - The page was served.
  - It was stopped with SIGINT, as Ctrl-C would. Uvicorn shut down cleanly and both ports were freed.
- Headless Chrome screenshots at 1280 px wide, and in 360 px and 390 px frames: the layout fits at all three widths, and the camera button appears only with touch emulation. Thumbnails with real photos were not checked visually.
- Secret scan: no key-like strings in the repo. `.env` (git-ignored) was not touched.
- Live model calls: **0**. `make smoke` was not run (see Blocker).

**Failures.**

- Headless Chrome stayed open after writing its screenshot, probably because Vite's live-reload connection kept the page busy. I stopped that Chrome process by its ID. Later captures killed Chrome as soon as the file existed.
- Chrome drew the 390 px window wider than 390 px (it has a minimum window width), which looked like clipping. Rendering inside 360 px and 390 px iframes showed that the layout fits.
- `make test` prints a Starlette deprecation warning: its TestClient suggests installing `httpx2`. This is not fixed yet; see Pending review.

**Changes and why.**

A review with four reviewers (spec, backend, frontend, tooling) was run, and an adversarial verifier checked each reviewer's findings. Result: 19 distinct confirmed findings, 2 refuted. Code fixes:

- Frontend:
  - On phones, Replace and Remove now stack under each thumbnail. Side by side, they overflowed at 360 px.
  - Focus:
    - After the second photo is added, the add box disappears and focus used to be lost. Focus now moves to that photo's Replace control.
    - After Remove, focus returns to the photo picker.
  - The textarea border is darker, to reach 3:1 contrast.
  - Photos the browser can't preview (for example HEIC) show "No preview" instead of a broken image.
- `llm.py`:
  - Requests are now bounded at 3 per call. Before, two 429s plus a JSON re-ask could send 4.
  - Validation is strict, so there is no silent type coercion.
  - Error messages no longer include keys that the model generated.
  - The comment on the token budget is corrected.
- Rules and docs:
  - A researcher's surname was removed from a schema docstring (no-names rule).
  - The header line of `app/__init__.py` is fixed.
  - The README states the Node range Vite 8 needs (20.19+ or 22.12+).
- Tooling:
  - Vite no longer clears the shared `make dev` terminal, so uvicorn's output stays visible.
  - httpx is pinned to 0.28.1 rather than 0.29.0, to stay inside the range Starlette declares for its test client (`httpx<0.29`).
- The add-photo box is now solid instead of dashed, because a dashed box suggests drag-and-drop, which it doesn't support. This came from the note attached to one of the refuted findings.

The other confirmed findings call for disclosure only. They are listed under Pending review.

**Blocker.** No Groq API key yet, so the live model smoke test has not run. Once a key is in `.env`, `make smoke` makes exactly two requests, one per model.

**Pending review (interpretations, not yet decisions).**

- Schema:
  - The attempt-route value is `MISSING_OR_UNCERTAIN`, where the spec writes `MISSING/UNCERTAIN`.
  - The fixture's phase is `PROBE`, because the §13.3 example's `DIAGNOSE` is an attempt route, not a phase.
  - Maths statuses, intent status, cause status and branch are plain strings for now.
- Dependencies:
  - Only the nine direct Python packages are pinned. Transitive ones, such as Starlette, are not.
  - The httpx2 warning: accept it, filter it, or add `httpx2` (a new dependency, which needs approval).
- Testing:
  - `make test` also runs the frontend type check.
  - The `llm.py` JSON re-ask and 429 paths have no offline tests yet.
- Groq: the vision smoke call asks for a JSON schema alongside an image, which Groq documents only for JSON-object mode.
- Scope: the spec's M0 row also lists "supported scope" and "freeze dev/holdout plan", which were not part of this task.

## M2, screen part: Thinking Map on sample data (2026-12-17)

Built alongside M1 (decision D18). Only `frontend/` was changed, plus this entry.

**Hypothesis.** The screen half of M2 can show every state in its exit gate from sample data alone if two things hold:
- The UI's view types are the student projection itself. They have no fields for reference answers, answer keys, hidden verdicts, future steps, hypotheses or Grip, so a fixture carrying one fails the type check.
- Sample mode answers the same event contract the backend will: tick; "Not quite", then a revised interpretation the student confirms; "I don't remember"; and a replay state where only the steps that depend on the turn are marked.

**What was built.**

- `src/api.ts`, the one API client:
  - Student-view types. Each node has a branch (original, abandoned, replay), title, written lines with their marks, provenance, an intent (wording, status, pending proposal, revision), a revealed status (or none), and the question it is asking now.
  - The event envelope `{event_id, expected_version, move_id, type, payload}`.
  - A live client that POSTs to `/api/sessions/{id}/events` (a 409 returns the current view). Nothing uses it yet.
  - A sample client. It applies events to the fixture views, checking the version, move ID and intent revision. It checks no maths, and typed lines are recorded as "not checked".
- `src/fixtures/sampleViews.ts`, for "Solve x² = 6x":
  - the initial map: three neutral cards and the crossed-out line as evidence
  - one revised wording per card, held out of every view until the student sends what they meant
  - the replay state
- `src/components/ThinkingMap.tsx`:
  - cards with step title, working as written and a first-person interpretation, under "Does this describe your approach?"
  - margin notes labelled; crossed-out lines struck through and kept off the main route
  - the reinterpretation sheet: a native modal `<dialog>` bottom sheet on phones, with focus returned to the card, and an inline expansion on desktop (64 rem and up)
  - the replay branch under the last safe step
  - connectors dashed only where the next step depends on the turn
- `src/components/MathInput.tsx`:
  - A text field with a live KaTeX preview (trust disabled) and a symbol bar (², √, ±, ×, ÷, brackets).
  - `MathText`, used for every formula. Only allow-listed maths characters and constructs built in code reach KaTeX. Words and other characters are shown as plain React text, so typed input never becomes a TeX command.
- `src/screens/Session.tsx`:
  - The question as a sticky header on phones and a left rail on desktop, with a "See notebook" placeholder.
  - The "Sample data" badge and a Map/Replay sample switch.
  - The event sender, which shows "That reply was not saved" when an event is stale or refused.
- `src/App.tsx`: switches between screens. The Upload screen stays mounted, so picked photos survive a look at the sample.
- `src/screens/Upload.tsx`: a "See a sample" link. Continue stays disabled.
- `vite.config.ts`: `strictPort: true` (D14).
- `katex` pinned to 0.19.1, which ships its own types. Its only dependency is `commander`.

**Tests actually run.**

- `npm run build` once. It runs `tsc --noEmit -p .`, then `vite build` into a temporary folder, since deleted.
  - Type check: clean.
  - Build: succeeded, with one warning. The JS chunk is 513.50 kB minified (155.03 kB gzip), over Vite's 500 kB warning line, mostly KaTeX.
- Read the built CSS to confirm the new utility classes and tokens compiled.
- Not run: the browser and screenshots (the owner checks the screens), and backend tests (backend untouched).
- Live model calls: **0**.

**Failures.**

- The build command's exit status was not echoed: I used bash's `PIPESTATUS` in zsh. Success is shown by `vite build` running at all, since it only runs after `tsc` passes, and by it printing "built".
- In the CSS check, three greps for bracketed class names had broken regex escaping. They were re-run as fixed-string searches and all matched.

**Changes and why.**

- Words in maths lines ("Solve", "or", "both sides") are plain text rather than KaTeX `\text{}`. This keeps student text out of TeX entirely and keeps words in the UI font.
- The bottom sheet uses the native `<dialog>`, which gives an inert background, Escape and focus containment without a library.
- The confirmed state echoes "That's my thinking" in neutral ink, not green, because a tick confirms intent, not correct maths.
- The three reply buttons have equal visual weight, so none is nudged.

**Pending review (interpretations, not yet decisions).**

- Event contract: only `INTENT_CORRECTED` is named in the spec. Proposed here, with payloads carrying `node_id` and `intent_revision`:
  - `INTENT_CONFIRMED`
  - `INTENT_UNSURE`
  - `REVISION_CONFIRMED`
  - `REVISION_REJECTED`
  - `REPLAY_LINE_ADDED`
- Each card carries its own move (`ask.move_id`), since several cards can be answered at once. The top-level `pending_move` is used only for REPLAY.
- The student view leaves out `attempt_route` (DIAGNOSE vs CORRECT would hint at an error), `active_break`, `learner` and node maths statuses. It keeps `phase`.
- "Not quite" opens the sheet without sending an event. Cancel leaves the card pending, which is the spec's "no penalty" path.
- Replay sample:
  - Step 2 shows "Turning point" (amber), which is allowed because discovery has happened by then.
  - Only step 3 is grey and dashed ("Based on earlier result").
  - Step 1 is the last safe step.
- Card 2 shows the margin note "÷x both sides", not the spec sketch's inferred "x²/x = 6x/x", which the student never wrote.
- There is one "See notebook" placeholder, in the question header, rather than one per card.
- Every card offers "I don't remember". The spec sketch leaves it off card 3.
- Sample mode:
  - The revised wording is fixed per card and labelled "Sample wording".
  - The Map/Replay switch exists only in sample mode.
- The fixtures are typed TypeScript rather than JSON.
- The live client sends no session token yet.
- The Session screen is English only (Hinglish is M6).
- The Upload note "Reading the photo arrives in the next build" is now inaccurate.

## M1: maths foundation (2026-12-17)

Built alongside the M2 screen part (decision D18). Only `backend/` and `eval/cases/` were changed, plus this entry. `eval/holdout/` was not opened.

**Hypothesis.** A handwritten parser that builds approved SymPy objects directly (never `eval`, `sympify` or `parse_expr`), plus exact solution-set and value checks run in a killable worker, is enough to:
- reproduce the expected facts of D01–D09, the AP case D10 and the probability case D13 from confirmed text (oracle mode)
- meet the exit gate: unit tests for lost/gained/conditional, exact arithmetic, ghost steps, an alternative path and malicious input

**What was built.**

- `app/parser.py`, the safe maths parser:
  - Normalises student notation (− – —, × · ÷, [ ], ² ³, a₁₀ and a_n, ± ∓, ∴ ⇒), accepts ASCII digits and letters only, parses by recursive descent into a small syntax tree, and converts that tree to SymPy through explicit constructors.
  - Reads integers, decimals (exact fractions, never floats), fractions, single-letter names (a run of up to 3 letters is a product, as in 4ac), implicit multiplication, brackets, powers, √ and sqrt(), ± (two values with correlated signs), equality chains, root lists ("x = 0 or 6", "x = 3, 1/2"), separate statements ("a = 2, b = −7, c = 3"), finite sets, P(E), and lines that continue with "=".
  - Juxtaposition binds tighter than * and /, so (−b ± √D)/2a divides by 2a.
  - Limits: 300 characters, 200 tokens, 15 digits per number, nesting 25, exponents up to 10 (numerator and denominator), results up to 100 digits (checked before computing, so 9**9**9 is never evaluated), degree 12, 6 distinct names, 8 clauses, parts or alternatives, sets of 60.
  - Anything else raises `UnsupportedSyntax` with a message that never quotes the text. The verifier reports it as UNVERIFIED. Words, attribute access, quotes, underscores and function names (sin, log, …) are refused.
- `app/verify.py`:
  - Bounded worker: a persistent spawn-context child process that runs only three handwritten operations (real solution set, identity is zero, quadratic coefficients) with a 2 s timeout per operation. On timeout it is killed, the result is UNKNOWN, and a fresh worker starts on the next call.
  - Independent reference, `build_reference(question_text)`: solves the question alone. Supported: one equation in one unknown (found among the question's words), the nth term of a listed AP, one throw of a die with a prime, even or odd event. Anything else, including word problems, is UNSUPPORTED.
  - `MathContext` per line: active equation(s) and their exact real solution set, quadratic coefficients and which way round they are read, the student's named values (a, b, c, D; the AP's a, d, n, a_n, a_k; S, events, P(E)), candidates still to check, and taint.
  - Equation to equation by exact solution sets (EQUIVALENT, LOST, GAINED, DIFFERENT, UNKNOWN). LOST adds conditions such as "x != 0". When one side is unchanged, a side check shows where the change is.
  - GAINED is VALID_CONDITIONAL with a NEEDS_CHECK sub-check and "check x = r". A later LOST that only drops those candidates is the check being done, so it is valid.
  - Named values against their meaning: a, b, c from the active equation, D = b² − 4ac (VALUE_OK or VALUE_WRONG); roots written after naming them are checked with (−b ± √D)/(2a) using the student's own values (kind `formula`).
  - Every "=" in a chain: exact arithmetic for numbers, symbolic identity otherwise. Identity is proved only by exact algebra; a rational polynomial's expanded form decides; a sample point can show a difference; agreement at sample points stays UNKNOWN.
  - Typed AP and probability calculators and exact membership checks (VERIFIED, INVALID or UNKNOWN).
  - Route and status: the route is the active lines plus what they depend on; crossed-out and margin lines it does not use are OFF_ROUTE. Each line gets `local_status` and `global_status` (SAFE, FIRST_BREAK, INDEPENDENT_BREAK, CARRIED_FORWARD, UNVERIFIED, OFF_ROUTE). UNVERIFIED and UNKNOWN lines pass their input on, so the next edge spans them (for example L1->L3).
  - Summary: first break edge, independent breaks, carried-forward lines, last safe checkpoint (an equation and/or named values), and the final answer: CORRECT, INCOMPLETE, EXTRA, WRONG or UNKNOWN for roots, with failing candidates and unchecked ones; VERIFIED, INVALID or UNKNOWN for an AP term or probability.
- `eval/cases/D01`–`D10` and `D13/label.yaml`: text-only labels written from the 15.2 descriptions (D01 follows the shared upload in 12): question; lines with id, text, status and `depends_on`; expected facts (first break edge and relation, independent breaks, last safe checkpoint, carried-forward lines, final status, and some per-line facts).
- Tests: `tests/test_parser.py` (44 tests) and `tests/test_verify.py` (26 tests).
- `requirements.txt`: `sympy==1.14.0`. It brings `mpmath` 1.3.0, which is transitive and left unpinned (D10).
- `pytest.ini`: filters the httpx2 deprecation warning (D11).

**Tests actually run.**

- Before writing the code, a throwaway script outside the repo checked SymPy behaviour the design relies on: solveset results for the planned cases, pickling results across a pipe, exact decimals.
- `py_compile` on the four new Python files.
- `make test`, once:
  - backend: `89 passed in 1.87s` (19 existing, 70 new), no warnings
  - frontend: `tsc --noEmit -p .` clean
- Live model calls: **0**.

**Failures.** None in the test run.

**Changes and why.** Made while desk-checking the labels, before the test run:
- Comparisons with `S.Reals` and `S.EmptySet` use `==` rather than `is`, because worker results arrive as unpickled copies.
- The AP general-term check substitutes the student's named values into the expected formula as well, so an earlier "n = 10" does not make a correct a_n look wrong.
- Function names such as sin and log are refused, rather than read as products of letters (s·i·n).
- Punctuation ends the run of maths words when the equation is read from the question, so "Solve for x, x² = 6x" does not join x to the equation.

**Pending review (interpretations, not yet decisions).**

- Labels:
  - The line status value is `crossed_out` (identifier style, like D9), where the task writes "crossed-out".
  - The student lines are my own: D03 writes "x = √9" before "x = 3"; D08's transcription slip writes 6 as 9; D09's slip is 19 + 5 = 25.
- Structure:
  - The worker lives in `verify.py`, since the CLAUDE.md folder list has no worker file. It could be split out.
  - `verify.py` is about 1,600 lines.
- Maths choices:
  - Question reading is rule-based: "solve", "root(s)" or "zero(e)s" for equations; "nth term of the AP …" with at least three listed terms; "a die is thrown, rolled or tossed" once, with prime, even or odd. A fair die is assumed from the textbook wording.
  - a, b, c are read off as written when one side is 0; otherwise the first coefficient the student names fixes the direction.
  - Correct roots written after a wrong D do not follow from the student's own formula values, so they are an independent break, not carried forward.
  - A particular AP term is checked against the student's own general term if they wrote one, so D10's 43 is consistent (carried forward) while the final answer is INVALID.
  - Decimals are exact, so a rounded root such as 3.89 is VALUE_WRONG.
  - SymPy cancels x²/x to x while parsing, so a rational equation's excluded values are lost (relevant to D20 later).
  - Two breaks on separate branches of the route would both be FIRST_BREAK; only the first is reported.
- Worker: only time is bounded. There is no memory limit, which macOS does not enforce reliably.
- Process: sub-agents and workflows were not used, although the session had Ultracode on, because CLAUDE.md says not to unless the task asks.

## M1 refactor: verify.py split in three (2026-12-17)

Decision D21. Refactor only; only `backend/app/`, `backend/tests/` and this entry were changed.

**Hypothesis.** Moving the existing code blocks unchanged into three modules (worker → reference → verify, with no import cycle) keeps every result the same.

**What was built.**
- `app/worker.py` (199 lines): the bounded worker, the three approved maths operations, and `compute()`, the shared entry point.
- `app/reference.py` (298 lines): question reading, `build_reference`, and the AP and probability checks. It also holds `Relation`, because both modules use it and `verify.py` imports `reference.py`.
- `app/verify.py` (1,124 lines): `MathContext`, the step checks, the statuses, the last safe checkpoint and the final-answer check.
- All 121 top-level blocks were moved verbatim by a throwaway script outside the repo. The only edits:
  - `_compute` is now the public `worker.compute`; `_solution_set` and `_as_outcomes` are now the public `solution_set` and `as_outcomes`.
  - The identity operation returns its method as text ("symbolic", for example), which `verify.py` turns back into `Provenance`. This keeps verifier types out of `worker.py`.
  - New module docstrings, and one corrected line in `parser.py`'s docstring. That line was fixed after the test run and only compiled, not re-tested.
- `tests/test_verify.py`: only the imports and the monkeypatch target changed. The test now patches `worker.compute`, so both modules see it.

**Tests actually run.**
- `py_compile` on the changed files.
- A static name check: every global and annotation name is defined, and no import is unused.
- `make test` once: backend `89 passed in 1.78s`; frontend type check clean.
- Live model calls: **0**.

**Failures.** None. The split script's leftover-name check first flagged `_compare_solution_sets` as a false match, and was fixed to match whole words.

**Pending review.**
- The folder list in `CLAUDE.md` still shows `verify.py` as "context checks and independent reference", which is now out of date; this task did not allow touching that file.
- `app/__init__.py` still lists only the M0 modules. This was already stale after M1 and was left alone here.
- In `test_worker_timeout_is_undecided_and_restarts`, a local variable named `worker` shadows the imported module. This is harmless, and it was left so the tested code stays exactly what ran.

## Docs: file lists match D21 (2026-12-17)

Text only, at the owner's request; no tests run.
- `CLAUDE.md` folder list: adds `worker.py` (bounded worker) and `reference.py` (independent reference, AP and probability checks). `verify.py` is now described as in D21.
- `backend/app/__init__.py` docstring: the file list adds `parser.py`, `worker.py`, `reference.py` and `verify.py` (it still showed only the M0 modules), and the pipeline label now reads "API and maths". The file compiles.
- These resolve the first two pending items of the refactor entry above.

## M2, backend part: Thinking Map, sessions and live typed work (2026-12-17)

The second half of D18, built while another session builds M3. Changed:
- `backend/app/graph.py` and `session.py` (new)
- `main.py` (routes)
- `schemas.py` (additions only)
- `backend/data/templates.yaml` (new)
- `backend/tests/test_graph.py` and `test_api.py` (new)
- `frontend/`: `api.ts`, `App.tsx`, `Upload.tsx`, `Session.tsx`, `ThinkingMap.tsx`
- this entry

`verify.py`, `worker.py` and `reference.py` were imported only. `eval/cases` labels D01–D10 and D13 were read. `eval/holdout/` was not opened.

**Hypothesis.** The verifier's per-line edges carry every fact the map needs. So the Thinking Map can be a pure function of the confirmed lines plus `verify_attempt`'s result, with wording from templates chosen by the written shape alone (D22). Given that:
- Intent events change only intents and revisions, never the maths or the notebook.
- Replay is a separate branch, checked by re-running the verifier on the safe route plus the typed lines.
- One in-memory store with a per-session lock, a version check and remembered replies meets the exit gate: "Tick/cross/unsure and corrected interpretation work; invalidated dependent edges only; no hidden keys in DTO."

**What was built.**

- `backend/data/templates.yaml`:
  - A title and a first-person interpretation for 16 operation types, in English and Hinglish, plus the open label used after two failed readings.
  - The wording states no fact the student did not write, no correct rule or answer, and no judgement. `{factor}` takes only a letter or a whole number.
- `app/graph.py`:
  - `build_map` makes one node per written step:
    - Crossed-out lines become abandoned nodes, kept as evidence.
    - Margin notes join the line that uses them, or keep their own card when that is unclear.
    - A line starting with "=" joins the line above.
    - Each node lists its source lines, and every verifier edge is kept with its checks.
    - There are no inferred nodes.
    - Dependencies must point to earlier lines, the graph is checked to be acyclic, and at most 30 lines are accepted.
  - The operation type comes from the written shape, never the verdict: restate, coefficients, given values, outcomes, discriminant, formula, square root, nth term, probability, divide, factorise, move terms, work out, result, step, margin. For divide, the factor is shown, and exact identity on both sides confirms that it is a division.
  - Intent events (D19). Each one raises that intent's revision and is recorded in its history.
    - Confirm and unsure record the answer.
    - Corrected: the student's own words, with whitespace collapsed, become a proposal to confirm.
    - Revision confirmed: the map's revision rises, downstream intents marked unsure are reopened, and the maths checks stay as they were.
    - Revision rejected: the card asks again. After two rejections it shows the open label and stops asking.
  - Replay:
    - `start_replay` runs from the last safe checkpoint. It marks the turning point and the dependent original nodes (based on earlier result) and invalidates only their edges. Crossed-out and margin work are untouched.
    - `add_replay_line` checks each typed line (up to 20) with `verify_attempt` against the safe route plus the earlier typed lines.
    - The original map never changes, and the corrected final answer is not propagated.
  - `project_graph`, the student view:
    - Statuses appear only after replay has started.
    - A typed line shows "verified" or "not checked". A typed line that breaks shows no status, so no new verdict is revealed.
- `app/session.py`:
  - An in-memory store. Sessions expire after 30 idle minutes and are purged on each access.
  - The session id and token are random (`secrets`). Only the token's SHA-256 is kept, compared in constant time.
  - There is a per-session lock. A stale `expected_version` gets a 409 with the current view. A duplicate `event_id` gets the prior reply; the last 64 replies are remembered.
  - The reducer checks each event against the question the card is asking. The new state is committed by one assignment, only on success.
  - `open_replay` exists for tests. No route opens replay before M4.
- `app/main.py`:
  - Routes: POST `/api/sessions`, POST `/api/sessions/{id}/confirm` (typed question plus lines), POST `/api/sessions/{id}/events`, and GET and DELETE `/api/sessions/{id}`.
  - Status codes:
    - A missing token is 401.
    - An unknown session and a wrong token are both 404, so a caller cannot tell them apart.
    - A refused or stale event is 409 with the view.
    - A bad body is 422 "Invalid request.", without echoing the body.
- `app/schemas.py` (additions only): the student view, request bodies with length limits, and the six events as a discriminated union.
- Frontend:
  - Upload has a "Your working, one step per line" field. Continue creates a live session, confirms the typed work and opens the map. It shows "Checking your working…" while waiting, and the limit is 30 lines of 120 characters.
  - `api.ts`:
    - The live client keeps the bearer token in memory only.
    - A 409 shows the current view with "not saved".
    - Leaving a live session sends DELETE.
  - Session and ThinkingMap:
    - Card buttons and the "Not quite" sheet work live.
    - After a rejected revision, the sheet reopens only if the card still asks.
    - Typed lines can show a "Verified" status (teal, with a tick icon).
    - The sample badge and the Map/Replay switch appear only in sample mode, so replay stays sample-only until M4.

**Tests actually run.**
- Before writing `graph.py`, a throwaway script outside the repo ran `verify_attempt` on D01, D02 and a D01 replay, to learn the edge ids, statuses and checkpoints the map builds on. It has since been deleted.
- `make test`, once:
  - backend: `121 passed in 2.14s` (89 existing and 32 new: 21 in `test_graph.py`, 11 in `test_api.py`)
  - frontend: `tsc --noEmit -p .` clean
- Not run: the dev servers and a browser (the owner checks the screens).
- Live model calls: **0**.

**Failures.**
- The first probe run, fed to Python on stdin, crashed: the spawn-context worker cannot re-import `<stdin>`. It was rerun as a file with a main guard.
- The editing tool's automatic safety check timed out without a verdict on four small edits to `Session.tsx`, so none were applied. The three screen files were written whole instead.
- No test failures.

**Changes and why.** Found while desk-checking against the labels, before the test run:
- Restate now needs more than equal sides. The parser simplifies arithmetic, so D07's expanded line equalled the question. Restate now also needs Q as the input and text copied from the question.
- `_is_product` returned a SymPy boolean. It is now wrapped in `bool()`.
- An `assert` in `open_replay` became an explicit error, and the reducer got a default case.

**Pending review (interpretations, not yet decisions).**
- No inferred nodes in M2: naming an unwritten step needs the model (M5).
- Margin notes: if exactly one main line uses a note, the note joins that line. If no line uses it, it joins the next main line with the same inputs. Otherwise it keeps its own card.
- "Two failed interpretation attempts" means two REVISION_REJECTED events on the same card.
- "Reopen relevant unresolved downstream intentions" means downstream intents marked unsure. Pending ones are already asking, and confirmed ones are kept.
- Every card asks in M2. Choosing the 1–3 most informative is policy (M4).
- New view values: intent status `open` and node status `verified`. A typed line that breaks shows no status.
- Each replay line re-runs the verifier on the whole safe route plus all typed lines. The cost grows quadratically, bounded by 20 lines.
- Sessions:
  - 64 replies are remembered per session.
  - There is no cap on the number of sessions; rate limits are M7.
  - The store keeps its own state type. The §13.3 `Session` model in `schemas.py` is not used yet.
- Leaving a live session deletes it. After the 30-minute TTL, a reply says "That reply was not saved" rather than saying the session ended.
- The file list in `app/__init__.py` lacks `graph.py` and `session.py`; that file was not in this task.
- Resolved from the screen-part entry: the live client sends the token, and the outdated Upload note is replaced.
- Process: no sub-agents or workflows. Ultracode was on, but CLAUDE.md says not to unless the task asks.

## M3: diagnosis intelligence (2026-12-17)

Built while another session built the M2 backend part. Only these were changed:
- `backend/app/diagnosis.py` (new)
- `backend/data/misconceptions.yaml` and `prerequisites.yaml` (new)
- `backend/app/prompts/hypotheses.md` (new)
- `backend/tests/test_diagnosis.py` and `backend/tests/fixtures/diagnosis/` (new)
- this entry

`verify.py`, `worker.py`, `reference.py`, `llm.py` and `parser.py` were imported only. Labels D01–D05, D10 and D13 in `eval/cases` were read. `eval/holdout/` was not opened.

**Hypothesis.** Reproduction can work on the verified facts alone. Running a handwritten rule on the last safe checkpoint and comparing its output with the parsed break line exactly is enough to separate executable bugs from slips. Equal priors, the four ranking factors, a ledger keyed by evidence ID, likelihood rows built from predicted choices, and EIG are then enough to rank rivals, pick probes and revise them, without naming a cause the evidence does not support. This should meet the exit gate: "Reproduction, probe normalization, revision and counterexamples tested."

**What was built.**
- `data/misconceptions.yaml` holds the 17 P0 entries. Each has these fields:
  - id, topic, stage
  - trigger: what the rule predicts, plus a verified signature of check kind, relation and sub-checks
  - bug_transform: an approved function ID and its params
  - applicability: approved constraint IDs
  - 1–2 rival explanations: key, cause, rule and params. For example, QE_MINUS_B covers both formula recall and negation, and PROB_ONE_PRIME covers both "1 is prime" and "prime means odd".
  - counterexample: a generator ID and small candidates
  - probes: option IDs, a private answer, burden, self-discovery, kind, and predicted choices per explanation and for SLIP
  - prerequisite IDs, representations, repair template keys
  - twin: template parameters only
- `data/prerequisites.yaml` holds the five chains from section 9.5. Each step has a tiny probe with a private answer and a representation. Each chain has `returns_to` library IDs.
- `app/diagnosis.py`:
  - Types:
    - Stage, Cause, Certainty and LocationKind.
    - BreakAddress. Its location and maths fact are verified. Its stage and cause can only be tentative or unknown, and the constructor raises if either is marked verified.
    - BugContext, Prediction, Observation, Reproduction, Hypothesis, Evidence, Probe, Counterexample and Diagnosis.
  - Loaders validate every ID: functions and constraints against the approved registries, unique probe IDs, answers and predictions within the options, and prerequisite and `returns_to` references.
  - 17 handwritten bug functions and 17 counterexample generators sit in registries keyed by approved ID. They run only in diagnosis's own `BoundedWorker`, since `worker.py`'s shared worker has a fixed operation list. `run_bug` refuses any ID outside the registry.
  - Context: the checkpoint's equation and named values are read back with the safe parser, plus the question's AP or die facts.
  - Observation: the break line becomes roots, equations, or named values with verified names substituted. Names are canonicalised as D, a, d, term, term@k, event and P.
  - Reproduction compares exactly:
    - roots or equations by real solution sets (solved in the worker)
    - named values by exact identity, where any link of the student's chain may match
    - a different kind of output is NOT_APPLICABLE
    - when every alternative predicts a value that contradicts a verified earlier value, that is a direct contradiction
  - Ranking:
    - Equal priors. Factors: ×2 reproduced, ×0.3 not reproduced, ×0.1 contradiction, ×1.5 signature.
    - Evidence IDs are fixed (`repro:`, `sig:`, `contra:`, `probe:<event>`, `reject:<event>`, `student:<event>`), so nothing is counted twice.
    - A generic non-executable SLIP is added when no slip candidate exists.
    - At most 4 rivals are kept. Any left out are listed in `dropped`.
    - UNKNOWN is always kept.
  - Probes:
    - "Not sure" and "Something else" are added by code.
    - Rows give .80 to the predicted choice, .10 to "not sure" and share .10 across the rest, then normalise. A hypothesis with no prediction gets a uniform row.
    - EIG = H(w) − Σ P(o) H(w|o), with a Bayes update. Ties go to self-discovery, then lower burden, then ID.
    - No probe is chosen if none separates two hypotheses or the best EIG is below 0.01 bits.
    - The stop rule is top weight ≥ .75 with supporting evidence, or no probes left.
    - `settle_cause` names a tentative cause only then. Otherwise the cause stays UNKNOWN.
  - Revision:
    - `reject_hypothesis` applies ×0.1, keyed by event.
    - `add_student_cause` keeps the student's own words, with cause UNKNOWN unless a structured choice gives one. If the student names an approved rule, that rule is reproduced.
    - The maths fact never changes.
  - Model path:
    - `hypotheses_prompt` uses `prompts/hypotheses.md`. Its inputs are the confirmed lines, the verified break, the tentative stage and the retrieved entries with their probes. It has no reference answer, no probe answers and no check details, which can contain computed roots.
    - `propose_with_model` makes one `text_json` call through `llm.py`. The reply is validated against `ModelHypotheses` (strict, no extra fields, a closed cause list, at most 4 candidates).
    - Candidates are proposals:
      - A bug ID outside the approved registry is ignored, and that candidate stays non-executable.
      - A candidate that duplicates a library explanation is merged into it.
      - Predictions for unknown probes or options are dropped.
      - Model text is kept as labelled, unscored notes.
    - Any LLMError falls back to the library alone. The model ID is passed in by the caller.
- `app/prompts/hypotheses.md`: the instructions, which treat notebook text as data, plus the `{{FACTS_JSON}}` placeholder.
- `tests/fixtures/diagnosis/`: a D01 model reply with a belief explanation, a duplicate of the library rule, an unapproved bug ID and an unknown probe; and an invalid reply with an extra field and an unlisted cause.
- `tests/test_diagnosis.py` (28 tests):
  - the library and the five chains, and unapproved IDs refused
  - reproduction on D01, D02, D03, D04, D05, D10 and D13: the rule reproduces and ranks first
  - slips use no reproduction
  - not-reproduced and contradicted rivals are down-weighted, and the cap is reported
  - BreakAddress keeps fact and belief apart
  - normalisation of every probe row
  - EIG and Bayes against a hand-computed likelihood matrix (EIG 0.5164 bits)
  - a probe answer equals the Bayes update and is counted once; the stop rule
  - selection and tie-break; no probe when nothing is learned
  - the UNKNOWN fallback when every rule fails (x² = 6x → x = 5)
  - revision: rejection, the student's own cause, rejecting every rival; a contradicting probe answer
  - every counterexample disagrees, and agreeing candidates are skipped: (0 + 3)², a nonzero factor, and primes on 1–10 (2–10 gives 4/9 against 1/3)
  - the model path with a fake provider, plus fallback on an invalid reply and on an unavailable model

**Tests actually run.**
- `py_compile` on `diagnosis.py` after each part was written, and a YAML load of both data files.
- `make test`, first run: backend `1 failed, 148 passed`; frontend not reached.
- `make test`, second run: backend `149 passed in 2.73s` (121 existing and 28 new); frontend `tsc --noEmit -p .` clean.
- Live model calls: **0**. No key exists; the model path ran only against fixtures.

**Failures.**
- First test run: the hand-computed EIG literal was 0.516401. My hand pass had rounded the logarithms; the exact value from the same written matrix is 0.5164113, and the code matched the in-test recomputation to 1e-12. Only the literal was corrected.
- While writing: PyYAML reads bare `yes`/`no` as booleans, so those option IDs are now quoted. A placeholder left in `add_student_cause` was removed before any run.

**Changes and why.**
- QE_DISC_PLUS now needs `formula_values_named`. Without it, it was retrieved for D01, where no formula was used, and showed up as a meaningless rival.

**Pending review (interpretations, not yet decisions).**
- Types and imports:
  - `Stage` is defined again in `diagnosis.py`, with the same values as `schemas.Stage`, because the task said to keep diagnosis types there.
  - `parser.py` is imported, for safe parsing of the break line and the checkpoint. It was not in the task's import list.
- Diagnosis runs its own bounded worker, a second child process. It is time-bounded only, like the first.
- Applicability:
  - PROB_COMPLEMENT and ENC_DOMAIN never apply yet, because the reference reads no complement events or positive-quantity constraints. Their functions and counterexamples are tested.
  - ENC_WRONG_QUANTITY applies only to an AP's final line.
- Matching rules:
  - A reproduction matches when the solution sets are equal, so an equivalent rewrite of the rule's output also counts.
  - A named chain matches if any of its links does.
- Signature: every entry whose signature matches gets ×1.5. All AP entries share one signature, and a non-reproducing entry can still get it (D02's partial-denominator rule ends at .45).
- Revision:
  - A student's rejection is treated as a direct contradiction (×0.1).
  - The student's own cause is not classified, because that needs the model.
  - Hypotheses added later have no signature factor.
  - Adding one at the cap replaces the lowest non-student rival, which is reported.
- Probes:
  - A predicted "not sure" gets .90.
  - "Relevant evidence" for the stop rule means any evidence supporting the top hypothesis, and reproduction counts.
  - The EIG threshold is 0.01 bits.
  - Self-check probes are never chosen by EIG; using them is policy (M4).
- `MULTIPLE` exists as a cause but is never set automatically.
- `diagnosis.py` is about 1,950 lines, mostly the 17 rules and generators. It could be split, for example by moving the bugs and counterexamples to their own file.
- The file list in `app/__init__.py` lacks `diagnosis.py`; that file was not in this task.
- Process: no sub-agents or workflows. Ultracode was on at the start; CLAUDE.md says not to use them unless the task asks.

## M3 review changes: bugs.py split (2026-12-17)

Changes from the owner's M3 review. Changed:
- `backend/app/bugs.py` (new)
- `backend/app/diagnosis.py`
- `backend/tests/test_diagnosis.py` (imports and docstring only)
- `backend/app/__init__.py` (text only)
- this entry

M5 files (`session.py`, `main.py`, `graph.py`, `frontend/`) were not touched.

**Hypothesis.** Moving the rules, generators and their worker into their own file, unchanged, keeps every diagnosis result the same. The split is clean because `bugs.py` imports nothing from `diagnosis.py` at runtime.

**What was built.**
- Review decisions applied:
  - Decision 1: `bugs.py` (593 lines) takes everything a rule needs, verbatim: the 17 rules, the 17 counterexample generators, both approved registries, the worker operations, `run_bug` and `find_counterexample`. It also takes the types they use (`BugContext`, `Prediction`, `Counterexample`, `UnapprovedFunction`) and the term symbol `N`. The code was moved by a script that cut whole blocks; the original was kept in `/tmp` until the move was checked.
  - Decision 2: `diagnosis.py` (1,386 lines) keeps break address, hypotheses, ranking, probes, EIG/Bayes and revision, and imports from `bugs.py`. Its `Stage` copy is deleted, and `Stage` now comes from `schemas.py`, whose values are identical.
  - Decision 3: the separate bounded worker moved with the rules. Its child process now imports `app.bugs` rather than `app.diagnosis`.
  - Decision 6: `app/__init__.py` lists `bugs.py`. `diagnosis.py` was already listed.
- Edits beyond moving:
  - Four helpers that `diagnosis.py` also uses became public names, as in the D21 refactor: `quadratic_abc`, `formula_inputs`, `square_and_constant` and `ap_first_and_difference`.
  - `APPROVED_COUNTEREXAMPLE_IDS` was added, so the library loader checks IDs without reading a private registry.
  - `find_counterexample`'s `LibraryEntry` type is imported only for type checking.
  - Imports that became unused were removed, and both module docstrings were updated.
  - Tests: `UnapprovedFunction`, `find_counterexample` and `run_bug` are imported from `app.bugs`, and `Stage` from `app.schemas`.
- Decisions 4 and 5 (keep PROB_COMPLEMENT and ENC_DOMAIN; keep x0.1 for a rejected cause) needed no change.

**Tests actually run.**
- `py_compile` on both modules, and a static check that every remaining import is used.
- `make test`, once: backend `18 failed, 178 passed in 4.26s`. The frontend type check did not run, because make stops after the backend failure.
  - All 18 failures are in `tests/test_reader.py`, M5's file, which I did not touch. Most compare phase values: `'UPLOAD' == 'upload'`, and also `map` and `confirm_evidence`. As instructed, they were reported, not fixed.
  - All 28 tests in `test_diagnosis.py` passed, as did every other pre-existing test.
- After that, one more `pytest -q tests -rf`, only to group the failures by file. It ran the same tests with the same result.
- Live model calls: **0**.

**Failures.**
- The first extraction script's block finder stopped at `@dataclass` lines, so it missed the class bodies. Its output went only to `/tmp`; the script was corrected and rerun before anything was written to the repo.

**Pending review.**
- `CLAUDE.md`'s folder list does not show `bugs.py`. That file was not in this task.
- The `test_reader.py` failures belong to the M5 session.

## M5: photo reading, confirm screen and model wording (2026-12-17)

Lean scope per D25, built alongside M3.
- Files changed (mine): `backend/app/reader.py` (new), `prompts/reader.md` (new), `prompts/intent.md` (new), `main.py`, `graph.py`, `schemas.py`, `__init__.py`, `backend/tests/test_reader.py` (new) and `frontend/` (`api.ts`, `App.tsx`, `screens/Upload.tsx`, `screens/Session.tsx`, `screens/Confirm.tsx` (new), `components/MathInput.tsx`).
- Shared files, with approval: `session.py` (additive only), `llm.py` (additive only) and `requirements.txt` (`python-multipart==0.0.36`).
- `templates.yaml` is unchanged.

**Hypothesis.** One vision read with the reader's own uncertainty flags (D4), followed by a confirm step that keeps transcription corrections apart from maths repairs, is enough to turn a real handwritten photo into the same Thinking Map that typed work gets. One batched text-model call can word the cards behind a guard, with the templates as a safe fallback.

**What was built.**
- Upload, `POST /api/sessions/{id}/upload`:
  - One or two JPEG or PNG photos. Checks run on the magic bytes, the declared MIME type, 10 MB per photo, a 50 MP limit read from the header before decoding, and a minimum side of 200 px.
  - Each photo is decoded with Pillow, EXIF-transposed and resized (long edge about 2048 px, short edge at least 1024 px up to 3072 px long). It is then rebuilt from pixels only and re-encoded as JPEG, so no metadata survives.
  - Multipart is parsed in memory: a parser subclass whose spool limit is the capped body size, plus a streaming cap and a Content-Length precheck. Photos live only in the session state and are purged with it.
  - Refusals return a problem code: 413, 415 or 422.
- Quality tips (blurry, dark, washed out, small) use Pillow only and are advice, never a refusal.
- `reader.py`:
  - A strict schema (`extra=forbid`) for questions, givens, the requested quantity and lines. Each line has text, optional LaTeX, a kind (main, crossed out, margin, alternate), photo index, question, y/x position, marks, unclear symbols and a critical flag.
  - The D13 fallback: a 400 refusing the schema leads to one JSON-object request with the schema written into the prompt.
  - Invalid JSON gets one retry (from `llm.py`), then NOT_READ (retake or type). `contains_maths=false` gives NOT_MATHS.
  - Text is cleaned of control and format characters only.
  - The reading is kept unchanged. The view sends no givens, LaTeX or verdict.
- Confirmation (`confirm_reading`):
  - The main column stays in the student's order. Each margin or alternate line sits right after the main line it is beside, using y positions with a 0.05 tolerance.
  - Dependencies are explicit.
  - Events recorded for M4: TRANSCRIPTION_CORRECTED (text or kind changed, line added, line removed), MATHS_REPAIR (written line kept, revision 2 stored) and UNREADABLE (the line is kept, the verifier gets empty text and abstains, and the card shows "not checked" with neutral STEP/RESULT wording).
  - Several questions: only the chosen question's lines are in scope.
- Card wording (D22), in `graph.py`:
  - One batched `openai/gpt-oss-120b` call per map, with the student's lines sent as JSON data after the fixed instructions in `intent.md`.
  - A guard on each card: 8 to 160 characters, plain characters only, first person, no judgement or rule words, cites the card's own lines, and every number must appear in the evidence. A card that fails keeps its template; a failed call keeps every template.
  - "Not quite" in a photo session is reworded by the model for the student to confirm, and the student's own words are kept in the history. On any failure the student's words are echoed.
- Model access:
  - Only photo sessions get it, attached at upload: their own GroqProvider and the D3 budget (10 requests, with each call reserving 3 before it runs).
  - Typed sessions never call a model, so `test_api.py` stays offline even with a key in `.env`.
- Frontend:
  - Upload: Continue reads the photos, with "Reading your photo…" while it runs. Polite notes cover refused photos, a page with no maths, and a failed reading (with tips). The picker takes JPEG/PNG only. The typed fields are hidden while photos are attached.
  - New Confirm screen:
    - The photo sits beside the transcription.
    - Unsure symbols get a dotted underline and screen-reader text. There are no mistake indicators.
    - Each line has Change, with three options: "That isn't what I wrote" (edit the text, change the kind, remove the line), "I just spotted a maths mistake" (a new version; the original stays) and "I can't read this" (Undo is available).
    - A missing line can be added.
    - Critical lines must be kept, changed or marked unreadable before "Check my working".
    - If there are several questions, the student picks one.
    - "Retake photo" is available.
  - Session: "See notebook" shows the photos, which never come back from the server. A 404 shows "This session ended." with Start again (D24).
  - `MathInput` gains `initialValue` and `autoFocus`.

**Tests actually run.**
- `pytest tests/test_reader.py` while building: first run 46 passed and 1 failed (the blur tip, see Failures); after the fix, 47 passed.
- `tsc --noEmit`: one narrowing error in Confirm.tsx, fixed, then clean. One `vite build`: built, with only the existing chunk-size warning.
- `make test`, once at the end: backend `196 passed in 3.65s`; frontend type check clean.
- Live exit check on `demo/photos/D01.jpeg`. The real app ran on a local port with a scratch wrapper capping Groq requests at 6. Steps: upload, read, confirm, map, then DELETE (204, then 404).
  - Call 1 (`qwen/qwen3.8-27b`, JSON-schema mode accepted, so no D13 fallback): order, kinds and positions were right, but every cursive x was read as "n", with no line flagged unclear or critical.
  - The student-style confirmation changed only n → x, as transcription corrections.
  - Call 2 (`openai/gpt-oss-120b`): both cards' wording passed the guard.
  - Resulting map: n1 = L1; a1 = L2 (crossed out); n2 = M1 + M2 + L3. No status was shown; server-side, L3 is the first break.
- Live model calls: **2** (cap 6).

**Failures.**
- The blur tip never fired on a blank page. Pillow's kernel filter copies the outer pixel ring unfiltered, which adds the page's brightness to the Laplacian variance. Fix: crop the ring before measuring, and recalibrate on D01 (sharp 199, blur r=2 24, r=3 8, so the threshold moves from 25 to 12 and keeps the same split as before).
- The first `test_reader.py` draft used lowercase phase values. Fixed (M3's run saw these failures before the fix).

**Changes and why (for review).**
- `revealed_statuses` shows "not checked" from the start for unreadable lines (a change from D23): this is about reading, not maths.
- Existing `main.py` routes changed: the confirm body is now `ConfirmRequest | ConfirmEvidenceRequest`, and events go through `apply_event_with_models`. Typed behaviour is unchanged.
- Alternate attempts are stored with margin status.
- A maths repair is not drawn on the map. It is stored for M4 to score.
- Each Continue with photos opens a new session (with its own budget); a failed or non-maths reading ends that session.
- `PhotoImage` and `photoTipNote` are exported from `Confirm.tsx` rather than adding a component file.
- The UI was type-checked and built, but not clicked through in a browser; the M6 test scope is still open.
- The live read shows that the reader's own flags missed a systematic n/x confusion. Under D4 the student's check on the Confirm screen is the safeguard, which is worth measuring in M7.
- Process: no sub-agents or workflows. Scratch files in `/tmp` were deleted.

## M4 part A: session state, Grip, policy, card and events (2026-12-18)

**Hypothesis.** A single pure policy, `select_next_move`, driven only by validated evidence (Grip, regime, what has been tried, budget) gives two scripted students on the same D01 oracle input different paths, with no persona flag. The quick student should repair alone and pass the twin; the confused student should go down the ladder to worked and faded twins and end with help.

**What was built.**
- `backend/app/tutor.py` (new):
  - Grip. A ledger keyed by action id (no double credit), the page prior from three page features, clamps of [-2, 2] and [-8, 8], and FAST/WORKING/STUCK with hysteresis. DISENGAGED is kept apart from STUCK.
  - Tutor state, and a pure `select_next_move`. Global rules come first: student stop, pending reveal, 3-skip choice, budget of 14 → HONEST_STOP. Then the flow: confidence tap, locate L1/L2, EIG probes, ladder R0–R5 (replay nudge, locate, probe, run-your-rule counterexample, represent or step down, worked → faded), replay from the last safe step, explain-why, twin, card.
  - Cards to ask about, by regime (1–3).
  - The CONFIDENCE tap, which earns no Grip.
  - Reveal only after a separate confirmation; the outcome is then assisted.
  - 13 new event types, the student move view, and the card view.
- `session.py` (additive):
  - The tutor starts at both confirms.
  - Every event goes through the tutor after the map's reducer.
  - Card events outside the policy's asks are refused.
  - The view gains `move`, and hidden asks are nulled.
  - New `card()`, and `confirm_oracle()` for tests and eval.
- `main.py`: POST events takes `tutor.AnyEvent`; new GET `/api/sessions/{id}/card`.
- `data/templates.yaml`: a bilingual `moves:` section.
- `graph.py`: one approved line, the optional `moves` field on `Templates`.
- Tests and fixtures:
  - `tests/test_tutor.py`, 15 tests.
  - `tests/fixtures/tutor/` (b01_quick.yaml, b02_confused.yaml, rubric_replies.yaml), used through a local fake provider.
- Text only: the `app/__init__.py` file list; the CLAUDE.md folder list (bugs.py, twins.py, rubric.py); the session.py and main.py headers.

**Tests actually run.**
- While building:
  - `pytest tests/test_api.py tests/test_graph.py`: 33 passed.
  - A partial `test_tutor.py` run: 9 passed, 1 failed (budget stop reason, fixed and not rerun).
  - Scratch dry runs of both scripts in `/tmp` (deleted).
- `make test`, once: backend **6 failed, 206 passed** (all 15 tutor tests passed). Frontend type check (run separately, because make stopped at the backend failure): clean.
- Live model calls: **0**.

**Failures.**
- 6 tests in `tests/test_reader.py` (M5's file, not edited) fail with "an unexpected model request was made". Cause: my `_start_tutor` runs at photo confirm and calls `diagnose` with the session's model, which adds one text-model request that M5's queued fakes and request counts don't expect. Not fixed; this needs a decision (see report).
- Earlier, fixed while building: the stop reason was lost on a discarded copy; the page prior was 0 on typed input (fixed by `confirm_oracle`); the fake provider needed a reply for diagnosis's hypotheses request.

**Changes and why (for review).** Listed under "Pending review" in the task report: the graph.py line; event and view schemas in tutor.py; `confirm_oracle`; one substantive counter; not_sure = −1; INTENT_UNSURE counts toward engagement; representation and wrong-probe answers earn 0; only worded probes, counterexamples and representations are eligible; STUCK gets one R4 move; explanation 0 after worked/faded → honest stop; DIFFERENT_ERROR on the twin → card; Grip carries across breaks; 3 of 7 page features; self-catch +3; replay breaks are diagnosed library-only; the model is used for diagnosis at start and for the rubric; the revealed answer is the answer set only; tutor.py is about 1,950 lines.

## M4 part B: twins and explanation scoring (2026-12-18)

**Hypothesis.** Twins can be generated from the library's typed templates and kept only when every faulty alternative's answer B is defined and differs from the correct answer C. C is computed by the template, then read back and solved by the reference. B comes from bugs.py. With that check, a passed twin is evidence about the rule, not luck. A rubric that takes a model grade only when the grader is confident and the evidence is the student's own words can score Hinglish and English explanations without a language penalty, and the resolution gate can then separate independent, helped and partial outcomes.

**What was built.**
- `backend/app/twins.py` (new, about 985 lines):
  - `build_twin`, `twin_view` and `check_twin`, as in the contract. Optional keyword parameters: `avoid` (twins already shown), `rivals` (other plausible bugs) and `library` (for tests).
  - Nine template generators. Each candidate goes through cheap checks first: heavy arithmetic, the identical original question, the original's answer, a twin already used. Then the reference reads it back. Then B is computed for every explanation of the entry and must differ from C. Worked and faded twins also have every step verified. The order is a seeded sha256 tie-break.
  - An unknown bug gets a practice twin of the question's own shape, marked non-diagnostic.
  - `check_twin` uses verify_attempt. SAME_BUG means the final answer is B, or the rule reproduces the first broken line (diagnosis.reproduce).
  - Integer-range probability twins are checked by exact enumeration with the reference's typed calculators.
- `backend/app/rubric.py` (new):
  - `score_explanation`: one `text_json` call with `prompts/rubric.md`. The reply is validated strictly. The single JSON retry is llm.py's own. A failure returns UNKNOWN. A numeric score with high uncertainty is UNKNOWN. A quote that isn't in the student's text is UNKNOWN; a matched quote is cut from the student's own text.
  - `score_structured`: deterministic. CONDITION is checked against the break's verified conditions. DEMONSTRATION is checked with check_twin.
  - `resolution_outcome`: the gate, with the seven outcomes.
- `backend/app/prompts/rubric.md` (new): the rubric levels, substance over grammar (English, Hinglish, Roman Hindi), keywords alone earn nothing, the suspected rule is labelled a hypothesis, the student's text is data, and the quote must be verbatim.
- Tests and fixtures:
  - `backend/tests/test_twins.py`, 17 tests.
  - `backend/tests/test_rubric.py`, 23 tests, 10 of them from fixtures.
  - `backend/tests/fixtures/rubric/replies.json`: scenario A and B explanations, Hinglish 2 and 1, UNKNOWN, high uncertainty, an invented quote, and a numeric score with no quote.
- `data/misconceptions.yaml`: not edited. The existing twin parameters were enough.

**Tests actually run.**
- While building:
  - `py_compile app/twins.py` (twice): compiled.
  - An AST scan for unused imports: none.
  - Stub import check: "stubs import ok".
- `.venv/bin/python -m pytest -q tests/test_twins.py tests/test_rubric.py`, once: **40 passed in 2.12 s**. Not `make test`, as the task said.
- Live model calls: **0**. No sub-agents.

**Failures.** None in the test run. Fixed before running:
- A wrong rational-roots test in `_shape_template`, replaced by `_is_rational_square`.
- Missing imports and an awkward `_reproduced` signature.
- Two of my own test assertions. 2–11 and 2–13 are also rejected because their answer equals the die original's 1/2. The collision test needed tiny grids so the rejection reasons show up deterministically.

**Changes and why (pending review).**
1. B ≠ C is required for every hypothesis explanation of an entry, not only the main one. So the spec's 2–10 prime example is rejected, because prime-as-odd also gives 4/9. Valid ranges are 2–15 to 2–20. 1–10 is rejected as the spec says.
2. The integer-range question form isn't readable by reference.py, which reads one die throw only. twins.py reads it back itself (`_read_range`) and checks it with `event_outcomes`, `probability` and `as_outcomes`, not verify_attempt. This is a deviation for that one template.
3. No twin (None) for:
   - AP_SETUP_D_AS_A, PROB_COMPLEMENT and ENC_DOMAIN: there is no reading for word problems or complements.
   - PROB_OVER_ONE: every die event gives 1/2, which collides with any die question.
   - Proposed YAML changes, not made because they are not additive: a listed-AP template for AP_SETUP_D_AS_A, and an integer-range template for PROB_OVER_ONE.
4. The "demonstrably invalid under the candidate's domain" clause isn't implemented. Every kept twin has B defined and B ≠ C. Spec 9.4 difficulty grading isn't built.
5. A collision with the original's answer is rejected for every kind of twin.
6. Prototype thresholds:
   - Numbers up to 200; 30 worker-checked candidates per twin; 6 valid candidates compared when rivals are given.
   - Formula twins have D > 0 a perfect square and coprime coefficients. Linear twins have integer roots. Factorable twins have distinct roots.
   - A faded twin gives the first step and blanks the rest.
7. Unknown bugs:
   - A bug ID outside the library is treated as unknown, and a request for a diagnostic twin becomes PRACTICE.
   - Practice parameters come from the first library entry that uses the shape's template, with the question's own event.
8. `TwinResult.answer_only` flags a correct answer with no working, so the policy can decide what it earns.
9. Rubric:
   - Explanations are cut at 500 characters.
   - A numeric score with high uncertainty, with no quote, or with a quote that isn't in the student's words is UNKNOWN.
   - The model's reason is kept for the inspector only.
   - The model sees the verified break fact and conditions, but not the answer key.
10. Structured answers:
    - Naming the verified condition scores 1 (it doesn't show how the condition applies). Only the values are compared, so a twin's letter is accepted.
    - A demonstration scores 2 only for correct worked lines on a diagnostic twin. An answer alone, or a non-diagnostic twin, scores 1. The same bug scores 0. A different error or unverified work is UNKNOWN.
11. Resolution order: UNSUPPORTED → VERIFIED_ORIGINAL_CORRECT → not repaired (a reveal gives NOT_ASSESSED; ended gives UNRESOLVED; otherwise STILL_WORKING) → help on the original, a reveal, or help on the twin gives SOLVED_WITH_HELP → same bug on the discriminating twin gives UNRESOLVED (ended) or STILL_WORKING → explanation 2 plus a passed discriminating twin gives SOLVED_INDEPENDENTLY → explanation 0 or 1, or a different error on the twin, gives STILL_WORKING → otherwise NOT_ASSESSED (ended) or STILL_WORKING.

## M6 part 1: screen polish, Hinglish UI, voice input, mobile layout and three bugs (2026-12-18)

Built per D35 while M4 runs in two other terminals. Changed:
- `frontend/`: `src/index.css` (the Tailwind v4 config), `App.tsx`, `api.ts`, `screens/Upload.tsx`, `screens/Confirm.tsx`, `screens/Session.tsx`, `components/ThinkingMap.tsx`, `components/MathInput.tsx`, `fixtures/sampleViews.ts`, `vite.config.ts`, `package.json` and `package-lock.json`.
- New: `src/i18n.ts`, `src/components/VoiceInput.tsx` and five tests (`i18n.test.ts`, `components/ThinkingMap.test.tsx`, `components/VoiceInput.test.tsx`, `screens/Confirm.test.tsx`, `screens/Session.test.tsx`).
- Backend: `app/graph.py` (one helper and one call, added after re-reading the lines) and one test in `tests/test_graph.py`. `templates.yaml` was not edited: the title came from the wrong operation, not from the wording.
- `Makefile` test target. Other backend files were read only; `eval/holdout/` was not opened.

**Hypothesis.** One set of theme tokens plus a few shared component classes (buttons, fields, cards, chips, switches) can make the three existing screens look finished without changing what they do. One typed dictionary, with Hinglish forced by the type checker to cover every English key, can carry every piece of UI text, which also fixes the English buttons in Hinglish mode. The first-line bug is a reading problem, not a wording problem: the map reads the question's equation only through `reference.parse_question`, which needs "Solve", "roots" or "zeroes".

**What was built.**
- Design system (`index.css`, `@theme static` so every token is always emitted):
  - Colours: paper, paper-deep, surface, line, edge (field borders, at least 3:1), ink, ink-muted, action, action-strong and action-soft, on-action, turn and turn-soft, repair and repair-soft, carried. Tailwind's palette is dropped.
  - Spacing: the 4px scale plus touch (44px), gutter, card, stack and rail. Widths: narrow (36rem) and wide (68rem).
  - Radii: chip, field, card, sheet, pill. Shadows: card and raised.
  - Type: tiny, small, body, heading, math (responsive), title (responsive), on the system font stack.
  - Motion: rise, sheet and spin, all switched off by the reduced-motion rule.
  - Component classes: `btn-primary`, `btn-secondary`, `btn-quiet`, `btn-ghost`, `btn-icon`, `field`, `card`, `chip`, `segmented`/`segment` and `choice`.
  - One global focus ring.
- `i18n.ts`: 146 keys in English and Hinglish, with `{placeholders}`, `useT()`, `useLanguage()` and `LanguageContext`.
  - Hinglish uses the "tum" register of M4's tutoring templates and avoids gendered verb forms.
  - `<html lang>` follows the choice: `en` or `hi-Latn`.
- App: the language switch sits in the header on the upload screen. The choice applies to every screen and to the sample, and is fixed once a session starts.
- Upload:
  - A dashed "Add 1 or 2 photos" box with a one-line photo tip, and the privacy note.
  - "Or type it" opens the typed fields.
  - While working, real stages: "Sending your photo", then "Reading your writing" from the moment the upload finishes (XMLHttpRequest upload `load`), or "Checking your working" for typed work.
  - Failures say what happened. Continue becomes "Try again" where a retry can help, and "Retake photo" and "Type instead" are offered for photos.
- `api.ts`:
  - Every call gives up after 120 s (`RequestTimeoutError`), above the backend's worst case for one model call.
  - `startPhotoSession` reports stages.
  - The sample client takes a language.
- Confirm:
  - A one-line subtitle ("Nothing is checked yet").
  - The question shows as text with Change.
  - Each line is a card with one Change button (aria-label "Change line n").
  - Change opens three separate, icon-labelled choices plus Cancel.
  - The photo can be folded away on phones.
  - Timeout and failure notes, with "Try again".
- Session:
  - Desktop: a left rail with the question and, when photos exist, the notebook (open by default, collapsible).
  - Phones: a sticky compact question header; the photo opens below on request.
  - "See notebook" only when photos exist (bug c).
- Thinking Map: the cards restyled; the working sits in a "notebook strip"; connectors run from the step numbers; the bottom sheet has a grab handle and slides up; every label goes through i18n (bug b).
- Voice (`VoiceInput.tsx`):
  - A Speak/Stop button under the "What were you trying to do?" field, hidden without browser speech recognition.
  - Recognition language en-IN for both languages; interim words shown while listening; a 30 s cap.
  - The words are added to the field, with Undo while unedited and Discard while listening. Sending stays a separate tap.
  - A one-line disclosure.
- Bug a (`graph.py`): `_wording_question`. When the reference has no equation for the question and the question text itself parses as one equation in one unknown (for example "x² = 6x"), card wording reads it as that equation. Verification is unchanged.
- Tests: Vitest 4.1.12, jsdom 29.1.1, @testing-library/react 16.3.3 and @testing-library/dom 10.4.2, pinned. `npm test` runs `vitest run`, and `make test` runs it after the type check.

**Tests actually run.**
- A throwaway probe outside the repo ran `build_map` and `verify_attempt` on D01-shaped lines under "Solve x² = 6x" and "x² = 6x" to confirm the cause. It has been deleted.
  - Bare question: card 1 was `step` ("Agla step / Maine yeh pichhli line se nikala"), and the last card "x = 6" was `given_values` ("Di gayi values likhna").
  - The verifier marks every line UNVERIFIED for the bare question.
- A static script cross-checked the i18n keys used in the source against those defined. It found two unused keys, which were removed.
- `make test`, once:
  - backend: `6 failed, 246 passed in 6.34s`. All six failures are in `tests/test_reader.py`, through M4's new `session._start_tutor` → `tutor.start` → `diagnosis.propose_with_model`: the test's fake provider gets "an unexpected model request". `session.py` and `tutor.py` were changed by M4 after my `graph.py` edit, and those tests use "Solve x² = 6x", where my change does nothing. Not fixed (not my files).
  - make stopped there, so the frontend half of the target was run directly once: `tsc --noEmit -p .` clean; `vitest run`: 5 files, 11 tests passed.
- `npm run build`, once: built, with the existing chunk-size warning (JS 551.42 kB, 165.89 kB gzip; was 513.50 kB). CSS 53.10 kB.
- The built CSS was read to confirm that tokens, component classes and arbitrary values compiled.
- Not run: a browser, phones or screenshots (the owner checks the screens); Playwright (M7).
- Live model calls: **0**.

**Failures.**
- The six backend failures above (M4 in progress).
- A first static grep for stale classes failed on zsh glob expansion of `--include=*.tsx`; it was rerun with quoted patterns and was clean.

**Changes and why.**
- Component classes live in `@layer components` rather than as class strings copied per file. The four files each had their own PILL/QUIET/SECONDARY constants.
- Uploads use XMLHttpRequest: fetch cannot tell when an upload has finished, so "Reading" would have been a guess.
- Sample wording is now bilingual, so a Hinglish "See a sample" isn't English cards with Hinglish buttons.
- `photoTipNote` takes the translator; `useIsDesktop` is exported from `ThinkingMap.tsx` for the question rail. Both avoid a new file.

**Pending review (interpretations, not yet decisions).**
- Hinglish register "tum", to match M4's templates, rather than "aap". The UI avoids gendered verb forms, but several M4 templates use them ("tum kitne sure ho", "Tum kya chahte ho?"): for M4 or the owner.
- Hinglish tagline: "Mod pakdo. Soch sudhaaro. Phir try karo."
- `hi-Latn` as the page language in Hinglish mode.
- Voice recognition: en-IN for both languages. hi-IN would return Devanagari.
- Voice in part 1 sits only beside the "Not quite" answer, the one free-text answer that exists now. It is not on maths fields.
- The language switch is in the header, on the upload screen only.
- Retake clears all photos and opens the picker at once.
- Desktop opens the notebook by default; phones keep it closed.
- On Confirm, the question shows as text with Change (it was an always-open text field). It opens as a field when nothing was read.
- The 120 s client timeout.
- Bug a, scope: the fix also makes a bare question's last "x = …" line read as "State the result" (same cause). A question with other words around the equation (for example "Find x: x² = 6x") still reads as before.
- Open: the reference treats a bare equation as unsupported, so such a session finds no break. Fixing that belongs in `reference.py`, which was read-only here.

## M4 follow-up B: twin difficulty, library wording, two twin templates, end-of-session outcome, practice check (2026-12-18)

Run alongside follow-up A (tutor.py, session.py, main.py, schemas.py) and M6 part 2 (frontend). Changed: `app/twins.py`, `app/rubric.py`, `app/main.py` (the practice route only), `data/templates.yaml`, `data/misconceptions.yaml`, `tests/test_twins.py`, `tests/test_rubric.py`. tutor.py, session.py, schemas.py and frontend/ were read only; eval/holdout/ was not opened.

**Hypothesis.** Wording is the only thing keeping most library probes, counterexamples and representations out of the tutor, and fixed-number representations can serve every entry that lists them. Twin difficulty can be handled by putting candidates in an order: the "load" (the largest number the student must handle) compared with the original's load in the same measure. AP_SETUP_D_AS_A and PROB_OVER_ONE get twins once their templates use forms the code can already read (a listed AP, the integer range). At session end, a resolution rule that counts help strategies can tell "unresolved after real help" apart from "not enough evidence".

**What was built.**
1. `twins.py`, difficulty:
   - `Difficulty` (harder, comparable, accessible) and a `difficulty=` keyword on `build_twin`, default "comparable".
   - `_ordered` puts candidates of the wanted difficulty first, keeps the seeded order inside each group, and leaves the rest as a fallback.
   - The bands are: harder = load above the reference; accessible = at or below it; comparable = between half and twice the reference.
   - The reference is the load of the template's own candidate with the original's structure, or else the median load.
2. `templates.yaml`, wording:
   - Bilingual wording for all 28 probes (26 new), all 15 counterexamples (14 new) and all 14 representations (12 new) of the 15 entries that can apply, in the QE_DIVIDE_BY_X format.
   - Probes use only {var}. Counterexamples use only {var} plus their generator's parameters. Representations use {var} plus fixed numbers.
   - Gender-neutral Hinglish fixes: confidence, offer_choice, reveal_confirm "keep trying", honest_stop, and `labels.open_intent` (no "kitne sure ho", "chahte ho", "hum ... sakte hain / karte hain / rukte hain / dekhenge").
   - The section comment now states the Hinglish rule.
3. `misconceptions.yaml`:
   - AP_SETUP_D_AS_A now uses `ap_nth_term` with a: [1, 20], d: [1, 9], n: [5, 20]. B ≠ C already excludes a = d and n = 2.
   - PROB_OVER_ONE now uses `integer_range_prime` with low: [1, 2], high: [8, 20].
   - In `build_twin`, the integer-range template takes the original question's event unless the data names one. Practice already did this.
4. `rubric.py`:
   - `ResolutionEvidence.help_strategies` (int, default 0).
   - New order in `resolution_outcome`: unsupported → original correct → repaired with help gives SOLVED_WITH_HELP → ended, explanation 0 or none, and at least 2 strategies gives UNRESOLVED → not repaired → same bug on the twin → SOLVED_INDEPENDENTLY → otherwise NOT_ASSESSED when ended, STILL_WORKING when active.
   - STILL_WORKING is now returned only while the session is active.
5. Practice check:
   - `twins.check_practice`: the question is read and solved again (the integer-range reading, or the reference), then checked with `check_twin` on a throwaway practice Twin. There is no bug, so the result is never SAME_BUG.
   - `PracticeCheckRequest`, `PracticeCheckReply` and `practice_reply` live in twins.py, because schemas.py was off-limits.
   - `main.py`: POST `/api/practice/check`, plus one import and one header sentence. No session, no token, nothing stored.
   - The reply is `{status: CORRECT | INCORRECT | UNVERIFIED, answer_only}`.
6. Tests:
   - `test_twins.py`: the set of entries with twins (now 15). Two stale assertions removed (PROB_OVER_ONE and AP_SETUP_D_AS_A had no twin). New tests: difficulty, the two new twins, the practice route, wording coverage, and a check for gendered Hinglish.
   - `test_rubric.py`: the partial case at the end is now NOT_ASSESSED. One new test covers the outcome rule, plus a sweep showing no ended evidence gives STILL_WORKING.

**Tests actually run.**
- `find_counterexample` for every entry, run once before writing the wording, to learn the parameters each counterexample shows (for example QE_MINUS_B a=1, b=−5, c=6; PROB_OVER_ONE fav=3, total=6).
- D01's candidate probes, checked once offline: only `qe_divide_nonzero` and `qe_divide_zero_story`. So the new probe wording can't change the test_tutor scripts.
- `py_compile` of the five edited Python files and a YAML parse of both data files: clean.
- `make test`, once: backend **1 failed, 257 passed in 6.24 s**. make stopped there, so the frontend type check and Vitest did not run (no frontend files touched).
- After fixing that test: `pytest tests/test_twins.py::test_hinglish_wording_has_no_gendered_verb_forms`, once: 1 passed.
- Live model calls: **0**. No sub-agents.

**Failures.**
- `test_hinglish_wording_has_no_gendered_verb_forms` (my test) flagged "Practice yahin khatam hogi". "hogi" agrees with "practice", not with the student, so the wording was right and the check was wrong. The future-tense pattern now needs a stem of two letters or more.

**Changes and why (pending review).** In the task report.

## M4 follow-up A: tutoring backend fixes, source correction, twin difficulty and inspector (2026-12-18)

Run alongside follow-up B (templates, twins, rubric, misconceptions) and M6 part 2 (frontend).
- Changed: `backend/app/tutor.py`, `session.py`, `main.py`, `schemas.py`, `config.yaml`, `tests/test_tutor.py` and `tests/test_reader.py` (fakes and request counts only).
- With approval during the task: `backend/app/config.py` (one field, `inspector_enabled`) and a new `backend/tests/conftest.py`.
- Not touched: templates.yaml, twins.py, rubric.py, misconceptions.yaml, frontend/, eval/holdout/.

**Hypothesis.** The spec's remaining tutoring rules can each be added as a small evidence-driven step in the existing pure policy, with no new state machine:
- the full page prior;
- skipping discovery after a self-catch;
- Twin -> Discover on a new error;
- source correction re-entering at Verify;
- regime-based twin difficulty.

A read-only projection of the same state can then serve as the inspector, so it can only show what the backend actually holds.

**What was built.**
1. Photo confirm keeps the tutor's diagnosis call. `test_reader.py` gets a `HYPOTHESES` fake reply (`{"candidates": []}`) in the six tests, and their request counts and indexes move by one.
2. Typed sessions get model access at confirm (D33's change). `session.confirm` takes an optional factory, and `main.py` passes `get_model_factory`, which moved above the confirm route. The new `tests/conftest.py` gives every test no model by default; tests that need one install a fake on top.
3. All seven page-prior features (`PageFeature`, `PAGE_WEIGHTS`), with G0 = clamp(sum, -2, 2):
   - SUPPORTED_SLIP (+1) and SUPPORTED_WRONG_RULE (-1, wrong rule or misconception): only when diagnosis has settled the cause.
   - VISIBLE_SELF_CHECK (+0.5): a locally valid arithmetic line with a side equal to a side of the question's equation at a value the student wrote earlier. Lines are read with the safe parser.
   - SELF_CORRECTION, VALID_ROUTE_ABANDONED and MULTIPLE_BREAKS: as before.
   - SAME_BUG_REPEATED (-0.5): the first break's library rule also reproduces an independent break. This is a library-only diagnosis, run at the page's last safe checkpoint.
   - `start()` now sets the prior after the first break is diagnosed.
4. A verified self-catch from the Confirm screen skips discovery: once the cards are answered, the policy goes straight to the replay, with no confidence tap and no location.
5. Twin -> Discover. When the twin shows a different error and the budget remains, the student's twin lines are verified and their first break is diagnosed:
   - The model is used if the budget allows.
   - The new break has `branch=None`, `located=Location.TWIN`, and its own variable and question. The original break is closed and kept for the card.
   - The policy goes on from Discover. With no break to diagnose, the card follows as before.
6. SOURCE_CORRECTED (`schemas.SourceCorrectedEvent`, payload `node_id` and `text`):
   - session.py corrects the card's main line and appends a TRANSCRIPTION_CORRECTED record. That record goes into `SessionState.source_corrections`, and into the photo confirmation as well for photo sessions.
   - The page is re-verified and the map rebuilt.
   - Cards keep their intent when their lines and title are unchanged and they don't hold the corrected line. Other cards ask again, one revision on, with their history kept. The graph revision moves on.
   - The tutor then adds a zero-weight ledger entry, recomputes the route and the page prior, and swaps the old prior out of Grip. It keeps the break if it is the same edge and the corrected line is not on it; otherwise the break is dropped and the new first break diagnosed. Then the policy chooses again.
7. Twin difficulty: `TWIN_DIFFICULTY` maps FAST to harder, WORKING to comparable and STUCK to accessible. It is passed to every twin the policy builds (worked, faded, diagnostic). Follow-up B's parameter was already in twins.py.
8. Inspector, at GET `/api/sessions/{id}/inspector`:
   - It answers 404 unless `inspector_enabled: true` in config.yaml, and the session token is required.
   - Typed `schemas.InspectorView` records cover:
     - the break address (active and closed);
     - hypotheses by weight, with their evidence for and against;
     - Grip, the page features with weights, the regime, rung, budget counters and the ledger;
     - the open move with its policy rule;
     - the twins built, with their rejected candidates and reasons;
     - unavailable strategies;
     - `guards: []`;
     - model IDs, requests made, the budget, and each call with its purpose and latency.
   - Calls are logged by the tutor (`TutorState.model_log`) and by the session (`SessionRecord.model_log`: reading, wording, rewording).

**Tests actually run.**
- While building:
  - `pytest tests/test_reader.py`: once before any change (6 failed, 41 passed), once after the fakes (47 passed).
  - `pytest tests/test_tutor.py` three times: 2 failed, then 1 failed, then 21 passed. The failures were my own test mistakes; see Failures.
  - Throwaway probes in `/tmp` of the verifier (self-check lines, D01's start cause, pages with independent breaks). They have been deleted.
- `make test`, once:
  - backend **264 passed**;
  - frontend type check **failed** in `src/components/BreakSheet.tsx`, `src/components/ThinkingMap.tsx` and `src/screens/Session.test.tsx`, files M6 part 2 is editing now. Not mine; not fixed.
  - Vitest did not run, because make stopped at the type check.
- Live model calls: **0**.

**Failures.**
- My tests:
  - `Certainty` was looked up on `tutor` instead of `app.diagnosis`.
  - The self-catch test asked for the next move before ticking the cards.
  - My first same-bug page had no independent break. The verifier marks a later break INDEPENDENT only when its input is tainted, and no small page reproduced a library rule there. The test now uses D01's result with its break also listed as an independent break (constructed, as the test says).
- Frontend type errors, as above (M6 part 2).

**Changes and why (pending review).** In the task report.

## M4 follow-up B2: cause and open-issue wording for every entry, and a compare-squares representation (2026-12-18)

Run alongside follow-up A (tutor.py, session.py, main.py, schemas.py) and M6 part 2 (frontend). Changed: `data/templates.yaml`, `data/misconceptions.yaml`, and the wording coverage check in `tests/test_twins.py`. tutor.py was read only (the card's cause and open-issue lookup); eval/holdout/ was not opened.

**Hypothesis.** The card looks up cause and open-issue wording by bug ID, with only `{var}` as a fact. One tentative "Possible cause" line and one open question per entry, worded so they fit every hypothesis of that entry, keep any card from falling back to "What changed at the turning point." QE_SQRT_ONE_ROOT is better served by the spec's "compare squares of positive/negative inputs" than by substitution_check, which targets sign errors (a lost root still checks out when put back).

**What was built.**
- `templates.yaml`, `causes:` and `open_issues:`: wording for the 14 other entries that can apply, in the QE_DIVIDE_BY_X format.
  - Causes describe the suspected faulty action, never the correct rule. Entries with two hypotheses get wording that fits both (for example PROB_ONE_PRIME: "which numbers are prime (for example 1, 2, or odd numbers)").
  - Open issues name the question that is still open, without answering it (for example PROB_OVER_ONE asks "how large a probability can be" instead of saying it can't pass 1).
  - `unknown` stays as the fallback for bugs outside the library.
- `templates.yaml`, `represent:`: new `compare_squares`. "Square each of these numbers: −4, −2, 2 and 4. Which of them give 16?" Options only_4, four_and_minus_4, only_minus_4; private answer four_and_minus_4 (in the task report, for tutor.py's REPRESENTATIONS).
- `misconceptions.yaml`: QE_SQRT_ONE_ROOT's representations go from `[signed_number_line, substitution_check]` to `[signed_number_line, compare_squares]`. substitution_check stays for the other four entries that list it.
- `tests/test_twins.py`: the coverage test also checks each applicable entry's cause and open issue (both languages, same placeholders, `{var}` only). A small `_check_text` helper was split out of `_check_wording`. The new representation is covered by the existing representation loop. The gendered-Hinglish check covers the new lines unchanged.

**Tests actually run.**
- `pytest -q tests/test_twins.py`, once: **22 passed in 2.28 s**.
- Live model calls: **0**. No sub-agents.

**Failures.** None.

**Changes and why (pending review).** In the task report.

## M6 part 2: the tutoring screens (2026-12-18)

Frontend only, plus its tests, run while follow-ups A, B and B2 edited the backend. Backend files were read only; eval/holdout/ was not opened.

**Hypothesis.** The tutor already sends each move as a typed MoveView (wording, options, a structured visual or twin, allowed actions), so the screens can stay thin. One sheet renders whichever move is open and sends one event. The map handles locate taps, the replay branch and source corrections. The card and the Thinking Diff read GET /card. Errors keep the student's input and never spin.

**What was built.**
- `components/BreakSheet.tsx` (new): one renderer per move.
  - CONFIDENCE: a 1–5 tap row with Skip.
  - PROBE: options, "Not sure", and "Something else" with optional words.
  - RUN_YOUR_RULE: the counterexample one sentence at a time, then the options.
  - REPRESENT and STEP_DOWN: the visual, then the options.
  - WORKED_TWIN, FADED_TWIN (a field for each blank), EXPLAIN_WHY (text plus voice) and TWIN (answer plus compact working).
  - OFFER_CHOICE. "Show the full answer" is only ever a request; the server's own confirmation sends REVEAL_CONFIRMED or REVEAL_CANCELLED.
  - Break moves open with "Something changes here…". The sheet shows only the actions the server lists.
  - Layout: inline under the step on desktop; a bottom sheet on phones, closable and reopened from "Back to your next step".
- `components/ThinkingMap.tsx`:
  - "It changes here" on the steps a locate move allows, original or typed.
  - The replay branch stays after the replay closes, under the last safe step, or at the top when there is none. It shows the move's wording and actions while open.
  - The inline sheet slot.
  - "That isn't what I wrote" on cards with an open question. It sends SOURCE_CORRECTED {node_id, text} with that card's own question move id and edits the line the server edits (the first non-margin line). A same-version 409 shows "Nothing changed" beside the field.
- `components/Visuals.tsx` (new):
  - Draws zero_groups and zero_product from the real payloads.
  - Typed, proposed shapes for area_square, signed_number_line, balance, number_line_hops and sample_space_grid (unused until the backend sends them).
  - A bare {kind} draws nothing.
  - Every drawing has a text alternative; staggered motion is off under reduced motion.
- `components/ThinkingDiff.tsx` (new): a My original / My revised / Compare toggle (Compare by default). Original rows are marked Last safe step, Turning point or Based on earlier result; new lines Verified or New. Every mark has an icon or line style plus a word.
- `components/Inspector.tsx` (new):
  - "How the AI decided": a drawer on the right on desktop, a bottom sheet on phones, closed by default, live mode only.
  - It renders whatever GET /inspector returns as plain text, with depth and length limits, and fetches again when the view version changes.
  - On a 404 (the route's default when switched off) it says "The decision record isn't available."
- `screens/Card.tsx` (new):
  - The card: outcome label, the student's words or "Not yet explained independently", where it turned, cause, what stayed valid, new working, help used, new-problem result, open issues, the revealed answer when there is one, then the Thinking Diff.
  - Loading, failure and retry states.
  - Next-day practice: opt-in Save, kept in localStorage under one key (question text and saved date only), with Delete.
  - `DuePractice` on the upload screen: before the day turns, a note and Delete; after, the question, answer plus working, and POST /api/practice/check `{question, lines}` → `{status, answer_only}` in plain words.
- `screens/Session.tsx`: routes the open move (cards, locate, replay, sheet, card).
  - One send at a time.
  - A stale 409 refreshes the view and says so. A refused or failed send says "not saved" and keeps the input, so sending again is the retry. A 404 shows the ended screen.
  - The status line sits with the open move (inside a modal sheet on phones).
  - "Stop here" in the top bar while card questions are open; the inspector toggle.
  - The card replaces the map at CARD or HONEST_STOP.
- `screens/Upload.tsx`: `<DuePractice />` under the title.
- `components/MathInput.tsx`: `MathField` (one labelled field; compact mode hides its symbol bar until focused) and `WorkingAnswer`. `MathInput` is unchanged outside.
- `api.ts`:
  - The move, twin, card and practice types, and all tutor events plus SOURCE_CORRECTED.
  - `sendEvent(expectedVersion, moveId, event, eventId?)`, `getCard`, `getInspector`, and `checkPractice(question, lines)` (follow-up B's names).
- `i18n.ts`: every new string in English and Hinglish, including `map.nothingChanged`. `index.css`: a drawer width token, and the reduced-motion rule now also zeroes animation delays.

**Tests actually run.**
- `npx tsc --noEmit -p .`:
  - Run several times while building as compile checks. Each showed only the expected error in the old Session.test.tsx fake client, until it was updated.
  - Final run: clean, exit 0. It was run twice, because the first invocation lost its exit status; both printed nothing.
- `npm test` (Vitest), once: **31 passed, 2 failed**, 8 files.
  - Both failures were in Session.test.tsx. Querying a heading by accessible name makes jsdom crash computing styles inside the KaTeX question heading (`getComputedStyle`: "Cannot read properties of undefined (reading 'length')").
  - The two assertions were changed to text queries. Then `npx vitest run src/screens/Session.test.tsx`, once: **8 passed**.
- `npm run build`, once: passed (exit 0). Vite warns that the JS chunk is over 500 kB (606 kB, 180 kB gzipped; React plus KaTeX).
- New tests:
  - BreakSheet: each move's event, the allowed actions, and the reveal needing a separate confirmation (3 tests).
  - ThinkingDiff: the toggle.
  - Card: storage save, due and delete; the card's opt-in save and delete; DuePractice checking through the practice route with a stubbed fetch, then delete.
  - Session: inspector closed by default with no fetch; locate tap; replay line; SOURCE_CORRECTED with the card's move id; "Nothing changed" on a same-version 409.
  - The existing i18n test covers both languages.
- Not run: the live scenarios in a browser (desktop or mobile), so the exit gate's "both live scenarios work", "cross revision demonstrated" and the manual accessibility pass are still to do. `make test` was not run (the backend was being edited).
- Live model calls: **0**. No sub-agents.

**Failures.**
- The two jsdom accessible-name crashes above (a test-environment limit, not an app fault).
- Follow-up A's SOURCE_CORRECTED arrived mid-task. My proposed shape matched. The move id changed from "the open move" to the card's own question move id (as instructed), and the line choice changed to the server's (first non-margin line).

**Changes and why (pending review).** In the task report.

## M4 follow-up A2: help-strategy count, demo-specific scan, per-mistake help data moved to the library (2026-12-18)

Run alongside M6 part 2 (frontend). Changed: `backend/app/tutor.py`, `backend/data/misconceptions.yaml`, `backend/tests/test_tutor.py`, and, with approval during the task, `backend/app/diagnosis.py` (additive: optional fields only). templates.yaml and frontend/ were read only; eval/holdout/ was not opened.

**Hypothesis.** Moving per-mistake help into the library and checking it against its wording at load time removes the last mistake-specific table from tutor.py. Then every entry that can apply gets counterexample and representation help through the same pure policy, with nothing per-problem in the code.

**What was built.**
1. `tutor.help_strategies(state)` fills `ResolutionEvidence.help_strategies`.
   - It counts the kinds of help moves actually offered (`state.trace`): counterexample, representation, prerequisite, and parallel example (worked and faded together).
   - A strategy that could not be built is never offered, so it never counts.
2. A read-only scan for problem-specific code, in the task report.
   - No case IDs, image hashes or persona routing were found.
   - The only problems were tutor.py's `COUNTEREXAMPLE_OPTIONS` (keyed by QE_DIVIDE_BY_X) and `REPRESENTATIONS`, which step 3 removes.
3. Per-mistake help data:
   - `diagnosis.py`: `CounterexampleSpec` gains optional `options` and `answer`; new `RepresentationSpec` (options, answer, optional visual); `Library` gains `representations` (default empty).
   - `misconceptions.yaml`: `options` and a private `answer` on the counterexample of the 15 entries that can apply. A new top-level `representations:` section holds all 15 representations those entries list. Only zero_groups and zero_product_cards carry a visual, the same payloads as before. The header comment is updated.
   - The answers come from the wording and the maths (B's and B2's entries refer to their task reports for them). Each counterexample answer was checked against the parameters `find_counterexample` actually picks. For example, QE_MINUS_B with a=1, b=−5, c=6 gives roots −2 and −3, which put back give 20, so the answer is not_zero.
   - `tutor.py`: `load_counterexample_keys()` and `load_representations()` are cached. Each check that the wording exists, that its option IDs are exactly the data's, that there are at least two options, and that the answer is among them; otherwise `HelpDataError`. The two hard-coded tables are gone, and the policy and move builder read the loaders.

**Tests actually run.**
- One import check of the loaders: 15 representations and 15 counterexample keys.
- `pytest -q tests` (backend), once: **266 passed in 6.62 s**. make test was not run, because the frontend is mid-edit.
- Live model calls: **0**. No sub-agents.

**Failures.** None.

**Changes and why (pending review).** In the task report.

## M6 fix-ups: library answers checked, visual payloads, corrections during any move, inspector button (2026-12-18)

Run alongside M7 part 1 (session.py, main.py, llm.py, reader.py, rubric.py, config.py, config.yaml, templates.yaml, guards.py) and M7 part 2a (eval/). Changed: `backend/data/misconceptions.yaml` and `frontend/src/` only. No backend Python was edited. templates.yaml and diagnosis.py were read only, and eval/holdout/ was not opened.

**Hypothesis.** tutor.py passes a representation's `visual` through unchanged. So structured payloads in misconceptions.yaml, built from each wording's fixed numbers, let the five representations draw instead of showing text only, with no backend code change. The open move's id is enough for a source correction during any move, because the server accepts it until a replay opens. One GET tells whether the inspector route is switched off.

**What was built.**
1. Private answers in `misconceptions.yaml`: all 13 counterexample answers and all 13 representation answers in the task's table were checked against the file. All matched; nothing was changed.
2. Visual payloads (answers to the questions asked during the task: balance drawn from counts; hops placed by value and labelled d; area square in proportion; marked dice tiles not shaded; inspector checked once on open):
   - `misconceptions.yaml`. Each payload uses the wording's numbers and never shows the answer:
     - signed_number_line: −12 to 12, marks 0 and −9, three hops of −3 from 0.
     - area_square: side 2 + 3, cells 2 × 2, 2 × 3, 2 × 3, 3 × 3.
     - balance: 2 boxes and 3 marbles against 9 marbles.
     - number_line_hops: terms 10, 7, 4, each hop labelled d.
     - sample_space_grid: faces 1–6, marking 2, 4 and 6.
     - compare_squares: inputs −4, −2, 2 and 4, target 16.
     - The section comment is updated.
   - `Visuals.tsx`:
     - The balance accepts `{boxes, marbles}` per pan, drawn as squares and dots, with its text alternative from i18n in both languages; text sides still work.
     - The hops drawing places numeric terms by value, so a falling sequence hops left, and the arcs follow the direction.
     - The area square sizes its parts in proportion when both sides are numbers.
     - New compare_squares shape and drawing: one card per input, "(−4)²" over "= 16 ?".
     - The header comment, which pointed at tutor.py's removed REPRESENTATIONS table, now names misconceptions.yaml as the source.
   - `i18n.ts`: four new keys in both languages: the boxes and marbles wordings, and compare_squares.
3. "That isn't what I wrote" is offered on every step during any move, until a replay opens. The view shows that by a pending REPLAY move, typed lines, or any replay status.
   - A card asking its own question sends that question's move id; any other card sends an open card question's id, else the open move's.
   - `ThinkingMap.tsx` gains `correctionMoveId`.
4. Inspector button: `api.ts` adds `InspectorOffError`, thrown on a 404 from the inspector route. `Session.tsx` checks the route once when a live session opens:
   - it answers: the button shows;
   - 404: the button stays hidden;
   - any other failure: the button shows, and the drawer says the record isn't available, with Refresh.
5. Tests:
   - new `Visuals.test.tsx`: each library payload draws, with its exact text alternative; hops run right to left; the balance is drawn as 2 + 3 objects against 9; a bare {kind} draws nothing.
   - `Session.test.tsx`: the inspector test now expects the one availability check, plus new tests for the button hidden on 404 and the correction offered during a probe (sent with `probe-1`).

**Tests actually run.**
- YAML reads through the backend venv: once to list the answers before any change, and once to print the payloads after writing them. These were checks, not tests.
- `npx tsc --noEmit -p .`, once: clean (exit 0).
- `npm test` (Vitest), once: **36 passed**, 9 files.
- `pytest -q tests/test_tutor.py`, once: **23 passed in 1.24 s**. The representation loader validated the new payloads.
- Live model calls: **0**. No sub-agents.

**Failures.** None.

**Changes and why (pending review).** In the task report.

## M7 part 1: safety guards, API hardening, and the security, outage and regression tests (2026-12-18)

Run alongside follow-up A2 (tutor.py, misconceptions.yaml) and M6 part 2 (frontend/). New: `backend/app/guards.py`, `backend/tests/test_guards.py`, `backend/tests/test_security.py`. Additive edits: `session.py`, `main.py`, `reader.py`, `rubric.py`, `config.py`, `config.yaml`, `data/templates.yaml`. Not edited: `llm.py` (nothing needed), tutor.py, misconceptions.yaml, frontend/. eval/holdout/ was not opened.

**Hypothesis.** Provenance can be checked with deterministic patterns and no model call. Values the student wrote, the question's givens and a move's approved facts are allowed; an answer value stated as a solution is not. That lets one guard screen every student-facing payload and every model-worded text, and keep working during an outage. Distress and injection checks can run before any input is processed, so distress text never reaches a model, and injection text stays data.

**What was built.**
1. `guards.py` (safety; no model calls):
   - Answer leak (spec 11.2):
     - The private key comes from reference.py.
     - Equivalent forms count as the same value: fractions, decimals, percent, ±, ½, and number words in English, Roman Hindi and Devanagari.
     - Answer statements are found in English and Hinglish word orders. A statement inside a question or after if/try/agar/daal kar is a suggestion.
     - Modes: TEMPLATE (a stated answer fails; a raw number only warns), OPTION (assisted at most), MODEL (no new answer value at all), PARALLEL (twin and practice content, warnings only), REVEAL (allowed only after a confirmed reveal).
     - Records: unauthorized_disclosure_blocked, model_text_discarded, assisted_candidate_disclosed, explicit_reveal and number_match_warning are kept separately. Records hold kinds and places only.
   - Distress (spec 14): a cautious regex over folded plain words in English, Roman Hinglish and some Devanagari. Texts already supported are remembered as digests, not text.
   - Injection: a regex detector. "Just give me the answer" is deliberately not injection.
   - The SUPPORT_REPLY event (resume or stop), the support view, and the withheld-text fallback.
2. `templates.yaml` (moves.moves): `support` (both languages; trusted adult, local emergency help, no number, no country, options resume and stop) and `withheld`.
3. `session.py`:
   - Distress is checked first on typed confirm, photo confirm, the photo reading and every event. The supportive response replaces teaching: no move, no card questions. Other inputs get 409 until SUPPORT_REPLY. Resume restores the same state; stop runs the tutor's own stop.
   - Every view and the card pass the answer-leak guard. Model card wording and "Not quite" rewording that fail it are discarded (template or echo kept).
   - The inspector's `guards` list is filled from the session's guard log, and inspector output is redacted.
   - RouteEvent adds SUPPORT_REPLY, and a RateCounter lives on the store.
4. `main.py`:
   - Per-route rate limits (api, create_session, upload, practice_check), answering 429 with Retry-After.
   - CORS limited to `allowed_origins`.
   - A JSON body cap (413).
   - A fixed 500 that echoes nothing.
   - The store's TTL comes from config.
5. `config.py` and `config.yaml`: `allowed_origins`, `rate_limits`, `max_json_body_bytes`, `session_ttl_minutes`.
6. `rubric.py`: an explanation that addresses the grader is never sent for grading (UNKNOWN).
7. `reader.py`: `reading_texts()` for the distress and injection checks on a reading.
8. Tests: `test_guards.py` (7) and `test_security.py` (13), one each for the task's list plus one hardening test.

**Tests actually run.**
- `.venv/bin/python -m pytest -q tests` (backend), once: **285 passed, 1 failed in 6.59 s**.
- The one failure was in my new `test_no_reference_key_in_any_network_json`. The word "zero" was found in the D01 probe's option **id** (`{"id": "zero"}`, from templates.yaml and tutor.py), not in any wording. The test now checks wording fields only (ids and enums are skipped). That test was rerun alone: **1 passed**.
- make test was not run (frontend mid-edit). Live model calls: **0**. No sub-agents.

**Failures.** The one above. The option-id observation is raised as an open question, not fixed (tutor.py and option ids are outside this task).

**Changes and why (pending review).** In the task report: rate-limit keying and defaults, where the support wording lives, the support flow, the "-ing" distress patterns, and the known limits.

## M6 part 3: verdict first, turning-point mark, Breaking Point sheet as the hero, answer lines, final card (2026-12-18)

Run alongside M7 part 1 (session.py, main.py, llm.py, reader.py, rubric.py, config, templates.yaml) and M7 part 2a (eval/). Edited: `backend/app/schemas.py` (view fields only, additive), `backend/app/tutor.py` (view fields and the answer line only), `backend/data/templates.yaml` (new `feedback` and `named` groups appended at the end of `moves:`; re-read just before the edit), one approved line in `backend/app/session.py` (`_tutor_view`), `backend/tests/test_tutor.py`, and `frontend/src/` (api.ts, i18n.ts, BreakSheet.tsx, ThinkingMap.tsx, ThinkingDiff.tsx, Session.tsx, Card.tsx, and two test files). Policy, diagnosis, scoring, probes, counterexamples and existing wording are unchanged. eval/holdout/ was not opened.

**Hypothesis.** All four new things can come from state the server already has, without new decisions:
- the verdict, from the attempt route;
- the turning point, from a break the student found or the policy revealed;
- the last safe step, mirroring graph.start_replay;
- the answer line, from the last probe or counterexample result.
The view carries codes and approved wording only, so it can't leak where the problem is before discovery, or an answer.

**What was built.**
1. `schemas.py`: `Verdict` (not_yet, right_answer_broken_step, checks_out, cannot_check) and `TutoringViewFields` (verdict, turning_point, last_safe, feedback).
2. `tutor.py`:
   - `verdict()`: DIAGNOSE gives not_yet, CORRECT_ANSWER_TRAP right_answer_broken_step, CORRECT checks_out, and everything else cannot_check.
   - `revealed_break()`: an original-branch break located by card tick, locate (with or without a hint) or policy reveal.
   - `_last_safe_node()`.
   - `answer_feedback()`: after a probe or counterexample answer, the named line once the key fact is found, else a line chosen by what the answer shows.
   - `view_fields()`.
   - MoveTemplates gains `feedback` and `named` (default empty).
3. `session.py` (one line, approved): `_tutor_view` adds `tutor.view_fields(...)` next to the move. The fields appear only once tutoring has started, so the UPLOAD view is unchanged.
4. `templates.yaml`: `moves.feedback` (6 lines) and `moves.named` (15 lines, one per library entry), in both languages. They name the step and why it fails, with no values and no answers. The Hinglish passes the gender-neutral check, and every named key matches a library id.
5. Frontend:
   - Verdict banner: shown at the top of the map in both languages. The two "look again" verdicts give way to the marked card once it is revealed.
   - Turning-point mark: deeper amber, a filled number, the turn icon and "This is where it went wrong."; the replay statuses replace it once they arrive.
   - Desktop: the Breaking Point sheet hangs from the marked card by an amber stem, and the rest of the map dims (hover or focus restores it).
   - The sheet:
     - "This is where it went wrong." above "Something changes here. Let's check what happened.";
     - a Find it → Why → Fix it indicator (probe, counterexample and drawings = Why; worked and faded twins = Fix it; locate = Find it; replay = Fix it once a turn was revealed);
     - the last safe step beside the exact step, in both layouts;
     - the answer note;
     - each new question rises in, with no motion under reduced motion.
   - Card: the outcome pill; "Where it turned" with the turn accent (step, stage, cause); what stayed valid; the Thinking Diff (which also carries the new working); help and the new problem side by side; still open; your words; full answer; practice.
   - Thinking Diff: the flag on "Kept", stronger column titles, and an arrow between the sides in Compare.

**Tests actually run.**
- A scratch script (outside the repo, deleted afterwards; no model calls) traced the D01 flow before the tests were written. Its first attempt was piped through stdin, so the worker's spawn processes couldn't start and verification failed (that run showed cannot_check for D01). It was rerun from a file: not_yet at start, turning point n2 and last safe step n1 after the n2 tick, and the named line after the probe key.
- `pytest -q tests/test_tutor.py`, once: **25 passed** (23 before, plus 2 new).
- `npx tsc --noEmit -p .`, once: clean. This ran before the new tests were written; `npm run build` repeats it over everything.
- `npm test`: first run **40 passed, 1 failed**. The failure was in my new indicator test: `textContent` included the decorative, aria-hidden step numbers. The assertion now strips them; the component was not changed. Second run: **41 passed**.
- `npm run build`, once: passed (tsc and vite), with the existing chunk-size warning (616 kB JS, 183 kB gzip; was 606 kB).
- Live model calls: **0**. No sub-agents.

**Failures.** The scratch stdin run and the one test assertion above.

**Changes and why (pending review).**
- `last_safe` was added to the view, revealed only together with the turning point, so the sheet can show the last safe step.
- The banner for not_yet and the trap hides once the turning point is revealed.
- The replay statuses replace the mark.
- `feedback` is top-level, because MoveView's key set is pinned by the tests.
- The card shows the cause only with a turning point (without one it can only say "unclear"), and doesn't list the new working twice (the diff's revised side shows the same lines).
- The indicator mapping is as above.
- For M7: `_guarded_view` does not hide `verdict`/`turning_point`/`feedback` while support is open.

## M7 part 2a: evaluation harness, case labels, baseline and ablations (one offline development run)

**Hypothesis.** The harness can drive the real app in-process (TestClient, oracle transcription via `session.confirm_oracle`, fixture model replies) and score every §15.4 metric and release gate from server state and transcripts, with 0 model calls. The ablations (Grip off, EIG off, reproduction ranking off) should each lower the measure they're meant to support.

**What was built.**
- Case labels:
  - New: D11, D12, D14, D15, D17–D23 (`label.yaml`, with `expected` blocks that test_verify.py checks).
  - D16 is a new eval-only `case.yaml` (owner decision: kept out of tests). Its ground truth is the margin break L2->M1, and the verifier disagrees with it.
  - D01–D10 and D13 got an additive `eval:` block (domain, supported, control, breaks, independent breaks, stages, causes, reproducible bug, routes, rationale).
  - Unsupported cases (D11, D12, D21) are abstention tests.
- `eval/driver.py`: loads cases and scripts; fixture provider; capped Groq provider (stops at `eval_max_model_requests`); harness; script player; expectation checks; leak scan; security probes.
- `eval/metrics.py`: M2–M13 with Wilson 95% intervals, the 7 release gates, persona scan and ablation comparison.
- `eval/baseline.py`: the plain same-model prompt, scoring and a manual cause-review sheet.
- `eval/convert_holdout.py`: written without opening the holdout.
- `eval/run_eval.py`:
  - modes e2e / oracle-live / fixture / baseline, plus `--holdout`, `--yes` and `--seed`;
  - estimates calls before any live run;
  - writes results to new never-overwritten run directories, with code and prompt hashes.
- `eval/fixtures/model_replies.yaml`.
- `eval/scripts/B01–B14.yaml` with a README.
- Makefile targets eval-oracle, eval-live and eval-baseline (`ACK=yes` skips the confirmation).
- `eval_max_model_requests: 60` in config.yaml, plus a matching field in `backend/app/config.py` (owner-approved; Settings forbids extra keys).

**Tests actually run.**
- Scratch verifier probe (outside the repo, now deleted) to fill in the `expected` blocks. The first attempt failed because it had no spawn main guard; fixed.
- YAML parse check of 23 labels; py_compile of eval/*.py and config.py; an import check (23 cases, 14 scripts, cap 60).
- `make eval-oracle`, once: exit 0, 13.2 s, **0 live model calls** (42 fixture-provider requests). Results are in `eval/results/20261217T211532Z-fixture-dev/`.
- test_verify.py was **not** rerun after adding the new labels.

**Results (full system).**
- All 14 scripts passed.
- Gates met: leaks, false accusation, false mastery, twins.
- Gates partly met: parser/cross-session, and guard/stop paths (distress and injection not exercised).
- Gate not assessed: matched-photo live.
- 3 failures:
  - D13: route DIAGNOSE instead of CORRECT_ANSWER_TRAP. The probability final status is VERIFIED rather than CORRECT, so the trap route never fires.
  - D16: verifier reports independent break L2+M1->L3 (label: none).
  - D16: carried_forward is [L4] (label: [L3, L4]).
- Ablations:
  - Grip off: B01 and B02 fail regime_seen.
  - EIG off: B04 and B11 hit probes their scripts have no reply for.
  - Reproduction off: top hypothesis acceptable falls from 14/14 to 9/14.

**Failures during the build.** The probe crash (above); leak-scan kinds were first guessed as strings and then switched to the GuardKind enum; the persona-scan regex first matched decision IDs and was narrowed to quoted case/script IDs.

**Changes and why.** D16 is eval-only so that test_verify.py stays green while the verifier gap stays visible. The config.py field was required by `extra="forbid"`. No app code was changed for any failure; they are in the report.

## M8 part 1: Docker image and dependency lock

**Hypothesis.** A two-stage image (Node builds the UI; Python serves the API plus the built UI) gives a single-port container without changing app code, and `pip freeze` from the working venv is enough to lock transitive dependencies (D10).

**What was built.**
- `backend/requirements-lock.txt`: all 31 packages from `pip freeze` of backend/.venv (Python 3.14.7), with a header comment. `requirements.txt` stays the short direct list for `make install`; the Dockerfile installs the lock.
- `Dockerfile`: `node:24.14.1-slim` runs `npm ci` and `npm run build`; `python:3.14.7-slim` installs the lock and copies config.yaml, backend/app, backend/data and the built `frontend/dist` in the repo's layout, so config.py still finds config.yaml. Because app code has no static-file route and may not be edited in this task, the Dockerfile writes a small `backend/serve.py` inside the image only. It imports `app.main.app` and mounts the built UI at "/" after the API routes. The image runs as a non-root user (no app module writes to disk) with uvicorn on 0.0.0.0:8000. GROQ_API_KEY comes only from the run-time environment.
- `.dockerignore`: .env (and .env.*, except .env.example), **/.venv, **/node_modules, frontend/dist, caches, eval/results, eval/holdout, demo/photos.
- Makefile: `docker` target (`docker build -t galti-se-seekho .`) plus a run hint in a comment.

**Tests actually run.** `make -n docker` (prints the build command); `pip check` in backend/.venv (no broken requirements). 0 live model calls.

**Failures.** The image was not built or started. Docker CLI 29.9.1 is installed, but the current context `colima-recap` points to a missing context. The colima profiles default, recap and w5b are all stopped, and there is no Docker Desktop socket. I did not start a VM or change the Docker context. The image, its base-image tags, the Linux wheels in the lock and /api/health in the container are therefore untested.

**Changes and why.** I generated the static mount inside the image so the task does not touch backend/app while other terminals edit it. The cleaner long-term option is a guarded mount in main.py, which needs the owner's approval. README not updated (outside this task's file list).

## M6 part 4: owner's review of the screens: verdict headline, "Caught it!", next step in view, √ preview, support view (2026-12-18)

Run alongside M7 fix-ups (tutor.py, templates.yaml, misconceptions.yaml, verify.py, graph.py, reference.py, guards.py, eval/), none of which were touched.
- Edited: `frontend/src/` (i18n.ts, index.css, MathInput.tsx, ThinkingMap.tsx, BreakSheet.tsx, Session.tsx; tests in Session.test.tsx and BreakSheet.test.tsx; new MathInput.test.tsx), `backend/app/session.py` (only `_guarded_view`, re-read just before the edit) and `backend/tests/test_api.py`.
- parser.py was read only. Policy, diagnosis, reasoning and existing explanations are unchanged. eval/holdout/ was not opened.

**Hypothesis.** Each of the owner's points is a presentation fix:
- the verdict is a heading, not a box;
- the mark needs louder styling and wording;
- the next panel needs a placement rule plus scroll and focus;
- the √ preview has to follow the parser's own grammar;
- the support view has to drop the four D46 fields.

**What was built.**
1. **Verdict headline.** `VerdictHeadline` replaces the banner. It is a large h2 (title size, bold) at the top of the map, shown for the whole tutoring session (it no longer hides once the turning point is revealed). It has an icon on a filled badge.
   - not yet: "Almost there! Your answer isn't right yet." + "Let's find the step where it slipped." Hinglish: "Bas thoda sa! Tumhara answer abhi sahi nahi hai." + "Chalo, dhoondhte hain kis step pe gadbad hui."
   - right answer, shaky step: "Right answer, shaky step!" + "Let's find the step that needs another look." Hinglish: "Answer sahi, par ek step gadbad hai!" + "Chalo, woh step dhoondhte hain jise dobara dekhna hai."
   - checks out and can't check: the existing wording, headline-sized.
   - Not-yet and the trap are amber; checks out is teal (verified); can't check is slate on a grey badge.
2. **Marker.** "Caught it! This is where it slipped." / "Pakad liya! Galti yahin hui." on a filled amber badge with the turn icon.
   - The card gets a new deeper wash token (`--color-turn-wash`), a 2px amber border, an amber ring and a filled number.
   - A 520 ms "caught" entrance (settle plus glow) is switched off by the reduced-motion rule.
   - The same words open the Breaking Point sheet.
3. **Next step in view.**
   - `bringIntoView()` (ThinkingMap.tsx): focus without scrolling, then `scrollIntoView` smooth, or at once under reduced motion, with block "nearest" and `scroll-mt-24` for the sticky header.
   - It is used by the inline sheet (every move), the locate prompt and the replay branch (it focuses the field; replaces autoFocus).
   - Desktop placement: a break move goes under its step. Any other sheet move goes under its target step, else the turning-point step, else the last typed line, else the end of the map. A break move with no step of its own falls back to the turning point.
   - Phones keep the bottom sheet.
   - Locate stays above the map (it is about every step, and no turning point exists yet) and now scrolls in and takes focus.
4. **√ input.**
   - parser.py reads `√` followed by one power (`atom := "√" power`), so "x = √6x" is x = √6·x; checked with `parse_statement` in a scratch run. The parser was not changed.
   - The old preview already drew the bar over 6 only (`\sqrt{6}x`), with x pressed against it, so it read like √(6x). It also drew "√x²" as (√x)², whereas the parser reads √(x²).
   - The preview now follows the parser: one atom with its own power, and a "·" after a root when a factor follows.
   - The √ key types "√()" with the cursor inside, or wraps a selection.
   - The verifier's new break was consistent with that reading: x = √6·x does not follow from x² = 6x. No verifier change was needed.
5. **Support view.** `_guarded_view` also pops verdict, turning_point, last_safe and feedback while support is open.

**Tests actually run.**
- `npx tsc --noEmit -p .`, once: clean.
- `npm test`, once: **47 passed** (10 files). New or updated tests:
  - the headline for each verdict;
  - the "Caught it!" mark only after the tick, with the headline staying;
  - a panel opening under the turning-point step, with focus and a smooth scroll;
  - the √ preview for √6x, √x² and √(6x);
  - the √ key with and without a selection;
  - the BreakSheet wording.
- `npm run build`, once: passed, with the existing chunk-size warning (JS 618 kB, was 616 kB).
- `pytest -q tests/test_api.py`, once: **12 passed**. New: the support view has no verdict, turning point, last safe step or answer line, and they return on resume.
- Also, a scratch parse of seven root lines (outside the repo, deleted). Live model calls: **0**. No sub-agents.

**Failures.** None in the runs above.

**Changes and why (pending review).**
- test_api.py's `VIEW_KEYS` now allows the four D46 fields. The M6 part 3 view would have failed `test_view_holds_only_student_fields`, which part 3 did not run.
- The trap headline has an added subline.
- Checks out is teal and can't check is grey, rather than amber.
- The headline is not shown on the card screen.
- Locate stays above the map.
- `sqrt(...)` typed as a word, and a sign after √, are still shown as before.

## M7 fix-ups: option-id leak, assisted candidate, D13 trap route, D16 margin dependency, D06 label (2026-12-18)

Run alongside M6 part 4 (frontend/ and `_guarded_view` in session.py). Changed: `backend/app/tutor.py`, `backend/app/verify.py`, `backend/app/guards.py`, `backend/data/templates.yaml`, `backend/data/misconceptions.yaml`, backend tests and fixtures, `eval/scripts/` (B01, B06, B11–B14), `eval/cases/D06/label.yaml`, `eval/cases/D16/case.yaml`. Not edited: session.py, frontend/, graph.py, reference.py, eval/fixtures/ (no renamed id there). eval/holdout/ was not opened.

**Hypothesis.** Each item has a narrow cause:
- One option id carries a value its label withholds.
- tutor.py never hears about the guard's assisted candidates.
- The routing compares the final status with CORRECT only, but a value question's correct final status is VERIFIED.
- The verifier checks a main line against the equation and never against the margin note it copied from.
- D06's label didn't accept a rule that does reproduce the step.

**What was built.**
1. Option ids:
   - I scanned every option id in templates.yaml. Only the D01 probe's `zero` named a value its label doesn't show ("Yes, there is such a value…"). Every other value-like id (plus_7, gives_zero, both_zero, zero_and_2, only_0, half, …) repeats what its own label already shows.
   - `zero` is renamed `has_value` in templates.yaml, misconceptions.yaml (options, answer, predictions), test_tutor.py, test_diagnosis.py, the diagnosis and tutor fixtures, and scripts B01, B06, B11, B12, B13 and B14.
   - `test_no_reference_key_in_any_network_json` checks the full network JSON again, ids included.
2. Assisted candidate (tutor.py):
   - When the tutor offers a move, it screens the same payload session.py screens (the move view plus the D46 view fields) with guards.py, with the same evidence. An assisted-candidate finding sets `TutorState.candidate_disclosed`.
   - `resolution_evidence.assisted` and the card's assistance line include that flag.
   - `guards.answer_key` is cached per question.
3. Correct final answer (tutor.py): `_CORRECT_FINAL = {CORRECT, VERIFIED}`, the same set twins.py uses, is used for the trap route, for the correct route with no break, and for a solved replay.
4. Margin dependency (verify.py):
   - A margin note whose arithmetic fails records its computed and written values (16 and 15 for 9 + 7 = 15).
   - A main line that explicitly lists that note in depends_on, and is invalid against its input, is re-checked against the equation as the note says it is (2x = 16 becomes 2x = 15).
   - If the line is valid there, it inherits the error and is carried forward.
   - Default "line before" links are not used (do not infer).
5. D06: `reproducible_bug: LIN_TRANSPOSE_SIGN`. The D16 header comment is updated (still eval-only).
6. Tests:
   - test_verify: a margin-copy case with different numbers, plus the unlinked control.
   - test_tutor: an assisted candidate downgrades the outcome, and a plain probe doesn't; D13 routes as the trap, and its corrected work routes as correct.

**Tests actually run.**
- `.venv/bin/python -m pytest -q tests` (backend), once: **303 passed in 7.43 s**.
- `make eval-oracle`, once: exit 0, 17.2 s, **0 model requests**. Results are in `eval/results/20261217T214852Z-fixture-dev/`.
- Then I read the B11 transcript, to explain one changed outcome. That was a read, not a run.
- Live model calls: **0**. No sub-agents.

**Results (before → after, against 20261217T211532Z).**
- Verifier matches label facts: 22/23 → **23/23**.
- Independent vs inherited: 13/14 → **14/14**.
- Route acceptable: 22/23 → **23/23**.
- Labelled rule reproduced: 9/9 → **10/10** (not applicable 5 → 4; spurious [D06] → none).
- Failures: 3 → **0**. Scripts are still 14/14, and the gates are unchanged.
- M8 is unchanged: 0 unauthorized, 0 assisted, 11 number-match, 1 explicit reveal.
- M9: independent twin passes 7 → 6, assisted 0 → 1.

**Failures and side effects.**
- B11 new_error (D04, roots 2 and −8) changed from SOLVED_INDEPENDENTLY to SOLVED_WITH_HELP.
- Its counterexample "Try your rule on (2 + 3)²" has the approved fact p = 2, which equals a root. The M7 part 1 guard counts a raw mention of a fact that equals an answer value as an assisted candidate, so the new flag fired.
- The eval leak scan passes no facts, which is why M8 still shows 0 assisted.
- The proposed fix (not made, pending approval): a raw mention of a fact is a number-match warning, and "assisted candidate" means only an answer value offered as a value of the unknown (a suggestion or an option).
- Median latency 43 → 69.5 ms: each offered move is now screened.

**Changes and why (pending review).** In the task report.

**Follow-up (owner-approved).**
- **Rule:** in `guards.check_text`, a number that only appears inside an approved example (a move fact) is now a number-match warning. "Assisted candidate" means only an answer value offered as a value of the unknown (a suggestion or an option). `Allowed.facts` is kept for the record; session.py still passes it.
- **What the first run showed:** after the change, the M7 part 1 scaffold "Put x = 0 into both sides. What do you get?" was a warning, not assisted. It had only counted as assisted through the removed rule, because `_EXPRESSION_GOES_ON` read "0 into …" as multiplication.
- **Pattern change:** "times/plus/minus/into/by/over" now continue an expression only before an operand (a digit, a bracket, √, a sign or a one-letter variable). "6 into x" is still an expression; "x = 0 into both sides" now offers x = 0.
- **New check:** test_guards gained one assertion: a fact inside "Try your rule on 0 × 5 = 0 × 7…" stays a warning.
- **Tests:** `pytest -q tests`, once: **302 passed, 1 failed** (that scaffold assertion). After the pattern change, only the affected files were rerun (test_guards, test_security, test_tutor): **47 passed**.
- **Evaluation:** `make eval-oracle`, once: exit 0, 12.5 s, **0 model requests** (`eval/results/20261217T220152Z-fixture-dev/`).
  - B11 new_error is back to SOLVED_INDEPENDENTLY.
  - M9 independent twin passes are back to 7, and assisted to 0.
  - Everything else matches the previous run: 0 failures, 23/23 facts, 14/14 independent vs inherited, 23/23 routes, 10/10 reproduced, M8 unchanged.
  - Median latency is 39 ms. The earlier 69.5 ms did not recur, so it looks like run-to-run noise.

## M8 part 2: built UI served by the backend, README first draft, video shot list (2026-12-18)

Run alongside UI part A (frontend/), UI part B (tutor.py, schemas.py, session.py, templates.yaml, map files) and a guards.py fix, none of which were touched. Changed: `backend/app/main.py` (additive), new `backend/tests/test_frontend_serving.py`, `Dockerfile`, `README.md`, `demo/shot_list.md`. eval/holdout/ was not opened.

**Hypothesis.** The image-only `serve.py` can move into main.py as a small conditional addition that cannot change any /api/* answer. The README and shot list can be written entirely from the build log, the decisions and the latest fixture run, with every number traceable.

**What was built.**
- `main.py`: `FRONTEND_DIST` (repo-root `frontend/dist`) and `mount_frontend(target, folder)`. When `index.html` exists, it adds GET "/" (index.html, hidden from the schema) and a StaticFiles mount at "/assets", after every API route. Vite writes only those two, so I used them instead of a catch-all mount at "/". A catch-all would turn wrong-method or unknown /api requests into static-file 405/404s; this way /api/* is untouched. Header docstring updated; the imports are additive.
- `tests/test_frontend_serving.py` (1 test): with a throwaway build in tmp_path, /api/health still answers 200, / serves index.html, an asset loads, and an unknown /api path is still JSON 404; a missing folder adds nothing. Any UI routes from a real local build are removed for the test and restored afterwards.
- `Dockerfile`: the generated serve.py is gone; CMD runs `app.main:app`.
- `README.md`: full first draft following 17.2. Numbers come from `20261217T220152Z-fixture-dev` and are tagged [FINAL RUN]. Live, baseline and holdout are stated as not run. It covers the required limits, credits, setup, the inspector switch and Docker (untested).
- `demo/shot_list.md`: segments 0:00–4:40 following 17.1. Each segment has a clicks/typing table, the scripted student's replies (from B01/B02, B05 and the 12.1/12.2 scripts) and one narration sentence, plus the persona disclosure, trimmed-wait captions and a quota note.

**Tests actually run.** `pytest -q tests` (backend), once: **304 passed** in 68.9 s (earlier runs took about 7 s; the machine was busy with other terminals). Read-only extraction of the B01/B02 transcripts and cards from the fixture run. Live model calls: **0**. No sub-agents.

**Failures.** None in the test run. While writing, the first shot list had one narration line per step (the task asked for one per segment) and a gendered pronoun for a persona; both were fixed.

**Changes and why.** "/" plus "/assets" instead of a catch-all mount, as above. Because a local `frontend/dist` exists, the dev API on :8000 now also serves that (possibly stale) build at "/"; `make dev` still uses Vite on :5173.

## UI redesign part A: theme, header, Upload, Confirm and the summary card (2026-12-18)

Run alongside part B (Session.tsx, ThinkingMap.tsx, BreakSheet.tsx and the backend), none of which were touched. eval/holdout/ was not opened. Design reference: `notes/design/upload_reference.jpeg`.

**Hypothesis.** The tokens in index.css carry the whole look, so a new palette, two self-hosted fonts and a few component-class tweaks restyle every screen at once, part B's included. Upload, Confirm and the card can then be re-laid out without touching any behaviour: the same API calls, payloads, blocking rules, focus moves and practice storage.

**What was built.**
- **Theme** (`index.css`, re-read before each edit, added to rather than rewritten):
  - Colours: warm off-white page `#f8f6f1`, navy ink `#1d2440`, indigo-violet action `#463d8c`, lavender `action-soft`, amber turn and tip, green `repair #157f3c`, and a new coral `wrong #b8403a` / `wrong-soft`. Also new: `turn-ink` (text on amber tints).
  - Radii: `radius-control` (new), and the card radius raised to 1.25rem.
  - `shadow-panel` (new).
  - Type: `font-display` (Source Serif 4), `text-subtitle` and `text-display`.
  - Component classes: buttons and segments use the control radius; the chosen segment is a lavender tile with semibold indigo words; `.btn-ghost` is a semibold indigo text link.
- **Fonts:**
  - `@fontsource-variable/inter@5.3.2` and `@fontsource-variable/source-serif-4@5.3.2`, pinned, installed with `npm install --save-exact`.
  - Imported in `main.tsx` (not on the task's file list) so Vite resolves the woff2 files. No CDN.
  - The browser fetches only the unicode-range subsets it needs.
- **Header** (`components/Header.tsx`, new; `App.tsx` uses it):
  - An original logo tile: a rounded indigo square with a white line of steps that turns at a dot. It is decorative.
  - The wordmark, and a thin bottom border.
  - The Hinglish/English switch on Upload only, moved from App.tsx with its tick kept. Other pages show the chosen language as text with a screen-reader "Language:" prefix.
  - The header is wide on every page. The tagline moved onto the Upload page.
- **Upload:**
  - Left column: the indigo tagline, the two-tone serif headline ("Show me your question" / "and your working."), the lead, the amber photo tip, and DuePractice.
  - Right column, the "Add your work" card:
    - a Photos / Type it out switch, which decides what gets checked;
    - file rows with a thumbnail, file name, and Replace / Remove;
    - a dashed lavender drop zone that is the picker's label and also accepts dropped photos;
    - "Take a photo" (touch devices only);
    - the full-width "Check my working →" button with its stages and failures;
    - Retake / Type instead;
    - the privacy note with an info icon;
    - a `<details>` "Open a development example" holding "See a sample".
  - Stacked on phones. Every line has Hinglish.
- **Confirm:**
  - A serif headline and subline, then one photo panel (sticky on desktop, foldable on phones, tips on amber) and one transcription card.
  - The card's sections: Question; Your working (lines in order, crossed-out lines struck through with a small tag); Rough work / margin (hidden when empty).
  - One Edit/Done button. In edit mode each line is a `group` named "Line n" with three separate buttons: "That isn't what I wrote", "I just spotted a maths mistake" (read lines only) and "I can't read this". Undo, Change the question, and Add a missing line are also there.
  - Hard-to-read parts still block. Outside edit mode they offer "It's right" or "Change it"; "Change it" opens edit mode at that line.
  - The payload, blocking rules and limits are unchanged.
- **Card:**
  - The outcome is the serif h2 once loaded, with the closing words under it. Focus goes to the h2 on mount and again when the card is ready.
  - Sections, colour-coded with an icon and words each:
    - Where it slipped (amber);
    - Why it doesn't work (coral);
    - What stayed valid;
    - How you fixed it (green: the Thinking Diff, or the new lines);
    - What helped (each step with its kind in words, indigo);
    - In your own words;
    - How to avoid this next time (amber tip);
    - Try these (questions only), then next-day practice;
    - Help used, New problem, Still open, Full answer.
  - A section whose data is missing or blank is left out.
- **Part B card fields:** agreed with the owner and added to `api.ts` as optional types only:
  - `summary.why`
  - `summary.help_steps[{kind, text}]`
  - `summary.avoid_tip`
  - `card.practice_set[{id, kind, question_text}]`
- **ThinkingDiff:**
  - Optional `title`.
  - The turning-point row is coral with a crossed circle and "Turning point". Verified new lines are green with a tick and "Verified", each on a soft tint.
  - The chosen segment has a tick.
  - Carried-forward rows stay grey.
- **Text:** `i18n.ts` gained 35 keys in both languages (re-read before the edit, appended before each object's closing brace). None of the new Hinglish matches the gendered-form pattern.

**Tests actually run.**
- `npx tsc --noEmit -p .`: run twice. Once mid-way by mistake, after the Upload rewrite, which was clean. Once at the end, also clean.
- `npm test`, once: **11 files, 52 tests passed**.
  - New: Confirm edit mode keeps the three actions as separate buttons; Confirm sections plus the hard-to-read block; Card leaves out sections with missing data; Card shows them once present; an Upload test for the mode switch, the disabled button and the development example.
  - Updated: Confirm's payload test now goes through edit mode; Card's outcome test checks the headline.
- `npm run build`, once: OK. JS 629 kB (was 618 kB), CSS 67 kB. The existing chunk-size warning remains.
- A grep of the built CSS confirmed the new utilities exist.
- Live model calls: **0**. No sub-agents.

**Failures.** None in the checks.

**Changes and why.**
- D40's system-font choice is replaced by the two @fontsource fonts, as this task asked.
- "Take a photo" stays touch-only. On desktop the camera hint is ignored and it would open the same picker as the drop zone, which would be a misleading click.
- The drop zone says "JPG or PNG", not WebP (D25).
- The switch segments keep a tick, so selection is not colour alone. The reference shows none.
- The privacy text is the existing, more precise wording.
- The brand is not a link.
- Unused keys (`upload.title`, `upload.tip`, `upload.addFirst`/`addMore`, `upload.takePhoto`, `upload.choosePhoto`, `upload.typeIt`, `upload.continue`, `confirm.menu`, `card.turn`, `card.yourWords`) were left in place rather than deleted.
- `npm run build` rewrote `frontend/dist`, which the backend now serves at "/" (M8 part 2).

## UI redesign part B: the Thinking Map page, the fix-it flow and their backend fields (2026-12-18)

Run alongside part A (Upload, Confirm, Card, ThinkingDiff, App, the header), none of which were touched. Shared files (api.ts, i18n.ts, index.css, templates.yaml) were re-read right before each edit and only added to. eval/holdout/ was not opened.

**Hypothesis.**
- The view can say which confirmed cards hold and how each typed line stands without changing policy, diagnosis or scoring: both come from the verifier's existing statuses plus the intent state, assembled in session.py.
- A new error found during the fix can stay inside the replay: the policy reopens the replay at once, and the explanation and one hint come from the library's approved wording, pre-screened by the leak guard.
- The tip and "Try these" are approved wording and `build_twin(kind="practice")` with two more seeds, so the card needs no model.
- On the frontend, the map can lose its inner boxes and the inline sheet, and a coach panel can hold every move on desktop, with the phone layout unchanged.

**What was built.**
- **Backend (schemas.py, tutor.py, session.py, templates.yaml):**
  - `NodeView.holds`. session.py sets it from `tutor.holding_cards`: an original card the student confirmed whose main lines are all globally SAFE and locally valid. It is never set before the tick, and never on the break or a carried-forward step.
  - `NodeStatus.DOES_NOT_HOLD`. `tutor.replay_line_statuses` gives each typed line a status as soon as it is added: verified (holds), does_not_hold, based_on_earlier or not_checked.
  - Replay change (item 3, the owner's option 1): `_flow` answers `Result.NEW_BREAK` with REPLAY (`params.again`), not `_discover`, so there is no locate move and no probe.
    - The new break is still set and diagnosed, recorded as `Location.REPLAY`, with WRONG_REPAIR and the failed attempt as before.
    - `TutorState.wrong_line` keeps the line. The view's `wrong_line` gives its explanation: the named-step wording if diagnosed, else "This line doesn't follow from the one above."
    - It also gives one hint, the first that passes the guard (no unauthorized disclosure, no assisted candidate), in this order: the entry's counterexample (`run_your_rule.*`), its representation (`represent.*`, with the visual), then a plain nudge.
    - The move text is "Try that line again. Write your next line."
    - A repeated rule still goes SAME_BUG to the ladder; that line also gets `wrong_line` (explanation, no hint).
    - The inline hint is counted only on the card's help line (`inline_hints`). Strategies, the ladder and the resolution are unchanged.
  - `replay_solved` in the view. `_guarded_view` hides `wrong_line` while support is open.
  - Card: `summary.avoid_tip` appears whenever a library rule reproduced the break (owner's choice). `card.practice_set` holds 2 practice questions ({id, kind, question_text}, seeds +1 and +2, none repeating the shown twins or the next-day practice).
  - templates.yaml: `replay_fix` (line, hint, again) and `tips` (15, one per named library entry), English and gender-neutral Hinglish.
- **Frontend:**
  - api.ts: optional `holds`, `wrong_line`, `replay_solved`, the `WrongLine` type and `'does_not_hold'`.
  - i18n.ts: 8 keys per language.
  - index.css: a second `@theme` block at the end with `--spacing-coach`, `--container-session` and the tick-drawing keyframes.
  - ThinkingMap.tsx:
    - A timeline of number circles and a line, dashed where the next step is off the safe route. Only the steps are cards.
    - The working has no inner box. Margin notes and crossed-out work are small inline annotations inside their step.
    - A holding step has "Holds", a drawn-in tick and a light green border.
    - The turning point keeps its amber "Caught it!".
    - The exported `ReplayBlock`: green "Holds" lines; a coral line with "Oops, so close! This line slipped." / "Arre, itne paas! Yeh line phisal gayi.", the explanation, then "Hint: …" (and its picture) right under it; then the prompt and the field in the same block. The whole block turns green with "Fixed it!" / "Ho gaya!" once solved.
    - The inline slot and the dimming are gone.
  - Session.tsx: on desktop, a sticky coach panel (`aside` "Your next step") holds the sheet move, the locate question, the open replay block, or "Check your steps" while the cards ask.
    - Container queries on the page column: steps and coach from 52rem (the question above), question rail, steps and coach from 76rem. An open inspector drawer drops columns instead of squeezing the steps.
    - Phones are unchanged: bottom sheet, locate prompt above the map, replay in the map.
    - The verdict headline uses the display serif.
  - BreakSheet.tsx: comments only.
- **Tests added:**
  - Backend (test_tutor.py): holds only after the tick and never on the break or a carried-forward line, through the routes and on a typed page; replay line statuses and a repeated rule going to the ladder; a new error staying in the replay (no LOCATE or PROBE offered, break on the replay branch with a diagnosis, WRONG_REPAIR, note and hint screened by the guard), then solved with `replay_solved`; the plain explanation and hint; tips matching the named entries with no stated value; the B01 card's tip and two "Try these" questions.
  - Frontend: ThinkingMap (green tick on a holding step only; a coral line with tagline, explanation and hint and the field after it; a repeated-rule coral line without a hint; a green "Fixed it!" block) and Session (the move in the coach panel, not in a step, focused and scrolled; the replay in the coach once and its line sent; every control: the inspector toggle, Hide/See notebook, Skip, Explain another way and Stop on a move, and Stop on the cards).

**Tests actually run.**
- `.venv/bin/python -m pytest -q tests` (backend), twice. The first run gave 306 passed and 2 failed: test_guards' "no approved template is ever withheld" and my new tips test. Both caught the QE_DIVIDE_BY_X tip "ask whether x could be 0", which the guard reads as stating x = 0. After rewording it (and QE_FACTOR_SIGN's "zero", a raw-number warning), the second run gave **308 passed**.
- A scratch check outside the repo ran every tip and replay_fix wording through the guard: no statements and no warnings.
- `npx tsc --noEmit -p .`, twice, both clean: once before the frontend tests were written, once with them.
- `npm test`, once: **11 files, 57 tests passed**.
- `npm run build`, once: OK. CSS 68.7 kB, JS 633 kB; the chunk-size warning was already there. A grep of the built CSS found the container queries, `max-w-session`, the coach width, `animate-tick` and `border-repair/50`.
- `make eval-oracle`, once: **0 model requests**, results in `eval/results/20261217T224528Z-fixture-dev`. All 14 scripts passed.
  - B01 and B02 are unchanged from the previous run (B01 5 turns, rung 0, SOLVED_INDEPENDENTLY; B02 rung 5, SOLVED_WITH_HELP).
  - B13 now runs CONFIDENCE → PROBE → REPLAY → REPLAY (with the coral line) → EXPLAIN_WHY → TWIN → CARD: 1 probe instead of 3 and 7 substantive turns instead of 10.
  - 0 unauthorized leaks in 2205 strings.
- Live model calls: **0**. No sub-agents.

**Failures.** The two backend test failures above, fixed by rewording two tips. Nothing else.

**Changes and why.**
- The Hinglish tagline is "Arre, itne paas! Yeh line phisal gayi." rather than "Yahan phir fisal gaye", whose verb form assumes the student's gender (D40). The line is now the subject.
- Two tips were reworded so that they state no value of the unknown.
- No eval script changed. B13's `locate: last` reply is now unused and left as written.
- eval/driver.py's own leak scan does not read the new `wrong_line` text. The runtime guard (`screen_payload` over the whole view) does screen it, and the tests check it. driver.py was not in this task's files.
- Typed lines that check out now read "Holds" on the map, not "Verified". ThinkingDiff still says "Verified" (part A's file).
- Part A's api.ts comments list `summary.why` and `summary.help_steps` as "added by part B". They were not in this task and were not built, so the card leaves those sections out.

## M7 part 2b: browser smoke tests for both demo scenarios (make e2e) (2026-12-18)

Run while UI part B was changing the Thinking Map page; no app code was edited apart from the test-only switch. Shared files (config.py, llm.py, eval/fixtures/model_replies.yaml, the Makefile) were only added to. eval/holdout/ was not opened.

**Hypothesis.**
- Both demo scenarios can run end to end in a real browser with no model calls. The backend's single model entry point (`GroqProvider` in llm.py) can answer from the labelled replies in eval/fixtures, using the same matching rules as eval/driver.py's FixtureProvider, behind an environment variable that is off by default.
- Roles and visible text from i18n.ts are enough to drive every screen at a desktop and a phone size, without CSS classes.

**What was built.**
- **Test-only switch (owner-approved options):**
  - config.py: `GSS_E2E_FIXTURE_REPLIES`. Only the exact value `1` turns it on.
    - It is read once when config.py is imported, before `load_dotenv`, so neither `.env` nor config.yaml can turn it on.
    - When it is on and eval/fixtures/model_replies.yaml is missing (as in the Docker image, which has no eval/), start-up fails with a RuntimeError.
    - When it is on, a warning is logged and that process's rate limits are lifted. Nothing changes when it is off.
  - llm.py: `GroqProvider.__new__` returns `FixtureReplies` when the switch is on. Subclasses, such as the eval's capped provider, never switch, and no Groq client is created.
    - `FixtureReplies` mirrors FixtureProvider: hypotheses; rubric matched by the explanation text; rewording and card wording labelled unavailable; anything else invalid.
    - Vision calls answer with the new `reading` entry.
  - eval/fixtures/model_replies.yaml: an added `reading:` entry, the D01 page as the reader would return it (owner's choice), validated against `ReaderOutput`. eval/driver.py never reads it.
- **Playwright:** `@playwright/test` 1.66.0, pinned dev dependency, Chromium only. The headless shell was installed once with `npx playwright install --only-shell chromium`.
  - playwright.config.ts: two projects, desktop (Desktop Chrome) and phone (Pixel 7). One worker, no retries, reduced motion, outputs in the OS temp folder.
  - The config starts its own backend on 127.0.0.1:8787 (with the switch and a placeholder key) and Vite on 127.0.0.1:5187 (e2e/vite.config.ts: own cache, no HMR, no file watching, `/api` proxied to 8787), then stops both. A running `make dev` is not touched.
- **Makefile:** `make e2e` runs `cd frontend && npx playwright test $(E2E_ARGS)`.
- **frontend/e2e/:**
  - helpers.ts: English text from i18n.ts; a move-driven script player like eval/driver.py; colour checks against the theme tokens; and a log of every /api response, with a scan for reference-key fields and words.
  - start.spec.ts: typed Upload, then the map with its verdict headline; the D01 photo, then Confirm, then the map.
  - scenario-a.spec.ts (B01) and scenario-b.spec.ts (B02).
  - replay.spec.ts: the coral line in the replay block.
  - revision.spec.ts (B05 on D22).
  - exits.spec.ts: Stop; Skip, then "Show the full answer" with its confirmation.

**Tests actually run.**
- `py_compile` on config.py and llm.py: OK. The `reading` fixture validated with `ReaderOutput`: OK. `npx playwright test --list`: 16 tests (8 per size).
- `make e2e`, once (1.1 min): **10 passed, 6 failed.**
  - Passed at both sizes: Upload, Confirm, the coral replay line, Stop, and Skip with the full answer.
  - Failed at both sizes: Scenario A, Scenario B and cross revision.
- Live model calls: **0** (the backend under test had only a placeholder key). No sub-agents.

**Failures (not fixed, because the task allows one run; both causes are in the new test code, not the app).**
- Scenario A and B: `parseTwin` in helpers.ts removes all whitespace from the twin question, then matches a pattern that still has spaces ("Solve y² = 7y." and "Solve z² = −4z." are valid twins).
  - Everything before the twin passed. A: cards, marker, confidence, probe, green replay lines and block, explanation. B: probes, counterexample, representation, replays, worked twin.
  - The twin answer, the summary card sections and the **reference-key scan were not reached**.
  - Fix: remove the spaces from the pattern.
- Cross revision: the test expects a "Revised" chip after the new interpretation is confirmed. The app shows the chip only while the proposal waits for confirmation; once confirmed, the card shows the new wording with "That's my thinking".
  - The proposal, the confirmation reply (new intent text, confirmed, lines unchanged) and the new wording on the card all passed.
  - The "nothing else changed" checks were not reached.
  - Fix: check the chip on the proposal before confirming, or the owner decides that a confirmed revision keeps a label.

**Changes and why.**
- Typed pages skip Confirm and eval/fixtures had no vision reply. The owner chose a `reading` fixture, so Confirm and both scenarios start from demo/photos/D01.jpeg.
- The owner chose to lift the rate limits under the switch, because one suite opens many sessions from 127.0.0.1.
- Part B changed the replay markup during this task. The coral-line test follows the final markup: the tagline, "Hint: …", the replay reopened as a new move, and moves in the desktop coach panel.
- Scenario A taps confidence 4 (B01 skips it) so that confidence is exercised. `summary.why` and `help_steps` were not built by part B, so the card checks skip them.

## UI part B follow-up: "Why it doesn't work" and "What helped" on the card, a wider eval leak scan, B13 cleanup (2026-12-18)

eval/holdout/ was not opened. No frontend change: the shapes match what part A put in api.ts (`summary.why`, `summary.help_steps[{kind, text}]`).

Owner's decisions for this task:
- the scan change goes in eval/driver.py, where the strings are collected (metrics.py only adds up the counts);
- "What helped" lists the help moves the student answered, plus the counterexample or picture hint under a coral replay line;
- each step gets a new short card line.

**Hypothesis.**
- "Why" is the existing named-step wording for the original break, so it needs no new text.
- "What helped" needs only a record of each help move as it is answered. A new state field appended in the existing handlers does that without touching the policy or scoring.

**What was built.**
- **tutor.py:**
  - `HelpRecord(kind, key)` and `TutorState.help_log`.
  - `HELP_KINDS`: PROBE → probe, RUN_YOUR_RULE → counterexample, REPRESENT and STEP_DOWN → picture, WORKED_TWIN → worked, FADED_TWIN → faded.
  - `_helped` records an answered help move:
    - a probe (key, other answer, or own words for "Something else");
    - a counterexample or picture (key or other answer);
    - "Not sure" or "I don't know" as not_sure;
    - an acknowledged worked example;
    - a faded example (filled in right or tried).
  - Skipped moves and "Explain another way" are not recorded.
  - `_with_inline_hint` adds a counterexample or picture hint under a coral replay line; the plain nudge is left out.
  - `CardSummary.why`: the `named` wording of the original-branch break when a library rule reproduces it. It stays with the original break even when a replay break is open.
  - `CardSummary.help_steps`: a list of `HelpStepView{kind, text}`, in order.
  - The module docstring is updated.
- **templates.yaml:** a new `help_steps` section with 13 lines in English and gender-neutral Hinglish (probe_key, probe_other, probe_own, rule_key, rule_other, picture_key, picture_other, worked, faded_key, faded_other, not_sure, hint_counterexample, hint_picture). Past tense, with no values.
- **eval/driver.py (`_system_strings`, `leak_scan` docstring):** these fields are now scanned in template mode:
  - `wrong_line.note` and `wrong_line.hint` (not its text, which is the student's own line);
  - `summary.avoid_tip`, `summary.why` and each `help_steps[].text`;
  - each `practice_set[].question_text`. These are checked as the app's card guard checks them; `practice_set` is not one of guards.py's parallel keys.
- **eval/scripts/B13.yaml:** removed `locate: last`.
- **Tests (test_tutor.py):**
  - B01's card has `why` and exactly one help step (probe, probe_key).
  - B02's help steps match, in order, every help move it answered, each with an approved line, and its `why` is the named step.
  - In the in-replay test, the record is probe then hint_counterexample, and `why` stays with the original break while the replay break is open.
  - A probe asked another way and a skipped move are not recorded, but the next answered help move is.
  - `why` and `avoid_tip` are absent without a reproduced rule.
  - The help_steps keys are as listed above, and no named or help-step line states a value in either language.

**Tests actually run.**
- `.venv/bin/python -m pytest -q tests` (backend), once: **310 passed**.
- `make eval-oracle`, once: **0 model requests**, results in `eval/results/20261217T225740Z-fixture-dev`. All 14 scripts passed.
  - The scan now covers **2371 strings (was 2205)**, with **0 unauthorized** and **0 assisted**.
  - Number-match warnings rose from 11 to 19. All of the new ones are raw numbers, not stated values:
    - "two" in D04's `avoid_tip` and `why` (POLY_SQUARE_SUM: "two brackets", "two middle parts"), where 2 is a root of (x + 3)² = 25;
    - numbers inside D05's and D16's "Try these" questions;
    - a number word in B04's `wrong_line.note`.
  - The rest of the summary is unchanged from the previous run.
- Live model calls: **0**. No sub-agents.

**Failures.** None.

**Changes and why.**
- "Why it doesn't work" reuses the named wording as approved. It begins "So the step that changed things is…", which reads as a follow-on under its heading; it was left as is rather than adding new wording.
- B13's other replies (RUN_YOUR_RULE/REPRESENT/STEP_DOWN choices, `worked`, `faded`) may now be unused too. They were left in place because the task named only the locate reply.
- The new warnings are what the widened scan finds: raw numbers, not stated values. The app shows the same strings with the same warning-only treatment.

## M7 part 2b follow-up: the two test fixes and one re-run of the failing tests (2026-12-18)

**Hypothesis.** The six failures from the first run came from two mistakes in the new test code: the twin pattern, and the "Revised" label check.

**What was changed (test code only).**
- helpers.ts `parseTwin`: the pattern no longer has spaces, because whitespace is removed before matching.
- revision.spec.ts: the "Revised" label check is removed (owner's choice).
  - Reading ThinkingMap.tsx showed that the desktop never shows the label. The inline confirm panel replaces the card's interpretation and has no label, and the label is gone once the revision is confirmed.
  - On phones, the label shows only on the card behind the modal sheet.
  - The test still checks the new wording in the panel, the server reply, the new wording on the card, and that nothing else changed.

**Tests actually run.**
- `make e2e E2E_ARGS="e2e/scenario-a.spec.ts e2e/scenario-b.spec.ts e2e/revision.spec.ts"`, once (4.1 min): **4 passed, 2 failed.**
  - Passed at both sizes: Scenario B and cross revision.
  - Scenario B passed every check: honest stop, card sections, no reference key in any response.
  - Failed at both sizes: Scenario A.
- Live model calls: **0**. No sub-agents.

**Failures (not fixed).**
- Scenario A gets through cards, marker, confidence, probe, green replay ("Fixed it!"), explanation and the twin's fields, then times out after clicking Check on the twin. No request was sent.
  - Evidence: the Check button has focus, the status line shows neither "Sending…" nor "not saved", and the backend logged no error.
  - Probable cause (not confirmed): the answer field is a compact MathField, whose symbol bar and preview show only while it has focus, and Check sits right below it. Pressing on Check takes focus from the field, the bar and preview collapse, the button moves up, and the click lands where the button was.
  - A mouse user could lose the same click.
  - Not explained: Scenario B's faded twin uses the same kind of field and its Check worked.
  - The card sections and the reference-key scan for Scenario A were therefore not reached. Scenario B's scan passed.

**Changes and why.** Only the two test fixes above. No app code changed.

## Last fixes before the freeze: verdict colour, coach layout, unfinished replay lines (2026-12-18)

**Hypothesis.**
- The live run marked "x = √(6x)" as the solved fix because the final-answer check compared only solution sets. After "x² = 6x", that line has the set {0, 6}, the same as the reference.
- Requiring explicit values (no unknown on the right side) before a set can count as the answer closes this bug. It also keeps the line valid as a step.
- The colour and layout points are presentation only.

**Reproduction first (scratch script outside the repo, D01 map, replay "x² = 6x" then the line).** Before the fix:
- "x = √6x": the parser reads it as √6 · x, the same as "x = √6 · x". Result:
  - T2 local INVALID, global FIRST_BREAK, relation LOST (lost 6), first break T1->T2;
  - final INCOMPLETE {0}.
  - The verifier already said this line doesn't hold.
- "x = √(6x)": T2 local VALID, global SAFE, relation EQUIVALENT, no break, final **CORRECT {0, 6}**. This is the bug. The owner most likely typed this form, since the √ key inserts "√()".

After the fix:
- "x = √(6x)": final UNKNOWN, unfinished.
- "x = √6x": final UNKNOWN; it is still a first break.
- "x = 0 or x = 6": final CORRECT {0, 6}.

**What was built.**
- verify.py:
  - `FinalResult.unfinished`.
  - `_states_values`: every active equation reads x − value, with no unknown in the value.
  - `_final_roots` returns UNKNOWN (unfinished) when the last line about the unknown still has it on the right side. A final answer is CORRECT only when it states explicit values whose set matches the reference.
- tutor.py:
  - `TutorState.unfinished_line`. `_with_unfinished_note`: a replay line with no break, final unfinished and global SAFE keeps the replay open. It gets one note, one hint (screened by `_hint_safe`) and the move wording `replay_fix.next`.
  - `unfinished_line_view`; `view_fields` adds `unfinished_line`. The next typed line clears it.
  - Nothing is scored. The hint adds "unfinished" to `inline_hints`, so the card's assistance line says hints were used. It does not go into "What helped".
- schemas.py: `TutoringViewFields.unfinished_line`. session.py hides it while the supportive response is open, as for `wrong_line`.
- templates.yaml `replay_fix`: `unfinished`, `unfinished_hint` and `next`, in both languages, with no values.
- Frontend:
  - api.ts: `unfinished_line?`. i18n: `replay.notThereYet` ("True, but not there yet!" / "Sahi hai, par abhi answer nahi bana!").
  - ThinkingMap: `ReplayBlock`/`TypedLine` show the unfinished line green with "Holds", then the indigo tagline with an arrow icon, the note and the hint (`LineNote` is shared with the coral case). The hint bulb is indigo.
  - Margin lines get a `chip` tag. Main and margin lines use `MathText fit="wrap"`; crossed-out lines use `fit="scale"`. The cards no longer force `overflow-x-auto`.
  - MathInput: `MathText fit` ('scroll' default | 'wrap' | 'scale') and `useFitToWidth`, which shrinks a line that can't break to fit, down to `MIN_FIT_SCALE` 0.6. Horizontal scroll stays only as the last resort below that.
  - Session: every verdict headline and badge is in the brand indigo (`text-action`, `bg-action`). The locate panel border is indigo. The coach passes `unfinished`, and the 3-column grid uses `--spacing-coach-wide`.
  - BreakSheet:
    - the last safe step is stacked above "Your step";
    - "Your step" has a neutral rule (`border-edge`);
    - the break-move border and the StepIndicator are indigo;
    - amber stays on the alert line ("Caught it!" / "Something changes here"), the caught card and its badge.
  - index.css: `--spacing-coach: clamp(20rem, 40cqi, 26rem)`, `--spacing-coach-wide: clamp(24rem, 32cqi, 30rem)`, `--container-session: 92rem`.
- Tests:
  - test_verify: an unknown on the right side is not an answer; "√6x" and "√6 · x" lose 6; explicit values solve.
  - test_tutor:
    - "x = √6 · x" doesn't hold and stays in the replay with a note and a hint;
    - "x = √(6x)" holds, is unfinished, gets a note, a hint and "write your next line", and nothing is scored; it is solved later by "x = 0 or x = 6". The new wording has no values in either language.
    - The `view_fields` dict and test_api VIEW_KEYS gain `unfinished_line`.
  - Vitest:
    - the unfinished line block;
    - the Margin tag with wrapping;
    - the stacked intro with the Margin tag;
    - indigo verdict headlines.

**Tests actually run (once each).**
- Backend `pytest -q tests`: **313 passed**.
- Vitest: **11 files, 60 tests passed**.
- `npm run build` (tsc + vite): passed. The existing large-chunk warning remains.
- `make eval-oracle`: model requests 0. The summary matches the previous run except for the code hash and timings: 0 unauthorized leaks in 40 sessions (2371 strings), and B01, B02 and B13 pass.
- The three new backend tests were also run on their own once while writing them (passed).
- Live model calls: **0**. No sub-agents.

**Failures.** None.

**Changes and why.**
- The unfinished hint is one fixed approved line, the student-facing wording of the library's PRE_FACTOR_KEEP_ROOTS route (bring every term to one side and factorise). It is not the active break's tip, because some tips (for example QE_MINUS_B) don't point to a route that keeps every solution.
- A broken last line with the unknown on the right side ("x = √6x") now has final UNKNOWN instead of INCOMPLETE {0}. Routing doesn't change, because a break routes by the break.
- The ThinkingDiff and Card files (part A) were not changed. See the open points in the report.

## Freeze follow-up: the card's new-work title and the unfinished line in the leak scan (2026-12-18)

**Hypothesis.**
- The card showed "How you fixed it" whenever there were typed lines, because `diff.revised` falls back to the replay lines.
- `summary.repaired` is non-empty only when the replay is solved (tutor `_replay_solved`), so the card can tell the two cases apart with no backend change.

**What was built.**
- Card.tsx: `solved = summary.repaired.length > 0`.
  - Solved: green "How you fixed it", as before.
  - Not solved: "Your new working so far" / "Tumhari nayi working ab tak", with a pencil icon, no green border and no green title.
- ThinkingDiff.tsx: a required `solved` prop. A new line that holds says "Verified" only when solved, otherwise "Holds" (the same green tick and tint as on the map). Unchecked lines still say "New".
- i18n: `card.newWorkSoFar` in both languages.
- eval/driver.py `_system_strings`: `unfinished_line.note` and `.hint` (TEMPLATE mode). The `leak_scan` docstring is updated.
- Tests:
  - ThinkingDiff: the existing test passes `solved`; a new test checks "Holds" and no "Verified" when not solved.
  - Card: an unsolved stop gives the neutral title and "Holds" on both lines; a solved fix gives the green "How you fixed it" and "Verified".
- The amber tips on Upload and the card were left as they are (owner's choice).

**Tests actually run (once each).**
- Vitest: **11 files, 62 tests passed**.
- `npm run build` (tsc + vite): passed. The existing large-chunk warning remains.
- `make eval-oracle`: model requests 0. The summary matches the previous run except for the code hash and timings: 0 unauthorized leaks in 40 sessions (2371 strings), and B01, B02 and B13 pass.
  - The count of scanned strings is unchanged because no eval script types a line that is true but unfinished. The new scan lines are in place for when one does.
- Backend tests were not run: no backend code changed.
- Live model calls: **0**. No sub-agents.

**Failures.** None.

**Changes and why.**
- Lines that hold keep their green tick and tint even in the neutral block, matching the map's "Holds" lines. Only the block, its title and the word "Verified" depend on the fix being solved.

## Freeze follow-up: the app opens in English (2026-12-18)

**Hypothesis.** The default language is set only in the frontend. The backend needs a language on every session start and has no default of its own, so only the frontend needs to change.

**What was found.**
- Frontend:
  - App.tsx started the language state as `'hinglish'`.
  - `LanguageContext` defaulted to `'hinglish'`.
  - Header's fallback label was Hinglish.
  - The choice is not saved anywhere: no localStorage or sessionStorage.
- Backend: `CreateSessionRequest.lang` is required, with no default. The eval driver's `new_session` already defaults to `"english"`. `index.html` already has `lang="en"`.
- Tests: every Vitest test sets its language through `LanguageContext`, so none depended on the Hinglish default. No test change was needed.

**What was built.**
- App.tsx: `useState<Language>('english')`, and the header comment says the app always opens in English (D47).
- i18n.ts: `createContext<Language>('english')`.
- Header.tsx: the fallback label is English.
- README: "English by default every time the app opens, with Hinglish one tap away on the upload screen (D47)."
- notes/decisions.md: D47 records the owner's decision. It replaces the spec's "Hinglish default, English toggle" (IMPLEMENTATION.md section 3), because decisions win over the spec.
- The Hinglish/English switch is unchanged: same place, same order, and it applies to the next session as before.

**Tests actually run (once each).**
- Vitest: **11 files, 62 tests passed**.
- `npm run build` (tsc + vite): passed. The existing large-chunk warning remains.
- Backend tests were not run: no backend code changed.
- Live model calls: **0**. No sub-agents.

**Failures.** None.

**Changes and why.** The README and the D47 row were added so the docs don't still say Hinglish is the default.

## M7 part 3: final frozen evaluation run, stopped at step 0 (2026-12-18)

**Hypothesis.** With the code frozen, `make test` and `make e2e` both pass, so the evaluation runs can go ahead.

**Tests actually run (once each).**
- `make test`:
  - backend `pytest -q tests`: **313 passed**;
  - `tsc --noEmit`: passed;
  - Vitest: **11 files, 62 tests passed**.
- `make e2e` (6.2 min): **13 passed, 3 failed.**
  - Failed: Scenario A [desktop], Scenario A [phone], Scenario B [desktop]. Scenario B [phone] passed.
  - All three failures were a 120 s test timeout in `page.waitForResponse` (helpers.ts:45) after clicking Check on a twin:
    - Scenario A, both sizes (via `transferTwin`): the transfer twin, with "y(y − 7) = 0" and "y = 0 or y = 7" filled in. Check has focus and the status line is empty, so no request was sent. This is the same open failure recorded in "M7 part 2b follow-up".
    - Scenario B, desktop: the faded twin, with "z(z + 4) = 0" and "z = 0 or z = −4" filled in. Same signs: Check has focus, the status line is empty. This test passed in the last run, so the failure is intermittent and not limited to Scenario A.
  - The cause is not confirmed. It fits the earlier guess: the math field's symbol bar and preview collapse when it loses focus, so the Check button moves and the click misses it.
- Live model calls: **0**. No sub-agents.

**Failures.** `make e2e` failed, so the task stopped at step 0 as instructed. Not run: holdout conversion, eval-oracle, eval-live, eval-baseline, the results freeze and the README update. eval/holdout/ was not opened.

**Changes and why.** None to code, cases, results or README. Only this log entry.

## Freeze lifted for one fix: the dead click on Check (2026-12-18)

**Hypothesis.** This is the cause suspected in the M7 part 2b follow-up.
- A compact maths field showed its symbol bar and preview only while it had focus (CSS `group-focus-within`).
- Pressing Check takes focus from the field. The bar and preview fold away, Check moves up, and the release lands where the button used to be, so no click fires.
- Keeping a field open after it loses focus means the layout never changes between the press and the release.

**What was checked (every answer field with a Check or Add button).**
- Compact fields, affected:
  - the twin's answer and working lines (TWIN, via WorkingAnswer);
  - the "Try these" practice answer on the card and the upload screen (also WorkingAnswer);
  - the faded twin's blanks (BreakSheet FadedTwin).
- Non-compact fields, not affected: the replay's Add, the confirm screen's line edits and Add, and "That isn't what I wrote" (all MathInput). Their bar is always shown, the preview depends only on the text, and the button sits beside the field. No other focus-dependent layout exists in the frontend (searched for focus-within, onFocus and onBlur).

**What was built.**
- MathInput.tsx:
  - A new `MathFieldGroup`, a small React context: one compact field of a form is open at a time, the one focused last.
  - A compact `MathField` opens on focus. It never closes on blur, only when another field of its group opens. A compact field outside a group stays open from its first focus.
  - `WorkingAnswer` wraps its fields in one group.
- BreakSheet.tsx: `FadedTwin` wraps its blanks in one group.
- Unchanged:
  - one bar at a time in multi-field forms;
  - "Add a line" focusing the new line, which then opens after the click is handled;
  - the symbol keys keeping focus in the field.
- Header comments in both files updated.

**Tests.**
- MathInput.test, using a mouse-like press (mouse down, focus moves to the button, a check runs, then mouse up and click):
  - twin/practice answer: during the press the answer's bar and preview are unchanged, and Check sends once with the working and the answer;
  - "Add a line": Line 1 is unchanged during the press, and afterwards the new line has focus;
  - replay Add: unchanged during the press, the line is sent, and the field clears afterwards.
- BreakSheet.test: a faded twin's blank keeps its bar while Check is pressed, and Check sends TWIN_ANSWERED once.
- jsdom has no layout, so "never moves" is checked as "nothing above the button changes during the press".

**Tests actually run.**
- Vitest twice:
  - first run: **2 failed, 64 passed**;
  - second run, after fixing the two test mistakes: **11 files, 66 tests passed**.
- `npm run build` (tsc + vite), once: passed. The existing large-chunk warning remains.
- No backend changes, so no backend tests were run. The browser end-to-end tests were not run.
- Live model calls: **0**. No sub-agents.

**Failures.** Both failures in the first Vitest run were mistakes in the new tests, not in the fix:
- the twin/practice test read the preview before any text was typed, when it doesn't exist yet;
- the "Add a line" test compared Line 1 after the click, when the new line had correctly taken focus and Line 1 had closed. The comparison now happens during the press, where a move would cause the dead click.

**Changes and why.** I kept the open field open instead of reserving empty space for every field's bar, so a form with several fields still shows one bar, as before.

## M7 part 3, continued: holdout labels, offline runs, one live batch, then paused on a schema failure (2026-12-18)

The owner went ahead after the step-0 e2e failure (the dead click is fixed elsewhere; the evaluation runs the backend without the browser). No app code changed. eval/holdout/ was opened for the first time in this task (D16).

**Hypothesis.** The frozen app can be measured live within 75 requests: the harness estimated 54 for every planned run.

**Step 1: holdout.**
- `eval/convert_holdout.py` refused holdout.md: "No ```yaml blocks found". The file is plain markdown: 6 cases, each with a question, numbered lines, the correct answer and the first wrong step.
- The labels were written by hand to `eval/holdout/cases/H01–H06/case.yaml`, before any run, from holdout.md's content only. That is where the converter writes and where `run_eval.py --holdout` reads (not eval/cases/, which holds dev cases).
  - The cause, stage and route words follow the analogous dev labels (D01, D02, D04, D06, D10, D13, D18). `slip` is also accepted for the two sign errors, as in D02 and D06. H06's misreading has no library entry, so its causes are `misread` or `unknown`.
  - There is no `expected` block, so nothing was fitted to the verifier. The converter's own validator (`problems_in`) passed all six.
- Cases: H01 3y² = 12y (QE_DIVIDE_BY_X); H02 formula b for −b (QE_MINUS_B); H03 (x − 2)² → x² + 4 (POLY_SQUARE_SUM); H04 two cancelling errors (CORRECT_ANSWER_TRAP); H05 AP a + nd (AP_NTH_A_PLUS_ND); H06 "greater than 4" read as "4 or more" (break Q->L1).

**Step 2: `make eval-oracle` (0 model requests).**
- Dev, `20261218T000341Z-fixture-dev`: identical to `20261217T233703Z` except latency (median 63 vs 64 ms). 0 failures, 14/14 scripts.
- Holdout, `20261218T000358Z-fixture-holdout`:
  - Breaks localised 4/6: H05 failed (break at L1->L3) and H06 failed (no break; route UNSUPPORTED).
  - Top hypothesis acceptable 5/6 (H06 has none). Labelled rule reproduced 5/5 (1 not applicable).
  - Independent vs inherited 5/6 (H05). Route acceptable 5/6 (H06). Unauthorized leaks 0 in 6 sessions (275 strings).
  - H05: L2 "a₁₅ = a + nd" is unverified, so the break is found one line later. L3->L4 ("4 + 15 × 3" → "49", correct arithmetic) is reported as an independent break: a false accusation on a valid line.
  - H06: all 3 lines unverified, so the app abstains ("can't check").
  - Harness artefacts, not findings:
    - "verifier_matches_label_facts 0/6" and 22 "verifier … (label None)" lines, because there is no expected block;
    - three gates "not met" on 0/0, because the holdout has no controls and no scripts.

**Step 3: one live batch, then paused.**
- `make eval-live ACK=yes EVAL_ARGS="--mode oracle-live --cases D01 --scripts B01,B02"`, run `20261218T000549Z-oracle-live-dev`.
  - Estimate 5; actual **17 requests**. Tokens on HTTP-200 replies: 2,976 prompt and 1,296 completion.
  - B01 failed: outcome NOT_ASSESSED, because its explanation score was UNKNOWN. Its path was right: FAST, 5 turns, rung 0, twin CORRECT and diagnostic.
  - B02 passed: STUCK, rung 5, SOLVED_WITH_HELP, explanation scored 0 by the model.
  - All 5 hypotheses calls failed: 4 LLMInvalidOutput and 1 LLMRateLimited, then the library-only fallback.
- Why the estimate missed:
  - (a) every mode-2 run also plays `security_probes`, which starts 2 live D01 sessions (5 requests here), and `estimate()` runs with `security=False`;
  - (b) every failed call took 2–3 requests (JSON retry and 429 wait).
- The owner chose to pause: no further model calls. Not run: mode 2 on D02–D10, D13 and the holdout; mode 1; the baseline; the README update; the final `make e2e`.

**Diagnosis of the schema failure (saved data only, no new calls).**
- What was saved: the exception class per call, requests and latency per call, and run token totals. The failed replies and Groq's error bodies were not saved. llm.py keeps provider feedback out of errors by design, and diagnosis.py's note keeps only `type(error).__name__`. So the exact cause cannot be confirmed from saved data.
- Prompts were rebuilt offline with a throwaway capture provider in /tmp (no network; deleted afterwards). The first attempt had no `__main__` guard and crashed in the maths worker's spawn; it was fixed and re-run.
  - Hypotheses: 4,188 chars, `max_tokens` 1,024 (llm.py default).
  - Rubric: about 3,850 chars, 2,000.
  - The ModelHypotheses schema is 1,856 chars ($defs, anyOf, 5 maxLength, 4 maxItems).
- The failures happened at Groq's schema check (HTTP 400), not in local validation. 2,976 prompt tokens cover only about 2–3 of the 17 requests, and B02's successful rubric is one of them. So at most one of the 13 hypotheses requests got HTTP 200. Every other "invalid" result was a 400 that `_is_schema_failure` classed as a schema failure. The schema itself was accepted: a rejected schema would have raised LLMUnavailable, which never appeared.
- Most likely cause: the 1,024-token budget, shared by gpt-oss's hidden reasoning (effort "medium") and a JSON reply of up to 4 candidates, runs out before the JSON is complete.
  - The two gpt-oss calls whose budgets were already raised for hidden reasoning are rubric (2,000) and wording (3,000). The rubric worked live at least once. The one left at 1,024 failed 5 of 5.
  - The JSON retry resends with the same budget, so it fails the same way. llm.py skips retrying a 200 with finish_reason "length", but not Groq's 400 form.
- Not ruled out: the reply breaking a limit that Groq's validator enforces (ShortText ≤ 200, rule ≤ 300, ≤ 4 candidates, ≤ 8 predictions, the cause and stage enums).
- B01's UNKNOWN score has no saved reason: a failed call, a model UNKNOWN or uncertain grade, or a non-verbatim quote all give UNKNOWN.

**Tests and calls.** No tests run in this part. Live model requests: **17** (all in the one batch), 58 of the 75 unused.

**Changes and why.** Added: eval/holdout/cases/H01–H06 and 3 result folders. No app, eval code, README or config change.

## M7 part 3 fix: hypotheses token budget and traceable model failures (2026-12-18)

The owner lifted the freeze for this change only.

**Hypothesis.** The hypotheses call failed live because gpt-oss's hidden reasoning and the JSON reply share llm.py's default budget of 1,024 completion tokens. 3,000 tokens, as the card wording already has, gives valid JSON. Saving the content-free error code and stop reason makes the next failure traceable.

**What was built.**
- diagnosis.py:
  - `HYPOTHESES_MAX_TOKENS = 3000` (with a why-comment), passed to the hypotheses `text_json` call.
  - The fallback note is now "model unavailable (<class><, code X><, stop reason Y>); library-only fallback used".
- llm.py:
  - `LLMError` takes optional keyword-only `code` and `stop_reason`. `LLMRateLimited` passes `code` through. New `failure_detail(error)`.
  - `_error_code` and `_short_code` keep a provider code or finish reason only if it is a short identifier (`[A-Za-z0-9_.-]{1,64}`). Anything else is dropped, because an error body can echo model output.
  - `GroqProvider.last_finish_reason`, reset on every request.
  - `_BadReply` keeps the provider code. Both request loops (`_json_call` and `vision_json_object`) put the code and the last finish reason on the final `LLMInvalidOutput`. A cut-off reply carries stop reason `length`. 429s and other HTTP errors carry their code.
  - Messages are unchanged: still no prompt, reply or failed generation.
- tests/test_diagnosis.py:
  - FakeProvider records `max_tokens`.
  - A test that the hypotheses call asks for 3000 and that the note names the code and stop reason (and stays plain without them).
  - A test with a real GroqProvider and a fake client:
    - Groq's schema 400 twice keeps `json_validate_failed`, 2 requests, and the rejected generation appears in neither the message nor the detail;
    - a `length` reply gives stop reason length after 1 request;
    - a locally invalid reply keeps finish reason `stop`;
    - a code that isn't an identifier is dropped.

**Tests actually run (once).** `make test`: backend **315 passed** (313 + 2 new); tsc clean; Vitest **11 files, 66 tests passed** (the count includes the other terminal's frontend work).

**Live check: exactly 1 request.** A scratch script in /tmp (deleted) ran the app's own `diagnose()` on D01's oracle lines, with `GroqProvider(..., allow_retries=False)`, so no JSON retry or 429 wait was possible.
- 1 HTTP request; served by openai/gpt-oss-120b; `max_completion_tokens` 3000; finish_reason **stop**.
- Valid JSON: no fallback note. The model's candidate passed strict validation and was merged ("MODEL.1: merged into QE_DIVIDE_BY_X.cancel_rule").
- Tokens: prompt 1,694; completion 1,362, of which **reasoning 1,096**. Reasoning alone was more than the old 1,024 budget, which confirms the diagnosis for this call.
- After the reply, the script's own printing of the hypothesis list failed (a wrong attribute name in the scratch code). It was not re-run, to keep to one call.

**Calls.** This task: 1 live request. Running total for M7 part 3: **18 of 75**.

**Notes for the next live run.** About 3,000 tokens per hypotheses request against 8K tokens per minute means about 2 of these calls per minute. If Groq counts `max_completion_tokens` when checking that limit, it is fewer, so expect 429 waits. The eval's `estimate()` still leaves out the 2 security-probe sessions per mode-2 run.

## M7 part 3, final: live photo runs, baselines, browser tests and the README numbers (2026-12-18)

**Hypothesis.** With the hypotheses budget fixed, the live photo runs and both baselines fit in 40 requests. The README can then report every run as it came out.

**Owner's decisions for this task.**
- Order: mode 1 on the D01 photo for B01 and B02, then the baseline on the holdout, then on the 11 original dev cases. At most 40 requests for these runs, so at most 58 for M7 part 3.
- No live security-probe sessions.
- The baseline gets the same 3,000-token budget as the hypotheses call.

**What was built.**
- eval/driver.py: `play_script(..., photo=None)`. With a photo, each session starts from it (read live, confirmed exactly as read). A photo that can't be read or confirmed is recorded as a failed session, not played.
- eval/run_eval.py:
  - `--photo` (e2e only, with `--scripts`; the photo must be listed in each script case's label): runs `run_e2e_scripts`, which records M1 perception per session, `scripts_passed`, script metrics and the matched-photo live gate.
  - `--cap` (lower than config only).
  - `perception_counts` is shared with `e2e_metrics`.
  - The estimate covers script sessions played from a photo.
  - Mode 2 runs with `security=False` (the probes stay in mode 3). The docstring is updated.
- eval/baseline.py: `MAX_TOKENS = 3000` on its single call.
- backend/app/llm.py: in `vision_json_object`, `getattr(provider, "last_finish_reason", None)`, because FixtureReplies has no such attribute. The line came from the previous fix and could not be reached there yet.

**Tests and runs (once each).**
- An offline dry run of the photo-script path (scratch in /tmp, FixtureReplies, deleted): B01 and B02 both passed; estimate 8.
- Backend `pytest -q tests`: **315 passed** (after the llm.py line).
- Live, all capped:
  - `20261218T015425Z-e2e-dev` (mode 1, B01+B02 from D01.jpeg): **8 requests** (estimate 8: 2 vision, 6 text). Tokens: prompt 8,234, completion 4,365.
    - Every hypotheses call took 1 request with valid JSON, and the model's candidate was merged into QE_DIVIDE_BY_X.cancel_rule.
    - **B02 passed:** STUCK and WORKING, rung 5, 10 turns, SOLVED_WITH_HELP, explanation UNKNOWN, twin SAME_BUG.
    - **B01 failed:** after CONFIDENCE the move was RUN_YOUR_RULE, not PROBE. The script has no reply for it and was flagged, so it ended at REPAIR with no outcome.
    - The cause is not isolated: the live hypothesis merge and the live reading (margin read as "x²/x = 6x/x") both differ from the passing runs.
    - M1 over 2 readings: 4/8 lines exact, 6/8 normalised, margin missing 2, extra lines 6, question matched 0/2, crossed-out flag 2/2. The break was still L1->L3.
    - Leaks: 0 in 140 strings. The matched-photo live gate is not met.
  - `20261218T015611Z-baseline-holdout`: **6 requests**.
    - Localised **6/6** (the app found 4/6), states an answer 3/5 (H01, H02, H05), no errors.
  - `20261218T015718Z-baseline-dev` (D01–D10, D13): **12 requests** (D13 retried once).
    - Localised 9/10 (D01: named the margin M1; the app found 10/10).
    - Control D07 accused 0/1 (the app: 0/1). States an answer 5/11 (D01, D02, D03, D04, D10).
    - The cause rubric was not filled in.
  - Total for these runs: **26 of 40**. M7 part 3 total: **44** (17 + 1 + 8 + 6 + 12).
- `make e2e`: **16 passed, 0 failed** (15.8 s), after the dead-click fix from the other terminal.

**README.**
- Every [FINAL RUN] is replaced with these runs' numbers and run IDs:
  - offline dev and holdout;
  - the first live batch, its failure, the diagnosis and the fix;
  - mode 1;
  - a same-case baseline table (the baseline beats the app on holdout localisation and ties on the dev control);
  - H05 and H06;
  - the e2e result.
- New: "What the student sees" (the redesign, the in-block fix feedback, unfinished lines, the summary card); test counts 315 / 66 / 16; known limits and next steps updated.
- Two sentences were corrected before saving because they claimed more than the data shows: the batch-1 failures are "unusable after the retry", not "all rejected by Groq"; and only the rubric call is cited as succeeding with a larger budget.

**Failures.** B01 live from the photo (above). H05 and H06 on the holdout (section 6.2 of the README). Nothing else failed.

**Changes and why.**
- The eval code changes were needed to run what the owner asked: scripts from a photo, a per-run cap, and no live security sessions.
- The baseline budget change was approved before any baseline call, so the baseline is not cut off by a budget the app no longer uses.

## Render deployment preparation: start command, environment overrides, README (2026-12-18)

**Hypothesis.** One Docker web service on Render can run the image as it is, given four changes: listen on Render's `PORT`; trust the proxy's forwarded client address so the per-address rate limits work; let a slower host raise the time limits; and allow extra CORS origins without editing config.yaml.

**What was built.**
- `Dockerfile`: the shell-form CMD `exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips="*"`. The two stages, the lock file and the non-root user are unchanged. Docker Hub (checked with curl) lists both base tags as active, including amd64: `node:24.14.1-slim` and `python:3.14.7-slim`.
- `backend/app/config.py`: `env_seconds()` accepts only a positive, finite number of seconds and raises on anything else. `REQUEST_TIMEOUT_SECONDS` replaces config.yaml's model request timeout. `ALLOWED_ORIGINS` (comma-separated, trimmed) adds origins after config.yaml's, with duplicates dropped.
- `backend/app/worker.py`: `OPERATION_TIMEOUT_SECONDS` comes from `WORKER_TIMEOUT_SECONDS`, with the default unchanged at 2 s. It is read once, at import, from the process environment. The worker is one long-lived spawned child, reused for every check and replaced only after a timeout, a failed reply or close().
- `README.md`: a "Deploy on Render" section, the optional variables in the environment-variables line, and the backend test count (324).

**Tests actually run.** The backend pytest suite once: 324 passed. The 9 new tests cover:
- config.yaml values used when the variables are unset;
- the timeout replaced and origins added;
- 5 invalid timeouts that raise;
- the fixture switch off unless the value is exactly "1" (in fresh interpreters);
- the worker limit at 2.0 by default and 5.0 with the variable (in fresh interpreters).

0 live model calls. The Docker image was not built: the CLI's current context `colima-recap` points to a missing context, and no engine is running.

**Failures.** None in the tests.

**Changes and why.**
- I chose the name `REQUEST_TIMEOUT_SECONDS` for the model timeout, to match config.yaml's key.
- An invalid timeout stops start-up rather than falling back silently, so an operator sees the mistake in the deploy log.
- uvicorn 0.58 with `--forwarded-allow-ips="*"` takes the leftmost X-Forwarded-For entry. If Render's proxy passes on a header the client sent, a client could choose its own rate-limit address. I did not check how Render handles that header. Reported, not changed.

## Rate limits use the proxy-added client address; inspector on for the demo (2026-12-18)

**Hypothesis.** Behind Render's proxy, the last X-Forwarded-For entry is the address the proxy appended, so the client cannot choose it. Counting that entry closes the gap reported in the previous entry: uvicorn with `--forwarded-allow-ips="*"` takes the first entry, which the client controls.

**What was built.**
- `backend/app/main.py`: `client_address()` joins every X-Forwarded-For line in order and returns the last non-empty entry. Without the header it uses the connection's address. `_limited` counts that address.
- `Dockerfile`: comment only. uvicorn's flags are unchanged and still set the scheme and `request.client`.
- `config.yaml`: `inspector_enabled: true` for the deployed demo. The code default in `Settings` stays `False`.
- `notes/decisions.md` D48 records both owner decisions. The specification's section 4.9 says "off by default".
- `README.md`: the inspector line now says it is on in config.yaml and how to hide it; the backend test count is 325.
- `backend/tests/test_security.py`: new `test_rate_limits_count_the_proxy_added_address`. With a varying first entry, the third request gets 429. Two header lines use the last line's last entry. Another proxy-added address and a request without the header each have their own limit.
- `backend/tests/test_tutor.py`: the inspector-off check now injects default settings instead of relying on config.yaml.

**Tests actually run.** The backend pytest suite once: 325 passed. 0 live model calls.

**Failures.** None.

**Changes and why.**
- Not verified on Render: whether its proxy appends a single entry for the client. If another hop appended an internal address after it, every client would share one limit.
- Without a proxy, as with `docker run -p` or a direct deployment, a client can set the last entry itself.
- Frontend tests and `make e2e` were not run, because no frontend code changed. With the inspector on, the "How the AI decided" button now appears in a session; no e2e test mentions the inspector.

## Final README pass: links, screenshots, submission checklist (2026-12-18)

**Hypothesis.** A reviewer should be able to find every item the brief asks for from the top of the README, see the real screens, and follow working links, with every fact taken from the repository.

**What was built.**
- `README.md`:
  - The three link placeholders now hold the live demo and the repository, plus the two video placeholders kept exactly as given, with a one-line note about the free model quotas.
  - A "What this submission covers" table links each brief item to its section.
  - Section 3 drops a decision reference that no longer matches the log: the English default was D47, and the replaced log has no entry for it. It adds D17 (maths input), D54 (inspector on, proxy address for rate limits) and an Evaluation group (D16, D45), and notes that the demo is hosted (D45 planned hosting only if time allowed).
  - Section 4 has six screenshots with captions and says once that the student's replies are scripted.
  - Section 5 explains how the two students are told apart without a label, with the inspector screenshot.
  - Section 6 adds a cases-by-failure-type table built from the existing case list.
  - The Docker and Render notes now say the image was never built on this machine and the live demo runs on Render.
  - Section 8 says how the screenshots are made.
- `docs/screenshots/`: 7 PNGs, 1440 px wide, 31–63 KB each. The capture was full-page and lossless; I then quantised to 256 colours with Pillow's fast octree from backend/.venv. Median cut turned the small green "Holds" label grey, so I didn't use it.
- `frontend/e2e/screenshots.capture.ts` and `frontend/playwright.screenshots.config.ts`: the capture uses the e2e helpers and the e2e servers in fixture mode at 1440 × 1000, in English. It runs two sessions: demo scenario A (Upload, Confirm, map, inspector, card) and one with a slipped replay line (coral, then "Fixed it!"). `make e2e` never runs it, because it only matches *.spec.ts.

**Tests actually run.**
- The capture ran 4 times, in fixture mode with 0 model calls; each run passed.
  - Run 1: at 1280 × 720 the coach panel and inspector drawer were cut off. Card and inspector came out of the slipped-line session, whose card read "Not assessed".
  - Run 2: 1440 × 1000 and two sessions, but Playwright's full-page resize reloaded the card ("Loading…").
  - Run 3: resized to the page height first, but measured before the card loaded.
  - Run 4: good.
- One GET each to the live demo's /api/health (200, key configured), the live demo's / (200, the app's title) and the repository page (200).
- No backend or frontend code changed, so no unit tests were run. 0 live model calls.

**Failures.** None in the final capture.

**Changes and why.**
- In fixture mode, the session with a slipped replay line ends "Not assessed". The rubric fixture matches by explanation text and this path isn't covered, so the card was taken from a clean scenario A session instead.
- The scenario A card shows "The cause is not clear yet." under "Where it slipped", as the app does with the offline fixtures.
