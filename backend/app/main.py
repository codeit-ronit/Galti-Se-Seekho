"""FastAPI application and its API routes (IMPLEMENTATION.md 13.4).

Pipeline part: API. Talks to config.py (settings), session.py (the session store, confirmation and events) and
schemas.py (request and response bodies).
Every session route needs the session's token as "Authorization: Bearer <token>". A missing token is 401; an unknown
session and a wrong token are both 404, so a caller cannot tell them apart. A stale or refused event is 409 with the
current view. Error bodies never echo the request, which can hold student writing. Replies carry only the student
view (schemas.StudentView). The health route reports readiness and whether a Groq key is configured, never the key.
Photo sessions (M5) also talk to reader.py and graph.py, and to the models through llm.py: POST .../upload takes one
or two photos as multipart data, kept in memory only (never spooled to disk), checks them and reads them; POST
.../confirm then takes either typed work or the confirmed transcription. A refused photo gets a problem code only.
Tutoring (M4) talks to tutor.py: POST .../events also takes the tutoring events (tutor.AnyEvent), and
GET .../card returns the Thinking Diff card data once the session has reached the card or an honest stop.
M4 follow-up: POST .../events also takes SOURCE_CORRECTED; typed confirm gets model access too (D33's change); and
GET .../inspector serves sanitized decision records when config.yaml turns it on (off by default).
Next-day practice talks to twins.py: POST /api/practice/check is stateless (no session, no token) and stores nothing;
it checks a practice question's lines with the reference and the verifier and replies with the result only.
M7 (API hardening, spec 13.4 and 14): CORS allows only the app's own origin; every request body except a photo upload
is capped (413); each client address has per-minute limits on every session route plus lower ones for creating
sessions, uploading and the practice check (429 with Retry-After); an unexpected error is a fixed 500 that never
repeats the request or the exception; the session TTL comes from config.yaml. The events route also takes the support
reply (guards.py), and session.apply_guarded_event runs the distress and injection checks before any event.
M8 (packaging): when the built UI exists (frontend/dist, as in the Docker image), this process also serves it on the
same port: index.html at "/" and its files at "/assets", added after every API route, so /api/* is unchanged.
Deployment (Render): the rate limits count the last X-Forwarded-For entry, the address the host's proxy appends, so a
client cannot pick its own limit by sending the header; without the header they count the connection's address.
"""

from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app import session
from app.config import Settings, get_settings
from app.schemas import ConfirmRequest, CreateSessionRequest, HealthResponse, SessionCreated, SessionEvent, StudentView
from collections.abc import AsyncGenerator, AsyncIterator, Callable

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app import graph, reader
from app.llm import GroqProvider, ModelSession
from app.schemas import ConfirmEvidenceRequest, InspectorView, UploadReply
from app import tutor
from app import twins
import math
from typing import Any
from fastapi.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from pathlib import Path
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from app.config import REPO_ROOT

app = FastAPI(title="Galti Se Seekho API", version="0.1.0")
_SETTINGS = get_settings()  # M7: the middleware and the store are built once, at start-up
_STORE = session.SessionStore(ttl_seconds=_SETTINGS.session_ttl_minutes * 60)
_VIEW_REPLIES: dict[int | str, dict[str, object]] = {409: {"model": StudentView, "description": "The current view"}}


def get_store() -> session.SessionStore:
    """The process's session store. Tests replace this dependency with a fresh store."""
    return _STORE


def bearer_token(authorization: Annotated[str | None, Header()] = None) -> str:
    """The session token from "Authorization: Bearer <token>"; 401 if it is missing."""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(status_code=401, detail="Missing session token.", headers={"WWW-Authenticate": "Bearer"})
    return token.strip()


Store = Annotated[session.SessionStore, Depends(get_store)]
Token = Annotated[str, Depends(bearer_token)]

# Model access (M5; typed sessions too since D33's change): defined here because confirm uses it.
ModelFactory = Callable[[], ModelSession | None]


def get_model_factory(settings: Annotated[Settings, Depends(get_settings)]) -> ModelFactory:
    """Makes one session's model access: a provider of its own, so the session's call budget (D3) is its own; None
    without a Groq key, so reading falls back to typing. Tests replace this dependency with fakes."""

    def make() -> ModelSession | None:
        """A fresh provider and the configured model IDs for one session, or None when no key is configured."""
        if settings.groq_api_key is None or not settings.groq_key_configured:
            return None
        provider = GroqProvider(settings.groq_api_key.get_secret_value(), settings.request_timeout_seconds)
        return ModelSession(provider, settings.models.vision, settings.models.text, settings.max_model_calls_per_session)

    return make


