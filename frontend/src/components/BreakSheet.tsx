/**
 * The Breaking Point sheet: the one sheet in which every screen-level tutoring move is answered (IMPLEMENTATION.md
 * 4.6 and 10.1). It updates in place from move to move: no popup per card, no stack of modals.
 * Part of: UI (tutoring). Talks to api.ts (move and event types), i18n.ts, components/Visuals.tsx (representations),
 * components/MathInput.tsx (maths fields), components/VoiceInput.tsx (explanations) and components/ThinkingMap.tsx
 * (the bottom sheet and the written lines). screens/Session.tsx decides where it sits and sends its events.
 * Layout: inline in the desktop coach panel beside the steps (UI redesign B); a bottom sheet on phones, which the
 * student may close without answering (the move stays open, nothing is counted) and reopen from the screen.
 * The break moves (probe, run your rule, representation, step down, worked and faded twins) open with "Something
 * changes here. Let's check what happened."; on phones the student's exact step and the step before it stay in view.
 * The sheet appears only after the student's tick on the broken card or their own tap locating it.
 * M6 part 3 (D46) makes it the focal moment: "Caught it! This is where it slipped." above the opening line once the server
 * has revealed the turning point, a Find it -> Why -> Fix it indicator (StepIndicator, also used by Session.tsx for
 * locate and replay), the last safe step and the exact step at the top in both layouts, the server's one-line note
 * on the answer just given (AnswerNote, approved wording only), and each new question rising in (no motion when the
 * student prefers reduced motion).
 * M6 part 4: on desktop each new move scrolls its panel smoothly into view (at once under reduced motion) and moves
 * focus to its heading; the bottom sheet on phones takes focus as before. screens/Session.tsx places the panel in the
 * coach panel on desktop.
 * Each move and the event it sends:
 * - CONFIDENCE: a 1-5 tap row, or skip (CONFIDENCE_GIVEN, level or null).
 * - PROBE: one question, its options, "Not sure", and "Something else" with optional words (OPTION_CHOSEN).
 * - RUN_YOUR_RULE: the counterexample one sentence at a time, then the options (OPTION_CHOSEN).
 * - REPRESENT and STEP_DOWN: the drawn representation, then the options (OPTION_CHOSEN).
 * - WORKED_TWIN: a verified parallel problem worked step by step, then Next (ACKNOWLEDGED).
 * - FADED_TWIN: the same with blanks to fill (TWIN_ANSWERED, one line per blank).
 * - EXPLAIN_WHY: the student's own words, typed or spoken (EXPLANATION_GIVEN).
 * - TWIN: an unseen problem: answer plus compact working (TWIN_ANSWERED).
 * - OFFER_CHOICE: keep going, stop, or show the full answer (OPTION_CHOSEN). Showing the answer always needs a
 *   separate confirmation, which the server sends as its own OFFER_CHOICE (REVEAL_CONFIRMED or REVEAL_CANCELLED).
 * Beside the answer: the actions the server allows for the move (skip, explain another way, I don't know, show the
 * full answer as a request, stop). Only what the move carries is shown; no answer is held here.
 * Pre-freeze fix (owner review): amber is kept for the alert line about the turning point ("Caught it!", or "Something
 * changes here" before it is revealed); the panel, the step indicator and the steps use the indigo theme. The last
 * safe step sits above the student's step (stacked, so each gets the panel's full width), and long lines wrap.
 * Dead-click fix (browser tests): the faded twin's blanks and the twin's answer fields keep their symbol bar and
 * preview open when focus leaves them (MathFieldGroup, in MathInput.tsx), so Check never moves mid-click.
 */
import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode, type Ref } from 'react'
import {
  MAX_INTENT_TEXT,
  MAX_TWIN_LINES,
  type MoveAction,
  type MoveOption,
  type MoveType,
  type MoveView,
  type NodeView,
  type SessionEvent,
  type StudentView,
  type TwinView,
} from '../api'
import { useT, type TextKey } from '../i18n'
import { MathField, MathFieldGroup, MathText, WorkingAnswer } from './MathInput'
import { BottomSheet, bringIntoView, WrittenLines } from './ThinkingMap'
import Visual from './Visuals'
import VoiceInput from './VoiceInput'

