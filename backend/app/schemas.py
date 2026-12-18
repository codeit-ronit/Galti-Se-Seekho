"""Typed models for session state (the canonical schema in IMPLEMENTATION.md section 13.3) and API bodies.

Pipeline part: shared types for every stage (API, graph, diagnosis, tutoring). Types and limits only, no logic.
Talks to: main.py (request and response bodies), session.py and graph.py (the student projection and events);
diagnosis and tutor modules in later milestones.
Enumerations are closed only where the specification lists every value. Fields of the canonical session whose full
value set is not yet specified (math statuses, cause status) stay plain strings until the milestone that produces them.
The student projection (StudentView and the models it holds) is what a student's browser receives. It mirrors the
types in frontend/src/api.ts and has no field for reference answers, answer keys, verdicts before they are revealed,
hypotheses, Grip or future steps; extra="forbid" makes a stray field fail loudly.
M6 part 3 (D46): the overall verdict on the original answer is shown from the start (Verdict: never where or what),
and the turning point only once it is revealed (TutoringViewFields, added by session.py beside the open move).
UI redesign B: a confirmed card whose maths holds (NodeView.holds), a status for every typed replay line (holds or
does not hold), and the replay line that did not hold with its explanation and one hint (WrongLineView).
"""

from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class Schema(BaseModel):
    """Base for every model here: unknown fields are rejected, so stray data fails loudly."""

    model_config = ConfigDict(extra="forbid")


# Enumerations taken from the specification.


class Phase(StrEnum):
    """Session phase: one state of the policy state machine (spec section 10)."""

    UPLOAD = "UPLOAD"
    CONFIRM_EVIDENCE = "CONFIRM_EVIDENCE"
    VERIFY = "VERIFY"
    MAP = "MAP"
    REINTERPRET = "REINTERPRET"
    DISCOVER = "DISCOVER"
    PROBE = "PROBE"
    REPAIR = "REPAIR"
    LADDER = "LADDER"
    REPLAY = "REPLAY"
    EXPLAIN = "EXPLAIN"
    TWIN = "TWIN"
    CARD = "CARD"
    HONEST_STOP = "HONEST_STOP"


class AttemptRoute(StrEnum):
    """How the attempt is routed after verification (spec section 7.6)."""

    DIAGNOSE = "DIAGNOSE"
    CORRECT_ANSWER_TRAP = "CORRECT_ANSWER_TRAP"
    CORRECT = "CORRECT"
    PARTIAL_VALID = "PARTIAL_VALID"
    NO_ATTEMPT = "NO_ATTEMPT"
    ONLY_ANSWER = "ONLY_ANSWER"
    MULTIPLE_QUESTIONS = "MULTIPLE_QUESTIONS"
    MISSING_OR_UNCERTAIN = "MISSING_OR_UNCERTAIN"  # the spec's "MISSING/UNCERTAIN" route
    UNSUPPORTED = "UNSUPPORTED"


class Stage(StrEnum):
    """Thinking stage where a break happened (adapted error-analysis stages, spec section 7.5)."""

    READING = "reading"
    COMPREHENSION = "comprehension"
    TRANSFORMATION = "transformation"
    PROCESS = "process"
    ENCODING = "encoding"


class Regime(StrEnum):
    """Assistance regime derived from Grip (spec section 9.3). Never shown to the student as a label."""

    WORKING = "WORKING"
    FAST = "FAST"
    STUCK = "STUCK"


