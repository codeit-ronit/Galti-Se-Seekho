/**
 * Tests for the visuals: each representation's payload, exactly as written in backend/data/misconceptions.yaml
 * (`visual` under representations:), draws a figure with its text alternative; a bare {kind} draws nothing.
 * Part of: UI tests (Vitest, Testing Library, jsdom). Talks to components/Visuals.tsx and i18n.ts; no network.
 */
import { cleanup, render } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { LanguageContext } from '../i18n'
import Visual from './Visuals'

/** Each library payload (copied from misconceptions.yaml) and the English text alternative it must carry. */
const CASES: { name: string; payload: Record<string, unknown>; caption: string }[] = [
  {
    name: 'zero_groups',
    payload: { kind: 'zero_groups', rows: [{ label: 'A', boxes: 5, each: 0 }, { label: 'B', boxes: 7, each: 0 }] },
    caption: 'Row A: 5 empty boxes. Row B: 7 empty boxes.',
  },
  {
    name: 'zero_product_cards',
    payload: { kind: 'zero_product', factors: ['k', 'k − 2'], product: 0 },
    caption: 'k × k − 2 multiplied together make 0.',
  },
  {
    name: 'signed_number_line',
    payload: {
      kind: 'signed_number_line',
      min: -12,
      max: 12,
      marks: [{ at: 0 }, { at: -9 }],
      hops: [
        { from: 0, to: -3 },
        { from: -3, to: -6 },
        { from: -6, to: -9 },
      ],
    },
    caption: 'A number line from −12 to 12. Marked: 0, −9. A jump from 0 to −3. A jump from −3 to −6. A jump from −6 to −9.',
  },
  {
    name: 'area_square',
    payload: { kind: 'area_square', side: [2, 3], cells: [['2 × 2', '2 × 3'], ['2 × 3', '3 × 3']] },
    caption: 'A square with side 2 + 3, cut into four parts: 2 × 2, 2 × 3, 2 × 3, 3 × 3.',
  },
  {
    name: 'balance',
    payload: { kind: 'balance', left: { boxes: 2, marbles: 3 }, right: { marbles: 9 } },
    caption: 'A level balance: 2 boxes and 3 marbles on one side, 9 marbles on the other.',
  },
  {
    name: 'number_line_hops',
    payload: { kind: 'number_line_hops', terms: [10, 7, 4], step: 'd' },
    caption: 'The terms 10, 7, 4, each a jump of d from the last.',
  },
  {
    name: 'sample_space_grid',
    payload: { kind: 'sample_space_grid', outcomes: [1, 2, 3, 4, 5, 6], marked: [2, 4, 6], columns: 6 },
    caption: 'All 6 outcomes: 1, 2, 3, 4, 5, 6. Marked: 2, 4, 6.',
  },
  {
    name: 'compare_squares',
    payload: { kind: 'compare_squares', inputs: [-4, -2, 2, 4], target: 16 },
    caption: 'The numbers −4, −2, 2, 4, each to be squared and compared with 16.',
  },
]

afterEach(cleanup)

describe('Visual', () => {
  it('draws each library payload with its text alternative, and nothing for a bare kind', () => {
    for (const { name, payload, caption } of CASES) {
      const { container, unmount } = render(
        <LanguageContext value="english">
          <Visual payload={payload} />
        </LanguageContext>,
      )
      const drawing = container.querySelector('figure > [aria-hidden="true"]')
      expect(drawing?.childElementCount ?? 0, name).toBeGreaterThan(0)
      expect(container.querySelector('figcaption')?.textContent, name).toBe(caption)

      if (name === 'number_line_hops') {
        // Placed by value: 10, 7, 4 run right to left, so the hops point left (d is negative).
        const xs = Array.from(container.querySelectorAll('circle'), (dot) => Number(dot.getAttribute('cx')))
        expect(xs[0], name).toBeGreaterThan(xs[1])
        expect(xs[1], name).toBeGreaterThan(xs[2])
      }
      if (name === 'balance') {
        // Drawn as objects: 2 boxes and 3 marbles against 9 marbles, with no words on the pans.
        expect(drawing?.querySelectorAll('.rounded-chip').length, name).toBe(2)
        expect(drawing?.querySelectorAll('.rounded-pill').length, name).toBe(12)
      }
      unmount()
    }

    const { container } = render(
      <LanguageContext value="english">
        <Visual payload={{ kind: 'zero_groups' }} />
      </LanguageContext>,
    )
    expect(container.querySelector('figure')).toBeNull()
  })
})
