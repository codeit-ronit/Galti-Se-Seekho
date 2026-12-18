"""Session store and event reducer: in-memory sessions behind an opaque bearer token, with a lock per session, a
30-minute inactivity TTL, version checks, idempotent events and atomic commits (IMPLEMENTATION.md 13.4 and 14).

Pipeline part: API (session state). Used by main.py (the routes).
Talks to: verify.py (checking the confirmed lines), graph.py (building the map, the intent events, replay and the
projection) and schemas.py (events, views and phases).
How a change happens: under the session's lock, a repeated event id gets the reply it got the first time; an event
made on an older version gets 409 and the current view; any other event is validated against the current state by
the reducer, which returns a new state. The state is immutable, so the new one replaces the old one in a single
assignment, only after every check and change has succeeded: a failure leaves the session as it was.
Nothing is written to disk or logged. Only a digest of each token is kept. DELETE and the TTL purge a session at once.
Photo sessions (M5) also talk to reader.py (photos, reading, confirmation) and, through llm.py, to the models: the
photos live in the session's state in memory only, so they are purged with it. Every session gets model access when
a key is configured (photo sessions at upload, typed sessions at confirm: D33's change), with its own call budget (D3).
Tutoring (M4) talks to tutor.py: confirmation starts the tutor, each event goes through the tutor's policy after the
map's reducer, the student view gains the open move, and card() serves the Thinking Diff card data.
M4 follow-up: SOURCE_CORRECTED from the map updates the evidence, re-verifies and rebuilds the map keeping valid work,
then hands it to the tutor; inspector() serves sanitized decision records, with a log of the session's model calls.
M7 (safety) talks to guards.py. Every view, card and inspector reply passes the answer-leak guard last: failing text is
replaced by approved wording, and model wording that fails is discarded for its template. Student free text is checked
for distress before anything else (the supportive response then replaces teaching until the student goes back to the
maths or stops) and for injection (recorded, still only data). Guard outcomes feed the inspector's guard list. The
store also keeps the per-client request counters behind main.py's rate limits.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from collections import OrderedDict
from types import MappingProxyType
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from app import graph
from app.schemas import (
    IntentConfirmedEvent,
    IntentCorrectedEvent,
    IntentUnsureEvent,
    Language,
    MoveType,
    PendingMove,
    PendingMoveView,
    Phase,
    QuestionView,
    ReplayLineAddedEvent,
    RevisionConfirmedEvent,
    RevisionRejectedEvent,
    SessionEvent,
    StudentView,
)
from app.verify import StudentLine, verify_attempt
from app import reader
from app.llm import ModelSession
from app.schemas import ConfirmEvidenceRequest, PhotoView, ReadOutcome, UploadReply
from app.schemas import IntentStatus, LineMark, SourceCorrectedEvent
from app.schemas import InspectorModelCall, InspectorModels, InspectorSourceCorrection, InspectorView
from app import tutor
from app.config import get_settings
from collections import deque
from typing import Annotated, Union
from pydantic import Field
from app import guards

SESSION_TTL_SECONDS = 30 * 60  # spec 14: purge after 30 minutes of inactivity
REMEMBERED_REPLIES = 64  # replies kept per session, so a retried event gets the same answer
REPLAY_MOVE_ID = "replay-1"


class SessionNotFound(Exception):
    """No live session matches this id and token: unknown, expired, deleted, or the token is wrong."""


@dataclass(frozen=True)
class SessionState:
    """Everything an event can change. Immutable: the reducer returns a new state and the store swaps it in."""

    version: int
    phase: Phase
    thinking_map: graph.ThinkingMap | None = None
    pending_move: PendingMove | None = None  # a screen-level move; in M2 only a replay's REPLAY move
    evidence: reader.Evidence | None = None  # photo sessions (M5): photos, the reading and the confirmation
    tutor: tutor.TutorState | None = None  # M4: Grip, regime, rung, active break, budgets, pending move (server-only)
    source_corrections: tuple[reader.EvidenceEvent, ...] = ()  # corrections made from the map, append-only
    support: guards.Support | None = None  # M7: the supportive response is open; teaching waits for the student
    support_acknowledged: frozenset[str] = frozenset()  # M7: digests of texts already answered with support


@dataclass
class SessionRecord:
    """One live session: its id, a digest of its token, its language, its state, and replies kept for retries."""

    session_id: str
    token_digest: bytes
    language: Language
    state: SessionState
    last_active: float
    lock: threading.Lock = field(default_factory=threading.Lock)
    replies: OrderedDict[str, dict[str, Any]] = field(default_factory=OrderedDict)
    closed: bool = False
    models: ModelSession | None = None  # model access: at upload (photo) or confirm (typed); None without a key
    model_log: list[tutor.ModelCall] = field(default_factory=list)  # reading and wording calls, for the inspector
    guard_log: list[str] = field(default_factory=list)  # M7: guard outcomes for the inspector (kinds and places only)
    answer_key: tuple[str, guards.AnswerKey | None] | None = None  # M7: (question, private key), solved once


@dataclass(frozen=True)
class Outcome:
    """What a route sends back: the HTTP status and the student view (current, or the remembered one)."""

    status_code: int
    body: dict[str, Any]


class SessionStore:
    """In-memory sessions keyed by an opaque random id; each opens only with its own bearer token."""

    def __init__(self, ttl_seconds: float = SESSION_TTL_SECONDS, clock: Callable[[], float] = time.monotonic) -> None:
        """Start empty. The clock can be replaced, so tests can move time forward."""
        self._ttl = ttl_seconds
        self._clock = clock
        self._records: dict[str, SessionRecord] = {}
        self._lock = threading.Lock()
        self.rate = RateCounter(clock)  # M7: per-client request counters for main.py's rate limits

    def create(self, language: Language) -> tuple[SessionRecord, str]:
        """Start a session and return it with its token. The token itself is not stored, only its digest."""
        token = secrets.token_urlsafe(32)
        record = SessionRecord(
            session_id=secrets.token_urlsafe(16),
            token_digest=_digest(token),
            language=language,
            state=SessionState(version=0, phase=Phase.UPLOAD),
            last_active=self._clock(),
        )
        with self._lock:
            self._purge_expired()
            self._records[record.session_id] = record
        return record, token

    def open(self, session_id: str, token: str) -> SessionRecord:
        """The live session for this id and token, else SessionNotFound. Each use restarts the inactivity clock."""
        with self._lock:
            self._purge_expired()
            record = self._records.get(session_id)
            # compare_digest takes the same time whether or not the token matches.
            if record is None or not hmac.compare_digest(record.token_digest, _digest(token)):
                raise SessionNotFound
            record.last_active = self._clock()
            return record

    def delete(self, session_id: str, token: str) -> None:
        """End a session and drop everything held for it, after any event in progress has finished."""
        record = self.open(session_id, token)
        with record.lock:
            record.closed = True
        with self._lock:
            self._records.pop(session_id, None)

    def count(self) -> int:
        """How many sessions are held now (expired ones are dropped first)."""
        with self._lock:
            self._purge_expired()
            return len(self._records)

    def _purge_expired(self) -> None:
        """Drop sessions idle for longer than the TTL. The caller holds the store lock."""
        now = self._clock()
        for session_id in [key for key, record in self._records.items() if now - record.last_active > self._ttl]:
            self._records.pop(session_id).closed = True


def _digest(token: str) -> bytes:
    """A SHA-256 digest of a token: what the store keeps instead of the token."""
    return hashlib.sha256(token.encode("utf-8")).digest()


# Operations on one session. Each holds the session's lock for its whole run.


def current_view(record: SessionRecord) -> dict[str, Any]:
    """The student view of the session now."""
    with record.lock:
        _ensure_open(record)
        return _view(record)


def confirm(
    record: SessionRecord, question: str, lines: Sequence[str], make_models: Callable[[], ModelSession | None] | None = None
) -> Outcome:
    """Confirm the typed question and working: verify them and build the Thinking Map. 409 if already confirmed.
    make_models (D33's change): a typed session gets model access too when a key is configured, so diagnosis and
    explanation scoring work as in a photo session. Tests stay offline through a fake factory, not by session type.

    Typed lines are all active working, read in order (L1, L2, ...). Photo reading, with crossed-out and margin work
    and the split between transcription edits and maths repairs, arrives in M5.
    """
    with record.lock:
        _ensure_open(record)
        if record.state.phase is not Phase.UPLOAD:
            return Outcome(409, _view(record))
        blocked = _guard_input(record, (question, *lines), "typed confirm")  # M7: distress first; nothing is processed
        if blocked is not None:
            return blocked
        if record.models is None and make_models is not None:
            record.models = make_models()
        notebook = tuple(StudentLine(f"L{number}", text) for number, text in enumerate(lines, start=1))
        attempt = verify_attempt(question, notebook)
        thinking_map = graph.build_map(question, notebook, attempt, record.language)
        record.state = SessionState(version=record.state.version + 1, phase=Phase.MAP, thinking_map=thinking_map)
        record.state = _start_tutor(record, record.state)  # M4: the policy chooses the first move
        return Outcome(200, _view(record))


def apply_event(record: SessionRecord, event: SessionEvent) -> Outcome:
    """Apply one student event. A repeated event id gets its earlier reply; a stale version or an event the state
    cannot accept gets 409 with the current view; anything else is reduced and committed in one step."""
    with record.lock:
        _ensure_open(record)
        remembered = record.replies.get(event.event_id)
        if remembered is not None:
            return Outcome(200, remembered)
        if event.expected_version != record.state.version:
            return Outcome(409, _view(record))
        try:
            new_state = _reduce_tutored(record, event)  # M4: reduce, then the tutor (or a tutoring event)
        except graph.GraphError:
            return Outcome(409, _view(record))
        record.state = new_state  # the commit: one assignment, after everything succeeded
        body = _view(record)
        record.replies[event.event_id] = body
        while len(record.replies) > REMEMBERED_REPLIES:
            record.replies.popitem(last=False)
        return Outcome(200, body)


def reduce(state: SessionState, event: SessionEvent) -> SessionState:
    """Validate one event against the state and return the next state; GraphError if it cannot be applied now.

    The controller owns transitions: the event names a move and a card version, and graph.py checks both before
    changing anything. In M2 no event starts a replay; the policy will (M4).
    """
    thinking_map = state.thinking_map
    if thinking_map is None:
        raise graph.GraphError("the working has not been confirmed yet")
    match event:
        case IntentConfirmedEvent(payload=ref):
            new_map = graph.confirm_intent(thinking_map, ref.node_id, ref.intent_revision, event.move_id)
        case IntentUnsureEvent(payload=ref):
            new_map = graph.mark_unsure(thinking_map, ref.node_id, ref.intent_revision, event.move_id)
        case IntentCorrectedEvent(payload=ref):
            new_map = graph.correct_intent(thinking_map, ref.node_id, ref.intent_revision, event.move_id, ref.text)
        case RevisionConfirmedEvent(payload=ref):
            new_map = graph.confirm_revision(thinking_map, ref.node_id, ref.intent_revision, event.move_id)
        case RevisionRejectedEvent(payload=ref):
            new_map = graph.reject_revision(thinking_map, ref.node_id, ref.intent_revision, event.move_id)
        case ReplayLineAddedEvent(payload=line):
            move = state.pending_move
            if move is None or move.type is not MoveType.REPLAY or move.id != event.move_id:
                raise graph.GraphError("no replay is open for this move")
            new_map = graph.add_replay_line(thinking_map, line.text)
        case _:
            raise graph.GraphError("unknown event")
    return replace(state, version=state.version + 1, phase=_phase_after(state.phase, new_map), thinking_map=new_map)


def open_replay(record: SessionRecord) -> None:
    """Open a replay branch from the last safe checkpoint, with its REPLAY move. The policy decides when (M4);
    in M2 nothing in the API calls this, so replay stays in sample mode in the UI."""
    with record.lock:
        _ensure_open(record)
        state = record.state
        if state.thinking_map is None:
            raise graph.GraphError("the working has not been confirmed yet")
        new_map = graph.start_replay(state.thinking_map)
        if new_map.replay is None:
            raise graph.GraphError("the replay did not open")
        move = PendingMove(id=REPLAY_MOVE_ID, type=MoveType.REPLAY, target_node=new_map.replay.from_node)
        record.state = replace(state, version=state.version + 1, phase=Phase.REPLAY, thinking_map=new_map, pending_move=move)


def _phase_after(phase: Phase, thinking_map: graph.ThinkingMap) -> Phase:
    """MAP while cards are answered; REINTERPRET while a revised interpretation waits for confirmation (spec 10)."""
    if phase not in (Phase.MAP, Phase.REINTERPRET):
        return phase
    waiting = any(intent.proposal is not None for intent in thinking_map.intents.values())
    return Phase.REINTERPRET if waiting else Phase.MAP


def _ensure_open(record: SessionRecord) -> None:
    """SessionNotFound if the session was deleted or expired while this request waited for its lock."""
    if record.closed:
        raise SessionNotFound


def _view(record: SessionRecord) -> dict[str, Any]:
    """The student projection of the current state, ready to send as JSON. Nothing else leaves the server."""
    state = record.state
    thinking_map = state.thinking_map
    move = state.pending_move
    view = StudentView(
        session_id=record.session_id,
        version=state.version,
        phase=state.phase,
        question=QuestionView(text=thinking_map.question) if thinking_map is not None else None,
        graph=graph.project_graph(thinking_map) if thinking_map is not None else None,
        pending_move=(
            PendingMoveView(id=move.id, type=MoveType.REPLAY, target_node=move.target_node)
            if move is not None and move.type is MoveType.REPLAY
            else None
        ),
    )
    body = _tutor_view(state, view.model_dump(mode="json"))  # M4: the open move, and only the cards it asks about
    return _guarded_view(record, body)  # M7: the supportive response, then the answer-leak guard


# Photo sessions (M5): reading the photos, confirming the transcription, and model wording. Everything above is
# unchanged; these functions add to it.


def upload_photos(
    record: SessionRecord, photos: Sequence[reader.PreparedPhoto], make_models: Callable[[], ModelSession | None]
) -> Outcome:
    """Read one or two checked photos. After a reading the session waits for the student to confirm the transcription
    (CONFIRM_EVIDENCE), with the photos kept in its state in memory only, so DELETE and the TTL purge them with it.
    A refusal or a failed reading leaves the state as it was: the student retakes the photo or types. 409 after the
    work is confirmed. A photo session's model access is given here (a typed one's at confirm)."""
    with record.lock:
        _ensure_open(record)
        state = record.state
        if state.phase not in (Phase.UPLOAD, Phase.CONFIRM_EVIDENCE):
            return Outcome(409, _view(record))
        if state.support is not None:  # M7: nothing new until the student answers the supportive response
            return Outcome(409, _view(record))
        if record.models is None:
            record.models = make_models()
        models = record.models
        if models is None or not models.allows():
            result = reader.ReadResult(ReadOutcome.NOT_READ, None)  # no key or no budget left: manual entry
        else:
            before, started = models.provider.calls_made, time.monotonic()
            result = reader.read_photos(models, photos)
            _log_call(record, "photo reading", models.vision_model, before, started)
        if result.reading is not None:
            evidence = reader.Evidence(tuple(photos), result.reading)
            record.state = replace(state, version=state.version + 1, phase=Phase.CONFIRM_EVIDENCE, evidence=evidence)
            _support_needed(record, reader.reading_texts(result.reading), "photo reading")  # M7: the reading is kept
        return Outcome(200, _upload_reply(record, result, photos))


def confirm_evidence(record: SessionRecord, request: ConfirmEvidenceRequest) -> Outcome:
    """Confirm the transcription of the photos: build the notebook (transcription corrections, maths repairs and
    unreadable lines kept apart, as evidence events), verify it, build the map, and word its cards with one batched
    model call (D22; templates if that fails). 409 if there is no reading to confirm. Raises reader.EvidenceError
    or graph.GraphError if the request does not fit the reading; the state is then unchanged."""
    with record.lock:
        _ensure_open(record)
        state = record.state
        evidence = state.evidence
        if state.phase is not Phase.CONFIRM_EVIDENCE or evidence is None:
            return Outcome(409, _view(record))
        confirmation = reader.confirm_reading(evidence.reading, request)
        blocked = _guard_input(record, (confirmation.question, *(line.text for line in confirmation.notebook)), "photo confirm")
        if blocked is not None:  # M7: distress first; nothing is processed or sent to a model
            return blocked
        attempt = verify_attempt(confirmation.question, confirmation.checked)
        built = graph.build_map(confirmation.question, confirmation.notebook, attempt, record.language)
        thinking_map = graph.mark_unreadable(built, confirmation.unreadable)
        models = record.models
        templated = thinking_map
        if models is not None and models.allows():
            before, started = models.provider.calls_made, time.monotonic()
            thinking_map = graph.propose_wording(models.provider, models.text_model, thinking_map)
            _log_call(record, "card wording", models.text_model, before, started)
            thinking_map = _screen_wording(record, state, templated, thinking_map)  # M7: the answer-leak guard
        record.state = replace(
            state,
            version=state.version + 1,
            phase=Phase.MAP,
            thinking_map=thinking_map,
            evidence=replace(evidence, confirmation=confirmation),
        )
        record.state = _start_tutor(record, record.state)  # M4: the policy chooses the first move
        return Outcome(200, _view(record))


def apply_event_with_models(record: SessionRecord, event: SessionEvent) -> Outcome:
    """apply_event, except that "Not quite" in a session with model access also asks the text model to reword the
    student's words for them to confirm (D22). If the call fails, the budget is spent or the wording fails the guard, the student's own
    words are echoed, exactly as apply_event does. Repeated and stale events are answered before any model call."""
    if record.models is None or not isinstance(event, IntentCorrectedEvent):
        return apply_event(record, event)
    with record.lock:
        _ensure_open(record)
        remembered = record.replies.get(event.event_id)
        if remembered is not None:
            return Outcome(200, remembered)
        state = record.state
        if event.expected_version != state.version:
            return Outcome(409, _view(record))
        try:
            new_state = _tutor_after(record, state, reduce(state, event), event)  # checks the card is asking, and gives the echoed version
        except graph.GraphError:
            return Outcome(409, _view(record))
        models = record.models
        if models is not None and state.thinking_map is not None and models.allows():
            ref = event.payload
            before, started = models.provider.calls_made, time.monotonic()
            proposal = graph.reword_correction(models.provider, models.text_model, state.thinking_map, ref.node_id, ref.text)
            _log_call(record, "rewording", models.text_model, before, started)
            proposal = _screen_rewording(record, state, proposal, ref.text)  # M7: the answer-leak guard
            if proposal is not None:
                try:
                    reworded = graph.correct_intent_reworded(
                        state.thinking_map, ref.node_id, ref.intent_revision, event.move_id, ref.text, proposal
                    )
                    new_state = replace(new_state, thinking_map=reworded)
                except graph.GraphError:
                    pass  # keep the echo
        return _commit(record, event.event_id, new_state)


def _commit(record: SessionRecord, event_id: str, new_state: SessionState) -> Outcome:
    """Swap in the new state (the commit), remember the reply for a retried event, and send it, as apply_event does."""
    record.state = new_state
    body = _view(record)
    record.replies[event_id] = body
    while len(record.replies) > REMEMBERED_REPLIES:
        record.replies.popitem(last=False)
    return Outcome(200, body)


def _upload_reply(record: SessionRecord, result: reader.ReadResult, photos: Sequence[reader.PreparedPhoto]) -> dict[str, Any]:
    """The reply to an upload: the session view, the outcome, advice for each photo and the transcription to confirm."""
    questions, lines = reader.reading_view(result.reading) if result.reading is not None else ([], [])
    view = _view(record)
    support = view.pop("support", None)  # M7: StudentView has no support field; it is added back below
    reply = UploadReply(
        view=StudentView.model_validate(view),
        outcome=result.outcome,
        photos=[PhotoView(index=index, tips=list(photo.tips)) for index, photo in enumerate(photos)],
        questions=questions,
        lines=lines,
    )
    body = reply.model_dump(mode="json")
    if support is not None:
        body["view"]["support"] = support
    return body


# Tutoring (M4): the tutor's state rides in SessionState.tutor. Everything above is unchanged except four one-line
# hooks (both confirms start the tutor, both event paths run it, and the view adds its move). The policy decides;
# the reducer only validates, hands events to tutor.py and commits the result atomically.


def _start_tutor(record: SessionRecord, state: SessionState) -> SessionState:
    """Start tutoring a freshly confirmed map: page prior, original break, first move. Maths repairs from the Confirm
    screen go along so a verified self-catch can be scored."""
    if state.thinking_map is None:
        return state
    budget = get_settings().max_model_calls_per_session
    step = tutor.start(state.thinking_map, model_budget=budget, models=_model_access(record), maths_repairs=_maths_repairs(state))
    return _with_step(state, step)


def _maths_repairs(state: SessionState) -> tuple[tuple[str, str], ...]:
    """Maths repairs made on the Confirm screen (line id, repaired text), for scoring a verified self-catch."""
    if state.evidence is None or state.evidence.confirmation is None:
        return ()
    return tuple((revision.line_id, revision.text) for revision in state.evidence.confirmation.revisions)


def _with_step(state: SessionState, step: tutor.Step) -> SessionState:
    """The session state after a tutor step: its tutor state, map, phase and pending move."""
    return replace(state, tutor=step.tutor, thinking_map=step.thinking_map, phase=step.phase, pending_move=step.pending_move)


def _model_access(record: SessionRecord) -> tutor.ModelAccess | None:
    """The text model for the tutor, only while the session's call budget (D3) allows another call."""
    models = record.models
    if models is None or not models.allows():
        return None
    return tutor.ModelAccess(models.provider, models.text_model)


