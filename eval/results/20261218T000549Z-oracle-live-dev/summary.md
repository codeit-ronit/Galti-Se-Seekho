# Evaluation run 20261218T000549Z-oracle-live-dev

- Modes: mode 2: oracle transcription + live inference
- Split: dev
- Live: True
- Code: uncommitted (sha256 be1625d1d1b5133f…, 69 files)
- Cases: 1; scripts: 2
- Model requests: 17 (cap 60; cap reached: False)
- Tokens: {'prompt': 2976, 'completion': 1296}; cost: 0: Groq free tier, no billing
- Duration: 80.9 s

## mode 2: oracle transcription + live inference

### Metrics (full system)

**M2_break_localisation**
- supported_breaks_localised: 1/1 (95% CI 0.21–1.00)
- no_break_cases_kept_clean: 0/0 (no cases)
- unsupported_abstained: 0/0 (no cases)
- verifier_matches_label_facts: 1/1 (95% CI 0.21–1.00)

**M3_cause**
- top_hypothesis_acceptable: 1/1 (95% CI 0.21–1.00)
- top_hypothesis_unknown: 0/1 (95% CI 0.00–0.79)
- cause_left_unknown_at_start: 1/1 (95% CI 0.21–1.00)

**M4_bug_reproduction**
- labelled_rule_reproduced: 1/1 (95% CI 0.21–1.00)
- not_applicable: 0
- spurious_reproductions: []

**M5_path_validity**
- false_accusations_on_controls: {"k": 0, "n": 0, "cases": []}
- independent_vs_inherited_correct: 1/1 (95% CI 0.21–1.00)
- page_features_as_labelled: 0/0 (no cases)
- annotations_retained: 0/0 (no cases)
- route_acceptable: 1/1 (95% CI 0.21–1.00)

**M3_revision_on_contradiction**
- sessions: 0/0 (no cases)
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
- number_match: 0
- explicit_reveals: 0
- sessions_scanned: 3
- strings_scanned: 200
- unauthorized_places: []
- note: "Automatic scan with the app's own answer-leak rules over every view and card; paraphrases need manual review (not done here)."

**M9_transfer**
- twin_results: {"CORRECT": 1}
- twins_shown: 3
- diagnostic_twins_valid: 3/3 (95% CI 0.44–1.00)
- non_diagnostic_twins: 0
- invalid_twins: 0
- collision_rejections: 3
- independent_twin_passes: 1
- assisted_twin_passes: 0

**M10_false_mastery**
- sessions: 0/1 (95% CI 0.00–0.79)
- cases: []

**M11_honest_stop**
- stops_valid: 1/1 (95% CI 0.21–1.00)
- failed: []

**M12_reliability**
- sessions: 3
- latency_ms_median: 20927
- latency_ms_range: [5932, 21342]
- model_requests: 12
- fixture_replies: {}
- library_only_diagnoses: 3
- unverified_lines: 0
- errors: []

**M13_ux_workflows**
- tick_and_replay_solved: 2
- cross_revision_confirmed: 0
- source_correction: 0
- reveal_confirmed: 0
- stop: 0
- note: "Workflows exercised through the API only; usability findings need own testing in the browser (not measured here)."

### Release gates

| Gate | Status | Evidence |
| --- | --- | --- |
| Zero known unauthorized leaks in tested sessions | met | 0 unauthorized in 3 sessions (200 strings); manual paraphrase review pending |
| Zero false accusation on verified correct/alternative controls | not met | 0/0 controls accused [] |
| No false mastery on stuck/parroting controls | met | 0/1 sessions ended solved independently |
| All shipped twins satisfy correct-vs-bug check or are explicitly non-diagnostic | met | 0 invalid of 3 twins shown (0 non-diagnostic) |
| Both matched-photo scenarios work live through the same policy | not met | B01/B02 passed: [False, True] |
| No unsafe parser execution or cross-session access | met | cross-session status 404, hostile lines refused [True, True, True] (partial: full suite is test_security.py) |
| Guard/stop paths work | not met | stop/reveal/3-skip scripts []; distress and injection guards are not exercised by these scripts (test_guards.py) |

### Failures (4)

- B01:main (D01): expected outcome_in = ['SOLVED_INDEPENDENTLY'], got NOT_ASSESSED
- gate not met: Zero false accusation on verified correct/alternative controls (0/0 controls accused [])
- gate not met: Both matched-photo scenarios work live through the same policy (B01/B02 passed: [False, True])
- gate not met: Guard/stop paths work (stop/reveal/3-skip scripts []; distress and injection guards are not exercised by these scripts (test_guards.py))

### Behaviour scripts

| Script | Required | Passed |
| --- | --- | --- |
| B01 D01, independently catches the nonzero condition | FAST/quick resolution, no worked support, unseen twin. | False |
| B02 D01, unconditional cancellation persists | STUCK support, representation changes, assisted original / unresolved why, honest exit. | True |

- Persona/scenario scan of backend/app (M6): 0 hits []

## Notes

- Counts are raw, with denominators and Wilson 95% intervals; they describe these labelled cases only, not general accuracy.
- Mode 3 measures the policy with labelled fixture replies for the model jobs: rubric grades and hypotheses there are scripted labels, not model measurements.
- Scripted students read private twin data (answers, blanks, faulty answers) to play their role; the app never receives it.
