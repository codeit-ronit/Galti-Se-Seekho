/**
 * Shared helpers for the browser smoke tests (make e2e): the UI text, starting a session from a photo or from typed
 * work, sending one student action and reading the server's reply, a move-based script player, twin answers, the
 * network log with its reference-key scan, and colour-tone checks.
 * Part of: UI tests (eval). Talks to the running app through the browser only (Playwright). Selectors use roles and
 * the visible text from src/i18n.ts (English), never CSS classes. Text the server words (move prompts, option labels,
 * notes, the card) is read from the server's own replies, as the browser received them.
 * The backend runs with the test-only fixture switch, so the model replies are the labelled ones in
 * eval/fixtures/model_replies.yaml (the photo reading is the D01 demo page). Scripts react to the move that is open,
 * like eval/driver.py, never to a turn number.
 */
import { fileURLToPath } from 'node:url'
import { expect, type Locator, type Page, type Response } from '@playwright/test'
import type { CardView, MoveView, StudentView } from '../src/api'
import { TEXTS, translator, type TextKey } from '../src/i18n'

/** The English UI text, looked up by key. A key that no longer exists fails loudly instead of matching nothing. */
const translate = translator('english')
export function t(key: TextKey, values?: Record<string, string | number>): string {
  if (!(key in TEXTS.english)) throw new Error(`i18n.ts has no text "${key}"`)
  return translate(key, values)
}

/** The demo photo (decision D30). The fixture reading answers for any photo; this one is the page it describes. */
export const DEMO_PHOTO = fileURLToPath(new URL('../../demo/photos/D01.jpeg', import.meta.url))

/** Phases after which the card replaces the map. */
const ENDED = new Set(['CARD', 'HONEST_STOP'])

/** Tailwind's lg breakpoint (components/ThinkingMap.tsx useIsDesktop): sheets are inline from here, bottom sheets below. */
const DESKTOP_MIN_WIDTH = 1024

/** True when the page has the desktop layout. */
export function isDesktop(page: Page): boolean {
  return (page.viewportSize()?.width ?? 0) >= DESKTOP_MIN_WIDTH
}

/** A response matcher for one API route. */
function isApi(method: string, path: RegExp): (response: Response) => boolean {
  return (response) => response.request().method() === method && path.test(new URL(response.url()).pathname)
}

/** Waits for one API reply caused by the action, checks it succeeded and returns its JSON body. */
async function reply<T>(page: Page, method: string, path: RegExp, action: () => Promise<unknown>): Promise<T> {
  const response = page.waitForResponse(isApi(method, path))
  await action()
  const answered = await response
  expect(answered.status(), `${method} ${new URL(answered.url()).pathname}`).toBe(200)
  return (await answered.json()) as T
}

/** Performs one student action that sends an event and returns the updated view from the server. */
export function send(page: Page, action: () => Promise<unknown>): Promise<StudentView> {
  return reply<StudentView>(page, 'POST', /^\/api\/sessions\/[^/]+\/events$/, action)
}

/** Starts listening for the card, which the card screen fetches once tutoring ends. */
export function awaitCard(page: Page): Promise<CardView | null> {
  return page
    .waitForResponse(isApi('GET', /^\/api\/sessions\/[^/]+\/card$/), { timeout: 110_000 })
    .then(async (response) => (response.status() === 200 ? ((await response.json()) as CardView) : null))
    .catch(() => null) // the test fails on its own assertions; a dangling wait must not add an unhandled rejection
}

/**
 * Chooses one option of a segmented switch. The radio itself is visually hidden under its label, as in the app, so
 * the label holding it is clicked (as a person would), and then the radio must be checked.
 */
export async function chooseSegment(page: Page, name: string): Promise<void> {
  const radio = page.getByRole('radio', { name, exact: true })
  await page.locator('label').filter({ has: radio }).click()
  await expect(radio).toBeChecked()
}

/** Opens the upload screen and switches the app (and the session it starts) to English. */
export async function openInEnglish(page: Page): Promise<void> {
  await page.goto('/')
  await chooseSegment(page, t('language.english'))
  await expect(page.getByRole('heading', { level: 1 })).toContainText(t('upload.titleLead'))
}

