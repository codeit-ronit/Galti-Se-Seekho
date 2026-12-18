/**
 * Tests for the Thinking Diff: the "My original / My revised / Compare" toggle shows the chosen side. Pre-freeze fix:
 * a new line that holds says "Verified" only when the fix is solved, else "Holds".
 * Part of: UI tests (Vitest, Testing Library, jsdom). Talks to components/ThinkingDiff.tsx with the sample replay map
 * (fixtures/sampleViews.ts) plus two typed lines; no network.
 */
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import type { CardDiff, NodeView } from '../api'
import { sampleViews } from '../fixtures/sampleViews'
import { LanguageContext } from '../i18n'
import ThinkingDiff from './ThinkingDiff'

/** A typed line on the new route. */
function typed(id: string, text: string, status: NodeView['status']): NodeView {
  return {
    id,
    branch: 'replay',
    title: null,
    lines: [{ id: id.toUpperCase(), text, mark: 'typed' }],
    source_ids: [],
    depends_on: ['n1'],
    intent: null,
    status,
    ask: null,
  }
}

const NODES: NodeView[] = [
  ...(sampleViews('english').replay.graph?.nodes ?? []),
  typed('r1', 'x(x − 6) = 0', 'verified'),
  typed('r2', 'x = 0 or x = 6', 'not_checked'),
]

const DIFF: CardDiff = {
  original: ['x² = 6x', 'x² − 6x = 0', '÷x both sides', 'x = 6'],
  revised: ['x(x − 6) = 0', 'x = 0 or x = 6'],
  turning_point: 'n2',
  last_safe: 'n1',
}

afterEach(cleanup)

describe('ThinkingDiff', () => {
  it('switches between my original, my revised and compare', () => {
    render(
      <LanguageContext value="english">
        <ThinkingDiff diff={DIFF} nodes={NODES} solved />
      </LanguageContext>,
    )

    // Compare by default: the kept step once, then the original from the turn beside the new lines.
    expect((screen.getByRole('radio', { name: 'Compare' }) as HTMLInputElement).checked).toBe(true)
    expect(screen.getByRole('heading', { name: 'Kept' })).toBeTruthy()
    expect(screen.getByText('Turning point')).toBeTruthy()
    expect(screen.getByText('Verified')).toBeTruthy()

    fireEvent.click(screen.getByRole('radio', { name: 'My original' }))
    expect(screen.getByText('Last safe step')).toBeTruthy()
    expect(screen.getByText('Turning point')).toBeTruthy()
    expect(screen.getByText('Based on earlier result')).toBeTruthy()
    expect(screen.queryByText('Verified')).toBeNull()
    expect(screen.queryByRole('heading', { name: 'Kept' })).toBeNull()

    fireEvent.click(screen.getByRole('radio', { name: 'My revised' }))
    expect(screen.getByText('Verified')).toBeTruthy()
    expect(screen.getByText('New')).toBeTruthy()
    expect(screen.queryByText('Turning point')).toBeNull()
  })

  it('says "Holds", not "Verified", for a line that holds while the fix is not solved', () => {
    render(
      <LanguageContext value="english">
        <ThinkingDiff diff={DIFF} nodes={NODES} solved={false} />
      </LanguageContext>,
    )
    expect(screen.getByText('Holds')).toBeTruthy()
    expect(screen.queryByText('Verified')).toBeNull()
    fireEvent.click(screen.getByRole('radio', { name: 'My revised' }))
    expect(screen.getByText('Holds')).toBeTruthy()
    expect(screen.queryByText('Verified')).toBeNull()
  })
})
