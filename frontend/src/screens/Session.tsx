/**
 * Session screen: the question, the Thinking Map and the tutoring moves for one session, then the card.
 * Part of: UI. Talks to api.ts (views, events, card and inspector), components/ThinkingMap.tsx (the map, locate taps,
 * the replay branch and source corrections), components/BreakSheet.tsx (every other move), components/Inspector.tsx,
 * screens/Card.tsx, components/MathInput.tsx and i18n.ts.
 * Layout: on desktop the question sits in a rail on the left with the notebook photo below it (open by default, and
 * collapsible), and the map is in the centre; on phones the question is a sticky compact header and the photo opens
 * under it on request. "See notebook" appears only when the work came from photos.
 * Moves, one at a time, as the server opens them (the server chooses; this screen only shows and sends):
 * - card questions (no move): answered on the map's cards; "Stop here" sits in the top bar while they ask.
 * - locate: the move's question (above the map on phones), and "It changes here" on the steps it lets the student tap.
 * - replay: the new-route block (under the last safe step on phones), where each line is checked by the server.
 * - every other move: the Breaking Point sheet, in the coach panel on desktop, a bottom sheet on phones
 *   (closable without answering, reopened from "Back to your next step").
 * - card or honest stop: the card replaces the map.
 * Sending: one event at a time. A failed send keeps what the student typed (the field or choice is still there, so
 * sending again is the retry); a stale event refreshes the view and says so; nothing waits forever (api.ts times out).
 * Live mode (typed work, or photos whose transcription was confirmed): every reply goes to the backend, which checks
 * it and sends back the updated view. If the session has ended (30 idle minutes), the screen says so and offers to
 * start again (D24). "How the AI decided" (the inspector) is a closed drawer until opened, live mode only; its button
 * shows only when the route answers (one check when the screen opens), so it is hidden when switched off (404).
 * "That isn't what I wrote" is offered on every step during any move until a replay opens (the server refuses it
 * after that): a card asking its own question sends that question's move id; any other card, an open card question's
 * id or else the open move's.
 * Sample mode ("See a sample"): the bundled sample views in the student's language, a "Sample data" badge and a
 * Map/Replay switch; nothing is sent and no maths is checked.
 * M6 part 3 (D46): a short verdict banner opens the map (not right yet / right answer but a step to look at / checks
 * out / can't check), worded here from the view's verdict code and never saying where or what. "Not right yet" gives
 * way to the marked card once the server reveals the turning point. The Breaking Point sheet gets the turning point,
 * the last safe step and the server's note on the last answer; locate and replay show the same Find it -> Why -> Fix
 * it indicator, and the note too.
 * M6 part 4: the verdict is the map's headline (large, accented, with an icon) for the whole session, not a box. The
 * next step is always in view (desktop: the coach panel below; phones: the bottom sheet); locate and replay bring
 * their own panel into view and focus it. Every new panel scrolls in smoothly (at once under reduced motion).
 * UI redesign B: on desktop the current question, explanation or input lives in a sticky coach panel to the right of
 * the steps (sheet moves, the locate question, the open replay block with its lines and field, or a one-line prompt
 * while the cards ask); on phones sheet moves stay a bottom sheet, the locate question sits above the map and the
 * replay block in the map. The layout uses container queries on the page column, so an open inspector drawer, which
 * narrows it, drops to fewer columns instead of squeezing the steps. The verdict headline is set in the display serif.
 * Every control on the page does what it says: the inspector toggle, See/Hide notebook, Stop, Skip, Explain another way.
 * Pre-freeze fix (owner review): the verdict headline is in the brand indigo of the logo, whatever the verdict (its
 * icon and words tell them apart); amber is kept for the turning point. The coach panel grows with wide screens, and
 * the replay block in it shows a line that holds but is not an answer yet (unfinished_line).
 */
