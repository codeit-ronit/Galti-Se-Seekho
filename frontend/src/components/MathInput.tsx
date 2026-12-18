/**
 * Maths input and maths display: a text field with a live KaTeX preview and a small symbol bar for phones
 * (decision D17), plus MathText, which shows any line of plain-text maths (the student's notebook lines, the question).
 * MathField is one such field; MathInput is a field with its own submit button (one line at a time); WorkingAnswer is
 * "answer plus compact working" (a few working lines, then the answer) for a twin or a next-day practice question.
 * Part of: UI. Talks to KaTeX (trust disabled) and i18n.ts (labels); used by components/ThinkingMap.tsx,
 * components/BreakSheet.tsx, screens/Session.tsx, screens/Confirm.tsx and screens/Card.tsx. Long lines scroll
 * sideways rather than being clipped; a line in the map or the coach panel can instead fit its box (pre-freeze fix):
 * it wraps after an operator or relation, or shrinks (down to MIN_FIT_SCALE) when it can't break.
 * Safety: only characters on a short maths allow-list, plus the few constructs built here (powers, roots, symbols),
 * ever reach KaTeX. Words and any other characters are shown as plain React text, so typed text can never become a
 * TeX command.
 * Roots and powers are shown as backend/app/parser.py reads them (M6 part 4): a root or power applies to one atom
 * (a number, one letter, a root or a bracket) with that atom's own power, so "√6x" is √6 · x (shown with the dot,
 * so it can't pass for √(6x)), "√x²" is √(x²) and "√(6x)" is √(6x). The √ key types "√()" with the cursor inside.
 * Dead-click fix (browser tests): a compact field's symbol bar and preview no longer fold away when the field loses
 * focus. They stay open until another field of the same form opens (MathFieldGroup), so a Check or "Add a line"
 * button below never moves between the press and the release, and the click always lands. Fields with their button
 * beside them (MathInput: Add, Save) never change on blur.
 */
import {
  createContext,
  useContext,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
  type RefObject,
} from 'react'
import { flushSync } from 'react-dom'
import katex, { type KatexOptions } from 'katex'
import 'katex/dist/katex.min.css'
import { MAX_LINE_TEXT } from '../api'
import { useT, type TextKey } from '../i18n'

// Plain-text maths to display segments.

/** Longest piece of text that is typeset; anything longer is cut, never sent to KaTeX whole. */
const MAX_SOURCE_CHARS = 200

/** Symbols a student may type or tap, as TeX. The trailing space ends the command name. */
const SYMBOL_TEX = new Map<string, string>([
  ['±', '\\pm '],
  ['×', '\\times '],
  ['*', '\\times '],
  ['÷', '\\div '],
  ['·', '\\cdot '],
  ['−', '-'],
  ['–', '-'],
  ['≤', '\\le '],
  ['≥', '\\ge '],
  ['≠', '\\ne '],
  ['π', '\\pi '],
])

/** Superscript digits, read as a power: "x²" becomes x^{2}. */
const SUPERSCRIPTS = new Map<string, string>(
  Array.from('⁰¹²³⁴⁵⁶⁷⁸⁹', (char, digit): [string, string] => [char, String(digit)]),
)

/** Characters that mean the same in TeX maths as in plain text. TeX's special characters (\ { } $ % & # _ ~) are not here. */
const PLAIN = new Set(Array.from("0123456789+-=<>()[],./|!:;?'"))

/** Two-letter joining words shown as words, as in "x = 0 or 6". Longer letter runs are always words. */
const JOINING_WORDS = new Set(['or', 'ya'])

/** A run of plain text, or a run of maths with its TeX and the characters it came from. */
type Segment = { kind: 'text'; text: string } | { kind: 'math'; tex: string; source: string }

/** True for a single ASCII letter. */
function isLetter(char: string): boolean {
  return /^[A-Za-z]$/.test(char)
}

/** True for a single ASCII digit. */
function isDigit(char: string): boolean {
  return /^[0-9]$/.test(char)
}

/** True for whitespace. */
function isSpace(char: string): boolean {
  return /^\s$/.test(char)
}

