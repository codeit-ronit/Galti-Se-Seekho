"""Photo reading: checks and prepares uploaded photos, reads them with the vision model into a transcription for the
student to confirm, and turns the confirmed transcription into the notebook lines the verifier and the map use.

Pipeline part: perception (IMPLEMENTATION.md 4.3, 6.1-6.3, 6.5 and 13.5). Used by session.py (reading and
confirmation) and main.py (photo checks). Talks to: llm.py (the vision model, D1; JSON-object fallback, D13),
backend/app/prompts/reader.md (the reader's instructions), verify.py (StudentLine and LineStatus for the confirmed
notebook) and schemas.py (API bodies). Pillow decodes, orients, resizes and re-encodes photos and gives the tips (D25).

Rules kept here:
- Photos: one or two, JPEG or PNG only (D25), checked by magic bytes, declared MIME type, file size, dimensions and
  pixel count before decoding; EXIF orientation applied; resized for legibility; re-encoded from pixels alone, so no
  metadata survives. Blur and brightness give advice, never a refusal. Photos are held in memory only.
- The reader transcribes; it is never asked to solve or correct. Text in a photo is data, never an instruction: it is
  shown back to the student and, only once confirmed, parsed by the safe parser. Replies are validated strictly; one
  JSON retry (llm.py), then the student retakes the photo or types the work. One reader only (D4): uncertainty comes
  from the reader's own flags.
- The reader's extraction is kept unchanged. A transcription correction updates the evidence and earns nothing; a
  maths repair keeps the written line and adds a new revision; both are recorded as evidence events for M4 to score.
  "I can't read this" keeps the line, gives the verifier no text for it (so it abstains) and marks it unreadable.
"""

from __future__ import annotations

import io
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from PIL import Image, ImageFilter, ImageOps, ImageStat
from pydantic import BaseModel, ConfigDict, Field

from app.llm import ImageInput, LLMError, LLMUnavailable, ModelSession, is_bad_request, vision_json_object
from app.schemas import (
    MAX_LINE_TEXT,
    MAX_QUESTION_TEXT,
    AnnotationMark,
    ConfirmEvidenceRequest,
    PhotoTip,
    ReadLineView,
    ReadOutcome,
    ReadQuestionView,
    WrittenKind,
)
from app.verify import LineStatus, StudentLine

PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "reader.md"

# Photo checks (spec 6.1).
MAX_PHOTOS = 2
MAX_PHOTO_BYTES = 10 * 1024 * 1024  # "maximum 10 MB per photo"
MAX_PIXELS = 50_000_000  # the "pixel limit": checked from the header, before any decoding
MIN_SIDE = 200  # pixels; a smaller photo cannot hold readable handwriting
TARGET_LONG_EDGE = 2048  # "target long edge ~2048 px"
MIN_SHORT_EDGE = 1024  # "adjust if text too small": a long, narrow page keeps at least this short side ...
MAX_LONG_EDGE = 3072  # ... up to this long side
JPEG_QUALITY = 90

# Quality tips (advice only). Measured on a grey copy with this long edge; calibrated on a sharp, evenly lit page.
QUALITY_EDGE = 1024
DARK_MEAN = 70  # mean grey level below this: too dark
BRIGHT_MEAN = 245  # mean grey level above this, with ...
FLAT_STDDEV = 12  # ... almost no contrast: washed out
BLUR_VARIANCE = 12  # variance of the Laplacian below this: blurry (the demo page: 199 sharp, 24 at blur r=2, 8 at r=3)
SMALL_SIDE = 800  # short side of the photo as taken, below this: too small to read well

# The reader.
READER_MAX_TOKENS = 2048
MAX_READ_LINES = 40
MAX_READ_QUESTIONS = 5
MAX_UNCLEAR = 5
POSITION_TOLERANCE = 0.05  # a margin line this far above a working line still counts as beside it