import { useEffect, useId, useMemo, useRef, useState, type ReactNode, type Ref } from 'react'
import { flushSync } from 'react-dom'
import {
  createSampleClient,
  InspectorOffError,
  SessionEndedError,
  type LiveSession,
  type MoveView,
  type SampleState,
  type SessionEvent,
  type StudentView,
  type Verdict,
} from '../api'
import BreakSheet, { AnswerNote, isBreakMove, MoveActions, StepIndicator, type MoveSend } from '../components/BreakSheet'
import Inspector from '../components/Inspector'
import { MathText } from '../components/MathInput'
import ThinkingMap, { bringIntoView, ReplayBlock, useIsDesktop, type CorrectionResult, type ReplayExtras } from '../components/ThinkingMap'
import { useLanguage, useT, type TextKey } from '../i18n'
import Card from './Card'
import { PhotoImage } from './Confirm'

const SAMPLE_STATES: { value: SampleState; label: TextKey }[] = [
  { value: 'map', label: 'session.sampleMap' },
  { value: 'replay', label: 'session.sampleReplay' },
]

/** Desktop grid without a coach panel: the question rail on the left, the map (or the card) beside it. */
const GRID_PLAIN = 'grid items-start gap-x-10 gap-y-4 @min-[52rem]:grid-cols-[var(--spacing-rail)_minmax(0,1fr)]'

/**
 * Desktop grid with the coach panel, by the page column's width (container queries): from 52rem the steps and the
 * coach side by side with the question above the steps; from 76rem the question rail, the steps and the coach. The
 * coach's width grows with the page column (index.css: --spacing-coach and --spacing-coach-wide). The placements below
 * keep the reading order (question, steps, coach) in every layout.
 */
const GRID_COACH =
  'grid grid-rows-[auto_1fr] items-start gap-x-8 gap-y-4 @min-[52rem]:grid-cols-[minmax(0,1fr)_var(--spacing-coach)] @min-[76rem]:grid-cols-[var(--spacing-rail)_minmax(0,1fr)_var(--spacing-coach-wide)]'
const RAIL_PLACE = '@min-[52rem]:col-start-1 @min-[52rem]:row-start-1 @min-[76rem]:row-span-2'
const MAP_PLACE =
  '@min-[52rem]:col-start-1 @min-[52rem]:row-start-2 @min-[76rem]:col-start-2 @min-[76rem]:row-start-1 @min-[76rem]:row-span-2'
const COACH_PLACE = '@min-[52rem]:col-start-2 @min-[52rem]:row-start-1 @min-[52rem]:row-span-2 @min-[76rem]:col-start-3'

/** Where the open move is answered. */
type MoveKind = 'none' | 'locate' | 'replay' | 'sheet' | 'end'

/** Where a move is answered: on the cards (no move), by tapping steps, in the replay branch, in the sheet, or the card. */
function moveKind(move: MoveView | null): MoveKind {
  if (move === null || move.input === 'cards') return 'none' // card questions are answered on the map's cards
  if (move.type === 'CARD' || move.type === 'HONEST_STOP') return 'end'
  if (move.type === 'REPLAY') return 'replay'
  if (move.input === 'node') return 'locate'
  return 'sheet'
}

/** What came of sending one event. */
type Delivery = { kind: 'applied'; view: StudentView } | { kind: 'refused' } | { kind: 'stale' } | { kind: 'failed' }

type SessionProps = {
  onBack: () => void
  /** A live session opened from typed work or confirmed photos; null opens the sample. */
  live: LiveSession | null
  /** The photos the work was read from (kept on this device); empty for typed work and the sample. */
  photos?: File[]
}

