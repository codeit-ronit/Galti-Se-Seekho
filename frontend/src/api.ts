/**
 * API client: the one place the UI exchanges session data, using the event contract from IMPLEMENTATION.md 13.4.
 * Every student action is POSTed to /api/sessions/{id}/events as {event_id, expected_version, move_id, type, payload},
 * and the reply is the updated student view.
 * Part of: API (client side). In live mode it talks to the FastAPI backend (backend/app/main.py) through the /api
 * proxy, sending the session's bearer token on every call; in sample mode it talks to nothing on the network and
 * answers from the sample views in fixtures/sampleViews.ts.
 * Photo sessions (M5): photos go to /upload as multipart form data; the reply is the transcription to confirm (never a
 * verdict), and confirming it (/confirm) returns the Thinking Map. A 404 means the session ended (SessionEndedError).
 * No call waits forever: each gives up after REQUEST_TIMEOUT_MS (RequestTimeoutError), so the screen can offer a retry.
 * Reading photos reports its real stages (sending, then reading once the photos have arrived), never a made-up percentage.
 * Tutoring (M6 part 2): the view carries the open move (wording, option ids, an approved visual or twin, allowed
 * actions); every answer is an event. A retry resends the same event id, so the server answers it once. The card comes
 * from GET .../card, "How the AI decided" from GET .../inspector (shown exactly as returned), and a next-day practice
 * answer is checked by POST /api/practice/check, which needs no session.
 * The types below are the student projection (backend/app/schemas.py StudentView): what a student's browser may see.
 * They have no fields for reference answers, answer keys, hidden verdicts, future steps, hypotheses or Grip, so a
 * fixture carrying one fails the type check.
 */
import { sampleViews } from './fixtures/sampleViews'

// Student projection: what the browser receives.

/** Session phase, mirroring the backend's Phase enum (backend/app/schemas.py). */
export type Phase =
  | 'UPLOAD'
  | 'CONFIRM_EVIDENCE'
  | 'VERIFY'
  | 'MAP'
  | 'REINTERPRET'
  | 'DISCOVER'
  | 'PROBE'
  | 'REPAIR'
  | 'LADDER'
  | 'REPLAY'
  | 'EXPLAIN'
  | 'TWIN'
  | 'CARD'
  | 'HONEST_STOP'

/** How a line appears: on the main working, crossed out, in the margin, or typed while trying again. */
export type LineMark = 'main' | 'crossed_out' | 'margin' | 'typed'

/** One line of the student's own work, exactly as written (or typed). */
export type WrittenLine = { id: string; text: string; mark: LineMark }

/** The student's answer so far to the AI's reading of a step. "open": two readings failed, so it is left open. */
export type IntentStatus = 'pending' | 'confirmed' | 'unsure' | 'open'

/** The AI's tentative, first-person reading of a step, and where the student stands on it. */
export type IntentView = {
  /** Current wording: tentative until the student confirms it. */
  text: string
  status: IntentStatus
  /** Revised wording proposed after "Not quite", waiting for the student to confirm it; otherwise null. */
  proposal: string | null
  /** Version of this node's intent. It rises with every intent change and is sent back with intent events. */
  revision: number
}

/**
 * A status the student has been allowed to see. Verdicts are never sent before a discovery interaction.
 * not_checked: a typed line that cannot be checked; verified: a typed line that checks out.
 * does_not_hold (UI redesign B): a typed line that does not follow from the one above.
 */
export type NodeStatus = 'last_safe' | 'turning_point' | 'based_on_earlier' | 'not_checked' | 'verified' | 'does_not_hold'

/** A reply to a card's question. Ids are independent of display text and language. */
export type IntentAction = 'confirm' | 'not_quite' | 'unsure'

/** The question a card is asking now: one move, and the replies it accepts. */
export type CardAsk = {
  move_id: string
  type: 'CONFIRM_INTENT' | 'CONFIRM_REVISION'
  actions: IntentAction[]
}