/** Sends one event for the open move; resolves to the new view, or null if it was not applied. */
export type MoveSend = (event: SessionEvent) => Promise<StudentView | null>

/** The moves of the Breaking Point itself: diagnose and repair, after the break has been found. */
const BREAK_MOVES: ReadonlySet<MoveType> = new Set<MoveType>(['PROBE', 'RUN_YOUR_RULE', 'REPRESENT', 'STEP_DOWN', 'WORKED_TWIN', 'FADED_TWIN'])

/** True for a move of the Breaking Point (it opens with "Something changes here"). */
export function isBreakMove(move: MoveView): boolean {
  return BREAK_MOVES.has(move.type)
}

/** Option ids that are always offered beside the real choices, and shown quieter than them. */
const SIDE_OPTIONS = new Set(['not_sure', 'something_else'])

/** The reveal confirmation the server sends after "Show the full answer": the only choice with "keep trying". */
function isRevealConfirmation(move: MoveView): boolean {
  return move.type === 'OFFER_CHOICE' && move.options.some((option) => option.id === 'keep_trying')
}

/** The three steps of the Breaking Point, in order. */
export type BreakStep = 'find' | 'why' | 'fix'

const STEPS: { id: BreakStep; label: TextKey }[] = [
  { id: 'find', label: 'steps.find' },
  { id: 'why', label: 'steps.why' },
  { id: 'fix', label: 'steps.fix' },
]

/** The step a break move belongs to: the questions, the counterexample and the drawings ask why; the twins show the fix. */
export function breakStep(move: MoveView): BreakStep | null {
  switch (move.type) {
    case 'PROBE':
    case 'RUN_YOUR_RULE':
    case 'REPRESENT':
    case 'STEP_DOWN':
      return 'why'
    case 'WORKED_TWIN':
    case 'FADED_TWIN':
      return 'fix'
    default:
      return null
  }
}

type BreakSheetProps = {
  move: MoveView
  /** inline: inside the coach panel (desktop); sheet: a bottom sheet (phones). */
  mode: 'inline' | 'sheet'
  /** The step the break moves are about, and the step before it; null when not known. */
  anchor: NodeView | null
  context: NodeView | null
  /** The last safe step, once the server has revealed the turning point (it replaces "Just before"); else null. */
  lastSafe?: NodeView | null
  /** The anchor is the revealed turning point: "Caught it! This is where it slipped." opens the sheet. */
  marked?: boolean
  /** The server's one plain line about the answer just given (a probe or counterexample); null when there is none. */
  feedback?: string | null
  busy: boolean
  /** The screen's status line (sending, a failure and its retry), shown inside the sheet. */
  status: ReactNode
  onSend: MoveSend
  /** Sheet mode: closes the sheet without answering; the move stays open. */
  onClose: () => void
}

/** The sheet for the open move: the Breaking Point intro for break moves, the move itself, then its other actions. */
export default function BreakSheet(props: BreakSheetProps) {
  const { move, mode, anchor, context, lastSafe = null, marked = false, feedback = null, busy, status, onSend, onClose } = props
  const t = useT()
  const headingId = useId()
  const headingRef = useRef<HTMLHeadingElement>(null)
  const panelRef = useRef<HTMLElement>(null)
  const breakMove = isBreakMove(move)
  const step = breakStep(move)

  // Each new move moves focus to its heading, so the new question is read first and the keyboard starts at the top;
  // inline, the panel also scrolls into view (the bottom sheet is always in view).
  useEffect(() => {
    if (mode === 'inline') bringIntoView(panelRef.current, headingRef.current)
    else headingRef.current?.focus()
  }, [move.id, mode])

  const content = (
    <div className="flex flex-col gap-5">
      {breakMove && (
        <BreakIntro
          headingId={headingId}
          headingRef={headingRef}
          anchor={anchor}
          before={lastSafe ?? context}
          beforeIsSafe={lastSafe !== null}
          marked={marked}
          step={step}
        />
      )}
      {/* Keyed by move id: a new move starts with empty fields (a failed send keeps what was typed) and rises in. */}
      <div key={move.id} className="flex animate-rise flex-col gap-5">
        {feedback !== null && feedback !== '' && <AnswerNote text={feedback} />}
        <MoveBody move={move} busy={busy} onSend={onSend} heading={breakMove ? null : { id: headingId, ref: headingRef }} />
      </div>
      <MoveActions move={move} busy={busy} onSend={onSend} />
      {status}
    </div>
  )

  if (mode === 'sheet') {
    return (
      <BottomSheet labelledBy={headingId} onClose={onClose}>
        <div className="mb-2 flex justify-end">
          <button type="button" aria-label={t('common.close')} onClick={onClose} className="btn-icon">
            <CloseIcon />
          </button>
        </div>
        {content}
      </BottomSheet>
    )
  }
  // Desktop: the panel in the coach; break moves get a stronger indigo border (amber stays for the alert line).
  return (
    <section
      ref={panelRef}
      aria-labelledby={headingId}
      className={`card animate-rise scroll-mt-24 p-card ${breakMove ? 'border-2 border-action/60' : 'border-action/50'}`}
    >
      {content}
    </section>
  )
}