/** The session screen: question at the top (left rail on desktop), Thinking Map or the card below (centre). */
export default function Session({ onBack, live, photos = [] }: SessionProps) {
  const t = useT()
  const language = useLanguage()
  const desktop = useIsDesktop()
  const [sampleState, setSampleState] = useState<SampleState>('map')
  const client = useMemo(() => live?.client ?? createSampleClient(sampleState, language), [live, sampleState, language])
  const [view, setView] = useState<StudentView | null>(live?.view ?? null)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState<TextKey | null>(null)
  const [ended, setEnded] = useState(false)
  const [closedSheet, setClosedSheet] = useState<string | null>(null) // phones: the move whose sheet the student closed
  const [breakAnchor, setBreakAnchor] = useState<string | null>(null)
  const [inspectorOpen, setInspectorOpen] = useState(false)
  const [inspectorOn, setInspectorOn] = useState(false) // the route answered; it 404s when switched off
  const headingRef = useRef<HTMLHeadingElement>(null)
  const headingFocused = useRef(false)
  const inspectorToggle = useRef<HTMLButtonElement>(null)
  const reopenRef = useRef<HTMLButtonElement>(null)

  const move = view?.move ?? null
  const kind = moveKind(move)
  const nodes = view?.graph?.nodes ?? []

  // The step the Breaking Point is about: named by a probe or counterexample, kept through the moves that follow it
  // (representation, step down, twins), and forgotten when the student is asked to locate the break again.
  // Updated while rendering (not in an effect), so the sheet is placed under the right step from its first frame.
  // Revealed by the server only once the student found the turn (or the policy showed it); null keeps cards neutral.
  const turningPoint = view?.turning_point ?? null
  const named = move !== null && isBreakMove(move) ? move.target_node : null
  if (named !== null && named !== breakAnchor) setBreakAnchor(named)
  else if (kind === 'locate' && breakAnchor !== null) setBreakAnchor(null)
  // A break move without a step of its own (representation, step down, twins) is about the revealed turning point.
  const anchorId = named ?? (kind === 'locate' ? null : (breakAnchor ?? turningPoint))
  const anchor = nodes.find((node) => node.id === anchorId) ?? null
  const context = anchor === null ? null : (nodes.find((node) => node.id === anchor.depends_on[0]) ?? null)
  const marked = anchor !== null && anchor.id === turningPoint
  const lastSafe = marked ? (nodes.find((node) => node.id === view?.last_safe) ?? null) : null
  const feedback = view?.feedback ?? null

  // Sample mode loads its starting view; a live session arrives with its first view already.
  useEffect(() => {
    if (live !== null) return
    let current = true
    client.getView().then(
      (next) => {
        if (current) setView(next)
      },
      () => {
        if (current) setNotice('session.loadFailed')
      },
    )
    return () => {
      current = false
    }
  }, [client, live])

  // One check whether the inspector route is on: a 404 (switched off, the default) keeps its button hidden. Any other
  // failure shows the button, and the drawer then says the record isn't available, with Refresh.
  useEffect(() => {
    if (live === null) return
    let current = true
    live.client.getInspector().then(
      () => {
        if (current) setInspectorOn(true)
      },
      (error: unknown) => {
        if (current) setInspectorOn(!(error instanceof InspectorOffError))
      },
    )
    return () => {
      current = false
    }
  }, [live])

  // When the screen first appears, focus the question, so screen-reader users hear where they are.
  useEffect(() => {
    if (view && !headingFocused.current) {
      headingFocused.current = true
      headingRef.current?.focus()
    }
  }, [view])

  /** Sends one event against the version on screen and shows the view that comes back. */
  async function deliver(moveId: string, event: SessionEvent): Promise<Delivery> {
    if (view === null || busy) return { kind: 'failed' }
    setBusy(true)
    setNotice(null)
    try {
      const result = await client.sendEvent(view.version, moveId, event)
      flushSync(() => setView(result.view)) // render now, so the map can move focus to what changed
      if (result.applied) return { kind: 'applied', view: result.view }
      // Not applied: the screen was out of date (the version moved on), or the server refused it as it stands.
      return result.view.version === view.version ? { kind: 'refused' } : { kind: 'stale' }
    } catch (error) {
      if (error instanceof SessionEndedError) setEnded(true)
      return { kind: 'failed' }
    } finally {
      setBusy(false)
    }
  }

  /** Sends one event; resolves to the new view only if it was applied. Otherwise says why, and keeps the input. */
  async function send(moveId: string, event: SessionEvent): Promise<StudentView | null> {
    const delivery = await deliver(moveId, event)
    if (delivery.kind === 'applied') return delivery.view
    // A timeout lands in "failed" too: the move is still open with the student's input, so sending again is the retry.
    setNotice(delivery.kind === 'stale' ? 'session.refreshed' : 'session.notSaved')
    return null
  }

  /** "That isn't what I wrote", with the card's own question move id. A refusal means the line already says that. */
  async function correctSource(moveId: string, nodeId: string, text: string): Promise<CorrectionResult> {
    const delivery = await deliver(moveId, { type: 'SOURCE_CORRECTED', payload: { node_id: nodeId, text } })
    if (delivery.kind === 'applied') return 'applied'
    if (delivery.kind === 'refused') return 'unchanged' // the card says "Nothing changed" beside the field
    setNotice(delivery.kind === 'stale' ? 'session.refreshed' : 'session.notSaved')
    return 'failed'
  }

  /** Sends an event for the open move. */
  const sendMove: MoveSend = (event) => (move === null ? Promise.resolve(null) : send(move.id, event))

  /** Closes the inspector and returns focus to its toggle. */
  function closeInspector() {
    flushSync(() => setInspectorOpen(false))
    inspectorToggle.current?.focus()
  }

  /** Phones: closes the sheet without answering; focus goes to the bar that reopens it. */
  function closeSheet() {
    if (move === null) return
    flushSync(() => setClosedSheet(move.id))
    reopenRef.current?.focus()
  }

  const status = <StatusLine busy={busy} notice={notice} />
  const sheetOpen = kind === 'sheet' && move !== null && (desktop || closedSheet !== move.id)
  // The status line sits with the open move, so it is seen (and, inside a modal sheet, heard) where the student is.
  const statusWithMove = sheetOpen || kind === 'replay' || kind === 'locate'
  // Card questions open: "Stop here" goes with any of them (the server accepts any open card question's move id).
  const openCardAsk = nodes.find((node) => node.ask !== null)?.ask ?? null
  const askingCard = kind === 'none' ? openCardAsk : null
  const tutoring = live !== null && view !== null && !ended
  // Source corrections are accepted until a replay opens; the view shows that by a replay move, typed lines, or the
  // replay statuses (a "not checked" card can appear before, for a line that could not be read).
  const replayOpened =
    view?.pending_move != null || nodes.some((node) => node.branch === 'replay' || (node.status !== null && node.status !== 'not_checked'))
  const correcting = tutoring && kind !== 'end' && !replayOpened

  const typed = nodes.filter((node) => node.branch === 'replay')
  const wrongLine = view?.wrong_line ?? null
  const unfinishedLine = view?.unfinished_line ?? null
  const solved = view?.replay_solved === true

  /** Sends a line typed in the replay block (the desktop coach) for the server to check; resolves true if added. */
  async function addReplayLine(text: string): Promise<boolean> {
    if (move === null) return false
    return (await send(move.id, { type: 'REPLAY_LINE_ADDED', payload: { text } })) !== null
  }

  // The open replay move: its wording, where the student is (Fix it) with the note on the last answer, and its actions.
  const replayExtras: ReplayExtras | null =
    kind === 'replay' && move !== null
      ? {
          id: move.id,
          prompt: move.text,
          lead:
            turningPoint !== null || feedback ? (
              <>
                {turningPoint !== null && <StepIndicator current="fix" />}
                {feedback && <AnswerNote text={feedback} />}
              </>
            ) : null,
          actions: (
            <div className="flex flex-col gap-3">
              <MoveActions move={move} busy={busy} onSend={sendMove} />
              {status}
            </div>
          ),
        }
      : null

  /** Desktop: what the coach panel holds now (the open move, or a prompt while the cards ask); null when nothing is open. */
  function coachContent(): ReactNode {
    if (kind === 'sheet' && move !== null) {
      return (
        <BreakSheet
          move={move}
          mode="inline"
          anchor={anchor}
          context={context}
          lastSafe={lastSafe}
          marked={marked}
          feedback={feedback}
          busy={busy}
          status={status}
          onSend={sendMove}
          onClose={() => {}}
        />
      )
    }
    if (kind === 'locate' && move !== null) return <LocatePrompt move={move} feedback={feedback} busy={busy} status={status} onSend={sendMove} />
    if (replayExtras !== null) {
      return (
        <ReplayBlock
          lines={typed}
          open
          busy={busy}
          extras={replayExtras}
          wrong={wrongLine}
          unfinished={unfinishedLine}
          solved={solved}
          onAdd={addReplayLine}
        />
      )
    }
    if (askingCard !== null) return <CardsPrompt />
    return null
  }

  const coach = desktop && view !== null && !ended && kind !== 'end' ? coachContent() : null
  const grid = desktop ? (coach !== null ? GRID_COACH : GRID_PLAIN) : undefined

  return (
    <div className={inspectorOpen && tutoring ? 'lg:mr-drawer' : undefined}>
      {/* @container: the desktop grid follows this page column's width (container queries), not the window's. */}
      <div
        className={`@container mx-auto max-w-wide px-gutter ${coach !== null ? 'xl:max-w-session' : ''} ${kind === 'sheet' && !sheetOpen ? 'pb-32' : 'pb-16'}`}
      >
        <div className="flex flex-wrap items-center justify-between gap-3 py-3">
          <button type="button" onClick={onBack} aria-label={t('session.backToUpload')} className="btn-quiet">
            <BackIcon />
            {t('common.back')}
          </button>
          {live === null ? (
            <div className="flex flex-wrap items-center gap-2">
              <span className="chip">
                <SampleIcon />
                {t('session.sample')}
              </span>
              <SampleSwitch
                value={sampleState}
                onChange={(next) => {
                  setSampleState(next)
                  setNotice(null)
                }}
              />
            </div>
          ) : (
            tutoring && (
              <div className="flex flex-wrap items-center gap-1">
                {askingCard !== null && (
                  <button
                    type="button"
                    aria-disabled={busy || undefined}
                    onClick={() => {
                      if (!busy) void send(askingCard.move_id, { type: 'STOP_REQUESTED', payload: {} })
                    }}
                    className="btn-ghost text-ink-muted"
                  >
                    {t('action.stop')}
                  </button>
                )}
                {inspectorOn && (
                  <button
                    ref={inspectorToggle}
                    type="button"
                    aria-expanded={inspectorOpen}
                    onClick={() => (inspectorOpen ? closeInspector() : setInspectorOpen(true))}
                    className="btn-ghost text-ink-muted"
                  >
                    {t('session.inspector')}
                  </button>
                )}
              </div>
            )
          )}
        </div>

        {/* Always rendered (an empty paragraph has no height), so screen readers announce a notice when it appears. */}
        {!statusWithMove && status}

        {ended ? (
          <SessionEnded onStartAgain={onBack} />
        ) : view === null ? (
          <p className="py-8 text-ink-muted">{t('session.loading')}</p>
        ) : (
          <div className={grid}>
            <QuestionRail text={view.question?.text ?? ''} photos={photos} headingRef={headingRef} className={coach !== null ? RAIL_PLACE : ''} />
            {kind === 'end' && move !== null ? (
              <div className="mt-4 lg:mt-0">
                <Card client={client} heading={move.text} nodes={nodes} onBack={onBack} onEnded={() => setEnded(true)} />
              </div>
            ) : (
              <section aria-label={t('session.map')} className={`mt-4 flex min-w-0 flex-col gap-4 lg:mt-0 ${coach !== null ? MAP_PLACE : ''}`}>
                {view.verdict !== undefined && <VerdictHeadline verdict={view.verdict} />}
                {/* Phones: the locate question above the map. Desktop: in the coach panel. */}
                {!desktop && kind === 'locate' && move !== null && (
                  <LocatePrompt move={move} feedback={feedback} busy={busy} status={status} onSend={sendMove} />
                )}
                {/* Remounted on a sample switch, so an open sheet or draft from the other sample never carries over. */}
                <ThinkingMap
                  key={live === null ? sampleState : 'live'}
                  view={view}
                  busy={busy}
                  sample={live === null}
                  onEvent={send}
                  locate={kind === 'locate' && move !== null ? { moveId: move.id, nodes: move.nodes } : null}
                  replay={replayExtras}
                  replayInCoach={coach !== null && replayExtras !== null}
                  onCorrectSource={correcting ? correctSource : null}
                  correctionMoveId={openCardAsk?.move_id ?? move?.id ?? null}
                  turningPoint={turningPoint}
                />
              </section>
            )}
            {coach !== null && (
              // Sticky beside the steps; a tall move scrolls inside it. The padding keeps focus rings and shadows clear.
              <aside
                aria-label={t('coach.label')}
                className={`sticky top-6 -m-1 flex max-h-[calc(100dvh-3rem)] flex-col self-start overflow-y-auto overscroll-contain p-1 ${COACH_PLACE}`}
              >
                {coach}
              </aside>
            )}
          </div>
        )}
      </div>

      {!ended && kind === 'sheet' && move !== null && !desktop && (
        <>
          {sheetOpen ? (
            <BreakSheet
              move={move}
              mode="sheet"
              anchor={anchor}
              context={context}
              lastSafe={lastSafe}
              marked={marked}
              feedback={feedback}
              busy={busy}
              status={status}
              onSend={sendMove}
              onClose={closeSheet}
            />
          ) : (
            <div className="fixed inset-x-0 bottom-0 z-10 border-t border-line bg-surface px-gutter pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] shadow-raised">
              <button ref={reopenRef} type="button" onClick={() => setClosedSheet(null)} className="btn-primary w-full">
                {t('move.reopen')}
              </button>
            </div>
          )}
        </>
      )}

      {inspectorOpen && inspectorOn && tutoring && <Inspector client={client} version={view.version} onClose={closeInspector} />}
    </div>
  )
}