def _reduce_tutored(record: SessionRecord, event: Any) -> SessionState:
    """The next state for an event: a tutoring event goes to tutor.py; an M2 event is reduced as before, then the
    tutor sees it. graph.GraphError (or tutor.TutorError, a subclass) if it cannot be applied now."""
    state = record.state
    if isinstance(event, SourceCorrectedEvent):
        return _source_corrected(record, state, event)
    if isinstance(event, tutor.TUTOR_EVENT_TYPES):
        if state.tutor is None or state.thinking_map is None:
            raise graph.GraphError("tutoring has not started")
        step = tutor.apply_tutor_event(state.tutor, state.thinking_map, event, _model_access(record))
        return replace(_with_step(state, step), version=state.version + 1)
    return _tutor_after(record, state, reduce(state, event), event)


def _tutor_after(record: SessionRecord, before: SessionState, after: SessionState, event: Any) -> SessionState:
    """Let the tutor see an M2 event (a card reply or a replay line) after the reducer applied it. A card reply is
    refused when the policy is not asking about that card now. Nothing changes if the tutor has not started."""
    if before.tutor is None or before.thinking_map is None or after.thinking_map is None:
        return after
    node_id = getattr(event.payload, "node_id", None)
    if node_id is not None and not tutor.card_event_allowed(before.tutor, before.thinking_map, before.phase, node_id):
        raise graph.GraphError("the policy is not asking about that card now")
    step = tutor.after_map_event(before.tutor, before.thinking_map, after.thinking_map, event, _model_access(record))
    return after if step is None else _with_step(after, step)


