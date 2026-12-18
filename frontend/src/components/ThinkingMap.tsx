/**
 * Thinking Map: the student's steps as connected cards. Each card shows the step title, the working as written and a
 * tentative first-person interpretation, with the question "Does this describe your approach?".
 * Part of: UI (graph view). Talks to api.ts for the view and event types (screens/Session.tsx sends the events), to
 * components/MathInput.tsx for maths display and input, components/VoiceInput.tsx for the optional microphone, and
 * i18n.ts for every label (card titles and interpretations arrive from the server already in the student's language).
 * Sub-components, in order: NodeCard (one step), LocateButton ("It changes here"), SourceCorrection ("That isn't what
 * I wrote", offered during any move: SOURCE_CORRECTED with the step id, the corrected line and the card's own question
 * move id, or the open move's id when the card asks nothing; a line sent back unchanged says "Nothing changed"),
 * WrittenLines (crossed-out and margin work shown as such), CardReply and IntentQuestion (the three replies),
 * ReinterpretPanel (the reinterpretation sheet: a bottom sheet on phones, an inline expansion on desktop),
 * ReplayBlock (new lines under the last safe step) and TypedLine (one typed line, with a coral line's explanation).
 * The map shows only statuses the view carries, so no card looks wrong before the server reveals it. A tick next to
 * "That's my thinking" stays neutral ink: it confirms intent, not correct maths.
 * Rewind and replay: the last safe step is highlighted and the steps built on the turn are grey and dashed ("Based on
 * earlier result"), as the server marks them. The original cards never change; typed lines form their own branch and
 * stay after the replay closes, and the corrected answer is never copied into the original steps.
 * Tutoring (M6 part 2) adds, from screens/Session.tsx: the steps a locate move lets the student tap and the open replay
 * move's wording and actions (UI redesign B: on desktop the open replay and every other move sit in the coach panel).
 * M6 part 3 (D46): once the server reveals the turning point (the student's tick on it, their locate tap, or the
 * policy), that card is marked "Caught it! This is where it slipped." in deeper amber with the turn icon; every card is
 * neutral before that, and the replay statuses ("Turning point", "Last safe step") replace the mark once they
 * arrive.
 * M6 part 4: the mark reads "Caught it! This is where it slipped." on a filled amber badge, the card gets a deeper
 * wash, a stronger border and a short entrance (none under reduced motion). bringIntoView() is how every newly
 * opened panel (the sheet, the locate prompt, the replay branch) takes focus and scrolls smoothly into view.
 * UI redesign B: fewer boxes. Only the numbered steps are cards, on a simple timeline (number circles joined by a line,
 * dashed where the next step no longer stands on a safe route); crossed-out work and margin notes are small inline
 * annotations inside their step. A step the student confirmed whose maths holds (the view's `holds`, never before the
 * tick and never on the break or a carried-forward step) gets a green tick drawn in, "Holds" and a light green border.
 * ReplayBlock (also placed in the desktop coach panel by screens/Session.tsx) shows each typed line green with
 * "Holds" or coral when it doesn't hold; a coral line carries the server's tagline, one explanation and one hint right
 * under it (wrong_line), and the field for the next line follows in the same block. When the replay reaches a verified
 * complete answer (replay_solved) the whole block turns green with "Fixed it!". Every colour comes with an icon and words.
 * Pre-freeze fix (owner review): a typed line that holds but is not an answer yet (unfinished_line: the unknown is still
 * on the right side) stays green with "Holds", then says "True, but not there yet!" in indigo with the server's note and
 * one hint, and the field asks for the next line. Hints use the indigo bulb (amber is kept for the turning point).
 * Every line fits its box: main and margin lines wrap after an operator (and shrink if they can't break), crossed-out
 * lines shrink; a margin line has a small "Margin" tag before it.
 */
import { useEffect, useId, useLayoutEffect, useRef, useState, useSyncExternalStore, type ReactNode, type Ref } from 'react'
import { flushSync } from 'react-dom'
import {
  MAX_INTENT_TEXT,
  type CardAsk,
  type IntentAction,
  type IntentStatus,
  type IntentView,
  type NodeStatus,
  type NodeView,
  type SessionEvent,
  type StudentView,
  type WrittenLine,
  type WrongLine,
} from '../api'
import { useT, type TextKey } from '../i18n'
import { MathInput, MathText } from './MathInput'
import Visual from './Visuals'
import VoiceInput from './VoiceInput'

/** Wording of each reply. The ids sent to the server never depend on this text. */
const REPLY_LABEL: Record<IntentAction, TextKey> = {
  confirm: 'reply.confirm',
  not_quite: 'reply.notQuite',
  unsure: 'reply.unsure',
}

/** How each revealed status looks. Colour always comes with an icon, a label and, for dependent steps, a dashed line. */
const STATUS_STYLE: Record<NodeStatus, { label: TextKey; icon: ReactNode; text: string; card: string; number: string }> = {
  last_safe: {
    label: 'status.lastSafe',
    icon: <FlagIcon />,
    text: 'text-action',
    card: 'border-action ring-1 ring-action',
    number: 'border-action bg-action text-on-action',
  },
  turning_point: {
    label: 'status.turningPoint',
    icon: <TurnIcon />,
    text: 'text-turn',
    card: 'border-turn bg-turn-soft',
    number: 'border-turn bg-surface text-turn',
  },
  based_on_earlier: {
    label: 'status.basedOnEarlier',
    icon: <LinkIcon />,
    text: 'text-carried',
    card: 'border-dashed border-carried text-carried shadow-none',
    number: 'border-dashed border-carried text-carried',
  },
  not_checked: {
    label: 'status.notChecked',
    icon: <DottedCircleIcon />,
    text: 'text-carried',
    card: '',
    number: 'border-line text-ink-muted',
  },
  // A typed line that checks out: it holds (UI redesign B wording), with the tick drawn in.
  verified: {
    label: 'status.holds',
    icon: <DrawnTick />,
    text: 'text-repair',
    card: 'border-repair bg-repair-soft',
    number: 'border-repair bg-surface text-repair',
  },
  does_not_hold: {
    label: 'status.doesNotHold',
    icon: <CrossCircleIcon />,
    text: 'text-wrong',
    card: 'border-wrong bg-wrong-soft',
    number: 'border-wrong bg-surface text-wrong',
  },
}

