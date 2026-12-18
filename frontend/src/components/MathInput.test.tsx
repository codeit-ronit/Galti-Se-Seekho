/**
 * Tests for the maths preview and the symbol bar (M6 part 4): a square root is shown exactly as backend/app/parser.py
 * reads it, and the √ key types "√()" with the cursor inside the brackets.
 * Part of: UI tests (Vitest, Testing Library, jsdom). Talks to components/MathInput.tsx; KaTeX renders for real and the
 * tests read its MathML. No network.
 * The parser's readings (grammar: atom := "√" power, power := atom [superscript | "^" exponent]), checked with
 * parse_statement: "x = √6x" is x = √6·x, "x = √x²" is x = √(x²) (|x|), "x = √(6x)" is x = √(6x).
 * Dead-click fix: clicking Check (twin and practice answers) or Add (replay) right after typing sends the request, and
 * the field's symbol bar and preview stay as they were when focus leaves it for the button, so the button never moves
 * mid-click. jsdom has no layout, so "never moves" is checked as "nothing above the button changes on blur".
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { LanguageContext } from '../i18n'
import { MathInput, MathText, WorkingAnswer } from './MathInput'

afterEach(cleanup)

/** The MathML square root KaTeX drew for a line (the first one). */
function rootOf(text: string): Element {
  const { container } = render(<MathText text={text} />)
  const root = container.querySelector('msqrt')
  if (root === null) throw new Error('no square root drawn')
  return root
}

describe('square-root preview', () => {
  it('"x = √6x" puts only 6 under the root, with a dot before x, as the parser reads √6·x', () => {
    const root = rootOf('x = √6x')
    expect(root.textContent).toBe('6')
    expect(root.nextElementSibling?.textContent).toBe('⋅')
    expect(root.nextElementSibling?.nextElementSibling?.textContent).toBe('x')
  })

  it('"x = √x²" keeps the square under the root, as the parser reads √(x²)', () => {
    const root = rootOf('x = √x²')
    expect(root.querySelector('msup')).not.toBeNull()
    expect(root.textContent).toBe('x2')
  })

  it('"x = √(6x)" puts 6x under the root, as the parser reads √(6x)', () => {
    const root = rootOf('x = √(6x)')
    expect(root.textContent).toBe('6x')
    expect(root.nextElementSibling).toBeNull() // nothing multiplies the root from outside
  })
})

describe('symbol bar', () => {
  /** Renders a one-line maths field in English and returns its input. */
  function renderField(): HTMLInputElement {
    render(
      <LanguageContext value="english">
        <MathInput label="Your next line" submitLabel="Add" busy={false} onSubmit={async () => true} />
      </LanguageContext>,
    )
    return screen.getByLabelText('Your next line') as HTMLInputElement
  }

  it('the √ key types √() with the cursor inside the brackets', () => {
    const field = renderField()
    fireEvent.change(field, { target: { value: 'x = ' } })
    fireEvent.click(screen.getByRole('button', { name: 'Square root' }))
    expect(field.value).toBe('x = √()')
    expect(field.selectionStart).toBe('x = √('.length)
    expect(field.selectionEnd).toBe('x = √('.length)
  })

  it('the √ key puts a selection under the root, in brackets', () => {
    const field = renderField()
    fireEvent.change(field, { target: { value: 'x = 6x' } })
    field.setSelectionRange(4, 6)
    fireEvent.click(screen.getByRole('button', { name: 'Square root' }))
    expect(field.value).toBe('x = √(6x)')
    expect(field.selectionStart).toBe('x = √(6x)'.length)
  })
})

/** A field's input, symbol bar and preview, found by the field's label (the preview exists once there is text). */
function partsOf(label: string): { input: HTMLInputElement; bar: HTMLElement; preview: HTMLElement | null } {
  const input = screen.getByLabelText(label) as HTMLInputElement
  const box = input.parentElement?.parentElement as HTMLElement // the field's own box: label, input row, bar, preview
  const preview = box.querySelector<HTMLElement>('[aria-hidden="true"].text-math')
  return { input, bar: within(box).getByRole('group', { name: 'Maths symbols' }), preview }
}

/** How a field's bar and preview look now (their classes), to compare before and during a press. */
function looks(label: string): (string | null)[] {
  const { bar, preview } = partsOf(label)
  return [bar.className, preview?.className ?? null]
}

/** Types into a field the way a student does: the field takes focus first. */
function typeInto(label: string, text: string) {
  const { input } = partsOf(label)
  input.focus()
  fireEvent.change(input, { target: { value: text } })
}

/**
 * Clicks a button the way a mouse does: the press takes focus from the field, then the release clicks. `duringPress`
 * runs between the two, where a layout change would move the button away from the pointer.
 */
function pressAndRelease(button: HTMLElement, duringPress: () => void) {
  fireEvent.mouseDown(button)
  button.focus()
  duringPress()
  fireEvent.mouseUp(button)
  fireEvent.click(button)
}

describe('Check right after typing (dead-click fix)', () => {
  it('twin or practice answer: Check sends at once, and the answer keeps its bar and preview when Check takes focus', () => {
    const onSubmit = vi.fn(async (_lines: string[]) => undefined)
    render(
      <LanguageContext value="english">
        <WorkingAnswer busy={false} submitLabel="Check" maxLines={6} onSubmit={onSubmit} />
      </LanguageContext>,
    )
    typeInto('Line 1', 'y(y − 5) = 0')
    typeInto('Your answer', 'y = 0 or y = 5')
    const open = looks('Your answer')
    expect(open[0]).not.toContain('hidden') // open while typing, with its preview
    expect(open[1]).not.toBeNull()
    expect(open[1]).not.toContain('hidden')
    expect(looks('Line 1')[0]).toContain('hidden') // one open field at a time

    pressAndRelease(screen.getByRole('button', { name: 'Check' }), () => {
      expect(document.activeElement).not.toBe(partsOf('Your answer').input)
      expect(looks('Your answer')).toEqual(open) // nothing folds away on blur, so Check stays under the pointer
    })
    expect(onSubmit).toHaveBeenCalledTimes(1)
    expect(onSubmit).toHaveBeenCalledWith(['y(y − 5) = 0', 'y = 0 or y = 5'])
  })

  it('"Add a line" stays put while pressed after typing in a working line; the new line opens after the click', () => {
    render(
      <LanguageContext value="english">
        <WorkingAnswer busy={false} submitLabel="Check" maxLines={6} onSubmit={async () => undefined} />
      </LanguageContext>,
    )
    typeInto('Line 1', 'y² = 5y')
    const open = looks('Line 1')
    pressAndRelease(screen.getByRole('button', { name: 'Add a line' }), () => expect(looks('Line 1')).toEqual(open))
    expect(document.activeElement).toBe(partsOf('Line 2').input) // the click landed; the new line takes focus
  })

  it('replay: Add sends right after typing, and nothing above it changes on blur', async () => {
    const onSubmit = vi.fn(async (_text: string) => true)
    render(
      <LanguageContext value="english">
        <MathInput label="Your next line" submitLabel="Add" busy={false} onSubmit={onSubmit} />
      </LanguageContext>,
    )
    typeInto('Your next line', 'x(x − 6) = 0')
    const open = looks('Your next line')
    pressAndRelease(screen.getByRole('button', { name: 'Add' }), () => expect(looks('Your next line')).toEqual(open))
    expect(onSubmit).toHaveBeenCalledWith('x(x − 6) = 0')
    await waitFor(() => expect(partsOf('Your next line').input.value).toBe('')) // accepted: cleared after the click
  })
})
