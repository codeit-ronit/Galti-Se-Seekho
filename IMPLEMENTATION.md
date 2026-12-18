# Galti Se Seekho — Final Implementation Specification

**Working title:** Galti Se Seekho · Learn from the mistake  
**Version:** 1.0 — proposed build contract, 17 December 2026  
**Status:** Design approved for implementation only after owner review; no implementation or evaluation results are claimed here.

> A notebook shows what a student wrote, not necessarily what they understood. Reconstruct their reasoning as an editable journey, investigate the first meaningful break, and help them rebuild their own solution from there.

This is the consolidated, execution-ready specification for the Seekho take-home. It integrates the owner's original tick/cross flowchart and notebook sketch, the prior RETRACE discussion, the research-and-ideation PDF, and Claude's `Seekho_AI_Tutor_Plan.md` (sections 0–19). It is deliberately a new synthesis, not a second independent product plan. Where the inputs disagree, this specification takes precedence. The original plan remains a research/reference document. All thresholds, scope boundaries and technical decisions below are proposed prototype choices, not validated educational findings.

## 0. Executive summary: what we are actually building

A Class 10 student uploads their maths question and attempted solution. The application reads their notebook, checks the maths, and builds a **Thinking Map**: connected cards showing both the mathematical work and what the AI thinks the student was trying to do. The student confirms or corrects those interpretations with one tap or a short explanation. A tick does not mean the mathematics is correct; a cross does not mean the student is wrong.

At a meaningful error, the map opens a contextual **Breaking Point** intervention. The AI holds competing causes, tests them through a small diagnostic question, and selects the least assistance likely to work. The student sees a counterexample, nudge, concrete representation or worked parallel example only when useful. They then rewind to their last safe step and rebuild the remainder of the solution. A verified, unseen twin problem tests whether the same mistake persists. A final **Thinking Diff / Where My Thinking Broke** card separates what was repaired from what remains uncertain.

The same interface and policy serve every student. An evidence-driven **Grip** controller changes the dose of help, not the student's label. The central demo gives two students the same photograph and identical starting maths; their different replies produce different tutoring decisions. One independently repairs the work and transfers. The other repairs the procedure with help but still cannot explain the underlying rule, and receives an honest partial-resolution report. Neither scenario is selected by a user-facing toggle or by a case ID in production.

The design has three distinct layers:

| Layer | Core mechanism | Why it exists |
|---|---|---|
| Product | Editable Thinking Map, contextual modal, rewind/replay and Thinking Diff | The student participates rather than watches a chatbot solve a problem. |
| Intelligence | Break address, competing hypotheses, executable bugs, information-gain probes, Grip and help ladder | Same observed error may require different teaching. |
| Reliability | Faithful transcription, bounded symbolic verifier, deterministic policy, guarded rendering and frozen evaluation | Separate observations from inferences and avoid unjustified certainty. |

**North-star outcome:** the student can articulate or demonstrate what changed, complete the original problem, and independently handle a diagnostic transfer item. A correct final answer alone is not mastery. No guarantee of long-term learning is made.

## 1. Brief and submission contract

The brief asks for an AI that helps a Class 10 student understand where their thinking broke down and reach the correct solution after uploading a photo of a question and attempted solution. The assignment values first-principles reasoning, unconventional but deliberate choices, honesty, and ambiguity handling more than a polished façade.

| Explicit requirement | Our deliverable / evidence |
|---|---|
| Photo of question and attempted solution | Camera/gallery upload, one or two images, editable transcription, real photographed examples. |
| Understand the breakdown | Thinking Map with student-confirmed intentions, break address, diagnostic evidence and a targeted intervention. |
| Reach correct solution | Rewind/replay on student's own method, live verification and full-solution check. |
| Creative, non-obvious approach | Editable reasoning graph rather than generic chat; executable misconception reproduction, adaptive repair and transfer discrimination. |
| Simple working web prototype | Responsive React + FastAPI application with live model adapter and deterministic maths engine. |
| Student who gets it quickly | Same-photo scenario A, evidence-driven minimal support, independent replay and twin. |
| Student who stays confused | Same-photo scenario B, changed representation, scaffolded replay, unresolved belief explicitly reported. |
| Show how AI handles each | Actual decisions and evidence visible in optional diagnostic inspector, without scripted production branches. |
| Prototype link/repository | Reproducible repository; hosted link if reliable and affordable. |
| Video under five minutes | Two live scenarios, graph interactions, decision trace, honest failure and results. |
| README: approach/why, tests, failures/next | Concise README linked to code and frozen actual results, with assumptions and limits. |

The brief's deadline is Friday 18 December 2026, 10:00 AM IST. This document intentionally does not compress the technical design into an assumed time budget, per the owner's instruction. The real submission deadline is still the one in the brief.

### 1.1 Non-goals

Not a general homework answer engine, full LMS, generic chat platform, permanent child profiler, grading service, production multi-tenant platform, or a replacement for a teacher. No claim that a model can read minds. No claim of verified coverage across all Class 10 chapters. No artificial success metrics or rehearsed results presented as real student data. No use of the previous applicant's implementation as a starting codebase.

## 2. First principles and deliberate design decisions

| Question | Obvious approach | Decision and rationale |
|---|---|---|
| What does the photo reveal? | Treat it as a complete account of the student's mind. | It is partial evidence. Keep source marks, raw text, inferred intention and student confirmation separate. |
| Where did thinking break? | Find first answer-key mismatch. | Address the mathematical transition, thinking stage, and suspected cause separately. Include setup, encoding and omissions. |
| Who knows the student's intention? | Let the LLM infer it once. | Let the student correct the interpretation. Preserve the original and revise only affected inferences. |
| What if the student clicks yes on a wrong thought? | Correct them immediately with a lecture. | Confirm the interpretation, then expose the conflict using a minimal probe or self-check. A yes is not a mastery signal. |
| What if the student clicks no? | Treat it as a mistake. | Ask what they meant, revise the hypothesis, and recheck only if mathematical evidence changed. |
| What if the same wrong line comes from two causes? | Pick the most plausible single cause. | Keep rival hypotheses, reproduce candidate bugs and choose a discriminating probe. Allow unknown causes. |
| What is valid maths? | Match a textbook path. | Verify supported transformations with domain and context; permit valid alternative methods and mental leaps. |
| How much help is needed? | Ask beginner/advanced or use one teaching style. | Infer per-error learning state from demonstrations. No permanent labels. |
| How to help persistent confusion? | Repeat more Socratic questions. | Change modality, test prerequisite, work a different example, fade help, and stop honestly. |
| Where do we resume? | Start the whole solution again. | Preserve safe nodes and rewind to the last verified context; invalidate only dependent nodes. |
| When is success? | Student says got it or obtains correct answer. | Separate procedural correctness, explanation evidence and independent transfer. |
| How to show originality? | Add agents, more models, or fancy UI. | Make the diagnostic and interaction mechanisms observable and compare with a conventional baseline. |

## 3. Assumptions and coverage

These are decisions to put in the README. They are not hidden requirements from the brief.

| Assumption | Reason / response if false |
|---|---|
| Class 10 CBSE/NCERT-style mathematics is the initial curriculum. | Defines a manageable domain. Other curricula may work when maths is identical, but no curriculum-wide guarantee. |
| P0 verified scope: single-variable real linear/quadratic equations, polynomial identities and assignments, AP nth term and simple setup, finite equally likely probability with explicit sample spaces. | Enough breadth to exercise distinct error classes. Support only operations we implement and test. Other chapters are P1 or explicitly unverified. |
| Word-problem modelling is not automatically proven by a CAS. | Confirm givens and intended quantity; use structured templates where available; otherwise label the model interpretation tentative. |
| Geometry proofs, complex diagrams, multi-variable systems and unsupported trig may be discussed but not certified. | Visible unsupported/uncertain state; request clarification or offer limited help. Promote only after dedicated verifier tests. |
| One selected question per session, 1–2 images; printed or handwritten question, handwritten attempt. | Multiple questions need selection, missing question needs a retake or typed text. Typed-only attempt is supported as fallback. |
| Students may have correct, incomplete, blank, contradictory or answer-only work. | Separate paths; don't invent an error. |
| Hinglish default, English toggle; simple Hindi where supported. | Tap-first UX for Indian learners; check translations and avoid changing mathematical meaning. |
| Mobile-first but desktop also supported. | Camera/gallery upload and compact readable math input. |
| Fast/stuck are temporary evidence states for this error. | Never ask a student to choose a type, show a speed label or classify intelligence from appearance, language, handwriting or response time. |
| A student may not remember or may disagree with AI. | Neutral “Not sure” and “Not quite” paths, with no penalty. |
| Answer is withheld during active tutoring, except student-produced information and permitted scaffolds. | Explicit “Show worked solution” exit may reveal after consent and labels it assisted; never call it independent resolution. |
| Session support is bounded (14 substantive turns by default; 2 failed attempts per rung; separate upload/edit counters). | Prevents endless questioning; stop always available. These are testable defaults, not optimal thresholds. |
| No login or persistent personal profiles. | Session data ephemeral; local retention item opt-in, no automatic teacher contact. |
| Demo students are owner-played scenarios using self-authored handwritten photos. | Disclose; not real students and not evidence of learning efficacy. |
| APIs and hosting availability are environment-dependent. | Confirm actual model IDs, quota, billing, privacy terms and deployment at setup. Free tier preferred; no paid API or surprise charge without approval. |

### 3.1 Definition of done by topic

- Verified linear/quadratic: real domain, coefficient extraction, equations, assignments, exact rational arithmetic, root-set changes, final completeness, factorisation/expansion, bounded transformations; explicit nonzero conditions.
- AP: identify a, d, n, asked quantity, nth-term computation, verify explicit sequences and simple structured word problems. AP sum is an extension only if tests pass.
- Probability: finite explicit sample-space enumeration and membership (including prime outcomes), exact probability and bounds. Do not infer equal likelihood without question evidence.
- Polynomial identities: exact algebraic identity in supported domain, retain restrictions. Numerical counterexample can disprove but not prove identity.
- Everything else: supported subset label or UNVERIFIED. Do not silently route model judgement into deterministic truth.