class MoveType(StrEnum):
    """Every move in the move catalogue (spec section 10.1)."""

    CONFIRM_INTENT = "CONFIRM_INTENT"
    REINTERPRET = "REINTERPRET"
    CONFIRM_REVISION = "CONFIRM_REVISION"
    CONFIDENCE = "CONFIDENCE"
    SELF_CHECK = "SELF_CHECK"
    LOCATE_L1 = "LOCATE_L1"
    LOCATE_L2 = "LOCATE_L2"
    LOCATE_L3 = "LOCATE_L3"
    REVEAL = "REVEAL"
    PROBE = "PROBE"
    ASK_CHANGE = "ASK_CHANGE"
    EXPLAIN_STEP = "EXPLAIN_STEP"
    REREAD = "REREAD"
    DEFINE_SYMBOLS = "DEFINE_SYMBOLS"
    COMPARE_METHODS = "COMPARE_METHODS"
    REPAIR_SLIP = "REPAIR_SLIP"
    RUN_YOUR_RULE = "RUN_YOUR_RULE"
    REPRESENT = "REPRESENT"
    STEP_DOWN = "STEP_DOWN"
    CLASSMATE_ERROR = "CLASSMATE_ERROR"
    WORKED_TWIN = "WORKED_TWIN"
    FADED_TWIN = "FADED_TWIN"
    REPLAY = "REPLAY"
    EXPLAIN_WHY = "EXPLAIN_WHY"
    TWIN = "TWIN"
    OFFER_CHOICE = "OFFER_CHOICE"
    HONEST_STOP = "HONEST_STOP"
    CARD = "CARD"


# Session state.


class Question(Schema):
    """The selected question, as confirmed by the student."""

    text: str
    domain: str  # e.g. "real"
    asked_for: str  # e.g. "all roots"


class Intent(Schema):
    """The AI's tentative reading of what the student meant at a node, and the student's reply."""

    proposed: str
    confirmed: str | None = None
    status: str  # e.g. "pending"
    revision: int = Field(ge=1)


class MathStatus(Schema):
    """Verified mathematical status of a node, with local and global validity kept apart (spec 7.4)."""

    local_status: str  # e.g. "INVALID_LOSS"
    global_status: str  # e.g. "FIRST_BREAK", "CARRIED_FORWARD"
    relation: str  # e.g. "LOST", "EQUIVALENT"
    conditions: list[str]  # e.g. ["x != 0"]
    provenance: str  # e.g. "symbolic"
    evidence_ids: list[str]


class GraphNode(Schema):
    """One Thinking Map card: the written work, the tentative intent and the verified maths."""

    id: str
    source_ids: list[str]  # notebook lines and marks this node is built from, e.g. ["L1", "M1"]
    written_text: str
    intent: Intent
    math: MathStatus
    depends_on: list[str]
    branch: str  # e.g. "original"


class Graph(Schema):
    """The Thinking Map at one revision."""

    revision: int = Field(ge=1)
    nodes: list[GraphNode]


class ActiveBreak(Schema):
    """The break being worked on: where it is, at which stage, and how settled its cause is."""

    edge_id: str
    stage: Stage
    cause_status: str  # e.g. "tentative"
    last_safe_context_id: str
    hypothesis_ids: list[str]


class LearnerState(Schema):
    """Assistance state for the current break. Evidence-driven, never a label for the student."""

    grip: float = Field(ge=-8, le=8)  # clamped to [-8, 8]; a float because page-prior features step by 0.5
    regime: Regime
    rung: int = Field(ge=0, le=5)  # help ladder R0-R5; stopping is the HONEST_STOP phase
    substantive_turns: int = Field(ge=0)


class PendingMove(Schema):
    """The move the student is currently being asked to respond to."""

    id: str
    type: MoveType
    target_node: str | None = None


class Session(Schema):
    """Full session state. What the student's browser receives will be a separate, redacted projection."""

    session_id: str
    version: int = Field(ge=0)
    phase: Phase
    attempt_route: AttemptRoute | None = None  # unknown until the attempt is verified
    question: Question | None = None
    graph: Graph | None = None
    active_break: ActiveBreak | None = None
    learner: LearnerState
    pending_move: PendingMove | None = None


# Limits on what a student can send. They bound the map's size and every stored string.

MAX_QUESTION_TEXT = 500  # characters in a typed question
MAX_LINES = 30  # confirmed lines in one attempt
MAX_LINE_TEXT = 120  # characters in one line of working (frontend/src/api.ts uses the same number)
MAX_INTENT_TEXT = 300  # characters in "what I was trying to do" (frontend/src/api.ts uses the same number)
MAX_REPLAY_LINES = 20  # lines typed when trying again

Language = Literal["english", "hinglish"]  # the session's language for card wording; ids match the upload screen


