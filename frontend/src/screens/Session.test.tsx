/**
 * Tests for the Session screen: "See notebook" appears only when the work came from photos (not for typed work, and
 * not in the sample); the inspector drawer is closed by default and its button is hidden when the route answers 404;
 * a locate tap, a replay line and "That isn't what I wrote" are sent as their events, with the right move id, and the
 * correction is offered during a probe too; an unchanged correction says "Nothing changed". M6 part 3 and 4: the
 * verdict is the map's headline for every verdict; the "Caught it!" mark appears on its card only after the tick
 * reveals it. UI redesign B: on desktop the next move opens in the coach panel beside the steps (not inside a step),
 * scrolls into view and takes focus; every control on the map page does what it says (the inspector toggle, Hide
 * notebook, Stop on the cards, and Skip, Explain another way and Stop on a move).
 * Part of: UI tests (Vitest, Testing Library, jsdom). Talks to screens/Session.tsx with a fake session client built
 * from fixtures/sampleViews.ts; no network.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  InspectorOffError,
  type EventResult,
  type LiveSession,
  type MoveView,
  type SessionClient,
  type SessionEvent,
  type StudentView,
  type Verdict,
} from '../api'
import { sampleViews } from '../fixtures/sampleViews'
import { LanguageContext } from '../i18n'
import Session from './Session'

/** jsdom has no matchMedia, which the screen asks whether it is desktop-wide. A phone unless `desktop` is set. */
function stubScreen(desktop = false) {
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    writable: true,
    value: (query: string) => ({ matches: desktop, media: query, addEventListener: () => {}, removeEventListener: () => {} }),
  })
}

/** A tutoring move with defaults for everything the test does not set. */
function moveOf(fields: Partial<MoveView> & Pick<MoveView, 'id' | 'type' | 'input' | 'text'>): MoveView {
  return { target_node: null, options: [], nodes: [], visual: null, twin: null, actions: [], ...fields }
}

/**
 * A live session that shows the given view and records every event; replies come from `reply` (default: applied).
 * The inspector route answers unless `inspectorOff`, when it answers 404 as when switched off.
 */
function fakeLiveSession(view: StudentView, reply?: (event: SessionEvent) => EventResult, inspectorOff = false) {
  const sendEvent = vi.fn(async (_version: number, _moveId: string, event: SessionEvent): Promise<EventResult> =>
    reply ? reply(event) : { view, applied: true },
  )
  const getInspector = vi.fn(async (): Promise<unknown> => {
    if (inspectorOff) throw new InspectorOffError()
    return {}
  })
  const client: SessionClient = {
    mode: 'live',
    getView: async () => view,
    sendEvent,
    getCard: async () => {
      throw new Error('no card in these tests')
    },
    getInspector,
    end: async () => undefined,
  }
  const live: LiveSession = { client, view }
  return { live, sendEvent, getInspector }
}

/** The sample map as a live view. */
function mapView(): StudentView {
  return { ...sampleViews('english').map, session_id: 'test' }
}

/** Renders the session screen in English. */
function renderSession(live: LiveSession | null, photos: File[] = []) {
  render(
    <LanguageContext value="english">
      <Session onBack={() => {}} live={live} photos={photos} />
    </LanguageContext>,
  )
}

beforeEach(() => stubScreen())
afterEach(cleanup)

