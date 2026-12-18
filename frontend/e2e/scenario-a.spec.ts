/**
 * Browser smoke test, demo scenario A (IMPLEMENTATION.md 12.1; the replies of eval/scripts/B01.yaml): the student
 * ticks the cards, the turning point is marked, a confidence tap, the probe, a replay whose lines and block turn green,
 * an explanation, the unseen twin, and the summary card with its sections. Desktop and phone sizes.
 * Part of: UI tests (eval). Talks to the app through the browser only; model replies are the labelled fixtures (the
 * backend's test-only switch). Also checks that no API reply carried a reference answer key.
 */
import { expect, test } from '@playwright/test'
import { ApiLog, openMove, play, startFromPhoto, t, tickCards, turnMarker, type Script, expectCardSections } from './helpers'

/** B01: independently catches the nonzero condition. The confidence tap (4) does not change the policy; B01 skips it. */
const SCENARIO_A: Script = {
  confidence: 4,
  probes: ['has_value'],
  choices: {},
  replays: [['x(x − 6) = 0', 'x = 0 or x = 6']],
  explanations: ["Dividing assumes x isn't zero. Factoring keeps that case."],
  twin: 'solve',
}

test('Scenario A: catches the zero case quickly, repairs it, explains it and solves a new problem', async ({ page }) => {
  const log = new ApiLog(page)
  const start = await startFromPhoto(page)
  await expect(page.getByRole('heading', { name: t('verdict.notYet'), exact: true })).toBeVisible()

  // Ticking the cards: the turning-point marker appears once the broken step is ticked, not before.
  const ticked = await tickCards(page, start)
  expect(ticked.turning_point).not.toBeNull()
  await expect(turnMarker(page).first()).toBeVisible()
  expect(openMove(ticked).type).toBe('CONFIDENCE')

  const { trace, view, card } = await play(page, ticked, SCENARIO_A)

  // The quick path: probe, replay, explanation, twin; no worked or faded support.
  expect(trace).toEqual(expect.arrayContaining(['CONFIDENCE', 'PROBE', 'REPLAY', 'EXPLAIN_WHY', 'TWIN']))
  expect(trace).not.toContain('WORKED_TWIN')
  expect(trace).not.toContain('FADED_TWIN')
  expect(view.phase).toBe('CARD')
  expect(view.replay_solved).toBe(true)
  expect(card.outcome).toBe('SOLVED_INDEPENDENTLY')
  expect(card.revealed_answer).toBeNull()

  await expectCardSections(page, card, ['card.slipped', 'card.stayedValid', 'card.fixed', 'card.ownWords', 'card.help', 'card.transfer'])
  await expect(page.getByRole('heading', { name: t('card.answer'), exact: true })).toHaveCount(0)
  await log.expectNoReferenceKey()
})