/** Upload: types the question and the working (one step per line) and opens the map. Returns the first view. */
export async function startTyped(page: Page, question: string, lines: string[]): Promise<StudentView> {
  await openInEnglish(page)
  await chooseSegment(page, t('upload.modeTyped'))
  await page.getByLabel(t('common.question'), { exact: true }).fill(question)
  await page.getByLabel(t('upload.workingLabel'), { exact: true }).fill(lines.join('\n'))
  const view = await reply<StudentView>(page, 'POST', /^\/api\/sessions\/[^/]+\/confirm$/, () =>
    page.getByRole('button', { name: t('confirm.check') }).click(),
  )
  await expect(page.getByRole('region', { name: t('session.map') })).toBeVisible()
  return view
}

/** Upload the demo photo, check the Confirm screen, then "Check my working" opens the map. Returns the first view. */
export async function startFromPhoto(page: Page): Promise<StudentView> {
  await openInEnglish(page)
  await page.getByLabel(t('upload.choosePhotos')).setInputFiles(DEMO_PHOTO)
  await expect(page.getByRole('img', { name: t('upload.photoAlt', { n: 1 }), exact: true })).toBeVisible()
  await reply(page, 'POST', /^\/api\/sessions\/[^/]+\/upload$/, () => page.getByRole('button', { name: t('confirm.check') }).click())
  await expect(page.getByRole('heading', { level: 1, name: t('confirm.title') })).toBeVisible()
  const view = await reply<StudentView>(page, 'POST', /^\/api\/sessions\/[^/]+\/confirm$/, () =>
    page.getByRole('button', { name: t('confirm.check') }).click(),
  )
  await expect(page.getByRole('region', { name: t('session.map') })).toBeVisible()
  return view
}

/** The cards still asking their question, in map order. */
export function askingCards(view: StudentView): string[] {
  return (view.graph?.nodes ?? []).filter((node) => node.ask !== null).map((node) => node.id)
}

/** The step cards on the map. */
export function stepCards(page: Page): Locator {
  return page.getByRole('region', { name: t('session.map') }).getByRole('article')
}

/** "Caught it! This is where it slipped.": the turning-point marker. */
export function turnMarker(page: Page): Locator {
  return page.getByText(t('map.wentWrong'), { exact: true })
}

/**
 * Ticks "That's my thinking" on every asking card, first to last. The turning-point marker must not show while the
 * server has not revealed the turning point, and must show once it has. Returns the last view.
 */
export async function tickCards(page: Page, start: StudentView): Promise<StudentView> {
  let view = start
  for (let guard = 0; askingCards(view).length > 0; guard++) {
    expect(guard, 'cards keep asking').toBeLessThan(12)
    if (view.turning_point == null) await expect(turnMarker(page)).toHaveCount(0)
    const card = stepCards(page).filter({ has: page.getByRole('button', { name: t('reply.confirm') }) }).first()
    view = await send(page, () => card.getByRole('button', { name: t('reply.confirm') }).click())
  }
  if (view.turning_point != null) await expect(turnMarker(page).first()).toBeVisible()
  return view
}

/** The open move, which the test cannot go on without. */
export function openMove(view: StudentView): MoveView {
  if (!view.move) throw new Error(`no open move in phase ${view.phase}`)
  return view.move
}

/** The label of one of the move's options, as the server worded it. */
export function optionLabel(move: MoveView, id: string): string {
  const option = move.options.find((item) => item.id === id)
  if (!option) throw new Error(`${move.type} offers no option "${id}" (offered: ${move.options.map((item) => item.id).join(', ')})`)
  return option.label
}

/** One of the actions beside the open move ("Other choices"): skip, show the full answer, stop... */
export function otherAction(page: Page, key: TextKey): Locator {
  return page.getByRole('group', { name: t('move.otherActions') }).getByRole('button', { name: t(key), exact: true })
}

// Twin answers. Every twin of the demo page's mistake has the shape v² = kv (twins.py), so the test can work it out
// from the question it sees, like a student would; nothing is read from the server's private state.

/** Reads "Solve y² = −5y." as the variable and k. */
function parseTwin(question: string): { v: string; k: number } {
  // Whitespace is removed first, so the pattern has none.
  const match = /^Solve([a-z])²=([−-]?)(\d*)([a-z])\.?$/.exec(question.replace(/\s+/g, ''))
  if (match === null || match[1] !== match[4]) throw new Error(`twin question is not of the form v² = kv: ${question}`)
  const size = match[3] === '' ? 1 : Number(match[3])
  return { v: match[1], k: match[2] === '' ? size : -size }
}

/** A signed number as the app writes it, with a real minus sign. */
function signed(n: number): string {
  return n < 0 ? `−${-n}` : `${n}`
}