Models = Annotated[ModelFactory, Depends(get_model_factory)]


def _open(store: session.SessionStore, session_id: str, token: str) -> session.SessionRecord:
    """The session for this id and token, or 404 (the same reply for an unknown id and a wrong token)."""
    try:
        return store.open(session_id, token)
    except session.SessionNotFound:
        raise _not_found() from None


def _not_found() -> HTTPException:
    """The one reply for an unknown, expired or deleted session, or a wrong token."""
    return HTTPException(status_code=404, detail="Session not found.")


# API hardening (M7). Middleware is set up once at start-up from config.yaml.


class _BodyLimit:
    """Refuses a request body over the configured size with 413 before any route reads it (spec 13.4: payload size
    limits), whether or not Content-Length was sent. Photo uploads keep their own streaming cap (two photos)."""

    def __init__(self, app: ASGIApp, limit: int) -> None:
        """Wrap the app with the byte limit."""
        self.app = app
        self.limit = limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Read the body up to the limit, then hand the same messages to the app (or answer 413)."""
        if scope["type"] != "http" or scope["path"].endswith("/upload"):
            await self.app(scope, receive, send)
            return
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > self.limit:
            await _too_large(scope, receive, send)
            return
        messages: list[Message] = []
        size = 0
        while True:
            message = await receive()
            messages.append(message)
            if message["type"] != "http.request":
                break
            size += len(message.get("body", b""))
            if size > self.limit:
                await _too_large(scope, receive, send)
                return
            if not message.get("more_body", False):
                break

        async def replay() -> Message:
            """The body messages already read, then the real channel (for disconnects)."""
            return messages.pop(0) if messages else await receive()

        await self.app(scope, replay, send)


async def _too_large(scope: Scope, receive: Receive, send: Send) -> None:
    """413 with a fixed message: nothing from the body is repeated."""
    await JSONResponse(status_code=413, content={"detail": "Request too large."})(scope, receive, send)


app.add_middleware(_BodyLimit, limit=_SETTINGS.max_json_body_bytes)
# Added last, so it is the outermost layer: preflight requests and every reply (a 413 too) get the CORS headers.
app.add_middleware(
    CORSMiddleware,
    allow_origins=_SETTINGS.allowed_origins,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
    allow_credentials=False,
)


def client_address(request: Request) -> str:
    """The client address the rate limits count: the last X-Forwarded-For entry when the header is present, else the
    connection's address."""
    # A proxy appends the address it saw to the end of the header, so only the last entry is the proxy's own; anything
    # before it came from the client and could be chosen freely. Several header lines read as one list, in order.
    forwarded = ",".join(request.headers.getlist("x-forwarded-for"))
    entries = [entry.strip() for entry in forwarded.split(",") if entry.strip()]
    if entries:
        return entries[-1]
    return request.client.host if request.client is not None else "unknown"


def _limited(*buckets: str) -> Any:
    """A route dependency for the rate limits (spec 13.4): every limited route counts towards "api", and the costlier
    routes towards their own bucket too. Over a limit: 429 with Retry-After. The counters live with the session store."""

    def check(request: Request, store: Store, settings: Annotated[Settings, Depends(get_settings)]) -> None:
        """Count this request for the client address in each bucket."""
        client = client_address(request)
        for bucket in ("api", *buckets):
            wait = store.rate.hit(f"{bucket}:{client}", getattr(settings.rate_limits, bucket))
            if wait is not None:
                raise HTTPException(
                    status_code=429, detail="Too many requests. Try again in a minute.", headers={"Retry-After": str(max(1, math.ceil(wait)))}
                )

    return Depends(check)


@app.exception_handler(Exception)
async def server_error(request: Request, error: Exception) -> JSONResponse:
    """500 with a fixed message. An exception's text could hold student writing, so it is never sent back."""
    return JSONResponse(status_code=500, content={"detail": "Something went wrong."})


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
    """422 without the default details, which repeat the request body, and bodies can hold student writing."""
    return JSONResponse(status_code=422, content={"detail": "Invalid request."})


@app.get("/api/health", response_model=HealthResponse)
def health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    """Report that the service is up and whether a Groq key is configured."""
    return HealthResponse(status="ok", groq_key_configured=settings.groq_key_configured)


@app.post("/api/sessions", status_code=201, response_model=SessionCreated, dependencies=[_limited("create_session")])
def create_session(body: CreateSessionRequest, store: Store) -> SessionCreated:
    """Start a session in the chosen language. The reply's token is needed on every later call."""
    record, token = store.create(body.lang)
    return SessionCreated(session_id=record.session_id, token=token, version=record.state.version)