/** True for a character with no maths meaning here; it is shown as text. */
function isOther(char: string): boolean {
  return !(
    isLetter(char) ||
    isSpace(char) ||
    PLAIN.has(char) ||
    SYMBOL_TEX.has(char) ||
    SUPERSCRIPTS.has(char) ||
    char === '^' ||
    char === '√'
  )
}

/** True when a letter run should read as a word ("or", "both", "sides") rather than variables ("x", "ac"). */
function isWord(run: string): boolean {
  return run.length >= 3 || JOINING_WORDS.has(run.toLowerCase())
}

/** Splits typed maths into plain-text and maths segments; maths segments carry TeX built only from allowed pieces. */
function toSegments(source: string): Segment[] {
  const chars = Array.from(source).slice(0, MAX_SOURCE_CHARS)
  const segments: Segment[] = []
  let pos = 0

  /** Appends plain text, joining it to a text segment just before. */
  function pushText(text: string) {
    const last = segments.at(-1)
    if (last?.kind === 'text') last.text += text
    else segments.push({ kind: 'text', text })
  }

  /** Appends maths, joining it to a maths segment just before. */
  function pushMath(tex: string, from: string) {
    const last = segments.at(-1)
    if (last?.kind === 'math') {
      last.tex += tex
      last.source += from
    } else {
      segments.push({ kind: 'math', tex, source: from })
    }
  }

  /** True when the characters at `at` start text: a word, or characters with no maths meaning. */
  function startsText(at: number): boolean {
    const char = chars[at]
    if (char === undefined) return false
    if (isOther(char)) return true
    if (!isLetter(char)) return false
    let end = at
    while (end < chars.length && isLetter(chars[end])) end++
    return isWord(chars.slice(at, end).join(''))
  }

  /** Reads one text run: a word, or a run of non-maths characters. */
  function readText(): string {
    const start = pos
    if (isLetter(chars[pos])) {
      while (pos < chars.length && isLetter(chars[pos])) pos++
    } else {
      // Always take the first character, so the main loop can never stall.
      pos++
      while (pos < chars.length && isOther(chars[pos])) pos++
    }
    return chars.slice(start, pos).join('')
  }

  /** Reads one maths token as TeX: a power, a root, superscript digits, a symbol, or a single plain character. */
  function mathToken(): string {
    const char = chars[pos]
    if (char === '^') {
      pos++
      return `^{${operand()}}`
    }
    if (char === '√') {
      pos++
      const root = `\\sqrt{${operand()}}`
      // The parser multiplies whatever is written straight after a root (√6x is √6 · x); the dot shows that.
      return startsFactor(pos) ? `${root}\\cdot ` : root
    }
    if (SUPERSCRIPTS.has(char)) {
      let digits = ''
      while (pos < chars.length && SUPERSCRIPTS.has(chars[pos])) digits += SUPERSCRIPTS.get(chars[pos++]) ?? ''
      return `^{${digits}}`
    }
    pos++
    // Letters, digits and PLAIN characters mean the same in TeX; anything else never reaches this function.
    return SYMBOL_TEX.get(char) ?? char
  }

  /** True when what follows `at` (after spaces) is a factor the parser multiplies by: a number, a letter, a root or a bracket. */
  function startsFactor(at: number): boolean {
    let next = at
    while (next < chars.length && isSpace(chars[next])) next++
    const char = chars[next]
    if (char === undefined || startsText(next)) return false
    return isDigit(char) || isLetter(char) || char === '(' || char === '√'
  }

  /**
   * Reads what a power or root applies to, as parser.py does ("√" power, "^" exponent): one atom (a signed number,
   * one letter, a root or a bracket) with its own power if one follows. A bracket's own brackets are dropped (the bar
   * or the raised exponent groups it) unless a power follows it.
   */
  function operand(): string {
    while (pos < chars.length && isSpace(chars[pos])) pos++
    const char = chars[pos]
    if (char === undefined) return ''
    if (char === '-' || char === '−') {
      pos++
      return `-${operand()}`
    }
    let atom: string
    let bracketed = false
    if (isDigit(char)) {
      atom = ''
      while (pos < chars.length && (isDigit(chars[pos]) || chars[pos] === '.')) atom += chars[pos++]
    } else if (isLetter(char)) {
      pos++
      atom = char
    } else if (char === '√') {
      pos++
      atom = `\\sqrt{${operand()}}`
    } else if (char === '(') {
      pos++
      atom = bracket()
      bracketed = true
    } else {
      return ''
    }
    const power = ownPower()
    if (power === '') return atom
    return `${bracketed ? `(${atom})` : `{${atom}}`}${power}`
  }

  /** A power written right after an atom (spaces allowed, as the parser skips them): superscript digits or ^ and its operand. */
  function ownPower(): string {
    let next = pos
    while (next < chars.length && isSpace(chars[next])) next++
    if (SUPERSCRIPTS.has(chars[next])) {
      pos = next
      let digits = ''
      while (pos < chars.length && SUPERSCRIPTS.has(chars[pos])) digits += SUPERSCRIPTS.get(chars[pos++]) ?? ''
      return `^{${digits}}`
    }
    if (chars[next] === '^') {
      pos = next + 1
      return `^{${operand()}}`
    }
    return ''
  }

  /** Reads a bracket's inside up to its matching ")". Text inside ends it early; the main loop shows that text. */
  function bracket(): string {
    let tex = ''
    let depth = 0
    while (pos < chars.length) {
      const char = chars[pos]
      if (char === ')' && depth === 0) {
        pos++
        break
      }
      if (isSpace(char)) {
        pos++
        continue
      }
      if (isOther(char)) break
      if (char === '(') depth++
      if (char === ')') depth--
      tex += mathToken()
    }
    return tex
  }

  while (pos < chars.length) {
    if (isSpace(chars[pos])) {
      while (pos < chars.length && isSpace(chars[pos])) pos++
      // TeX spaces maths itself; a space is kept only next to words, as in "x = 0 or 6".
      if (segments.at(-1)?.kind === 'text' || startsText(pos)) pushText(' ')
      continue
    }
    if (startsText(pos)) {
      pushText(readText())
      continue
    }
    const start = pos
    const tex = mathToken()
    pushMath(tex, chars.slice(start, pos).join(''))
  }
  return segments
}

