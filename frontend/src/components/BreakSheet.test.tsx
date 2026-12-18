/**
 * Tests for the Breaking Point sheet: each move renders and sends the right event, the actions send theirs, and
 * showing the full answer always needs a separate confirmation. M6 part 3: the Find it -> Why -> Fix it indicator
 * follows the move, and a revealed turning point opens with "Caught it! This is where it slipped.", the last safe step, the
 * exact step and the server's note on the last answer. Pre-freeze fix: the last safe step sits above the student's
 * step (stacked), and a margin line shows a small "Margin" tag before it. Dead-click fix: Check right after typing in
 * a faded twin's blank sends, and the blank keeps its symbol bar when Check takes focus.
 * Part of: UI tests (Vitest, Testing Library, jsdom). Talks to components/BreakSheet.tsx with hand-made moves in the
 * shape backend/app/tutor.py sends (MoveView); no network.
 */
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { MoveView, NodeView, SessionEvent, StudentView } from '../api'
import { LanguageContext } from '../i18n'
import BreakSheet from './BreakSheet'

/** A move with defaults for everything the test does not set. */
function moveOf(fields: Partial<MoveView> & Pick<MoveView, 'type' | 'input' | 'text'>): MoveView {
  return { id: 'm1', target_node: null, options: [], nodes: [], visual: null, twin: null, actions: [], ...fields }
}

/** Renders the sheet inline (as on desktop) for one move; returns the send handler. */
function renderSheet(move: MoveView) {
  const onSend = vi.fn(async (_event: SessionEvent): Promise<StudentView | null> => null)
  render(
    <LanguageContext value="english">
      <BreakSheet move={move} mode="inline" anchor={null} context={null} busy={false} status={null} onSend={onSend} onClose={() => {}} />
    </LanguageContext>,
  )
  return onSend
}

/** Types into a field found by its label. */
function type(label: string, text: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value: text } })
}

const PROBE_OPTIONS = [
  { id: 'zero', label: 'x could be 0' },
  { id: 'no_value', label: 'x has no value yet' },
  { id: 'not_sure', label: 'Not sure' },
  { id: 'something_else', label: 'Something else' },
]

afterEach(cleanup)