/** One status line: sending, or the latest notice. A live region, so changes are announced. */
function StatusLine({ busy, notice }: { busy: boolean; notice: TextKey | null }) {
  const t = useT()
  return (
    <p role="status" className="text-small">
      {busy ? <span className="text-ink-muted">{t('session.sending')}</span> : notice !== null && t(notice)}
    </p>
  )
}

/** How each verdict is shown: its words and line (both languages in i18n.ts) and an icon; all in the brand indigo. */
const VERDICT_STYLE: Record<Verdict, { text: TextKey; line: TextKey | null; icon: ReactNode }> = {
  not_yet: { text: 'verdict.notYet', line: 'verdict.notYetLine', icon: <SearchIcon /> },
  right_answer_broken_step: { text: 'verdict.rightAnswerStep', line: 'verdict.rightAnswerStepLine', icon: <SearchIcon /> },
  checks_out: { text: 'verdict.checksOut', line: null, icon: <CheckCircleIcon /> },
  cannot_check: { text: 'verdict.cannotCheck', line: null, icon: <DottedCircleIcon /> },
}

/**
 * The verdict on the original answer as the map's headline, for the whole session: large, in the brand indigo of the
 * logo with the verdict's own icon on a filled badge (amber stays for the turning point, so that moment stands out).
 * Kind and short; never where it went wrong or what the answer is.
 */