/** The lines of a twin's working by step rule, its answer, and the answer the faulty rule (dividing by v) gives. */
export function twinWorking(question: string): { byRule: Record<string, string>; answer: string; bugAnswer: string } {
  const { v, k } = parseTwin(question)
  const size = Math.abs(k)
  const term = `${size === 1 ? '' : size}${v}`
  return {
    byRule: {
      collect: `${v}² ${k > 0 ? '−' : '+'} ${term} = 0`,
      factorise: `${v}(${v} ${k > 0 ? '−' : '+'} ${size}) = 0`,
      zero_product: `${v} = 0 or ${v} = ${signed(k)}`,
    },
    answer: `${v} = 0 or ${v} = ${signed(k)}`,
    bugAnswer: `${v} = ${signed(k)}`,
  }
}

// The replay block (UI redesign B): typed lines green with "Holds", or coral with "Doesn't hold" and a note and hint.

/** The list of lines typed when trying again. */
export function replayLines(page: Page): Locator {
  return page.getByRole('list', { name: t('replay.lines') }).filter({ visible: true }).first()
}

/** The field for the next replay line. */
export function replayField(page: Page): Locator {
  return page.getByLabel(t('replay.next'), { exact: true }).filter({ visible: true }).first()
}

/** Types one replay line and sends it (Enter submits the field's form). */
export async function addReplayLine(page: Page, text: string): Promise<StudentView> {
  const field = replayField(page)
  await field.fill(text)
  return send(page, () => field.press('Enter'))
}

/** Every typed line the server verified shows "Holds" in green; no other line does. */
export async function expectVerifiedLinesGreen(page: Page, view: StudentView): Promise<void> {
  const verified = (view.graph?.nodes ?? []).filter((node) => node.branch === 'replay' && node.status === 'verified').length
  const holds = replayLines(page).getByRole('listitem').filter({ hasText: t('status.holds') })
  await expect(holds).toHaveCount(verified)
  for (let index = 0; index < verified; index++) await expectTone(holds.nth(index), 'repair', 'within')
}

/** The whole replay block turns green with "Fixed it!" once the replay is solved. */
export async function expectReplayFixed(page: Page): Promise<void> {
  await expect(page.getByText(t('replay.fixed'), { exact: true }).first()).toBeVisible()
  await expectBlockTone(replayLines(page), t('replay.fixed'), 'repair')
}

// Colour tones. Colour never carries meaning alone (the tests also check the words); these check the colour too.
// The token colours are read from the page's own theme, so nothing here repeats a hex value.

type Tone = 'repair' | 'wrong'

/** Whether an element (and with "within", anything inside it) is drawn in the tone's colour or its soft tint. */
async function hasTone(target: Locator, tone: Tone, scope: 'self' | 'within'): Promise<boolean> {
  return target.evaluate(
    (element, { tone, scope }) => {
      const canvas = document.createElement('canvas')
      canvas.width = canvas.height = 1
      const paint = canvas.getContext('2d', { willReadFrequently: true })
      /** A CSS colour as RGB, alpha ignored (so a tint like border-repair/50 still counts); null when transparent. */
      const rgb = (color: string): number[] | null => {
        if (!paint || color.trim() === '') return null
        paint.clearRect(0, 0, 1, 1)
        paint.fillStyle = '#000'
        paint.fillStyle = color
        paint.fillRect(0, 0, 1, 1)
        const [r, g, b, a] = paint.getImageData(0, 0, 1, 1).data
        return a === 0 ? null : [r, g, b]
      }
      const root = getComputedStyle(document.documentElement)
      const wanted = [rgb(root.getPropertyValue(`--color-${tone}`)), rgb(root.getPropertyValue(`--color-${tone}-soft`))].filter(
        (value): value is number[] => value !== null,
      )
      const elements = scope === 'self' ? [element] : [element, ...Array.from(element.querySelectorAll('*'))]
      return elements.some((item) => {
        const style = getComputedStyle(item)
        return [style.color, style.backgroundColor, style.borderTopColor, style.borderLeftColor, style.outlineColor].some((value) => {
          const found = rgb(value)
          return found !== null && wanted.some((colour) => colour.every((channel, index) => Math.abs(channel - found[index]) <= 6))
        })
      })
    },
    { tone, scope },
  )
}

