/**
 * Tests for the card and next-day practice: the outcome is the headline; a section whose data is missing is left out
 * (and shows once the data is there); the practice question is saved only when the student asks, kept only in this
 * browser, and can be deleted; the next day it is answered and checked through POST /api/practice/check.
 * Pre-freeze fix: "How you fixed it" only when the fix is solved; new work that stopped short is "Your new working so
 * far", neutral, with "Holds" (not "Verified") on its lines that hold.
 * Part of: UI tests (Vitest, Testing Library, jsdom). Talks to screens/Card.tsx with a fake session client and a
 * stubbed fetch for the practice check; no network.
 */
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { CardView, NodeView, SessionClient } from '../api'
import { LanguageContext } from '../i18n'
import Card, { deletePractice, DuePractice, isDue, loadPractice, localDate, PRACTICE_KEY, savePractice } from './Card'

const CARD: CardView = {
  outcome: 'SOLVED_WITH_HELP',
  outcome_label: 'Solved with help',
  summary: {
    break_point: null,
    cause: 'Dividing by x hides the answer x = 0.',
    stayed_valid: [],
    repaired: [],
    assistance: 'Some hints',
    transfer: 'Not tried',
    open_issues: [],
    explanation: null,
    explanation_note: 'Not yet explained independently',
  },
  diff: { original: [], revised: [], turning_point: null, last_safe: null },
  practice: { id: 'p1', kind: 'practice', question_text: 'Solve y² = 5y' },
  revealed_answer: null,
}

/** A client whose only working call is the card. */
function fakeClient(card: CardView = CARD): SessionClient {
  return {
    mode: 'live',
    getView: async () => {
      throw new Error('not used')
    },
    sendEvent: async () => {
      throw new Error('not used')
    },
    getCard: async () => card,
    getInspector: async () => ({}),
    end: async () => undefined,
  }
}

/** Yesterday's local date. */
function yesterday(): string {
  const date = new Date()
  date.setDate(date.getDate() - 1)
  return localDate(date)
}

beforeEach(() => window.localStorage.clear())
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('practice storage', () => {
  it('saves, is due the next day, and deletes', () => {
    expect(savePractice('Solve y² = 5y', '2026-12-17')).toBe(true)
    const saved = loadPractice()
    expect(saved).toEqual({ question_text: 'Solve y² = 5y', saved_on: '2026-12-17' })
    expect(isDue(saved!, '2026-12-17')).toBe(false)
    expect(isDue(saved!, '2026-12-18')).toBe(true)
    expect(deletePractice()).toBe(true)
    expect(loadPractice()).toBeNull()
    expect(window.localStorage.getItem(PRACTICE_KEY)).toBeNull()
  })
})

describe('Card', () => {
  it('shows the outcome in plain words, saves practice only when asked, and deletes it', async () => {
    render(
      <LanguageContext value="english">
        <Card client={fakeClient()} heading="Here is your card." nodes={[]} onBack={() => {}} onEnded={() => {}} />
      </LanguageContext>,
    )
    expect(await screen.findByText('Solved with help')).toBeTruthy()
    expect(screen.getByText('Solved with help').tagName).toBe('H2') // the outcome is the headline
    expect(screen.getByText('Here is your card.')).toBeTruthy() // the closing words, under it
    expect(screen.getByText('Not yet explained independently')).toBeTruthy()
    expect(window.localStorage.getItem(PRACTICE_KEY)).toBeNull() // opt-in: nothing stored until asked

    fireEvent.click(screen.getByRole('button', { name: 'Save for tomorrow' }))
    expect(loadPractice()?.question_text).toBe('Solve y² = 5y')

    fireEvent.click(screen.getByRole('button', { name: 'Delete it' }))
    expect(window.localStorage.getItem(PRACTICE_KEY)).toBeNull()
    expect(screen.getByText('Deleted from this browser.')).toBeTruthy()
  })
})