function VerdictHeadline({ verdict }: { verdict: Verdict }) {
  const t = useT()
  const style = VERDICT_STYLE[verdict]
  return (
    <header className="flex animate-rise items-start gap-3 py-1 sm:gap-4">
      {/* The icon is drawn larger here than beside body text. */}
      <span className="grid size-11 shrink-0 place-items-center rounded-pill bg-action text-on-action [&>svg]:size-6">{style.icon}</span>
      <div className="min-w-0">
        <h2 className="font-display text-title font-semibold tracking-tight text-balance text-action">{t(style.text)}</h2>
        {style.line !== null && <p className="mt-1 text-ink-muted">{t(style.line)}</p>}
      </div>
    </header>
  )
}

type LocatePromptProps = { move: MoveView; feedback: string | null; busy: boolean; status: ReactNode; onSend: MoveSend }

/**
 * Locate: where the student is (Find it), the move's question above the map (it is about all the steps), its other
 * actions and the status line. It comes into view with its question focused.
 */
function LocatePrompt({ move, feedback, busy, status, onSend }: LocatePromptProps) {
  const sectionRef = useRef<HTMLElement>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)
  useEffect(() => bringIntoView(sectionRef.current, headingRef.current), [move.id])
  return (
    <section ref={sectionRef} className="card flex scroll-mt-24 flex-col gap-3 border-action/50 p-card">
      <StepIndicator current="find" />
      {feedback && <AnswerNote text={feedback} />}
      <h2 ref={headingRef} tabIndex={-1} className="text-heading font-semibold outline-none">
        {move.text}
      </h2>
      <MoveActions move={move} busy={busy} onSend={onSend} />
      {status}
    </section>
  )
}

