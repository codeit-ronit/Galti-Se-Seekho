/**
 * Thinking Diff: what changed in the student's working. A toggle "My original / My revised / Compare" (spec 4.8).
 * Part of: UI (final card). Used by screens/Card.tsx; talks to api.ts (card and map types), i18n.ts and
 * components/ThinkingMap.tsx (written lines, shown exactly as on the map).
 * Both sides are the student's own lines: the original steps as written (crossed-out and margin work kept as such),
 * and the lines they typed when trying again. Nothing is generated and the original is never rewritten.
 * - My original: every step, with the turning point, the last safe step and the steps built on the turn marked.
 * - My revised: the steps kept up to the last safe step, then the new lines (each with its checked status).
 * - Compare (the default): the kept steps once, then the original from the turn beside the new lines.
 * Meaning never rests on colour: each mark has an icon or a line style and a word.
 * M6 part 3 (D46) polish: the kept steps carry the last-safe flag in their title, and on wider screens Compare puts
 * an arrow between the original and the revised side.
 * UI redesign A: the wrong line (the turning point) is coral with a cross, verified new lines are green with a tick,
 * each on a soft tint with its word; the card can give the diff its own title ("How you fixed it").
 * Pre-freeze fix (owner review): a new line that holds says "Verified" only when the fix is solved (the card says so);
 * before that it says "Holds", as on the map, so no line reads as a verified answer.
 */
import { useId, useState, type ReactNode } from 'react'
import type { CardDiff, NodeStatus, NodeView, WrittenLine } from '../api'
import { useT, type TextKey } from '../i18n'
import { WrittenLines } from './ThinkingMap'

/** Which side the toggle shows. */
type DiffMode = 'original' | 'revised' | 'compare'

const MODES: { value: DiffMode; label: TextKey }[] = [
  { value: 'original', label: 'diff.original' },
  { value: 'revised', label: 'diff.revised' },
  { value: 'compare', label: 'diff.compare' },
]

/** How an original step stood: the last safe step, the turn, built on the turn, or none of these. */
type Role = 'last_safe' | 'turning_point' | 'based_on_earlier' | null

/** One original step as the diff shows it. */
type OriginalStep = { id: string; lines: WrittenLine[]; role: Role; kept: boolean }

/** One new line, with the status the server gave it (verified, not checked, or none). */
type NewLine = { id: string; lines: WrittenLine[]; status: NodeStatus | null }

/**
 * The original steps in map order (crossed-out work after the step it hangs from), marked from the card's diff.
 * Without map nodes, the card's own original lines are used, one per step.
 */
function originalSteps(diff: CardDiff, nodes: NodeView[]): OriginalStep[] {
  const written = nodes.filter((node) => node.branch === 'original')
  if (written.length === 0) {
    return diff.original.map((text, index) => ({ id: `o${index}`, lines: [{ id: `o${index}`, text, mark: 'main' }], role: null, kept: false }))
  }
  const safeIndex = diff.last_safe === null ? -1 : written.findIndex((node) => node.id === diff.last_safe)
  const steps: OriginalStep[] = []
  written.forEach((node, index) => {
    const role: Role =
      node.id === diff.turning_point ? 'turning_point' : node.id === diff.last_safe ? 'last_safe' : node.status === 'based_on_earlier' ? 'based_on_earlier' : null
    steps.push({ id: node.id, lines: node.lines, role, kept: index <= safeIndex })
    for (const crossed of nodes.filter((other) => other.branch === 'abandoned' && other.depends_on[0] === node.id)) {
      steps.push({ id: crossed.id, lines: crossed.lines, role: null, kept: index < safeIndex })
    }
  })
  return steps
}

/** The new lines: the map's replay lines when they match the card (they carry statuses), else the card's lines. */
function newLines(diff: CardDiff, nodes: NodeView[]): NewLine[] {
  const typed = nodes.filter((node) => node.branch === 'replay')
  const matches = typed.length === diff.revised.length && typed.every((node, index) => node.lines[0]?.text === diff.revised[index])
  if (matches) return typed.map((node) => ({ id: node.id, lines: node.lines, status: node.status }))
  return diff.revised.map((text, index) => ({ id: `n${index}`, lines: [{ id: `n${index}`, text, mark: 'typed' }], status: null }))
}

type ThinkingDiffProps = {
  diff: CardDiff
  nodes: NodeView[]
  /** The heading, if not "Thinking Diff" (the card calls it "How you fixed it", with its icon). */
  title?: ReactNode
  /** The fix reached a verified complete answer: lines that hold say "Verified"; otherwise "Holds". */
  solved: boolean
}