/** A confirmed step whose maths holds: a light green border and a green number, with "Holds" and its tick. */
const HOLDS_STYLE = { card: 'border-repair/50', number: 'border-repair bg-repair text-on-action' }

// The map.

/** A node with a question open, so it has both an interpretation and a move to answer. */
type AskingNode = NodeView & { ask: CardAsk; intent: IntentView }

/** True when the node is asking the student something now. */
function isAsking(node: NodeView): node is AskingNode {
  return node.ask !== null && node.intent !== null
}

/** Locate: the steps the student may tap ("It changes here"), and the open move a tap answers. */
export type LocateTap = { moveId: string; nodes: string[] }

/**
 * The open replay move (live tutoring only; the sample has none): its id (a new one scrolls the branch into view and
 * focuses the field), wording and other actions; lead goes first.
 */
export type ReplayExtras = { id: string; prompt: string; actions: ReactNode; lead?: ReactNode }

/**
 * A newly opened panel takes keyboard focus (on `target`, usually its heading) and scrolls into view: smoothly, or at
 * once when the student prefers reduced motion. Focus does not scroll by itself, so the scroll is the smooth one.
 * "nearest" keeps a panel that is already in view still, and shows a tall one from its top.
 */
export function bringIntoView(panel: HTMLElement | null, target: HTMLElement | null = panel) {
  target?.focus({ preventScroll: true })
  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
  panel?.scrollIntoView?.({ behavior: reduced ? 'auto' : 'smooth', block: 'nearest' })
}

/** How a source correction went: applied, refused because the line already says that, or not saved (said elsewhere). */
export type CorrectionResult = 'applied' | 'unchanged' | 'failed'

/** Sends "That isn't what I wrote" for a step, with the move id of that card's open question. */
export type CorrectSource = (moveId: string, nodeId: string, text: string) => Promise<CorrectionResult>

type ThinkingMapProps = {
  view: StudentView
  busy: boolean
  /** Sample mode: the fixed sample wording of a revised interpretation is labelled as such. */
  sample: boolean
  /** Sends one event; resolves to the new view once it is shown, or null if the event was not applied. */
  onEvent: (moveId: string, event: SessionEvent) => Promise<StudentView | null>
  locate?: LocateTap | null
  replay?: ReplayExtras | null
  /** Desktop: the open replay sits in the coach panel (screens/Session.tsx), so the map leaves it out until it closes. */
  replayInCoach?: boolean
  /** "That isn't what I wrote" on the steps; null hides it (sample, once a replay has opened, after tutoring). */
  onCorrectSource?: CorrectSource | null
  /** The move id a correction goes with on a card that asks nothing itself (an open card question, or the open move). */
  correctionMoveId?: string | null
  /** The revealed turning point (the view's turning_point): that card is marked; null keeps every card neutral. */
  turningPoint?: string | null
}