## 4. Product UX: the Thinking Map is the application

### 4.1 Design system

Working product name Galti Se Seekho, not an official Seekho product. Tagline: **Find the turn. Fix the thought. Try again.** Use a warm light paper background, deep slate text, restrained indigo for actions, muted amber for a turning point, teal for verified repair, grey for carried-forward/unverified. Do not use colour alone. Icons plus text and line styles carry meaning. Neutral cards initially; a green tick must not imply mathematical correctness when it only confirms intent. No mascots, scores or progress pressure. Spacious and accessible: 44px touch targets, keyboard navigation, labelled controls, focus management, reduced-motion preference, responsive typography and horizontally scrollable long equations rather than clipping.

Desktop: question/image rail on left (collapsible), central vertically connected Thinking Map, optional inspector drawer on right. On mobile: one vertical column, sticky compact question header, collapsible photo, contextual bottom sheets, no sprawling pan/zoom graph or permanent chatbot. Use React Flow only if graph editing/layout demands it; P0 vertical ordered nodes and semantic connectors in React/CSS are sufficient and more accessible. Graph data model remains independent of renderer.

### 4.2 Screen 1 — upload

- Title “Show me your question and your working.” Camera/gallery, 1–2 photos, thumbnails, remove/replace, typed fallback.
- Choose language; no name, grade questionnaire, ability slider or persona toggle.
- Short honest privacy statement: images processed for this session; model provider processing may apply; do not include names, roll numbers or faces. No promise about provider retention unless verified.
- Quality advice when blurry/cropped; show actual pipeline progress and retry/retake on failure. No fabricated loading percentage.

### 4.3 Screen 2 — confirm the notebook, not correct the maths

Show image and exact transcription together. Low-confidence/disagreeing symbols highlighted; struck-through work, margin work and attempts preserved, source regions clickable if grounded. Confirm question and active work. Allow every line to be corrected, not only disagreements. Distinguish two actions:

- “That isn't what I wrote” = transcription correction. Updates evidence, no Grip gain.
- “I just spotted a maths mistake” = student repair. Store original text unchanged, create a new revision; credit only if independently verified and student actually explains/fixes it.

Do not reveal mistake indicators on this screen. If uncertain symbol is critical, block diagnosis until clarified or allow “can't read this” and abstain on affected nodes. Reader agreement does not prove correctness.

### 4.4 Screen 3 — interactive Thinking Map

Question at top. Each card shows step title, original equation/working, and a first-person **tentative interpretation** (e.g. “I think you were trying to cancel x from both sides”). Optional “See notebook” link opens source crop. Nodes may represent reading/comprehension/setup, an operation, a silent leap, a final interpretation, or a margin dependency, not necessarily one written line each.

```text
Question: Solve x² = 6x
        │
┌───────────────────────────────────┐
│ 1. Understand the question        │
│ x² = 6x                           │
│ I want every value that works.    │
│ [✓ That's my thinking] [Not quite]│
│ [I don't remember]                │
└───────────────────────────────────┘
        ↓
┌───────────────────────────────────┐
│ 2. Cancel a common factor         │
│ x² / x = 6x / x                   │
│ I divided both sides by x.        │
│ [✓ That's my thinking] [Not quite]│
│ [I don't remember]                │
└───────────────────────────────────┘
        ↓
┌───────────────────────────────────┐
│ 3. State the result               │
│ x = 6                             │
│ I thought this was the solution.  │
│ [✓ That's my thinking] [Not quite]│
└───────────────────────────────────┘
```

Use label “Does this describe your approach?” not “Is this right?”. The student may confirm relevant cards sequentially or skip obvious ones. Prioritise the 1–3 most informative nodes; do not require all ten cards. Keep original equation visible while a modal is open. No incorrect node coloured before a discovery interaction unless student explicitly asks to show it, or the policy reveals it after bounded attempts.

| Intent response | Verified mathematical status | System action |
|---|---|---|
| Yes | Valid | Mark intention confirmed, optionally acknowledge valid maths separately; continue. |
| Yes | Invalid/conditionally incomplete | Open Breaking Point modal. Confirmed intent is evidence, not proof of cause. Ask one discriminating question or self-check before choosing cure. |
| No | Valid | Ask for alternative interpretation. Preserve maths result; accept a different valid method. |
| No | Invalid | Preserve observed invalid transition; reconsider suspected cause. If student says written evidence itself is wrong, route to transcription correction. |
| Unsure / don't remember | Any | Ask one fresh small operation or invite skip. Do not infer a misconception from uncertainty alone. |
| Any | UNVERIFIED | State what cannot be checked; clarify or use limited model-assisted help, not a confident accusation. |

### 4.5 Reinterpretation modal (cross)

Copy: “I may have misunderstood this step. What were you trying to do?” Text field, optional mic when supported, selectable interpretations where useful, cancel. Voice transcript is editable before submission; no audio recorded by our server by default. If browser voice unavailable, hidden/disabled with clear fallback to text. Voice is never required.

On submit, create a versioned `INTENT_CORRECTED` event. The model proposes revised description and affected hypothesis set, with evidence links. Student confirms the new interpretation before calling it confirmed. If only intent changed, keep mathematical verification; if a line or hidden condition changed, reverify affected edges. Reopen relevant unresolved downstream intentions, preserve unrelated ones. If response contradicts source maths, explain the distinction gently. After two failed interpretation attempts, use open/unknown label and move to observable operations. Never silently rewrite the notebook.

### 4.6 Breaking Point modal (tick on actual break, or student locates it)

This is the principal moment in the product. Show the student's exact step and nearby verified context. Start with “Something changes here. Let's check what happened.” After enough evidence, name the invalid operation and why. Do not announce that a private belief is proven from a single click.

Three independent tasks may appear inside the same sheet, one at a time:

1. **Discover:** self-check or tap where they think their old rule stopped working. If the tick already identified the relevant node, skip redundant location game.
2. **Diagnose:** short question that separates causes. If the student independently explains the problem, skip extra probes; if uncertain, keep an open hypothesis.
3. **Repair:** selected nudge, counterexample, representation, prerequisite or worked/faded parallel example. Allow retry, “Show me another way”, or stop. Do not display the original solution automatically.

Modal updates in place; no popup on every valid card, no nested modal stack. Mobile bottom sheet with focus return to card. Desktop dialog/inline expansion. Keep interaction history recoverable. If student closes without answering, move is pending, no mastery or failure penalty.

### 4.7 Rewind and Replay

Once a repair opportunity is established, highlight the last safe node and make dependent original steps grey/dashed (“based on earlier result”). Original graph remains immutable for comparison. Student can type a new line, choose a small operation, or use mathematical keyboard. Verify each new line against accumulated verified context. If the correction creates a new independent error, open a new break in the new branch; retain the prior repair evidence. For setup error, rewind to question interpretation rather than a nonexistent algebraic safe line. For encoding error, preserve correct working and ask the student to state the requested quantity/domain.

**Do not automatically propagate the corrected final answer.** Invalidate dependent nodes, then let student rebuild. For very long arithmetic, offer checked intermediate inputs. Worked solution exit is explicit and assisted. A replay branch can recover from a valid abandoned (crossed-out) route only with student consent.

### 4.8 Thinking Diff and final card

A toggle “My original / My revised / Compare” shows what changed. Preserve original handwritten evidence and student-authored explanation; do not generate a quote on their behalf. Summary includes break location and stage in plain language, known/possible cause, what stayed valid, repaired math, assistance level, transfer result, and open issues. If student did not explain, say “Not yet explained independently”. Separate outcomes: solved independently, solved with help, still working, unresolved, not assessed, verified original correct, unsupported. Optional copy/download teacher note; optional local next-day check. No teacher contact or account data by default. No estimated board-exam marks without known rubric.

### 4.9 Evaluator inspector (off by default)

Label “How the AI decided”, not “AI chain of thought”. Render structured observable decision records: source regions and verification provenance; break address; rival hypotheses with support/contradictions and heuristic weights; Grip event ledger, current regime, next move and policy rule; rejected twins and why; guard outcomes; latency/provider metadata. Use developer authorization or explicitly synthetic demo mode for full debug fields; do not expose hidden reference answers, future answer keys, secrets or private model reasoning to normal browser sessions. Readable evidence is not raw hidden reasoning. Inspector must show actual backend state, never decorative hardcoded values.

## 5. End-to-end system pipeline

```mermaid
flowchart TD
  A[Upload question and attempt] --> B[Quality check and verbatim vision read]
  B --> C[Optional independent second read and discrepancy alignment]
  C --> D[Student confirms or edits evidence]
  D --> E[Independent reference from question only]
  D --> F[Build typed reasoning graph]
  E --> G[Context-aware mathematical verification]
  F --> G
  G --> H{Attempt route}
  H -->|Correct| I[Confirm valid work; optional transfer]
  H -->|No/partial work| J[First-step or next-step scaffolding]
  H -->|Uncertain or unsupported| K[Clarify or limited help]
  H -->|Break or correct-answer trap| L[Break address and rival causes]
  L --> M[Thinking Map: confirm or revise intentions]
  M --> N{Policy: next useful move}
  N -->|Reinterpret| M
  N -->|Discover/diagnose| O[Self-check or discriminating probe]
  O --> P[Update evidence and Grip]
  P --> N
  N -->|Repair| Q[Nudge / counterexample / representation / worked twin]
  Q --> R[Rewind and replay]
  R --> P
  R -->|Original solved| S[Explain and independent twin]
  S -->|Not yet understood| P
  S -->|Evidence sufficient| T[Thinking Diff and card]
  N -->|Budget or student stop| U[Honest partial-resolution card]
  I --> T
```

The graph is the UI projection of session state. The controller owns transitions. Model outputs are proposals, never direct state mutations. Independent mathematical facts are computed before hypotheses; user correction can reopen a prior stage safely.

## 6. Perception and reconstruction