type BreakIntroProps = {
  headingId: string
  headingRef: Ref<HTMLHeadingElement>
  anchor: NodeView | null
  /** The last safe step when known, else the step just before. */
  before: NodeView | null
  beforeIsSafe: boolean
  marked: boolean
  step: BreakStep | null
}

/**
 * The top of the sheet: "Caught it! This is where it slipped." (once revealed), "Something changes here. Let's check what
 * happened.", where the student is (Find it -> Why -> Fix it), then the last safe step above the exact step.
 */
function BreakIntro({ headingId, headingRef, anchor, before, beforeIsSafe, marked, step }: BreakIntroProps) {
  const t = useT()
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        {marked && (
          <p className="flex items-center gap-2 text-small font-semibold text-turn">
            <TurnIcon />
            {t('map.wentWrong')}
          </p>
        )}
        <h2
          id={headingId}
          ref={headingRef}
          tabIndex={-1}
          className={`flex items-center gap-2 text-heading font-semibold outline-none ${marked ? '' : 'text-turn'}`}
        >
          {!marked && <TurnIcon />}
          {t('move.breakIntro')}
        </h2>
      </div>
      {step !== null && <StepIndicator current={step} />}
      {anchor !== null && (
        <div className="flex flex-col gap-3 rounded-field bg-paper-deep px-4 py-3">
          {before !== null && (
            <div className="min-w-0 text-ink-muted">
              <p className="flex items-center gap-1.5 text-tiny">
                {beforeIsSafe && <FlagIcon />}
                {t(beforeIsSafe ? 'status.lastSafe' : 'move.stepBefore')}
              </p>
              <WrittenLines lines={before.lines} />
            </div>
          )}
          <div className="min-w-0 border-l-2 border-edge pl-3">
            <p className="flex items-center gap-1.5 text-tiny text-ink-muted">
              <TurnIcon />
              {t('move.thisStep')}
            </p>
            <WrittenLines lines={anchor.lines} />
          </div>
        </div>
      )}
    </div>
  )
}

/**
 * Find it -> Why -> Fix it. Finished steps carry a tick, the current one is outlined, named for screen readers and
 * marked aria-current, later ones are plain: never colour alone.
 */
export function StepIndicator({ current }: { current: BreakStep }) {
  const t = useT()
  const at = STEPS.findIndex((step) => step.id === current)
  return (
    <ol aria-label={t('steps.label')} className="flex flex-wrap items-center gap-x-1 gap-y-2 text-small">
      {STEPS.map((step, index) => {
        const done = index < at
        const now = index === at
        return (
          <li key={step.id} aria-current={now ? 'step' : undefined} className="flex items-center gap-1">
            {index > 0 && <span aria-hidden="true" className={`h-0.5 w-4 rounded-pill sm:w-6 ${done || now ? 'bg-action' : 'bg-line'}`} />}
            <span
              className={`flex items-center gap-1.5 rounded-pill px-2.5 py-1 ${
                now ? 'bg-action-soft font-semibold text-action ring-1 ring-action' : done ? 'text-ink' : 'text-ink-muted'
              }`}
            >
              {done ? (
                <CheckIcon />
              ) : (
                <span aria-hidden="true" className="grid size-4 place-items-center rounded-pill border border-current text-[0.625rem] leading-none">
                  {index + 1}
                </span>
              )}
              {t(step.label)}
              {(done || now) && <span className="sr-only">, {t(done ? 'steps.done' : 'steps.now')}</span>}
            </span>
          </li>
        )
      })}
    </ol>
  )
}

