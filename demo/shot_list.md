# Video shot list: Galti Se Seekho (target 4:40, strictly under 5:00)

The recording script for the submission video, following IMPLEMENTATION.md 17.1. Part of: demo. Uses the running app (`make dev`), `demo/photos/D01.jpeg` and the final evaluation run in `eval/results/`.

## Rules for recording

- **Record the real UI with live models.** No simulated transcript is shown as live. If the app does something different from this script, record what it actually does and narrate that.
- **Scripted personas.** Both students are played by me from a written script. Put this caption on screen for the whole of 0:20–3:10: *"Students played by the author from a written script. Not real students."*
- **The script is move-based, not a fixed order.** The policy may ask its questions in a different order. Answer each question as the student's line below says, whenever that question appears.
- **Trimmed waits.** Model waits (photo reading, checking) may be cut. Add a caption "(wait trimmed)" at each cut and disclose it in the video description.
- **Same start for both students.** Same photo, same confirm, same first map. No student-type choice exists, and none is shown.
- **Before recording:**
  - Set `inspector_enabled: true` in `config.yaml` (it is off by default) and restart `make dev`.
  - Use English, so viewers can follow.
  - Open the browser at desktop width.
  - Clear any saved practice.
- **Quota.** Each photo session uses about 4–6 Groq requests: reading, card wording, hypotheses and explanation scoring. Groq allows about 100 a day per model, so count rehearsals.
- **On-screen labels.** The button names below are from the current build. If the UI terminals rename them, use the new names.

## 0:00–0:20: The problem (20 s)

| Do | Student says |
| --- | --- |
| Open the Upload screen. Hover over "Add 1 or 2 photos" and the language switch. Show that there is no "beginner/advanced" choice anywhere. | (no student yet) |

**Narration:** "The same notebook page can hide very different thinking, so this app reconstructs the student's reasoning and lets their replies, not a label, decide how much help they get."

## 0:20–1:30: Student A, gets it quickly (70 s)

| Do | Student says |
| --- | --- |
| 1. Add photo → pick `demo/photos/D01.jpeg` → **Continue**. Show "Sending your photo", then "Reading your writing" (trim the wait). | — |
| 2. Confirm screen: point at the four lines, including the crossed-out line and the margin note. If any *x* was misread, use **Change → That isn't what I wrote** to fix it. Then **Check my working**. | — |
| 3. Map: show the headline "Almost there! Your answer isn't right yet." Tap **That's my thinking** on "Understand the question", then on "Divide both sides" ("I divided both sides by x to simplify."). Show the "Caught it!" mark. | "Yes, that's what I did." |
| 4. Confidence tap → **Skip**. Probe "Could any value of x make dividing both sides by x a problem?" → **Yes, there is such a value** → type the reply → send. | "Zero; I forgot to check it." |
| 5. Replay from the last safe step: type `x(x − 6) = 0`, send; then `x = 0 or x = 6`, send. Show the teal "Verified" marks. | — |
| 6. Explain: type the answer and send. | "Dividing assumes x isn't zero. Factoring keeps that case." |
| 7. Twin ("One more, on your own"): solve the twin the app shows, with working. For example, for y² = 7y type `y(y − 7) = 0` and `y = 0 or y = 7`. | (works it out) |
| 8. Card: show the outcome "Solved on your own", then the Thinking Diff on **Compare**. Open **How the AI decided** for 3 seconds: regime FAST, top hypothesis, ledger. | — |

**Narration:** "One reply showed the student had just overlooked zero, so the app asked one question, let them rebuild from their own last safe step, and checked them on a twin built so that the old rule gives a different answer."

## 1:30–3:10: Student B, stays confused (100 s)

| Do | Student says |
| --- | --- |
| 1. Back to Upload, same photo, same confirm (speed up both). Show the identical first map and headline. | — |
| 2. Tick both cards. Confidence → **Skip**. Same probe → **No, dividing by x always works** → type the reply. | "We can always cancel x on both sides." |
| 3. Counterexample "Try your rule here: 0 × 5 = 0 × 7 is true. Cancel 0 from both sides. Is 5 = 7 true?" → **Yes, still true** (use the option's on-screen label). | "Yes, still true." |
| 4. Representation (Row A has 5 empty boxes, Row B has 7) → **0 in both rows**. | "Both rows have zero." |
| 5. Replay: type `x² − 6x = 0`, then `x = 6`. | (repeats the old ending) |
| 6. Worked twin: read the steps → **Next**. Faded twin: fill in the blanks, for example `z(z + 4) = 0` and `z = 0 or z = −4` (use the numbers shown). | — |
| 7. Replay the original: `x(x − 6) = 0`, then `x = 0 or x = 6`. | — |
| 8. Explain: type the reply. | "Pata nahi, x cancel ho jaata hai na?" |
| 9. Card: show "Solved with help", the open issue "When it is safe to divide both sides by x." and the Thinking Diff. Open **How the AI decided** for 3 seconds: regime STUCK, highest rung, help used. | — |

**Narration:** "Same photo and same first map, but this reply supports a cancelling rule, so the app tests the rule, changes representation, then works an example, and stops honestly when the why is still open."

## 3:10–3:35: Cross revision (25 s)

| Do | Student says |
| --- | --- |
| Upload → **Or type it**. Question `Solve x² + 6x − 7 = 0.` Working, one line each: `x² + 6x − 7 = 0`, `x² + 6x + 9 = 16`, `(x + 3)² = 16`, `x + 3 = ±4`, `x = 1 or x = −7`. → **Continue**. On the card for `x² + 6x + 9 = 16`, tap **Not quite** and type the reply → send. Confirm the revised wording. Open **How the AI decided**: show the intent revision with no Grip change and no maths status change. | "I moved the 7 across and added 9 to both sides to make a perfect square." |

**Narration:** "When the AI misreads a valid method, the student corrects it, and only the interpretation changes: no penalty, no invented mistake."

## 3:35–4:25: Actual results and an honest failure (50 s)

| Do | Student says |
| --- | --- |
| 1. Open `eval/results/<final run>/summary.md`. Scroll to the counts with denominators, the release gates, the holdout line and the baseline comparison (if it was run). Read out 3 numbers from the file; no numbers from memory. | — |
| 2. Show one real failure. First choice: upload `demo/photos/D01_cursive.jpeg` (1 vision call) and show the Confirm screen. Earlier, every cursive *x* was read as *n* with nothing flagged. If it now reads correctly, say so, and show a failure or abstention from the final run instead (for example D21's "I can't fully check this yet"). | — |

**Narration:** "These are raw counts from the frozen run on scripted cases, including a holdout I wrote by hand outside every build session, and the reader can still be confidently wrong, so none of this is evidence of learning in real students."

## 4:25–4:40: Close (15 s)

| Do | Student says |
| --- | --- |
| Return to Student A's Thinking Diff, then hold on the title and tagline. | — |

## After recording

- Check that the total length is under 5:00 (target 4:40) and that the persona caption is visible.
- Add the "(wait trimmed)" captions.
- Write the disclosure in the description: scripted personas, trimmed waits, and the number of live model calls used.
- Test the video link while logged out.

**Narration:** "The goal is not a right answer on screen, but a student who finds where their own thinking turned and repairs it."

