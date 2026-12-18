/**
 * Tests for the Upload screen: no dead clicks. The Photos / Type it out switch shows the matching fields, "Check my
 * working" waits until there is something to check, and the development example opens the sample.
 * Part of: UI tests (Vitest, Testing Library, jsdom). Talks to screens/Upload.tsx and i18n.ts; nothing is sent.
 */
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createRef } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { LanguageContext } from '../i18n'
import Upload from './Upload'

afterEach(cleanup)

describe('Upload', () => {
  it('switches between photos and typing, waits for input, and opens the development example', () => {
    const onSeeSample = vi.fn()
    render(
      <LanguageContext value="english">
        <Upload
          language="english"
          onStart={() => {}}
          onRead={() => {}}
          onSeeSample={onSeeSample}
          continueRef={createRef<HTMLButtonElement>()}
          seeSampleRef={createRef<HTMLButtonElement>()}
        />
      </LanguageContext>,
    )

    // Photos first: the drop zone's picker, and nothing to check yet.
    expect(screen.getByLabelText(/Choose photos from gallery/)).toBeTruthy()
    const check = screen.getByRole('button', { name: 'Check my working' }) as HTMLButtonElement
    expect(check.disabled).toBe(true)

    // Type it out: the two fields; once both are filled, the button can be pressed.
    fireEvent.click(screen.getByRole('radio', { name: 'Type it out' }))
    expect(screen.queryByLabelText(/Choose photos from gallery/)).toBeNull()
    fireEvent.change(screen.getByLabelText('Question'), { target: { value: 'Solve x² = 6x' } })
    fireEvent.change(screen.getByLabelText('Your working, one step per line'), { target: { value: 'x = 6' } })
    expect(check.disabled).toBe(false)

    // The development example opens the sample session.
    fireEvent.click(screen.getByText('Open a development example'))
    fireEvent.click(screen.getByRole('button', { name: 'See a sample' }))
    expect(onSeeSample).toHaveBeenCalledTimes(1)
  })
})