@app.post("/api/sessions/{session_id}/confirm", response_model=StudentView, responses=_VIEW_REPLIES, dependencies=[_limited()])
def confirm(session_id: str, body: ConfirmRequest | ConfirmEvidenceRequest, token: Token, store: Store, make_models: Models) -> JSONResponse:
    """Confirm the typed question and working, or (M5) the transcription of the photos; the reply is the Thinking Map.
    409 with the view if there is nothing to confirm; 422 if a transcription does not fit what was read. A typed
    session gets the same model access as a photo session when a key is configured (D33)."""
    try:
        record = _open(store, session_id, token)
        if isinstance(body, ConfirmEvidenceRequest):
            outcome = session.confirm_evidence(record, body)
        else:
            outcome = session.confirm(record, body.question, body.lines, make_models)
    except session.SessionNotFound:
        raise _not_found() from None
    except (reader.EvidenceError, graph.GraphError):
        return JSONResponse(status_code=422, content={"detail": "Invalid request."})
    return JSONResponse(status_code=outcome.status_code, content=outcome.body)


@app.post("/api/sessions/{session_id}/events", response_model=StudentView, responses=_VIEW_REPLIES, dependencies=[_limited()])
def post_event(session_id: str, event: session.RouteEvent, token: Token, store: Store) -> JSONResponse:
    """Apply one student event and reply with the updated view (409 with the current view if stale or refused).
    M4: the body is any M2 event (SessionEvent, unchanged) or a tutoring event (tutor.TutorEvent).
    M7: or the support reply; the distress and injection checks run first (session.apply_guarded_event)."""
    try:
        outcome = session.apply_guarded_event(_open(store, session_id, token), event)  # then apply_event_with_models
    except session.SessionNotFound:
        raise _not_found() from None
    return JSONResponse(status_code=outcome.status_code, content=outcome.body)


@app.get("/api/sessions/{session_id}", response_model=StudentView, dependencies=[_limited()])
def get_session(session_id: str, token: Token, store: Store) -> JSONResponse:
    """The current view, for reconnecting within the session's lifetime."""
    try:
        view = session.current_view(_open(store, session_id, token))
    except session.SessionNotFound:
        raise _not_found() from None
    return JSONResponse(content=view)


@app.get("/api/sessions/{session_id}/card", response_model=tutor.CardView, responses={409: {"description": "No card yet"}}, dependencies=[_limited()])
def get_card(session_id: str, token: Token, store: Store) -> JSONResponse:
    """M4: the card (outcome, summary, Thinking Diff data, next-day practice question), once tutoring has ended."""
    try:
        outcome = session.card(_open(store, session_id, token))
    except session.SessionNotFound:
        raise _not_found() from None
    return JSONResponse(status_code=outcome.status_code, content=outcome.body)


@app.get("/api/sessions/{session_id}/inspector", response_model=InspectorView, responses={404: {"description": "Off, or no such session"}}, dependencies=[_limited()])
def get_inspector(session_id: str, token: Token, store: Store, settings: Annotated[Settings, Depends(get_settings)]) -> JSONResponse:
    """The evaluator inspector, "How the AI decided" (spec 4.9): sanitized decision records from the session's actual
    state. Off by default (config.yaml inspector_enabled); when off the route answers 404 as if it did not exist."""
    if not settings.inspector_enabled:
        raise HTTPException(status_code=404, detail="Not Found")
    try:
        outcome = session.inspector(_open(store, session_id, token))
    except session.SessionNotFound:
        raise _not_found() from None
    return JSONResponse(status_code=outcome.status_code, content=outcome.body)


@app.delete("/api/sessions/{session_id}", status_code=204, dependencies=[_limited()])
def delete_session(session_id: str, token: Token, store: Store) -> Response:
    """End the session and purge everything held for it."""
    try:
        store.delete(session_id, token)
    except session.SessionNotFound:
        raise _not_found() from None
    return Response(status_code=204)


# Photo upload and reading (M5).

_PHOTO_FIELD = "photos"
_MAX_UPLOAD_BYTES = reader.MAX_PHOTOS * reader.MAX_PHOTO_BYTES + 64 * 1024  # two photos plus the form's own overhead
_PHOTO_STATUS = {
    reader.PhotoProblem.TOO_LARGE: 413,
    reader.PhotoProblem.NOT_SUPPORTED: 415,
    reader.PhotoProblem.MISMATCH: 415,
}  # every other problem is 422