_MAGIC = {"image/jpeg": b"\xff\xd8\xff", "image/png": b"\x89PNG\r\n\x1a\n"}
_PILLOW_FORMAT = {"image/jpeg": "JPEG", "image/png": "PNG"}
_STATUS = {
    WrittenKind.MAIN: LineStatus.ACTIVE,
    WrittenKind.CROSSED_OUT: LineStatus.CROSSED_OUT,
    WrittenKind.MARGIN: LineStatus.MARGIN,
    WrittenKind.ALTERNATE: LineStatus.MARGIN,  # another attempt is kept as evidence beside the working
}
_SIDE_KINDS = (WrittenKind.MARGIN, WrittenKind.ALTERNATE)
QUESTION = "Q"  # the verifier's name for the question as a line's input


# Photo checks and preparation.


class PhotoProblem(StrEnum):
    """Why a photo was refused. The values are stable codes; the screen words them politely."""

    NO_PHOTOS = "no_photos"
    TOO_MANY = "too_many"
    TOO_LARGE = "too_large"
    NOT_SUPPORTED = "not_supported"  # not a JPEG or PNG
    MISMATCH = "mismatch"  # the declared type and the file's bytes disagree
    CORRUPT = "corrupt"
    TOO_MANY_PIXELS = "too_many_pixels"
    TOO_SMALL = "too_small"


class PhotoError(ValueError):
    """A photo that cannot be used. The message is only the problem code, never anything from the file."""

    def __init__(self, problem: PhotoProblem) -> None:
        """Keep the problem code."""
        super().__init__(problem.value)
        self.problem = problem


@dataclass(frozen=True)
class PreparedPhoto:
    """A checked photo, upright, resized and re-encoded as JPEG from its pixels alone (no metadata)."""

    data: bytes
    width: int
    height: int
    tips: tuple[PhotoTip, ...]

    def as_input(self) -> ImageInput:
        """The photo as a vision-model input."""
        return ImageInput(self.data, "image/jpeg")


def prepare_photos(received: Sequence[tuple[bytes, str | None]]) -> tuple[PreparedPhoto, ...]:
    """Check and prepare one or two received photos (bytes and declared MIME type), in upload order."""
    if not received:
        raise PhotoError(PhotoProblem.NO_PHOTOS)
    if len(received) > MAX_PHOTOS:
        raise PhotoError(PhotoProblem.TOO_MANY)
    return tuple(prepare_photo(data, declared) for data, declared in received)


def prepare_photo(data: bytes, declared_type: str | None) -> PreparedPhoto:
    """Check one photo before decoding it, then decode, orient, resize and re-encode it (spec 6.1)."""
    if not data:
        raise PhotoError(PhotoProblem.CORRUPT)
    if len(data) > MAX_PHOTO_BYTES:
        raise PhotoError(PhotoProblem.TOO_LARGE)
    kind = next((mime for mime, magic in _MAGIC.items() if data.startswith(magic)), None)
    if kind is None:
        raise PhotoError(PhotoProblem.NOT_SUPPORTED)
    if (declared_type or "").split(";")[0].strip().lower() != kind:
        raise PhotoError(PhotoProblem.MISMATCH)
    try:
        with Image.open(io.BytesIO(data), formats=[_PILLOW_FORMAT[kind]]) as image:
            taken = image.size  # read from the header: nothing is decoded yet
            if taken[0] * taken[1] > MAX_PIXELS:
                raise PhotoError(PhotoProblem.TOO_MANY_PIXELS)
            if min(taken) < MIN_SIDE:
                raise PhotoError(PhotoProblem.TOO_SMALL)
            if kind == "image/jpeg":
                image.draft("RGB", _target_size(*taken))  # decode a large JPEG at a reduced scale: less memory
            image.load()
            upright = _to_rgb(ImageOps.exif_transpose(image))
    except PhotoError:
        raise
    except (OSError, SyntaxError, ValueError, EOFError, Image.DecompressionBombError):
        raise PhotoError(PhotoProblem.CORRUPT) from None
    size = _target_size(*upright.size)
    if size != upright.size:
        upright = upright.resize(size, Image.Resampling.LANCZOS)
    # A new image from the pixels alone: no EXIF (GPS, device), ICC profile or text chunks can survive.
    clean = Image.frombytes("RGB", upright.size, upright.tobytes())
    buffer = io.BytesIO()
    clean.save(buffer, format="JPEG", quality=JPEG_QUALITY)
    return PreparedPhoto(buffer.getvalue(), clean.width, clean.height, quality_tips(clean, taken))