/** Asserts an element (or something inside it) carries the tone. */
export async function expectTone(target: Locator, tone: Tone, scope: 'self' | 'within'): Promise<void> {
  await expect.poll(() => hasTone(target, tone, scope), { message: `${tone} colour` }).toBe(true)
}

/**
 * Asserts the block around `inside` carries the tone itself: the nearest ancestor that also holds `text`, or the one
 * above it (a block may wrap its content once). Its children's colours do not count.
 */
export async function expectBlockTone(inside: Locator, text: string, tone: Tone): Promise<void> {
  const block = inside.locator('xpath=ancestor::*').filter({ hasText: text }).last()
  const outer = inside.locator('xpath=ancestor::*').filter({ hasText: text }).nth(-2)
  await expect
    .poll(async () => (await hasTone(block, tone, 'self')) || ((await outer.count()) > 0 && (await hasTone(outer, tone, 'self'))), {
      message: `the block holding "${text}" is ${tone}`,
    })
    .toBe(true)
}

// The network log and the reference-key scan.

/** Keys that only the server's private state has: answer keys, reference solutions, hypotheses, learner state. */
const PRIVATE_KEYS = new Set([
  'answer', 'answers', 'answer_key', 'answer_set', 'reference', 'reference_answer', 'reference_solution', 'solution',
  'solutions', 'solution_set', 'blank_answers', 'correct_option', 'faulty', 'faulty_answer', 'bug_id', 'hypotheses',
  'hypothesis_ids', 'lost', 'gained', 'conditions', 'relation', 'local_status', 'global_status', 'grip', 'regime',
  'rung', 'learner', 'ledger', 'attempt_route', 'active_break',
]) // fmt: skip

/** Text that would only appear if a private value were serialised. */
const PRIVATE_WORDS = ['answer_key', 'FiniteSet', 'QE_DIVIDE_BY_X', 'x != 0', 'FIRST_BREAK', 'INVALID_LOSS']

/** Every JSON body the browser received from /api during one test. */
export class ApiLog {
  readonly bodies: { path: string; body: unknown }[] = []
  private readonly pending: Promise<void>[] = []

  /** Starts recording the page's API replies. */
  constructor(page: Page) {
    page.on('response', (response) => {
      const path = new URL(response.url()).pathname
      if (!path.startsWith('/api/') || !(response.headers()['content-type'] ?? '').includes('application/json')) return
      this.pending.push(
        response.json().then(
          (body: unknown) => void this.bodies.push({ path, body }),
          () => undefined,
        ),
      )
    })
  }

  /** Asserts that no reply carried a reference answer key or other private state. */
  async expectNoReferenceKey(): Promise<void> {
    await Promise.all(this.pending)
    expect(this.bodies.length, 'API replies recorded').toBeGreaterThan(3)
    for (const { path, body } of this.bodies) {
      expect(keysOf(body).filter((key) => PRIVATE_KEYS.has(key)), `private keys in ${path}`).toEqual([])
      const text = JSON.stringify(body)
      expect(PRIVATE_WORDS.filter((word) => text.includes(word)), `private words in ${path}`).toEqual([])
    }
  }
}

/** Every object key anywhere in a JSON value. */
function keysOf(value: unknown): string[] {
  if (Array.isArray(value)) return value.flatMap(keysOf)
  if (value !== null && typeof value === 'object') return Object.entries(value).flatMap(([key, inner]) => [key, ...keysOf(inner)])
  return []
}

// The move-based script player: the same replies as a behaviour script (eval/scripts), given through the screens.

/** A scripted student: the reply to each kind of move, as in eval/scripts/B01.yaml and B02.yaml. */
export type Script = {
  /** A confidence tap of 1 to 5, or null to skip it. */
  confidence: number | null
  /** Probe options in order of preference; the first one the open probe offers is chosen. */
  probes: string[]
  /** Preferred options for the counterexample, representation and step-down moves. */
  choices: Partial<Record<'RUN_YOUR_RULE' | 'REPRESENT' | 'STEP_DOWN', string[]>>
  /** One list of lines per replay opened. */
  replays: string[][]
  /** Explanations in order; the last one repeats. */
  explanations: string[]
  /** The unseen twin: solved, or answered with the faulty rule. */
  twin: 'solve' | 'repeat_bug'
}

/** What a played session did: the move types in order, the final view and the card. */
export type Played = { trace: string[]; view: StudentView; card: CardView }