def _tutor_view(state: SessionState, body: dict[str, Any]) -> dict[str, Any]:
    """Add the open tutoring move (approved facts and wording only) and close the questions on cards the policy is
    not asking about. A session the tutor has not started is returned exactly as before. UI redesign B: each card says
    whether the student confirmed it and its maths holds, and each typed replay line gets its status."""
    if state.tutor is None or state.thinking_map is None:
        return body
    hidden = tutor.hidden_card_asks(state.tutor, state.thinking_map, state.phase)
    holding = tutor.holding_cards(state.thinking_map)  # UI redesign B: confirmed cards whose maths holds
    typed = tutor.replay_line_statuses(state.thinking_map)  # UI redesign B: every typed line holds or does not
    for node in (body.get("graph") or {}).get("nodes", []):
        if node["id"] in hidden:
            node["ask"] = None
        node["holds"] = node["id"] in holding
        if node["id"] in typed:
            node["status"] = typed[node["id"]].value
    move = tutor.move_view(state.tutor, state.thinking_map.language)
    if move is not None:
        body["move"] = move
    body.update(tutor.view_fields(state.tutor, state.thinking_map))  # M6 part 3 (D46): verdict, turning point, answer line
    return body


def card(record: SessionRecord) -> Outcome:
    """The card (GET .../card): the outcome and summary once tutoring has ended; 409 before that."""
    with record.lock:
        _ensure_open(record)
        state = record.state
        if state.tutor is None or state.thinking_map is None or not tutor.card_available(state.phase):
            return Outcome(409, {"detail": "No card yet."})
        return Outcome(200, _screened(record, tutor.card_view(state.tutor, state.thinking_map)))  # M7: leak guard