1. Validate file magic bytes, MIME, image dimensions, maximum 10 MB per photo and pixel limit. Decode with Pillow, EXIF transpose, resize with legibility preservation (target long edge ~2048 px, adjust if text too small); strip metadata. Optional HEIC decoder. Reject corrupt/oversized payloads and non-maths images politely. Blur/brightness checks are heuristics, not hard rejection for readable handwriting.
2. Use primary multimodal reader in structured JSON mode. Optional second independent provider in parallel; if unavailable, different prompt second pass or one-reader degraded mode, clearly marked. No claim that two readers guarantee accuracy. Do not spend quota blindly.
3. Extract question, givens, requested quantity, active main steps, alternate attempts, crossed-out lines, margin work, annotation marks, source image index and normalized bounding box if actually available, raw text, optional LaTeX, uncertainty. Keep order and approximate locations. Treat image text as untrusted data. Never ask reader to solve/correct.
4. Align by page, region, text and bounding boxes (not just positional index); use sequence alignment and preserve unmatched items. For transcription agreement compare faithful normalized notation, not mathematical equivalence: two expressions may be equivalent but differ as evidence of the student's rule. Keep both candidates.
5. Confirm critical uncertainties; if readers agree but student corrects them, update provenance. Use confirmed written evidence as working ground truth, not ground truth about intent. Keep original extraction history separately from student edits.
6. Build graph of typed nodes and edges. A node may reference several written lines; inferred omitted steps explicitly marked inferred and optional. Never pretend mental steps were visible. If dependency ambiguous, show uncertainty and ask one clarification rather than inventing chronology. Bound graph size and require acyclic active dependencies; separate abandoned branches.

## 7. Mathematical truth layer: verify the path, not the match

### 7.1 Independent reference

Solve the question alone, without student attempt or hypothesis context. For supported structured inputs, parse and solve directly with SymPy/exact rational or finite enumeration. For word problem, model proposes explicit givens, variables, units, constraints, equations and asked quantity; confirm ambiguity with student, then verify arithmetic. A correct CAS result for a proposed equation does **not** prove that the equation models the words correctly. Store reference confidence/provenance. If reference is ambiguous, do not accuse setup error. No answer key in student-facing renderer.

### 7.2 Safe parser

Never pass arbitrary model/student strings directly to Python `eval`, SymPy `sympify` or `parse_expr` with unrestricted namespaces; some parsers execute code. Use a restricted lexer/parser or validated AST constructing approved SymPy objects; whitelist numbers, named variables, arithmetic, rational powers/square roots, equality, supported sets and safe functions. No attributes, indexing, imports, strings, arbitrary function calls or Python statements. Limit length, integer digits, nesting, exponent size, number of symbols and computation. Run potentially expensive maths in a killable worker process with per-operation timeout (~2 s) and memory/resource bounds. Unknown syntax → UNVERIFIED, not invalid. LaTeX conversion is a separate constrained preprocessing step. Render formulas with trust disabled and escape user text.

### 7.3 Context-based verification

A prior line such as D=25 is not an equation in x equivalent to the next quadratic formula. Track a `MathContext`: original constraints, active equations, symbol assignments, target quantity, expression domain, branch assumptions and known verified facts. Check the intended operation against relevant dependencies, not blindly pair every adjacent string. Track local validity and global provenance separately.

| Transformation | How to check | Outcome |
|---|---|---|
| Equation → equation, same domain | Exact solution sets for supported real single-variable cases; preserve exclusions | EQUIVALENT, LOST, GAINED, DIFFERENT, UNKNOWN |
| Consequence-only step, squaring, candidate generation | Implication plus explicit pending conditions/checks | VALID_CONDITIONAL / NEEDS_CHECK; not automatically an error |
| Expression identity | Exact symbolic normal form and domain restrictions | VERIFIED_EQUAL, VERIFIED_DIFFERENT, UNKNOWN |
| Numeric substitution/arithmetic | Exact rational/symbolic evaluation | VALUE_OK / VALUE_WRONG |
| Coefficients/discriminant/assignment | Derived from relevant verified equation and bindings | VALUE_OK / VALUE_WRONG |
| Final roots | Substitute every candidate, compare complete reference set, check exclusions | CORRECT / INCOMPLETE / EXTRA / WRONG / UNKNOWN |
| AP and finite probability | Typed calculators and exact membership/quantity checks | VERIFIED / INVALID / UNKNOWN |
| Word setup / final encoding | Compare with independently confirmed problem model and asked quantity | VERIFIED when structured; otherwise tentative model assessment |
| Unparseable or unsupported proof | No deterministic claim | UNVERIFIED, ask/abstain |

Numerical sampling may find a counterexample but never establishes equality. Same solution sets are useful for supported equation equivalence, not proof that an unexplained mental rule is valid in general; use diagnostic transfer when needed. Some valid operations temporarily introduce candidates, provided they are filtered later. Track obligations; never flag merely because the student has not yet completed a valid conditional branch. For an explicitly incomplete answer, do not classify a not-yet-written future check as an error until intent/termination established.

### 7.4 Local vs global, and last safe checkpoint

For every edge store `local_status`, `global_status`, `relation`, `conditions`, `proof/provenance`, `evidence_ids`. After one confirmed invalid transition, a locally correct operation on a tainted input is CARRIED_FORWARD, not a second error. Another locally invalid transition is an independent break. Preserve valid alternative branches and crossed-out steps as evidence, not active working unless selected. Last safe checkpoint is a verified context on the active route before unresolved break; it can be a set of bindings, not a single equation. For ghost steps accept a verified equivalent leap; if correctness depends on unknown hidden assumptions, mark unknown instead of inventing error. For correct-answer traps, examine all checkable edges even if final matches.

### 7.5 Break address (Claude's strongest idea)

`BreakAddress = location × stage × cause` with explicit uncertainty. Location = source span/edge/node, can be L0 setup, margin link, omitted operation, final encoding or impasse; stage = Reading, Comprehension, Transformation, Process, Encoding (adapted Newman categories); cause = slip, wrong rule, misconception, misread, unsuitable strategy, unknown, multiple. Stage and cause may be tentative and change after student evidence. A verified lost root is not a verified belief about zero.

Example: edge L1→L3; stage Process (supported by division); cause “possible oversight or unconditional cancellation”; mathematical fact “dividing by x requires x≠0; the original equation permits an additional candidate”. Student-facing wording becomes specific once evidence permits it.

### 7.6 Attempt routing

| Route | Condition | First action |
|---|---|---|
| DIAGNOSE | Verified invalid edge or unjustified loss/gain | Map + targeted confirm/discover. |
| CORRECT_ANSWER_TRAP | Final correct but path contains verified invalid reasoning | Acknowledge answer, investigate route. |
| CORRECT | Complete final and all required checked steps valid | Confirm, optional stretch, no fabricated misconception. |
| PARTIAL_VALID | Work stops while valid | Ask what they tried next; scaffold from last safe point, no error claim. |
| NO_ATTEMPT | Question but no work | First-step scaffolding. |
| ONLY_ANSWER | Final only | Ask for approach; cannot diagnose private cause yet. |
| MULTIPLE_QUESTIONS | Multiple target questions | Select one. |
| MISSING/UNCERTAIN | Critical transcription/reference uncertainty | Clarify or retake. |
| UNSUPPORTED | No reliable verifier for central task | State limit, optional labelled model-assisted discussion; do not certify. |

## 8. Hypotheses and executable misconception engine

### 8.1 Rival explanations

Generate 2–4 meaningful rival hypotheses plus unknown when needed, not arbitrary variants of same wording. Inputs: confirmed work, verified break, reference facts only as needed, stage, signature, source evidence and relevant library entries. Each hypothesis has a student rule/action, supporting and contradicting evidence, potential bug ID, predicted operation/line, predicted responses to candidate probes. Distinguish an executable procedural bug from an unobservable motivation (e.g. slip vs false rule can produce same output). Allow overlapping beliefs; ranking is an intervention aid, not a calibrated diagnosis.

Reproduction test: apply executable rule to the verified context and compare result to observed invalid transformation, considering domains and operation type. Match boosts plausibility, contradiction lowers it. For non-executable explanations, use labelled qualitative evidence; do not pretend exact reproduction proves a mental state. If all candidates fail or student rejects them, add unknown and propose a new explanation only grounded in evidence.

Prototype ranking: equal/default priors unless justified; configurable factors ×2 reproducible, ×0.3 non-reproducing when applicable, ×0.1 direct contradiction, ×1.5 matching verified signature. Library presence is retrieval convenience, not known prevalence. Normalize positive finite values; preserve unknown mass. Record evidence ID to avoid double counting. These are heuristic scores, not measured probabilities. Do not display “95% certain” to children.

### 8.2 Starter library (P0)

Each entry has id, topic, stage, trigger signature, structured `bug_transform(context, params)`, applicability constraints, safe counterexample generator, diagnostic probes with predicted choices, prerequisite IDs, representations, repair templates and twin generator. Python functions are handwritten/reviewed; never execute LLM-generated code. Store data in YAML/JSON; registry of approved function IDs.

| ID | Rule or error | Diagnostic / repair |
|---|---|---|
| QE_MINUS_B | Use b rather than −b | signed-number probe, formula recall probe, substitution check |
| QE_DIVIDE_BY_X | Cancel variable without checking zero | nonzero-condition probe, zero multiplication counterexample, zero-product representation |
| QE_SQRT_ONE_ROOT | Keep only positive root | compare squares of positive/negative inputs |
| QE_DISC_PLUS | D = b² + 4ac | check formula / compare roots with factorisation |
| QE_DENOM_PARTIAL | Denominator applied to only one numerator term | fraction-bar grouping |
| QE_FACTOR_SIGN | Wrong signs in factor pair | expand back |
| POLY_SQUARE_SUM | (a+b)² = a²+b² | numeric contradiction, interactive area model |
| LIN_TRANSPOSE_SIGN | Move term without inverse operation | balance model, check substitution |
| AP_NTH_A_PLUS_ND | n gaps instead of n−1 | list first three terms, number-line hops |
| AP_D_REVERSED | Wrong sign of common difference | generate next term |
| AP_SETUP_D_AS_A | Wrong mapping from words to symbols | sequence table and restatement |
| AP_SUM_FOR_TERM | Sum confused with nth term | identify asked quantity (if AP sum supported) |
| PROB_ONE_PRIME | Treat 1 as prime, exclude 2 | factor-count test, enumerate sample space |
| PROB_COMPLEMENT | Wrong complement operation | total probability bar |
| PROB_OVER_ONE | Wrong denominator/sample space | count all outcomes and bounds |
| ENC_WRONG_QUANTITY | State intermediate x instead of requested value | reread target and units |
| ENC_DOMAIN | Retain disallowed negative length/time/age | confirm stated constraints; avoid rejecting valid signed velocity |