def _target_size(width: int, height: int) -> tuple[int, int]:
    """The size to resize to: long edge about TARGET_LONG_EDGE, never enlarged, and for a long, narrow page a short
    side of at least MIN_SHORT_EDGE (up to MAX_LONG_EDGE), so its writing stays legible."""
    long_edge, short_edge = max(width, height), min(width, height)
    scale = min(1.0, TARGET_LONG_EDGE / long_edge)
    if short_edge * scale < MIN_SHORT_EDGE:
        scale = min(1.0, max(scale, MIN_SHORT_EDGE / short_edge), MAX_LONG_EDGE / long_edge)
    return max(1, round(width * scale)), max(1, round(height * scale))


def _to_rgb(image: Image.Image) -> Image.Image:
    """The image in RGB, with any transparency laid on white paper rather than black."""
    if image.mode in ("RGBA", "LA", "PA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        paper = Image.new("RGB", rgba.size, "white")
        paper.paste(rgba, mask=rgba.getchannel("A"))
        return paper
    return image.convert("RGB")


def quality_tips(image: Image.Image, taken: tuple[int, int]) -> tuple[PhotoTip, ...]:
    """Advice about a photo from Pillow-only heuristics (D25): darkness, glare, blur and size. Never a refusal."""
    grey = image.convert("L")
    grey.thumbnail((QUALITY_EDGE, QUALITY_EDGE))
    light = ImageStat.Stat(grey)
    tips: list[PhotoTip] = []
    if light.mean[0] < DARK_MEAN:
        tips.append(PhotoTip.DARK)
    elif light.mean[0] > BRIGHT_MEAN and light.stddev[0] < FLAT_STDDEV:
        tips.append(PhotoTip.BRIGHT)
    # The Laplacian responds to sharp edges such as pen strokes; a blurred photo has few, so its variance is low.
    laplacian = grey.filter(ImageFilter.Kernel((3, 3), (0, 1, 0, 1, -4, 1, 0, 1, 0), scale=1, offset=128))
    # Pillow copies the outermost pixels unfiltered, so they are left out: they would add the page's brightness.
    inner = laplacian.crop((1, 1, laplacian.width - 1, laplacian.height - 1))
    if ImageStat.Stat(inner).var[0] < BLUR_VARIANCE:
        tips.append(PhotoTip.BLURRY)
    if min(taken) < SMALL_SIDE:
        tips.append(PhotoTip.SMALL)
    return tuple(tips)


# What the vision model must return (strictly validated). Field descriptions are part of the schema it is given.


class _ReaderSchema(BaseModel):
    """Base for the reader's reply: unknown fields are rejected."""

    model_config = ConfigDict(extra="forbid")


Unclear = Annotated[list[Annotated[str, Field(min_length=1, max_length=20)]], Field(max_length=MAX_UNCLEAR)]


class ReaderQuestion(_ReaderSchema):
    """A question on the page, exactly as written or printed."""

    text: str = Field(min_length=1, max_length=MAX_QUESTION_TEXT)
    givens: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(max_length=8)
    asked_for: Annotated[str, Field(min_length=1, max_length=120)] | None
    image: int = Field(ge=0, le=MAX_PHOTOS - 1)
    unclear: Unclear
    critical: bool


class ReaderLine(_ReaderSchema):
    """One written line, exactly as written, with where it is and how sure the reader is."""

    text: str = Field(min_length=1, max_length=MAX_LINE_TEXT)
    latex: Annotated[str, Field(max_length=200)] | None
    kind: WrittenKind
    image: int = Field(ge=0, le=MAX_PHOTOS - 1)
    question: Annotated[int, Field(ge=0, le=MAX_READ_QUESTIONS - 1)] | None
    y: float = Field(ge=0, le=1)
    x: float = Field(ge=0, le=1)
    marks: list[AnnotationMark] = Field(max_length=4)
    unclear: Unclear
    critical: bool


class ReaderOutput(_ReaderSchema):
    """The reader's whole reply."""

    contains_maths: bool
    questions: list[ReaderQuestion] = Field(max_length=MAX_READ_QUESTIONS)
    lines: list[ReaderLine] = Field(max_length=MAX_READ_LINES)


# The stored reading: the reader's original extraction, kept unchanged for the whole session (spec 6.5).


@dataclass(frozen=True)
class ReadQuestion:
    """A question as read, with an id the confirmation refers to (Q1, Q2, ...)."""

    id: str
    text: str
    givens: tuple[str, ...]
    asked_for: str | None
    image: int
    unclear: tuple[str, ...]
    critical: bool


@dataclass(frozen=True)
class ReadLine:
    """A line as read, with an id the confirmation refers to (R1, R2, ...), in the reader's order."""

    id: str
    text: str
    latex: str | None
    kind: WrittenKind
    image: int
    question: str | None  # a question id, if the reader tied the line to one
    y: float  # approximate vertical centre in its photo, 0 (top) to 1 (bottom)
    x: float  # approximate left edge, 0 (left) to 1 (right)
    marks: tuple[AnnotationMark, ...]
    unclear: tuple[str, ...]
    critical: bool


@dataclass(frozen=True)
class Reading:
    """What the reader found. json_mode records whether the D13 fallback (JSON-object mode) was needed."""

    questions: tuple[ReadQuestion, ...]
    lines: tuple[ReadLine, ...]
    json_mode: str  # "json_schema" or "json_object"


@dataclass(frozen=True)
class ReadResult:
    """The outcome of one reading, with the reading when there is one."""

    outcome: ReadOutcome
    reading: Reading | None


@lru_cache(maxsize=1)
def load_prompt(path: Path = PROMPT_PATH) -> str:
    """The reader's instructions (prompts/reader.md), read once, without the file's header comment."""
    text = path.read_text(encoding="utf-8")
    if text.startswith("<!--"):
        text = text[text.index("-->") + len("-->") :]
    return text.strip()


def read_photos(models: ModelSession, photos: Sequence[PreparedPhoto]) -> ReadResult:
    """Read the photos with the vision model. A refused JSON schema falls back to JSON-object mode (D13); any other
    failure, after llm.py's one JSON retry, means the student retakes the photo or types the work (spec 13.5)."""
    count = len(photos)
    prompt = load_prompt() + f"\n\nThere {'is 1 photo' if count == 1 else f'are {count} photos'}."
    images = [photo.as_input() for photo in photos]
    json_mode = "json_schema"
    try:
        try:
            output = models.provider.vision_json(models.vision_model, prompt, images, ReaderOutput, max_tokens=READER_MAX_TOKENS)
        except LLMUnavailable as error:
            if not is_bad_request(error) or not models.allows():
                raise
            json_mode = "json_object"
            output = vision_json_object(
                models.provider, models.vision_model, prompt, images, ReaderOutput, max_tokens=READER_MAX_TOKENS
            )
    except LLMError:
        return ReadResult(ReadOutcome.NOT_READ, None)
    if not output.contains_maths:
        return ReadResult(ReadOutcome.NOT_MATHS, None)
    reading = _to_reading(output, count, json_mode)
    if not reading.lines and not reading.questions:
        return ReadResult(ReadOutcome.NOT_READ, None)
    return ReadResult(ReadOutcome.READ, reading)


def _to_reading(output: ReaderOutput, photo_count: int, json_mode: str) -> Reading:
    """The reply as a stored reading: ids given, text cleaned of control characters, indexes kept in range."""
    questions: list[ReadQuestion] = []
    question_ids: dict[int, str] = {}
    for index, question in enumerate(output.questions):
        text = clean_text(question.text)
        if not text:
            continue
        question_ids[index] = f"Q{len(questions) + 1}"
        questions.append(
            ReadQuestion(
                id=question_ids[index],
                text=text,
                givens=tuple(given for given in (clean_text(item) for item in question.givens) if given),
                asked_for=clean_text(question.asked_for) or None if question.asked_for is not None else None,
                image=_photo_index(question.image, photo_count),
                unclear=_unclear(question.unclear),
                critical=question.critical,
            )
        )
    lines: list[ReadLine] = []
    for line in output.lines:
        text = clean_text(line.text)
        if not text:
            continue  # an empty transcription is not evidence of anything
        lines.append(
            ReadLine(
                id=f"R{len(lines) + 1}",
                text=text,
                latex=clean_text(line.latex) or None if line.latex is not None else None,
                kind=line.kind,
                image=_photo_index(line.image, photo_count),
                question=question_ids.get(line.question) if line.question is not None else None,
                y=line.y,
                x=line.x,
                marks=tuple(dict.fromkeys(line.marks)),
                unclear=_unclear(line.unclear),
                critical=line.critical,
            )
        )
    return Reading(tuple(questions), tuple(lines), json_mode)


def clean_text(text: str) -> str:
    """Text without control or invisible formatting characters (which could disguise what is shown), and with runs of
    white space collapsed. Nothing else is changed: the transcription stays as written."""
    visible = "".join(" " if unicodedata.category(char) in ("Cc", "Cf", "Zl", "Zp") else char for char in text)
    return " ".join(visible.split())


def _unclear(items: Sequence[str]) -> tuple[str, ...]:
    """The reader's unclear symbols, cleaned and without repeats."""
    return tuple(dict.fromkeys(item for item in (clean_text(raw) for raw in items) if item))


def _photo_index(index: int, photo_count: int) -> int:
    """A photo index that exists (the reader may name a second photo when there is one)."""
    return index if index < photo_count else 0


def reading_view(reading: Reading) -> tuple[list[ReadQuestionView], list[ReadLineView]]:
    """The transcription as the confirm screen shows it. No givens, requested quantity or LaTeX, and no verdict."""
    questions = [
        ReadQuestionView(id=question.id, text=question.text, unclear=list(question.unclear), critical=question.critical)
        for question in reading.questions
    ]
    lines = [
        ReadLineView(
            id=line.id,
            text=line.text,
            kind=line.kind,
            photo=line.image,
            question=line.question,
            marks=list(line.marks),
            unclear=list(line.unclear),
            critical=line.critical,
        )
        for line in reading.lines
    ]
    return questions, lines


def reading_texts(reading: Reading) -> tuple[str, ...]:
    """Every piece of text the reader copied (questions, then lines), for the M7 safety checks: distress words on the
    page interrupt teaching, and instructions on the page are recorded as data (guards.py)."""
    return tuple(question.text for question in reading.questions) + tuple(line.text for line in reading.lines)


# Confirmation: from the student's confirmed transcription to the notebook (spec 4.3 and 6.5).


class EvidenceEventType(StrEnum):
    """What the student did to the transcription. Only a verified maths repair can ever earn credit (spec 9.3), and
    scoring is M4's job; here the events are only recorded."""

    TRANSCRIPTION_CORRECTED = "TRANSCRIPTION_CORRECTED"  # "That isn't what I wrote": evidence updated, no credit
    MATHS_REPAIR = "MATHS_REPAIR"  # "I just spotted a maths mistake": the line kept, a new revision added
    UNREADABLE = "UNREADABLE"  # "I can't read this": the line kept, its checks abstain


@dataclass(frozen=True)
class EvidenceEvent:
    """One recorded change to the evidence, with what was read and what the student confirmed or wrote."""

    type: EvidenceEventType
    target: str  # "question", a notebook line id, or the reading's id of a line the student removed
    source: str | None  # the reading's id (None for a line the student added or a question they typed)
    before: str | None  # as read, or the written line for a repair
    after: str | None  # as confirmed, the repaired text, or None for a removed or unreadable line


@dataclass(frozen=True)
class LineRevision:
    """A student's maths repair: revision 2 of a line whose written text (revision 1) stays as it is."""

    line_id: str
    revision: int
    text: str


@dataclass(frozen=True)
class Confirmation:
    """The confirmed evidence: the notebook the map shows, what the verifier checks, and what the student changed."""

    question: str
    question_source: str | None
    notebook: tuple[StudentLine, ...]  # in page order, with explicit dependencies; the text as confirmed
    checked: tuple[StudentLine, ...]  # the same, except an unreadable line has no text, so its checks abstain
    sources: Mapping[str, str | None]  # notebook line id -> the reading's line id (None if the student added it)
    unreadable: frozenset[str]
    revisions: tuple[LineRevision, ...]
    events: tuple[EvidenceEvent, ...]


@dataclass(frozen=True)
class Evidence:
    """Everything a photo session holds about its notebook: photos (memory only), the reading, the confirmation."""

    photos: tuple[PreparedPhoto, ...]
    reading: Reading
    confirmation: Confirmation | None = None


class EvidenceError(ValueError):
    """A confirmation that does not fit the reading. Messages never quote the student's writing."""


@dataclass(frozen=True)
class _Draft:
    """One requested line while its place, id and dependencies are worked out."""

    order: int  # position in the request
    text: str
    kind: WrittenKind
    read: ReadLine | None
    unreadable: bool
    repair: str | None


def confirm_reading(reading: Reading, request: ConfirmEvidenceRequest) -> Confirmation:
    """Turn the student's confirmed transcription into the notebook, and record what they changed and how."""
    read_lines = {line.id: line for line in reading.lines}
    read_questions = {question.id: question for question in reading.questions}
    if request.question_source is not None and request.question_source not in read_questions:
        raise EvidenceError("unknown question")
    sources = [line.source for line in request.lines if line.source is not None]
    if len(set(sources)) != len(sources) or any(source not in read_lines for source in sources):
        raise EvidenceError("each line must come from the reading at most once")
    drafts: list[_Draft] = []
    for order, line in enumerate(request.lines):
        if line.repair is not None and (line.source is None or line.unreadable):
            raise EvidenceError("a maths repair needs a line that was read and can be read")
        repair = clean_text(line.repair) if line.repair is not None else None
        read = read_lines[line.source] if line.source is not None else None
        drafts.append(_Draft(order, clean_text(line.text), line.kind, read, line.unreadable, repair))

    placed = _page_order(drafts)
    ids = _line_ids(placed)
    question = clean_text(request.question)
    events = _question_events(question, request.question_source, read_questions)
    notebook: list[StudentLine] = []
    checked: list[StudentLine] = []
    revisions: list[LineRevision] = []
    for draft, depends_on in placed:
        line_id = ids[draft.order]
        inputs = tuple(ids[anchor.order] for anchor in depends_on) or (QUESTION,)
        status = _STATUS[draft.kind]
        notebook.append(StudentLine(line_id, draft.text, status, inputs))
        # No text means the verifier cannot parse the line: it abstains (UNVERIFIED) and checks later lines against
        # the context before it. The notebook keeps the line exactly as confirmed.
        checked.append(StudentLine(line_id, "" if draft.unreadable else draft.text, status, inputs))
        events += _line_events(line_id, draft)
        if draft.repair is not None:
            revisions.append(LineRevision(line_id, 2, draft.repair))
    events += _removed_events(reading, request.question_source, set(sources))
    return Confirmation(
        question=question,
        question_source=request.question_source,
        notebook=tuple(notebook),
        checked=tuple(checked),
        sources={ids[draft.order]: draft.read.id if draft.read is not None else None for draft in drafts},
        unreadable=frozenset(ids[draft.order] for draft in drafts if draft.unreadable),
        revisions=tuple(revisions),
        events=tuple(events),
    )


def _page_order(drafts: Sequence[_Draft]) -> list[tuple[_Draft, tuple[_Draft, ...]]]:
    """Lines in page order with what each was built from. Main working follows the request's order; each margin or
    other-attempt line sits just after the working line it is beside, so the map can join it to the next step.

    Dependencies: a working line follows the working line before it (crossed-out work is skipped: it was abandoned);
    a crossed-out line was tried from the working line before it; a margin line works from the line it is beside.
    An empty tuple means the question itself."""
    column = [draft for draft in drafts if draft.kind not in _SIDE_KINDS]
    side = [draft for draft in drafts if draft.kind in _SIDE_KINDS]
    anchors = {draft.order: _beside(draft, column) for draft in side}
    placed: list[tuple[_Draft, tuple[_Draft, ...]]] = [(draft, ()) for draft in side if anchors[draft.order] is None]
    previous: _Draft | None = None  # the last working line, not crossed out
    for draft in column:
        placed.append((draft, (previous,) if previous is not None else ()))
        if draft.kind is WrittenKind.MAIN:
            previous = draft
            placed += [(note, (draft,)) for note in side if anchors[note.order] is draft]
    return placed


def _beside(note: _Draft, column: Sequence[_Draft]) -> _Draft | None:
    """The working line a margin line sits beside: the lowest one on the same photo at or above it, if the reader gave
    positions; otherwise the last working line before it in the request."""
    working = [draft for draft in column if draft.kind is WrittenKind.MAIN]
    if note.read is not None:
        read = note.read
        above = [
            draft
            for draft in working
            if draft.read is not None and draft.read.image == read.image and draft.read.y <= read.y + POSITION_TOLERANCE
        ]
        if above:
            return max(above, key=lambda draft: (draft.read.y if draft.read is not None else 0.0, draft.order))
    earlier = [draft for draft in working if draft.order < note.order]
    return earlier[-1] if earlier else None


def _line_ids(placed: Sequence[tuple[_Draft, tuple[_Draft, ...]]]) -> dict[int, str]:
    """Notebook ids in page order: L1, L2, ... for the working column, M1, M2, ... for margin and other attempts."""
    ids: dict[int, str] = {}
    counts = {"L": 0, "M": 0}
    for draft, _ in placed:
        prefix = "M" if draft.kind in _SIDE_KINDS else "L"
        counts[prefix] += 1
        ids[draft.order] = f"{prefix}{counts[prefix]}"
    return ids


def _question_events(question: str, source: str | None, read_questions: Mapping[str, ReadQuestion]) -> list[EvidenceEvent]:
    """A transcription correction when the confirmed question differs from the one read (or was typed instead)."""
    before = read_questions[source].text if source is not None else None
    if before == question:
        return []
    return [EvidenceEvent(EvidenceEventType.TRANSCRIPTION_CORRECTED, "question", source, before, question)]


def _line_events(line_id: str, draft: _Draft) -> list[EvidenceEvent]:
    """The events for one confirmed line: a transcription correction if its text or kind differs from the reading
    (or the student added it), a maths repair if they wrote a new version, and "unreadable" if they could not read it."""
    events: list[EvidenceEvent] = []
    read = draft.read
    source = read.id if read is not None else None
    if read is None or read.text != draft.text or read.kind is not draft.kind:
        events.append(
            EvidenceEvent(EvidenceEventType.TRANSCRIPTION_CORRECTED, line_id, source, read.text if read else None, draft.text)
        )
    if draft.repair is not None:
        events.append(EvidenceEvent(EvidenceEventType.MATHS_REPAIR, line_id, source, draft.text, draft.repair))
    if draft.unreadable:
        events.append(EvidenceEvent(EvidenceEventType.UNREADABLE, line_id, source, draft.text, None))
    return events


def _removed_events(reading: Reading, question_source: str | None, kept: set[str]) -> list[EvidenceEvent]:
    """A transcription correction for each line of the chosen question that the student removed. Lines of other
    questions on the page are simply not part of this one."""
    return [
        EvidenceEvent(EvidenceEventType.TRANSCRIPTION_CORRECTED, line.id, line.id, line.text, None)
        for line in reading.lines
        if line.id not in kept and (question_source is None or line.question in (question_source, None))
    ]