/** Desktop coach while the cards ask: one short line on what to do; the replies themselves are on each step. */
function CardsPrompt() {
  const t = useT()
  const headingId = useId()
  return (
    <section aria-labelledby={headingId} className="card flex animate-rise flex-col gap-1 p-card">
      <h2 id={headingId} className="text-heading font-semibold">
        {t('coach.cardsTitle')}
      </h2>
      <p className="text-ink-muted">{t('coach.cardsLine')}</p>
    </section>
  )
}

/** Shown when the session has ended (expired or deleted): nothing of it is left, so the student starts again. */
function SessionEnded({ onStartAgain }: { onStartAgain: () => void }) {
  const t = useT()
  const headingRef = useRef<HTMLHeadingElement>(null)
  useEffect(() => headingRef.current?.focus(), [])
  return (
    <div className="flex flex-col items-start gap-4 py-8">
      <h1 ref={headingRef} tabIndex={-1} className="text-title font-semibold tracking-tight outline-none">
        {t('ended.title')}
      </h1>
      <button type="button" onClick={onStartAgain} className="btn-secondary">
        {t('action.startAgain')}
      </button>
    </div>
  )
}

type QuestionRailProps = { text: string; photos: File[]; headingRef: Ref<HTMLHeadingElement>; className?: string }