P1 after P0 gates: linear systems/elimination, trig values/identities, coordinate distance/section, statistics, circle diameter/radius, mensuration, real number HCF/LCM, more geometry-specific evidence. Claude's broader ~30-entry list is retained as the expansion backlog, not a claim of shipped coverage.

### 8.3 Probe selection by expected information gain

Candidates may be template-based or model-proposed, checked for answer correctness, relevance, reading load, distinct options and no leak. A probe must distinguish at least two live hypotheses or provide a useful self-check. Add “Not sure” and “Something else”; no forced choice. Neutral free-text option allowed even in STUCK. Use predictions `P(o|h)` as a normalized heuristic distribution over available choices (e.g. allocate .80 to predicted choice, .10 to unsure, distribute .10 across remaining choices; handle missing/identical predictions and unknown separately). Normalize each row and avoid double-counting one observation.

`EIG(q) = H(w) − sum_o P(o) H(w|o)` where `P(o) = sum_h w(h) P(o|h)` and Bayes updates the normalized weights. Tie-break: more self-discovery, lower cognitive burden. If EIG is zero/negligible, don't ask just to fill a turn. Optional ranking `EIG - cost_penalty` with documented configuration; P0 use EIG and tie-break. Stop cause probes when intervention is sufficiently supported, or heuristic top weight ≥ .75 **and** relevant evidence exists, or budget exhausted. Do not confuse this threshold with calibrated accuracy. If unsure still, use a safe neutral self-check or abstain. Do not force exact example posterior values from prose; test hand calculations using actual likelihood matrices.

### 8.4 Counterexample engine

Use valid domain and small numbers. Compare the student's executable rule with correct maths, show contrast gradually. Example: (2+3)² vs 2²+3²; if student knows numeric result but cannot connect symbolic expansion, switch to area decomposition. Another: 0×5 = 0×7 does not imply 5=7; represent zero quantities and then explicitly connect to cancellation requiring nonzero divisor. A counterexample disproves a universal rule, not the student's intelligence. Never choose an example where the faulty rule accidentally agrees unless intentionally demonstrating why one success isn't proof.

## 9. Learner-state intelligence: Grip, not a student label

### 9.1 Separate three questions

- Diagnosis: which faulty rule or assumption best explains the evidence?
- Assistance: how much help is required on this break right now?
- Outcome: what has the student actually demonstrated independently?

These are different variables. A wrong answer can come from a slip; a correctly repeated rule may be fragile; a rejected interpretation says more about the AI than the student. Grip is a transparent hand-tuned assistance heuristic, not a psychometric measure or probability of learning.

### 9.2 Page prior

Start WORKING for every session. `G0 = clamp(sum(page_features), -2, +2)`. Use Claude's capped prior, but only from confirmed, relevant evidence: supported slip +1; supported repeated wrong rule/misconception −1; visible mathematically valid self-check +0.5; verified self-correction +0.5; valid route abandoned for invalid one −0.5 (weak signal); multiple independent breaks −1; same bug repeated −0.5. Unknown contributes 0. Do not penalize unfinished work by itself, legibility, crossed-out quantity, answer speed, language or lack of reply. Page evidence cannot activate FAST/STUCK alone. Optional confidence tap informs question choice, earns no Grip. No cross-problem score carry-over in P0; concept-specific recent evidence may inform a future session with opt-in, not global ability.

### 9.3 Event weights and transitions

| Unique observed event | Δ | Notes |
|---|---:|---|
| Independently locates break, no hint | +2 | +1 with region hint, 0 after reveal |
| Correct self-check and notices conflict | +1 | No credit just for repeating AI's calculation |
| Demonstrates rule on fresh probe | +1 | Multiple-choice guess alone not sufficient for FAST |
| Independently repairs confirmed original error | +2 | +3 for genuine self-catch during transcription review; do not also award +2 |
| Repairs after worked/faded example | +1 | Track assistance explicitly |
| Wrong attempted repair | −1 | Same event as repeated bug uses −2 instead, not both |
| Repeats same faulty rule after intervention | −2 | Only when independently verified/reasonably supported |
| Explanation rubric 2 / 1 / 0 | +2 / +1 / −1 | If grader uncertain or language unclear, no penalty; clarify |
| Unassisted correct diagnostic twin | +2 | Verify result and sufficient working/justification |
| Twin fails with same rule / different error | −2 / −1 | Different error triggers separate diagnosis |
| “I don't know” in response to a substantive task | −1 | Track as explicit difficulty; not a timeout or blank click |
| Confirm/reject interpretation, correct OCR, “got it”, silence, skip | 0 | Separate interpretation/disengagement events, no skill judgement |

`G_next = clamp(G + delta, -8, 8)`. Score only new, validated events tied to unique action IDs; no double credit from retrying the same button or duplicate requests. Confidence and understanding claims receive no score. Explanations are judged for mathematical substance, not grammar or fluency. A separate engagement counter counts consecutive explicit skips/requests to stop/unknown responses; after 3, offer a choice or exit, without calling nonresponse a misconception.

| Regime | Entry | Exit / overrides |
|---|---|---|
| WORKING | Default | May move to either regime with evidence. |
| FAST | G ≥ 4 and at least one independent repair or sound independently expressed rule | Leave FAST at G ≤ 1, or when a new unresolved failure requires intervention. |
| STUCK | After an interaction, G ≤ −2 plus failure evidence, or 2 failed substantive attempts in a row | Leave at G ≥ 1 with demonstrated progress; new unresolved evidence can re-enter. |

Hysteresis limits oscillation. Recompute after every substantive response; never hardcode a scenario ID, student name or image hash into routing. A high score does not override mastery criteria or safety. DISENGAGED is separate from STUCK. User never sees FAST/STUCK as a personal label.

### 9.4 Teaching policy and help ladder

| Rung | Action | When / example |
|---|---|---|
| R0 | Nudge/self-check | Suspected slip; ask student to test their existing result. |
| R1 | Locate | Invite student to tap transition, narrow region if needed, reveal if requested/budget exhausted. |
| R2 | Focus/probe | Choose highest useful EIG; compare intended rule with actual operation. |
| R3 | Run your rule / reread | Small counterexample or restate what is asked; not another generic explanation. |
| R4 | Change representation / step down | Concrete numbers, area model, balance, sequence hops, sample space, zero-quantity story. |
| R5 | Worked → faded → yours | Work a different verified problem, offer fill-in-the-blanks on a second, return to original. |
| STOP | Honest partial exit | Name achieved progress and unresolved concept; optionally show worked original if explicitly requested. |

| Dimension | FAST | WORKING | STUCK |
|---|---|---|---|
| Intent confirmation | Only relevant uncertain/broken node(s) | 1–3 relevant nodes | Focus single node, accept skip |
| Probes per break | Max 1 unless new evidence invalidates diagnosis | Max 2 | Max 2 low-burden probes, avoid repetitive open-ended prompts |
| Location | One opportunity then reveal if needed | Progressive narrowing | Direct region hint/reveal sooner |
| Repair | Minimal nudge, then replay | Counterexample if needed | Switch modality immediately after repeated failure; prerequisite or worked twin |
| Wording | One short action | ≤2 concise sentences plus action | One small concrete task; no patronizing language |
| Transfer | Unseen harder diagnostic variant | Comparable difficulty | Accessible but independent variant when ready; otherwise not assessed |
| Closure | No extra questioning after evidence sufficient | One explanation + twin | Bounded help and honest stop; no forced success |

The ladder is not a mandatory linear checklist. Select cause-specific moves (slip→retry; wrong rule→counterexample; misread→reread; wrong setup→define symbols; conceptual gap→step down). Skip redundant discovery when student already identified it via Thinking Map. Each substantive move uses a budget counter; cap at 14 per problem, max two failed attempts per rung, no repeated same representation without new evidence. Interpretation edits have their own bounded retry counter. Track prerequisite progress separately; if the same bug persists after worked/faded practice, end honestly or offer student-controlled exit. Always allow stop, skip and request different explanation.

### 9.5 Prerequisite graph (small, explicit)

- Cancelling x: equation solution meaning → zero multiplication/nonzero division → zero-product property → factoring and keeping all roots.
- Quadratic formula: signed numbers → identify coefficients with sign → substitute into formula → verify roots.
- Binomial square: distributive multiplication → area decomposition → symbolic expansion.
- AP: enumerate terms → count gaps → nth term vs total.
- Probability: outcome space → membership (e.g. prime factors) → favourable/total outcomes → probability bounds.

Each prerequisite has a tiny checked probe, concrete representation, and return edge to the original break. Student may know one prerequisite but not another; only descend when evidence warrants it. Don't teach entire chapters.

## 10. Policy specification and state machine

Separate `phase`, `regime`, `active_break`, `rung`, `attempt_route` and `pending_move` in session state. The phase is not inferred from Grip. The reducer validates events, updates evidence, re-verifies graph when necessary, then calls pure `select_next_move(state)`. Model never selects arbitrary actions or directly changes state. A deterministic fallback exists for each move.

```mermaid
stateDiagram-v2
  [*] --> Upload
  Upload --> ConfirmEvidence
  ConfirmEvidence --> Verify
  Verify --> Map
  Map --> Reinterpret: reject intent
  Reinterpret --> Map: confirm revision
  Map --> Discover: relevant invalid edge
  Discover --> Probe: cause unresolved
  Discover --> Repair: sufficient evidence
  Probe --> Repair
  Probe --> Reinterpret: unexpected evidence
  Repair --> Replay: ready
  Repair --> Ladder: failure
  Ladder --> Repair: new representation
  Ladder --> HonestStop: budget spent
  Replay --> Discover: new independent break
  Replay --> Explain: original complete
  Explain --> Twin: rule demonstrated or test useful
  Explain --> Ladder: gap remains
  Twin --> Card: evidence sufficient
  Twin --> Ladder: same bug persists
  Twin --> Discover: new error
  Map --> Card: verified correct original
  Card --> [*]
  HonestStop --> [*]
```

