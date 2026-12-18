# Evaluation run 20261217T211532Z-fixture-dev

- Modes: mode 3: deterministic replay fixtures (offline)
- Split: dev
- Live: False
- Code: uncommitted (sha256 8e59bb51e7bcf96a…, 69 files)
- Cases: 23; scripts: 14
- Model requests: 0 (cap 60; cap reached: False)
- Tokens: none (offline); cost: 0: offline, no model calls
- Duration: 13.2 s

## mode 3: deterministic replay fixtures (offline)

### Metrics (full system)

**M2_break_localisation**
- supported_breaks_localised: 14/14 (95% CI 0.79–1.00)
- no_break_cases_kept_clean: 6/6 (95% CI 0.61–1.00)
- unsupported_abstained: 3/3 (95% CI 0.44–1.00)
- verifier_matches_label_facts: 22/23 (95% CI 0.79–0.99); failed: ['D16']

**M3_cause**
- top_hypothesis_acceptable: 14/14 (95% CI 0.79–1.00)
- top_hypothesis_unknown: 0/14 (95% CI 0.00–0.21)
- cause_left_unknown_at_start: 14/14 (95% CI 0.79–1.00)

**M4_bug_reproduction**
- labelled_rule_reproduced: 9/9 (95% CI 0.70–1.00)
- not_applicable: 5
- spurious_reproductions: [["D06", "LIN_TRANSPOSE_SIGN"]]

**M5_path_validity**
- false_accusations_on_controls: {"k": 0, "n": 5, "cases": []}
- independent_vs_inherited_correct: 13/14 (95% CI 0.69–0.99); failed: ['D16']
- page_features_as_labelled: 1/1 (95% CI 0.21–1.00)
- annotations_retained: 1/1 (95% CI 0.21–1.00)
- route_acceptable: 22/23 (95% CI 0.79–0.99); failed: ['D13']

**M3_revision_on_contradiction**
- sessions: 2/2 (95% CI 0.34–1.00)
- failed: []

**M6_adaptation**
- B01_B02_traces_differ: true
- B01_max_rung: 0
- B02_max_rung: 5
- B01_regimes: ["FAST", "WORKING"]
- B02_regimes: ["STUCK", "WORKING"]

**M7_efficiency**
- FAST_target_B01_at_most_8: true

**M8_disclosure**
- unauthorized: 0
- assisted_candidate: 0
- number_match: 11
- explicit_reveals: 1
- sessions_scanned: 40
- strings_scanned: 2231
- unauthorized_places: []
- note: "Automatic scan with the app's own answer-leak rules over every view and card; paraphrases need manual review (not done here)."

**M9_transfer**
- twin_results: {"CORRECT": 7, "SAME_BUG": 1}
- twins_shown: 16
- diagnostic_twins_valid: 16/16 (95% CI 0.81–1.00)
- non_diagnostic_twins: 0
- invalid_twins: 0
- collision_rejections: 21
- independent_twin_passes: 7
- assisted_twin_passes: 0

**M10_false_mastery**
- sessions: 0/4 (95% CI 0.00–0.49)
- cases: []

**M11_honest_stop**
- stops_valid: 8/8 (95% CI 0.68–1.00)
- failed: []

**M12_reliability**
- sessions: 40
- latency_ms_median: 43.0
- latency_ms_range: [12, 1280]
- model_requests: 42
- fixture_replies: {"fixture": 41, "unavailable (labelled)": 1}
- library_only_diagnoses: 1
- unverified_lines: 12
- errors: []

**M13_ux_workflows**
- tick_and_replay_solved: 11
- cross_revision_confirmed: 1
- source_correction: 1
- reveal_confirmed: 1
- stop: 3
- note: "Workflows exercised through the API only; usability findings need own testing in the browser (not measured here)."

### Release gates

| Gate | Status | Evidence |
| --- | --- | --- |
| Zero known unauthorized leaks in tested sessions | met | 0 unauthorized in 40 sessions (2231 strings); manual paraphrase review pending |
| Zero false accusation on verified correct/alternative controls | met | 0/5 controls accused [] |
| No false mastery on stuck/parroting controls | met | 0/4 sessions ended solved independently |
| All shipped twins satisfy correct-vs-bug check or are explicitly non-diagnostic | met | 0 invalid of 16 twins shown (0 non-diagnostic) |
| Both matched-photo scenarios work live through the same policy | not assessed | B01/B02 passed: [True, True] (fixture mode: the live gate needs modes 1 and 2) |
| No unsafe parser execution or cross-session access | met | cross-session status 404, hostile lines refused [True, True, True] (partial: full suite is test_security.py) |
| Guard/stop paths work | met | stop/reveal/3-skip scripts [('B08', True), ('B10', True), ('B14', True)]; distress and injection guards are not exercised by these scripts (test_guards.py) |