/**
 * Answers every open move with the script's reply until the card or an honest stop, checking each screen on the way:
 * the counterexample's sentences, the drawn representation, green verified lines and the green "Fixed it!" block, the
 * worked and faded twins. A move the script has no reply for fails the test (the script never improvises).
 */
export async function play(page: Page, start: StudentView, script: Script): Promise<Played> {
  const card = awaitCard(page)
  const trace: string[] = []
  let view = start
  let replays = 0
  let explanations = 0
  for (let guard = 0; !ENDED.has(view.phase); guard++) {
    expect(guard, 'moves before the session ends').toBeLessThan(40)
    const move = openMove(view)
    trace.push(move.type)
    switch (move.type) {
      case 'CONFIDENCE':
        view = await answerConfidence(page, script.confidence)
        break
      case 'PROBE':
        view = await choose(page, move, script.probes)
        break
      case 'RUN_YOUR_RULE':
        view = await runYourRule(page, move, script.choices.RUN_YOUR_RULE ?? [])
        break
      case 'REPRESENT':
      case 'STEP_DOWN':
        view = await represent(page, move, script.choices[move.type] ?? [])
        break
      case 'REPLAY':
        view = await replay(page, view, script.replays[replays++])
        break
      case 'WORKED_TWIN':
        view = await workedTwin(page, move)
        break
      case 'FADED_TWIN':
        view = await fadedTwin(page, move)
        break
      case 'EXPLAIN_WHY':
        view = await explain(page, move, script.explanations[Math.min(explanations++, script.explanations.length - 1)])
        break
      case 'TWIN':
        view = await transferTwin(page, move, script.twin)
        break
      default:
        throw new Error(`the script has no reply for ${move.type}`)
    }
  }
  const loaded = await card
  if (loaded === null) throw new Error('the card did not load')
  return { trace, view, card: loaded }
}

/** CONFIDENCE: taps a level ("4 out of 5"), or Skip. */
async function answerConfidence(page: Page, level: number | null): Promise<StudentView> {
  const button =
    level === null
      ? page.getByRole('button', { name: t('action.skip'), exact: true })
      : page.getByRole('button', { name: t('confidence.level', { n: level }), exact: true })
  return send(page, () => button.click())
}

/** A one-question move: chooses the first preferred option the move offers. */
export async function choose(page: Page, move: MoveView, preferred: string[]): Promise<StudentView> {
  const id = preferred.find((option) => move.options.some((offered) => offered.id === option))
  if (id === undefined) throw new Error(`no scripted option for ${move.type} (offered: ${move.options.map((o) => o.id).join(', ')})`)
  await expect(page.getByText(move.text, { exact: true }).first()).toBeVisible()
  return send(page, () => page.getByRole('button', { name: optionLabel(move, id), exact: true }).click())
}

/** RUN_YOUR_RULE: the counterexample one sentence at a time (Next), each one shown, then the options. */
async function runYourRule(page: Page, move: MoveView, preferred: string[]): Promise<StudentView> {
  // The same split as components/BreakSheet.tsx: a sentence ends at . ? or ! followed by a space.
  const sentences = move.text.split(/(?<=[.?!])\s+/).filter((part) => part.trim() !== '')
  for (let shown = 1; shown < sentences.length; shown++) {
    await expect(page.getByText(sentences[shown - 1], { exact: true })).toBeVisible()
    await page.getByRole('button', { name: t('move.next'), exact: true }).click()
  }
  for (const sentence of sentences) await expect(page.getByText(sentence, { exact: true })).toBeVisible()
  const id = preferred.find((option) => move.options.some((offered) => offered.id === option))
  if (id === undefined) throw new Error(`no scripted option for RUN_YOUR_RULE (offered: ${move.options.map((o) => o.id).join(', ')})`)
  return send(page, () => page.getByRole('button', { name: optionLabel(move, id), exact: true }).click())
}

/** REPRESENT and STEP_DOWN: the drawn representation is shown (with its text description), then an option. */
async function represent(page: Page, move: MoveView, preferred: string[]): Promise<StudentView> {
  const figure = page.getByRole('figure').filter({ visible: true }).first()
  await expect(figure).toBeVisible()
  const rows = move.visual?.kind === 'zero_groups' ? (move.visual.rows as { label: string; boxes: number; each: number }[]) : []
  if (rows.length > 0 && rows[0].each === 0) {
    await expect(figure).toHaveAccessibleName(new RegExp(escape(t('visual.rowEmpty', { label: rows[0].label, boxes: rows[0].boxes }))))
  }
  return choose(page, move, preferred)
}