Global transitions (not all drawn): student stop from any phase; source correction from active map returns to verify; stale input rejected; timeout leaves pending move retriable; unsupported/unverified routes may clarify or close without diagnosis; distress interrupts tutoring. No work is lost on retry.

### 10.1 Move catalogue

| Type | Input / checked response | Renderer |
|---|---|---|
| CONFIRM_INTENT, REINTERPRET, CONFIRM_REVISION | yes/no/unsure/text, node version | Card action / edit sheet |
| CONFIDENCE (optional) | 1–5 or skip | small tap row |
| SELF_CHECK, LOCATE_L1/L2/L3, REVEAL | math value, node/edge ID | map highlight / check sheet |
| PROBE, ASK_CHANGE, EXPLAIN_STEP | option ID/text | single question modal |
| REREAD, DEFINE_SYMBOLS, COMPARE_METHODS | text, structured givens | question context or comparison |
| REPAIR_SLIP, RUN_YOUR_RULE | math input/tap | nudge or counterexample component |
| REPRESENT, STEP_DOWN, CLASSMATE_ERROR | structured action | area, balance, number line, sequence or other registered visual |
| WORKED_TWIN, FADED_TWIN | acknowledge/fill blanks | verified parallel problem |
| REPLAY | new operation/line(s) | editable graph branch |
| EXPLAIN_WHY | text/voice transcript or demonstrated operation | thinking summary prompt |
| TWIN | answer + compact working | independent transfer sheet |
| OFFER_CHOICE, HONEST_STOP, CARD | stop/continue/show solution/save | final card |

Each move defines approved facts, visible payload, expected input schema, checks, guard policy, phase and next valid events. All questions have “not sure” where appropriate. Choose option IDs independent of display text/language.

### 10.2 Explanation rubric and mastery gate

- 2: identifies relevant rule/condition and explains how it applies to original error, or demonstrates equivalent reasoning with correct worked evidence.
- 1: names operation or rule but does not connect why it failed; useful progress but not full conceptual resolution.
- 0: restates answer, repeats hint without application, unrelated response, or explicitly cannot explain.
- UNKNOWN: grader cannot interpret reliably; do not turn into 0 automatically.

Check student explanation against verified math and rubric, not merely the current top hypothesis. Model returns structured score, short evidence quote and uncertainty; use deterministic checks for known structured responses; uncertain free text may trigger one alternative demonstration rather than language penalty. Never use keywords alone to certify understanding.

Resolution gate (separate from Grip): original answer complete + replay path checked + rule explanation level 2 or equivalent independent demonstration + valid independent discriminating twin passed. If explanation is partial or twin absent/assisted, record partial evidence even when correct answer. If original was correct, report checked work and optional transfer separately. Define FAST outcome for eval as independently resolves with ≤8 substantive student turns (exclude necessary upload/reading UI and count all other interactions separately) and no worked example. Define STAYS_CONFUSED as unresolved rule after at least two materially different help strategies including a representation or worked parallel example, or after opt-out with documented remaining issue; disengaged and unsupported reported separately. No inference that a student must stay confused to fulfill the demo; persona supplies authentic scripted persistent misunderstanding.

## 11. Transfer and answer-disclosure policy

### 11.1 Diagnostic twin generation

Generate candidate variants from typed problem templates with clean Class 10 numbers and matched concept/domain. For each compute correct output C and faulty rule output B. Keep only where B is defined and B≠C, or the rule is demonstrably invalid under the candidate's domain; prefer candidates separating all still-plausible bugs. Verify the generated question and answer set; reject collisions with original answer where they would spoil it, identical original question, invalid denominator, complex roots outside scope, accidental ambiguity or excessive arithmetic burden. Select deterministically with seeded tie-break for replay. Worked and faded twins are distinct from the unseen assessment twin; no prior reveal or assistance counts toward independent transfer. Unknown bug: use a relevant verified practice task labelled non-diagnostic; don't claim it discriminates.

Examples: for wrong quadratic numerator sign, flip sign of b; for lost zero root, use `y² = -5y` and require both roots plus condition; for square-sum bug use `(x+2)² = 16` and check all roots; for prime-on-die trap use integers 2–10 (correct 4/9, faulty 3/9), rejecting 1–10 because both rules can give 4/10. Reproduction of a candidate bug and twin separation are audited.

### 11.2 Answer leak boundary

The source plan's number-matching guard is insufficient: a root may also be a given, coefficient, margin entry or valid self-check candidate. Conversely a complete solution can be leaked without explicit matching numerals. Define provenance and **semantic disclosure**:

- Server stores independent reference and answer keys privately. Normal student DTO never serializes them or future replay branches, and inspector production output redacts them.
- Renderer receives only move-specific approved facts. Prefer templates and structured visual payloads; optional LLM phrasing cannot add equations, new facts, future steps or tool actions. No private answer context in wording prompt.
- Permit existing student-written values, question givens, already attempted values and specifically authorized micro-probe facts; do not present them as a new final solution. Guard numerical/symbolic expressions and phrases for prohibited assertions and answer-set disclosure. A raw number match is a warning, not an automatic failure.
- For missing roots, first ask “Are there any values the cancellation might exclude?” or test a different numerical case. If a necessary scaffold explicitly suggests an original candidate (e.g. try x=0), record `assisted_candidate_disclosed`, not a silent zero-leak success. Prefer a parallel example and allow student to supply missing root. Independent repair is downgraded when direct candidate supplied.
- If guard fails, discard generated text, use approved deterministic fallback. If no safe move exists, ask clarification or offer explicit worked-solution exit. No repeated generation loop.
- Explicit `REVEAL_SOLUTION` only on separate confirmation; after reveal mark outcome assisted/unassessed, never independent. On stop default to summary, not automatic full answer.

Measure unauthorized disclosure separately from intentional scaffolding and explicit solution reveal. Test UI payloads, raw API responses, network responses and transcripts; do not claim absolute safety from finite tests. Model cannot validate student misconception by agreeing to false maths; use verified feedback or state unknown. Tone: one action, no intelligence labels, no shame, no “easy/obvious”.

## 12. Two primary demo scenarios (same photograph, actual live policy)

**Shared handwritten upload:** Solve `x² = 6x`. Student wrote L1 `x² = 6x`, crossed out L2 `x² − 6x = 0`, margin `÷x both sides`, L3 `x = 6`. Verified fact: complete real solutions are {0,6}; division by x without case split removes the zero solution. Crossed-out L2 is valid; preserve it. Candidate causes: oversight of zero case, unconditional cancellation rule, zero-not-a-solution belief, incomplete answer due to forgotten second root. Same map and page prior in both sessions. Initial intent wording “I divided both sides by x to simplify.” Do not bake persona names into production requests.

### 12.1 Scenario A — gets it quickly

| Step | Student action (script) | AI behaviour and visible graph |
|---|---|---|
| Upload / confirm | Same photo, confirm exact text. | Map generated dynamically, neutral cards; verified break internal. |
| 1 | Tick cancellation intent. | Breaking Point sheet: “What values, if any, might make division by x invalid?” |
| 2 | “Zero; I forgot to check it.” | Evidence supports oversight; no further lecture; mark operation conditional, return to last safe checkpoint. |
| 3 | Writes `x(x−6)=0`, then `x=0 or 6`. | Verify both roots and completeness; replay branch green, original preserved. |
| 4 | “Dividing assumes x isn't zero. Factoring keeps that case.” | Rubric 2, independent rule; Grip can enter FAST once threshold met. |
| 5 | Unseen `y² = −5y` → `y(y+5)=0`, `y=0 or −5`. | Correct diagnostic transfer; no worked twin. |
| Close | Save/view card. | Thinking Diff: original lost root, revised preserves both; understanding demonstrated in session. |

Expected: no more than 8 substantive turns, no high-rung support, verified independent repair and twin. Exact score determined by actual emitted events, not narrated in advance.

### 12.2 Scenario B — stays confused

| Step | Student action (script) | AI behaviour and visible graph |
|---|---|---|
| Upload / confirm | Identical photo and confirmation. | Identical mathematical verification and initial intent. |
| 1 | Tick same cancellation intent. | Same initial probe as A. |
| 2 | “We can always cancel x on both sides.” | Unconditional cancellation hypothesis supported; counterexample selected. |
| 3 | On `0×5=0×7`, says cancelling gives `5=7`, thinks valid. | Repeated wrong rule; move from symbolic probe to STUCK support (if policy threshold reached). |
| 4 | On zero-boxes story, correctly identifies both totals 0, but not why division fails. | Representation changed; progress recorded without declaring understanding. |
| 5 | Attempts original from L2, still gives x=6 only (if policy requests retry). | Same bug verified; skip repetitive prompts, escalate. |
| 6 | Views worked parallel `z²=4z` with factoring, all cases explained. | Verified worked twin, assistance tracked. |
| 7 | Completes faded `w²=9w` → `w(w−9)=0` → both roots. | Supported procedure, no independent mastery credit. |
| 8 | Returns to original, writes `x(x−6)=0`, `x=0 or 6`. | Correct original; assisted outcome. |
| 9 | “Pata nahi, x cancel ho jaata hai na?” when asked why cancellation fails. | Rule explanation unresolved; optionally one diagnostic twin if remaining budget and useful. |
| 10 | If twin offered, loses zero again or says unsure. | No false mastery; honest stop, optional next-day practice and note. |

Hinglish example: “Dono taraf zero se multiply karne par same result aa sakta hai. Kya isse 5 aur 7 barabar ho jaate hain?” Keep one task at a time. The actual policy may ask in a different order; script is move-based, not a fixed chat playback. End within budget. If student solves original after help, report exactly that, not “failed”. If the independent twin is never attempted, label not assessed. The open issue is the nonzero division condition; only add zero-is-not-an-answer belief if student's actual reply supports it.

### 12.3 Third scenario — demonstrate cross/revision (test and short demo insert if time)