class _InMemoryMultiPartParser(MultiPartParser):
    """Starlette's multipart parser, except that a file part never rolls over to a temporary file on disk, so photos
    stay in memory only (spec 14). The body is capped before parsing, so no part can outgrow this."""

    spool_max_size = _MAX_UPLOAD_BYTES


async def _capped(stream: AsyncIterator[bytes], limit: int) -> AsyncGenerator[bytes, None]:
    """The request body, stopped with TOO_LARGE as soon as it passes the limit (whatever Content-Length said)."""
    received = 0
    async for chunk in stream:
        received += len(chunk)
        if received > limit:
            raise reader.PhotoError(reader.PhotoProblem.TOO_LARGE)
        yield chunk


async def _received_photos(request: Request) -> list[tuple[bytes, str | None]]:
    """The photo files from a multipart body (field "photos", one or two files), each with its declared MIME type."""
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        raise reader.PhotoError(reader.PhotoProblem.NO_PHOTOS)
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > _MAX_UPLOAD_BYTES:
        raise reader.PhotoError(reader.PhotoProblem.TOO_LARGE)
    parser = _InMemoryMultiPartParser(
        request.headers, _capped(request.stream(), _MAX_UPLOAD_BYTES), max_files=reader.MAX_PHOTOS, max_fields=0
    )
    try:
        form = await parser.parse()
    except MultiPartException as error:
        message = str(error)
        if message.startswith("Too many files"):
            raise reader.PhotoError(reader.PhotoProblem.TOO_MANY) from None
        if message.startswith("Too many fields"):  # a text field where a photo should be
            raise reader.PhotoError(reader.PhotoProblem.NO_PHOTOS) from None
        raise reader.PhotoError(reader.PhotoProblem.CORRUPT) from None
    try:
        items = form.multi_items()
        if any(key != _PHOTO_FIELD or not isinstance(value, UploadFile) for key, value in items):
            raise reader.PhotoError(reader.PhotoProblem.NO_PHOTOS)
        return [(await value.read(), value.content_type) for _, value in items if isinstance(value, UploadFile)]
    finally:
        await form.close()


def _photo_problem(problem: reader.PhotoProblem) -> JSONResponse:
    """A refused photo: a status and a stable problem code that the screen words politely. Nothing from the file."""
    return JSONResponse(status_code=_PHOTO_STATUS.get(problem, 422), content={"detail": "Photo refused.", "problem": problem.value})


@app.post("/api/sessions/{session_id}/upload", response_model=UploadReply, responses=_VIEW_REPLIES, dependencies=[_limited("upload")])
async def upload(session_id: str, request: Request, token: Token, store: Store, make_models: Models) -> JSONResponse:
    """Check and prepare one or two photos, then read them. The reply is the transcription to confirm, a polite
    refusal (not maths), or a request to retake or type (the reading failed). A refused photo is never read."""
    record = _open(store, session_id, token)
    try:
        received = await _received_photos(request)
        photos = await run_in_threadpool(reader.prepare_photos, received)  # Pillow work, off the event loop
    except reader.PhotoError as error:
        return _photo_problem(error.problem)
    try:
        outcome = await run_in_threadpool(session.upload_photos, record, photos, make_models)
    except session.SessionNotFound:
        raise _not_found() from None
    return JSONResponse(status_code=outcome.status_code, content=outcome.body)


# Next-day practice check (M4 follow-up B): stateless.


@app.post("/api/practice/check", response_model=twins.PracticeCheckReply, dependencies=[_limited("practice_check")])
def practice_check(body: twins.PracticeCheckRequest) -> twins.PracticeCheckReply:
    """Check a next-day practice question's working with the reference and the verifier. No session, nothing stored."""
    return twins.practice_reply(body)


# Built UI (M8). Registered last, and only at "/" and "/assets" (all Vite's build writes), so no UI route can shadow
# or change an /api/* answer. Without a build nothing is added; `make dev` serves the live UI from Vite either way.

FRONTEND_DIST = REPO_ROOT / "frontend" / "dist"


def mount_frontend(target: FastAPI, folder: Path) -> bool:
    """Serve folder's index.html at "/" and its assets at "/assets" if the build exists; return whether it did."""
    index = folder / "index.html"
    if not index.is_file():
        return False

    async def ui_index() -> FileResponse:
        """The built UI's entry page."""
        return FileResponse(index)

    target.add_api_route("/", ui_index, methods=["GET"], include_in_schema=False, name="ui_index")
    # check_dir=False: a build without an assets folder still serves index.html; missing files are plain 404s.
    target.mount("/assets", StaticFiles(directory=folder / "assets", check_dir=False), name="ui_assets")
    return True


mount_frontend(app, FRONTEND_DIST)