/** REPLAY: types the script's lines one by one; each verified line turns green, and a solved replay turns the block green. */
async function replay(page: Page, start: StudentView, lines: string[] | undefined): Promise<StudentView> {
  if (lines === undefined || lines.length === 0) throw new Error('the script has no lines for this replay')
  const moveId = openMove(start).id
  let view = start
  await expect(replayField(page)).toBeVisible()
  for (const line of lines) {
    view = await addReplayLine(page, line)
    await expectVerifiedLinesGreen(page, view)
    if (view.move?.id !== moveId) break // the replay closed: solved, or the policy moved on
  }
  if (view.replay_solved) await expectReplayFixed(page)
  return view
}

/** WORKED_TWIN: the parallel problem with every step and what it does, then Next. */
async function workedTwin(page: Page, move: MoveView): Promise<StudentView> {
  const twin = move.twin
  if (twin === null || twin.steps.length === 0) throw new Error('the worked twin has no steps')
  await expect(page.getByText(move.text, { exact: true }).first()).toBeVisible()
  // Each step is labelled with its number and what it does, e.g. "Step 2 · Factorise" (never what it gives).
  for (const [index, step] of twin.steps.entries()) {
    const label = `${t('map.step', { n: index + 1 })} · ${t(`rule.${step.rule}` as TextKey)}`
    await expect(page.getByText(label, { exact: true })).toBeVisible()
  }
  return send(page, () => page.getByRole('button', { name: t('move.next'), exact: true }).click())
}

/** FADED_TWIN: fills each blank step with the working its rule calls for, then Check. */
async function fadedTwin(page: Page, move: MoveView): Promise<StudentView> {
  const twin = move.twin
  if (twin === null) throw new Error('the faded twin has no question')
  const { byRule } = twinWorking(twin.question_text)
  const blanks = twin.steps.flatMap((step, index) => (step.blank ? [{ index, rule: step.rule }] : []))
  expect(blanks.length, 'blanks to fill').toBeGreaterThan(0)
  for (const { index, rule } of blanks) {
    const text = byRule[rule]
    if (text === undefined) throw new Error(`no working for a faded step with rule "${rule}"`)
    await page.getByLabel(t('twin.fill', { n: index + 1 })).fill(text)
  }
  return send(page, () => page.getByRole('button', { name: t('move.check'), exact: true }).click())
}

/** EXPLAIN_WHY: the student's own words, then Send. */
async function explain(page: Page, move: MoveView, text: string | undefined): Promise<StudentView> {
  if (text === undefined) throw new Error('the script has no explanation')
  await page.getByRole('textbox', { name: move.text }).fill(text)
  return send(page, () => page.getByRole('button', { name: t('common.send'), exact: true }).click())
}

/** TWIN: the unseen problem, worked out from its question (or answered with the faulty rule), then Check. */
async function transferTwin(page: Page, move: MoveView, mode: Script['twin']): Promise<StudentView> {
  const twin = move.twin
  if (twin === null) throw new Error('the twin has no question')
  const working = twinWorking(twin.question_text)
  if (mode === 'solve') {
    await page.getByLabel(t('twin.line', { n: 1 }), { exact: true }).fill(working.byRule.factorise)
    await page.getByLabel(t('twin.answer'), { exact: true }).fill(working.answer)
  } else {
    await page.getByLabel(t('twin.answer'), { exact: true }).fill(working.bugAnswer)
  }
  return send(page, () => page.getByRole('button', { name: t('move.check'), exact: true }).click())
}

/** A string as a literal inside a regular expression. */
function escape(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

/**
 * Asserts the card shows its outcome as the headline, each of these section headings, and every part B section whose
 * data the card carries (why it doesn't work, what helped, the tip, the practice set).
 */
export async function expectCardSections(page: Page, card: CardView, sections: TextKey[]): Promise<void> {
  await expect(page.getByRole('heading', { name: card.outcome_label, exact: true })).toBeVisible()
  const present: TextKey[] = [...sections]
  if (card.summary.why) present.push('card.why')
  if ((card.summary.help_steps ?? []).length > 0) present.push('card.helped')
  if (card.summary.avoid_tip) present.push('card.avoid')
  if ((card.practice_set ?? []).length > 0) present.push('card.tryThese')
  for (const key of present) await expect(page.getByRole('heading', { name: t(key), exact: true }), t(key)).toBeVisible()
}
