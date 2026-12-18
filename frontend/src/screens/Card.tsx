/**
 * The final card (spec 4.8 and 10.1): the outcome in plain words, where the thinking turned, what stayed valid, the
 * new working, the help used, the new-problem result and what is still open, then the Thinking Diff. Also next-day
 * practice: opt-in, kept only in this browser (localStorage), with a clear delete control; the next day it appears on
 * the upload screen, where the student answers it and the server checks it.
 * Part of: UI (card). Talks to api.ts (SessionClient.getCard for GET /api/sessions/{id}/card; checkPractice for
 * POST /api/practice/check), components/ThinkingDiff.tsx, components/MathInput.tsx and i18n.ts. screens/Session.tsx
 * shows the card when tutoring ends (CARD or HONEST_STOP); screens/Upload.tsx shows DuePractice.
 * Every sentence on the card arrives from the server already in the student's language; nothing here judges the work.
 * No score, no colour for the outcome: its words carry it.
 * UI redesign A layout, one idea per section, most important first, colour-coded (always with an icon and words):
 * the outcome as a serif headline with the closing words under it; Where it slipped (turning-point amber: the step,
 * its stage and the possible cause); Why it doesn't work (coral: the named invalid step and its reason); what stayed
 * valid; How you fixed it (green: the Thinking Diff, wrong line in coral, verified new lines in green); What helped
 * (each help step and what it showed); In your own words (verbatim, or "Not yet explained independently"); How to
 * avoid this next time (an amber tip); Try these (practice questions, never their answers) and next-day practice;
 * help used and the new problem side by side; what is still open; the full answer if they asked for it.
 * Why, the help steps, the tip and the practice set come from part B's card fields; a section whose data is missing
 * is left out. The cause is shown only with a turning point: without a break it can only say the cause is unclear.
 * Pre-freeze fix (owner review): "How you fixed it" (green) only when the fix is solved, which the server shows by
 * sending the repaired lines. New work that stopped before that is "Your new working so far", in a neutral style,
 * and its lines that hold say "Holds", not "Verified".
 */
import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from 'react'
import {
  checkPractice,
  MAX_PRACTICE_LINES,
  SessionEndedError,
  type CardView,
  type HelpStep,
  type NodeView,
  type PracticeResult,
  type SessionClient,
} from '../api'
import { MathText, WorkingAnswer } from '../components/MathInput'
import ThinkingDiff from '../components/ThinkingDiff'
import { useT, type TextKey } from '../i18n'

// Next-day practice, kept in this browser only.

/** The one localStorage key the app writes. */
export const PRACTICE_KEY = 'galti-se-seekho.practice'

/** A saved practice question: its text and the local date it was saved. Nothing else is stored. */
export type SavedPractice = { question_text: string; saved_on: string }