/** The Thinking Map: original steps in order on a timeline, crossed-out work inside its step, and the replay block. */
export default function ThinkingMap(props: ThinkingMapProps) {
  const { view, busy, sample, onEvent, locate = null, replay = null, replayInCoach = false, onCorrectSource = null, correctionMoveId = null } = props
  const turningPoint = props.turningPoint ?? null
  const t = useT()
  const [sheetNodeId, setSheetNodeId] = useState<string | null>(null)
  const [draft, setDraft] = useState('') // kept here so a rotation between sheet and inline layouts loses nothing
  const cards = useRef(new Map<string, HTMLElement>())
  const sheetHeadingId = useId()
  const desktop = useIsDesktop()

  const nodes = view.graph?.nodes ?? []
  const original = nodes.filter((node) => node.branch === 'original')
  const typedLines = nodes.filter((node) => node.branch === 'replay')
  const replayMove = view.pending_move?.type === 'REPLAY' ? view.pending_move : null
  // The sheet stays open only while its card is still asking something.
  const sheetNode = nodes.filter(isAsking).find((node) => node.id === sheetNodeId) ?? null

  const wrongLine = view.wrong_line ?? null
  // The replay block hangs under the step it starts from. Once the replay move has closed, its typed lines stay on
  // the map (they are the repaired route), under the step the first one follows. No safe step: under the question.
  // On desktop an open replay is in the coach panel instead, so it is never shown twice.
  const showBranch = !(replayInCoach && replayMove !== null) && (replayMove !== null || typedLines.length > 0 || wrongLine !== null)
  const branchFrom = replayMove !== null ? replayMove.target_node : (typedLines[0]?.depends_on[0] ?? null)
  const branchAtTop = showBranch && !original.some((node) => node.id === branchFrom)

  /** Step number of an original node, counting from 1. */
  function stepOf(nodeId: string): number {
    return original.findIndex((node) => node.id === nodeId) + 1
  }

  /** Opens the reinterpretation sheet for a card, with an empty answer. */
  function openSheet(nodeId: string) {
    setDraft('')
    setSheetNodeId(nodeId)
  }

  /** Closes that card's sheet (if open) and, unless a tutoring move now takes focus, returns focus to the card. */
  function finishWith(nodeId: string, focusCard = true) {
    flushSync(() => setSheetNodeId((open) => (open === nodeId ? null : open)))
    if (focusCard) cards.current.get(nodeId)?.focus()
  }

  /** Taps a step as the place where it changes (locate). */
  function tap(nodeId: string) {
    if (locate !== null && !busy) void onEvent(locate.moveId, { type: 'LOCATE_TAPPED', payload: { node_id: nodeId } })
  }

  /** The replay block: typed lines, a coral line's explanation, and the field for the next one while it is open. */
  function branch() {
    return (
      <ReplayBlock
        lines={typedLines}
        open={replayMove !== null}
        busy={busy}
        extras={replay}
        wrong={wrongLine}
        unfinished={view.unfinished_line ?? null}
        solved={view.replay_solved === true}
        locate={locate}
        onTap={tap}
        onAdd={addLine}
      />
    )
  }

  /** Handles a reply. "Not quite" on a first reading opens the sheet; every other reply is sent as an event. */
  async function reply(node: AskingNode, action: IntentAction) {
    if (action === 'not_quite' && node.ask.type === 'CONFIRM_INTENT') {
      openSheet(node.id)
      return
    }
    const ref = { node_id: node.id, intent_revision: node.intent.revision }
    const event: SessionEvent =
      node.ask.type === 'CONFIRM_INTENT'
        ? { type: action === 'confirm' ? 'INTENT_CONFIRMED' : 'INTENT_UNSURE', payload: ref }
        : { type: action === 'confirm' ? 'REVISION_CONFIRMED' : 'REVISION_REJECTED', payload: ref }
    const next = await onEvent(node.ask.move_id, event)
    if (next === null) return
    const asksAgain = next.graph?.nodes.some((other) => other.id === node.id && other.ask !== null) ?? false
    // After a rejected revision the card asks again ("What were you trying to do?"), unless it is now left open.
    if (event.type === 'REVISION_REJECTED' && asksAgain) openSheet(node.id)
    // The card's buttons are gone, so focus goes to the card itself, unless a tutoring move opened and takes it.
    else finishWith(node.id, next.move === undefined)
  }

  /** Sends what the student was trying to do; the sheet then shows the revised interpretation to confirm. */
  async function sendCorrection(node: AskingNode) {
    const text = draft.trim()
    if (text === '') return
    const payload = { node_id: node.id, intent_revision: node.intent.revision, text }
    if ((await onEvent(node.ask.move_id, { type: 'INTENT_CORRECTED', payload })) !== null) setDraft('')
  }

  /** Sends a line typed in the replay branch; resolves true if it was added. */
  async function addLine(text: string): Promise<boolean> {
    if (replayMove === null) return false
    return (await onEvent(replayMove.id, { type: 'REPLAY_LINE_ADDED', payload: { text } })) !== null
  }

  /** The sheet's content for a card, in either layout. */
  function panelFor(node: AskingNode, mode: 'sheet' | 'inline') {
    return (
      <ReinterpretPanel
        node={node}
        step={stepOf(node.id)}
        mode={mode}
        headingId={sheetHeadingId}
        draft={draft}
        busy={busy}
        sample={sample}
        onDraft={setDraft}
        onSend={() => sendCorrection(node)}
        onClose={() => finishWith(node.id)}
        onReply={(action) => reply(node, action)}
      />
    )
  }

  return (
    <>
      <ol aria-label={t('map.steps')} className="flex flex-col">
        {branchAtTop && <li className="mb-5">{branch()}</li>}
        {original.map((node, index) => {
          const next = original[index + 1]
          const crossedOut = nodes.filter((other) => other.branch === 'abandoned' && other.depends_on[0] === node.id)
          const branchHere = showBranch && !branchAtTop && branchFrom === node.id
          const inlinePanel = desktop && sheetNode !== null && sheetNode.id === node.id
          // A card asking its own question takes the correction with that question; any other card, with the open move.
          const correctionId = node.ask?.move_id ?? correctionMoveId
          const look = cardLook(node, node.id === turningPoint)
          return (
            <li key={node.id} className="grid grid-cols-[2rem_minmax(0,1fr)] gap-x-3">
              {/* The timeline: the step's number, then a line on to the next step (dashed off the safe route). */}
              <div aria-hidden="true" className="flex flex-col items-center">
                <span
                  className={`mt-4 grid size-8 shrink-0 place-items-center rounded-pill border text-small font-semibold ${look.number}`}
                >
                  {index + 1}
                </span>
                {(next !== undefined || branchHere) && (
                  <span
                    className={`mt-1 w-0 flex-1 border-l-2 ${next?.status === 'turning_point' || next?.status === 'based_on_earlier' ? 'border-dashed border-carried' : 'border-line'}`}
                  />
                )}
              </div>
              <div className={`min-w-0 ${next !== undefined ? 'pb-5' : ''}`}>
                <NodeCard
                  node={node}
                  step={index + 1}
                  look={look}
                  cardRef={(element) => {
                    if (element) cards.current.set(node.id, element)
                    return () => {
                      cards.current.delete(node.id)
                    }
                  }}
                  notes={crossedOut.map((other) => (
                    <CrossedOutNote key={other.id} node={other} />
                  ))}
                  footer={
                    onCorrectSource !== null &&
                    correctionId !== null && <SourceCorrection node={node} busy={busy} onCorrect={(text) => onCorrectSource(correctionId, node.id, text)} />
                  }
                >
                  {locate?.nodes.includes(node.id) && <LocateButton busy={busy} onTap={() => tap(node.id)} />}
                  {inlinePanel ? (
                    <>
                      {/* While writing, the reading being corrected stays in view; when confirming, the panel shows the new one. */}
                      {sheetNode.intent.proposal === null && <Interpretation text={sheetNode.intent.text} />}
                      {panelFor(sheetNode, 'inline')}
                    </>
                  ) : (
                    <CardReply node={node} busy={busy} onReply={(asking, action) => reply(asking, action)} />
                  )}
                </NodeCard>
                {branchHere && <div className="mt-5">{branch()}</div>}
              </div>
            </li>
          )
        })}
      </ol>
      {sheetNode !== null && !desktop && (
        <BottomSheet labelledBy={sheetHeadingId} onClose={() => finishWith(sheetNode.id)}>
          {panelFor(sheetNode, 'sheet')}
        </BottomSheet>
      )}
    </>
  )
}