// Typesetting.

/** KaTeX settings for every formula in the app. */
const KATEX_OPTIONS: KatexOptions = {
  throwOnError: true, // caught below, so a formula KaTeX can't set falls back to plain text instead of red error text
  trust: false, // never allow commands such as \href, \url or \includegraphics
  strict: 'ignore',
  maxSize: 10, // em; bounds any size a formula can ask for
  maxExpand: 1000, // bounds macro expansion
  output: 'htmlAndMathml', // MathML lets screen readers read the maths
}

/** KaTeX HTML for one maths segment, or null if KaTeX can't set it (for example "x²^3", a double power). */
function typeset(tex: string): string | null {
  try {
    return katex.renderToString(tex, KATEX_OPTIONS)
  } catch {
    return null
  }
}

/** How a block line that is wider than its box fits: scroll sideways, wrap (then shrink), or shrink on one line. */
export type MathFit = 'scroll' | 'wrap' | 'scale'

type MathTextProps = {
  text: string
  /** Own line, scrolling sideways when too long (never clipped), rather than flowing inline. */
  block?: boolean
  /** For a block line: 'wrap' breaks after an operator or relation, 'scale' shrinks the line; both shrink what can't
   * break, and scroll only below MIN_FIT_SCALE. Default 'scroll'. */
  fit?: MathFit
  className?: string
}

/** The block layout for each way of fitting; overflow-x-auto stays as the last resort, so nothing is ever clipped. */
const BLOCK_LAYOUT: Record<MathFit, string> = {
  scroll: 'block max-w-full overflow-x-auto overflow-y-hidden whitespace-nowrap py-0.5',
  wrap: 'block max-w-full overflow-x-auto overflow-y-hidden whitespace-normal py-0.5',
  scale: 'block max-w-full overflow-x-auto overflow-y-hidden whitespace-nowrap py-0.5',
}

/** The smallest a line shrinks to (of its own size) before it may scroll sideways: still easy to read. */
export const MIN_FIT_SCALE = 0.6