/** The server's one plain line about the answer just given, from approved wording; never an answer. */
export function AnswerNote({ text }: { text: string }) {
  return (
    <p className="flex items-start gap-2 rounded-field border border-line bg-surface px-4 py-3">
      <span className="mt-1 text-ink-muted">
        <NoteIcon />
      </span>
      <span className="min-w-0">{text}</span>
    </p>
  )
}

// One body per move.

/** Where a body's question goes: as the sheet's heading (a move without the Breaking Point intro), or as text. */
type HeadingSlot = { id: string; ref: Ref<HTMLHeadingElement> } | null

type BodyProps = { move: MoveView; busy: boolean; onSend: MoveSend; prompt: PromptSlot }

/** The question's element id (to label the answer controls) and, when it is the sheet's heading, its ref. */
type PromptSlot = { id: string; headingRef?: Ref<HTMLHeadingElement> }

/** The answer area for the move: chosen by type, else by the kind of input it expects. */
function MoveBody({ move, busy, onSend, heading }: { move: MoveView; busy: boolean; onSend: MoveSend; heading: HeadingSlot }) {
  const ownId = useId()
  const prompt: PromptSlot = heading === null ? { id: ownId } : { id: heading.id, headingRef: heading.ref }
  const props: BodyProps = { move, busy, onSend, prompt }
  switch (move.type) {
    case 'CONFIDENCE':
      return <ConfidenceTap {...props} />
    case 'RUN_YOUR_RULE':
      return <RunYourRule {...props} />
    case 'REPRESENT':
    case 'STEP_DOWN':
      return <Choices {...props} visual={<Visual payload={move.visual} />} />
    case 'WORKED_TWIN':
      return <WorkedTwin {...props} />
    case 'FADED_TWIN':
      return <FadedTwin {...props} />
    case 'EXPLAIN_WHY':
      return <ExplainWhy {...props} />
    case 'TWIN':
      return <TransferTwin {...props} />
    case 'OFFER_CHOICE':
      return isRevealConfirmation(move) ? <RevealConfirmation {...props} /> : <Choices {...props} />
    case 'PROBE':
      return <Choices {...props} />
  }
  // A move type without its own body: answer it by the kind of input it expects.
  switch (move.input) {
    case 'choice':
      return <Choices {...props} />
    case 'confidence':
      return <ConfidenceTap {...props} />
    case 'text':
      return <ExplainWhy {...props} />
    case 'lines':
      return <TransferTwin {...props} />
    case 'ack':
      return <WorkedTwin {...props} />
    default:
      return <Prompt text={move.text} slot={prompt} />
  }
}

/** The move's question: the sheet's heading when it has the slot's ref, otherwise a paragraph. */
function Prompt({ text, slot }: { text: string; slot: PromptSlot }) {
  if (slot.headingRef) {
    return (
      <h2 id={slot.id} ref={slot.headingRef} tabIndex={-1} className="text-heading font-semibold outline-none">
        {text}
      </h2>
    )
  }
  return (
    <p id={slot.id} className="text-heading font-semibold">
      {text}
    </p>
  )
}

/** One option button: the real choices full width with equal weight; "Not sure" and "Something else" quieter. */
function OptionButton({ option, busy, side, onChoose }: { option: MoveOption; busy: boolean; side: boolean; onChoose: () => void }) {
  return (
    <button
      type="button"
      // aria-disabled rather than disabled while sending, so keyboard focus is not dropped.
      aria-disabled={busy || undefined}
      onClick={() => {
        if (!busy) onChoose()
      }}
      className={side ? 'btn-quiet' : 'btn-secondary w-full justify-start py-2 text-left'}
    >
      {option.label}
    </button>
  )
}