# Student projection: the only session data a browser receives (spec 13.3: "Student projection includes only current
# question, permitted original evidence, revealed statuses, available actions, safe current move and final card").


class LineMark(StrEnum):
    """How a line appears: on the main working, crossed out, in the margin, or typed while trying again."""

    MAIN = "main"
    CROSSED_OUT = "crossed_out"
    MARGIN = "margin"
    TYPED = "typed"


class Branch(StrEnum):
    """Which branch a node is on: the working as written, crossed-out work kept as evidence, or a replay."""

    ORIGINAL = "original"
    ABANDONED = "abandoned"
    REPLAY = "replay"


class IntentStatus(StrEnum):
    """Where the student stands on an interpretation. OPEN: two interpretations failed, so it is left open (4.5)."""

    PENDING = "pending"
    CONFIRMED = "confirmed"
    UNSURE = "unsure"
    OPEN = "open"


class NodeStatus(StrEnum):
    """A status the student may see. None is sent before discovery, so no card looks wrong too early (spec 4.4)."""

    LAST_SAFE = "last_safe"
    TURNING_POINT = "turning_point"
    BASED_ON_EARLIER = "based_on_earlier"
    NOT_CHECKED = "not_checked"  # a typed line the verifier cannot check
    VERIFIED = "verified"  # a typed line that checks out against the verified context (teal: verified repair)
    DOES_NOT_HOLD = "does_not_hold"  # UI redesign B: a typed replay line that does not hold (coral, with icon and words)


class Reply(StrEnum):
    """A reply to a card's question. Ids are independent of display text and language (spec 10.1)."""

    CONFIRM = "confirm"
    NOT_QUITE = "not_quite"
    UNSURE = "unsure"


class LineView(Schema):
    """One line of the student's own work, exactly as written or typed."""

    id: str
    text: str
    mark: LineMark


class IntentView(Schema):
    """The tentative first-person reading of a step, any revised wording waiting for confirmation, and its version."""

    text: str
    status: IntentStatus
    proposal: str | None
    revision: int = Field(ge=1)


class CardAskView(Schema):
    """The question a card asks now: one move, and the replies it accepts."""

    move_id: str
    type: Literal[MoveType.CONFIRM_INTENT, MoveType.CONFIRM_REVISION]
    actions: list[Reply]


class NodeView(Schema):
    """One Thinking Map card as the student sees it."""

    id: str
    branch: Branch
    title: str | None
    lines: list[LineView]
    source_ids: list[str]  # the notebook lines this card holds
    depends_on: list[str]
    intent: IntentView | None
    status: NodeStatus | None
    ask: CardAskView | None
    # UI redesign B: set by session.py's view assembly once tutoring has started. True only after the student confirmed
    # this card and every main line on it is verified safe (spec 4.4: "optionally acknowledge valid maths separately");
    # never for the broken step or a carried-forward step.
    holds: bool = False


class GraphView(Schema):
    """The Thinking Map as the student sees it."""

    revision: int = Field(ge=1)
    nodes: list[NodeView]


class QuestionView(Schema):
    """The question as the student confirmed it."""

    text: str


class PendingMoveView(Schema):
    """A screen-level move open to the student: for now only typing new lines in a replay (D19)."""

    id: str
    type: Literal[MoveType.REPLAY]
    target_node: str | None  # the node the new lines follow; None means the question itself


class StudentView(Schema):
    """Everything a student's browser receives about a session. Question and graph are empty until confirmation."""

    session_id: str
    version: int = Field(ge=0)
    phase: Phase
    question: QuestionView | None
    graph: GraphView | None
    pending_move: PendingMoveView | None


class Verdict(StrEnum):
    """The verdict banner on the verified original (M6 part 3, D46). It never says where the problem is or what the
    answer is; the browser words it in the student's language."""

    NOT_YET = "not_yet"  # a verified break, and the final answer is not right
    RIGHT_ANSWER_BROKEN_STEP = "right_answer_broken_step"  # the final answer is right, but a step in between is not
    CHECKS_OUT = "checks_out"  # complete, and every checked step holds
    CANNOT_CHECK = "cannot_check"  # partial, answer only, an unclear reading, or a question that cannot be checked


