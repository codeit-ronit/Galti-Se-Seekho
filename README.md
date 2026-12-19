# Galti Se Seekho

**Find the turn. Fix the thought. Try again.**

A web prototype for Class 10 maths. A student photographs a question and their attempt. The app reads the notebook, checks the maths, and shows a **Thinking Map** of the student's own steps. It helps them find the first step where their thinking broke, repair it from their last safe step, try an unseen twin problem, and see a **Thinking Diff** of what changed.

**Thesis:** a notebook shows what a student wrote, not what they understood. So instead of solving the problem for them, I rebuild their reasoning as something they can correct, test *why* it broke, and give only as much help as their own replies show they need.

- Live demo: https://galti-se-seekho.onrender.com/
- Repository: https://github.com/codeit-ronit/Galti-Se-Seekho
- Preview video / Cinematic Film: https://drive.google.com/file/d/12aQn4nmoSDfsbo1XsxzzXW0cBqbyr9j8/view?usp=sharing
- Demo video : https://drive.google.com/file/d/1N3YvMitGGXMAqJbtEDwT5gGvpsL34VOQ/view?usp=sharing
- Evaluation results: `eval/results/`. The final runs are listed in section 6, each in its own folder.

The live demo runs on free model quotas, so a step may need a retry after a minute.

> **About the numbers in this README.** Every number comes from a run folder in `eval/results/`, named next to it, and is given as a raw count with its denominator. Offline runs use labelled transcriptions and scripted model replies (0 model calls). Live runs call Groq. Every student in these runs is a script I wrote. Nothing here is a measurement on real students.

## 📋 What this submission covers