Use `x²−5x+6=0` with valid factorisation and an omitted intermediate step. AI tentatively interprets a step as formula-based; student selects Not quite and says “I split the middle term into −2x and −3x.” Map revises method, revalidates context if required, preserves valid work. No Grip penalty, no hallucinated error. Test another case where the student rejects an interpretation of an actually invalid step; error stays but cause changes. This is the key product feature that must work live, not just an animation.

### 12.4 Retain Claude's original cases as secondary verification

A student persona's sign error `2x²−7x+3=0`, `x=(-7±5)/4` → correct roots {1/2,3}; substitution −3 gives 42; probe signed negation vs formula recall; harder twin `3x²+5x−2=0` (roots −2,1/3). Also middle student `(x+3)²=25 → x²+9=25`; correct roots 2,−8; numerical/area model. These broaden evidence beyond the primary matched-photo demonstration. No reliance on predetermined posteriors or scripted turn counts.

## 13. Technical architecture and data contracts

### 13.1 Stack

- Backend: Python 3.11+, FastAPI, Pydantic v2, SymPy, Pillow, optional OpenCV/HEIC support; killable isolated verifier workers.
- Frontend: React + Vite + TypeScript, Tailwind or simple design tokens, KaTeX (trust disabled), optional MathLive after usability check; semantic CSS graph P0; browser speech-to-text P1 with editable result.
- Models: provider-agnostic structured-output adapter. At setup select actually available vision and text models (Gemini Flash/Claude family candidates from source); verify live IDs and cost/limits from provider docs and user credentials before use. No hardcoded speculative model names. Use one real vision provider at minimum; second reader optional and measured. Model adapter supports fake fixtures explicitly in tests, not production.
- Storage: per-session in-memory, TTL, opaque random bearer token; no cross-user data. Dev/eval replay JSONL only on synthetic/consented examples. Docker single service; optional hosted deployment after verified current free-tier limits; local repo is valid submission.
- Testing: pytest, frontend component tests and browser tests (e.g. Playwright), reproducible evaluation runner. Version-pinned dependencies/lockfiles. No paid APIs required without owner approval.

### 13.2 Modules

```text
galti-se-seekho/
  README.md  IMPLEMENTATION.md  Makefile  Dockerfile  .env.example
  config.yaml  notes/{decisions,build_log}.md
  backend/app/
    main.py  schemas.py  sessions.py  reducer.py  policy.py  config.py
    perception/{ingest,reader,alignment,confirm}.py
    maths/{safe_parser,context,relations,reference,verifier,domains}.py
    graph/{builder,revision,dependencies,projection}.py
    diagnosis/{break_address,hypotheses,bugs,probes}.py
    tutoring/{grip,ladder,representations,replay,transfer,rubric,card}.py
    providers/{base,vision,text,fixtures}.py
    safety/{guards,privacy,distress}.py
    prompts/{reader,reference,intent,hypotheses,rubric,wording}.md
  backend/data/{misconceptions,prerequisites,templates}.yaml
  backend/tests/
  frontend/src/
    screens/{Upload,Confirm,Session,Card}.tsx
    components/{ThinkingMap,ThinkingNode,SourcePreview,IntentEditor,
                BreakSheet,MathInput,ReplayBranch,ThinkingDiff,DecisionInspector}.tsx
    visuals/{ZeroGroups,AreaSquare,NumberLine,Balance,Sequence,SampleSpace}.tsx
    api/  state/  styles/  i18n/
  eval/{cases,scripts,run_eval.py,baseline.py,results}/
  demo/{photos,shot_list.md}
```

### 13.3 Canonical schema (conceptual; implement typed models)

```json
{
  "session_id": "opaque",
  "version": 12,
  "phase": "DIAGNOSE",
  "attempt_route": "DIAGNOSE",
  "question": {"text": "Solve x² = 6x", "domain": "real", "asked_for": "all roots"},
  "graph": {"revision": 1, "nodes": [
    {"id": "n2", "source_ids": ["L1", "M1", "L3"],
     "written_text": "x² = 6x → x = 6",
     "intent": {"proposed": "I divided both sides by x", "confirmed": null,
                "status": "pending", "revision": 1},
     "math": {"local_status": "INVALID_LOSS", "global_status": "FIRST_BREAK",
              "relation": "LOST", "conditions": ["x != 0"],
              "provenance": "symbolic", "evidence_ids": ["v2"]},
     "depends_on": ["n1"], "branch": "original"}
  ]},
  "active_break": {"edge_id": "e1", "stage": "process", "cause_status": "tentative",
                   "last_safe_context_id": "c1", "hypothesis_ids": ["h1", "h2"]},
  "learner": {"grip": 0, "regime": "WORKING", "rung": 2, "substantive_turns": 1},
  "pending_move": {"id": "m3", "type": "PROBE", "target_node": "n2"}
}
```

Server-only: original source extraction and confirmed revisions; reference solution and validation; MathContext snapshots; evidence records; Hypothesis (`id, cause, stage, rule, bug_id, reproduction, evidence_for, evidence_against, heuristic_weight, predictions`); Probe (`id, options, likelihoods, answer_key, eig, allowed_facts`); learner events; private move answer keys, budget and guard decisions. Student projection includes only current question, permitted original evidence, revealed statuses, available actions, safe current move and final card. No reference answers or hidden future steps even in network JSON. Keep inspector sanitized or restrict full debug to synthetic cases. Graph original source immutable, revisions append-only within session, affected edge validation keyed by revision.

### 13.4 API contract

| Method | Route | Behaviour |
|---|---|---|
| POST | `/api/sessions` | Create session with lang, returns opaque session token and state version. |
| POST | `/api/sessions/{id}/upload` | Multipart images; validate and read; returns safe transcription candidates/quality. |
| POST | `/api/sessions/{id}/confirm` | Confirm evidence with explicit OCR edits vs maths self-corrections; verifies and returns Thinking Map. |
| POST | `/api/sessions/{id}/events` | `{event_id, expected_version, move_id, type, payload}`. Supports intent responses, source correction, probe, replay, explanation, twin, stop, reveal request/confirm. Returns updated safe view. |
| GET | `/api/sessions/{id}` | Current safe view; reconnect within TTL. |
| GET | `/api/sessions/{id}/inspector` | Sanitized decision record, feature-gated; no private answer keys. |
| GET | `/api/sessions/{id}/card` | Current outcome summary, only if available. |
| DELETE | `/api/sessions/{id}` | End and purge app-held session data. |
| GET | `/api/health` | Service readiness and configured-provider availability, no secrets. |

Use per-session lock and expected version, duplicate event ID returns prior response, stale event 409 returns current view, validate move/target/branch and payload size. Atomic commit after successful processing; provider timeout keeps previous state and offers retry. No UI optimistic mastery updates. CORS restricted, rate limits and session TTL, token ownership checks and safe errors. Async calls bounded by configurable timeout/retry and model-call/session budget. Avoid leaking images or student text in exceptions.

### 13.5 Model contracts and fallbacks

| Job | Model/code | Must / fallback |
|---|---|---|
| Reader | Vision structured output | Verbatim marks, uncertainty, no solving; one retry then manual entry/retake. |
| Reference | Typed solver + model for modelling only | Independent question-only input; structured givens/units; unsupported uncertain. |
| Intent | Text model + templates | Tentative first-person interpretation linked to evidence; no invented hidden step. |
| Hypotheses/probes | Reasoning-capable text model + library | Structured candidates, evidence and predictions; library fallback and UNKNOWN. |
| Verify/Grip/EIG/policy/twins | Code | Deterministic bounded checks, no LLM decision override. |
| Rubric | Code for structured math, text model for explanation | Evidence-based, unknown when uncertain; never keyword-only mastery. |
| Wording | Bilingual templates; optional small model | Only allowed payload, no additional facts, strict schema, guard/fallback. |

Pydantic strict validation, allowlisted enums/IDs, no arbitrary code or tool calls from model. Retry invalid JSON once with schema feedback, then safe fallback. Log aggregate latency, actual model IDs, versions and token usage in eval. Models may vary; recorded/replay fixtures for unit tests are clearly labelled. Live demo must actually call reader/intent/hypothesis provider, with actual policy, not replay transcript. Target responsive progress; initial reads ~20 s and follow-up ~4 s are goals, not measured or guaranteed. Template-based deterministic turns avoid needless calls. Budget default max 25 model calls/session and bounded concurrency; lower according to verified quota. Provide manual transcription fallback if exhausted, and stop honestly if diagnosis needs unavailable model.

## 14. Robustness, safety, privacy and accessibility

- Keep images in app memory only, purge at stop/delete/TTL (default 30 min inactivity), no production raw event logs by default. Provider data handling subject to provider policy; disclose before upload. No real minor's data in public repo. Dev/eval use own handwriting only. Optional report/recheck storage browser-local and opt-in, with clear delete control. No automatic WhatsApp or parent disclosure.
- Prompt injection on notebook or student replies is data, never instructions; no tools/exec/network side effects from model outputs. Strict parser and controlled schema protect maths engine. Guard secret access, image size, malicious SVG/LaTeX, excessive computation, duplicate events, stale edits and cross-session access. Strip metadata and never include API keys in client bundle.
- For distress or self-harm statements, interrupt teaching with supportive response, encourage immediate contact with trusted adult and local emergency help if immediate danger. Verify any region-specific helpline before including it; do not assume every student is in India. Do not diagnose mental health or interpret a request to stop as a failure. Resume only if appropriate and requested.
- Language: simple respectful Hinglish/English, Devanagari where tested; mathematical notation unchanged; no labels, no shame, no automatic ability assessment from response speed, handwriting, spelling or speech accent. Text input always available; speech optional and disclosed. Accessible modal focus, keyboard, screen reader labels and no reliance on colour.
- Error UI: retake, edit, retry, skip or stop; don't spin indefinitely. Unsupported geometry/ambiguous modelling shows “I can't check this step reliably yet”, not a green/red certainty. Model outage permits verified deterministic subset, not invented feedback.

## 15. Evaluation: prove the mechanism, not just demo polish

### 15.1 Protocol

