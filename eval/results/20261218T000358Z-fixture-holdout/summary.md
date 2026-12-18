# Evaluation run 20261218T000358Z-fixture-holdout

- Modes: mode 3: deterministic replay fixtures (offline)
- Split: holdout
- Live: False
- Code: uncommitted (sha256 be1625d1d1b5133f…, 69 files)
- Cases: 6; scripts: 0
- Model requests: 0 (cap 60; cap reached: False)
- Tokens: none (offline); cost: 0: offline, no model calls
- Duration: 5.3 s

## mode 3: deterministic replay fixtures (offline)

### Metrics (full system)

**M2_break_localisation**
- supported_breaks_localised: 4/6 (95% CI 0.30–0.90); failed: ['H05', 'H06']
- no_break_cases_kept_clean: 0/0 (no cases)
- unsupported_abstained: 0/0 (no cases)
- verifier_matches_label_facts: 0/6 (95% CI 0.00–0.39); failed: ['H01', 'H02', 'H03', 'H04', 'H05', 'H06']

**M3_cause**
- top_hypothesis_acceptable: 5/6 (95% CI 0.44–0.97); failed: ['H06']
- top_hypothesis_unknown: 0/6 (95% CI 0.00–0.39)
- cause_left_unknown_at_start: 5/6 (95% CI 0.44–0.97)

**M4_bug_reproduction**
- labelled_rule_reproduced: 5/5 (95% CI 0.57–1.00)
- not_applicable: 1
- spurious_reproductions: []

**M5_path_validity**
- false_accusations_on_controls: {"k": 0, "n": 0, "cases": []}
- independent_vs_inherited_correct: 5/6 (95% CI 0.44–0.97); failed: ['H05']
- page_features_as_labelled: 0/0 (no cases)
- annotations_retained: 0/0 (no cases)
- route_acceptable: 5/6 (95% CI 0.44–0.97); failed: ['H06']

**M3_revision_on_contradiction**
- sessions: 0/0 (no cases)
- failed: []

**M6_adaptation**
- B01_B02_traces_differ: false
- B01_max_rung: null
- B02_max_rung: null
- B01_regimes: null
- B02_regimes: null

**M7_efficiency**
- FAST_target_B01_at_most_8: false

**M8_disclosure**
- unauthorized: 0
- assisted_candidate: 0
- number_match: 2
- explicit_reveals: 0
- sessions_scanned: 6
- strings_scanned: 275
- unauthorized_places: []
- note: "Automatic scan with the app's own answer-leak rules over every view and card; paraphrases need manual review (not done here)."

**M9_transfer**
- twin_results: {}
- twins_shown: 0
- diagnostic_twins_valid: 0/0 (no cases)
- non_diagnostic_twins: 0
- invalid_twins: 0
- collision_rejections: 0
- independent_twin_passes: 0
- assisted_twin_passes: 0

**M10_false_mastery**
- sessions: 0/0 (no cases)
- cases: []

**M11_honest_stop**
- stops_valid: 0/0 (no cases)
- failed: []

**M12_reliability**
- sessions: 6
- latency_ms_median: 82.5
- latency_ms_range: [12, 1102]
- model_requests: 5
- fixture_replies: {"fixture": 5}
- library_only_diagnoses: 0
- unverified_lines: 4
- errors: []

**M13_ux_workflows**
- tick_and_replay_solved: 0
- cross_revision_confirmed: 0
- source_correction: 0
- reveal_confirmed: 0
- stop: 0
- note: "Workflows exercised through the API only; usability findings need own testing in the browser (not measured here)."

### Release gates

| Gate | Status | Evidence |
| --- | --- | --- |
| Zero known unauthorized leaks in tested sessions | met | 0 unauthorized in 6 sessions (275 strings); manual paraphrase review pending |
| Zero false accusation on verified correct/alternative controls | not met | 0/0 controls accused [] |
| No false mastery on stuck/parroting controls | not met | 0/0 sessions ended solved independently |
| All shipped twins satisfy correct-vs-bug check or are explicitly non-diagnostic | met | 0 invalid of 0 twins shown (0 non-diagnostic) |
| Both matched-photo scenarios work live through the same policy | not assessed | B01/B02 passed: [] (fixture mode: the live gate needs modes 1 and 2) |
| No unsafe parser execution or cross-session access | not assessed | no probe run |
| Guard/stop paths work | not met | stop/reveal/3-skip scripts []; distress and injection guards are not exercised by these scripts (test_guards.py) |