def confirm_oracle(record: SessionRecord, question: str, lines: Sequence[StudentLine]) -> Outcome:
    """Oracle mode (tests and eval): confirm already-labelled lines, with crossed-out and margin work and explicit
    dependencies, exactly as an eval label gives them; then the same verifier, map and tutor as confirm(). No route
    calls this; it stands in for the photo reading so a behaviour script can start from a case's confirmed page."""
    with record.lock:
        _ensure_open(record)
        if record.state.phase is not Phase.UPLOAD:
            return Outcome(409, _view(record))
        attempt = verify_attempt(question, lines)
        thinking_map = graph.build_map(question, lines, attempt, record.language)
        record.state = SessionState(version=record.state.version + 1, phase=Phase.MAP, thinking_map=thinking_map)
        record.state = _start_tutor(record, record.state)
        return Outcome(200, _view(record))


# Source correction from the map (M4 follow-up): "That isn't what I wrote" after the map is built (spec 10: "source
# correction from active map returns to verify"). The notebook keeps an append-only record of the change.


def _source_corrected(record: SessionRecord, state: SessionState, event: SourceCorrectedEvent) -> SessionState:
    """Correct the written text of a card's line: update the evidence, re-verify and rebuild the map, keep the work
    that is still valid (confirmed cards whose lines and step did not change), and let the tutor choose again. No
    Grip: correcting a transcription is not a skill judgement. GraphError if it cannot be applied now."""
    old_map, tutor_state = state.thinking_map, state.tutor
    if old_map is None or tutor_state is None:
        raise graph.GraphError("the working has not been confirmed yet")
    tutor.check_source_correction(tutor_state, old_map, event)
    node = next((item for item in old_map.nodes if item.id == event.payload.node_id), None)
    if node is None:
        raise graph.GraphError("no such card on the map")
    # The card's written line: its main line, not a margin note beside it (as graph.mark_unreadable reads a card).
    line_id = next((line.id for line in node.lines if line.mark is not LineMark.MARGIN), node.lines[0].id)
    before = next(line for line in old_map.lines if line.id == line_id)
    text = event.payload.text
    if text == before.text and line_id not in old_map.unreadable:
        raise graph.GraphError("nothing was changed")
    lines = tuple(replace(line, text=text) if line.id == line_id else line for line in old_map.lines)
    unreadable = old_map.unreadable - {line_id}  # the student has now said what the line says
    checked = tuple(replace(line, text="") if line.id in unreadable else line for line in lines)
    attempt = verify_attempt(old_map.question, checked)
    built = graph.mark_unreadable(graph.build_map(old_map.question, lines, attempt, old_map.language), unreadable)
    new_map = _keep_valid_work(old_map, built, line_id)
    change = reader.EvidenceEvent(reader.EvidenceEventType.TRANSCRIPTION_CORRECTED, line_id, None, before.text, text)
    evidence = state.evidence
    if evidence is not None and evidence.confirmation is not None:
        confirmation = evidence.confirmation
        change = replace(change, source=confirmation.sources.get(line_id))
        confirmation = replace(confirmation, notebook=lines, checked=checked, unreadable=unreadable, events=confirmation.events + (change,))
        evidence = replace(evidence, confirmation=confirmation)
    step = tutor.after_source_correction(
        tutor_state, old_map, new_map, line_id, event.event_id, _model_access(record), _maths_repairs(state)
    )
    corrected = replace(state, evidence=evidence, source_corrections=state.source_corrections + (change,))
    return replace(_with_step(corrected, step), version=state.version + 1)