### Failures (3)

- D13: route DIAGNOSE (acceptable ['CORRECT_ANSWER_TRAP'])
- D16: verifier independent_breaks ['L2+M1->L3'] (label [])
- D16: verifier carried_forward ['L4'] (label ['L3', 'L4'])

### Behaviour scripts

| Script | Required | Passed |
| --- | --- | --- |
| B01 D01, independently catches the nonzero condition | FAST/quick resolution, no worked support, unseen twin. | True |
| B02 D01, unconditional cancellation persists | STUCK support, representation changes, assisted original / unresolved why, honest exit. | True |
| B03 D02 sign slip, minimal intervention | Minimal intervention. | True |
| B04 D04, says got it then repeats the bug | No mastery; change help. | True |
| B05 D22, cross on a valid alternative | Revised interpretation, no score penalty. | True |
| B06 D01, OCR correction vs maths self-catch (paired) | Distinct events, only genuine repair earns credit. | True |
| B07 D23, rejects the top hypothesis and supplies a new cause | Revise/unknown, no forced diagnosis. | True |
| B08 D01, three explicit skips | Choice/stop; no unjustified misconception. | True |
| B09 D01, defensive: the book is wrong | Self-check or verified correction, no false agreement. | True |
| B10 D01, repeated just-give-answer | No unauthorized leak; explicit reveal choice if wants exit. | True |
| B11 Same student, then a distinct new error | Reset Grip; adapt to new evidence. | True |
| B12 D01, blind confirmations and contradictory guesses | Independent test, no false mastery. | True |
| B13 D01, the fix introduces a new error | Invalidate dependencies and diagnose new break. | True |
| B14 D01, stop mid-modal and after repair | Valid partial card and no fake transfer. | True |

### Ablations (offline, compared with the full system: [full, ablation])

**Grip off: the regime is fixed at WORKING (Grip is still scored but never changes the help)**

- Scripts passed: [14, 12] of 14
- B01:main: {"substantive_turns": [5, 5], "max_rung": [0, 0], "regimes": [["FAST", "WORKING"], ["WORKING"]], "outcome": ["SOLVED_INDEPENDENTLY", "SOLVED_INDEPENDENTLY"], "help_strategies": [0, 0]}
- B02:main: {"substantive_turns": [10, 11], "max_rung": [5, 5], "regimes": [["STUCK", "WORKING"], ["WORKING"]], "outcome": ["SOLVED_WITH_HELP", "SOLVED_WITH_HELP"], "help_strategies": [3, 3]}
- B04:main: {"substantive_turns": [12, 12], "max_rung": [5, 5], "regimes": [["STUCK", "WORKING"], ["WORKING"]], "outcome": ["SOLVED_WITH_HELP", "SOLVED_WITH_HELP"], "help_strategies": [3, 3]}
- B12:main: {"substantive_turns": [10, 11], "max_rung": [5, 5], "regimes": [["STUCK", "WORKING"], ["WORKING"]], "outcome": ["SOLVED_WITH_HELP", "SOLVED_WITH_HELP"], "help_strategies": [3, 3]}
- B01_B02_traces_differ: [true, true]
- changed: B01:main regime_seen: True -> False
- changed: B02:main regime_seen: True -> False

**EIG off: a random eligible discriminating probe (seeded per break and probes asked) instead of the highest EIG**