/** The toggle and the chosen view of the diff. */
export default function ThinkingDiff({ diff, nodes, title, solved }: ThinkingDiffProps) {
  const t = useT()
  const [mode, setMode] = useState<DiffMode>('compare')
  const name = useId()
  const headingId = useId()
  const steps = originalSteps(diff, nodes)
  const fresh = newLines(diff, nodes)
  const kept = steps.filter((step) => step.kept)
  const changed = steps.filter((step) => !step.kept)

  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 id={headingId} className="text-heading font-semibold">
          {title ?? t('diff.title')}
        </h3>
        <fieldset>
          <legend className="sr-only">{t('diff.legend')}</legend>
          <div className="segmented">
            {MODES.map((option) => (
              <label key={option.value}>
                <input
                  type="radio"
                  name={name}
                  value={option.value}
                  checked={mode === option.value}
                  onChange={() => setMode(option.value)}
                  className="sr-only"
                />
                <span className="segment px-3">
                  {mode === option.value && <TickIcon />}
                  {t(option.label)}
                </span>
              </label>
            ))}
          </div>
        </fieldset>
      </div>

      {mode === 'original' && (
        <Column title={t('diff.original')}>
          {steps.map((step) => (
            <OriginalRow key={step.id} step={step} />
          ))}
        </Column>
      )}

      {mode === 'revised' && (
        <Column title={t('diff.revised')}>
          {kept.map((step) => (
            <KeptRow key={step.id} step={step} />
          ))}
          <NewRows lines={fresh} solved={solved} />
        </Column>
      )}

      {mode === 'compare' && (
        <div className="flex flex-col gap-4">
          {kept.length > 0 && (
            <Column title={t('diff.kept')} icon={<FlagIcon />}>
              {kept.map((step) => (
                <KeptRow key={step.id} step={step} />
              ))}
            </Column>
          )}
          <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]">
            <Column title={t('diff.original')}>
              {changed.map((step) => (
                <OriginalRow key={step.id} step={step} />
              ))}
            </Column>
            <div aria-hidden="true" className="hidden place-items-center text-ink-muted md:grid">
              <ArrowIcon />
            </div>
            <Column title={t('diff.revised')}>
              <NewRows lines={fresh} solved={solved} />
            </Column>
          </div>
        </div>
      )}
    </section>
  )
}

/** A titled list of lines. */
function Column({ title, icon, children }: { title: string; icon?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-3 rounded-field bg-paper-deep p-4">
      <h4 className="flex items-center gap-1.5 text-small font-semibold">
        {icon}
        {title}
      </h4>
      <ul className="flex flex-col gap-2">{children}</ul>
    </div>
  )
}

/** How each original mark looks: a line style, an icon and a word. */
const ROLE_STYLE: Record<Exclude<Role, null>, { label: TextKey; row: string; tag: string; icon: ReactNode }> = {
  last_safe: { label: 'status.lastSafe', row: 'border-l-2 border-action pl-3', tag: '', icon: <FlagIcon /> },
  // The wrong line: coral, with a cross and the words "Turning point".
  turning_point: { label: 'status.turningPoint', row: 'rounded-r-field border-l-4 border-wrong bg-wrong-soft py-1.5 pr-3 pl-3', tag: 'text-wrong', icon: <CrossCircleIcon /> },
  based_on_earlier: { label: 'status.basedOnEarlier', row: 'border-l-2 border-dashed border-carried pl-3 text-carried', tag: '', icon: <LinkIcon /> },
}

/** An original step, with its mark if it has one. */
function OriginalRow({ step }: { step: OriginalStep }) {
  const t = useT()
  const style = step.role === null ? null : ROLE_STYLE[step.role]
  return (
    <li className={style?.row ?? 'pl-3.5'}>
      {style !== null && (
        <span className={`flex items-center gap-1.5 text-tiny font-semibold ${style.tag}`}>
          {style.icon}
          {t(style.label)}
        </span>
      )}
      <WrittenLines lines={step.lines} />
    </li>
  )
}

/** A step kept as it was (up to the last safe step). */
function KeptRow({ step }: { step: OriginalStep }) {
  return (
    <li className="pl-3.5">
      <WrittenLines lines={step.lines} />
    </li>
  )
}

/**
 * The new lines, each labelled New, or where the server checked that it holds, Verified (the fix is solved) or Holds
 * (not yet); or a note when there are none.
 */
function NewRows({ lines, solved }: { lines: NewLine[]; solved: boolean }) {
  const t = useT()
  if (lines.length === 0) return <li className="text-small text-ink-muted">{t('diff.noRevised')}</li>
  return (
    <>
      {lines.map((line) => {
        const holds = line.status === 'verified'
        return (
          <li
            key={line.id}
            className={holds ? 'rounded-r-field border-l-4 border-repair bg-repair-soft py-1.5 pr-3 pl-3' : 'border-l-2 border-line pl-3'}
          >
            <span className={`flex items-center gap-1.5 text-tiny ${holds ? 'font-semibold text-repair' : 'font-medium text-ink-muted'}`}>
              {holds ? <CheckCircleIcon /> : <PlusIcon />}
              {holds ? t(solved ? 'status.verified' : 'status.holds') : t('diff.new')}
            </span>
            <WrittenLines lines={line.lines} />
          </li>
        )
      })}
    </>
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
      className="size-3.5 shrink-0"
    >
      {children}
    </svg>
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

/** Chain link for a step built on the turn. */
function LinkIcon() {
  return (
    <Icon>
      <path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1" />
      <path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1" />
    </Icon>
  )
}

/** Ticked circle for a verified new line. */
function CheckCircleIcon() {
  return (
    <Icon>
      <circle cx="12" cy="12" r="8" />
      <path d="m8.5 12 2.5 2.5 4.5-5" />
    </Icon>
  )
}

/** Arrow from the original side to the revised side. */
function ArrowIcon() {
  return (
    <Icon>
      <path d="M5 12h14" />
      <path d="m13 6 6 6-6 6" />
    </Icon>
  )
}

/** Plus for a new line. */
function PlusIcon() {
  return (
    <Icon>
      <path d="M12 6v12M6 12h12" />
    </Icon>
  )
}

/** Crossed circle for the wrong line (the turning point). */
function CrossCircleIcon() {
  return (
    <Icon>
      <circle cx="12" cy="12" r="8" />
      <path d="m9.5 9.5 5 5M14.5 9.5l-5 5" />
    </Icon>
  )
}

/** Tick in the chosen segment, so the choice never rests on colour alone. */
function TickIcon() {
  return (
    <Icon>
      <path d="m5 12 5 5 9-10" />
    </Icon>
  )
}
