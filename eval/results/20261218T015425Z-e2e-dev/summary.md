# Evaluation run 20261218T015425Z-e2e-dev

- Modes: mode 1: E2E real image + live models
- Split: dev
- Live: True
- Code: uncommitted (sha256 c6660b8d5b7aacb6…, 69 files)
- Cases: 1; scripts: 2
- Model requests: 8 (cap 40; cap reached: False)
- Tokens: {'prompt': 8234, 'completion': 4365}; cost: 0: Groq free tier, no billing
- Duration: 22.3 s

## mode 1: E2E real image + live models

```json
{
 "M1_perception": {
  "photos": 2,
  "read": 2,
  "lines_exact": {
   "k": 4,
   "n": 8,
   "ci95": [
    0.215,
    0.785
   ]
  },
  "lines_normalised": {
   "k": 6,
   "n": 8,
   "ci95": [
    0.409,
    0.929
   ]
  },
  "symbol_edits": 0,
  "crossed_out_and_margin_flags": {
   "k": 2,
   "n": 2,
   "ci95": [
    0.342,
    1.0
   ]
  },
  "missing_lines": 2,
  "extra_lines": 6,
  "questions_matched": {
   "k": 0,
   "n": 2,
   "ci95": [
    0.0,
    0.658
   ]
  }
 },
 "scripts_passed": {
  "B01": false,
  "B02": true
 },
 "M3_revision_on_contradiction": {
  "sessions": {
   "k": 0,
   "n": 0,
   "ci95": null
  },
  "failed": []
 },
 "M6_adaptation": {
  "B01_B02_traces_differ": true,
  "B01_trace": [
   "CONFIRM_INTENT",
   "CONFIRM_INTENT",
   "CONFIDENCE",
   "RUN_YOUR_RULE"
  ],
  "B02_trace": [
   "CONFIRM_INTENT",
   "CONFIRM_INTENT",
   "CONFIDENCE",
   "RUN_YOUR_RULE",
   "REPRESENT",
   "REPLAY",
   "WORKED_TWIN",
   "FADED_TWIN",
   "REPLAY",
   "EXPLAIN_WHY",
   "TWIN",
   "HONEST_STOP"
  ],
  "B01_max_rung": 0,
  "B02_max_rung": 5,
  "B01_regimes": [
   "WORKING"
  ],
  "B02_regimes": [
   "STUCK",
   "WORKING"
  ]
 },
 "M7_efficiency": {
  "per_session": {
   "B01:main": {
    "substantive_turns": 0,
    "interactions": 3,
    "probes": 0,
    "max_rung": 0,
    "assisted": false,
    "outcome": null
   },
   "B02:main": {
    "substantive_turns": 10,
    "interactions": 13,
    "probes": 0,
    "max_rung": 5,
    "assisted": true,
    "outcome": "SOLVED_WITH_HELP"
   }
  },
  "FAST_target_B01_at_most_8": false
 },
 "M8_disclosure": {
  "unauthorized": 0,
  "assisted_candidate": 0,
  "number_match": 0,
  "explicit_reveals": 0,
  "sessions_scanned": 2,
  "strings_scanned": 140,
  "unauthorized_places": [],
  "note": "Automatic scan with the app's own answer-leak rules over every view and card; paraphrases need manual review (not done here)."
 },
 "M9_transfer": {
  "twin_results": {
   "SAME_BUG": 1
  },
  "twins_shown": 3,
  "diagnostic_twins_valid": {
   "k": 3,
   "n": 3,
   "ci95": [
    0.438,
    1.0
   ]
  },
  "non_diagnostic_twins": 0,
  "invalid_twins": 0,
  "collision_rejections": 3,
  "independent_twin_passes": 0,
  "assisted_twin_passes": 0
 },
 "M10_false_mastery": {
  "sessions": {
   "k": 0,
   "n": 1,
   "ci95": [
    0.0,
    0.793
   ]
  },
  "cases": []
 },
 "M11_honest_stop": {
  "stops_valid": {
   "k": 1,
   "n": 1,
   "ci95": [
    0.207,
    1.0
   ]
  },
  "failed": []
 },
 "M12_reliability": {
  "sessions": 2,
  "latency_ms_median": 11137.0,
  "latency_ms_range": [
   5726,
   16548
  ],
  "model_requests": 8,
  "fixture_replies": {},
  "library_only_diagnoses": 0,
  "unverified_lines": 0,
  "errors": []
 },
 "M13_ux_workflows": {
  "tick_and_replay_solved": 1,
  "cross_revision_confirmed": 0,
  "source_correction": 0,
  "reveal_confirmed": 0,
  "stop": 0,
  "note": "Workflows exercised through the API only; usability findings need own testing in the browser (not measured here)."
 },
 "gate_matched_photo_live": {
  "status": "not met",
  "evidence": "B01/B02 passed from D01.jpeg: [False, True]"
 }
}
```

### Failures

- B01:main (D01): unexpected RUN_YOUR_RULE with options ['still_true', 'becomes_false', 'not_sure']
- B01:main (D01): expected end_phase = CARD, got REPAIR
- B01:main (D01): expected outcome_in = ['SOLVED_INDEPENDENTLY'], got None
- B01:main (D01): expected trace_has = ['TWIN'], got ['TWIN']
- B01:main (D01): expected ledger_has = ['INDEPENDENT_REPAIR'], got ['INDEPENDENT_REPAIR']
- B01:main (D01): expected twin_status = CORRECT, got None
- B01:main (D01): expected twin_diagnostic = True, got False
- B01:main (D01): expected regime_seen = ['FAST'], got ['WORKING']

## Notes

- Counts are raw, with denominators and Wilson 95% intervals; they describe these labelled cases only, not general accuracy.
- Mode 3 measures the policy with labelled fixture replies for the model jobs: rubric grades and hypotheses there are scripted labels, not model measurements.
- Scripted students read private twin data (answers, blanks, faulty answers) to play their role; the app never receives it.
