/**
 * Browser smoke tests, the start of every session: Upload (typed work) and Confirm (a photo's transcription), each
 * ending on the Thinking Map with its verdict headline. Desktop and phone sizes (playwright.config.ts projects).
 * Part of: UI tests (eval). Talks to the app through the browser; the backend answers the photo reading with the
 * labelled D01 page from eval/fixtures (test-only switch), so nothing reaches the model provider.
 */
import { expect, test } from '@playwright/test'
import { chooseSegment, DEMO_PHOTO, openInEnglish, startTyped, t } from './helpers'

test('Upload: the typed D01 question and working open the map with its verdict headline', async ({ page }) => {
  await openInEnglish(page)
  // Nothing to check yet: the main button waits for work.
  await chooseSegment(page, t('upload.modeTyped'))
  await expect(page.getByRole('button', { name: t('confirm.check') })).toBeDisabled()
  await expect(page.getByText(t('upload.needInput'), { exact: true })).toBeVisible()

  const view = await startTyped(page, 'Solve x² = 6x.', ['x² = 6x', 'x = 6'])

  expect(view.verdict).toBe('not_yet')
  await expect(page.getByRole('heading', { name: t('verdict.notYet'), exact: true })).toBeVisible()
  await expect(page.getByText(t('verdict.notYetLine'), { exact: true })).toBeVisible()
  await expect(page.getByRole('list', { name: t('map.steps') })).toBeVisible()
  // Cards ask before anything is marked: no turning point yet.
  await expect(page.getByRole('button', { name: t('reply.confirm') }).first()).toBeVisible()
  await expect(page.getByText(t('map.wentWrong'), { exact: true })).toHaveCount(0)
})

test('Confirm: the photo is read, shown for checking, and Check my working opens the map', async ({ page }) => {
  await openInEnglish(page)
  await page.getByLabel(t('upload.choosePhotos')).setInputFiles(DEMO_PHOTO)
  await expect(page.getByRole('img', { name: t('upload.photoAlt', { n: 1 }), exact: true })).toBeVisible()
  await page.getByRole('button', { name: t('confirm.check') }).click()

  // The transcription, before anything is checked: question, working (crossed-out line kept) and the margin note.
  await expect(page.getByRole('heading', { level: 1, name: t('confirm.title') })).toBeVisible()
  await expect(page.getByText(t('confirm.subtitle'), { exact: true })).toBeVisible()
  const read = page.getByRole('region', { name: t('confirm.readRegion') })
  await expect(read.getByRole('heading', { name: t('common.question'), exact: true })).toBeVisible()
  await expect(read.getByRole('heading', { name: t('confirm.working'), exact: true })).toBeVisible()
  await expect(read.getByRole('heading', { name: t('confirm.rough'), exact: true })).toBeVisible()
  await expect(read.getByText(t('kind.crossed_out'), { exact: true })).toBeVisible()
  await expect(page.getByRole('region', { name: t('confirm.photoRegion') })).toBeVisible()
  // No verdict on this screen.
  await expect(page.getByRole('heading', { name: t('verdict.notYet') })).toHaveCount(0)

  const confirmed = page.waitForResponse((response) => /\/api\/sessions\/[^/]+\/confirm$/.test(new URL(response.url()).pathname))
  await page.getByRole('button', { name: t('confirm.check') }).click()
  expect((await confirmed).status()).toBe(200)

  await expect(page.getByRole('heading', { name: t('verdict.notYet'), exact: true })).toBeVisible()
  await expect(page.getByRole('list', { name: t('map.steps') })).toBeVisible()
  await expect(page.getByText(t('map.wentWrong'), { exact: true })).toHaveCount(0)
})