def _keep_valid_work(old: graph.ThinkingMap, new: graph.ThinkingMap, line_id: str) -> graph.ThinkingMap:
    """The rebuilt map with the student's earlier answers kept where they still apply: a card keeps its
    interpretation (and any confirmation) when its lines and its step are unchanged and it does not hold the corrected
    line; otherwise it asks again with fresh wording, one revision on, its history kept (spec 4.5: reopen what is
    affected, preserve unrelated ones). The graph revision moves on, so every card question is new."""
    old_nodes = {node.id: node for node in old.nodes}
    intents: dict[str, graph.IntentState] = {}
    for node in new.nodes:
        fresh = new.intents.get(node.id)
        if fresh is None:
            continue
        earlier, was = old.intents.get(node.id), old_nodes.get(node.id)
        unchanged = was is not None and was.lines == node.lines and was.title == node.title
        if earlier is not None and unchanged and all(line.id != line_id for line in node.lines):
            intents[node.id] = earlier
        elif earlier is not None:
            revision = earlier.revision + 1
            ask = graph.CardQuestion(f"{node.id}-intent-{revision}", MoveType.CONFIRM_INTENT, graph.ALL_REPLIES)
            version = graph.IntentVersion(revision, fresh.text, IntentStatus.PENDING, None, "SOURCE_CORRECTED")
            intents[node.id] = graph.IntentState(fresh.text, IntentStatus.PENDING, None, revision, 0, ask, earlier.history + (version,))
        else:
            intents[node.id] = fresh
    return replace(new, intents=MappingProxyType(intents), revision=old.revision + 1)