/** One Thinking Map node as the student sees it. */
export type NodeView = {
  id: string
  /** original: the working as written; abandoned: crossed-out work kept as evidence; replay: lines typed when trying again. */
  branch: 'original' | 'abandoned' | 'replay'
  /** Step title, e.g. "Understand the question"; null for crossed-out work and typed lines. */
  title: string | null
  /** The lines this card shows, as written. */
  lines: WrittenLine[]
  /** Notebook lines and marks the node is built from (provenance), e.g. ["L1", "M1", "L3"]. */
  source_ids: string[]
  depends_on: string[]
  intent: IntentView | null
  status: NodeStatus | null
  ask: CardAsk | null
  /** UI redesign B: the student confirmed this step and its maths holds. Never before confirming, never on the break. */
  holds?: boolean
}

/**
 * A screen-level move waiting for the student, beyond card questions. Here: typing new lines from a node
 * (target_node null: from the question itself, when no written step was safe).
 */
export type PendingMove = { id: string; type: 'REPLAY'; target_node: string | null }

/** Every move in the move catalogue (backend/app/schemas.py MoveType, IMPLEMENTATION.md 10.1). */
export type MoveType =
  | 'CONFIRM_INTENT'
  | 'REINTERPRET'
  | 'CONFIRM_REVISION'
  | 'CONFIDENCE'
  | 'SELF_CHECK'
  | 'LOCATE_L1'
  | 'LOCATE_L2'
  | 'LOCATE_L3'
  | 'REVEAL'
  | 'PROBE'
  | 'ASK_CHANGE'
  | 'EXPLAIN_STEP'
  | 'REREAD'
  | 'DEFINE_SYMBOLS'
  | 'COMPARE_METHODS'
  | 'REPAIR_SLIP'
  | 'RUN_YOUR_RULE'
  | 'REPRESENT'
  | 'STEP_DOWN'
  | 'CLASSMATE_ERROR'
  | 'WORKED_TWIN'
  | 'FADED_TWIN'
  | 'REPLAY'
  | 'EXPLAIN_WHY'
  | 'TWIN'
  | 'OFFER_CHOICE'
  | 'HONEST_STOP'
  | 'CARD'

/** What a move expects back (backend/app/tutor.py InputKind). */
export type InputKind = 'cards' | 'confidence' | 'node' | 'choice' | 'lines' | 'text' | 'ack' | 'none'

/** The actions a move allows beside its own answer. The server lists them per move; the screen shows only those. */
export type MoveAction = 'stop' | 'skip' | 'another_way' | 'reveal' | 'dont_know'

/** One answer option: a language-independent id and its label in the session's language. */
export type MoveOption = { id: string; label: string }

/** One line of a worked or faded twin. A blank step arrives with empty text: what it stands for stays on the server. */
export type TwinStepView = { text: string; rule: string; blank: boolean }

/** A verified parallel problem as the student sees it: never its answer, faulty answers or blank answers. */
export type TwinView = {
  id: string
  kind: 'diagnostic' | 'worked' | 'faded' | 'practice'
  diagnostic: boolean
  question_text: string
  steps: TwinStepView[]
}

/**
 * The open tutoring move (backend/app/tutor.py MoveView): template wording in the session's language, option labels,
 * an approved structured visual or twin, and the actions allowed. No answer key, hypothesis or learner state.
 */
export type MoveView = {
  id: string
  type: MoveType
  /** The step the move is about, when it is about one (a probe or counterexample names the broken step). */
  target_node: string | null
  text: string
  input: InputKind
  options: MoveOption[]
  /** The steps that can be tapped (locate). */
  nodes: string[]
  /** A structured representation payload; components/Visuals.tsx checks its shape before drawing it. */
  visual: Record<string, unknown> | null
  twin: TwinView | null
  actions: string[]
}

/** Everything a student's browser receives about a session. Question and graph are null until the work is confirmed. */
export type StudentView = {
  session_id: string
  version: number
  phase: Phase
  question: { text: string } | null
  graph: { revision: number; nodes: NodeView[] } | null
  pending_move: PendingMove | null
  /** The open tutoring move. Absent while the cards carry the question (the map) and before tutoring starts. */
  move?: MoveView
  // M6 part 3 (backend/app/schemas.py TutoringViewFields): present once tutoring has started, absent before.
  /** The overall verdict on the original answer: never where it turned, never the right answer. */
  verdict?: Verdict
  /** The card where the original turned, once the student found it or it was shown; null before. */
  turning_point?: string | null
  /** The last step that still held before the turning point; given only together with it. */
  last_safe?: string | null
  /** One short plain line about the answer just given to a probe or counterexample; null otherwise. */
  feedback?: string | null
  // UI redesign B (backend/app/schemas.py TutoringViewFields).
  /** The typed line that just did not hold, with one explanation and one hint; null otherwise. */
  wrong_line?: WrongLine | null
  /** The replay reached a verified complete answer. */
  replay_solved?: boolean
  // Pre-freeze fix (backend/app/schemas.py TutoringViewFields).
  /** The typed line that holds but still has the unknown on the right side: a note and one hint; null otherwise. */
  unfinished_line?: WrongLine | null
}