class WrongLineView(Schema):
    """UI redesign B: the last replay line the student typed, when it did not hold, kept until they type the next one.
    text is their own line; note says what went wrong with it (the library's named-step wording when a rule reproduces
    it, otherwise a plain line); hint is one hint after a new error (that mistake's counterexample or representation,
    or a plain nudge) with the representation's visual, if any. Approved wording only, never an answer (spec 11.2)."""

    line_id: str
    text: str
    note: str
    hint: str | None
    visual: dict[str, Any] | None


class TutoringViewFields(Schema):
    """What session.py adds to the student view once tutoring has started (M6 part 3, D46), beside the open move.
    turning_point and last_safe stay None until the student ticks the broken card, locates it, or the policy reveals
    it; feedback is one approved line about the last probe or counterexample answer, shown with the move after it.
    UI redesign B: wrong_line (see WrongLineView), and replay_solved once the replay reached a verified complete answer.
    unfinished_line: the last replay line when it holds but still has the unknown on the right side (same shape: note
    says it is true but not an answer yet, hint is one route that keeps every solution)."""

    verdict: Verdict
    turning_point: str | None
    last_safe: str | None
    feedback: str | None
    wrong_line: WrongLineView | None = None
    replay_solved: bool = False
    unfinished_line: WrongLineView | None = None


# API bodies.


class HealthResponse(Schema):
    """Body of GET /api/health: readiness and whether a Groq key is configured (never the key)."""

    status: Literal["ok"]
    groq_key_configured: bool


class CreateSessionRequest(Schema):
    """Body of POST /api/sessions."""

    lang: Language


class SessionCreated(Schema):
    """Reply to POST /api/sessions: the opaque id, the bearer token for every later call, and the state version."""

    session_id: str
    token: str
    version: int = Field(ge=0)


LineText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_LINE_TEXT)]


class ConfirmRequest(Schema):
    """Body of POST /api/sessions/{id}/confirm: the typed question and working, one line each (photos come in M5)."""

    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION_TEXT)]
    lines: list[LineText] = Field(min_length=1, max_length=MAX_LINES)


class IntentRef(Schema):
    """Which card an intent event answers, and the interpretation version the student was looking at."""

    node_id: str = Field(min_length=1, max_length=16)
    intent_revision: int = Field(ge=1)


class IntentCorrection(IntentRef):
    """After "Not quite": what the student says they were trying to do."""

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_INTENT_TEXT)]


class ReplayLine(Schema):
    """One line typed while trying again."""

    text: LineText


class EventBase(Schema):
    """Fields every event carries (spec 13.4): a client-chosen id, the version it was made on, and the move it answers."""

    event_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")
    expected_version: int = Field(ge=0)
    move_id: str = Field(min_length=1, max_length=64)


class IntentConfirmedEvent(EventBase):
    """The student replies "That's my thinking" to a card's interpretation."""

    type: Literal["INTENT_CONFIRMED"]
    payload: IntentRef


class IntentUnsureEvent(EventBase):
    """The student replies "I don't remember" to a card's interpretation."""

    type: Literal["INTENT_UNSURE"]
    payload: IntentRef


class IntentCorrectedEvent(EventBase):
    """The student replies "Not quite" and says in their own words what they were trying to do."""

    type: Literal["INTENT_CORRECTED"]
    payload: IntentCorrection


class RevisionConfirmedEvent(EventBase):
    """The student confirms the revised interpretation."""

    type: Literal["REVISION_CONFIRMED"]
    payload: IntentRef


class RevisionRejectedEvent(EventBase):
    """The student says the revised interpretation is still not right."""

    type: Literal["REVISION_REJECTED"]
    payload: IntentRef


class ReplayLineAddedEvent(EventBase):
    """A new line typed in the replay branch."""

    type: Literal["REPLAY_LINE_ADDED"]
    payload: ReplayLine


SessionEvent = Annotated[
    IntentConfirmedEvent
    | IntentUnsureEvent
    | IntentCorrectedEvent
    | RevisionConfirmedEvent
    | RevisionRejectedEvent
    | ReplayLineAddedEvent,
    Field(discriminator="type"),
]