/** A single question with its options (probe, representation, step down, choice). "Something else" opens a field. */
function Choices({ move, busy, onSend, prompt, visual }: BodyProps & { visual?: ReactNode }) {
  const [words, setWords] = useState<string | null>(null) // the "Something else" field, when open
  const main = move.options.filter((option) => !SIDE_OPTIONS.has(option.id))
  const side = move.options.filter((option) => SIDE_OPTIONS.has(option.id))

  /** Sends a chosen option; "Something else" first opens the field for optional words. */
  function choose(option: MoveOption) {
    if (option.id === 'something_else' && words === null) {
      setWords('')
      return
    }
    void onSend({ type: 'OPTION_CHOSEN', payload: { option: option.id } })
  }

  return (
    <div className="flex flex-col gap-4">
      <Prompt text={move.text} slot={prompt} />
      {visual}
      <div role="group" aria-labelledby={prompt.id} className="flex flex-col gap-2">
        {main.map((option) => (
          <OptionButton key={option.id} option={option} busy={busy} side={false} onChoose={() => choose(option)} />
        ))}
        {side.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {side.map((option) => (
              <OptionButton key={option.id} option={option} busy={busy} side onChoose={() => choose(option)} />
            ))}
          </div>
        )}
      </div>
      {words !== null && (
        <SomethingElse
          words={words}
          busy={busy}
          onWords={setWords}
          onCancel={() => setWords(null)}
          onSend={() => {
            const text = words.trim()
            void onSend({ type: 'OPTION_CHOSEN', payload: text === '' ? { option: 'something_else' } : { option: 'something_else', text } })
          }}
        />
      )}
    </div>
  )
}

type SomethingElseProps = { words: string; busy: boolean; onWords: (text: string) => void; onCancel: () => void; onSend: () => void }

/** "Something else": optional words in the student's own language, then Send. */
function SomethingElse({ words, busy, onWords, onCancel, onSend }: SomethingElseProps) {
  const t = useT()
  const fieldId = useId()
  const fieldRef = useRef<HTMLTextAreaElement>(null)
  useEffect(() => fieldRef.current?.focus(), [])
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        if (!busy) onSend()
      }}
      className="flex flex-col gap-2"
    >
      <label htmlFor={fieldId} className="text-small font-medium">
        {t('move.yourWords')}
      </label>
      <textarea
        id={fieldId}
        ref={fieldRef}
        value={words}
        onChange={(event) => onWords(event.target.value)}
        maxLength={MAX_INTENT_TEXT}
        rows={2}
        className="field"
      />
      <div className="flex flex-wrap justify-end gap-2">
        <button type="button" onClick={onCancel} className="btn-quiet">
          {t('common.cancel')}
        </button>
        <button type="submit" disabled={busy} className="btn-primary">
          {t('common.send')}
        </button>
      </div>
    </form>
  )
}

/** "How sure do you feel?": five equal taps from not sure to very sure, or skip. It earns nothing and costs nothing. */
function ConfidenceTap({ move, busy, onSend, prompt }: BodyProps) {
  const t = useT()
  const scaleId = useId()
  const levels = move.options.length > 0 ? move.options : ['1', '2', '3', '4', '5'].map((id) => ({ id, label: id }))

  /** Sends a level (1-5), or null for skip. */
  function send(level: number | null) {
    if (!busy) void onSend({ type: 'CONFIDENCE_GIVEN', payload: { level } })
  }

  return (
    <div className="flex flex-col gap-4">
      <Prompt text={move.text} slot={prompt} />
      <div role="group" aria-labelledby={prompt.id} aria-describedby={scaleId} className="flex max-w-sm flex-col gap-1.5">
        <div className="flex justify-between gap-2">
          {levels.map((level) => (
            <button
              key={level.id}
              type="button"
              aria-label={t('confidence.level', { n: level.label })}
              aria-disabled={busy || undefined}
              onClick={() => send(Number(level.id))}
              className="btn-secondary min-w-touch flex-1 px-0"
            >
              {level.label}
            </button>
          ))}
        </div>
        <p id={scaleId} className="flex justify-between text-tiny text-ink-muted">
          <span>1 · {t('confidence.low')}</span>
          <span>5 · {t('confidence.high')}</span>
        </p>
      </div>
      <button type="button" aria-disabled={busy || undefined} onClick={() => send(null)} className="btn-quiet self-start">
        {t('action.skip')}
      </button>
    </div>
  )
}