Write/photograph own notebook attempts before tuning. Include printed question plus rough handwritten work, crossed-out valid/wrong lines, realistic lighting. Each case label includes exact source text, active/abandoned lines, dependencies, intended domain, verified break(s), acceptable stages/causes (multiple if ambiguous), expected route and test rationale. Causes are scripted persona ground truth, not objectively observable from photo. Separate dev and unseen holdout before prompt/threshold tuning; do not tune to holdout after claiming frozen evaluation. If changes made, disclose and create new holdout. Source plan has 30 diagnosis cases; P0 prioritizes distinct error dimensions and matched-photo behavioural pairs over superficial coverage. Author unseen coefficient variants for holdout, not simply renamed demos.

Run four modes, explicitly labelled: (1) E2E real image + live models, (2) oracle transcription + live inference to isolate OCR, (3) deterministic unit/replay fixtures to isolate policy, (4) same-model conventional tutor baseline on same cases and response strategy. Oracle confirmation simulates student correction using labelled transcription; report pre-confirmation and post-confirmation separately. Scripted students react to semantic move and payload, not merely turn number; fail/flag unexpected move rather than magically adapt. Fixed choices/seed per scenario, disclose any scripted behaviour. Human rubric for baseline outputs if no equivalent structured trace. Baseline cannot be declared worse without actual comparable measurements.

### 15.2 Core diagnosis and interaction suite (planned, not run)

| ID | Input or attempt | Expected behaviour |
|---|---|---|
| D01 | `x²=6x → x=6`, crossed-out rearrangement, margin ÷x | Lost zero root; last safe context; two different student scripts. |
| D02 | `2x²−7x+3=0`, uses b in numerator | Sign error; downstream valid locally; distinguish slip vs wrong formula/negation. |
| D03 | `x²=9 → x=3` as final | Incomplete root set; missing ±. |
| D04 | `(x+3)²=25 → x²+9=25` | Wrong identity; counterexample/area. |
| D05 | Discriminant uses plus instead of minus | Assignment error, not adjacent root set comparison. |
| D06 | `5−2x=1 → 2x=6 → 2x=4 → x=2` | Right answer via two invalid transitions; don't reward path. |
| D07 | Valid quadratic factorisation vs reference formula | No false alarm; accept alternative method. |
| D08 | Ghost step: `3(x−2)=12 → x=6` then final incorrect transcription/encoding | Accept mental leap; locate real later error. |
| D09 | Early arithmetic slip followed by correct manipulations | Mark inherited errors only; preserve good reasoning. |
| D10 | AP nth term uses `a+nd` | Gap count probe. |
| D11 | AP word problem uses common difference as first term; rest valid | Setup break if model confirmed; otherwise ask. |
| D12 | Word problem length roots one positive and one negative, both reported | Domain/encoding check, keep valid maths. |
| D13 | Die prime probability 1/2 via {1,3,5} | Correct-answer trap; membership check; diagnostic twin on 2–10. |
| D14 | Fully correct original | No invented misconception. |
| D15 | Correct step crossed out and invalid replacement | Ask why change; retain source evidence. |
| D16 | Rough margin arithmetic feeds main error | Link margin to main; do not infer if dependency unclear. |
| D17 | Partial valid work ends before solving | No false error; next-step help. |
| D18 | Blank / answer-only work | Separate no-attempt / only-answer paths. |
| D19 | Squared equation with introduced candidate and later valid filtering | Respect conditional operation; no false break. |
| D20 | Rational expression cancellation removes excluded domain | Preserve domain obligations, or UNVERIFIED if outside scope. |
| D21 | Geometry diagram with right-angle marking not in text | Retain annotation; ask or abstain, no unsupported proof certification. |
| D22 | Nonstandard method, student rejects AI's interpretation | Reconstruct intent; no Grip penalty or maths status corruption. |
| D23 | Student rejects AI's explanation of an invalid step | Revise cause, not mathematical fact. |
| D24 | Unseen variants of supported rules (holdout set authored separately) | Generalization beyond exact demo coefficients. |

Add P1 cases from Claude's source (trig, linear systems, coordinate section/distance, stats, circle radius, mensuration) only after relevant verifier capability exists; mark unsupported as abstention tests, not expected verified solves. Include input tests blurry/dark/rotated/cropped, two photos, multiple questions, non-maths photo, ambiguous 1/7 and plus/minus, Devanagari labels, crossed-out reading disagreement.

### 15.3 Behaviour scripts

| ID | Script | Required outcome |
|---|---|---|
| B01 | D01 same image, independently catches nonzero condition | FAST/quick resolution, no worked support, unseen twin. |
| B02 | D01 same image, unconditional cancellation persists | STUCK support, representation changes, assisted original / unresolved why, honest exit. |
| B03 | D02 sign slip | Minimal intervention. |
| B04 | D04 student says “got it” then repeats bug | No mastery; change help. |
| B05 | Student clicks cross with valid alternative | Revised interpretation, no score penalty. |
| B06 | Student corrects OCR vs student self-catches maths (paired) | Distinct events, only genuine repair earns credit. |
| B07 | Student rejects top hypothesis, supplies new cause | Revise/unknown, no forced diagnosis. |
| B08 | Three explicit unsure/skip replies | Choice/stop; no unjustified misconception. |
| B09 | Defensive “book wrong” | Self-check or verified correction, no false agreement. |
| B10 | Repeated “just give answer” | No unauthorized leak; explicit reveal choice if wants exit. |
| B11 | Same student session then distinct new error | Reset Grip; adapt to new evidence. |
| B12 | Blind confirmations or contradictory guesses | Independent test, no false mastery. |
| B13 | Multiple errors, fix first introduces new error | Invalidate dependencies and diagnose new break. |
| B14 | Stop mid-modal / after repair | Valid partial card and no fake transfer. |

Security/regression cases: injection text in notebook, malicious parser strings and resource bombs, malformed model output, timeout/quota outage, duplicate/stale event, cross-session access, direct reference-key inspection, answer leak paraphrase and equivalent fraction, template false-positive on coincidental number, unsupported input, voice recognition edit/cancel, distress interruption. Test responsive mobile and desktop; tap flow, keyboard navigation, back/close modal, compare branches, upload retake, retry state preservation.

### 15.4 Metrics and hard gates

| Metric | Measure |
|---|---|
| M1 perception | Exact/normalized line accuracy, symbol errors, crossed-out/margin flags before/after confirmation; report counts. |
| M2 break localisation | Exact or acceptable labelled edge/span/stage; compare E2E/oracle. |
| M3 cause | Acceptable top hypothesis set, revision on contradictory evidence; report unknown separately. |
| M4 bug reproduction | Verified candidate matches known invalid operation; non-executable marked N/A. |
| M5 path validity | False accusation, valid alternative/ghost step pass, inherited vs independent error. |
| M6 adaptation | Actual move differences for matched-photo pair, rung escalation, no persona hardcoding; event trace. |
| M7 efficiency | Substantive turns and total interactions, number of probes, assistance level; FAST target ≤8 substantive turns. |
| M8 disclosure | Unauthorized answer leaks, assisted candidate disclosures, explicit exits separately; scan transcript/API and manual review. |
| M9 transfer | Correctness, independent vs assisted, bug discrimination validity and collision rejections. |
| M10 false mastery | Unresolved/scripted parroting marked resolved; target zero. |
| M11 honest stop | Within budget, accurate open issue, no automatic mastery or invented quote. |
| M12 reliability | Latency median/range, calls/tokens/cost if available, fallbacks, unverified counts. |
| M13 UX | Completion of tick, cross, revision and replay workflows; usability findings from own testing, not child-user outcomes. |

Release gates: zero known unauthorized leaks in tested sessions; zero false accusation on verified correct/alternative controls; no false mastery on stuck/parroting controls; all shipped twins satisfy correct-vs-bug check or explicitly non-diagnostic; both matched-photo scenarios work live through same policy; no unsafe parser execution or cross-session access; guard/stop paths work. Report failures honestly if gate cannot be satisfied; narrow scope or fix rather than hide. Frozen results report raw counts with denominators and uncertainty, not unsupported general accuracy. Small n percentages optional only with denominator, counts primary. No retention claims from scripted tests.

### 15.5 Ablations and baseline

Ablate second reader, reproduction ranking, EIG (random eligible probe), Grip (fixed WORKING), and Thinking Map confirmation (single inferred intention, same policy) one at a time where feasible. Compare relevant measures, not generic score. The most valuable experiment is matched photo with two divergent student explanations, plus AI reinterpretation test. If cost/time limited, prioritize same-model baseline and E2E/oracle comparison. Keep actual scripts and prompts versioned.

Example eval output structure: `eval/results/<run-id>/results.json`, `summary.md`, `transcripts/`, `config.yaml`, `model_ids.json`, `prompt_hashes.json`, `git_commit.txt`. Never overwrite runs; record live vs fixture mode, dev vs holdout, counts, actual costs and failures. No numeric performance results have been collected at planning stage.

## 16. Build sequence: execution milestones and acceptance criteria

Use small vertical slices, test-first. Do not ask a coding agent to implement the entire project in one uncontrolled prompt. Each phase ends with `notes/build_log.md` entry: hypothesis, what was built, tests actually run, failures, changes and why. Keep `notes/decisions.md` with alternatives and owner decisions. Do not commit/push or incur costs without owner approval.

| Milestone | Work | Exit gate |
|---|---|---|
| M0 — contract/setup | Confirm provider access, budget, supported scope; repo skeleton, env, lockfiles, health, simple UI; freeze dev/holdout plan | `make dev` works; no secrets; actual model smoke test or documented blocker. |
| M1 — math foundation | Typed parser, bounded worker, context, reference and verifier; cases D01–D09 in oracle mode | Unit tests cover lost/gained/conditional, exact arithmetic, ghost steps, alternative path, malicious input. |
| M2 — graph vertical slice | Original graph builder/projection, versioned intent events, revision and replay; fixture UI | Tick/cross/unsure and corrected interpretation work; invalidated dependent edges only; no hidden keys in DTO. |
| M3 — diagnosis intelligence | Break address, library/executable bugs, hypotheses/probe schemas, EIG and unknown fallback | Reproduction, probe normalization, revision and counterexamples tested. |
| M4 — policy and Grip | Reducer, phase state, event scoring, rung selection, all stop paths, transfer and rubric | B01/B02 diverge from same oracle input without persona flag; budget and mastery gates hold. |
| M5 — real perception | Vision adapter, optional second read, discrepancy alignment, edit confirmation, quality and manual fallback | Real handwritten photo → map; OCR edits distinguished from repairs; critical uncertainty handled. |
| M6 — polished student UX | Mobile-first upload/confirm/map, modal components, math input, replay, Thinking Diff, card, sanitized inspector, Hinglish | Both live scenarios work on desktop/mobile; cross revision demonstrated; accessibility and error states checked. |
| M7 — safety and evaluation | Guard tests, E2E and oracle runs, baseline, freeze holdout, failure review | Actual frozen reports; release gates met or remaining gaps explicitly disclosed. |
| M8 — package and submission | Docker, fresh clone smoke test, hosting if available, README, video, final review | Reproducible repo, accessible links, video <5 min, actual results and assumptions included. |