// Cards.

/** How a step card and its timeline number look, and whether it carries the "Caught it!" mark. */
type CardLook = { card: string; number: string; caught: boolean }

/** How the revealed turning point looks before replay: a deeper amber wash and border, a filled number, a short entrance. */
const MARKED_STYLE = {
  card: 'animate-caught border-2 border-turn bg-turn-wash ring-4 ring-turn/15',
  number: 'border-turn bg-turn text-on-action',
}

/**
 * A step's look: a revealed replay status first, then the "Caught it!" turning point, then a confirmed step that holds,
 * else neutral. The server never marks the break or a carried-forward step as holding, so these never clash.
 */
function cardLook(node: NodeView, marked: boolean): CardLook {
  if (node.status !== null) {
    const style = STATUS_STYLE[node.status]
    return { card: `animate-rise ${style.card}`, number: style.number, caught: false }
  }
  if (marked) return { card: MARKED_STYLE.card, number: MARKED_STYLE.number, caught: true }
  if (node.holds === true) return { card: `animate-rise ${HOLDS_STYLE.card}`, number: HOLDS_STYLE.number, caught: false }
  return { card: 'animate-rise', number: 'border-line bg-surface text-ink-muted', caught: false }
}

type NodeCardProps = {
  node: NodeView
  step: number
  look: CardLook
  cardRef: Ref<HTMLElement>
  /** Small inline annotations under the working: crossed-out work that hangs off this step. */
  notes?: ReactNode
  footer?: ReactNode
  children: ReactNode
}

/**
 * One step card (its number sits on the timeline beside it): title, "Holds" and any revealed status, the working as
 * written with its inline annotations (footer: its correction), then the reply area.
 */
function NodeCard({ node, step, look, cardRef, notes, footer, children }: NodeCardProps) {
  const t = useT()
  const titleId = useId()
  return (
    <article
      ref={cardRef}
      tabIndex={-1} // focus returns here after a reply or when the sheet closes
      aria-labelledby={titleId}
      className={`card p-card ${look.card}`}
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h2 id={titleId} className="min-w-0 flex-1 text-heading font-semibold">
          <span className="sr-only">{t('map.step', { n: step })}: </span>
          {node.title}
        </h2>
        {node.holds === true && <HoldsLabel />}
        {node.status && <StatusLabel status={node.status} />}
      </div>
      {look.caught && (
        <p className="mt-3 inline-flex items-center gap-2 rounded-pill bg-turn px-3 py-1.5 font-semibold text-on-action">
          <TurnIcon />
          {t('map.wentWrong')}
        </p>
      )}
      <WrittenLines lines={node.lines} className="mt-3" />
      {notes}
      {footer}
      {children}
    </article>
  )
}

/** "Holds" with a green tick drawn in: the student confirmed this step and its maths holds. */
function HoldsLabel() {
  const t = useT()
  return (
    <span className="inline-flex items-center gap-1.5 text-small font-medium text-repair">
      <DrawnTick />
      {t('status.holds')}
    </span>
  )
}

/** "It changes here": taps this step as the place where the working turns (locate). */
function LocateButton({ busy, onTap }: { busy: boolean; onTap: () => void }) {
  const t = useT()
  return (
    <button
      type="button"
      aria-disabled={busy || undefined}
      onClick={() => {
        if (!busy) onTap()
      }}
      className="btn-secondary mt-4"
    >
      <TurnIcon />
      {t('map.locate')}
    </button>
  )
}

/** The written line a source correction replaces, chosen as the server chooses it: the first line that is not a margin note, else the first line. */
function correctableLine(node: NodeView): WrittenLine | null {
  return node.lines.find((line) => line.mark !== 'margin') ?? node.lines[0] ?? null
}

type SourceCorrectionProps = { node: NodeView; busy: boolean; onCorrect: (text: string) => Promise<CorrectionResult> }

/**
 * "That isn't what I wrote": the reading of this step was wrong. The student edits the line as it was read; the
 * server re-reads the evidence (no credit, no maths verdict). Distinct from repairing maths, which happens in replay.
 */
function SourceCorrection({ node, busy, onCorrect }: SourceCorrectionProps) {
  const t = useT()
  const [open, setOpen] = useState(false)
  const [unchanged, setUnchanged] = useState(false) // the server said the line already says that
  const toggleRef = useRef<HTMLButtonElement>(null)
  const line = correctableLine(node)
  if (line === null) return null

  /** Closes the field and puts focus back on the button that opened it. */
  function close() {
    flushSync(() => {
      setOpen(false)
      setUnchanged(false)
    })
    toggleRef.current?.focus()
  }

  if (!open) {
    return (
      <div className="mt-1 flex justify-end">
        <button ref={toggleRef} type="button" onClick={() => setOpen(true)} className="btn-ghost text-ink-muted">
          {t('confirm.notWritten')}
        </button>
      </div>
    )
  }
  return (
    <div className="mt-3 flex flex-col gap-2 rounded-field border border-line p-3">
      <MathInput
        label={t('confirm.whatIWrote')}
        submitLabel={t('common.save')}
        busy={busy}
        initialValue={line.text}
        autoFocus
        onSubmit={async (text) => {
          // Sent even when it looks the same: a line that could not be read is corrected by saying what it says.
          setUnchanged(false)
          const result = await onCorrect(text)
          if (result === 'applied') setOpen(false)
          setUnchanged(result === 'unchanged')
          return result === 'applied'
        }}
      />
      <p role="status" className="text-small text-ink-muted empty:hidden">
        {unchanged && t('map.nothingChanged')}
      </p>
      <button type="button" onClick={close} className="btn-quiet self-start">
        {t('common.cancel')}
      </button>
    </div>
  )
}