/** Splits wording into sentences, keeping their punctuation; a decimal point has no space after it, so it never splits. */
function sentences(text: string): string[] {
  const parts = text.split(/(?<=[.?!])\s+/).filter((part) => part.trim() !== '')
  return parts.length > 0 ? parts : [text]
}

/** "Run your rule": the counterexample one sentence at a time (Next), so each step can be tried, then the options. */
function RunYourRule({ move, busy, onSend, prompt }: BodyProps) {
  const t = useT()
  const parts = sentences(move.text)
  const [shown, setShown] = useState(1)
  const done = shown >= parts.length
  const optionsRef = useRef<HTMLDivElement>(null)

  // When the last sentence appears, Next goes away: focus moves to the first option rather than to nowhere.
  useEffect(() => {
    if (done && shown > 1) optionsRef.current?.querySelector('button')?.focus()
  }, [done, shown])

  return (
    <div className="flex flex-col gap-4">
      {/* Announced as each sentence appears; together they label the options. */}
      <div id={prompt.id} aria-live="polite" className="flex flex-col gap-2">
        {parts.slice(0, shown).map((part, index) => (
          <p key={index} className={`animate-rise ${index === 0 ? 'text-heading font-semibold' : 'text-body'}`}>
            {part}
          </p>
        ))}
      </div>
      {done ? (
        <div ref={optionsRef} role="group" aria-labelledby={prompt.id} className="flex flex-col gap-2">
          {move.options.map((option) => (
            <OptionButton
              key={option.id}
              option={option}
              busy={busy}
              side={SIDE_OPTIONS.has(option.id)}
              onChoose={() => void onSend({ type: 'OPTION_CHOSEN', payload: { option: option.id } })}
            />
          ))}
        </div>
      ) : (
        <button type="button" onClick={() => setShown((count) => count + 1)} className="btn-primary self-start">
          {t('move.next')}
        </button>
      )}
    </div>
  )
}

/** Labels of the twin step rules: what a step does, never what it gives. Unknown rules show no label. */
const RULE_LABEL: Readonly<Record<string, TextKey>> = {
  coefficients: 'rule.coefficients',
  collect: 'rule.collect',
  discriminant: 'rule.discriminant',
  divide: 'rule.divide',
  evaluate: 'rule.evaluate',
  event: 'rule.event',
  expand: 'rule.expand',
  factorise: 'rule.factorise',
  formula: 'rule.formula',
  general_term: 'rule.general_term',
  group: 'rule.group',
  identify: 'rule.identify',
  probability: 'rule.probability',
  roots: 'rule.roots',
  sample_space: 'rule.sample_space',
  simplify: 'rule.simplify',
  split: 'rule.split',
  square_root: 'rule.square_root',
  substitute: 'rule.substitute',
  transpose: 'rule.transpose',
  zero_product: 'rule.zero_product',
}

/** The parallel problem's question, set apart from the student's own work. */
function TwinQuestion({ twin }: { twin: TwinView | null }) {
  const t = useT()
  if (twin === null) return null
  return (
    <div className="rounded-field border border-line bg-paper-deep px-4 py-3">
      <p className="text-tiny text-ink-muted">{t('common.question')}</p>
      <MathText text={twin.question_text} block className="text-math" />
    </div>
  )
}

