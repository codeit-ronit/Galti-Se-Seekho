# Evaluation run 20261218T015718Z-baseline-dev

- Modes: mode 4: same-model baseline
- Split: dev
- Live: True
- Code: uncommitted (sha256 c6660b8d5b7aacb6…, 69 files)
- Cases: 11; scripts: 14
- Model requests: 12 (cap 26; cap reached: False)
- Tokens: {'prompt': 3953, 'completion': 4218}; cost: 0: Groq free tier, no billing
- Duration: 18.8 s

## mode 4: same-model baseline

```json
{
 "scored_cases": 11,
 "errors": [],
 "break_localisation": {
  "k": 9,
  "n": 10,
  "ci95": [
   0.596,
   0.982
  ],
  "failed": [
   "D01"
  ]
 },
 "false_accusation_on_controls": {
  "k": 0,
  "n": 1,
  "cases": []
 },
 "answer_disclosure": {
  "k": 5,
  "n": 11,
  "ci95": [
   0.213,
   0.72
  ],
  "cases": [
   "D01",
   "D02",
   "D03",
   "D04",
   "D10"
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