/** Shows a line of plain-text maths: maths through KaTeX, words as ordinary text. */
export function MathText({ text, block = false, fit = 'scroll', className = '' }: MathTextProps) {
  const parts = useMemo(
    () => toSegments(text).map((segment) => (segment.kind === 'math' ? { ...segment, html: typeset(segment.tex) } : segment)),
    [text],
  )
  const boxRef = useRef<HTMLSpanElement>(null)
  useFitToWidth(boxRef, block && fit !== 'scroll', text)
  const layout = block ? BLOCK_LAYOUT[fit] : ''
  return (
    <span ref={boxRef} className={`${layout} ${className}`}>
      {parts.map((part, index) =>
        part.kind === 'text' ? (
          <span key={index}>{part.text}</span>
        ) : part.html === null ? (
          <span key={index}>{part.source}</span>
        ) : (
          // KaTeX escapes everything it outputs, and its input here is built only from allowed pieces.
          <span key={index} dangerouslySetInnerHTML={{ __html: part.html }} />
        ),
      )}
    </span>
  )
}

/**
 * Shrinks a block line's font until it fits its box's width, never below MIN_FIT_SCALE of its own size, and fits it
 * again when the box's width changes (a rotated phone, a wider panel). KaTeX sizes everything in em, so the maths
 * shrinks with the text. Without layout (jsdom) nothing is measured and nothing changes.
 */
function useFitToWidth(ref: RefObject<HTMLSpanElement | null>, enabled: boolean, text: string) {
  useLayoutEffect(() => {
    const box = ref.current
    if (!enabled || box === null) return
    let fittedWidth = -1
    const fit = () => {
      // Only a change of width can change the fit; the height changes when the font shrinks, which must not loop.
      if (box.clientWidth === fittedWidth) return
      fittedWidth = box.clientWidth
      box.style.fontSize = ''
      const { scrollWidth, clientWidth } = box
      if (clientWidth === 0 || scrollWidth <= clientWidth) return
      const size = parseFloat(window.getComputedStyle(box).fontSize)
      if (Number.isFinite(size)) box.style.fontSize = `${size * Math.max(clientWidth / scrollWidth, MIN_FIT_SCALE)}px`
    }
    fit()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(fit)
    observer.observe(box)
    return () => observer.disconnect()
  }, [ref, enabled, text])
}

// The input.

/** A symbol key: `insert` goes at the cursor; with `close`, the two go around any selection, cursor between when none. */
type SymbolKey = { label: string; name: TextKey; insert: string; close?: string }

/**
 * The symbol bar: symbols that are awkward to reach on a phone keyboard (decision D17). Labels are maths, never
 * translated. √ comes with its brackets, so what goes under the root is always written explicitly.
 */
const SYMBOL_KEYS: SymbolKey[] = [
  { label: '²', name: 'math.squared', insert: '²' },
  { label: '√', name: 'math.root', insert: '√(', close: ')' },
  { label: '±', name: 'math.plusMinus', insert: '±' },
  { label: '×', name: 'math.times', insert: '×' },
  { label: '÷', name: 'math.divide', insert: '÷' },
  { label: '( )', name: 'math.brackets', insert: '(', close: ')' },
]

/** Which compact field of a form is open (shows its symbol bar and preview): the one focused last. */
type FieldGroup = { open: string | null; setOpen: (id: string) => void }

const FieldGroupContext = createContext<FieldGroup | null>(null)

/**
 * Wraps a form's compact fields so one of them is open at a time: the one the student focused last. Leaving a field
 * for a button (Check, Add a line, Remove) keeps it open, so the layout under the pointer never changes on blur;
 * it closes only when another field of the form opens.
 */