/** A worked parallel example, step by step, each step with what it does; then Next. */
function WorkedTwin({ move, busy, onSend, prompt }: BodyProps) {
  const t = useT()
  const twin = move.twin
  return (
    <div className="flex flex-col gap-4">
      <Prompt text={move.text} slot={prompt} />
      <TwinQuestion twin={twin} />
      {twin !== null && twin.steps.length > 0 && (
        <ol className="flex flex-col gap-3">
          {twin.steps.map((step, index) => (
            <li key={index} className="border-l-2 border-line pl-3">
              <StepLabel n={index + 1} rule={step.rule} />
              <MathText text={step.text} block className="text-math" />
            </li>
          ))}
        </ol>
      )}
      <button
        type="button"
        aria-disabled={busy || undefined}
        onClick={() => {
          if (!busy) void onSend({ type: 'ACKNOWLEDGED', payload: {} })
        }}
        className="btn-primary self-start"
      >
        {t('move.next')}
      </button>
    </div>
  )
}

/** "Step 2 · Factorise". */
function StepLabel({ n, rule }: { n: number; rule: string }) {
  const t = useT()
  const ruleKey = RULE_LABEL[rule]
  return (
    <p className="text-tiny text-ink-muted">
      {t('map.step', { n })}
      {ruleKey !== undefined && ` · ${t(ruleKey)}`}
    </p>
  )
}

/**
 * A faded parallel example: the given steps as written, a maths field for each blank, then Check. The blanks form one
 * MathFieldGroup, so leaving a blank for Check never folds its symbol bar away and moves the button.
 */
function FadedTwin({ move, busy, onSend, prompt }: BodyProps) {
  const t = useT()
  const steps = move.twin?.steps ?? []
  const blanks = steps.flatMap((step, index) => (step.blank ? [index] : []))
  const [values, setValues] = useState<string[]>(() => blanks.map(() => ''))
  const ready = blanks.length > 0 && values.every((value) => value.trim() !== '')

  /** Sends one line per blank, in order. */
  function handleSubmit(event: FormEvent) {
    event.preventDefault()
    if (!busy && ready) void onSend({ type: 'TWIN_ANSWERED', payload: { lines: values.map((value) => value.trim()) } })
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-4">
      <Prompt text={move.text} slot={prompt} />
      <TwinQuestion twin={move.twin} />
      {/* One open field at a time, kept open on blur, so Check never moves mid-click. */}
      <MathFieldGroup>
        <ol className="flex flex-col gap-3">
          {steps.map((step, index) => {
            const blank = blanks.indexOf(index)
            const ruleKey = RULE_LABEL[step.rule]
            return (
              <li key={index} className="border-l-2 border-line pl-3">
                {blank === -1 ? (
                  <>
                    <StepLabel n={index + 1} rule={step.rule} />
                    <MathText text={step.text} block className="text-math" />
                  </>
                ) : (
                  <MathField
                    compact
                    label={`${t('twin.fill', { n: index + 1 })}${ruleKey !== undefined ? ` · ${t(ruleKey)}` : ''}`}
                    value={values[blank]}
                    autoFocus={blank === 0}
                    onChange={(text) => setValues((current) => current.map((value, at) => (at === blank ? text : value)))}
                  />
                )}
              </li>
            )
          })}
        </ol>
      </MathFieldGroup>
      <button type="submit" disabled={busy || !ready} className="btn-primary self-start">
        {t('move.check')}
      </button>
    </form>
  )
}

/** "In your own words": a text answer with the optional voice button; the words are sent only when the student taps Send. */
function ExplainWhy({ move, busy, onSend, prompt }: BodyProps) {
  const t = useT()
  const [draft, setDraft] = useState('')
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        const text = draft.trim()
        if (!busy && text !== '') void onSend({ type: 'EXPLANATION_GIVEN', payload: { text } })
      }}
      className="flex flex-col"
    >
      <Prompt text={move.text} slot={prompt} />
      <textarea
        aria-labelledby={prompt.id}
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
        maxLength={MAX_INTENT_TEXT}
        rows={4}
        className="field mt-3"
      />
      <VoiceInput value={draft} onChange={setDraft} maxLength={MAX_INTENT_TEXT} disabled={busy} />
      <button type="submit" disabled={busy || draft.trim() === ''} className="btn-primary mt-4 self-start">
        {t('common.send')}
      </button>
    </form>
  )
}