/** A revealed status as icon plus words. */
function StatusLabel({ status }: { status: NodeStatus }) {
  const t = useT()
  const style = STATUS_STYLE[status]
  return (
    <span className={`inline-flex items-center gap-1.5 text-small font-medium ${style.text}`}>
      {style.icon}
      {t(style.label)}
    </span>
  )
}

/**
 * The lines of a card as written: main lines plain, margin notes as a small labelled annotation (no box), crossed-out
 * lines struck through.
 */
export function WrittenLines({ lines, className = '' }: { lines: WrittenLine[]; className?: string }) {
  const t = useT()
  return (
    <div className={`flex min-w-0 flex-col gap-1 ${className}`}>
      {lines.map((line) => {
        if (line.mark === 'margin') {
          // A small "Margin" tag before the line; the line takes the rest of the width and wraps or shrinks to fit.
          return (
            <div key={line.id} className="flex min-w-0 items-baseline gap-2 text-small text-ink-muted">
              <span className="chip gap-1 self-center">
                <PencilIcon />
                {t('kind.margin')}
              </span>
              <MathText text={line.text} block fit="wrap" className="min-w-0 flex-1" />
            </div>
          )
        }
        if (line.mark === 'crossed_out') return <StruckLine key={line.id} text={line.text} />
        return <MathText key={line.id} text={line.text} block fit="wrap" className="text-math" />
      })}
    </div>
  )
}

/** A crossed-out line, struck through with a drawn line (CSS line-through does not reach into KaTeX's boxes). */
function StruckLine({ text, small = false }: { text: string; small?: boolean }) {
  return (
    <span className={`relative block w-fit max-w-full text-ink-muted ${small ? 'text-small' : 'text-math'}`}>
      <MathText text={text} block fit="scale" />
      <span aria-hidden="true" className="pointer-events-none absolute inset-x-0 top-1/2 border-t-2 border-ink-muted" />
    </span>
  )
}

/**
 * Crossed-out work, kept as evidence off the main route: a small inline annotation inside the step it hangs from.
 * Neutral: it is never marked right or wrong.
 */
function CrossedOutNote({ node }: { node: NodeView }) {
  const t = useT()
  return (
    <div className="mt-2 flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-small text-ink-muted">
      <span className="inline-flex shrink-0 items-center gap-1 font-medium">
        <StrikeIcon />
        {t('kind.crossed_out')}
      </span>
      {node.lines.map((line) => (
        <StruckLine key={line.id} text={line.text} small />
      ))}
    </div>
  )
}

/** The AI's tentative interpretation, in the student's voice. */
function Interpretation({ text, revised = false }: { text: string; revised?: boolean }) {
  const t = useT()
  return (
    <p className="mt-4 border-l-2 border-line pl-3">
      {revised && <span className="chip mr-2 align-middle">{t('map.revised')}</span>}
      {text}
    </p>
  )
}

/** The interpretation, then either the open question or the student's answer to it. */
function CardReply({ node, busy, onReply }: { node: NodeView; busy: boolean; onReply: (node: AskingNode, action: IntentAction) => void }) {
  const intent = node.intent
  if (intent === null) return null
  return (
    <>
      <Interpretation text={intent.proposal ?? intent.text} revised={intent.proposal !== null} />
      {isAsking(node) ? (
        <IntentQuestion ask={node.ask} busy={busy} onReply={(action) => onReply(node, action)} />
      ) : (
        <IntentAnswer status={intent.status} />
      )}
    </>
  )
}

/** "Does this describe your approach?" with the replies the card accepts, all given equal weight. */
function IntentQuestion({ ask, busy, onReply, labelId }: { ask: CardAsk; busy: boolean; onReply: (action: IntentAction) => void; labelId?: string }) {
  const t = useT()
  const ownId = useId()
  const id = labelId ?? ownId
  return (
    <div role="group" aria-labelledby={id} className="mt-4">
      <p id={id} className="text-small text-ink-muted">
        {t('map.ask')}
      </p>
      <div className="mt-2 flex flex-wrap gap-2">
        {ask.actions.map((action) => (
          <button
            key={action}
            type="button"
            // aria-disabled rather than disabled while sending, so keyboard focus is not dropped.
            aria-disabled={busy || undefined}
            onClick={() => {
              if (!busy) onReply(action)
            }}
            className="btn-secondary"
          >
            {action === 'confirm' && <CheckIcon />}
            {t(REPLY_LABEL[action])}
          </button>
        ))}
      </div>
    </div>
  )
}

/** The student's answer, echoed in neutral ink: a tick confirms intent, not correct maths. */
function IntentAnswer({ status }: { status: IntentStatus }) {
  const t = useT()
  if (status === 'confirmed') {
    return (
      <p className="mt-3 flex items-center gap-1.5 text-small font-medium">
        <CheckIcon />
        {t('reply.confirm')}
      </p>
    )
  }
  if (status === 'unsure') {
    return (
      <p className="mt-3 flex items-center gap-1.5 text-small font-medium text-ink-muted">
        <QuestionIcon />
        {t('reply.unsure')}
      </p>
    )
  }
  return null
}

