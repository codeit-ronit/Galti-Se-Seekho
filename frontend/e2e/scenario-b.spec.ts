/**
 * Browser smoke test, demo scenario B (IMPLEMENTATION.md 12.2; the replies of eval/scripts/B02.yaml): the same start
 * as scenario A, then a different path because the replies differ: a counterexample and a drawn representation, a
 * retry that repeats the rule, a worked and a faded twin, a repaired original, an unresolved explanation, an honest
 * stop and the summary card. Desktop and phone sizes.
 * Part of: UI tests (eval). Talks to the app through the browser only; model replies are the labelled fixtures (the
 * backend's test-only switch). No persona flag exists: only the replies differ from scenario A. Also checks that no
 * API reply carried a reference answer key.
 */
import { expect, test } from '@playwright/test'
import { ApiLog, expectCardSections, openMove, play, startFromPhoto, t, tickCards, turnMarker, type Script } from './helpers'

/** B02: the unconditional cancellation persists. */
const SCENARIO_B: Script = {
  confidence: null,
  probes: ['no_value', 'still_true'],
  choices: {
    RUN_YOUR_RULE: ['still_true'], // on 0 × 5 = 0 × 7, cancelling gives 5 = 7, and they call it true
    REPRESENT: ['both_zero', 'only_2'], // zero boxes: both totals are 0 (right)
    STEP_DOWN: ['m_minus_3', 'only_2'],
  },
  replays: [
    ['x² − 6x = 0', 'x = 6'], // retries from the last safe step and still loses the zero root
    ['x(x − 6) = 0', 'x = 0 or x = 6'], // after the worked and faded twins
  ],
  explanations: ['Pata nahi, x cancel ho jaata hai na?'],
  twin: 'repeat_bug',
}

test('Scenario B: stays confused, gets a counterexample, a picture and examples, and stops honestly', async ({ page }) => {
  const log = new ApiLog(page)
  const start = await startFromPhoto(page)
  await expect(page.getByRole('heading', { name: t('verdict.notYet'), exact: true })).toBeVisible()

  const ticked = await tickCards(page, start)
  expect(ticked.turning_point).not.toBeNull()
  await expect(turnMarker(page).first()).toBeVisible()
  expect(openMove(ticked).type).toBe('CONFIDENCE')

  const { trace, view, card } = await play(page, ticked, SCENARIO_B)

  // A different path from scenario A on the same page: counterexample, representation, worked and faded twins.
  expect(trace).toEqual(expect.arrayContaining(['PROBE', 'RUN_YOUR_RULE', 'REPRESENT', 'REPLAY', 'WORKED_TWIN', 'FADED_TWIN', 'EXPLAIN_WHY']))
  expect(trace.indexOf('RUN_YOUR_RULE')).toBeLessThan(trace.indexOf('WORKED_TWIN'))
  // The honest stop: the stop's own words, then the card; never independent mastery.
  expect(view.phase).toBe('HONEST_STOP')
  await expect(page.getByText(openMove(view).text, { exact: true })).toBeVisible()
  expect(card.outcome).not.toBe('SOLVED_INDEPENDENTLY')
  expect(['SOLVED_WITH_HELP', 'UNRESOLVED']).toContain(card.outcome)
  expect(card.summary.open_issues.length).toBeGreaterThan(0)
  expect(card.revealed_answer).toBeNull()

  await expectCardSections(page, card, [
    'card.slipped',
    'card.stayedValid',
    'card.fixed',
    'card.ownWords',
    'card.help',
    'card.transfer',
    'card.open',
  ])
  await expect(page.getByRole('heading', { name: t('card.answer'), exact: true })).toHaveCount(0)
  await log.expectNoReferenceKey()
})
