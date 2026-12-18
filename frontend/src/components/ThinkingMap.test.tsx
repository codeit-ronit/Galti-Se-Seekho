/**
 * Tests for the Thinking Map: each step card renders with its working and its three replies, a reply is sent as that
 * card's event, and with Hinglish chosen the card question and replies are in Hinglish. UI redesign B: a confirmed step
 * that holds gets the green tick (and no other step does); a typed line that doesn't hold is coral with its tagline,
 * explanation and hint right under it, and the field for the next line follows in the same block; a complete replay
 * turns the whole block green with "Fixed it!". Pre-freeze fix: a line that holds but is not an answer yet stays
 * green and says "True, but not there yet!" in indigo with the note and one hint, then the field; a margin line has a
 * small "Margin" tag before it and wraps rather than scrolls.
 * Part of: UI tests (Vitest, Testing Library, jsdom). Talks to components/ThinkingMap.tsx, fixtures/sampleViews.ts and
 * i18n.ts; no network.
 */
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Language, NodeView, SessionEvent, StudentView, WrongLine } from '../api'
import { sampleViews } from '../fixtures/sampleViews'
import { LanguageContext } from '../i18n'
import ThinkingMap from './ThinkingMap'

/** jsdom has no matchMedia, which the map asks whether the screen is desktop-wide. Here it is a phone. */
function stubPhoneScreen() {
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    writable: true,
    value: (query: string) => ({ matches: false, media: query, addEventListener: () => {}, removeEventListener: () => {} }),
  })
}

/** Renders the sample map in one language; returns the event handler, which accepts nothing. */
function renderMap(language: Language) {
  const onEvent = vi.fn(async (_moveId: string, _event: SessionEvent): Promise<StudentView | null> => null)
  render(
    <LanguageContext value={language}>
      <ThinkingMap view={sampleViews(language).map} busy={false} sample onEvent={onEvent} />
    </LanguageContext>,
  )
  return onEvent
}

/** A typed line on the replay branch, from the last safe step. */
function typedLine(id: string, lineId: string, text: string, status: NodeView['status']): NodeView {
  return { id, branch: 'replay', title: null, lines: [{ id: lineId, text, mark: 'typed' }], source_ids: [lineId], depends_on: ['n1'], intent: null, status, ask: null }
}

/** Renders a view of the map in English. */
function renderView(view: StudentView) {
  const onEvent = vi.fn(async (_moveId: string, _event: SessionEvent): Promise<StudentView | null> => null)
  render(
    <LanguageContext value="english">
      <ThinkingMap view={view} busy={false} sample={false} onEvent={onEvent} />
    </LanguageContext>,
  )
}

/** The sample replay view with these typed lines, the open replay move or none, a wrong line and the solved flag. */
function replayView(typed: NodeView[], open: boolean, wrong: WrongLine | null, solved: boolean): StudentView {
  const base = sampleViews('english').replay
  const nodes = [...(base.graph?.nodes ?? []), ...typed]
  return { ...base, graph: { revision: 1, nodes }, pending_move: open ? base.pending_move : null, wrong_line: wrong, replay_solved: solved }
}

beforeEach(stubPhoneScreen)
afterEach(cleanup)