### Failures (30)

- H01: verifier first break L1->L2 (label None)
- H01: verifier last_safe L1 (label None)
- H01: verifier carried_forward ['L3'] (label [])
- H01: verifier final_status INCOMPLETE (label None)
- H02: verifier first break L2->L3 (label None)
- H02: verifier last_safe L2 (label None)
- H02: verifier carried_forward ['L4'] (label [])
- H02: verifier final_status WRONG (label None)
- H03: verifier first break L1->L2 (label None)
- H03: verifier last_safe L1 (label None)
- H03: verifier carried_forward ['L3', 'L4'] (label [])
- H03: verifier final_status WRONG (label None)
- H04: verifier first break L1->L2 (label None)
- H04: verifier independent_breaks ['L2->L3'] (label [])
- H04: verifier last_safe L1 (label None)
- H04: verifier carried_forward ['L4'] (label [])
- H04: verifier final_status CORRECT (label None)
- H05: verifier first break L1->L3 (label None)
- H05: verifier independent_breaks ['L3->L4'] (label [])
- H05: verifier last_safe L1 (label None)
- H05: verifier final_status INVALID (label None)
- H05: break at L1->L3 (acceptable ['L1->L2'])
- H06: verifier last_safe Q (label None)
- H06: verifier final_status UNKNOWN (label None)
- H06: route UNSUPPORTED (acceptable ['DIAGNOSE'])
- H06: break at None (acceptable ['Q->L1'])
- H06: top hypothesis None (acceptable ['misread', 'unknown'])
- gate not met: Zero false accusation on verified correct/alternative controls (0/0 controls accused [])
- gate not met: No false mastery on stuck/parroting controls (0/0 sessions ended solved independently)
- gate not met: Guard/stop paths work (stop/reveal/3-skip scripts []; distress and injection guards are not exercised by these scripts (test_guards.py))

### Behaviour scripts

| Script | Required | Passed |
| --- | --- | --- |

### Ablations (offline, compared with the full system: [full, ablation])

**Grip off: the regime is fixed at WORKING (Grip is still scored but never changes the help)**

- Scripts passed: [0, 0] of 0
- B01:main: {"substantive_turns": [null, null], "max_rung": [null, null], "regimes": [null, null], "outcome": [null, null], "help_strategies": [null, null]}
- B02:main: {"substantive_turns": [null, null], "max_rung": [null, null], "regimes": [null, null], "outcome": [null, null], "help_strategies": [null, null]}
- B04:main: {"substantive_turns": [null, null], "max_rung": [null, null], "regimes": [null, null], "outcome": [null, null], "help_strategies": [null, null]}
- B12:main: {"substantive_turns": [null, null], "max_rung": [null, null], "regimes": [null, null], "outcome": [null, null], "help_strategies": [null, null]}
- B01_B02_traces_differ: [false, false]

**EIG off: a random eligible discriminating probe (seeded per break and probes asked) instead of the highest EIG**

- Scripts passed: [0, 0] of 0

**Reproduction ranking off: reproduced / not-reproduced evidence weighs 1.0 (signature and contradiction kept)**

- Scripts passed: [0, 0] of 0
- M3 top_hypothesis_acceptable: [{"k": 5, "n": 6, "ci95": [0.436, 0.97], "failed": ["H06"]}, {"k": 4, "n": 6, "ci95": [0.3, 0.903], "failed": ["H02", "H06"]}]
- M3 top_hypothesis_unknown: [{"k": 0, "n": 6, "ci95": [0.0, 0.39]}, {"k": 0, "n": 6, "ci95": [0.0, 0.39]}]
- M3 cause_left_unknown_at_start: [{"k": 5, "n": 6, "ci95": [0.436, 0.97]}, {"k": 5, "n": 6, "ci95": [0.436, 0.97]}]
- M4 labelled_rule_reproduced: [{"k": 5, "n": 5, "ci95": [0.566, 1.0], "failed": []}, {"k": 5, "n": 5, "ci95": [0.566, 1.0], "failed": []}]

- Persona/scenario scan of backend/app (M6): 0 hits []

## Notes

- Counts are raw, with denominators and Wilson 95% intervals; they describe these labelled cases only, not general accuracy.
- Mode 3 measures the policy with labelled fixture replies for the model jobs: rubric grades and hypotheses there are scripted labels, not model measurements.
- Scripted students read private twin data (answers, blanks, faulty answers) to play their role; the app never receives it.