/**
 * The question, kept in view: a sticky compact header on phones, a rail on the left on desktop. With photos, "See
 * notebook" shows them: open by default on desktop, closed on phones, where they would push the map down.
 */
function QuestionRail({ text, photos, headingRef, className = '' }: QuestionRailProps) {
  const t = useT()
  const desktop = useIsDesktop()
  const [choice, setChoice] = useState<boolean | null>(null) // null until the student opens or closes it
  const notebookId = useId()
  const hasPhotos = photos.length > 0
  const notebookOpen = hasPhotos && (choice ?? desktop)

  return (
    // On phones this wrapper makes no box (display: contents), so the header sticks to the top of the whole page.
    <div className={`contents lg:sticky lg:top-6 lg:flex lg:flex-col lg:gap-4 ${className}`}>
      <section
        aria-label={t('common.question')}
        className="sticky top-0 z-10 -mx-gutter border-b border-line bg-paper px-gutter py-1 lg:static lg:mx-0 lg:rounded-card lg:border lg:bg-surface lg:p-card lg:shadow-card"
      >
        <div className="flex items-center justify-between gap-x-3 lg:flex-col lg:items-stretch lg:gap-2">
          <div className="min-w-0">
            <p className="hidden text-small text-ink-muted lg:block">{t('common.question')}</p>
            {/* Words wrap; a long equation scrolls sideways rather than being clipped. */}
            <h1 ref={headingRef} tabIndex={-1} className="overflow-x-auto py-2 text-heading font-semibold outline-none lg:text-math">
              <MathText text={text} />
            </h1>
          </div>
          {hasPhotos && (
            <button
              type="button"
              aria-expanded={notebookOpen}
              aria-controls={notebookId}
              onClick={() => setChoice(!notebookOpen)}
              className="btn-ghost shrink-0 no-underline hover:underline lg:self-start lg:px-0"
            >
              <ImageIcon />
              {notebookOpen ? t('session.hideNotebook') : t('session.seeNotebook')}
            </button>
          )}
        </div>
      </section>
      {/* The photos the work was read from (per-step crops are not in v1). Mounted only while open. */}
      {hasPhotos && (
        <div id={notebookId} className={notebookOpen ? 'mt-3 flex flex-col gap-2 lg:mt-0' : 'hidden'}>
          {notebookOpen &&
            photos.map((photo, index) => <PhotoImage key={index} file={photo} alt={t('confirm.photoAlt', { n: index + 1 })} />)}
        </div>
      )}
    </div>
  )
}