/**
 * UI redesign B: a typed line that did not hold. note says what went wrong in plain words; hint is one nudge or small
 * example (never the answer), with an optional approved picture; both are null-safe. The same shape carries an
 * unfinished line (true, but not an answer yet): its note and one hint toward a route that keeps every solution.
 */
export type WrongLine = {
  line_id: string
  text: string
  note: string
  hint: string | null
  visual: Record<string, unknown> | null
}

/** The overall verdict on the original answer (backend/app/schemas.py Verdict); the words live in i18n.ts. */
export type Verdict = 'not_yet' | 'right_answer_broken_step' | 'checks_out' | 'cannot_check'

// The final card (GET /api/sessions/{id}/card, backend/app/tutor.py CardView).

/** The outcome on the card, kept separate from any help count (backend/app/rubric.py Resolution). */
export type Resolution =
  | 'SOLVED_INDEPENDENTLY'
  | 'SOLVED_WITH_HELP'
  | 'STILL_WORKING'
  | 'UNRESOLVED'
  | 'NOT_ASSESSED'
  | 'VERIFIED_ORIGINAL_CORRECT'
  | 'UNSUPPORTED'

/** Where the thinking turned: the card's title and lines as written, and the stage in plain words. */
export type CardBreak = { node_id: string | null; title: string | null; lines: string[]; stage: string }

/** The card's summary, already in plain words in the session's language. */
export type CardSummary = {
  break_point: CardBreak | null
  cause: string
  stayed_valid: string[]
  repaired: string[]
  assistance: string
  transfer: string
  open_issues: string[]
  /** The student's own explanation, verbatim; never generated. */
  explanation: string | null
  /** "Not yet explained independently" when it applies. */
  explanation_note: string | null
  // UI redesign A: added by part B (backend). Optional: a card without them hides those sections.
  /** "Why it doesn't work": the named invalid step and its reason, in the approved wording. */
  why?: string | null
  /** "What helped": each help step the student went through, in order, and what it showed. */
  help_steps?: HelpStep[]
  /** "How to avoid this next time": one short tip for this mistake. */
  avoid_tip?: string | null
}

/** One help step on the card: the kind of help and, in plain words, what it showed. */
export type HelpStep = { kind: 'probe' | 'counterexample' | 'picture' | 'worked' | 'faded'; text: string }

/** Original against revised, for the Thinking Diff: the student's own lines on both sides. */
export type CardDiff = { original: string[]; revised: string[]; turning_point: string | null; last_safe: string | null }

/** A next-day practice question: the question only, never its answer. */
export type PracticeQuestion = { id: string; kind: string; question_text: string }

/** The card. revealed_answer is set only after the student confirmed a solution reveal. */
export type CardView = {
  outcome: Resolution
  outcome_label: string
  summary: CardSummary
  diff: CardDiff
  practice: PracticeQuestion | null
  revealed_answer: string | null
  /** "Try these" (part B): practice questions for this mistake, questions only, never their answers. */
  practice_set?: PracticeQuestion[]
}

/**
 * How a practice answer checked out (backend/app/twins.py PracticeCheckReply): CORRECT is complete and verified,
 * INCORRECT is checkable and not correct, UNVERIFIED could not be checked. answer_only: correct, but no working shown.
 */
export type PracticeResult = { status: 'CORRECT' | 'INCORRECT' | 'UNVERIFIED'; answer_only: boolean }

/** The language of the help that follows; ids match the backend's session language. */
export type Language = 'hinglish' | 'english'

// Events: what the browser sends.

/** Which intent an event answers, and the intent revision the student was looking at. */
type IntentRef = { node_id: string; intent_revision: number }

/** No payload. */
type Empty = Record<string, never>