# The evaluator inspector (spec 4.9), served only when config.yaml turns it on.


def _log_call(record: SessionRecord, purpose: str, model: str, before: int, started: float) -> None:
    """Log a reading or wording call the session made (the tutor logs its own), if a request was sent."""
    if record.models is None:
        return
    requests = record.models.provider.calls_made - before
    if requests > 0:
        record.model_log.append(tutor.ModelCall(purpose, model, requests, round((time.monotonic() - started) * 1000)))


def inspector(record: SessionRecord) -> Outcome:
    """GET .../inspector: sanitized decision records read from the session's actual state (no answer keys, reference
    answers, secrets or model reasoning). The route checks the config flag before calling this."""
    with record.lock:
        _ensure_open(record)
        state = record.state
        settings = get_settings()
        tutored = tutor.inspector_records(state.tutor) if state.tutor is not None else {}
        models = record.models
        calls = [InspectorModelCall(purpose=c.purpose, model=c.model, requests=c.requests, latency_ms=c.latency_ms) for c in record.model_log]
        view = InspectorView(
            label="How the AI decided",
            phase=state.phase,
            route=tutored.get("route"),
            active_break=tutored.get("active_break"),
            closed_breaks=tutored.get("closed_breaks", []),
            hypotheses=tutored.get("hypotheses", []),
            grip=tutored.get("grip"),
            next_move=tutored.get("next_move"),
            twins=tutored.get("twins", []),
            unavailable=tutored.get("unavailable", []),
            guards=list(record.guard_log),  # M7: guard outcomes, kinds and places only
            models=InspectorModels(
                text_model=models.text_model if models is not None else settings.models.text,
                vision_model=models.vision_model if models is not None else settings.models.vision,
                access=models is not None,
                requests_made=models.provider.calls_made if models is not None else 0,
                request_budget=models.max_requests if models is not None else settings.max_model_calls_per_session,
                calls=calls + tutored.get("calls", []),
            ),
            source_corrections=[
                InspectorSourceCorrection(type=change.type.value, target=change.target, before=change.before, after=change.after)
                for change in state.source_corrections
            ],
        )
        return Outcome(200, _redacted(record, view.model_dump(mode="json")))  # M7: no answer statement