// The reinterpretation sheet.

type ReinterpretPanelProps = {
  node: AskingNode
  step: number
  mode: 'sheet' | 'inline'
  headingId: string
  draft: string
  busy: boolean
  sample: boolean
  onDraft: (text: string) => void
  onSend: () => void
  onClose: () => void
  onReply: (action: IntentAction) => void
}

/**
 * The reinterpretation sheet, after "Not quite": first "What were you trying to do?", then the revised interpretation
 * for the student to confirm. It counts as their thinking only once confirmed. Shown as a bottom sheet on phones
 * (with the step's working repeated at the top, so it stays visible) or inside the card on desktop.
 */
function ReinterpretPanel(props: ReinterpretPanelProps) {
  const { node, step, mode, headingId, draft, busy, sample, onDraft, onSend, onClose, onReply } = props
  const t = useT()
  const inline = mode === 'inline'
  return (
    <div
      role={inline ? 'group' : undefined}
      aria-labelledby={inline ? headingId : undefined}
      onKeyDown={(event) => {
        // The bottom sheet closes on Escape by itself; inline, do the same.
        if (inline && event.key === 'Escape') onClose()
      }}
      className={inline ? 'mt-4 border-t border-line pt-4' : undefined}
    >
      {!inline && (
        <div className="mb-4 flex items-start gap-2">
          <div className="min-w-0 flex-1 rounded-field bg-paper-deep px-4 py-3">
            <p className="text-small text-ink-muted">
              {t('map.step', { n: step })} · {node.title}
            </p>
            <WrittenLines lines={node.lines} className="mt-1" />
          </div>
          <button type="button" aria-label={t('common.close')} onClick={onClose} className="btn-icon">
            <CloseIcon />
          </button>
        </div>
      )}
      {node.intent.proposal === null ? (
        <WriteStep headingId={headingId} draft={draft} busy={busy} onDraft={onDraft} onSend={onSend} onCancel={onClose} />
      ) : (
        <ConfirmStep proposal={node.intent.proposal} ask={node.ask} busy={busy} sample={sample} labelId={headingId} onReply={onReply} />
      )}
    </div>
  )
}

type WriteStepProps = {
  headingId: string
  draft: string
  busy: boolean
  onDraft: (text: string) => void
  onSend: () => void
  onCancel: () => void
}

/** "I may have misunderstood this step. What were you trying to do?", a text field, and optional voice input. */
function WriteStep({ headingId, draft, busy, onDraft, onSend, onCancel }: WriteStepProps) {
  const t = useT()
  const fieldRef = useRef<HTMLTextAreaElement>(null)
  // A passive effect rather than autoFocus, so it runs after a bottom sheet has opened.
  useEffect(() => fieldRef.current?.focus(), [])
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        if (!busy) onSend()
      }}
    >
      <p id={headingId} className="font-semibold text-ink">
        {t('sheet.prompt')}
      </p>
      <textarea
        ref={fieldRef}
        aria-labelledby={headingId}
        value={draft}
        onChange={(event) => onDraft(event.target.value)}
        maxLength={MAX_INTENT_TEXT}
        rows={3}
        className="field mt-3"
      />
      <VoiceInput value={draft} onChange={onDraft} maxLength={MAX_INTENT_TEXT} disabled={busy} />
      <div className="mt-4 flex flex-wrap justify-end gap-2">
        <button type="button" onClick={onCancel} className="btn-quiet">
          {t('common.cancel')}
        </button>
        <button type="submit" disabled={busy || draft.trim() === ''} className="btn-primary">
          {t('common.send')}
        </button>
      </div>
    </form>
  )
}

type ConfirmStepProps = {
  proposal: string
  ask: CardAsk
  busy: boolean
  sample: boolean
  labelId: string
  onReply: (action: IntentAction) => void
}

/** The revised interpretation, asked about with the same question as every card. */
function ConfirmStep({ proposal, ask, busy, sample, labelId, onReply }: ConfirmStepProps) {
  const t = useT()
  const rootRef = useRef<HTMLDivElement>(null)
  // Move focus here when it appears, so a screen reader reads the new wording first.
  useEffect(() => rootRef.current?.focus(), [])
  return (
    <div ref={rootRef} tabIndex={-1} className="text-ink outline-none">
      <p className="border-l-2 border-action pl-3">{proposal}</p>
      {sample && <p className="mt-1 pl-3.5 text-tiny text-ink-muted">{t('map.sampleWording')}</p>}
      <IntentQuestion ask={ask} busy={busy} labelId={labelId} onReply={onReply} />
    </div>
  )
}

/**
 * Phone layout of a sheet: a native modal dialog, so the page behind is inert, focus stays inside and Escape closes it.
 * Also used by components/BreakSheet.tsx and components/Inspector.tsx.
 */