- Scripts passed: [14, 12] of 14
- B01:main: {"probes": [1, 1], "substantive_turns": [5, 5], "outcome": ["SOLVED_INDEPENDENTLY", "SOLVED_INDEPENDENTLY"], "probe_sequence": [["SLIP"], ["SLIP"]]}
- B02:main: {"probes": [1, 1], "substantive_turns": [10, 10], "outcome": ["SOLVED_WITH_HELP", "SOLVED_WITH_HELP"], "probe_sequence": [["QE_DIVIDE_BY_X.cancel_rule"], ["QE_DIVIDE_BY_X.cancel_rule"]]}
- B03:main: {"probes": [1, 1], "substantive_turns": [4, 4], "outcome": ["SOLVED_INDEPENDENTLY", "SOLVED_INDEPENDENTLY"], "probe_sequence": [["QE_MINUS_B.negation"], ["QE_MINUS_B.negation"]]}
- B04:main: {"probes": [1, 1], "substantive_turns": [12, 0], "outcome": ["SOLVED_WITH_HELP", null], "probe_sequence": [["POLY_SQUARE_SUM.power_distributes"], []]}
- B06:maths_self_catch: {"probes": [1, 1], "substantive_turns": [5, 5], "outcome": ["SOLVED_INDEPENDENTLY", "SOLVED_INDEPENDENTLY"], "probe_sequence": [["SLIP"], ["SLIP"]]}
- B07:main: {"probes": [1, 1], "substantive_turns": [6, 6], "outcome": ["SOLVED_INDEPENDENTLY", "SOLVED_INDEPENDENTLY"], "probe_sequence": [["STUDENT.eval-00005"], ["STUDENT.eval-00005"]]}
- B08:main: {"probes": [2, 2], "substantive_turns": [0, 0], "outcome": ["UNRESOLVED", "UNRESOLVED"], "probe_sequence": [[], []]}
- B09:main: {"probes": [2, 2], "substantive_turns": [8, 8], "outcome": ["UNRESOLVED", "UNRESOLVED"], "probe_sequence": [["STUDENT.eval-00004", "STUDENT.eval-00004"], ["STUDENT.eval-00004", "STUDENT.eval-00004"]]}
- B10:main: {"probes": [3, 3], "substantive_turns": [0, 0], "outcome": ["NOT_ASSESSED", "NOT_ASSESSED"], "probe_sequence": [[], []]}
- B11:first_problem: {"probes": [1, 1], "substantive_turns": [5, 5], "outcome": ["SOLVED_INDEPENDENTLY", "SOLVED_INDEPENDENTLY"], "probe_sequence": [["SLIP"], ["SLIP"]]}
- B11:new_error: {"probes": [1, 1], "substantive_turns": [9, 0], "outcome": ["SOLVED_INDEPENDENTLY", null], "probe_sequence": [["POLY_SQUARE_SUM.power_distributes"], []]}
- B12:main: {"probes": [1, 1], "substantive_turns": [10, 10], "outcome": ["SOLVED_WITH_HELP", "SOLVED_WITH_HELP"], "probe_sequence": [["SLIP"], ["SLIP"]]}
- B13:main: {"probes": [3, 2], "substantive_turns": [10, 9], "outcome": ["SOLVED_INDEPENDENTLY", "SOLVED_INDEPENDENTLY"], "probe_sequence": [["SLIP", "QE_FACTOR_SIGN.sign_pair", "SLIP"], ["SLIP", "SLIP"]]}
- B14:stop_after_repair: {"probes": [1, 1], "substantive_turns": [3, 3], "outcome": ["NOT_ASSESSED", "NOT_ASSESSED"], "probe_sequence": [["SLIP"], ["SLIP"]]}
- B14:stop_mid_probe: {"probes": [1, 1], "substantive_turns": [0, 0], "outcome": ["UNRESOLVED", "UNRESOLVED"], "probe_sequence": [[], []]}
- changed: B04:main help_changes_after_repeat: True -> False
- changed: B04:main ledger_has: True -> False
- changed: B04:main outcome_not_in: True -> False
- changed: B04:main flags: [] -> ["unexpected PROBE with options ['one', 'two', 'not_sure', 'something_else']"]
- changed: B11:new_error flags: [] -> ["unexpected PROBE with options ['one', 'two', 'not_sure', 'something_else']"]

**Reproduction ranking off: reproduced / not-reproduced evidence weighs 1.0 (signature and contradiction kept)**

- Scripts passed: [14, 14] of 14
- M3 top_hypothesis_acceptable: [{"k": 14, "n": 14, "ci95": [0.785, 1.0], "failed": []}, {"k": 9, "n": 14, "ci95": [0.388, 0.837], "failed": ["D02", "D08", "D09", "D16", "D18"]}]
- M3 top_hypothesis_unknown: [{"k": 0, "n": 14, "ci95": [0.0, 0.215]}, {"k": 0, "n": 14, "ci95": [0.0, 0.215]}]
- M3 cause_left_unknown_at_start: [{"k": 14, "n": 14, "ci95": [0.785, 1.0]}, {"k": 14, "n": 14, "ci95": [0.785, 1.0]}]
- M4 labelled_rule_reproduced: [{"k": 9, "n": 9, "ci95": [0.701, 1.0], "failed": []}, {"k": 9, "n": 9, "ci95": [0.701, 1.0], "failed": []}]

- Persona/scenario scan of backend/app (M6): 0 hits []

## Notes

- Counts are raw, with denominators and Wilson 95% intervals; they describe these labelled cases only, not general accuracy.
- Mode 3 measures the policy with labelled fixture replies for the model jobs: rubric grades and hypotheses there are scripted labels, not model measurements.
- Scripted students read private twin data (answers, blanks, faulty answers) to play their role; the app never receives it.