/**
 * A student event. The card and replay events have the names approved in D19 (backend/app/schemas.py); the tutoring
 * events are backend/app/tutor.py's. SOURCE_CORRECTED ("That isn't what I wrote" on a map card) is backend/app/schemas.py
 * SourceCorrectedEvent: its move_id is that card's question move id, and an unchanged line is refused (409).
 */
export type SessionEvent =
  | { type: 'INTENT_CONFIRMED'; payload: IntentRef }
  | { type: 'INTENT_UNSURE'; payload: IntentRef }
  | { type: 'INTENT_CORRECTED'; payload: IntentRef & { text: string } }
  | { type: 'REVISION_CONFIRMED'; payload: IntentRef }
  | { type: 'REVISION_REJECTED'; payload: IntentRef }
  | { type: 'REPLAY_LINE_ADDED'; payload: { text: string } }
  | { type: 'CONFIDENCE_GIVEN'; payload: { level: number | null } }
  | { type: 'LOCATE_TAPPED'; payload: { node_id: string } }
  | { type: 'OPTION_CHOSEN'; payload: { option: string; text?: string } }
  | { type: 'EXPLANATION_GIVEN'; payload: { text: string } }
  | { type: 'TWIN_ANSWERED'; payload: { lines: string[] } }
  | { type: 'ACKNOWLEDGED'; payload: Empty }
  | { type: 'SKIPPED'; payload: Empty }
  | { type: 'DONT_KNOW'; payload: Empty }
  | { type: 'ANOTHER_WAY'; payload: Empty }
  | { type: 'STOP_REQUESTED'; payload: Empty }
  | { type: 'REVEAL_REQUESTED'; payload: Empty }
  | { type: 'REVEAL_CONFIRMED'; payload: Empty }
  | { type: 'REVEAL_CANCELLED'; payload: Empty }
  | { type: 'SOURCE_CORRECTED'; payload: { node_id: string; text: string } }

/** The body of POST /api/sessions/{id}/events. */
export type EventEnvelope = SessionEvent & { event_id: string; expected_version: number; move_id: string }

/** Longest "what were you trying to do?" answer accepted. */
export const MAX_INTENT_TEXT = 300
/** Longest typed maths line accepted. */
export const MAX_LINE_TEXT = 120
/** Longest typed question accepted. */
export const MAX_QUESTION_TEXT = 500
/** Most lines of working accepted. */
export const MAX_LINES = 30
/** Most lines in a twin answer (the backend's MAX_REPLAY_LINES). */
export const MAX_TWIN_LINES = 20

/**
 * Longest wait for one reply before the screen offers to try again. Above the backend's worst case for one model call
 * (30 s per request, with at most one JSON retry and one short rate-limit wait), so a slow reading is not cut off.
 */
export const REQUEST_TIMEOUT_MS = 120_000

/** Thrown when a reply took longer than REQUEST_TIMEOUT_MS. */
export class RequestTimeoutError extends Error {
  /** A fixed message: nothing from the request. */
  constructor() {
    super('The request took too long.')
  }
}

/** A real step of turning work into a map, as the screen shows it: photos being sent, being read, or typed work being checked. */
export type WorkStage = 'sending' | 'reading' | 'checking'

// The client.

/** Where a session's views come from: the backend (live) or the bundled sample views (sample). */
export type ApiMode = 'sample' | 'live'

/** The reply to an event: the view to show, and whether the event was applied (a stale or refused one is not). */
export type EventResult = { view: StudentView; applied: boolean }

/**
 * One session's connection: read the current view, send an event and get the updated view back, read the card and
 * the inspector's decision record, end the session.
 */
export type SessionClient = {
  readonly mode: ApiMode
  getView(): Promise<StudentView>
  /**
   * Sends one event. eventId: pass the id of an earlier attempt to retry it; the server answers a repeated id with
   * the reply it gave the first time, so a retry never counts twice. Without it, a fresh id is made.
   */
  sendEvent(expectedVersion: number, moveId: string, event: SessionEvent, eventId?: string): Promise<EventResult>
  /** The card, once tutoring has ended (the card or an honest stop). */
  getCard(): Promise<CardView>
  /** "How the AI decided": the decision record exactly as the route returns it. InspectorOffError on 404 (switched off). */
  getInspector(): Promise<unknown>
  /** Ends the session; in live mode the backend purges everything it held for it. */
  end(): Promise<void>
}

