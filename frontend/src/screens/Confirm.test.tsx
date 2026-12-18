/**
 * Tests for the Confirm screen: "That isn't what I wrote", "I just spotted a maths mistake" and "I can't read this"
 * stay separate choices with separate results (a corrected transcription, a new version beside the written line, and
 * an unreadable line) in the confirmation that is sent; in edit mode every line shows the three as separate buttons;
 * the card's sections (working, crossed-out tag, rough work) and the hard-to-read block.
 * Part of: UI tests (Vitest, Testing Library, jsdom). Talks to screens/Confirm.tsx and i18n.ts; no network, no photo.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { EvidenceConfirmation, ReadLine, UploadReply } from '../api'
import { LanguageContext } from '../i18n'
import Confirm from './Confirm'

/** A line as the reader returns it: main working of question Q1 unless a kind is given, nothing unsure. */
function readLine(id: string, text: string, kind: ReadLine['kind'] = 'main', critical = false): ReadLine {
  return { id, text, kind, photo: 0, question: 'Q1', marks: [], unclear: critical ? ['6'] : [], critical }
}

const READING: UploadReply = {
  view: { session_id: 'test', version: 1, phase: 'CONFIRM_EVIDENCE', question: null, graph: null, pending_move: null },
  outcome: 'read',
  photos: [{ index: 0, tips: [] }],
  questions: [{ id: 'Q1', text: 'Solve x² = 6x', unclear: [], critical: false }],
  lines: [readLine('L1', 'x² = 6x'), readLine('L2', 'x = 6'), readLine('L3', 'x = 0')],
}

/** The confirm screen in English. */
function renderConfirm(reading: UploadReply, onConfirm = vi.fn(async (_confirmation: EvidenceConfirmation) => {})) {
  render(
    <LanguageContext value="english">
      <Confirm reading={reading} photos={[]} onConfirm={onConfirm} onBack={() => {}} />
    </LanguageContext>,
  )
  return onConfirm
}

/** The labels of the buttons in one line's group, in order. */
function actionsOf(line: string): (string | null)[] {
  return within(screen.getByRole('group', { name: line }))
    .getAllByRole('button')
    .map((button) => button.textContent)
}

const ACTIONS = ["That isn't what I wrote", 'I just spotted a maths mistake', "I can't read this"]

afterEach(cleanup)

describe('Confirm', () => {
  it('in edit mode, every line keeps its three actions as separate buttons', () => {
    renderConfirm(READING)

    // Reading mode: the transcription only, no line actions.
    expect(screen.queryByRole('group', { name: 'Line 1' })).toBeNull()
    expect(screen.queryByRole('button', { name: "That isn't what I wrote" })).toBeNull()

    // Edit: each line has its own group with the three actions, distinct and in the same order.
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }))
    expect(actionsOf('Line 1')).toEqual(ACTIONS)
    expect(actionsOf('Line 2')).toEqual(ACTIONS)
    expect(actionsOf('Line 3')).toEqual(ACTIONS)

    // Done: back to reading.
    fireEvent.click(screen.getByRole('button', { name: 'Done' }))
    expect(screen.queryByRole('group', { name: 'Line 1' })).toBeNull()
  })

  it('keeps a transcription correction, a maths repair and an unreadable line separate', async () => {
    const onConfirm = renderConfirm(READING)
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }))

    // Line 1: "That isn't what I wrote" changes the transcription itself.
    fireEvent.click(within(screen.getByRole('group', { name: 'Line 1' })).getByRole('button', { name: "That isn't what I wrote" }))
    fireEvent.change(screen.getByLabelText('What I wrote'), { target: { value: 'x² = 5x' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(screen.queryByLabelText('What I wrote')).toBeNull())

    // Line 2: "I just spotted a maths mistake" adds a new version; the written line stays.
    fireEvent.click(within(screen.getByRole('group', { name: 'Line 2' })).getByRole('button', { name: 'I just spotted a maths mistake' }))
    fireEvent.change(screen.getByLabelText('My new version'), { target: { value: 'x = 0 or x = 6' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add' }))
    await waitFor(() => expect(screen.queryByLabelText('My new version')).toBeNull())

    // Line 3: "I can't read this" keeps the line and marks it unreadable.
    fireEvent.click(within(screen.getByRole('group', { name: 'Line 3' })).getByRole('button', { name: "I can't read this" }))
    expect(screen.getByText("Can't read this. It won't be checked.")).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Check my working' }))
    await waitFor(() => expect(onConfirm).toHaveBeenCalledTimes(1))
    expect(onConfirm.mock.calls[0][0]).toEqual({
      question: 'Solve x² = 6x',
      question_source: 'Q1',
      lines: [
        { source: 'L1', text: 'x² = 5x', kind: 'main', unreadable: false, repair: null },
        { source: 'L2', text: 'x = 6', kind: 'main', unreadable: false, repair: 'x = 0 or x = 6' },
        { source: 'L3', text: 'x = 0', kind: 'main', unreadable: true, repair: null },
      ],
    })
  })

  it('shows working, crossed-out work and rough work in their sections, and waits for a hard-to-read line', () => {
    const reading: UploadReply = {
      ...READING,
      lines: [
        readLine('L1', 'x² = 6x'),
        readLine('L2', 'x = 5', 'crossed_out'),
        readLine('L3', 'x = 6', 'main', true),
        readLine('L4', '6 × 6 = 36', 'margin'),
      ],
    }
    renderConfirm(reading)

    expect(screen.getByText('Your working')).toBeTruthy()
    expect(screen.getByText('Crossed out')).toBeTruthy() // the struck line's tag
    expect(screen.getByText('Rough work / margin')).toBeTruthy()

    // A hard-to-read line blocks "Check my working" until it is kept or changed.
    const check = screen.getByRole('button', { name: 'Check my working' }) as HTMLButtonElement
    expect(check.disabled).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: "It's right" }))
    expect(check.disabled).toBe(false)
  })
})