describe('Card sections', () => {
  /** Renders the card and waits for it to load. */
  async function renderCard(card: CardView) {
    render(
      <LanguageContext value="english">
        <Card client={fakeClient(card)} heading="Here is your card." nodes={[]} onBack={() => {}} onEnded={() => {}} />
      </LanguageContext>,
    )
    await screen.findByText(card.outcome_label)
  }

  const TITLES = ["Why it doesn't work", 'What helped', 'How to avoid this next time', 'Try these', 'Where it slipped', 'How you fixed it']

  it('leaves out a section whose data is missing', async () => {
    await renderCard(CARD) // no why, help steps, tip, practice set, break or new working
    for (const title of TITLES) expect(screen.queryByText(title)).toBeNull()
    expect(screen.getByText('In your own words')).toBeTruthy() // its note is there, so it shows
  })

  it('shows each section once its data is there', async () => {
    await renderCard({
      ...CARD,
      summary: {
        ...CARD.summary,
        break_point: { node_id: 'n2', title: 'Divided both sides by x', lines: ['x = 6'], stage: 'Solving' },
        repaired: ['x(x − 6) = 0'],
        why: 'Dividing by x assumes x is not 0.',
        help_steps: [{ kind: 'counterexample', text: 'x = 0 also makes both sides equal.' }],
        avoid_tip: 'Factor instead of dividing by a variable.',
      },
      practice_set: [{ id: 'q1', kind: 'practice', question_text: 'Solve y² = 3y' }],
    })
    for (const title of TITLES) expect(screen.getByText(title)).toBeTruthy()
    expect(screen.getByText('Dividing by x assumes x is not 0.')).toBeTruthy()
    expect(screen.getByText('Testing your rule')).toBeTruthy() // the help step's kind, in words
    expect(screen.getByText('Factor instead of dividing by a variable.')).toBeTruthy()
  })

  it('calls new work "How you fixed it" only when solved; before that it is neutral and its lines say "Holds"', async () => {
    const typed = (id: string, text: string): NodeView => ({
      id,
      branch: 'replay',
      title: null,
      lines: [{ id: id.toUpperCase(), text, mark: 'typed' }],
      source_ids: [],
      depends_on: [],
      intent: null,
      status: 'verified',
      ask: null,
    })
    const nodes = [typed('r1', 'x² = 6x'), typed('r2', 'x = √(6x)')]
    const diff = { original: ['x² = 6x', 'x = 6'], revised: ['x² = 6x', 'x = √(6x)'], turning_point: null, last_safe: null }
    const show = async (card: CardView) => {
      render(
        <LanguageContext value="english">
          <Card client={fakeClient(card)} heading="Here is your card." nodes={nodes} onBack={() => {}} onEnded={() => {}} />
        </LanguageContext>,
      )
      await screen.findByText(card.outcome_label)
    }

    await show({ ...CARD, diff }) // stopped before the fix was solved: no repaired lines
    const heading = screen.getByRole('heading', { name: 'Your new working so far' })
    expect(screen.queryByText('How you fixed it')).toBeNull()
    expect(heading.closest('section.card')?.className).not.toContain('border-l-repair') // neutral, not green
    expect(screen.getAllByText('Holds')).toHaveLength(2)
    expect(screen.queryByText('Verified')).toBeNull()
    cleanup()

    await show({ ...CARD, diff, summary: { ...CARD.summary, repaired: diff.revised } }) // solved
    const fixed = screen.getByRole('heading', { name: 'How you fixed it' })
    expect(fixed.closest('section.card')?.className).toContain('border-l-repair')
    expect(screen.getAllByText('Verified')).toHaveLength(2)
    expect(screen.queryByText('Your new working so far')).toBeNull()
  })
})

describe('DuePractice', () => {
  it('shows nothing when no practice is saved', () => {
    render(
      <LanguageContext value="english">
        <DuePractice />
      </LanguageContext>,
    )
    expect(screen.queryByRole('button', { name: 'Delete it' })).toBeNull()
  })

  it('the next day, checks the answer through the practice route and can be deleted', async () => {
    savePractice('Solve y² = 5y', yesterday())
    const fetch = vi.fn(async () => new Response(JSON.stringify({ status: 'CORRECT', answer_only: false }), { status: 200 }))
    vi.stubGlobal('fetch', fetch)
    render(
      <LanguageContext value="english">
        <DuePractice />
      </LanguageContext>,
    )
    expect(screen.getByRole('heading', { name: 'Your practice question' })).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Line 1'), { target: { value: 'y(y − 5) = 0' } })
    fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: 'y = 0 or y = 5' } })
    fireEvent.click(screen.getByRole('button', { name: 'Check' }))
    expect(await screen.findByText('Checked: your answer and working hold.')).toBeTruthy()
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe('/api/practice/check')
    expect(JSON.parse(String(init.body))).toEqual({ question: 'Solve y² = 5y', lines: ['y(y − 5) = 0', 'y = 0 or y = 5'] })

    fireEvent.click(screen.getByRole('button', { name: 'Delete it' }))
    expect(window.localStorage.getItem(PRACTICE_KEY)).toBeNull()
    expect(screen.getByText('Deleted from this browser.')).toBeTruthy()
  })
})