describe('ThinkingMap', () => {
  it('renders each step card with its working and three replies', () => {
    renderMap('english')
    const cards = screen.getAllByRole('article')
    expect(cards.map((card) => within(card).getByRole('heading').textContent)).toEqual([
      'Step 1: Understand the question',
      'Step 2: Cancel a common factor',
      'Step 3: State the result',
    ])
    for (const card of cards) {
      expect(within(card).getByText('Does this describe your approach?')).toBeTruthy()
      expect(within(card).getAllByRole('button').map((button) => button.textContent)).toEqual([
        "That's my thinking",
        'Not quite',
        "I don't remember",
      ])
    }
    expect(within(cards[1]).getByText('Margin')).toBeTruthy()
    expect(screen.getByText('Crossed out')).toBeTruthy() // kept as evidence, off the main route
  })

  it("sends a reply as that card's event", () => {
    const onEvent = renderMap('english')
    const first = screen.getAllByRole('article')[0]
    fireEvent.click(within(first).getByRole('button', { name: "That's my thinking" }))
    expect(onEvent).toHaveBeenCalledWith('n1-intent-1', {
      type: 'INTENT_CONFIRMED',
      payload: { node_id: 'n1', intent_revision: 1 },
    })
  })

  it('asks and replies in Hinglish when Hinglish is chosen', () => {
    renderMap('hinglish')
    const first = screen.getAllByRole('article')[0]
    expect(within(first).getByText('Kya tumne aise hi socha tha?')).toBeTruthy()
    expect(within(first).getAllByRole('button').map((button) => button.textContent)).toEqual([
      'Haan, maine yahi socha',
      'Thoda alag tha',
      'Mujhe yaad nahi',
    ])
    expect(screen.queryByText('Does this describe your approach?')).toBeNull()
  })

  it('marks a confirmed step that holds with a green tick, and no other step', () => {
    const base = sampleViews('english').map
    const nodes = (base.graph?.nodes ?? []).map((node) =>
      node.id === 'n1' && node.intent !== null ? { ...node, ask: null, intent: { ...node.intent, status: 'confirmed' as const }, holds: true } : node,
    )
    renderView({ ...base, graph: { revision: 2, nodes } })
    const [first, second, third] = screen.getAllByRole('article')
    expect(within(first).getByText('Holds')).toBeTruthy() // words beside the tick, never colour alone
    expect(first.querySelector('path.animate-tick')).not.toBeNull() // the tick is drawn in
    expect(first.className).toContain('border-repair') // the light green border
    for (const card of [second, third]) expect(within(card).queryByText('Holds')).toBeNull() // still asking: not confirmed
  })

  it('shows a coral line with its tagline, explanation and hint, then the field for the next line in the same block', () => {
    const wrong: WrongLine = {
      line_id: 'T2',
      text: 'x = 0 or x = −6',
      note: "This line doesn't follow from the one above.",
      hint: 'Start from the line above and take one small step at a time.',
      visual: null,
    }
    // The line that slipped is no longer on the new route: it is shown last, from wrong_line, with the field below it.
    renderView(replayView([typedLine('r1', 'T1', 'x(x − 6) = 0', 'verified')], true, wrong, false))
    const block = screen.getByRole('region', { name: 'Try again from here' })
    const [kept, slipped] = within(block).getAllByRole('listitem')
    expect(within(kept).getByText('Holds')).toBeTruthy()
    expect(within(slipped).getByText('Oops, so close! This line slipped.')).toBeTruthy()
    expect(within(slipped).getByText("This line doesn't follow from the one above.")).toBeTruthy()
    expect(within(slipped).getByText('Start from the line above and take one small step at a time.')).toBeTruthy()
    expect(slipped.firstElementChild?.className).toContain('border-wrong') // coral, with the icon and words above
    const field = within(block).getByLabelText('Your next line')
    expect(slipped.compareDocumentPosition(field) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy() // asked again, below
    cleanup()

    // A line that repeats the rule stays on the route, coral, with the named step's explanation and no hint.
    const named: WrongLine = { line_id: 'T2', text: 'x = 6', note: 'Dividing both sides by x is not allowed for every x.', hint: null, visual: null }
    renderView(replayView([typedLine('r1', 'T1', 'x² − 6x = 0', 'verified'), typedLine('r2', 'T2', 'x = 6', 'does_not_hold')], false, named, false))
    const items = within(screen.getByRole('region', { name: 'Try again from here' })).getAllByRole('listitem')
    expect(items).toHaveLength(2)
    expect(within(items[1]).getByText('Oops, so close! This line slipped.')).toBeTruthy()
    expect(within(items[1]).getByText(named.note)).toBeTruthy()
    expect(within(items[1]).queryByText('Hint')).toBeNull()
  })

  it('keeps a true but unfinished line green, says it is not there yet with one hint, and asks for the next line', () => {
    const unfinished: WrongLine = {
      line_id: 'T2',
      text: 'x = √(6x)',
      note: "This line is true, but x is still on both sides, so it doesn't get you closer to the answer.",
      hint: 'Bring every term to one side, then factorise: that way no solution is lost.',
      visual: null,
    }
    const lines = [typedLine('r1', 'T1', 'x² = 6x', 'verified'), typedLine('r2', 'T2', 'x = √(6x)', 'verified')]
    renderView({ ...replayView(lines, true, null, false), unfinished_line: unfinished })
    const block = screen.getByRole('region', { name: 'Try again from here' })
    const items = within(block).getAllByRole('listitem')
    expect(items).toHaveLength(2)
    const last = items[1]
    expect(within(last).getByText('Holds')).toBeTruthy() // it holds: green, with its words
    expect(last.firstElementChild?.className).toContain('border-repair')
    expect(within(last).getByText('True, but not there yet!').className).toContain('text-action') // indigo, not coral
    expect(within(last).getByText(unfinished.note)).toBeTruthy()
    expect(within(last).getByText(unfinished.hint ?? '')).toBeTruthy()
    expect(within(items[0]).queryByText('True, but not there yet!')).toBeNull()
    expect(screen.queryByText('Oops, so close! This line slipped.')).toBeNull()
    const field = within(block).getByLabelText('Your next line')
    expect(last.compareDocumentPosition(field) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy() // the next line, below
  })

  it('shows a margin line with a small Margin tag before it, wrapping rather than scrolling', () => {
    renderMap('english')
    const tag = within(screen.getAllByRole('article')[1]).getByText('Margin')
    expect(tag.className).toContain('chip')
    const line = tag.nextElementSibling
    expect(line?.className).toContain('whitespace-normal')
    expect(line?.className).not.toContain('whitespace-nowrap')
  })

  it('turns the whole replay block green with "Fixed it!" when the replay is complete', () => {
    const lines = [typedLine('r1', 'T1', 'x(x − 6) = 0', 'verified'), typedLine('r2', 'T2', 'x = 0 or x = 6', 'verified')]
    renderView(replayView(lines, false, null, true))
    const block = screen.getByRole('region', { name: 'Fixed it!' })
    expect(block.className).toContain('bg-repair-soft')
    expect(within(block).getAllByText('Holds')).toHaveLength(2)
    expect(screen.queryByRole('region', { name: 'Try again from here' })).toBeNull()
    expect(screen.queryByText('Oops, so close! This line slipped.')).toBeNull()
  })
})