class SourceCorrection(Schema):
    """"That isn't what I wrote", from the map: the card whose written line was misread, and what it really says."""

    node_id: str = Field(min_length=1, max_length=16)
    text: LineText


class SourceCorrectedEvent(EventBase):
    """A source correction from the active map (M4 follow-up; spec 10: "source correction from active map returns to
    verify"). The evidence is updated and the work re-verified; it earns no Grip. move_id names the open move: the
    pending move, or any open card question while the map is asking."""

    type: Literal["SOURCE_CORRECTED"]
    payload: SourceCorrection


# Photo upload and transcription confirmation (M5; IMPLEMENTATION.md 4.3, 6 and 13.4). Only what crosses the API is
# here; the reader's own types (its model output, the stored reading and the confirmation) live in reader.py.


class WrittenKind(StrEnum):
    """How a transcribed line appears on the page. A separate second attempt is kept as evidence, like margin work."""

    MAIN = "main"
    CROSSED_OUT = "crossed_out"
    MARGIN = "margin"  # margin or rough work
    ALTERNATE = "alternate"  # another attempt at the same question, not crossed out


class AnnotationMark(StrEnum):
    """A mark the student made on a line (spec 6.3: annotation marks)."""

    BOXED = "boxed"
    CIRCLED = "circled"
    UNDERLINED = "underlined"
    TICKED = "ticked"
    ARROW = "arrow"


class PhotoTip(StrEnum):
    """Advice about a photo from Pillow-only heuristics (D25). Never a reason to refuse readable handwriting."""

    BLURRY = "blurry"
    DARK = "dark"
    BRIGHT = "bright"
    SMALL = "small"


class ReadOutcome(StrEnum):
    """What came of reading the photos: a transcription to confirm, a polite refusal, or a fallback to retake or type."""

    READ = "read"
    NOT_MATHS = "not_maths"
    NOT_READ = "not_read"  # the reader failed after its one retry, or is unavailable or out of budget


QuestionText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION_TEXT)]


class PhotoView(Schema):
    """One uploaded photo, by its position in the upload, with any advice about it."""

    index: int = Field(ge=0)
    tips: list[PhotoTip]


class ReadQuestionView(Schema):
    """A question the reader found, exactly as transcribed, with the symbols it was unsure about."""

    id: str
    text: str
    unclear: list[str]
    critical: bool  # an unclear symbol could change the maths, so the student checks it before going on


class ReadLineView(Schema):
    """One transcribed line, exactly as read: no verdict and no mistake indicator of any kind (spec 4.3)."""

    id: str
    text: str
    kind: WrittenKind
    photo: int = Field(ge=0)
    question: str | None  # the id of the question it belongs to, if the reader could tell
    marks: list[AnnotationMark]
    unclear: list[str]
    critical: bool


class UploadReply(Schema):
    """Reply to POST /api/sessions/{id}/upload: the session view and the transcription to confirm (spec 13.4: "safe
    transcription candidates/quality"). Givens, the requested quantity and any LaTeX stay server-side."""

    view: StudentView
    outcome: ReadOutcome
    photos: list[PhotoView]
    questions: list[ReadQuestionView]
    lines: list[ReadLineView]


class EvidenceLine(Schema):
    """One line as the student confirms it. text is what is written there: changing it is a transcription correction
    ("That isn't what I wrote"). repair is a maths repair ("I just spotted a maths mistake"): a new revision, while
    text stays as written. unreadable is "I can't read this": the line is kept and not checked."""

    source: Annotated[str, StringConstraints(pattern=r"^R\d{1,2}$")] | None = None  # the reading's line id; None if added
    text: LineText
    kind: WrittenKind
    unreadable: bool = False
    repair: LineText | None = None


class ConfirmEvidenceRequest(Schema):
    """Body of POST /api/sessions/{id}/confirm after a photo was read: the chosen question and the confirmed lines."""

    question: QuestionText
    question_source: Annotated[str, StringConstraints(pattern=r"^Q\d$")] | None = None  # None: typed by the student
    lines: list[EvidenceLine] = Field(min_length=1, max_length=MAX_LINES)