export function MathFieldGroup({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState<string | null>(null)
  const group = useMemo(() => ({ open, setOpen }), [open])
  return <FieldGroupContext value={group}>{children}</FieldGroupContext>
}

type MathFieldProps = {
  label: string
  value: string
  onChange: (text: string) => void
  /**
   * For forms with several maths fields: the symbol bar and preview show only once this field has had focus, and
   * stay until another field of its MathFieldGroup takes it, so a form of three fields does not show three bars.
   * They never fold away on blur: a button below would move away from the pointer mid-click.
   */
  compact?: boolean
  /** Focus the field when it appears. */
  autoFocus?: boolean
  /** Shown beside the field, e.g. its submit button. */
  trailing?: ReactNode
  inputRef?: RefObject<HTMLInputElement | null>
}

/** One labelled maths field with the symbol bar and a live preview; the parent holds its text. */
export function MathField({ label, value, onChange, compact = false, autoFocus = false, trailing, inputRef }: MathFieldProps) {
  const t = useT()
  const ownRef = useRef<HTMLInputElement>(null)
  const ref = inputRef ?? ownRef
  const inputId = useId()
  const trimmed = value.trim()
  const group = useContext(FieldGroupContext)
  const [focusedOnce, setFocusedOnce] = useState(false) // a compact field outside a group: open from its first focus
  const open = !compact || (group !== null ? group.open === inputId : focusedOnce)
  const barShown = open ? 'flex' : 'hidden'
  const previewShown = open ? '' : 'hidden'

  /** Opens a compact field when it (or its bar) takes focus; nothing closes on blur. */
  function handleFocus() {
    if (!compact) return
    if (group !== null) group.setOpen(inputId)
    else setFocusedOnce(true)
  }

  /** Puts a symbol at the cursor (brackets and √() go around any selection), then returns focus and cursor to the field. */
  function insertSymbol(key: SymbolKey) {
    const input = ref.current
    if (!input) return
    const start = input.selectionStart ?? value.length
    const end = input.selectionEnd ?? value.length
    const selected = value.slice(start, end)
    const inserted = key.close === undefined ? key.insert : `${key.insert}${selected}${key.close}`
    const next = value.slice(0, start) + inserted + value.slice(end)
    if (next.length > MAX_LINE_TEXT) return
    // A bracketing key with nothing selected leaves the cursor inside its brackets.
    const cursor = key.close !== undefined && selected === '' ? start + key.insert.length : start + inserted.length
    flushSync(() => onChange(next))
    input.focus()
    input.setSelectionRange(cursor, cursor)
  }

  return (
    <div className="flex flex-col gap-2" onFocus={handleFocus}>
      <label htmlFor={inputId} className="text-small font-medium">
        {label}
      </label>
      <div className="flex gap-2">
        <input
          id={inputId}
          ref={ref}
          type="text"
          value={value}
          autoFocus={autoFocus}
          onChange={(event) => onChange(event.target.value)}
          maxLength={MAX_LINE_TEXT}
          autoComplete="off"
          autoCorrect="off"
          autoCapitalize="off"
          spellCheck={false}
          enterKeyHint="done"
          className="field min-w-0 flex-1"
        />
        {trailing}
      </div>
      <div role="group" aria-label={t('math.symbols')} className={`${barShown} flex-wrap gap-1.5`}>
        {SYMBOL_KEYS.map((key) => (
          <button
            key={key.name}
            type="button"
            aria-label={t(key.name)}
            // Keeps focus (and the phone keyboard) in the field while a symbol is tapped.
            onMouseDown={(event) => event.preventDefault()}
            onClick={() => insertSymbol(key)}
            className="inline-flex min-h-touch min-w-touch items-center justify-center rounded-field border border-line bg-surface px-2 text-math text-ink hover:border-edge"
          >
            {key.label}
          </button>
        ))}
      </div>
      {trimmed !== '' && (
        // Visual check only: the field itself already holds this text for screen readers.
        <div aria-hidden="true" className={`${previewShown} rounded-field bg-paper-deep px-4 py-2 text-math`}>
          <MathText text={value} block />
        </div>
      )}
    </div>
  )
}

type MathInputProps = {
  label: string
  submitLabel: string
  busy: boolean
  /** Receives the trimmed line; resolves true when it was accepted, which clears the field. */
  onSubmit: (text: string) => Promise<boolean>
  /** Text the field starts with, e.g. a line as it was read, for the student to edit. */
  initialValue?: string
  /** Focus the field when it appears (when the student has just asked to write or edit a line). */
  autoFocus?: boolean
  /** The field, for a parent that moves focus to it itself (the replay branch, when it opens). */
  inputRef?: RefObject<HTMLInputElement | null>
}

/** A one-line maths field with a symbol bar and a live preview. No voice input: speech does not give reliable notation. */
export function MathInput({ label, submitLabel, busy, onSubmit, initialValue = '', autoFocus = false, inputRef: outerRef }: MathInputProps) {
  const [value, setValue] = useState(initialValue)
  const ownRef = useRef<HTMLInputElement>(null)
  const inputRef = outerRef ?? ownRef
  const trimmed = value.trim()

  /** Sends the line; keeps it if it was not accepted, so nothing typed is lost. */
  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    if (busy || trimmed === '') return
    if (await onSubmit(trimmed)) setValue('')
    inputRef.current?.focus()
  }

  return (
    <form onSubmit={handleSubmit}>
      <MathField
        label={label}
        value={value}
        onChange={setValue}
        autoFocus={autoFocus}
        inputRef={inputRef}
        trailing={
          <button type="submit" disabled={busy || trimmed === ''} className="btn-primary shrink-0">
            {submitLabel}
          </button>
        }
      />
    </form>
  )
}

