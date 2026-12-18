# Behaviour scripts (IMPLEMENTATION.md 15.3)

Pipeline part: eval. Each `Bxx.yaml` is a scripted student, played by `eval/driver.py` through the real API routes
(the same session, policy and routes as any student). The app never receives a persona flag or a script ID: only the
replies differ. Scripts react to the move that is open (its type and its option IDs), not to a turn number. A move the
script has no reply for is flagged as unexpected and the session stops there; the script never adapts on its own.

Disclosed scripted behaviour (test-only reads of server state, never sent to the app):
- `twin: solve` writes correct working for an equation twin from the private reference solution of the twin question;
  `twin: repeat_bug` writes the twin's faulty-rule answer (B); `faded: solve` writes the faded twin's blank answers.
  These stand for "a student who solves it" or "a student who repeats the rule".
- `locate: last` taps the last card offered.

Fields (all optional except `id`, `case` and `expect`):
- `cards`: `confirm` (tick every asking card), `unsure`, `{correct: <words>}` ("Not quite" on the first asking card,
  then confirm the revised reading, then tick the rest) or `{source: {line: <id>, text: <what is written>}}` ("That
  isn't what I wrote" on the card holding that line).
- `confidence`: 1 to 5, or null to skip the tap.
- `probes`: a list of `{option, text}`; the first whose option the open probe offers is sent. `probe_fallback`:
  an option (for example `not_sure`) to send to any other probe; every use is recorded.
- `choices`: preferred options per move type (`RUN_YOUR_RULE`, `REPRESENT`, `STEP_DOWN`); the first offered is sent.
- `locate`: a node id or `last`. `worked: ack`. `faded: solve`. `replays`: one list of typed lines per replay opened.
- `explanations`: texts in order (the last one repeats). `twin`: `solve`, `repeat_bug`, `dont_know` or `skip`.
- `offer_choice`, `reveal_confirm`: options for the 3-skip choice and the reveal confirmation, in order.
- `actions`: `{MOVE_TYPE: [skip | dont_know | stop | reveal | another_way, ...]}` used instead of answering for the
  first appearances of that move type; `"*"` applies to any substantive move.
- `sessions`: several sessions in one script (paired scripts); each has its own `case`, replies and `expect`.
- `expect`: the required outcome of 15.3, as checks (see `driver.check_expectations`).