# Evaluator inspector (M4 follow-up; spec 4.9 and 13.4): GET /api/sessions/{id}/inspector, off by default. Sanitized
# decision records built from the actual backend state. No field here holds a reference answer, an answer key (a
# move's or probe's answer, a hypothesis's predicted option, a twin's answers or steps), a lost or gained root, a
# secret or model reasoning.


class InspectorBreak(Schema):
    """A break address: where (verified), the stage and cause with their certainty, and the kind of fact found."""

    index: int
    branch: str | None  # "original" or "replay"; None for a break in the student's twin lines
    edge_id: str
    line_id: str
    node_id: str | None
    located: str | None  # how the break was found: card, no_hint, hint, revealed, twin, replay (a coral replay line)
    bug_id: str | None  # the library rule that reproduces the break, if one does
    location_kind: str | None
    stage: str | None
    stage_certainty: str | None
    cause: str | None
    cause_certainty: str | None
    candidate_causes: list[str]
    fact: str | None  # the edge, check kind and relation only (e.g. "L1->L3: equation LOST"); no values
    fact_provenance: str | None


class InspectorEvidence(Schema):
    """One evidence record about a hypothesis."""

    id: str
    kind: str
    detail: str


class InspectorHypothesis(Schema):
    """One rival hypothesis with its heuristic weight and the evidence for and against it."""

    id: str
    cause: str
    stage: str
    source: str
    rule: str | None  # None for model-proposed wording, which is withheld (it could name a root)
    bug_id: str | None
    reproduction: str
    weight: float  # a hand-tuned heuristic weight, not a probability
    evidence_for: list[InspectorEvidence]
    evidence_against: list[InspectorEvidence]


class InspectorFeature(Schema):
    """One page-prior feature and its weight."""

    feature: str
    weight: float


class InspectorLedgerEntry(Schema):
    """One Grip ledger entry."""

    action_id: str
    event: str
    delta: float
    grip_after: float
    regime_after: str
    note: str


class InspectorGrip(Schema):
    """Grip, its page prior, the regime and the ledger."""

    value: float
    page_prior: float
    page_features: list[InspectorFeature]
    regime: str
    rung: int
    substantive_turns: int
    substantive_budget: int
    engagement: int
    disengaged: bool
    ledger: list[InspectorLedgerEntry]


class InspectorMove(Schema):
    """The open move and the policy rule that chose it; option ids only, never the key."""

    id: str
    type: str
    phase: str
    rule: str
    rung: int | None
    strategy: str | None
    target_node: str | None
    options: list[str]


class InspectorRejection(Schema):
    """A twin candidate that was rejected, and why."""

    candidate: str
    why: str


class InspectorTwin(Schema):
    """A twin the policy built: its kind and question, and the candidates rejected on the way."""

    role: str  # worked, faded or diagnostic
    kind: str
    diagnostic: bool
    question_text: str
    rejected: list[InspectorRejection]


class InspectorModelCall(Schema):
    """One model call: what for, which model, how many requests, how long."""

    purpose: str
    model: str
    requests: int
    latency_ms: int


class InspectorModels(Schema):
    """Model IDs, the session's request count and budget, and each call with its latency."""

    text_model: str
    vision_model: str
    access: bool  # whether this session has model access (a key is configured)
    requests_made: int
    request_budget: int
    calls: list[InspectorModelCall]


class InspectorSourceCorrection(Schema):
    """A change to the evidence: the student's own text before and after."""

    type: str
    target: str
    before: str | None
    after: str | None


class InspectorView(Schema):
    """Body of GET /api/sessions/{id}/inspector: "How the AI decided"."""

    label: str
    phase: Phase
    route: str | None
    active_break: InspectorBreak | None
    closed_breaks: list[InspectorBreak]
    hypotheses: list[InspectorHypothesis]  # for the active break
    grip: InspectorGrip | None
    next_move: InspectorMove | None
    twins: list[InspectorTwin]
    unavailable: list[str]  # moves or strategies the policy could not build (no counterexample, no verified twin)
    guards: list[str]  # guard outcomes; empty until M7
    models: InspectorModels
    source_corrections: list[InspectorSourceCorrection]
