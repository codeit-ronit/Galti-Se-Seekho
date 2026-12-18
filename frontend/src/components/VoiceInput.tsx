/**
 * Voice input: a microphone button that adds what the student says to a free-text answer, using the browser's own
 * speech recognition (no library; our server never receives or records audio).
 * Part of: UI. Used by components/ThinkingMap.tsx beside the "What were you trying to do?" answer; talks to i18n.ts and
 * the browser's SpeechRecognition (webkitSpeechRecognition in Chrome and Safari).
 * Speech is optional and disclosed (IMPLEMENTATION.md 4.5 and 14):
 * - The button is hidden where the browser has no speech recognition; typing always works.
 * - A one-line note says the browser's speech service may process the audio.
 * - The words go into the answer field, never straight to the server: the student sees them, can edit them, or can
 *   undo them, and sending is a separate tap. Discard stops listening and keeps nothing.
 * Not offered for maths lines: speech does not give reliable notation.
 * Recognition language: en-IN for both Hinglish and English. An Indian English recogniser returns Latin script for
 * Hindi words too, matching the Latin-script Hinglish the app writes; hi-IN would return Devanagari.
 */
import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import type { Language } from '../api'
import { useLanguage, useT, type TextKey } from '../i18n'

/** The language the recogniser listens for, by UI language (see the header for why both are en-IN). */
export const RECOGNITION_LANG: Readonly<Record<Language, string>> = { hinglish: 'en-IN', english: 'en-IN' }

/** Longest one listen may run, so the button never stays on "Stop" if the browser does not end it. */
const MAX_LISTEN_MS = 30_000

// The parts of the Web Speech API used here; not every TypeScript DOM library declares it.
type RecognitionResult = { readonly isFinal: boolean; readonly [index: number]: { readonly transcript: string } }
type RecognitionEvent = { readonly results: { readonly length: number; readonly [index: number]: RecognitionResult } }
type Recognition = {
  lang: string
  interimResults: boolean
  continuous: boolean
  maxAlternatives: number
  onresult: ((event: RecognitionEvent) => void) | null
  onerror: ((event: { error: string }) => void) | null
  onend: (() => void) | null
  start(): void
  stop(): void
  abort(): void
}
type RecognitionConstructor = new () => Recognition

/** One listen: the recogniser, what it has heard for certain, and whether the student discarded it. */
type Listen = { recognition: Recognition; final: string; discarded: boolean; timer: number }

/** The browser's speech recogniser, or null where there is none (then no button is shown). */
export function speechRecognition(): RecognitionConstructor | null {
  if (typeof window === 'undefined') return null
  const speech = window as unknown as { SpeechRecognition?: RecognitionConstructor; webkitSpeechRecognition?: RecognitionConstructor }
  return speech.SpeechRecognition ?? speech.webkitSpeechRecognition ?? null
}

/** What to tell the student about a recognition error; nothing when they stopped it themselves. */
function errorText(code: string): TextKey | null {
  if (code === 'aborted') return null
  if (code === 'not-allowed' || code === 'service-not-allowed') return 'voice.blocked'
  if (code === 'no-speech') return 'voice.noSpeech'
  return 'voice.failed'
}

type VoiceInputProps = {
  /** The answer field's text; what is heard is added to the end of it. */
  value: string
  onChange: (text: string) => void
  maxLength: number
  disabled?: boolean
}