/** A live session just opened from typed work: its client and its first Thinking Map. */
export type LiveSession = { client: SessionClient; view: StudentView }

/**
 * Opens a live session from the typed question and working: creates the session, then confirms the work, which the
 * backend verifies and turns into the Thinking Map. Throws if either call fails.
 */
export async function startLiveSession(language: Language, question: string, lines: string[]): Promise<LiveSession> {
  const created = await request('/api/sessions', jsonPost({ lang: language }))
  if (!created.ok) throw new Error(`Creating a session failed with status ${created.status}`)
  const { session_id: sessionId, token } = (await created.json()) as { session_id: string; token: string }
  const client = createLiveClient(sessionId, token)
  const confirmed = await request(`${sessionPath(sessionId)}/confirm`, jsonPost({ question, lines }, token))
  if (!confirmed.ok) {
    void client.end().catch(() => undefined) // nothing useful is left in it, so purge it now
    throw new Error(`Confirming the work failed with status ${confirmed.status}`)
  }
  return { client, view: (await confirmed.json()) as StudentView }
}

// Photo sessions (M5): upload, the transcription to confirm, and confirming it.

/** How a line sits on the page, as read: main working, crossed out, in the margin, or another attempt beside it. */
export type WrittenKind = 'main' | 'crossed_out' | 'margin' | 'alternate'

/** A mark the student drew on a line. */
export type AnnotationMark = 'boxed' | 'circled' | 'underlined' | 'ticked' | 'arrow'

/** Advice about a photo. Never a refusal: readable handwriting is read even when a tip is shown. */
export type PhotoTip = 'blurry' | 'dark' | 'bright' | 'small'

/** What came of reading: a transcription, a photo without maths, or a reading that failed (retake or type). */
export type ReadOutcome = 'read' | 'not_maths' | 'not_read'

/** A question as read, with the symbols the reader was unsure of. critical: an unsure symbol that matters. */
export type ReadQuestion = { id: string; text: string; unclear: string[]; critical: boolean }

/** A line as read, exactly as written, with where it is and how sure the reader is. No verdict. */
export type ReadLine = {
  id: string
  text: string
  kind: WrittenKind
  /** Which photo it is on (0 or 1). */
  photo: number
  /** The question it belongs to, if the reader could tell. */
  question: string | null
  marks: AnnotationMark[]
  unclear: string[]
  critical: boolean
}

/** The reply to an upload: the session view, the outcome, tips for each photo, and the transcription to confirm. */
export type UploadReply = {
  view: StudentView
  outcome: ReadOutcome
  photos: { index: number; tips: PhotoTip[] }[]
  questions: ReadQuestion[]
  lines: ReadLine[]
}

/** Why the backend refused a photo before reading it. */
export type PhotoProblem =
  | 'no_photos'
  | 'too_many'
  | 'too_large'
  | 'not_supported'
  | 'mismatch'
  | 'corrupt'
  | 'too_many_pixels'
  | 'too_small'

/** One confirmed line. source: the read line it came from (null if the student added it). repair: a new version. */
export type EvidenceLine = {
  source: string | null
  text: string
  kind: WrittenKind
  unreadable: boolean
  repair: string | null
}

/** The body that confirms a transcription. */
export type EvidenceConfirmation = { question: string; question_source: string | null; lines: EvidenceLine[] }

/** Thrown when the backend refused a photo; the screen words the problem. */
export class PhotoRefusedError extends Error {
  readonly problem: PhotoProblem

  /** Keeps the problem code. */
  constructor(problem: PhotoProblem) {
    super(`Photo refused: ${problem}`)
    this.problem = problem
  }
}

/** Thrown when the session has ended (expired after 30 idle minutes, or deleted): the student starts again. */
export class SessionEndedError extends Error {
  /** A fixed message: nothing from the session. */
  constructor() {
    super('This session ended.')
  }
}

/** The inspector route answered 404: it is switched off in config.yaml (the default), so its button is hidden. */
export class InspectorOffError extends Error {
  /** A fixed message. */
  constructor() {
    super('The inspector is switched off.')
  }
}