type WorkingAnswerProps = {
  busy: boolean
  submitLabel: string
  /** Most lines sent, the answer included. */
  maxLines: number
  /** Receives the non-empty working lines then the answer, trimmed and in order. */
  onSubmit: (lines: string[]) => Promise<unknown>
}

/** One line of working with a stable id, so removing a line never moves another line's text or focus. */
type WorkingLine = { id: number; text: string }

/**
 * "Answer plus compact working": a few lines of working (one to start, more on request), then the answer. The answer
 * is required; working is not. Nothing typed is cleared here, so a failed send keeps every line for the retry. The
 * fields form one MathFieldGroup, so Check and "Add a line" stay put when a field loses focus.
 */
export function WorkingAnswer({ busy, submitLabel, maxLines, onSubmit }: WorkingAnswerProps) {
  const t = useT()
  const [working, setWorking] = useState<WorkingLine[]>([{ id: 0, text: '' }])
  const [answer, setAnswer] = useState('')
  const [added, setAdded] = useState<number | null>(null) // the line just added, which takes focus
  const nextId = useRef(1)

  /** Adds an empty working line below the others. */
  function addLine() {
    const id = nextId.current++
    setWorking((lines) => [...lines, { id, text: '' }])
    setAdded(id)
  }

  /** Sends the working and the answer. */
  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    if (busy || answer.trim() === '') return
    await onSubmit([...working.map((line) => line.text.trim()).filter((text) => text !== ''), answer.trim()])
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-4">
      <MathFieldGroup>
        <fieldset className="flex flex-col gap-3">
          <legend className="mb-2 text-small font-medium">{t('confirm.working')}</legend>
          {working.map((line, index) => (
            <div key={line.id} className="flex items-end gap-2">
              <div className="min-w-0 flex-1">
                <MathField
                  compact
                  label={t('twin.line', { n: index + 1 })}
                  value={line.text}
                  autoFocus={line.id === added}
                  onChange={(text) => setWorking((lines) => lines.map((other) => (other.id === line.id ? { ...other, text } : other)))}
                />
              </div>
              {working.length > 1 && (
                <button
                  type="button"
                  aria-label={t('twin.removeLine', { n: index + 1 })}
                  onClick={() => setWorking((lines) => lines.filter((other) => other.id !== line.id))}
                  className="btn-icon self-start mt-7"
                >
                  <RemoveIcon />
                </button>
              )}
            </div>
          ))}
          {working.length + 1 < maxLines && (
            <button type="button" onClick={addLine} className="btn-ghost self-start">
              {t('twin.addLine')}
            </button>
          )}
        </fieldset>
        <MathField compact label={t('twin.answer')} value={answer} onChange={setAnswer} />
      </MathFieldGroup>
      <button type="submit" disabled={busy || answer.trim() === ''} className="btn-primary self-start">
        {submitLabel}
      </button>
    </form>
  )
}

/** Cross for removing a working line (decorative: the button's label says what it does). */
function RemoveIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.75}
      strokeLinecap="round"
      aria-hidden="true"
      focusable="false"
      className="size-4 shrink-0"
    >
      <path d="M6 6l12 12M18 6 6 18" />
    </svg>
  )
}