export function BottomSheet({ labelledBy, onClose, children }: { labelledBy: string; onClose: () => void; children: ReactNode }) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  // A layout effect, so the dialog is open before children's effects move focus into it, and closed before focus returns.
  useLayoutEffect(() => {
    const dialog = dialogRef.current
    dialog?.showModal()
    return () => dialog?.close()
  }, [])
  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={labelledBy}
      onCancel={(event) => {
        event.preventDefault() // React state closes the sheet, so focus can be returned to the card
        onClose()
      }}
      onClick={(event) => {
        // The inner box fills the dialog, so a click on the dialog itself is a click on the backdrop.
        if (event.target === event.currentTarget) onClose()
      }}
      className="m-0 mt-auto max-h-[85dvh] w-full max-w-none animate-sheet overflow-y-auto rounded-t-sheet border-0 bg-surface p-0 text-ink shadow-raised backdrop:bg-ink/40"
    >
      <div className="mx-auto max-w-narrow px-gutter pt-3 pb-[max(1.25rem,env(safe-area-inset-bottom))]">
        {/* A grab handle, for the look of a sheet only: Close, Cancel, Escape and the backdrop close it. */}
        <div aria-hidden="true" className="mx-auto mb-4 h-1 w-10 rounded-pill bg-line" />
        {children}
      </div>
    </dialog>
  )
}

// Replay and links.

type ReplayBlockProps = {
  lines: NodeView[]
  /** The replay move is open: show the field for the next line. Closed: the typed lines stay, as the new route. */
  open: boolean
  busy: boolean
  extras: ReplayExtras | null
  /** The typed line that just did not hold, with the server's explanation and hint (the view's wrong_line). */
  wrong: WrongLine | null
  /** The typed line that holds but is not an answer yet, with the server's note and hint (the view's unfinished_line). */
  unfinished?: WrongLine | null
  /** The replay reached a verified complete answer (the view's replay_solved): the whole block turns green. */
  solved: boolean
  locate?: LocateTap | null
  onTap?: (nodeId: string) => void
  onAdd: (text: string) => Promise<boolean>
}

/**
 * The new route: lines typed below the last safe step, each green with "Holds" or coral when it doesn't hold, as the
 * server reports it; nothing is filled in or carried over from the original. A coral line carries its tagline, one
 * explanation and one hint right under it (a line that did not hold and is no longer on the new route is shown last,
 * from wrong_line). A line that holds but is not an answer yet keeps "Holds" and gets "True, but not there yet!", the
 * note and one hint (unfinished). While the replay move is open: its wording and the field for the next line, in the
 * same block, then its other actions. Once solved, the block is green with "Fixed it!". Used in the map and the coach.
 */
export function ReplayBlock({ lines, open, busy, extras, wrong, unfinished = null, solved, locate = null, onTap, onAdd }: ReplayBlockProps) {
  const t = useT()
  const headingId = useId()
  const sectionRef = useRef<HTMLElement>(null)
  const fieldRef = useRef<HTMLInputElement>(null)
  const moveId = open ? (extras?.id ?? null) : null
  const wrongOnRoute = wrong !== null && lines.some((node) => node.lines.some((line) => line.id === wrong.line_id))

  // A live replay that opens (or a new one, after a line that slipped) comes into view with its field focused; the
  // sample opens on the question.
  useEffect(() => {
    if (moveId !== null) bringIntoView(sectionRef.current, fieldRef.current)
  }, [moveId])

  return (
    <section
      ref={sectionRef}
      aria-labelledby={headingId}
      className={`scroll-mt-24 rounded-card border p-card transition-colors ${solved ? 'border-repair bg-repair-soft' : 'border-action/50 bg-surface'}`}
    >
      <h2 id={headingId} className={`flex items-center gap-2 text-heading font-semibold ${solved ? 'text-repair' : 'text-action'}`}>
        {solved ? <DrawnTick /> : <BranchIcon />}
        {t(solved ? 'replay.fixed' : 'replay.title')}
      </h2>
      {open && extras?.lead != null && <div className="mt-3 flex flex-col gap-3">{extras.lead}</div>}
      {(lines.length > 0 || (wrong !== null && !wrongOnRoute)) && (
        <ol aria-label={t('replay.lines')} className="mt-3 flex flex-col gap-2">
          {lines.map((node) => {
            const explained = wrong !== null && node.lines.some((line) => line.id === wrong.line_id) ? wrong : null
            const notYet = unfinished !== null && node.lines.some((line) => line.id === unfinished.line_id) ? unfinished : null
            return (
              <li key={node.id} className="flex flex-col gap-2">
                <TypedLine lines={node.lines} status={node.status} wrong={explained} unfinished={notYet} />
                {locate?.nodes.includes(node.id) && onTap && <LocateButton busy={busy} onTap={() => onTap(node.id)} />}
              </li>
            )
          })}
          {wrong !== null && !wrongOnRoute && (
            <li>
              <TypedLine lines={[{ id: wrong.line_id, text: wrong.text, mark: 'typed' }]} status="does_not_hold" wrong={wrong} />
            </li>
          )}
        </ol>
      )}
      {open && (
        <div className="mt-4 flex flex-col gap-2">
          {extras !== null && <p className="font-medium">{extras.prompt}</p>}
          {/* Focus goes to the field when a live replay opens (above); the sample opens on the question instead. */}
          <MathInput label={t('replay.next')} submitLabel={t('common.add')} busy={busy} onSubmit={onAdd} inputRef={fieldRef} />
        </div>
      )}
      {open && extras !== null && <div className="mt-4">{extras.actions}</div>}
    </section>
  )
}

/** How a typed line looks: green when it holds, coral when it doesn't, neutral when it can't be checked. */
function lineTone(status: NodeStatus | null, slipped: boolean): string {
  if (slipped || status === 'does_not_hold') return 'border-wrong bg-wrong-soft'
  if (status === 'verified') return 'border-repair bg-repair-soft'
  return 'border-line'
}

type TypedLineProps = {
  lines: WrittenLine[]
  status: NodeStatus | null
  /** The server's explanation and hint when this line slipped. */
  wrong: WrongLine | null
  /** The server's note and hint when this line holds but is not an answer yet. */
  unfinished?: WrongLine | null
}