/** An unseen problem on the student's own: the question, then answer plus compact working. */
function TransferTwin({ move, busy, onSend, prompt }: BodyProps) {
  const t = useT()
  return (
    <div className="flex flex-col gap-4">
      <Prompt text={move.text} slot={prompt} />
      <TwinQuestion twin={move.twin} />
      <WorkingAnswer
        busy={busy}
        submitLabel={t('move.check')}
        maxLines={MAX_TWIN_LINES}
        onSubmit={(lines) => onSend({ type: 'TWIN_ANSWERED', payload: { lines } })}
      />
    </div>
  )
}

/** The separate confirmation before the full answer is shown: yes shows it (and counts as help), no goes back. */
function RevealConfirmation({ move, busy, onSend, prompt }: BodyProps) {
  return (
    <div className="flex flex-col gap-4">
      <Prompt text={move.text} slot={prompt} />
      <div role="group" aria-labelledby={prompt.id} className="flex flex-col gap-2">
        {move.options.map((option) => (
          <OptionButton
            key={option.id}
            option={option}
            busy={busy}
            side={false}
            onChoose={() => void onSend({ type: option.id === 'show_solution' ? 'REVEAL_CONFIRMED' : 'REVEAL_CANCELLED', payload: {} })}
          />
        ))}
      </div>
    </div>
  )
}

// The other actions.

/** Each action, its label and its event, in the order shown. */
const ACTIONS: { id: MoveAction; label: TextKey }[] = [
  { id: 'skip', label: 'action.skip' },
  { id: 'another_way', label: 'action.anotherWay' },
  { id: 'dont_know', label: 'action.dontKnow' },
  { id: 'reveal', label: 'action.reveal' },
  { id: 'stop', label: 'action.stop' },
]

/** The event an action sends. "Show the full answer" only asks: the confirmation is a separate step. */
function actionEvent(action: MoveAction): SessionEvent {
  switch (action) {
    case 'skip':
      return { type: 'SKIPPED', payload: {} }
    case 'another_way':
      return { type: 'ANOTHER_WAY', payload: {} }
    case 'dont_know':
      return { type: 'DONT_KNOW', payload: {} }
    case 'reveal':
      return { type: 'REVEAL_REQUESTED', payload: {} }
    case 'stop':
      return { type: 'STOP_REQUESTED', payload: {} }
  }
}

/** The actions the server allows beside the move's own answer, quietly, in one row. Also used on the map. */
export function MoveActions({ move, busy, onSend }: { move: MoveView; busy: boolean; onSend: MoveSend }) {
  const t = useT()
  const allowed = ACTIONS.filter((action) => move.actions.includes(action.id))
  if (allowed.length === 0) return null
  return (
    <div role="group" aria-label={t('move.otherActions')} className="flex flex-wrap gap-x-1 gap-y-1 border-t border-line pt-3">
      {allowed.map((action) => (
        <button
          key={action.id}
          type="button"
          aria-disabled={busy || undefined}
          onClick={() => {
            if (!busy) void onSend(actionEvent(action.id))
          }}
          className="btn-ghost text-ink-muted"
        >
          {t(action.label)}
        </button>
      ))}
    </div>
  )
}

// Icons: decorative; the words beside each one carry the meaning.

/** Shared frame for the icons below. */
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

/** Bent arrow for the turning point. */
function TurnIcon() {
  return (
    <Icon>
      <path d="M5 20v-6a4 4 0 0 1 4-4h10" />
      <path d="m15 6 4 4-4 4" />
    </Icon>
  )
}

/** Flag for the last safe step. */
function FlagIcon() {
  return (
    <Icon>
      <path d="M5 21V4" />
      <path d="M5 4h11l-2 4 2 4H5" />
    </Icon>
  )
}

/** Tick for a finished step. */
function CheckIcon() {
  return (
    <Icon>
      <path d="m5 12 5 5 9-10" />
    </Icon>
  )
}

/** Speech mark for the note on an answer. */
function NoteIcon() {
  return (
    <Icon>
      <path d="M5 5h14v10H9l-4 4z" />
    </Icon>
  )
}

/** Cross for closing the sheet. */
function CloseIcon() {
  return (
    <Icon>
      <path d="M6 6l12 12M18 6 6 18" />
    </Icon>
  )
}
