/**
 * Browser smoke test, cross revision (IMPLEMENTATION.md 12.3; the reply of eval/scripts/B05.yaml on the D22 page):
 * "Not quite" on a valid completing-the-square step, the student's own words as the new interpretation, confirmed.
 * That card updates to the new wording; every other card, the verdict and the maths stay exactly as they were.
 * The "Revised" label is not checked: the desktop's inline confirm panel has none, and it is gone once confirmed.
 * Desktop and phone sizes.
 * Part of: UI tests (eval). Talks to the app through the browser only; the backend's test-only switch labels the
 * rewording model call unavailable, so the app echoes the student's words for confirmation (decision D22).
 */
import { expect, test } from '@playwright/test'
import { isDesktop, send, startTyped, stepCards, t } from './helpers'

const QUESTION = 'Solve x² + 6x − 7 = 0.'
const LINES = ['x² + 6x − 7 = 0', 'x² + 6x + 9 = 16', '(x + 3)² = 16', 'x + 3 = ±4', 'x = 1 or x = −7']
const OWN_WORDS = 'I added 9 to both sides to make a perfect square.'

test('Not quite: a new interpretation updates that card and nothing else', async ({ page }) => {
  const before = await startTyped(page, QUESTION, LINES)
  expect(before.verdict).toBe('checks_out')
  await expect(page.getByRole('heading', { name: t('verdict.checksOut'), exact: true })).toBeVisible()

  // The first card that asks, pinned by its position so the locator does not move once its buttons change.
  const cards = stepCards(page)
  const index = await cards.evaluateAll(
    (elements, label) => elements.findIndex((card) => Array.from(card.querySelectorAll('button')).some((button) => button.textContent?.trim() === label)),
    t('reply.notQuite'),
  )
  expect(index).toBeGreaterThanOrEqual(0)
  const card = cards.nth(index)
  const target = (before.graph?.nodes ?? []).find((node) => node.ask !== null)
  if (target === undefined) throw new Error('no card asks')
  const othersBefore = await cards.evaluateAll((elements, skip) => elements.filter((_, at) => at !== skip).map((el) => (el as HTMLElement).innerText), index)

  await card.getByRole('button', { name: t('reply.notQuite'), exact: true }).click()
  // Desktop: the question opens inside the card; phones: in a bottom sheet.
  const panel = isDesktop(page) ? card : page.getByRole('dialog')
  await panel.getByRole('textbox', { name: t('sheet.prompt') }).fill(OWN_WORDS)
  const proposed = await send(page, () => panel.getByRole('button', { name: t('common.send'), exact: true }).click())
  const asking = proposed.graph?.nodes.find((node) => node.id === target.id)
  expect(asking?.intent?.proposal).toBe(OWN_WORDS)
  expect(asking?.ask?.type).toBe('CONFIRM_REVISION')
  await expect(panel.getByText(OWN_WORDS)).toBeVisible()

  const after = await send(page, () => panel.getByRole('button', { name: t('reply.confirm') }).click())

  // That card: the student's words, confirmed; its lines and maths status unchanged.
  const revised = after.graph?.nodes.find((node) => node.id === target.id)
  expect(revised?.intent?.text).toBe(OWN_WORDS)
  expect(revised?.intent?.status).toBe('confirmed')
  expect(revised?.lines).toEqual(target.lines)
  expect(revised?.status).toEqual(target.status)
  await expect(card.getByText(OWN_WORDS)).toBeVisible()

  // Nothing else changed: the other cards (in the server's view and on screen), the verdict, and no break appeared.
  const others = (view: typeof before) => (view.graph?.nodes ?? []).filter((node) => node.id !== target.id)
  expect(others(after)).toEqual(others(before))
  expect(after.verdict).toBe(before.verdict)
  expect(after.turning_point ?? null).toBeNull()
  await expect(page.getByRole('heading', { name: t('verdict.checksOut'), exact: true })).toBeVisible()
  const othersAfter = await cards.evaluateAll((elements, skip) => elements.filter((_, at) => at !== skip).map((el) => (el as HTMLElement).innerText), index)
  expect(othersAfter).toEqual(othersBefore)
})