/** A photo session after its photos were read: the reading, and the calls that confirm it or end the session. */
export type PhotoSession = {
  reading: UploadReply
  /** Confirms the transcription; the reply is the Thinking Map, as for typed work. */
  confirm: (confirmation: EvidenceConfirmation) => Promise<LiveSession>
  end: () => Promise<void>
}

/**
 * Opens a session and uploads one or two photos for reading. Resolves with the session whatever the outcome; the caller
 * ends it if the photos were not read. Throws PhotoRefusedError if a photo was refused before reading, and
 * RequestTimeoutError if the reading took too long. onStage hears "sending" first, then "reading" once every byte of
 * the photos has reached the server (the server reads them as soon as they arrive).
 */
export async function startPhotoSession(
  language: Language,
  photos: File[],
  onStage?: (stage: WorkStage) => void,
): Promise<PhotoSession> {
  onStage?.('sending')
  const created = await request('/api/sessions', jsonPost({ lang: language }))
  if (!created.ok) throw new Error(`Creating a session failed with status ${created.status}`)
  const { session_id: sessionId, token } = (await created.json()) as { session_id: string; token: string }
  const client = createLiveClient(sessionId, token)
  const form = new FormData()
  for (const photo of photos) form.append('photos', photo, photo.name)
  let uploaded: FormReply
  try {
    uploaded = await sendForm(`${sessionPath(sessionId)}/upload`, token, form, () => onStage?.('reading'))
  } catch (error) {
    void client.end().catch(() => undefined) // the reading is abandoned, so purge the session now
    throw error
  }
  if (uploaded.status < 200 || uploaded.status >= 300) {
    void client.end().catch(() => undefined)
    const problem = (uploaded.body as { problem?: PhotoProblem } | null)?.problem
    if (problem) throw new PhotoRefusedError(problem)
    throw new Error(`Uploading failed with status ${uploaded.status}`)
  }
  const reading = uploaded.body as UploadReply
  return {
    reading,
    confirm: async (confirmation) => {
      const confirmed = await request(`${sessionPath(sessionId)}/confirm`, jsonPost(confirmation, token))
      if (confirmed.status === 404) throw new SessionEndedError()
      if (!confirmed.ok) throw new Error(`Confirming failed with status ${confirmed.status}`)
      return { client, view: (await confirmed.json()) as StudentView }
    },
    end: client.end,
  }
}

/** A client for a backend session. The token goes with every call and is kept only in memory. */
function createLiveClient(sessionId: string, token: string): SessionClient {
  const base = sessionPath(sessionId)
  const auth = { Authorization: `Bearer ${token}` }
  return {
    mode: 'live',
    getView: async () => {
      const response = await request(base, { method: 'GET', headers: auth })
      if (response.status === 404) throw new SessionEndedError()
      if (!response.ok) throw new Error(`Session request failed with status ${response.status}`)
      return (await response.json()) as StudentView
    },
    sendEvent: async (expectedVersion, moveId, event, eventId) => {
      const envelope = toEnvelope(expectedVersion, moveId, event, eventId)
      const response = await request(`${base}/events`, jsonPost(envelope, token))
      if (response.status === 404) throw new SessionEndedError() // expired or deleted: the student starts again
      // A 409 (stale or refused event) still carries the current view, which is what the screen should show.
      if (!response.ok && response.status !== 409) throw new Error(`Session request failed with status ${response.status}`)
      return { view: (await response.json()) as StudentView, applied: response.ok }
    },
    getCard: async () => {
      const response = await request(`${base}/card`, { method: 'GET', headers: auth })
      if (response.status === 404) throw new SessionEndedError()
      if (!response.ok) throw new Error(`Card request failed with status ${response.status}`)
      return (await response.json()) as CardView
    },
    getInspector: async () => {
      // A 404 means the route is switched off (it answers as if it did not exist), never that the session ended:
      // a missing decision record must not end the student's session.
      const response = await request(`${base}/inspector`, { method: 'GET', headers: auth })
      if (response.status === 404) throw new InspectorOffError()
      if (!response.ok) throw new Error(`Inspector request failed with status ${response.status}`)
      return (await response.json()) as unknown
    },
    end: async () => {
      await request(base, { method: 'DELETE', headers: auth })
    },
  }
}

