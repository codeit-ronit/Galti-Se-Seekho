/**
 * Tests for voice input: no microphone button where the browser has no speech recognition, and the button with its
 * disclosure where it has.
 * Part of: UI tests (Vitest, Testing Library, jsdom). Talks to components/VoiceInput.tsx and i18n.ts. jsdom has no
 * speech recognition of its own; one test adds a stand-in constructor, which is never started.
 */
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { LanguageContext } from '../i18n'
import VoiceInput from './VoiceInput'

/** Renders the voice input for an empty English answer. */
function renderVoice() {
  return render(
    <LanguageContext value="english">
      <VoiceInput value="" onChange={() => {}} maxLength={300} />
    </LanguageContext>,
  )
}

afterEach(() => {
  cleanup()
  delete (window as unknown as { webkitSpeechRecognition?: unknown }).webkitSpeechRecognition
})

describe('VoiceInput', () => {
  it('is hidden where the browser has no speech recognition', () => {
    const { container } = renderVoice()
    expect(screen.queryByRole('button')).toBeNull()
    expect(container.textContent).toBe('')
  })

  it('shows the microphone button and the disclosure where the browser has it', () => {
    Object.defineProperty(window, 'webkitSpeechRecognition', { configurable: true, writable: true, value: class {} })
    renderVoice()
    expect(screen.getByRole('button', { name: 'Speak' })).toBeTruthy()
    expect(screen.getByText("Speaking uses your browser's speech service, which may process the audio.")).toBeTruthy()
  })
})