/**
 * One typed line: a coloured bar and tint with its status in words and an icon. A line that slipped shows the tagline,
 * the server's explanation and its one hint (with an approved picture, if any) right under it; a line that holds but is
 * not an answer yet keeps "Holds" and shows "True, but not there yet!" with the note and hint. Never an answer.
 */
function TypedLine({ lines, status, wrong, unfinished = null }: TypedLineProps) {
  const t = useT()
  return (
    <div className={`rounded-field border-l-4 px-4 py-2 ${lineTone(status, wrong !== null)}`}>
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <WrittenLines lines={lines} className="min-w-0 max-w-full" />
        {wrong === null && status && <StatusLabel status={status} />}
      </div>
      {wrong !== null && (
        <LineNote tagline={t('replay.slipped')} tone="text-wrong" icon={<CrossCircleIcon />} note={wrong} />
      )}
      {wrong === null && unfinished !== null && (
        <LineNote tagline={t('replay.notThereYet')} tone="text-action" icon={<KeepGoingIcon />} note={unfinished} />
      )}
    </div>
  )
}

/** Under a typed line: a tagline (colour plus icon), the server's note, and its one hint with an approved picture. */
function LineNote({ tagline, tone, icon, note }: { tagline: string; tone: string; icon: ReactNode; note: WrongLine }) {
  const t = useT()
  return (
    <div className="mt-2 flex flex-col gap-2">
      <p className={`flex items-center gap-1.5 font-semibold ${tone}`}>
        {icon}
        {tagline}
      </p>
      <p>{note.note}</p>
      {note.hint !== null && (
        <div className="flex flex-col gap-2">
          <p className="flex items-start gap-1.5">
            <span className="mt-1 text-action">
              <BulbIcon />
            </span>
            <span className="min-w-0">
              <span className="font-semibold">{t('replay.hint')}: </span>
              {note.hint}
            </span>
          </p>
          {note.visual !== null && <Visual payload={note.visual} />}
        </div>
      )}
    </div>
  )
}

/** Tailwind's lg breakpoint, where sheet moves go to the coach panel and the question becomes a rail. */
const DESKTOP_QUERY = '(min-width: 64rem)'

/** Subscribes to changes of the desktop media query. */
function subscribeToDesktop(onChange: () => void): () => void {
  const query = window.matchMedia(DESKTOP_QUERY)
  query.addEventListener('change', onChange)
  return () => query.removeEventListener('change', onChange)
}

/** True on desktop-width screens. Also used by screens/Session.tsx for the question rail. */
export function useIsDesktop(): boolean {
  return useSyncExternalStore(subscribeToDesktop, () => window.matchMedia(DESKTOP_QUERY).matches)
}

// Icons: decorative line icons; the words beside each one carry the meaning.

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

/** Tick for "That's my thinking". */
function CheckIcon() {
  return (
    <Icon>
      <path d="m5 12 5 5 9-10" />
    </Icon>
  )
}

/** Question mark for "I don't remember". */
function QuestionIcon() {
  return (
    <Icon>
      <path d="M9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6v.6" />
      <path d="M12 17.5h.01" />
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

/** Bent arrow for the turning point. */
function TurnIcon() {
  return (
    <Icon>
      <path d="M5 20v-6a4 4 0 0 1 4-4h10" />
      <path d="m15 6 4 4-4 4" />
    </Icon>
  )
}

/** Chain link for a step based on an earlier result. */
function LinkIcon() {
  return (
    <Icon>
      <path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1" />
      <path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1" />
    </Icon>
  )
}

/**
 * Ticked circle for a step or line that holds, and for "Fixed it!": the tick is drawn in once (pathLength 1, so one
 * dash covers it); under reduced motion it appears at once.
 */
function DrawnTick() {
  return (
    <Icon>
      <circle cx="12" cy="12" r="8" />
      <path d="m8.5 12 2.5 2.5 4.5-5" pathLength={1} strokeDasharray={1} className="animate-tick" />
    </Icon>
  )
}

/** Crossed circle for a line that doesn't hold. */
function CrossCircleIcon() {
  return (
    <Icon>
      <circle cx="12" cy="12" r="8" />
      <path d="m9.5 9.5 5 5M14.5 9.5l-5 5" />
    </Icon>
  )
}

/** Pencil for a margin note. */
function PencilIcon() {
  return (
    <Icon>
      <path d="M4 20h4L19 9l-4-4L4 16v4" />
      <path d="m13.5 6.5 4 4" />
    </Icon>
  )
}

/** An arrow on: the line holds, and there is more to do. */
function KeepGoingIcon() {
  return (
    <Icon>
      <path d="M5 12h13M13 6l6 6-6 6" />
    </Icon>
  )
}

/** Light bulb for a hint. */
function BulbIcon() {
  return (
    <Icon>
      <path d="M9 18h6M10 21h4" />
      <path d="M12 3a6 6 0 0 0-3.5 10.9c.6.4 1 1.1 1 1.8V16h5v-.3c0-.7.4-1.4 1-1.8A6 6 0 0 0 12 3" />
    </Icon>
  )
}

/** Dashed circle for "Not checked yet". */
function DottedCircleIcon() {
  return (
    <Icon>
      <circle cx="12" cy="12" r="8" strokeDasharray="2.5 3" />
    </Icon>
  )
}

/** Struck line for crossed-out work. */
function StrikeIcon() {
  return (
    <Icon>
      <path d="M7 7h10M7 17h6" />
      <path d="M4 12h16" />
    </Icon>
  )
}

/** Branching arrow for "Try again from here". */
function BranchIcon() {
  return (
    <Icon>
      <path d="M5 4v7a4 4 0 0 0 4 4h10" />
      <path d="m15 11 4 4-4 4" />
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