/** Longest practice answer accepted, in lines (the backend's MAX_LINES). */
export const MAX_PRACTICE_LINES = MAX_LINES

/**
 * Checks a next-day practice answer: POST /api/practice/check, which needs no session (the session that made the
 * question is long gone by the next day) and stores nothing. Sends the question as the card gave it and the lines.
 */
export async function checkPractice(question: string, lines: string[]): Promise<PracticeResult> {
  const response = await request('/api/practice/check', jsonPost({ question, lines }))
  if (!response.ok) throw new Error(`Practice check failed with status ${response.status}`)
  const body = (await response.json()) as Partial<PracticeResult>
  if (body.status !== 'CORRECT' && body.status !== 'INCORRECT' && body.status !== 'UNVERIFIED') {
    throw new Error('Practice check gave an unknown result')
  }
  return { status: body.status, answer_only: body.answer_only === true }
}

/** The path of one session's routes. */
function sessionPath(sessionId: string): string {
  return `/api/sessions/${encodeURIComponent(sessionId)}`
}

/** Options for a JSON POST, with the session token when there is one. */
function jsonPost(body: unknown, token?: string): RequestInit {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (token !== undefined) headers.Authorization = `Bearer ${token}`
  return { method: 'POST', headers, body: JSON.stringify(body) }
}

/** One request to the backend; same-origin only, never cached, and given up after REQUEST_TIMEOUT_MS. */
async function request(url: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(url, { ...init, cache: 'no-store', credentials: 'same-origin', signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS) })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'TimeoutError') throw new RequestTimeoutError()
    throw error
  }
}

/** The status and JSON body of a form upload (null when the body was not JSON). */
type FormReply = { status: number; body: unknown }

/**
 * POSTs a multipart form with the session token, and calls onSent once the whole body has been sent.
 * XMLHttpRequest rather than fetch: only it reports when an upload has finished, which is when reading starts.
 * No Content-Type header: the browser sets multipart/form-data with its boundary.
 */
function sendForm(url: string, token: string, form: FormData, onSent: () => void): Promise<FormReply> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', url)
    xhr.setRequestHeader('Authorization', `Bearer ${token}`)
    xhr.responseType = 'json'
    xhr.timeout = REQUEST_TIMEOUT_MS
    // Upload listeners must be added before send(), or a small upload can finish unheard.
    xhr.upload.addEventListener('load', onSent)
    xhr.addEventListener('load', () => resolve({ status: xhr.status, body: xhr.response as unknown }))
    xhr.addEventListener('error', () => reject(new Error('Uploading failed')))
    xhr.addEventListener('abort', () => reject(new Error('Uploading was stopped')))
    xhr.addEventListener('timeout', () => reject(new RequestTimeoutError()))
    xhr.send(form)
  })
}

/** The sample state a sample client starts from. */
export type SampleState = 'map' | 'replay'

/**
 * A client that never touches the network. It starts from a sample view in the student's language and answers events
 * the way the backend does: it checks the version and move, then records the reply. It never checks any maths.
 */
export function createSampleClient(state: SampleState, language: Language): SessionClient {
  const sample = sampleViews(language)
  let view = structuredClone(sample[state])
  return {
    mode: 'sample',
    getView: async () => view,
    sendEvent: async (expectedVersion, moveId, event) => {
      const before = view
      view = applySampleEvent(view, toEnvelope(expectedVersion, moveId, event), sample.revisedWording)
      return { view, applied: view !== before }
    },
    // The sample never reaches a card and has no server to keep a decision record.
    getCard: async () => {
      throw new Error('The sample has no card.')
    },
    getInspector: async () => {
      throw new Error('The sample has no decision record.')
    },
    end: async () => undefined,
  }
}

/** Wraps an event with an id (a retried one, or a fresh one), the version the student saw and the move it answers. */
function toEnvelope(expectedVersion: number, moveId: string, event: SessionEvent, eventId?: string): EventEnvelope {
  return { ...event, event_id: eventId ?? newEventId(), expected_version: expectedVersion, move_id: moveId }
}

/** A random event id, so the server can recognise a retried request. getRandomValues also works over plain http. */
export function newEventId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('')
}

// Sample mode: answers events from the sample views.

/** Used only if a node has no sample wording; every sample node has one. */
const FALLBACK_REVISED_WORDING = 'I was trying something different here.'