/** The microphone button, what it is hearing, and the disclosure. Renders nothing without browser speech recognition. */
export default function VoiceInput({ value, onChange, maxLength, disabled = false }: VoiceInputProps) {
  const t = useT()
  const language = useLanguage()
  const [supported] = useState(() => speechRecognition() !== null)
  const [listening, setListening] = useState(false)
  const [heard, setHeard] = useState('') // words so far, shown while listening
  const [message, setMessage] = useState<TextKey | null>(null)
  const [added, setAdded] = useState<{ before: string; after: string } | null>(null)
  const listenRef = useRef<Listen | null>(null)
  const valueRef = useRef(value)
  const noteId = useId()

  // The recogniser's callbacks run later, so they read the field's latest text from here.
  useEffect(() => {
    valueRef.current = value
  }, [value])

  // If the answer field goes away (the sheet closes), stop listening and keep nothing.
  useEffect(
    () => () => {
      const listen = listenRef.current
      if (listen) {
        listen.discarded = true
        listen.recognition.abort()
      }
    },
    [],
  )

  if (!supported) return null

  /** Starts listening. When the browser ends the listen, the final words are added to the answer. */
  function start() {
    const Recognizer = speechRecognition()
    if (Recognizer === null || disabled) return
    const recognition = new Recognizer()
    recognition.lang = RECOGNITION_LANG[language]
    recognition.interimResults = true
    recognition.continuous = false
    recognition.maxAlternatives = 1
    const listen: Listen = { recognition, final: '', discarded: false, timer: 0 }

    recognition.onresult = (event) => {
      let final = ''
      let interim = ''
      for (let index = 0; index < event.results.length; index++) {
        const result = event.results[index]
        if (result.isFinal) final += result[0].transcript
        else interim += result[0].transcript
      }
      listen.final = final
      setHeard(`${final}${interim}`.trim())
    }
    recognition.onerror = (event) => setMessage(errorText(event.error))
    recognition.onend = () => {
      window.clearTimeout(listen.timer)
      if (listenRef.current === listen) listenRef.current = null
      setListening(false)
      setHeard('')
      const words = listen.final.replace(/\s+/g, ' ').trim()
      if (listen.discarded || words === '') return
      const before = valueRef.current
      const after = (before.trim() === '' ? words : `${before.trimEnd()} ${words}`).slice(0, maxLength)
      onChange(after)
      setAdded({ before, after })
      setMessage('voice.added')
    }

    setMessage(null)
    setAdded(null)
    setHeard('')
    try {
      recognition.start()
    } catch {
      setMessage('voice.failed') // e.g. a listen already running elsewhere in the browser
      return
    }
    listenRef.current = listen
    listen.timer = window.setTimeout(() => recognition.stop(), MAX_LISTEN_MS)
    setListening(true)
  }

  /** Stops listening and keeps what was heard. */
  function stop() {
    listenRef.current?.recognition.stop()
  }

  /** Stops listening and keeps nothing. */
  function discard() {
    const listen = listenRef.current
    if (!listen) return
    listen.discarded = true
    listen.recognition.abort()
  }

  /** Puts the answer back as it was before the words were added. */
  function undo() {
    if (added === null) return
    onChange(added.before)
    setAdded(null)
    setMessage(null)
  }

  // Undo is offered only while the field still holds exactly what voice produced; after an edit, the edit wins.
  const canUndo = !listening && added !== null && value === added.after
  const status = listening ? t('voice.listening') : message !== null ? t(message) : ''

  return (
    <div className="mt-3 flex flex-col gap-1.5">
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={listening ? stop : start}
          disabled={disabled && !listening}
          aria-describedby={noteId}
          className="btn-quiet"
        >
          {listening ? <StopIcon /> : <MicIcon />}
          {listening ? t('voice.stop') : t('voice.speak')}
        </button>
        {listening && (
          <button type="button" onClick={discard} className="btn-quiet">
            {t('voice.discard')}
          </button>
        )}
        {canUndo && (
          <button type="button" onClick={undo} className="btn-quiet">
            {t('common.undo')}
          </button>
        )}
      </div>
      {/* Status is announced; the words being heard are shown but not announced, which would be noisy. */}
      <p aria-live="polite" className="text-small text-ink-muted">
        {status}
      </p>
      {listening && heard !== '' && <p className="text-body text-ink">{heard}</p>}
      <p id={noteId} className="text-tiny text-ink-muted">
        {t('voice.privacy')}
      </p>
    </div>
  )
}

/** Shared frame for the icons below; the words beside each icon carry the meaning. */
function Icon({ children }: { children: ReactNode }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.75}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      className="size-4 shrink-0"
    >
      {children}
    </svg>
  )
}

/** Microphone, for "Speak". */
function MicIcon() {
  return (
    <Icon>
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5.5 11a6.5 6.5 0 0 0 13 0" />
      <path d="M12 17.5V21" />
    </Icon>
  )
}

/** Square, for "Stop". */
function StopIcon() {
  return (
    <Icon>
      <rect x="6.5" y="6.5" width="11" height="11" rx="2" />
    </Icon>
  )
}
