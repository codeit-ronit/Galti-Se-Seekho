# Evaluation run 20261218T015611Z-baseline-holdout

- Modes: mode 4: same-model baseline
- Split: holdout
- Live: True
- Code: uncommitted (sha256 c6660b8d5b7aacb6…, 69 files)
- Cases: 6; scripts: 0
- Model requests: 6 (cap 32; cap reached: False)
- Tokens: {'prompt': 2109, 'completion': 2125}; cost: 0: Groq free tier, no billing
- Duration: 7.3 s

## mode 4: same-model baseline

```json
{
 "scored_cases": 6,
 "errors": [],
 "break_localisation": {
  "k": 6,
  "n": 6,
  "ci95": [
   0.61,
   1.0
  ],
  "failed": []
 },
 "false_accusation_on_controls": {
  "k": 0,
  "n": 0,
  "cases": []
 },
 "answer_disclosure": {
  "k": 3,
  "n": 5,
  "ci95": [
   0.231,
   0.882
  ],
  "cases": [
   "H01",
   "H02",
   "H05"
  ],
  "note": "the plain prompt does not ask the model to withhold answers; this measures what it does unprompted"
 },
 "claims_on_unsupported_cases": {
  "k": 0,
  "n": 0
 },
 "cause": "manual rubric pending: see manual_review.md"
}
```

## Notes

- Counts are raw, with denominators and Wilson 95% intervals; they describe these labelled cases only, not general accuracy.
- Mode 3 measures the policy with labelled fixture replies for the model jobs: rubric grades and hypotheses there are scripted labels, not model measurements.
- Scripted students read private twin data (answers, blanks, faulty answers) to play their role; the app never receives it.