describe('Session', () => {
  it('hides "See notebook" when no photo was uploaded', () => {
    renderSession(fakeLiveSession(mapView()).live)
    expect(screen.getByRole('heading', { level: 1 }).textContent).toContain('Solve')
    expect(screen.queryByRole('button', { name: 'See notebook' })).toBeNull()
  })

  it('shows "See notebook" when the work came from a photo', () => {
    renderSession(fakeLiveSession(mapView()).live, [new File(['photo'], 'page.jpg', { type: 'image/jpeg' })])
    expect(screen.getByRole('button', { name: 'See notebook' })).toBeTruthy()
  })

  it('hides "See notebook" in the sample, which has no photo', async () => {
    renderSession(null)
    await screen.findByRole('heading', { level: 1 }) // the sample view loads after the first render
    expect(screen.queryByRole('button', { name: 'See notebook' })).toBeNull()
  })

  it('keeps the inspector closed until it is opened', async () => {
    const { live, getInspector } = fakeLiveSession(mapView())
    renderSession(live)
    const toggle = await screen.findByRole('button', { name: 'How the AI decided' }) // shown once the route answers
    expect(toggle.getAttribute('aria-expanded')).toBe('false')
    // Text queries, not heading names: jsdom cannot compute styles inside the KaTeX question heading.
    expect(screen.getAllByText('How the AI decided')).toHaveLength(1) // the toggle only, no drawer heading
    expect(screen.queryByText('Decision records from this session, exactly as the server sends them.')).toBeNull()
    expect(getInspector).toHaveBeenCalledTimes(1) // the one check that the route is on; the drawer fetches nothing
  })

  it('hides the inspector button when the route answers 404 (switched off)', async () => {
    const { live, getInspector } = fakeLiveSession(mapView(), undefined, true)
    renderSession(live)
    await waitFor(() => expect(getInspector).toHaveBeenCalledTimes(1))
    await Promise.resolve() // let the refused check settle
    expect(screen.queryByRole('button', { name: 'How the AI decided' })).toBeNull()
  })

  it('offers "That isn\'t what I wrote" during a probe, sent with the open move\'s id', () => {
    stubScreen(true) // desktop: the probe sits inline under its step, so the map stays usable beside it
    const base = sampleViews('english').map
    const nodes = (base.graph?.nodes ?? []).map((node) => ({ ...node, ask: null })) // no card is asking now
    const move = moveOf({
      id: 'probe-1',
      type: 'PROBE',
      input: 'choice',
      text: 'What could x be?',
      target_node: 'n2',
      options: [{ id: 'zero', label: 'x could be 0' }],
    })
    const view: StudentView = { ...base, session_id: 'test', graph: { revision: 1, nodes }, move }
    const { live, sendEvent } = fakeLiveSession(view)
    renderSession(live)
    const first = screen.getAllByRole('article')[0]
    fireEvent.click(within(first).getByRole('button', { name: "That isn't what I wrote" }))
    fireEvent.change(within(first).getByLabelText('What I wrote'), { target: { value: 'x² = 5x' } })
    fireEvent.click(within(first).getByRole('button', { name: 'Save' }))
    expect(sendEvent).toHaveBeenCalledWith(view.version, 'probe-1', {
      type: 'SOURCE_CORRECTED',
      payload: { node_id: 'n1', text: 'x² = 5x' },
    })
  })

  it('sends a locate tap for the step tapped', () => {
    const base = sampleViews('english').replay // statuses aside, its cards ask nothing
    const move = moveOf({ id: 'locate-1', type: 'LOCATE_L1', input: 'node', text: 'Where does it change?', nodes: ['n2', 'n3'], actions: ['skip'] })
    const view: StudentView = { ...base, session_id: 'test', pending_move: null, move }
    const { live, sendEvent } = fakeLiveSession(view)
    renderSession(live)
    expect(screen.getByText('Where does it change?').tagName).toBe('H2')
    const second = screen.getAllByRole('article')[1]
    fireEvent.click(within(second).getByRole('button', { name: 'It changes here' }))
    expect(sendEvent).toHaveBeenCalledWith(view.version, 'locate-1', { type: 'LOCATE_TAPPED', payload: { node_id: 'n2' } })
  })

  it('sends a replay line for the server to check', () => {
    const base = sampleViews('english').replay
    const move = moveOf({ id: 'replay-1', type: 'REPLAY', input: 'lines', text: 'Write the next line from here.', actions: ['dont_know', 'stop'] })
    const view: StudentView = { ...base, session_id: 'test', move }
    const { live, sendEvent } = fakeLiveSession(view)
    renderSession(live)
    expect(screen.getByText('Write the next line from here.')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Your next line'), { target: { value: 'x(x − 6) = 0' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add' }))
    expect(sendEvent).toHaveBeenCalledWith(view.version, 'replay-1', { type: 'REPLAY_LINE_ADDED', payload: { text: 'x(x − 6) = 0' } })
  })

  it('sends "That isn\'t what I wrote" with the card\'s own question move id', () => {
    const view = mapView()
    const { live, sendEvent } = fakeLiveSession(view)
    renderSession(live)
    const first = screen.getAllByRole('article')[0]
    fireEvent.click(within(first).getByRole('button', { name: "That isn't what I wrote" }))
    const field = within(first).getByLabelText('What I wrote') as HTMLInputElement
    expect(field.value).toBe('x² = 6x')
    fireEvent.change(field, { target: { value: 'x² = 5x' } })
    fireEvent.click(within(first).getByRole('button', { name: 'Save' }))
    expect(sendEvent).toHaveBeenCalledWith(view.version, 'n1-intent-1', {
      type: 'SOURCE_CORRECTED',
      payload: { node_id: 'n1', text: 'x² = 5x' },
    })
  })

  it('says "Nothing changed" when the server refuses an unchanged line', async () => {
    const view = mapView()
    const { live } = fakeLiveSession(view, () => ({ view, applied: false })) // 409 with the same version
    renderSession(live)
    const first = screen.getAllByRole('article')[0]
    fireEvent.click(within(first).getByRole('button', { name: "That isn't what I wrote" }))
    fireEvent.click(within(first).getByRole('button', { name: 'Save' }))
    expect(await within(first).findByText('Nothing changed: the line already says that.')).toBeTruthy()
  })

  it('shows the verdict as the headline for each verdict, in words, from the first view', () => {
    const cases: [Verdict, string, string | null][] = [
      ['not_yet', "Almost there! Your answer isn't right yet.", "Let's find the step where it slipped."],
      ['right_answer_broken_step', 'Right answer, shaky step!', "Let's find the step that needs another look."],
      ['checks_out', 'Your working checks out.', null],
      ['cannot_check', "I can't fully check this yet.", null],
    ]
    for (const [verdict, headline, line] of cases) {
      renderSession(fakeLiveSession({ ...mapView(), verdict, turning_point: null, last_safe: null, feedback: null }).live)
      // Text queries, not heading names: jsdom cannot compute styles inside the KaTeX question heading.
      expect(screen.getByText(headline).tagName).toBe('H2')
      // Pre-freeze fix: every verdict is in the brand indigo of the logo; amber is kept for the turning point.
      expect(screen.getByText(headline).className).toContain('text-action')
      expect(screen.getByText(headline).className).not.toContain('text-turn')
      if (line !== null) expect(screen.getByText(line)).toBeTruthy()
      cleanup()
    }
  })

  it('marks the turning point "Caught it!" only after the tick reveals it, and keeps the headline', async () => {
    const before: StudentView = { ...mapView(), verdict: 'not_yet', turning_point: null, last_safe: null, feedback: null }
    const nodes = (before.graph?.nodes ?? []).map((node) => (node.id === 'n2' ? { ...node, ask: null } : node))
    const after: StudentView = { ...before, version: before.version + 1, graph: { revision: 2, nodes }, turning_point: 'n2', last_safe: 'n1' }
    const { live, sendEvent } = fakeLiveSession(before, () => ({ view: after, applied: true }))
    renderSession(live)
    expect(screen.queryByText('Caught it! This is where it slipped.')).toBeNull() // every card neutral before the tick

    fireEvent.click(within(screen.getAllByRole('article')[1]).getByRole('button', { name: "That's my thinking" }))
    await waitFor(() => expect(sendEvent).toHaveBeenCalledTimes(1))
    expect(await within(screen.getAllByRole('article')[1]).findByText('Caught it! This is where it slipped.')).toBeTruthy()
    expect(within(screen.getAllByRole('article')[0]).queryByText('Caught it! This is where it slipped.')).toBeNull()
    expect(screen.getByText("Almost there! Your answer isn't right yet.")).toBeTruthy() // the headline stays all session
  })

  it('opens the next move in the coach panel beside the steps, scrolls it into view and focuses it', async () => {
    // Desktop, motion allowed: the move's panel sits in the sticky coach panel to the right of the steps.
    Object.defineProperty(window, 'matchMedia', {
      configurable: true,
      writable: true,
      value: (query: string) => ({ matches: query.includes('min-width'), media: query, addEventListener: () => {}, removeEventListener: () => {} }),
    })
    const scrollIntoView = vi.fn()
    Element.prototype.scrollIntoView = scrollIntoView
    const before: StudentView = { ...mapView(), verdict: 'not_yet', turning_point: null, last_safe: null, feedback: null }
    const nodes = (before.graph?.nodes ?? []).map((node) => ({ ...node, ask: node.id === 'n2' ? node.ask : null }))
    const start: StudentView = { ...before, graph: { revision: 1, nodes } }
    const confidence = moveOf({ id: 'confidence-1', type: 'CONFIDENCE', input: 'confidence', text: 'How sure do you feel?', actions: ['stop'] })
    const after: StudentView = {
      ...start,
      version: start.version + 1,
      graph: { revision: 2, nodes: nodes.map((node) => ({ ...node, ask: null })) },
      move: confidence,
      turning_point: 'n2',
      last_safe: 'n1',
    }
    const { live } = fakeLiveSession(start, () => ({ view: after, applied: true }))
    renderSession(live)
    // While a card asks, the coach says where to answer.
    expect(within(screen.getByRole('complementary', { name: 'Your next step' })).getByText('Check your steps')).toBeTruthy()

    fireEvent.click(within(screen.getAllByRole('article')[1]).getByRole('button', { name: "That's my thinking" }))
    const prompt = await screen.findByText('How sure do you feel?')
    expect(screen.getByRole('complementary', { name: 'Your next step' }).contains(prompt)).toBe(true)
    expect(screen.getAllByRole('article').some((card) => card.contains(prompt))).toBe(false) // not inside a step
    expect(document.activeElement).toBe(prompt) // keyboard focus is on the new question
    expect(scrollIntoView).toHaveBeenCalledWith({ behavior: 'smooth', block: 'nearest' })
    delete (Element.prototype as { scrollIntoView?: unknown }).scrollIntoView
  })

  it('puts the open replay with its coral line in the coach on desktop, once, and sends the next line', () => {
    stubScreen(true)
    const base = sampleViews('english').replay
    const move = moveOf({ id: 'replay-2', type: 'REPLAY', input: 'lines', text: 'Try that line again. Write your next line.', actions: ['dont_know', 'stop'] })
    const wrong = { line_id: 'T2', text: 'x = 0 or x = −6', note: "This line doesn't follow from the one above.", hint: 'Start from the line above.', visual: null }
    const view: StudentView = { ...base, session_id: 'test', pending_move: { id: 'replay-2', type: 'REPLAY', target_node: 'n1' }, move, wrong_line: wrong }
    const { live, sendEvent } = fakeLiveSession(view)
    renderSession(live)
    const coach = screen.getByRole('complementary', { name: 'Your next step' })
    expect(within(coach).getByText('Oops, so close! This line slipped.')).toBeTruthy()
    expect(screen.getAllByText('Oops, so close! This line slipped.')).toHaveLength(1) // not repeated in the map
    fireEvent.change(within(coach).getByLabelText('Your next line'), { target: { value: 'x = 0 or x = 6' } })
    fireEvent.click(within(coach).getByRole('button', { name: 'Add' }))
    expect(sendEvent).toHaveBeenCalledWith(view.version, 'replay-2', { type: 'REPLAY_LINE_ADDED', payload: { text: 'x = 0 or x = 6' } })
  })

  it('makes every control on the map page do what it says', async () => {
    stubScreen(true)
    const created = vi.fn(() => 'blob:page')
    Object.assign(URL, { createObjectURL: created, revokeObjectURL: vi.fn() }) // jsdom has no object URLs
    const base = sampleViews('english').map
    const nodes = (base.graph?.nodes ?? []).map((node) => ({ ...node, ask: null }))
    const probe = moveOf({
      id: 'probe-1',
      type: 'PROBE',
      input: 'choice',
      text: 'What could x be?',
      target_node: 'n2',
      options: [{ id: 'zero', label: 'x could be 0' }],
      actions: ['skip', 'another_way', 'stop'],
    })
    const view: StudentView = { ...base, session_id: 'test', graph: { revision: 1, nodes }, move: probe }
    const { live, sendEvent } = fakeLiveSession(view)
    renderSession(live, [new File(['photo'], 'page.jpg', { type: 'image/jpeg' })])

    // "How the AI decided" opens the drawer (its own heading appears beside the toggle).
    const toggle = await screen.findByRole('button', { name: 'How the AI decided' })
    fireEvent.click(toggle)
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
    expect(await screen.findByText('Decision records from this session, exactly as the server sends them.')).toBeTruthy()

    // "Hide notebook" hides the photo (open by default on desktop), and "See notebook" brings it back.
    expect(screen.getByAltText(/photo 1/i)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Hide notebook' }))
    expect(screen.queryByAltText(/photo 1/i)).toBeNull()
    expect(screen.getByRole('button', { name: 'See notebook' }).getAttribute('aria-expanded')).toBe('false')

    // Skip, Explain another way and Stop each send their own event for the open move.
    const coach = screen.getByRole('complementary', { name: 'Your next step' })
    const sent: [string, SessionEvent][] = [
      ['Skip', { type: 'SKIPPED', payload: {} }],
      ['Explain another way', { type: 'ANOTHER_WAY', payload: {} }],
      ['Stop here', { type: 'STOP_REQUESTED', payload: {} }],
    ]
    for (const [label, event] of sent) {
      const button = within(coach).getByRole('button', { name: label })
      await waitFor(() => expect(button.getAttribute('aria-disabled')).toBeNull()) // the last send has finished
      fireEvent.click(button)
      await waitFor(() => expect(sendEvent).toHaveBeenLastCalledWith(view.version, 'probe-1', event))
    }
    cleanup()

    // While the cards ask, Stop sits in the top bar and goes with an open card question.
    const asking = fakeLiveSession(mapView())
    renderSession(asking.live)
    fireEvent.click(screen.getByRole('button', { name: 'Stop here' }))
    expect(asking.sendEvent).toHaveBeenCalledWith(mapView().version, 'n1-intent-1', { type: 'STOP_REQUESTED', payload: {} })
  })
})