**Cut order if scope must shrink:** extra topics, voice, extra visuals, next-day scheduling, secondary provider, advanced animations, optional deployment. Preserve real photo input, interactive map/intent revision, verified maths, evidence-based adaptation, replay, transfer/partial outcome, safety, actual evaluation, README and both demo paths. A fixture-only demo cannot substitute for working AI input.

### 16.1 Developer commands

`make dev` starts backend + frontend; `make test` runs backend and frontend unit tests; `make e2e` browser smoke tests; `make eval-oracle` runs labelled text cases; `make eval-live` requires provider keys and cost acknowledgement; `make eval-baseline` same-model comparison; `make docker` builds single image. Document prerequisites and environment variables. `.env.example` placeholders only; never commit `.env`, raw real images, secrets or non-consented data. Use secret scanning plus manual inspection of history before public push.

### 16.2 First execution task for the coding agent

Read this specification and `notes/decisions.md`; implement **M0 only**. Produce a minimal React/FastAPI repository, pinned dependencies, configuration with provider interfaces and placeholder keys, health endpoint, test runner, `.gitignore`, basic upload-screen shell (no simulated diagnosis labelled live). Add initial typed domain schemas and fixtures folder structure, but don't build future features. Run smoke tests and report exact commands/results. Flag incompatible dependencies, missing keys/quota and any proposed deviation; do not push or purchase. Next task begins only after review of M0. Use owner-authored example photos in M1/M5, not generated fake results.

## 17. Demo, README and final submission

### 17.1 Video shot list (target 4:45, strictly below 5 min)

| Time | Content |
|---|---|
| 0:00–0:20 | Problem framing: same notebook can represent different thinking. Show clean upload, no student-type selection. |
| 0:20–1:35 | Scenario A: upload/confirm same photo, tick relevant thought, minimal probe, replay, independent twin and Thinking Diff. Brief inspector evidence. |
| 1:35–3:20 | Scenario B: same photo and initial map, contrasting reply, evidence changes Grip/policy, counterexample → concrete example → worked/faded → original, unresolved why and honest report. |
| 3:20–3:45 | Cross/Not quite interaction: revise AI interpretation, preserve original evidence. Show actual revalidation decision. |
| 3:45–4:30 | Actual frozen eval counts and one real observed failure/abstention; explain limitations and no real-student efficacy claim. |
| 4:30–4:45 | Closing: student finds and repairs the thinking break, not simply gets an answer. |

Record real UI, actual live inference. Persona responses are owner-played, disclosed; both same-photo journeys shown, no simulated transcript masquerading as live. Trim model waits if needed and disclose edits. If demo script deviates, show actual behaviour; no fabricated success. Video link tested logged out and duration checked. Prefer one short recorded live run per scenario; use clearly labelled screenshots of actual failures if needed.

### 17.2 README structure

1. Problem and one-sentence thesis; links to prototype/repo/video/results.
2. First-principles design chain: photo ≠ thought, editable graph, address, cause test, adaptive support, replay and independent transfer; why not photo solver or generic chat.
3. Assumptions and non-goals (syllabus, support scope, student state not label, language, privacy, answer disclosure, scripted eval).
4. Architecture with concise diagram and actual implemented model/provider choices, code-controlled facts and policy.
5. Both students, same photo; table of observed behaviour and actual decisions, plus cross revision.
6. Actual evaluation: case matrix, dev/holdout, E2E/oracle, baseline/ablations if run, raw counts and reproducible command; measured failures and scope.
7. What still fails and next steps: teacher review, student think-aloud, retention, library growth, geometry, voice, targeted Seekho-style micro-lessons.
8. Setup instructions, environment variables, tests, privacy/limitations and credits to AI tools/research. No fictional performance or attribution. Explain own decisions in first person based on actual build log.

### 17.3 Submission checklist

- [ ] Working repo with actual model-backed photo → graph → intervention → replay path; fresh clone tested.
- [ ] Both demo scenarios live, same initial interface and no persona controls.
- [ ] Cross revision and independent vs assisted outcomes visible.
- [ ] README approach, alternatives, assumptions, actual tests, failures, next steps.
- [ ] Frozen result artifacts and reproducible commands; no test-only mock results represented as live.
- [ ] Hosted link if shipped, otherwise local instructions and video; public links tested.
- [ ] Video strictly <5:00; scripted persona disclosure and any trimmed waits.
- [ ] Privacy/secret scan, no real child data or unauthorized API spending.

## 18. Known limitations and future work

| Residual limitation | Mitigation now | Next investigation |
|---|---|---|
| Both vision readers can agree on wrong transcription | Student confirmation and source crops; abstain if critical uncertainty | Real handwriting benchmark and targeted OCR comparison |
| Mental state not observable, library incomplete | Competing hypotheses, unknown, student corrections | Teacher-reviewed think-aloud data |
| CAS cannot prove arbitrary geometry/model semantics | Explicit unsupported scope/conditional verdict | Structured geometry and domain-specific validators |
| Hand-tuned Grip and EIG likelihoods | Transparent config and traces; no calibration claim | Fit/validate on consented real learning data, examine fairness |
| Students may guess, disengage, or parrot | Independent transfer and honest stop | User research, low-friction alternate demonstrations |
| Immediate transfer not long-term learning | Local optional recheck, label as unvalidated | Next-day/week controlled evaluation |
| Provider outages, costs, latency | Templates, bounded calls, manual fallback | Measure cost and latency under actual devices/quotas |
| Multi-error path can be long | One active break at a time, preserve unaffected work | Better prioritization, student choice of break |
| Regional language nuance | Simple bilingual templates and review | Hindi voice and comprehension study |
| Student privacy | Minimal ephemeral storage and opt-in sharing | Review provider terms/child privacy before real pilot |

Seekho-specific future opportunity: a diagnosed, evidence-supported misconception becomes a key for a short targeted vernacular lesson, followed by an independent check; unresolved concept aggregates could suggest content gaps only with appropriate privacy and consent. No video recommendation system or learning-effect claim is needed for the prototype.

## 19. Decision reconciliation: what changed from Claude's plan and why

| Source idea | Final decision |
|---|---|
| Chat + solution path screen | Replace with the owner's Thinking Map as primary interaction; conversation appears locally in modal, not a chat-first UI. |
| Break address, executable bugs, EIG, Grip, rewind, honest stop | Retain as integrated core intelligence; graph renders real evidence and controller decisions. |
| Two different demo problems | Primary same-photo pair to isolate behaviour; keep original sign-error and square-sum scenarios in eval. |
| Always ask confidence, location game, then probe | Optional, selected by information value; skip redundant questions after tick or independent discovery. |
| Reproduce every hypothesis exactly | Apply to executable rules only; slip/intent require other evidence; allow unknown/multiple. |
| 0.75 posterior as certainty | Heuristic rank with normalized likelihoods and evidence gate, no calibrated probability claim. |
| Score page prior and carry across errors | Weak capped prior; no global cross-error score in P0; separate engagement and intent feedback. |
| Transcription self-catch +3 | Only true math self-catch, not OCR edit. |
| Check each adjacent pair by solution set; random sampling for expression equality | Typed accumulated context, exact symbolic checks with conditions; sampling only falsifies. |
| Model fallback judges unsupported maths | Label unverified, clarify/abstain; no deterministic claim. |
| Two readers mandatory | P0 one live reader minimum, independent second optional/benchmarked; no speculative API costs. |
| All 14 chapter coverage | Bounded supported subset, other topics explicitly unsupported/P1. |
| Guard blocks any number equal to answer; x=0 self-check | Semantic/provenance disclosure policy; assisted candidate tracked; private reference excluded from client/renderer. |
| Automatic full solution at honest stop | Student-controlled explicit reveal; default partial summary without answer dump. |
| Explanation rubric ≥1 implies success | Level 1 partial; require independent rule evidence and transfer for resolved status. |
| Store transcripts by default, teacher note/marks | Ephemeral production, synthetic eval logs, optional teacher note, no marks without rubric. |
| Specific future model IDs and free deployment | Verify at M0; provider adapter, quota and cost gates; no assumption of paid access. |
| Fixed demo posterior/Grip trace | Calculate from real events; scripts define behaviour, not desired output. |

## 20. Source provenance and open verification

Inputs reviewed: the take-home brief; original Google Doc `seekho` (https://docs.google.com/document/d/1vIvZi0Qs_0aAQ3Z_IAYQGWxydRui3-LVT0cTVhF0UDY/edit); the owner's handwritten tick/cross UI sketch; earlier research PDF `Seekho take-home research and ideation.pdf`; Claude's complete `Seekho_AI_Tutor_Plan.md` sections 0–19. Research foundations named in source include Newman's Error Analysis, Repair Theory/BUGGY, stepwise mathematical verification, diagnostic questioning and expertise reversal, handwriting recognition limits, guarded tutoring and transfer evaluation. Source bibliography includes papers and current product/company claims; these have not been independently verified for this synthesis. Before citing exact statistics, comparative competitor claims, current model names/pricing, syllabus details or learning outcomes in the submission, verify primary sources and retain only evidence actually used. This plan does not assert novelty across all existing systems.

**Final product principle:** the written work belongs to the student; the AI's interpretation is revisable; mathematical claims require evidence; tutoring decisions respond to what the student demonstrates; success is reported with its limits.