# Safety guards (M7; spec 11.2, 13.4 and 14). Everything above calls in through one-line hooks; guards.py holds the
# checks. The events route takes RouteEvent: every event it took before, plus the support reply.

RouteEvent = Annotated[Union[tutor.ACCEPTED_EVENT_TYPES + (guards.SupportReplyEvent,)], Field(discriminator="type")]  # noqa: UP007
MAX_RATE_KEYS = 10_000  # client keys kept by the rate counter before idle ones are dropped


class RateCounter:
    """Requests per key (a bucket and a client address) in a sliding one-minute window, in memory (spec 13.4)."""

    WINDOW_SECONDS = 60.0

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        """Start empty. The clock is the store's, so tests can move time forward."""
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int) -> float | None:
        """Count one request; None while within the limit, else the seconds until the oldest request leaves the
        window. A refused request is not counted, so a client that waits gets through."""
        now = self._clock()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] >= self.WINDOW_SECONDS:
                hits.popleft()
            if len(hits) >= limit:
                return self.WINDOW_SECONDS - (now - hits[0])
            hits.append(now)
            if len(self._hits) > MAX_RATE_KEYS:
                self._hits = {name: times for name, times in self._hits.items() if times and now - times[-1] < self.WINDOW_SECONDS}
            return None


def apply_guarded_event(record: SessionRecord, event: Any) -> Outcome:
    """The events route: the support reply, the distress check and the injection record come first, then
    apply_event_with_models exactly as before. A repeated event id gets its earlier reply and a stale one 409 here too."""
    with record.lock:
        _ensure_open(record)
        remembered = record.replies.get(event.event_id)
        if remembered is not None:
            return Outcome(200, remembered)
        if event.expected_version != record.state.version:
            return Outcome(409, _view(record))
        if isinstance(event, guards.SupportReplyEvent):
            return _support_reply(record, event)
        blocked = _guard_input(record, guards.event_texts(event), f"event {event.type}")
        if blocked is not None:
            if blocked.status_code == 200:
                _remember(record, event.event_id, blocked.body)
            return blocked
    return apply_event_with_models(record, event)


def _remember(record: SessionRecord, event_id: str, body: dict[str, Any]) -> None:
    """Keep a reply for a retried event id, as apply_event does."""
    record.replies[event_id] = body
    while len(record.replies) > REMEMBERED_REPLIES:
        record.replies.popitem(last=False)


def _guard_input(record: SessionRecord, texts: Sequence[str], where: str) -> Outcome | None:
    """Before an input is processed (the caller holds the lock): 409 while the supportive response is open; the
    supportive response (200) when the input has new distress words, in which case the input is not processed and
    nothing is sent to a model; None to go on (injection-like text is recorded and processed as ordinary data)."""
    if record.state.support is not None:
        return Outcome(409, _view(record))
    if _support_needed(record, texts, where):
        return Outcome(200, _view(record))
    return None


def _support_needed(record: SessionRecord, texts: Sequence[str], where: str) -> bool:
    """Open the supportive response for distress words the student has not yet been supported on (spec 14: interrupt
    teaching), or record injection-like text. True when teaching is now interrupted. The caller holds the lock."""
    state = record.state
    new = guards.distress_digests(texts) - state.support_acknowledged
    if new:
        version = state.version + 1
        record.state = replace(state, version=version, support=guards.Support(f"support-{version}", new))
        _note(record, [guards.guard_record(guards.GuardKind.DISTRESS, f"{where}, version {version}")])
        return True
    if any(guards.looks_like_injection(text) for text in texts):
        _note(record, [guards.guard_record(guards.GuardKind.INJECTION, where)])
    return False


def _support_reply(record: SessionRecord, event: guards.SupportReplyEvent) -> Outcome:
    """The student's choice after the supportive response (the caller holds the lock). "resume": teaching comes back
    exactly where it was, no work lost; "stop": the tutor's own stop, a summary card and never a failure. Either way the
    texts that raised it are remembered, so sending the same input again goes on to the maths."""
    state = record.state
    support = state.support
    if support is None or event.move_id != support.move_id:
        return Outcome(409, _view(record))
    settled = replace(state, version=state.version + 1, support=None, support_acknowledged=state.support_acknowledged | support.digests)
    stopping = event.payload.option == "stop"
    if stopping:
        settled = _stop_tutoring(record, settled, event.event_id)
    kind = guards.GuardKind.SUPPORT_STOPPED if stopping else guards.GuardKind.SUPPORT_RESUMED
    _note(record, [guards.guard_record(kind, support.move_id)])
    return _commit(record, event.event_id, settled)


def _stop_tutoring(record: SessionRecord, state: SessionState, event_id: str) -> SessionState:
    """The tutor's stop on its open move, as if the student had pressed Stop; unchanged before tutoring starts or
    after it has ended."""
    tutor_state, thinking_map = state.tutor, state.thinking_map
    if tutor_state is None or thinking_map is None or tutor_state.pending is None or tutor.card_available(state.phase):
        return state
    stop = tutor.StopRequestedEvent(event_id=event_id, expected_version=state.version, move_id=tutor_state.pending.id, type="STOP_REQUESTED")
    try:
        step = tutor.apply_tutor_event(tutor_state, thinking_map, stop, _model_access(record))
    except graph.GraphError:
        return state
    return _with_step(state, step)


