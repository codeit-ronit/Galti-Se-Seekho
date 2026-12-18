/**
 * Browser smoke tests, the ways out (IMPLEMENTATION.md 11.2 and 15.3 B08, B10, B14): "Stop here" ends the session with
 * a card at once; "Skip" sets a question aside and the next one comes; "Show the full answer" first asks for a separate
 * confirmation, "No, keep trying" goes back to the same question, and only "Yes, show it" shows the answer on the card.
 * Desktop and phone sizes.
 * Part of: UI tests (eval). Talks to the app through the browser only; model replies are the labelled fixtures (the
 * backend's test-only switch). The confirmation's wording is the server's, read from its reply.
 */
import { expect, test } from '@playwright/test'
import { awaitCard, openMove, optionLabel, otherAction, send, startFromPhoto, t, tickCards } from './helpers'

test('Stop here ends the session with a card, with nothing assessed that was not attempted', async ({ page }) => {
  const start = await startFromPhoto(page)
  const card = awaitCard(page)
  const stopped = await send(page, () => page.getByRole('button', { name: t('action.stop'), exact: true }).click())
  expect(stopped.phase).toBe('HONEST_STOP')
  const loaded = await card
  if (loaded === null) throw new Error('the card did not load')

  await expect(page.getByRole('heading', { name: loaded.outcome_label, exact: true })).toBeVisible()
  await expect(page.getByRole('list', { name: t('map.steps') })).toHaveCount(0)
  expect(loaded.outcome).not.toBe('SOLVED_INDEPENDENTLY')
  expect(loaded.revealed_answer).toBeNull()
  await expect(page.getByRole('heading', { name: t('card.answer'), exact: true })).toHaveCount(0)
  expect(start.verdict).toBe('not_yet')
})

test('Skip moves on; Show the full answer needs its own confirmation before anything is shown', async ({ page }) => {
  const ticked = await tickCards(page, await startFromPhoto(page))
  expect(openMove(ticked).type).toBe('CONFIDENCE')
  // Skipping the confidence tap is allowed and earns or costs nothing.
  const first = await send(page, () => page.getByRole('button', { name: t('action.skip'), exact: true }).click())
  expect(openMove(first).type).toBe('PROBE')
  await expect(page.getByText(openMove(first).text, { exact: true })).toBeVisible()

  // Skip: the probe is set aside and the next question opens.
  const second = await send(page, () => otherAction(page, 'action.skip').click())
  const question = openMove(second)
  expect(question.id).not.toBe(openMove(first).id)
  expect(question.actions).toContain('reveal')
  await expect(page.getByText(question.text, { exact: true })).toBeVisible()

  // Show the full answer: a separate confirmation first, and no answer anywhere yet.
  const asked = await send(page, () => otherAction(page, 'action.reveal').click())
  const confirm = openMove(asked)
  expect(confirm.type).toBe('OFFER_CHOICE')
  expect(confirm.options.map((option) => option.id).sort()).toEqual(['keep_trying', 'show_solution'])
  expect(asked.phase).not.toBe('HONEST_STOP')
  await expect(page.getByText(confirm.text, { exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: t('card.answer'), exact: true })).toHaveCount(0)

  // "No, keep trying" goes back to the same question.
  const back = await send(page, () => page.getByRole('button', { name: optionLabel(confirm, 'keep_trying'), exact: true }).click())
  expect(openMove(back).type).toBe(question.type)
  await expect(page.getByText(question.text, { exact: true })).toBeVisible()

  // Asked again and confirmed: the session ends and the card shows the full answer.
  const again = await send(page, () => otherAction(page, 'action.reveal').click())
  const card = awaitCard(page)
  const revealed = await send(page, () => page.getByRole('button', { name: optionLabel(openMove(again), 'show_solution'), exact: true }).click())
  expect(['HONEST_STOP', 'CARD']).toContain(revealed.phase)
  const loaded = await card
  if (loaded === null) throw new Error('the card did not load')
  expect(loaded.revealed_answer).toBeTruthy()
  await expect(page.getByRole('heading', { name: loaded.outcome_label, exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: t('card.answer'), exact: true })).toBeVisible()
})