describe('BreakSheet moves', () => {
  it('CONFIDENCE sends a level, or null for skip', () => {
    const onSend = renderSheet(moveOf({ type: 'CONFIDENCE', input: 'confidence', text: 'How sure do you feel?', actions: ['stop'] }))
    fireEvent.click(screen.getByRole('button', { name: '3 out of 5' }))
    expect(onSend).toHaveBeenLastCalledWith({ type: 'CONFIDENCE_GIVEN', payload: { level: 3 } })
    fireEvent.click(screen.getByRole('button', { name: 'Skip' }))
    expect(onSend).toHaveBeenLastCalledWith({ type: 'CONFIDENCE_GIVEN', payload: { level: null } })
  })

  it('PROBE opens with the Breaking Point line and sends the chosen option, or "Something else" with words', () => {
    const onSend = renderSheet(moveOf({ type: 'PROBE', input: 'choice', text: 'What could x be here?', options: PROBE_OPTIONS }))
    expect(screen.getByRole('heading', { name: "Something changes here. Let's check what happened." })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'x could be 0' }))
    expect(onSend).toHaveBeenLastCalledWith({ type: 'OPTION_CHOSEN', payload: { option: 'zero' } })
    fireEvent.click(screen.getByRole('button', { name: 'Something else' }))
    type('In your words (optional)', 'it might be negative')
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))
    expect(onSend).toHaveBeenLastCalledWith({ type: 'OPTION_CHOSEN', payload: { option: 'something_else', text: 'it might be negative' } })
  })

  it('RUN_YOUR_RULE shows the counterexample one sentence at a time, then the options', () => {
    const options = [
      { id: 'still_true', label: 'It still works' },
      { id: 'not_sure', label: 'Not sure' },
    ]
    const text = 'Try your rule on 0 · 5 = 0 · 7. Divide both sides by 0. What do you get?'
    const onSend = renderSheet(moveOf({ type: 'RUN_YOUR_RULE', input: 'choice', text, options }))
    expect(screen.queryByText('Divide both sides by 0.')).toBeNull()
    expect(screen.queryByRole('button', { name: 'It still works' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    expect(screen.getByText('Divide both sides by 0.')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    fireEvent.click(screen.getByRole('button', { name: 'It still works' }))
    expect(onSend).toHaveBeenLastCalledWith({ type: 'OPTION_CHOSEN', payload: { option: 'still_true' } })
  })

  it('REPRESENT draws the visual with a text alternative and sends the option', () => {
    const visual = { kind: 'zero_groups', rows: [{ label: 'A', boxes: 5, each: 0 }] }
    const options = [{ id: 'both_zero', label: 'Both rows hold nothing' }]
    const onSend = renderSheet(moveOf({ type: 'REPRESENT', input: 'choice', text: 'Look at the rows.', options, visual }))
    expect(screen.getByRole('figure')).toBeTruthy()
    expect(screen.getByText('Row A: 5 empty boxes.')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Both rows hold nothing' }))
    expect(onSend).toHaveBeenLastCalledWith({ type: 'OPTION_CHOSEN', payload: { option: 'both_zero' } })
  })

  it('WORKED_TWIN shows the worked steps and Next acknowledges', () => {
    const twin = {
      id: 't1',
      kind: 'worked' as const,
      diagnostic: false,
      question_text: 'y^2 = 4y',
      steps: [{ text: 'y^2 - 4y = 0', rule: 'transpose', blank: false }],
    }
    const onSend = renderSheet(moveOf({ type: 'WORKED_TWIN', input: 'ack', text: 'Here is a similar one.', twin }))
    expect(screen.getByText('Step 1 · Move a term across')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    expect(onSend).toHaveBeenLastCalledWith({ type: 'ACKNOWLEDGED', payload: {} })
  })

  it('FADED_TWIN sends one line per blank', () => {
    const twin = {
      id: 't2',
      kind: 'faded' as const,
      diagnostic: false,
      question_text: 'y^2 = 4y',
      steps: [
        { text: 'y^2 - 4y = 0', rule: 'transpose', blank: false },
        { text: '', rule: 'factorise', blank: true },
      ],
    }
    const onSend = renderSheet(moveOf({ type: 'FADED_TWIN', input: 'lines', text: 'Fill in the missing step.', twin }))
    type('Fill in step 2 · Factorise', 'y(y - 4) = 0')
    fireEvent.click(screen.getByRole('button', { name: 'Check' }))
    expect(onSend).toHaveBeenLastCalledWith({ type: 'TWIN_ANSWERED', payload: { lines: ['y(y - 4) = 0'] } })
  })

  it('FADED_TWIN: Check right after typing sends, and the blank keeps its symbol bar when Check takes focus', () => {
    const twin = {
      id: 't3',
      kind: 'faded' as const,
      diagnostic: false,
      question_text: 'y^2 = 4y',
      steps: [
        { text: 'y^2 - 4y = 0', rule: 'transpose', blank: false },
        { text: '', rule: 'factorise', blank: true },
      ],
    }
    const onSend = renderSheet(moveOf({ type: 'FADED_TWIN', input: 'lines', text: 'Fill in the missing step.', twin }))
    const input = screen.getByLabelText('Fill in step 2 · Factorise') as HTMLInputElement
    input.focus()
    fireEvent.change(input, { target: { value: 'y(y - 4) = 0' } })
    const bar = within(input.parentElement?.parentElement as HTMLElement).getByRole('group', { name: 'Maths symbols' })
    expect(bar.className).not.toContain('hidden')
    // A mouse press takes focus from the blank; the bar must not fold away and move Check before the release.
    const check = screen.getByRole('button', { name: 'Check' })
    fireEvent.mouseDown(check)
    check.focus()
    expect(bar.className).not.toContain('hidden')
    fireEvent.mouseUp(check)
    fireEvent.click(check)
    expect(onSend).toHaveBeenCalledTimes(1)
    expect(onSend).toHaveBeenLastCalledWith({ type: 'TWIN_ANSWERED', payload: { lines: ['y(y - 4) = 0'] } })
  })

  it('EXPLAIN_WHY sends the words as typed', () => {
    const onSend = renderSheet(moveOf({ type: 'EXPLAIN_WHY', input: 'text', text: 'Why can you not divide by x?' }))
    fireEvent.change(screen.getByRole('textbox', { name: 'Why can you not divide by x?' }), { target: { value: 'x might be 0' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))
    expect(onSend).toHaveBeenLastCalledWith({ type: 'EXPLANATION_GIVEN', payload: { text: 'x might be 0' } })
  })

  it('TWIN sends the working lines and then the answer', () => {
    const twin = { id: 't3', kind: 'diagnostic' as const, diagnostic: true, question_text: 'z^2 = 3z', steps: [] }
    const onSend = renderSheet(moveOf({ type: 'TWIN', input: 'lines', text: 'Try this one.', twin }))
    type('Line 1', 'z(z - 3) = 0')
    type('Your answer', 'z = 0 or z = 3')
    fireEvent.click(screen.getByRole('button', { name: 'Check' }))
    expect(onSend).toHaveBeenLastCalledWith({ type: 'TWIN_ANSWERED', payload: { lines: ['z(z - 3) = 0', 'z = 0 or z = 3'] } })
  })

  it('sends each allowed action, and only those', () => {
    const onSend = renderSheet(
      moveOf({ type: 'PROBE', input: 'choice', text: 'What could x be?', options: PROBE_OPTIONS, actions: ['skip', 'stop', 'another_way', 'reveal'] }),
    )
    expect(screen.queryByRole('button', { name: "I don't know" })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Skip' }))
    expect(onSend).toHaveBeenLastCalledWith({ type: 'SKIPPED', payload: {} })
    fireEvent.click(screen.getByRole('button', { name: 'Explain another way' }))
    expect(onSend).toHaveBeenLastCalledWith({ type: 'ANOTHER_WAY', payload: {} })
    fireEvent.click(screen.getByRole('button', { name: 'Stop here' }))
    expect(onSend).toHaveBeenLastCalledWith({ type: 'STOP_REQUESTED', payload: {} })
  })
})

describe('showing the full answer', () => {
  it('the action only asks; it never confirms', () => {
    const onSend = renderSheet(moveOf({ type: 'PROBE', input: 'choice', text: 'What could x be?', options: PROBE_OPTIONS, actions: ['reveal'] }))
    fireEvent.click(screen.getByRole('button', { name: 'Show the full answer' }))
    expect(onSend).toHaveBeenCalledTimes(1)
    expect(onSend).toHaveBeenLastCalledWith({ type: 'REVEAL_REQUESTED', payload: {} })
  })

  it('choosing it from the offer is a choice, not a confirmation', () => {
    const options = [
      { id: 'continue', label: 'Keep going' },
      { id: 'stop', label: 'Stop here' },
      { id: 'show_solution', label: 'Show the solution' },
    ]
    const onSend = renderSheet(moveOf({ type: 'OFFER_CHOICE', input: 'choice', text: 'What would you like to do?', options }))
    fireEvent.click(screen.getByRole('button', { name: 'Show the solution' }))
    expect(onSend).toHaveBeenCalledTimes(1)
    expect(onSend).toHaveBeenLastCalledWith({ type: 'OPTION_CHOSEN', payload: { option: 'show_solution' } })
  })

  it('the separate confirmation sends REVEAL_CONFIRMED, or REVEAL_CANCELLED to keep trying', () => {
    const options = [
      { id: 'show_solution', label: 'Yes, show it' },
      { id: 'keep_trying', label: 'Keep trying' },
    ]
    const onSend = renderSheet(moveOf({ type: 'OFFER_CHOICE', input: 'choice', text: 'Show the full answer?', options }))
    fireEvent.click(screen.getByRole('button', { name: 'Keep trying' }))
    expect(onSend).toHaveBeenLastCalledWith({ type: 'REVEAL_CANCELLED', payload: {} })
    fireEvent.click(screen.getByRole('button', { name: 'Yes, show it' }))
    expect(onSend).toHaveBeenLastCalledWith({ type: 'REVEAL_CONFIRMED', payload: {} })
  })
})

/** A map step with only what the sheet shows: its id and lines. */
function stepOf(id: string, text: string): NodeView {
  return { id, branch: 'original', title: null, lines: [{ id: `L-${id}`, text, mark: 'main' }], source_ids: [], depends_on: [], intent: null, status: null, ask: null }
}

/** A step's words without its decorative (aria-hidden) number. */
function spoken(item: HTMLElement): string {
  return (item.textContent ?? '').replace(/\d/g, '')
}

describe('BreakSheet as the Breaking Point (M6 part 3)', () => {
  it('shows the step indicator: Find it done, then Why for a probe and Fix it for a worked twin', () => {
    renderSheet(moveOf({ type: 'PROBE', input: 'choice', text: 'What could x be here?', options: PROBE_OPTIONS }))
    let items = within(screen.getByRole('list', { name: 'Steps' })).getAllByRole('listitem')
    expect(items.map(spoken)).toEqual(['Find it, done', 'Why, now', 'Fix it'])
    expect(items[1].getAttribute('aria-current')).toBe('step')
    expect(items[0].getAttribute('aria-current')).toBeNull()
    cleanup()

    const twin = { id: 't1', kind: 'worked' as const, diagnostic: false, question_text: 'y^2 = 4y', steps: [{ text: 'y^2 - 4y = 0', rule: 'transpose', blank: false }] }
    renderSheet(moveOf({ type: 'WORKED_TWIN', input: 'ack', text: 'Here is a similar one.', twin }))
    items = within(screen.getByRole('list', { name: 'Steps' })).getAllByRole('listitem')
    expect(items[2].getAttribute('aria-current')).toBe('step')
    expect(items.map(spoken)).toEqual(['Find it, done', 'Why, done', 'Fix it, now'])
  })

  it('opens a revealed turning point with "Caught it! This is where it slipped.", both steps and the note on the answer', () => {
    const move = moveOf({ type: 'PROBE', input: 'choice', text: 'What could x be here?', target_node: 'n2', options: PROBE_OPTIONS })
    render(
      <LanguageContext value="english">
        <BreakSheet
          move={move}
          mode="inline"
          anchor={stepOf('n2', 'x = 6')}
          context={null}
          lastSafe={stepOf('n1', 'x² = 6x')}
          marked
          feedback="That answer fits the step as you wrote it."
          busy={false}
          status={null}
          onSend={async () => null}
          onClose={() => {}}
        />
      </LanguageContext>,
    )
    expect(screen.getByText('Caught it! This is where it slipped.')).toBeTruthy()
    expect(screen.getByRole('heading', { name: "Something changes here. Let's check what happened." })).toBeTruthy()
    expect(screen.getByText('Last safe step')).toBeTruthy()
    expect(screen.getByText('Your step')).toBeTruthy()
    expect(screen.getByText('That answer fits the step as you wrote it.')).toBeTruthy()
  })

  it("stacks the last safe step above the student's step, with a Margin tag before a margin line", () => {
    const move = moveOf({ type: 'PROBE', input: 'choice', text: 'What could x be here?', target_node: 'n2', options: PROBE_OPTIONS })
    const anchor: NodeView = {
      ...stepOf('n2', 'x = 6'),
      lines: [
        { id: 'L-n2', text: 'x = 6', mark: 'main' },
        { id: 'M-n2', text: 'x² ÷ x = 6x ÷ x', mark: 'margin' },
      ],
    }
    render(
      <LanguageContext value="english">
        <BreakSheet
          move={move}
          mode="inline"
          anchor={anchor}
          context={null}
          lastSafe={stepOf('n1', 'x² = 6x')}
          marked
          feedback={null}
          busy={false}
          status={null}
          onSend={async () => null}
          onClose={() => {}}
        />
      </LanguageContext>,
    )
    const safe = screen.getByText('Last safe step').parentElement
    const mine = screen.getByText('Your step').parentElement
    expect(safe?.parentElement?.className).toContain('flex-col') // one above the other, each the panel's full width
    expect(safe?.parentElement?.className).not.toContain('grid-cols-2')
    expect(safe && mine && safe.compareDocumentPosition(mine) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    const tag = within(mine as HTMLElement).getByText('Margin')
    expect(tag.className).toContain('chip')
    expect(tag.nextElementSibling?.className).toContain('whitespace-normal') // wraps to fit, no sideways scroll
  })

  it('stays neutral without a revealed turning point: no "Caught it!" line', () => {
    renderSheet(moveOf({ type: 'PROBE', input: 'choice', text: 'What could x be here?', options: PROBE_OPTIONS }))
    expect(screen.queryByText('Caught it! This is where it slipped.')).toBeNull()
  })
})
