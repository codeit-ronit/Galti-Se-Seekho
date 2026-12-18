/**
 * Captures the README screenshots from the real UI: Upload, Confirm, the Thinking Map with its turning point and coach
 * panel, the inspector, the summary card (one demo scenario A session), then a coral replay line with its hint and the
 * green "Fixed it!" block (a second session with one slipped line). Desktop size, English. The student's replies are
 * scripted (eval/scripts/B01.yaml's replies, plus the slipped line), and the backend answers model calls from
 * eval/fixtures (test-only switch), so nothing reaches Groq.
 * Part of: UI tests (eval), documentation. Talks to the app through the browser only, using the e2e helpers.
 * Run with playwright.screenshots.config.ts (never by `make e2e`). Raw PNGs go to SCREENSHOT_DIR (default: the system
 * temp folder); they are compressed into docs/screenshots/ afterwards.
 */
import { mkdirSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { expect, test, type Locator, type Page } from '@playwright/test'
import type { StudentView } from '../src/api'
import {
  addReplayLine,
  choose,
  DEMO_PHOTO,
  expectReplayFixed,
  openInEnglish,
  openMove,
  play,
  send,
  startFromPhoto,
  t,
  tickCards,
  turnMarker,
  type Script,
} from './helpers'

const OUT = process.env.SCREENSHOT_DIR ?? join(tmpdir(), 'galti-se-seekho-screens')

/** Demo scenario A (eval/scripts/B01.yaml), as in e2e/scenario-a.spec.ts. */
const SCENARIO_A: Script = {
  confidence: 4,
  probes: ['has_value'],
  choices: {},
  replays: [['x(x − 6) = 0', 'x = 0 or x = 6']],
  explanations: ["Dividing assumes x isn't zero. Factoring keeps that case."],
  twin: 'solve',
}

/** The capture window (playwright.screenshots.config.ts). */
const WINDOW = { width: 1440, height: 1000 }

/**
 * Saves one screenshot: the whole page, or only the window (for the inspector, a drawer fixed to the window). For the
 * whole page the window is first made as tall as the page and the screen is checked again, because Playwright's own
 * full-page capture resizes mid-shot, and the card screen reloads its data on that resize.
 */
async function shot(page: Page, name: string, ready: Locator, wholePage = true): Promise<void> {
  const loaded = async () => {
    await expect(ready.first()).toBeVisible()
    await expect(page.getByText(t('session.loading'), { exact: true })).toHaveCount(0)
  }
  await loaded()
  if (wholePage) {
    const height = await page.evaluate(() => document.documentElement.scrollHeight)
    await page.setViewportSize({ width: WINDOW.width, height: Math.max(WINDOW.height, height) })
    await loaded()
  }
  await page.evaluate(() => document.fonts.ready) // the self-hosted fonts, so text is never drawn in a fallback face
  await page.screenshot({ path: join(OUT, `${name}.png`) })
  await page.setViewportSize(WINDOW)
}

/** Waits for the reply to one API call made by the action and returns its JSON. */
async function api<T>(page: Page, path: RegExp, action: () => Promise<unknown>): Promise<T> {
  const response = page.waitForResponse((item) => item.request().method() === 'POST' && path.test(new URL(item.url()).pathname))
  await action()
  const answered = await response
  expect(answered.status()).toBe(200)
  return (await answered.json()) as T
}

/** After the cards are ticked: the confidence tap, which opens the probe. Returns the view with the probe open. */
async function tapConfidence(page: Page, ticked: StudentView): Promise<StudentView> {
  expect(openMove(ticked).type).toBe('CONFIDENCE')
  const probe = await send(page, () => page.getByRole('button', { name: t('confidence.level', { n: 4 }), exact: true }).click())
  expect(openMove(probe).type).toBe('PROBE')
  return probe
}

test('README screenshots (desktop, English, scripted replies)', async ({ page }) => {
  mkdirSync(OUT, { recursive: true })

  // Session 1, scenario A. Upload, with the demo photo chosen.
  await openInEnglish(page)
  await page.getByLabel(t('upload.choosePhotos')).setInputFiles(DEMO_PHOTO)
  const chosen = page.getByRole('img', { name: t('upload.photoAlt', { n: 1 }), exact: true })
  await expect(chosen).toBeVisible()
  await shot(page, '01-upload', chosen)

  // Confirm: the transcription beside the photo.
  await api(page, /^\/api\/sessions\/[^/]+\/upload$/, () => page.getByRole('button', { name: t('confirm.check') }).click())
  const confirmTitle = page.getByRole('heading', { level: 1, name: t('confirm.title') })
  await expect(confirmTitle).toBeVisible()
  await shot(page, '02-confirm', confirmTitle)

  // The Thinking Map: every card ticked, the turning point found, the confidence tap; the probe is in the coach panel.
  const start = await api<StudentView>(page, /^\/api\/sessions\/[^/]+\/confirm$/, () =>
    page.getByRole('button', { name: t('confirm.check') }).click(),
  )
  const probe = await tapConfidence(page, await tickCards(page, start))
  await expect(turnMarker(page).first()).toBeVisible()
  await expect(page.getByText(openMove(probe).text, { exact: true }).first()).toBeVisible()
  await expect(page.getByText(t('status.holds'), { exact: true }).first()).toBeVisible()
  await shot(page, '03-map', page.getByText(openMove(probe).text, { exact: true }))

  // The inspector at the same point, with the notebook folded so the map stays beside the drawer.
  await page.getByRole('button', { name: t('session.hideNotebook'), exact: true }).click()
  await page.getByRole('button', { name: t('session.inspector'), exact: true }).click()
  await expect(page.getByRole('heading', { name: t('inspector.title'), exact: true })).toBeVisible()
  const record = page.getByText('QE_DIVIDE_BY_X', { exact: true }) // the record has loaded
  await shot(page, '07-inspector', record, false)
  await page.getByRole('button', { name: t('session.inspector'), exact: true }).click()
  await expect(page.getByRole('heading', { name: t('inspector.title'), exact: true })).toHaveCount(0)

  // The rest of scenario A (probe, replay, explanation, the unseen twin), then the summary card.
  const { card } = await play(page, probe, SCENARIO_A)
  expect(card.outcome).toBe('SOLVED_INDEPENDENTLY')
  await shot(page, '06-card', page.getByRole('heading', { name: card.outcome_label, exact: true }))

  // Session 2: the same start, then a replay line that slips (coral, with its reason and hint), then the repair.
  const second = await tapConfidence(page, await tickCards(page, await startFromPhoto(page)))
  let view = await choose(page, openMove(second), ['has_value'])
  expect(openMove(view).type).toBe('REPLAY')
  view = await addReplayLine(page, 'x² + 6x = 0')
  expect(view.wrong_line).not.toBeNull()
  await shot(page, '04-fix-slip', page.getByText(t('replay.slipped'), { exact: true }))
  for (const line of SCENARIO_A.replays[0]) view = await addReplayLine(page, line)
  expect(view.replay_solved).toBe(true)
  await expectReplayFixed(page)
  await shot(page, '05-fixed', page.getByText(t('replay.fixed'), { exact: true }))
})