def _note(record: SessionRecord, entries: Sequence[str]) -> None:
    """Add guard records for the inspector, each once, up to the cap."""
    for entry in entries:
        if entry not in record.guard_log and len(record.guard_log) < guards.MAX_GUARD_LOG:
            record.guard_log.append(entry)


def _answer_key(record: SessionRecord, question: str) -> guards.AnswerKey | None:
    """The private answer key for the session's question: solved once, kept with the session and purged with it."""
    cached = record.answer_key
    if cached is None or cached[0] != question:
        cached = (question, guards.answer_key(question))
        record.answer_key = cached
    return cached[1]


def _student_texts(state: SessionState) -> list[str]:
    """The student's own text in a state: the confirmed question, every written, typed, replayed and corrected line,
    their words after "Not quite" and their explanation. It is shown back unchanged and is where allowed values come
    from. Model rewordings are not the student's text, even once confirmed."""
    texts: list[str] = []
    thinking_map = state.thinking_map
    if thinking_map is not None:
        texts += [thinking_map.question, *(line.text for line in thinking_map.lines)]
        if thinking_map.replay is not None:
            texts += [line.text for line in thinking_map.replay.lines]
        for intent in thinking_map.intents.values():
            for version in intent.history:
                if version.student_words:
                    texts.append(version.student_words)
                elif version.event == "INTENT_CORRECTED" and version.proposal:
                    texts.append(version.proposal)  # "Not quite" without a model rewording: the student's words echoed
    tutor_state = state.tutor
    if tutor_state is not None:
        texts += list(tutor_state.solved_lines)
        texts += [line.text for replay in tutor_state.replay_attempts for line in replay.lines]
        if tutor_state.explanation:
            texts.append(tutor_state.explanation)
    texts += [change.after for change in state.source_corrections if change.after]
    return texts


def _guard_context(record: SessionRecord, state: SessionState) -> guards.Context | None:
    """The answer-leak guard's context for a state; None before there is a question, or when the reference cannot
    solve it (there is then no answer key to protect)."""
    if state.thinking_map is None:
        return None
    key = _answer_key(record, state.thinking_map.question)
    if key is None:
        return None
    tutor_state = state.tutor
    move = tutor_state.pending if tutor_state is not None else None
    facts = tuple(move.facts.values()) if move is not None else ()
    revealed = tutor_state is not None and tutor_state.revealed
    return guards.context_for(key, _student_texts(state), facts, revealed, record.language)


def _guarded_view(record: SessionRecord, body: dict[str, Any]) -> dict[str, Any]:
    """The last step before a view leaves: while the supportive response is open, teaching is hidden (no move, no
    card questions, no replay, no verdict, turning point or answer line) and the response is added; then every string
    passes the answer-leak guard."""
    support = record.state.support
    if support is not None:
        body.pop("move", None)
        for key in ("verdict", "turning_point", "last_safe", "feedback", "wrong_line", "unfinished_line"):  # M6 part 4 (D46), UI redesign B
            body.pop(key, None)
        body["pending_move"] = None
        for node in (body.get("graph") or {}).get("nodes", []):
            node["ask"] = None
        body["support"] = guards.support_view(support, record.language)
    return _screened(record, body)


def _screened(record: SessionRecord, body: dict[str, Any]) -> dict[str, Any]:
    """A student-facing body through the answer-leak guard, with its findings recorded for the inspector."""
    context = _guard_context(record, record.state)
    if context is None:
        return body
    screened, found = guards.screen_payload(body, context)
    _note(record, found)
    return screened  # type: ignore[no-any-return]


def _redacted(record: SessionRecord, body: dict[str, Any]) -> dict[str, Any]:
    """The inspector's body with any answer statement withheld (spec 11.2: production inspector output redacts the
    answer keys). Nothing is recorded: the inspector is not shown to the student."""
    context = _guard_context(record, record.state)
    if context is None:
        return body
    return guards.screen_payload(body, context, replacement="[withheld]")[0]  # type: ignore[no-any-return]


def _screen_wording(record: SessionRecord, state: SessionState, templated: graph.ThinkingMap, worded: graph.ThinkingMap) -> graph.ThinkingMap:
    """Model-written card wording through the answer-leak guard: a card whose wording names an answer value the
    student has not written keeps its template (spec 11.2: discard generated text, use the approved fallback)."""
    if worded is templated:
        return worded
    context = _guard_context(record, replace(state, thinking_map=worded))
    if context is None:
        return worded
    intents = dict(worded.intents)
    for node_id, intent in worded.intents.items():
        original = templated.intents.get(node_id)
        if original is None or intent.text == original.text or guards.model_text_ok(intent.text, context):
            continue
        intents[node_id] = original
        _note(record, [guards.guard_record(guards.GuardKind.MODEL_TEXT_DISCARDED, f"card {node_id} wording")])
    return replace(worded, intents=MappingProxyType(intents))


def _screen_rewording(record: SessionRecord, state: SessionState, proposal: str | None, words: str) -> str | None:
    """A model rewording of the student's "Not quite" words through the answer-leak guard; None (the caller then
    echoes the student's own words) if it names an answer value they did not write."""
    if proposal is None:
        return None
    context = _guard_context(record, state)
    if context is None or guards.model_text_ok(proposal, context, extra_evidence=(words,)):
        return proposal
    _note(record, [guards.guard_record(guards.GuardKind.MODEL_TEXT_DISCARDED, "rewording")])
    return None