/** Sample mode only: switches between the two sample states, each starting afresh. */
function SampleSwitch({ value, onChange }: { value: SampleState; onChange: (state: SampleState) => void }) {
  const t = useT()
  const name = useId()
  return (
    <fieldset>
      <legend className="sr-only">{t('session.sampleLegend')}</legend>
      <div className="segmented">
        {SAMPLE_STATES.map((option) => (
          <label key={option.value}>
            <input
              type="radio"
              name={name}
              value={option.value}
              checked={value === option.value}
              onChange={() => onChange(option.value)}
              className="sr-only"
            />
            <span className="segment">
              {value === option.value && <CheckIcon />}
              {t(option.label)}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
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

/** Left arrow for Back. */
function BackIcon() {
  return (
    <Icon>
      <path d="M19 12H5" />
      <path d="m11 6-6 6 6 6" />
    </Icon>
  )
}

/** Flask for the sample-data badge. */
function SampleIcon() {
  return (
    <Icon>
      <path d="M9 3h6" />
      <path d="M10 3v6l-5 9a2 2 0 0 0 1.7 3h10.6a2 2 0 0 0 1.7-3l-5-9V3" />
    </Icon>
  )
}

/** Picture for "See notebook". */
function ImageIcon() {
  return (
    <Icon>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <circle cx="9" cy="10" r="1.5" />
      <path d="m21 16-5-5-9 9" />
    </Icon>
  )
}

/** Magnifier for a verdict that asks for another look. */
function SearchIcon() {
  return (
    <Icon>
      <circle cx="11" cy="11" r="6" />
      <path d="m20 20-4.5-4.5" />
    </Icon>
  )
}

/** Ticked circle for working that checks out. */
function CheckCircleIcon() {
  return (
    <Icon>
      <circle cx="12" cy="12" r="8" />
      <path d="m8.5 12 2.5 2.5 4.5-5" />
    </Icon>
  )
}

/** Dashed circle for work that can't be checked yet. */
function DottedCircleIcon() {
  return (
    <Icon>
      <circle cx="12" cy="12" r="8" strokeDasharray="2.5 3" />
    </Icon>
  )
}

/** Tick marking the chosen sample, so the choice never relies on colour alone. */
function CheckIcon() {
  return (
    <Icon>
      <path d="m5 12 5 5 9-10" />
    </Icon>
  )
}
