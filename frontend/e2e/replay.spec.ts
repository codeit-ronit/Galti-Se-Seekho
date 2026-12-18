/**
 * Browser smoke test, a replay line that makes a new error (UI redesign B): it is shown coral with "Oops, so close!
 * This line slipped." in the same replay block, with the server's explanation and one hint under it, and the field for
 * the next line stays open. Desktop and phone sizes.
 * Part of: UI tests (eval). Talks to the app through the browser only; model replies are the labelled fixtures (the
 * backend's test-only switch). The explanation and hint are the server's wording, read from its reply.
 */
import { expect, test } from '@playwright/test'
import {
  addReplayLine,
  choose,
  expectTone,
  openMove,
  replayField,
  replayLines,
  send,
  startFromPhoto,
  t,
  tickCards,
} from './helpers'

test('A new error in the replay is shown coral with its explanation and hint, and the field stays open', async ({ page }) => {
  const ticked = await tickCards(page, await startFromPhoto(page))
  const probe = await send(page, () => page.getByRole('button', { name: t('confidence.level', { n: 4 }), exact: true }).click())
  const replay = await choose(page, openMove(probe), ['has_value'])
  expect(ticked.turning_point).not.toBeNull()
  expect(openMove(replay).type).toBe('REPLAY')

  // Moving 6x across without changing its sign: a new mistake, not the one already found.
  const wrongLine = 'x² + 6x = 0'
  const view = await addReplayLine(page, wrongLine)

  const wrong = view.wrong_line
  if (wrong == null) throw new Error('the server did not mark the new line as wrong')
  expect(wrong.text).toBe(wrongLine)
  expect(wrong.note).not.toBe('')
  expect(wrong.hint).toBeTruthy()
  // The replay is still the open move (reopened by the server): the student can write the next line straight away.
  expect(openMove(view).type).toBe('REPLAY')

  // One block: the coral line with its tagline (in place of a status label), explanation and "Hint: …", then the
  // field for the next line.
  const block = page.getByRole('region', { name: t('replay.title') }).filter({ visible: true }).first()
  const coral = replayLines(page).getByRole('listitem').filter({ hasText: t('replay.slipped') })
  await expect(coral).toHaveCount(1)
  await expectTone(coral, 'wrong', 'within')
  await expect(block.getByText(t('replay.slipped'), { exact: true })).toBeVisible()
  await expect(block.getByText(wrong.note, { exact: true })).toBeVisible()
  await expect(block.getByText(`${t('replay.hint')}: ${wrong.hint}`, { exact: true })).toBeVisible()
  await expect(block.getByLabel(t('replay.next'), { exact: true })).toBeEditable()
  await expect(replayField(page)).toBeVisible()
  // Nothing turned green: no line holds yet and the replay is not fixed.
  await expect(page.getByText(t('replay.fixed'), { exact: true })).toHaveCount(0)
})