/** The card events the sample answers: the four card replies and the revision replies. */
type IntentEnvelope = Extract<EventEnvelope, { payload: IntentRef }>

/** True for an event that answers a card's interpretation. */
function isIntentEvent(event: EventEnvelope): event is IntentEnvelope {
  return ['INTENT_CONFIRMED', 'INTENT_UNSURE', 'INTENT_CORRECTED', 'REVISION_CONFIRMED', 'REVISION_REJECTED'].includes(event.type)
}

/**
 * Applies one event to a sample view. A stale or unexpected event leaves the view unchanged, as a 409 would.
 * Nothing is verified: typed lines are recorded as "not checked". The sample has no tutor, so tutoring events and
 * source corrections are refused, as the backend refuses an event that does not fit.
 */
function applySampleEvent(current: StudentView, event: EventEnvelope, revisedWording: Readonly<Record<string, string>>): StudentView {
  if (event.expected_version !== current.version) return current
  const view = structuredClone(current)
  const graph = view.graph
  if (graph === null) return current
  if (event.type !== 'REPLAY_LINE_ADDED' && !isIntentEvent(event)) return current

  if (event.type === 'REPLAY_LINE_ADDED') {
    const move = view.pending_move
    const text = event.payload.text.trim()
    if (move === null || move.id !== event.move_id || text === '' || text.length > MAX_LINE_TEXT) return current
    const typed = graph.nodes.filter((node) => node.branch === 'replay')
    const number = typed.length + 1
    // Each typed line follows the previous one; the first follows the step the student is trying again from.
    const follows = typed.at(-1)?.id ?? move.target_node
    graph.nodes.push({
      id: `r${number}`,
      branch: 'replay',
      title: null,
      lines: [{ id: `T${number}`, text, mark: 'typed' }],
      source_ids: [`T${number}`],
      depends_on: follows === null ? [] : [follows],
      intent: null,
      status: 'not_checked',
      ask: null,
    })
    graph.revision += 1
  } else if (isIntentEvent(event)) {
    const node = graph.nodes.find((candidate) => candidate.id === event.payload.node_id)
    const intent = node?.intent
    const ask = node?.ask
    if (!node || !intent || !ask || ask.move_id !== event.move_id || intent.revision !== event.payload.intent_revision) {
      return current
    }
    const revision = intent.revision + 1
    switch (event.type) {
      case 'INTENT_CONFIRMED':
      case 'INTENT_UNSURE':
        if (ask.type !== 'CONFIRM_INTENT') return current
        node.intent = { ...intent, status: event.type === 'INTENT_CONFIRMED' ? 'confirmed' : 'unsure', revision }
        node.ask = null
        break
      case 'INTENT_CORRECTED': {
        const text = event.payload.text.trim()
        if (ask.type !== 'CONFIRM_INTENT' || text === '' || text.length > MAX_INTENT_TEXT) return current
        // A real server would propose wording from the student's text; the sample has one fixed wording per node.
        const proposal = revisedWording[node.id] ?? FALLBACK_REVISED_WORDING
        node.intent = { ...intent, proposal, revision }
        node.ask = { move_id: `${node.id}-revision-${revision}`, type: 'CONFIRM_REVISION', actions: ['confirm', 'not_quite'] }
        break
      }
      case 'REVISION_CONFIRMED':
        if (ask.type !== 'CONFIRM_REVISION' || intent.proposal === null) return current
        // Only now does the revised wording count as the student's confirmed thinking.
        node.intent = { text: intent.proposal, status: 'confirmed', proposal: null, revision }
        node.ask = null
        graph.revision += 1
        break
      case 'REVISION_REJECTED':
        if (ask.type !== 'CONFIRM_REVISION') return current
        // Back to the earlier wording and the same three replies; the student can explain again.
        node.intent = { ...intent, proposal: null, revision }
        node.ask = { move_id: `${node.id}-intent-${revision}`, type: 'CONFIRM_INTENT', actions: ['confirm', 'not_quite', 'unsure'] }
        break
    }
    if (view.phase === 'MAP' || view.phase === 'REINTERPRET') {
      view.phase = graph.nodes.some((candidate) => candidate.intent?.proposal) ? 'REINTERPRET' : 'MAP'
    }
  }

  view.version += 1
  return view
}