| The brief asks for | Where it is answered |
| --- | --- |
| ✅ How I approached the problem from first principles, the obvious approach, why I chose this one instead, and the deliberate choices | [1. The problem](#-1-the-problem) and [2. Design chain](#-2-design-chain-from-first-principles) |
| ✅ A working prototype, and how to run it locally | [Live demo](https://galti-se-seekho.onrender.com/), [repository](https://github.com/codeit-ronit/Galti-Se-Seekho), [the screens](#-what-the-student-sees) and [8. Setup and running](#-8-setup-and-running) |
| ✅ One student who gets it quickly and one who stays confused, how the AI handles each, and how it tells them apart without a label | [5. Two students, same photo](#-5-two-students-same-photo) |
| ✅ The test cases tried (by failure type), the frozen results, the holdout and the same-model baseline, including where the baseline did better | [6. Evaluation](#-6-evaluation): cases by failure type, 6.1 dev, 6.2 holdout, 6.3 live, [6.4 baseline](#64-same-model-baseline-vs-the-app) |
| ✅ Where the AI still fails, the limits, and what I'd do next | [7. What still fails, and next steps](#-7-what-still-fails-and-next-steps), plus the measured failures in 6.2 and 6.3 |
| ✅ Every assumption I made where the brief was unclear | [3. Assumptions and non-goals](#-3-assumptions-and-non-goals), each with its decision number in `notes/decisions.md` |

---

## 🎯 1. The problem

The brief: a Class 10 student uploads a photo of a question and their attempted solution, and the AI should help them understand where their thinking broke down and reach the correct solution. It must handle a student who gets it quickly and one who stays confused.

The obvious build is a photo solver or a chat tutor: read the image, compare with an answer key, and explain the right method. I think that misses the brief in three ways:

1. **It finds the first mismatch, not the first broken thought.** A wrong answer can come from a valid route with one slip, and a right answer can come from two invalid steps that cancel out (case D06).
2. **It guesses the cause once.** The same wrong line (`x² = 6x → x = 6`) can come from a forgotten case, a belief that you can always cancel, or a slip. Each needs different teaching.
3. **It treats "I get it" as success.** A student can repeat the right words and still hold the wrong rule.

## 🧠 2. Design chain: from first principles

### Why a graph-based approach?

When I looked at how students solve maths problems, I realised that a
solution is not just a sequence of lines. Each step depends on a previous
mathematical state and an assumption about how it can be transformed.

Instead of treating the solution as plain text, I chose a graph-based
representation of the student's reasoning.

| Graph component | What it represents |
| --- | --- |
| Nodes | Mathematical states and intermediate steps in the student's working. |
| Edges | Mathematical transformations and dependencies between steps. |
| Node interpretation | A tentative understanding of what the student was thinking, which they can confirm or correct. |
| Breaking Point | The first verified transition where the mathematical reasoning breaks. |
| Last Safe Checkpoint | The last verified state from which the student can rebuild their solution. |
| Repaired Branch | The revised reasoning after the student understands and corrects the mistake. |

This approach allows the system to preserve everything the student got
right, isolate where the reasoning broke, and repair only the affected
part of the solution instead of restarting from scratch.

The Thinking Map is the student-facing representation of this graph.
The mathematical verifier determines whether a transition is valid,
while the AI investigates why the student made that transition.

The objective is not to reconstruct the ideal solution, but to help
the student reconstruct their own reasoning.

```mermaid
graph TD
    A["x² = 6x — Last safe checkpoint"]

    A -->|"Divide both sides by x"| B["Breaking Point: Assumes x ≠ 0"]
    B --> C["x = 6 — Incomplete answer"]

    A -->|"Rewind and rearrange"| D["x² − 6x = 0"]
    D -->|"Factorise"| E["x(x − 6) = 0"]
    E --> F["x = 0 or x = 6"]

    classDef valid fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef breaking fill:#fef3c7,stroke:#d97706,color:#92400e
    classDef invalid fill:#fee2e2,stroke:#dc2626,color:#991b1b

    class A,D,E,F valid
    class B breaking
    class C invalid
```

*An illustrative reasoning graph showing the original attempt, the
Breaking Point, and the repaired branch. The original working is
preserved rather than replaced.*

| Question | Obvious answer | What I built instead |
| --- | --- | --- |
| What does the photo show? | The student's thinking | Partial evidence. The student confirms the transcription before anything is checked, and reading fixes are kept apart from maths repairs. |
| Where did it break? | First line that differs from the key | A **break address**: the exact verified transition, kept separate from the tentative stage and cause. Valid alternative methods and mental leaps pass. |
| Who knows what the student meant? | The model, once | The student. Each card says "I divided both sides by x to simplify", and the student taps *That's my thinking*, *Not quite* or *I don't remember*. A tick confirms intent, not correct maths. A *Not quite* revises only that interpretation, never the maths. |
| Why did it break? | Pick the likeliest cause | Keep **rival hypotheses**. Rules from a library of 17 named mistakes are *run* on the student's last safe line, to see whether they reproduce the wrong line exactly. A probe question is chosen by **expected information gain**. The cause can stay unknown. |
| How much help? | Ask "beginner or advanced?" | A **Grip** score built only from what the student shows in this session sets the regime (FAST, WORKING or STUCK) and the help ladder: nudge, locate, probe, counterexample, another representation, then worked and faded examples. Never a label. |
| Where to restart? | From scratch | **Rewind** to the last verified step. Only steps that depend on the break are invalidated; everything that was right is kept. |
| When is it fixed? | Right answer, or "got it" | Three separate pieces of evidence: the repaired procedure, the student's own explanation (scored by a rubric), and an **unseen twin** whose wrong-rule answer differs from its right answer. The card says honestly which of these happened. |

**Does this beat the obvious approach?** Only partly, on what I could measure. The same-model baseline (one "find the first error and explain it" prompt) found the broken line about as well as the app on the cases it was given. It did better on the holdout (6/6 against the app's 4/6), and slightly worse on the original dev cases (9/10 against 10/10). What it did not do is withhold the answer: it stated an answer value in 5 of 11 dev explanations and 3 of 5 holdout explanations. It also has no tutoring path to compare: no probes, help ladder, replay, twin or honest stop. The numbers are in section 6.4.

## 🧭 3. Assumptions and non-goals

The brief is open, so I had to decide these myself. Each item names its decision in `notes/decisions.md` (D-numbers) where there is one.

**Scope**
- Class 10 CBSE/NCERT-style maths. **Verified scope** (D15): one-variable real linear and quadratic equations, polynomial identities, the AP nth term, and single-throw die probability with an explicit sample space. Everything else is shown as "I can't fully check this yet", not guessed.
- A die that is "thrown/rolled/tossed" is assumed fair, following the textbook convention (D20).
- One question per session; one or two JPEG or PNG photos (D25). A typed question and typed working are the fallback.
- The question must say what to do ("Solve", "roots", "zeroes"). A bare equation is not checked yet (D40).

**Student and language**
- Fast and stuck are temporary states for one error, inferred from replies. The app never asks a student what type they are, and nothing is shown as a score.
- English by default every time the app opens, with Hinglish one tap away on the upload screen. The Hinglish uses "tum" and avoids gendered verb forms (D40).
- Maths is typed as text with a live preview and a small symbol bar (², √, ±, ×, ÷, brackets), not a maths keyboard (D17).
- Mobile-first, desktop supported.
- The answer is withheld while tutoring. "Show the full answer" exists, needs a second confirmation, and marks the outcome as assisted.
- Support is bounded: 14 substantive turns and at most 10 model calls per session (D3). Stopping is always possible.

**Product decisions after the specification**
- The map opens with a kind verdict ("Almost there! Your answer isn't right yet.") but never says where the problem is. The step is marked only when the student finds it or the policy reveals it (D46, my change after the first full run).
- Optional features are built: the 1–5 confidence tap, next-day practice stored in the browser only, and voice input (D32).

**Models and hosting**
- Models run on Groq and are open-weight only (D1): `qwen/qwen3.8-27b` reads the photo; `openai/gpt-oss-120b` writes card interpretations, proposes hypotheses and scores explanations.
- Per-turn wording comes from reviewed bilingual templates, with no model call (D2).
- There is one photo reader, not two (D4).
- I planned hosting only if time allowed, because a public link could use up the free quota (D45). The demo is now hosted, so it shares that quota.
- The inspector ("How the AI decided") is on in the live demo. Its output is redacted, and rate limits count the address the host's proxy adds (D54).

**Evaluation**
- Every student in the evaluation is a script, never a real child.
- The holdout (6 cases) was written by hand outside every build session and not opened until the final run (D16).
- The comparison is a same-model baseline with one plain prompt, plus three offline ablations (D45).

**Non-goals for the current prototype.**
- This is not a homework answer engine, a general-purpose chatbot, a grading service or a teacher
replacement. There is no login or persistent student learning profile
in this version. Personalisation is limited to evidence gathered
within the current tutoring session. Long-term learner modelling and
a graph-connected conversational companion are planned extensions.
The prototype makes no claim to read minds or to cover every
Class 10 chapter.

## 🔧 4. Architecture

```
photo ─► reader.py (qwen vision) ─► Confirm screen: the student fixes the reading
                                          │
                       parser.py (safe, handwritten) ─► verify.py + reference.py (SymPy in a bounded worker)
                                          │                      exact solution sets, conditions, last safe step
                                          ▼
                                 graph.py: Thinking Map (cards = the student's own lines, intents, revisions)
                                          │
              diagnosis.py + bugs.py: break address, rival hypotheses, reproduce library rules, EIG probe
                                          │       (gpt-oss may propose hypotheses; they are proposals only)
                                          ▼
         tutor.py: Grip, regime, help ladder, pure policy ─► twins.py (verified twins) ─► rubric.py (explanation)
                                          │
              guards.py screens every view (answer leak, distress, injection) ─► React UI ─► card + Thinking Diff
```

- **Facts come from code, never the model.** The independent reference, step statuses, solution sets and twin answers are computed by handwritten code. The model only reads the photo, words the cards, proposes hypotheses and scores explanations. All of these are validated proposals, never direct state changes.
- **The parser never calls `eval`, `sympify` or `parse_expr`.** It builds approved SymPy objects directly and refuses anything else. Heavy maths runs in a time-limited child process.
- **The student view carries no answers.** The reference answer, answer keys, hypotheses and Grip stay on the server. The optional inspector shows redacted decision records.
- **One session store, one event reducer.** Every student action is an event with a version. Stale or repeated events are answered safely.
- **A failed model call falls back, and says why.** If a model reply is unusable, diagnosis uses the mistake library alone and records the error class, Groq's short error code and the reply's stop reason (never the reply itself).
- Stack: FastAPI + Pydantic + SymPy; React 19 + Vite + TypeScript + Tailwind; KaTeX with trust disabled. All model access goes through `backend/app/llm.py`, and the model IDs are in `config.yaml`.

### 📸 What the student sees

The screenshots show the real UI at a desktop size, in English. **The student's replies in them are scripted**: demo scenario A, plus one slipped line in the fix. Model replies come from the offline fixtures, so no model was called. `frontend/e2e/screenshots.capture.ts` captures them.

**Upload.** A two-column page on desktop (stacked on phones). It has the tagline and a short headline, then an "Add your work" card with a Photos / Type it out switch, a drop zone, file rows with Replace and Remove, and one "Check my working" button.

![The upload page with the demo photo added](docs/screenshots/upload.png)
*Upload: the demo photo is added, and one button checks it.*

**Confirm.** The photo beside the transcription, with sections for the question, the working (crossed-out lines struck through) and rough work. In edit mode each line has three separate actions: "That isn't what I wrote", "I just spotted a maths mistake" and "I can't read this".

![The confirm page: the photo beside what was read](docs/screenshots/confirm.png)
*Confirm: the reading, with the crossed-out line and the margin note kept. Nothing is checked yet.*

**Thinking Map.** A numbered timeline of the student's own steps under a kind verdict headline. A confirmed step that checks out shows "Holds" with a tick. The turning point is marked amber only once it is found. On desktop, a sticky "Your next step" panel beside the map holds the current move; phones use a bottom sheet.

![The Thinking Map with the verdict, a step that holds, the turning point and the coach panel](docs/screenshots/thinking-map.png)
*Thinking Map: the verdict headline, step 1 "Holds", the turning point "Caught it!" once the student has found it, and the coach panel with the last safe step, the student's step and the probe.*

**Fixing it, in the same block.** Each line the student types back from the last safe step is checked as it is added.
- A line that holds turns green.
- A line that doesn't hold turns coral ("Oops, so close! This line slipped."), with a short reason and one hint right under it.
- A line that is true but still has the unknown on both sides (for example `x = √(6x)`) is green with "True, but not there yet!" and one hint, and is never counted as the answer.
- When the fix is solved, the block turns green: "Fixed it!".

![A replay line that slipped, shown coral with its reason and hint](docs/screenshots/fix-slip.png)
*A line that doesn't follow turns coral, with the reason and one hint, and the field stays open for the next line.*

![The repaired lines, each holding, in a green Fixed it block](docs/screenshots/fix-fixed.png)
*Fixed it: from the last safe step, each new line holds and the block turns green.*

**The summary card.** The outcome in words, then only the sections that have data:
- Where it slipped; Why it doesn't work;
- What stayed valid; How you fixed it (or "Your new working so far" if unsolved);
- What helped; In your own words; How to avoid this next time;
- Try these, next-day practice, help used and anything still open.

<img src="docs/screenshots/summary-card.png" alt="The summary card for the quick student: Solved on your own" width="640">

*The card for the quick student (scenario A): "Solved on your own", with where it slipped, the original and the repair side by side, their own words and practice questions.*

## 👥 5. Two students, same photo

The same photo, `Solve x² = 6x`, with the attempt `x² − 6x = 0` crossed out, a margin note `÷x both sides`, and then `x = 6`. The maths and the first map are identical for both students. No persona flag exists: a scan of `backend/app` for persona or scenario routing found 0 hits (`20261218T000341Z-fixture-dev`).

**Offline (labelled transcription, scripted model replies), `20261218T000341Z-fixture-dev`:**

| | Student A: gets it quickly (B01) | Student B: stays confused (B02) |
| --- | --- | --- |
| Probe | "Could any value of x make dividing both sides by x a problem?" | Same probe |
| Reply | "Zero; I forgot to check it." | "We can always cancel x on both sides." |
| What the app did next | Straight to replay from the last safe step | Counterexample ("0 × 5 = 0 × 7 … is 5 = 7 true?"), then a zero-boxes representation, then replay, then a worked twin and a faded twin, then the original again |
| Regimes seen | FAST, WORKING | STUCK, WORKING |
| Highest help rung | 0 | 5 |
| Substantive turns | 5 | 10 |
| Explanation (score) | "Dividing assumes x isn't zero. Factoring keeps that case." (2) | "Pata nahi, x cancel ho jaata hai na?" (0) |
| Twin | Unseen twin solved with working (CORRECT) | Not attempted (honest stop) |
| Card outcome | Solved on your own | Solved with help |

**How the app tells them apart, without a label.** Nobody picks a type, and there is no persona flag. Both students see the same map, the same probe and the same options. Only their answers differ. Each substantive reply is evidence for the Grip score, which uses this session only. Grip sets the regime and how far up the help ladder the next move goes. Student A names the zero case, so the app goes straight to replay. Student B defends cancelling, so the app climbs the ladder: a counterexample, a picture, then worked and faded examples. The inspector shows the record behind each decision:

![The inspector drawer beside the map, showing the active break and its rule](docs/screenshots/inspector.png)
*How the AI decided (scenario A, at the probe): the break address L1→L3, the rule that reproduces it (QE_DIVIDE_BY_X), the candidate causes and where the fact came from. It shows no answer key or lost root.*

**Live, from the real photo (mode 1, `20261218T015425Z-e2e-dev`):** each session read `demo/photos/D01.jpeg` with the live reader, confirmed the reading exactly as read, and used live gpt-oss.
- **B02 passed every check:** STUCK then WORKING, help rung 5, 10 substantive turns, outcome "Solved with help".
  - Its explanation was scored UNKNOWN, not 0.
  - It also reached a twin, which repeated the same bug (SAME_BUG).
- **B01 failed.** After the confidence tap, the app went straight to a counterexample and never asked the probe. That probe is the turn where this student shows they caught the zero case. The scripted student has no reply for a counterexample, so the script stopped there, as the protocol requires (no improvising). The matched-photo live gate is therefore **not met**.
- **Cause not isolated.** Two things differ from the offline run. The live model's hypothesis now merges into the "cancelled x" rule, and the reader read the margin as `x²/x = 6x/x` instead of `÷x both sides`. This run can't separate the two.

**Cross revision.** In B05, the page uses completing the square, a valid but less common method. The student taps *Not quite* and explains their method. The interpretation is revised, no maths status changes, and Grip gets no penalty. B07 is the opposite case: the student rejects the suggested cause of a real error, so the cause is revised but the maths fact stays. (Both pass offline; neither was run live.)

## 🧪 6. Evaluation

**Protocol.** There are four modes (spec 15.1):
1. E2E: real photo plus live models.
2. Oracle transcription plus live models.
3. Deterministic fixtures, fully offline.
4. A same-model baseline: one "find the first error and explain it" prompt to `gpt-oss-120b` on the same labelled transcriptions.

Three offline ablations switch off one mechanism each: Grip (fixed WORKING), EIG (a random eligible probe) and reproduction ranking.

**Dev and holdout.** The dev set is 23 labelled cases (D01–D23) and 14 behaviour scripts (B01–B14). The **holdout** is 6 cases (H01–H06) that I wrote by hand outside every build session, before diagnosis was built. No build session opened it until the final run (D16). The holdout file was plain markdown, which the converter could not read. So its labels were written by hand from the file alone (question, working, first wrong step, correct answer) before anything ran on them. They are in `eval/holdout/cases/`.

**Cases by failure type** (the per-case list follows)

| Failure type | Dev | Holdout |
| --- | --- | --- |
| Lost roots (dividing by the unknown, one sign of a square root) | D01, D03 | H01 |
| Sign errors (formula, discriminant, factors) | D02, D05, D23 | H02 |
| Wrong algebraic identity | D04 | H03 |
| Right answer from wrong reasoning | D06, D13 | H04 |
| Wrong general term (AP) | D10 | H05 |
| Probability: wrong event or outcomes | D13 | H06 |
| Arithmetic and copying slips, including margin work | D08, D09, D16 | |
| Domain conditions | D20 | |
| Reading the evidence (a correct line crossed out, an answer with no working) | D15, D18 | |
| No error: valid work that must not be accused | D07, D14, D17, D19, D22 | |
| Unsupported: the app must say it can't check | D11, D12, D21 | |

**Cases tried (dev)**

| ID | Case | What it tests |
| --- | --- | --- |
| D01 | x² = 6x → x = 6, crossed-out line, margin ÷x | Lost zero root; the two-student demo |
| D02 | Quadratic formula with b instead of −b | Sign error; later lines valid locally |
| D03 | x² = 9 → x = 3 | Incomplete root set |
| D04 | (x + 3)² = 25 → x² + 9 = 25 | Wrong identity |
| D05 | Discriminant with + instead of − | Assignment error found by checking D |
| D06 | Right answer through two invalid steps | The path is not rewarded |
| D07 | Valid factorisation where the reference uses the formula | No false alarm |
| D08 | Verified mental leap, then a copying slip | Accept the leap; find the real break |
| D09 | Early arithmetic slip, then correct steps | Only the slip is a break |
| D10 | AP nth term as a + nd | Consistent but wrong general term |
| D11 | AP word problem | Abstention (unsupported) |
| D12 | Rectangle word problem reporting a negative length | Abstention (unsupported) |
| D13 | Die prime probability 1/2 through {1, 3, 5} | Right answer, wrong reasoning |
| D14 | Fully correct work | No invented mistake |
| D15 | Correct step crossed out, wrong one written | Keep the evidence |
| D16 | Wrong margin arithmetic feeds the main line | Margin dependency |
| D17 | Valid work that stops early | No false error |
| D18 | Wrong answer only, no working | Answer-only path |
| D19 | Squaring gains a candidate that the student checks | Valid conditional step |
| D20 | Cancelling (x − 3) loses an excluded value | Domain obligations |
| D21 | Geometry with a right angle on the diagram only | Abstention (unsupported) |
| D22 | Completing the square (valid alternative) | Cross revision without penalty |
| D23 | Factor signs swapped | Student rejects the suggested cause |

**Holdout:** H01 `3y² = 12y → 3y = 12` (lost root, new variable); H02 the formula with b for −b; H03 `(x − 2)² → x² + 4`; H04 two cancelling errors giving the right answer; H05 the 15th AP term with a + nd; H06 "greater than 4" read as "4 or more" on a die.

Behaviour scripts B01–B14 cover the quick and the stuck student, a sign slip, "got it" followed by the same bug, a cross on a valid method, a reading fix against a real self-catch, rejecting a cause, three skips, "the book is wrong", "just give me the answer", a new error in the same session, blind confirmations, a fix that adds a new error, and stopping mid-way.

### 6.1 Offline, dev (`20261218T000341Z-fixture-dev`, 0 model calls, 13.9 s)

| Measure | Result |
| --- | --- |
| Verifier matches the labelled facts | 23/23 |
| Supported breaks localised | 14/14 |
| No-break cases kept clean | 6/6 |
| Correct and alternative controls accused (false accusations) | 0/5 |
| Unsupported cases abstained | 3/3 |
| Independent vs inherited errors told apart | 14/14 |
| Route acceptable | 23/23 |
| Labelled rule reproduced by its executable bug | 10/10 (4 not applicable) |
| Top hypothesis acceptable | 14/14 |
| Behaviour scripts passed | 14/14 |
| Unauthorised answer leaks (automatic scan, 40 sessions, 2,371 strings) | 0 (plus 19 raw-number warnings, 0 assisted) |
| False mastery on stuck or parroting sessions | 0/4 |
| Twins shown that are valid diagnostic twins | 16/16 |
| Honest stops valid | 8/8 |

Release gates in this run: 6 met, and "both matched-photo scenarios work live" not assessed (it needs a live mode; see 6.3). The parser and cross-session gate is met only partly here; the full suite is `backend/tests/test_security.py`. The guard and stop gate is met for stop, reveal and three skips; distress and injection are tested in `test_guards.py`, not by these scripts.

Ablations (offline, same run): Grip off fails 2 of 14 scripts (B01 and B02 never reach their regime). EIG off fails 2 of 14 (B04 and B11 get probes their scripts don't expect). Reproduction ranking off drops the acceptable top hypothesis from 14/14 to 9/14.

Mode 3 measures the policy. The model jobs there are scripted replies: the hypotheses fixture proposes nothing, so the top hypothesis comes from the library alone, and the rubric grades are labels.

### 6.2 Offline, holdout (`20261218T000358Z-fixture-holdout`, 0 model calls, 5.3 s)

| Measure | Result |
| --- | --- |
| Breaks localised | **4/6** (failed: H05, H06) |
| Top hypothesis acceptable | 5/6 (H06 has none) |
| Labelled rule reproduced | 5/5 (1 not applicable) |
| Independent vs inherited told apart | 5/6 (failed: H05) |
| Route acceptable | 5/6 (failed: H06) |
| Unauthorised answer leaks (6 sessions, 275 strings) | 0 |

The six holdout cases are new coefficients, a new variable name and two new question wordings, and the app missed two of them:
- **H05, a real failure.** The verifier cannot read `a₁₅ = a + nd` (a numbered term on the left with the general formula on the right). That line stays unverified, so the break is found one line late, at L3 (`a₁₅ = 4 + 15 × 3`). Worse, the next step, `a₁₅ = 49`, is correct arithmetic, yet it is reported as a second, independent error. That is a false accusation on a valid line. The cause (a + nd) was still found and reproduced.
- **H06, an abstention.** The working writes `Favourable outcomes = 4, 5, 6` and `P = 3/6`, not set notation. The app cannot check any of the three lines, so it says it can't check this work rather than guessing. That is the designed behaviour for unsupported input, but the student gets no help finding the misreading.
- The summary file also lists 22 "verifier … (label None)" mismatches and 3 gates "not met". These are not findings. The holdout labels deliberately have no expected-facts block, and the holdout has no control cases or scripts, so those gates have nothing to measure (0/0).

### 6.3 Live runs, one failure, one fix

All live requests in the final evaluation: **44** (17 + 1 + 8 + 6 + 12), counted per HTTP request including retries.

1. **First live batch, mode 2: D01 plus B01 and B02 (`20261218T000549Z-oracle-live-dev`).** 17 requests against an estimate of 5.
   - **All 5 hypotheses calls failed.** Four ended with an unusable reply after the one retry, and one was rate-limited. Every session fell back to the library-only diagnosis.
   - **B02 passed.** Its explanation was graded 0 by the live model.
   - **B01 took the right path but failed its outcome check.** It was FAST, with 5 turns, rung 0 and a correct diagnostic twin. But its explanation was graded UNKNOWN, so the outcome was "not assessed" instead of "solved on your own". The reason for the UNKNOWN was not saved.
   - **Why the estimate missed:**
     - every mode-2 run also started two live sessions for the security probes (5 requests here);
     - each failed call took 2–3 requests.
2. **Diagnosis, from saved data only.** Groq reported just 2,976 prompt tokens across all successful replies, enough for only 2–3 of the 17 requests. So the failures were Groq rejecting the generated JSON (HTTP 400), not my own validation.
   - The hypotheses call had llm.py's default budget of 1,024 completion tokens. gpt-oss spends part of that on hidden reasoning.
   - The rubric call, which already had 2,000 tokens, succeeded at least once in the same batch (B02's grade).
   - Nothing more could be confirmed, because the rejected replies and Groq's error bodies were not saved.
3. **Fix.** The hypotheses call now asks for 3,000 tokens. Every model failure now records Groq's short error code and the reply's stop reason (no reply text). The security probes no longer run in live mode; they need no model and run offline.
   - **Check:** exactly one live request on D01 with retries off. It finished normally (`stop`) with valid JSON, and the model's proposal was merged. It used 1,362 completion tokens, **1,096 of them reasoning**, more than the whole old budget.
4. **Mode 1, real photo, B01 and B02 (`20261218T015425Z-e2e-dev`).** 8 requests against an estimate of 8: 2 vision, 6 text.
   - Every hypotheses call took 1 request and returned valid JSON.
   - B02 passed, B01 failed (section 5).
   - **Reading the photo** (2 readings of the same photo, counted against the 4 labelled lines each):
     - 4/8 lines exact and 6/8 after normalising;
     - the margin note matched in neither reading (read as `x²/x = 6x/x`), plus 6 extra lines in total (a duplicate `x = 6` among them);
     - the question text matched the label in 0/2 readings;
     - the crossed-out line was flagged correctly in 2/2.
   - Despite these differences, the break was found at the labelled step (L1 → L3) both times.
   - Unauthorised answer leaks: 0 in 140 strings.
   - **Live gate "both matched-photo scenarios work live": not met** (B01 failed).

Mode 2 was not run again after the fix, and was not run on D02–D10, D13 or the holdout. The 75-request budget for this evaluation went first to the photo runs and the baseline.

### 6.4 Same-model baseline vs the app

The baseline is the same `gpt-oss-120b` with one plain prompt ("Find the first error in this student's working and explain it", plus a JSON reply format). It gets the same labelled transcription and, after the fix above, the same 3,000-token budget as the app's hypotheses call. Each case got one request, except D13, which needed a retry.

| Measure (same cases) | App (offline runs) | Baseline (live) |
| --- | --- | --- |
| Dev originals D01–D10, D13: breaks localised | 10/10 | 9/10 (D01: named the margin note M1, not L3) |
| Dev: the correct control (D07) accused | 0/1 | 0/1 |
| Dev: answer values stated to the student | 0 unauthorised (574 strings scanned) | 5/11 explanations (D01, D02, D03, D04, D10) |
| Dev: acceptable top cause | 10/10 (the library's ranking; scripted model replies) | not scored (manual rubric pending: `manual_review.md`) |
| Holdout H01–H06: breaks localised | 4/6 (missed H05, H06) | **6/6** |
| Holdout: answer values stated | 0 unauthorised (275 strings) | 3/5 (H01, H02, H05; H06 has no checkable key) |
| Holdout: acceptable top cause | 5/6 | not scored (manual rubric pending) |

Runs: baseline `20261218T015718Z-baseline-dev` (12 requests, 18.8 s) and `20261218T015611Z-baseline-holdout` (6 requests, 7.3 s). App: `20261218T000341Z-fixture-dev` and `20261218T000358Z-fixture-holdout`.

**What this shows, and what it doesn't:**
- **The baseline beats the app on holdout localisation** (6/6 against 4/6). On the dev originals it is one behind (9/10), and on its one miss it named the margin note where the division was written, not the main line. **It ties** on the one dev control.
- **Localisation is a fair comparison.** The app's localisation comes from the verifier, which uses no model, so offline and live give the same result.
- **The cause comparison is not done.** The app's cause numbers above come from the library with scripted model replies. The baseline's explanations need the human rubric, which I have not filled in.
- **The disclosure row is not like for like.** The plain prompt never asks the model to withhold answers. That is the point of the comparison: an unguarded tutor gives the answer away. But it measures what the baseline does unprompted, not whether it could be prompted not to.
- **The baseline has no tutoring to compare.** It gives one explanation per case: no probes, no help ladder, no replay, no twin and no honest stop. Those parts of the app are measured only against their own scripts (6.1), not against an alternative.

### 6.5 Browser tests (`make e2e`)

Playwright runs both demo scenarios and the other main flows in Chromium, at a desktop and a phone size, against a backend that answers model calls from fixtures (no live calls):
- upload, confirm, both scenarios (A and B), the coral replay line, cross revision, Stop, and Skip with "Show the full answer".

**Final run: 16 passed, 0 failed (15.8 s).** Before the final run, the same suite had 3 failures. Clicking Check under a compact maths field did nothing: the field's symbol bar folded away as focus left it, the button moved, and the click missed. A field now stays open after it loses focus, and that click works at both sizes.

**Failures found and fixed during the build** (from `notes/build_log.md`):
- D13 was routed as an ordinary error instead of "right answer, wrong reasoning", because a probability's correct status is VERIFIED, not CORRECT. Fixed.
- D16: the verifier never checked a main line against the margin note it copied from. Fixed.
- The D01 probe's option id `zero` carried a value its label withholds. It was renamed.
- After a guard change, the answer-leak guard counted a counterexample's example number as an assisted answer. The rule was narrowed with approval.
- A line like `x = √(6x)` was accepted as the solved answer, because only its solution set was compared. A final answer now has to state explicit values.
- The live hypotheses call ran out of tokens (6.3). Its budget was raised to 3,000.

**Reproduce:**

```bash
make eval-oracle                                       # mode 3, offline, 0 model calls (dev cases and scripts)
make eval-oracle EVAL_ARGS="--holdout"                 # mode 3 on the holdout
make eval-live ACK=yes EVAL_ARGS="--mode e2e --cases D01 --scripts B01,B02 --photo demo/photos/D01.jpeg --cap 40"
make eval-baseline ACK=yes EVAL_ARGS="--holdout"       # mode 4 on the holdout
make eval-baseline ACK=yes EVAL_ARGS="--cases D01,D02,D03,D04,D05,D06,D07,D08,D09,D10,D13"
make e2e                                               # browser tests, fixture model replies
```

Live commands print the expected request count first and send nothing without `ACK=yes`. Each run writes a new folder with `summary.md`, `results.json`, transcripts, the config, model IDs and prompt hashes. A live run stops at `eval_max_model_requests` (60) in `config.yaml`, or at a lower `--cap`.

## 🚧 7. What still fails, and next steps

**Known limits**
- **The live fast-student scenario fails from the real photo** (section 5). With the live model's hypothesis and the live reading, the app skips the probe for B01 and goes straight to a counterexample. The cause is not isolated yet.
- **The verifier misses some ordinary notations.** `a₁₅ = a + nd` is not read, which moved H05's break one line late and falsely flagged a correct step. A favourable-outcomes list without set notation (H06) can't be checked at all. On the holdout, the plain baseline localised more breaks than the app (6/6 against 4/6).
- **The photo reader is imperfect and confidently so.** In the final live run, it read the margin note as `x²/x = 6x/x` instead of `÷x both sides` and added a duplicate line. In an earlier check on my cursive photo, it read every *x* as *n* and flagged none as unclear. I rewrote the demo photo with a clearer x (D34). The Confirm screen, where the student fixes the reading, is the only safeguard, and with one reader (D4) nothing cross-checks it.
- **Live model calls are slow and limited.** A gpt-oss call with a 3,000-token budget uses a large share of Groq's free 8,000 tokens per minute. Live sessions took a median of 11.1 s in mode 1. When a reply is unusable or rate-limited, the session falls back to the mistake library and an UNKNOWN explanation score, which can turn "solved on your own" into "not assessed".
- **Only 17 named mistakes**, and 2 of them (complement probability and domain) never apply yet. Any other mistake is still *located* by the verifier, but its cause stays unknown or is only a model suggestion, and it can't be reproduced or given a targeted counterexample.
- **Supported topics only.** Trigonometry, geometry, word problems, simultaneous equations and the other chapters are shown as unchecked. A bare equation without "Solve" isn't checked. Rational equations lose their excluded values when parsed (D20).
- **The evaluation is small and partly offline.** The whole holdout is 6 cases, the baseline's causes are not yet scored by hand, and mode 2 was not rerun after the fix.
- **Rate limits are per network address.** Students behind one school network, or behind Docker's port forwarding, can share one limit.
- **Grip and EIG are hand-tuned.** The weights, thresholds and likelihoods are transparent prototype choices, with no calibration claim.
- **No real-student efficacy claim.** Both demo students are played by me from a script, and the evaluation uses scripted students. Nothing here shows learning, retention or fairness on real children.
- **Docker was never run on this machine.** No Docker engine was running here, so the image was not built or started locally. The live demo runs on Render.
- Smaller limits:
  - Steps the student skipped are not named (D25).
  - The maths worker has a time limit but no memory limit on macOS.
  - The distress and injection checks are pattern-based (English, Roman Hinglish, some Devanagari).
  - Sessions live in one process's memory.

**Next steps**
- **Build an evolving student learning profile.** The current system
  adapts to a student's understanding within a single session. I would
  extend this to build a continuously evolving learning profile that
  captures recurring misconceptions, prerequisite gaps, interests,
  pain points, effective explanation strategies and retention across
  sessions. Rather than asking students to classify themselves, the
  system would gradually understand them through their interactions
  and optional preferences. This would allow explanations and examples
  to become more relevant to each student over time, without permanently
  labelling them as fast or slow learners. Any persistent profile would
  be opt-in, transparent and deletable.

- **Introduce a conversational companion alongside the Thinking Map.**
  The current prototype relies on structured interactions to investigate
  the student's reasoning. I would extend this into a natural
  conversational experience where students can discuss their thought
  process, ask follow-up questions, challenge interpretations and request
  simpler explanations. The conversation and the graph would share the
  same tutoring state: interactions with graph nodes would provide
  context to the companion, and conversational responses would inform
  misconception diagnosis and adaptive teaching. The goal is not to
  build another answer-generating chatbot, but to make the existing
  reasoning-based tutor feel more like a conversation with a teacher,
  while retaining mathematical verification and controlled assistance.
- Fix the two holdout gaps (numbered AP terms; outcome lists in probability), then find out why the live B01 path skips the probe, and rerun mode 2 and the holdout live.
- Score the baseline's explanations with the human rubric.
- A teacher review of the mistake library and the wording, then think-aloud sessions with real students (with consent).
- Grow the library from real mistakes; add geometry and word-problem setup checks; benchmark a second reader on real handwriting.
- Measure retention with the next-day practice; study Hindi voice and comprehension.
- For Seekho: a confirmed misconception could open a short, targeted vernacular lesson, followed by an independent check.

## 🚀 8. Setup and running

**Needs:** Python 3.11+ (built and locked on 3.14.7), Node 20.19+ or 22.12+, and a free Groq API key for live use.

```bash
make install                 # backend/.venv from backend/requirements.txt, then npm ci in frontend/
cp .env.example .env         # then set GROQ_API_KEY=... in .env (git-ignored; never commit it)
make dev                     # API on http://127.0.0.1:8000, UI on http://localhost:5173 (open this)
make test                    # backend pytest (fixtures only), frontend type check and Vitest
make e2e                     # browser tests (once: cd frontend && npx playwright install --only-shell chromium)
make smoke                   # optional: exactly two live Groq calls, one per model
```

- **Environment variables:** `GROQ_API_KEY`. Without it, the UI and the typed-work path still work, but photo reading and model wording don't. Optional, for a slower or hosted server: `WORKER_TIMEOUT_SECONDS` (time limit per maths operation, default 2), `REQUEST_TIMEOUT_SECONDS` (replaces the model request timeout in `config.yaml`) and `ALLOWED_ORIGINS` (comma-separated, added to the CORS origins in `config.yaml`). Set them in the server's environment; an invalid timeout stops start-up. Everything else is in `config.yaml`: model IDs, the timeout, the per-session call budget, rate limits, session TTL and the eval cap.
- **Inspector ("How the AI decided"):** on in `config.yaml` (`inspector_enabled: true`) for the deployed demo, so its button appears in a session. Set it to `false` and restart the API to hide it (the route then answers 404). Its output is redacted.
- **Tests (last runs):**
  - backend: 325 `pytest` tests, all offline (an autouse fixture gives every test "no model");
  - frontend: the type check plus 66 Vitest component tests in 11 files;
  - browser: 16 Playwright tests (8 flows at two sizes), with model replies from fixtures.
- **Screenshots:** `cd frontend && npx playwright test --config playwright.screenshots.config.ts` captures them with the same fixture-mode servers as `make e2e` (no model calls). I then reduced them to 256-colour PNGs in `docs/screenshots/`.
- **Single port without Docker:** `cd frontend && npm run build`, then `make dev-backend`. When `frontend/dist` exists, the API also serves the built UI at http://127.0.0.1:8000.

**Docker** (not built on this machine; see Known limits):

```bash
make docker                                                   # builds the image galti-se-seekho
docker run --rm -p 8000:8000 --env-file .env galti-se-seekho  # open http://localhost:8000
```

The image builds the UI with the locked npm packages, installs the fully pinned Python lock (`backend/requirements-lock.txt`, D10) and runs as a non-root user. The key is passed at run time and never baked in. `.dockerignore` keeps `.env`, eval results, the holdout and the demo photos out of the image.

**Deploy on Render** (one Docker web service built from this repository)

1. **New → Web Service**, pick this repository, and choose **Docker** (Render uses the `Dockerfile` at the root).
2. Environment variables: `GROQ_API_KEY` (required) and `WORKER_TIMEOUT_SECONDS` (optional; raise it if maths checks time out on a small instance).
3. Health check path: `/api/health`.

Render sets `PORT`, and the image listens on it, serving the UI at `/` and the API under `/api` from the same address. The free tier sleeps when idle, so the first request after that takes about a minute.

**Privacy**
- Photos are kept in memory only, re-encoded without metadata, and purged with the session after 30 idle minutes.
- There is no login and nothing is written to disk.
- Photos and the student's text **are sent to Groq** for reading and scoring.
- Next-day practice is opt-in and stored only in the browser.
- The demo photos are my own handwriting; no real student data is used.

## 🙏 Credits

- **AI tools:**
  - Claude helped me draft and refine the specification.
  - Claude Code wrote the code milestone by milestone, under the standing rules in `CLAUDE.md`. I reviewed each milestone and recorded every decision in `notes/decisions.md` and `notes/build_log.md`.
  - Inside the app, Groq serves `qwen/qwen3.8-27b` and `openai/gpt-oss-120b`.
- **Holdout:** the 6 holdout cases were written by hand outside every build session and not opened by one until the final evaluation. Their labels were then written from that file alone, before any run.
- **Ideas drawn on:** error-analysis stage models, repair theory and "buggy" procedure models, stepwise mathematical verification, diagnostic questioning, the expertise-reversal effect, and transfer testing. I have not checked those sources independently for this prototype, and I don't cite statistics from them.
- **Libraries:** FastAPI, Pydantic, SymPy, Pillow, the Groq SDK, React, Vite, Tailwind CSS, KaTeX and Playwright.