/** Today's local date as YYYY-MM-DD. */
export function localDate(now: Date = new Date()): string {
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${now.getFullYear()}-${month}-${day}`
}

/** Saves a practice question for tomorrow, replacing any earlier one; false if the browser would not store it. */
export function savePractice(questionText: string, today: string = localDate()): boolean {
  try {
    const saved: SavedPractice = { question_text: questionText, saved_on: today }
    window.localStorage.setItem(PRACTICE_KEY, JSON.stringify(saved))
    return true
  } catch {
    return false // storage full, or switched off (private browsing)
  }
}

/** The saved practice question, or null if there is none (or it cannot be read). */
export function loadPractice(): SavedPractice | null {
  try {
    const raw = window.localStorage.getItem(PRACTICE_KEY)
    if (raw === null) return null
    const value: unknown = JSON.parse(raw)
    if (typeof value !== 'object' || value === null) return null
    const { question_text, saved_on } = value as Partial<SavedPractice>
    if (typeof question_text !== 'string' || typeof saved_on !== 'string') return null
    return { question_text, saved_on }
  } catch {
    return null
  }
}

/** Deletes the saved practice question from this browser; false if the browser refused. */
export function deletePractice(): boolean {
  try {
    window.localStorage.removeItem(PRACTICE_KEY)
    return true
  } catch {
    return false
  }
}

/** True once the day it was saved has passed. */
export function isDue(saved: SavedPractice, today: string = localDate()): boolean {
  return saved.saved_on < today // YYYY-MM-DD strings sort as dates
}

// The card.

/** Loading, the card, or a failure (with retry). */
type Load = { kind: 'loading' } | { kind: 'ready'; card: CardView } | { kind: 'failed' }

type CardProps = {
  client: SessionClient
  /** The closing move's words (card or honest stop), shown as the heading. */
  heading: string
  /** The map's nodes, for the Thinking Diff (the student's lines with their marks). */
  nodes: NodeView[]
  onBack: () => void
  /** The session has ended on the server (expired or deleted). */
  onEnded: () => void
}

/** The card screen: loads the card, then shows it with the Thinking Diff and the practice offer. */
export default function Card({ client, heading, nodes, onBack, onEnded }: CardProps) {
  const t = useT()
  const [load, setLoad] = useState<Load>({ kind: 'loading' })
  const headingRef = useRef<HTMLHeadingElement>(null)
  const request = useRef(0)

  /** Fetches the card; a late reply from an earlier attempt is dropped. */
  const fetchCard = useCallback(() => {
    const id = ++request.current
    setLoad({ kind: 'loading' })
    client.getCard().then(
      (card) => {
        if (request.current === id) setLoad({ kind: 'ready', card })
      },
      (error: unknown) => {
        if (request.current !== id) return
        if (error instanceof SessionEndedError) onEnded()
        else setLoad({ kind: 'failed' })
      },
    )
  }, [client, onEnded])

  useEffect(() => {
    fetchCard()
    return () => {
      request.current += 1
    }
  }, [fetchCard])

  // The heading takes focus when the card appears, so a screen reader starts at the top; and again once the card has
  // loaded, when the heading becomes the outcome (after a retry, the Retry button that had focus is gone).
  useEffect(() => headingRef.current?.focus(), [])
  useEffect(() => {
    if (load.kind === 'ready') headingRef.current?.focus()
  }, [load.kind])

  return (
    <div className="flex flex-col gap-stack">
      <div className="flex flex-col gap-2">
        {/* The outcome is the headline; the closing words sit under it. No colour for the outcome: its words carry it. */}
        <h2 ref={headingRef} tabIndex={-1} className="font-display text-title font-semibold tracking-tight text-balance outline-none">
          {load.kind === 'ready' ? load.card.outcome_label : heading}
        </h2>
        {load.kind === 'ready' && <p className="text-ink-muted">{heading}</p>}
      </div>
      <div role="status" className="text-small empty:hidden">
        {load.kind === 'loading' && <span className="text-ink-muted">{t('session.loading')}</span>}
        {load.kind === 'failed' && t('card.loadFailed')}
      </div>
      {load.kind === 'failed' && (
        <button type="button" onClick={fetchCard} className="btn-secondary self-start">
          {t('action.retry')}
        </button>
      )}
      {load.kind === 'ready' && <CardBody card={load.card} nodes={nodes} />}
      <button type="button" onClick={onBack} className="btn-quiet self-start">
        {t('action.startAgain')}
      </button>
    </div>
  )
}

/** How each kind of help step is named on the card. */
const HELP_LABEL: Record<HelpStep['kind'], TextKey> = {
  probe: 'help.probe',
  counterexample: 'help.counterexample',
  picture: 'help.picture',
  worked: 'help.worked',
  faded: 'help.faded',
}

/** True for a sentence worth showing: present and not blank. */
function hasText(text: string | null | undefined): text is string {
  return typeof text === 'string' && text.trim() !== ''
}

/**
 * The card's content, once loaded: one section per idea, most important first. A section whose data is missing (an
 * older card, or nothing to say) is left out entirely rather than shown empty.
 */
function CardBody({ card, nodes }: { card: CardView; nodes: NodeView[] }) {
  const t = useT()
  const { summary } = card
  const breakPoint = summary.break_point
  const helpSteps = summary.help_steps ?? []
  const practiceSet = card.practice_set ?? []
  // Only a solved fix has repaired lines (backend tutor.py sets them when the replay reaches a verified answer).
  const solved = summary.repaired.length > 0
  const newWork = solved || card.diff.revised.length > 0
  return (
    <>
      {breakPoint !== null && (
        <Block title={t('card.slipped')} icon={<TurnIcon />} tone="turn">
          {breakPoint.title !== null && <p className="text-heading font-semibold">{breakPoint.title}</p>}
          <MathLines lines={breakPoint.lines} />
          <p className="text-small text-ink-muted">{breakPoint.stage}</p>
          <p>{summary.cause}</p>
        </Block>
      )}

      {hasText(summary.why) && (
        <Block title={t('card.why')} icon={<CrossCircleIcon />} tone="wrong">
          <p>{summary.why}</p>
        </Block>
      )}

      {summary.stayed_valid.length > 0 && (
        <Block title={t('card.stayedValid')} icon={<FlagIcon />}>
          <MathLines lines={summary.stayed_valid} />
        </Block>
      )}

      {newWork && (
        // The new working is the diff's revised side (the same lines), so it is shown there rather than twice. Green
        // and "How you fixed it" only once solved; before that a neutral "Your new working so far".
        <section className={`card flex flex-col gap-4 p-card ${solved ? 'border-l-4 border-l-repair' : ''}`}>
          {card.diff.revised.length > 0 ? (
            <ThinkingDiff
              diff={card.diff}
              nodes={nodes}
              solved={solved}
              title={
                solved ? (
                  <span className="flex items-start gap-2 text-repair">
                    <CheckCircleIcon />
                    {t('card.fixed')}
                  </span>
                ) : (
                  <span className="flex items-start gap-2">
                    <PencilIcon />
                    {t('card.newWorkSoFar')}
                  </span>
                )
              }
            />
          ) : (
            <>
              <h3 className="flex items-start gap-2 text-heading font-semibold text-repair">
                <CheckCircleIcon />
                {t('card.fixed')}
              </h3>
              <MathLines lines={summary.repaired} />
            </>
          )}
        </section>
      )}

      {helpSteps.length > 0 && (
        <Block title={t('card.helped')} icon={<StepsIcon />} tone="help">
          <ol className="flex flex-col gap-3">
            {helpSteps.map((step, index) => {
              const label = HELP_LABEL[step.kind] as TextKey | undefined // a kind this UI does not know yet shows no tag
              return (
                <li key={index} className="flex flex-col items-start gap-1">
                  {label !== undefined && <span className="chip border-action/30 bg-action-soft text-action-strong">{t(label)}</span>}
                  <p>{step.text}</p>
                </li>
              )
            })}
          </ol>
        </Block>
      )}

      {(summary.explanation !== null || summary.explanation_note !== null) && (
        <Block title={t('card.ownWords')} icon={<QuoteIcon />}>
          {summary.explanation !== null && (
            <blockquote className="border-l-2 border-action/40 pl-3 font-display text-heading whitespace-pre-wrap">
              {summary.explanation}
            </blockquote>
          )}
          {summary.explanation_note !== null && (
            <p className="flex items-center gap-2 text-small text-ink-muted">
              <DottedCircleIcon />
              {summary.explanation_note}
            </p>
          )}
        </Block>
      )}

      {hasText(summary.avoid_tip) && (
        <Block title={t('card.avoid')} icon={<BulbIcon />} tone="tip">
          <p>{summary.avoid_tip}</p>
        </Block>
      )}

      {practiceSet.length > 0 && (
        <Block title={t('card.tryThese')} icon={<PencilIcon />}>
          <p className="text-small text-ink-muted">{t('card.tryTheseNote')}</p>
          <ol className="flex flex-col gap-2">
            {practiceSet.map((question, index) => (
              <li key={question.id} className="flex items-start gap-3 rounded-field bg-paper-deep px-4 py-2">
                <span aria-hidden="true" className="pt-1 text-small font-semibold text-action tabular-nums">
                  {index + 1}
                </span>
                <div className="min-w-0 flex-1 overflow-x-auto text-math">
                  <MathText text={question.question_text} />
                </div>
              </li>
            ))}
          </ol>
        </Block>
      )}

      {card.practice !== null && <PracticeOffer questionText={card.practice.question_text} />}

      <div className="grid gap-stack sm:grid-cols-2">
        <Block title={t('card.help')} icon={<HandIcon />}>
          <p>{summary.assistance}</p>
        </Block>
        <Block title={t('card.transfer')} icon={<TwinIcon />}>
          <p>{summary.transfer}</p>
        </Block>
      </div>

      {summary.open_issues.length > 0 && (
        <Block title={t('card.open')} icon={<DottedCircleIcon />}>
          <ul className="flex list-disc flex-col gap-1 pl-5">
            {summary.open_issues.map((issue, index) => (
              <li key={index}>{issue}</li>
            ))}
          </ul>
        </Block>
      )}

      {card.revealed_answer !== null && (
        <Block title={t('card.answer')} icon={<KeyIcon />}>
          <div className="overflow-x-auto">
            <MathText text={card.revealed_answer} block className="text-math" />
          </div>
        </Block>
      )}
    </>
  )
}

/** The look of each kind of section: an accent line and a title colour; colour never alone (each has an icon and words). */
const TONE = {
  plain: { box: '', title: 'text-ink' },
  turn: { box: 'border-l-4 border-l-turn', title: 'text-turn' }, // where it slipped: the turning-point amber
  wrong: { box: 'border-l-4 border-l-wrong', title: 'text-wrong' }, // why it doesn't work: coral
  help: { box: 'border-l-4 border-l-action', title: 'text-action' }, // what helped: indigo
  tip: { box: 'border-turn-wash bg-turn-soft', title: 'text-turn-ink' }, // how to avoid it: an amber tip
} as const

/** One section of the card: a titled white card, coloured by its kind. */
function Block({ title, icon, tone = 'plain', children }: { title: string; icon: ReactNode; tone?: keyof typeof TONE; children: ReactNode }) {
  const headingId = useId()
  const look = TONE[tone]
  return (
    <section aria-labelledby={headingId} className={`card flex min-w-0 flex-col gap-3 p-card ${look.box}`}>
      <h3 id={headingId} className={`flex items-start gap-2 text-heading font-semibold ${look.title}`}>
        {icon}
        {title}
      </h3>
      <div className="flex min-w-0 flex-col gap-2">{children}</div>
    </section>
  )
}

/** Maths lines, each on its own row; a long one scrolls sideways rather than being clipped. */
function MathLines({ lines }: { lines: string[] }) {
  if (lines.length === 0) return null
  return (
    <div className="flex min-w-0 flex-col gap-1 overflow-x-auto rounded-field bg-paper-deep px-4 py-2">
      {lines.map((line, index) => (
        <MathText key={index} text={line} block className="text-math" />
      ))}
    </div>
  )
}

/** The practice offer: save the question for tomorrow (opt-in), and delete it again. */
function PracticeOffer({ questionText }: { questionText: string }) {
  const t = useT()
  const headingId = useId()
  const [saved, setSaved] = useState(() => loadPractice()?.question_text === questionText)
  const [note, setNote] = useState<TextKey | null>(null)
  const saveRef = useRef<HTMLButtonElement>(null)
  const deleteRef = useRef<HTMLButtonElement>(null)

  /** Saves the question in this browser. */
  function save() {
    if (savePractice(questionText)) {
      setSaved(true)
      setNote('practice.saved')
    } else {
      setNote('practice.storageFailed')
    }
  }

  /** Deletes it from this browser. */
  function remove() {
    if (deletePractice()) {
      setSaved(false)
      setNote('practice.deleted')
    } else {
      setNote('practice.storageFailed')
    }
  }

  // Keep focus on the control that replaced the one just pressed.
  useEffect(() => {
    if (note === null) return
    ;(saved ? deleteRef : saveRef).current?.focus()
  }, [saved, note])

  return (
    <section aria-labelledby={headingId} className="card flex flex-col gap-3 p-card">
      <h3 id={headingId} className="text-heading font-semibold">
        {t('practice.title')}
      </h3>
      {!saved && <p className="text-small text-ink-muted">{t('practice.offer')}</p>}
      <p role="status" className="text-small">
        {note !== null && t(note)}
      </p>
      {saved ? (
        <button ref={deleteRef} type="button" onClick={remove} className="btn-quiet self-start">
          <TrashIcon />
          {t('practice.delete')}
        </button>
      ) : (
        <button ref={saveRef} type="button" onClick={save} className="btn-secondary self-start">
          {t('practice.save')}
        </button>
      )}
    </section>
  )
}

// The next day, on the upload screen.

/** What the practice check said, in plain words. */
function resultText(result: PracticeResult): TextKey {
  if (result.status === 'CORRECT') return result.answer_only ? 'practice.answerOnly' : 'practice.correct'
  if (result.status === 'INCORRECT') return 'practice.incorrect'
  return 'practice.unverified'
}

/**
 * The saved practice question on the upload screen. Before it is due: a short note and Delete. Once due: the
 * question, answer plus working, the server's check in plain words, and Delete. Nothing shows when none is saved.
 */
export function DuePractice() {
  const t = useT()
  const headingId = useId()
  const [saved, setSaved] = useState<SavedPractice | null>(() => loadPractice())
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<TextKey | null>(null)

  /** Sends the lines to the stateless practice check; a failure keeps every line for another try. */
  async function check(lines: string[]) {
    if (saved === null || busy) return
    setBusy(true)
    setNote(null)
    try {
      setNote(resultText(await checkPractice(saved.question_text, lines)))
    } catch {
      setNote('practice.checkFailed')
    } finally {
      setBusy(false)
    }
  }

  /** Deletes the question from this browser. */
  function remove() {
    if (deletePractice()) {
      setSaved(null)
      setNote('practice.deleted')
    } else {
      setNote('practice.storageFailed')
    }
  }

  if (saved === null) {
    // Kept mounted after a delete, so the confirmation is announced.
    return (
      <p role="status" className="text-small empty:hidden">
        {note !== null && t(note)}
      </p>
    )
  }

  const due = isDue(saved)
  return (
    <section aria-labelledby={headingId} className="card flex flex-col gap-3 p-card">
      <h2 id={headingId} className="text-heading font-semibold">
        {due ? t('practice.dueTitle') : t('practice.title')}
      </h2>
      {due ? (
        <>
          <p className="text-small text-ink-muted">{t('practice.dueNote')}</p>
          <div className="overflow-x-auto">
            <MathText text={saved.question_text} block className="text-math" />
          </div>
          <WorkingAnswer busy={busy} submitLabel={t('move.check')} maxLines={MAX_PRACTICE_LINES} onSubmit={check} />
        </>
      ) : (
        <p className="text-small text-ink-muted">{t('practice.savedNote')}</p>
      )}
      <p role="status" className="text-small">
        {busy ? <span className="text-ink-muted">{t('session.sending')}</span> : note !== null && t(note)}
      </p>
      <button type="button" onClick={remove} className="btn-quiet self-start">
        <TrashIcon />
        {t('practice.delete')}
      </button>
    </section>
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
      className="mt-1 size-4 shrink-0"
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

/** Flag for what stayed valid (the last safe ground). */
function FlagIcon() {
  return (
    <Icon>
      <path d="M5 21V4" />
      <path d="M5 4h11l-2 4 2 4H5" />
    </Icon>
  )
}

/** Open hand for the help used. */
function HandIcon() {
  return (
    <Icon>
      <path d="M7 11V6a1.5 1.5 0 0 1 3 0v4" />
      <path d="M10 10V4.5a1.5 1.5 0 0 1 3 0V10" />
      <path d="M13 10V5.5a1.5 1.5 0 0 1 3 0V12" />
      <path d="M16 9.5a1.5 1.5 0 0 1 3 0V14a7 7 0 0 1-7 7h-.5A6.5 6.5 0 0 1 6 17.5L4.2 13a1.5 1.5 0 0 1 2.6-1.4L8 13" />
    </Icon>
  )
}

/** Two overlapping squares for the new (twin) problem. */
function TwinIcon() {
  return (
    <Icon>
      <rect x="4" y="4" width="11" height="11" rx="2" />
      <rect x="9" y="9" width="11" height="11" rx="2" />
    </Icon>
  )
}

/** Quote mark for the student's own words. */
function QuoteIcon() {
  return (
    <Icon>
      <path d="M5 5h14v10H9l-4 4z" />
    </Icon>
  )
}

/** Key for the full answer the student asked to see. */
function KeyIcon() {
  return (
    <Icon>
      <circle cx="8" cy="15" r="4" />
      <path d="m11 12 8-8M16 7l2 2" />
    </Icon>
  )
}

/** Dotted circle for "not yet explained independently". */
function DottedCircleIcon() {
  return (
    <Icon>
      <circle cx="12" cy="12" r="8" strokeDasharray="2 3" />
    </Icon>
  )
}

/** Bin for Delete. */
function TrashIcon() {
  return (
    <Icon>
      <path d="M4 7h16" />
      <path d="M10 11v6M14 11v6" />
      <path d="M6 7l1 13h10l1-13" />
      <path d="M9 7V4h6v3" />
    </Icon>
  )
}

/** Crossed circle for why the step does not work. */
function CrossCircleIcon() {
  return (
    <Icon>
      <circle cx="12" cy="12" r="8" />
      <path d="m9.5 9.5 5 5M14.5 9.5l-5 5" />
    </Icon>
  )
}

/** Ticked circle for how it was fixed. */
function CheckCircleIcon() {
  return (
    <Icon>
      <circle cx="12" cy="12" r="8" />
      <path d="m8.5 12 2.5 2.5 4.5-5" />
    </Icon>
  )
}

/** Rising steps for the help steps, one after another. */
function StepsIcon() {
  return (
    <Icon>
      <path d="M4 19h5v-5h5V9h5V4" />
    </Icon>
  )
}

/** Light bulb for the tip on avoiding this next time. */
function BulbIcon() {
  return (
    <Icon>
      <path d="M9 18h6M10 21h4" />
      <path d="M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z" />
    </Icon>
  )
}

/** Pencil for questions to try, and for new working that is not finished yet. */
function PencilIcon() {
  return (
    <Icon>
      <path d="M4 20h4L19 9l-4-4L4 16z" />
      <path d="m13.5 6.5 4 4" />
    </Icon>
  )
}
