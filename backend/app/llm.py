"""Model adapter: a small provider interface for JSON-schema model calls, and its Groq implementation.

Pipeline part: model access. smoke.py uses it now; perception (photo reading) and diagnosis/tutoring
(text reasoning) will use it in later milestones. Talks to: the Groq API through the official groq SDK.
Callers pass model IDs from config.yaml (via config.py). All model access goes through this file.
Replies are validated proposals, never direct state changes. Error messages never contain images,
prompts or model output, because those can hold student text. Errors also carry two content-free details for
failure notes (M7 part 3): the provider's short error code and the last reply's finish_reason (failure_detail).
M7 part 2b: FixtureReplies, a test-only stand-in used by the browser smoke tests (make e2e). GroqProvider(...) returns
one only while config.py's switch GSS_E2E_FIXTURE_REPLIES is on; it answers from eval/fixtures/model_replies.yaml.
"""

import base64
import json
import math
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

import groq
from pydantic import BaseModel, ValidationError

from pathlib import Path

import yaml

from app.config import e2e_fixture_replies

T = TypeVar("T", bound=BaseModel)

DEFAULT_MAX_TOKENS = 1024  # completion budget per request (for gpt-oss it also covers hidden reasoning tokens)
TEMPERATURE = 0.2  # low, because every call wants faithful, repeatable JSON
MAX_RETRY_AFTER_SECONDS = 30.0  # only short rate-limit waits are slept through; longer ones are reported
_SHORT_CODE = re.compile(r"[A-Za-z0-9_.-]{1,64}")  # shape of a provider error code or finish reason
MAX_ECHO_CHARS = 1500  # how much of an invalid reply is shown back to the model on the JSON retry


@dataclass(frozen=True)
class ImageInput:
    """One image for a vision call: raw bytes and their MIME type, e.g. "image/png"."""

    data: bytes
    mime_type: str


class LLMError(Exception):
    """Base class for model-call failures. Messages never contain images, prompts or model output."""

    def __init__(self, message: str, *, code: str | None = None, stop_reason: str | None = None) -> None:
        """Keep two content-free details for failure notes: the provider's short error code (for example
        json_validate_failed) and the last reply's finish_reason (for example length), when known."""
        super().__init__(message)
        self.code = code
        self.stop_reason = stop_reason


class LLMUnavailable(LLMError):
    """The model could not be used: timeout, connection, authentication, unknown model or provider error."""


class LLMRateLimited(LLMError):
    """The provider answered 429 and one short wait was not allowed or did not help."""

    def __init__(self, message: str, retry_after_seconds: float | None, *, code: str | None = None) -> None:
        """Keep the provider's suggested wait so callers can report it."""
        super().__init__(message, code=code)
        self.retry_after_seconds = retry_after_seconds


def failure_detail(error: LLMError) -> str:
    """The error's code and stop reason as ", code X, stop reason Y" (empty when neither is known). Content-free:
    both are short identifiers, never model output or student text, so they can go into notes and logs."""
    parts = [f"code {error.code}" if error.code else "", f"stop reason {error.stop_reason}" if error.stop_reason else ""]
    return "".join(f", {part}" for part in parts if part)


class LLMInvalidOutput(LLMError):
    """The reply did not match the requested JSON schema (after one retry, when retries are allowed)."""


class LLMProvider(Protocol):
    """What the backend needs from a model provider: schema-validated JSON replies to text or to images."""

    calls_made: int

    def text_json(
        self, model: str, prompt: str, output: type[T], *, system: str | None = None, max_tokens: int = DEFAULT_MAX_TOKENS
    ) -> T:
        """Return the model's reply to a text prompt, validated against the output model."""
        ...

    def vision_json(
        self, model: str, prompt: str, images: Sequence[ImageInput], output: type[T], *, max_tokens: int = DEFAULT_MAX_TOKENS
    ) -> T:
        """Return the model's reply to a prompt with images, validated against the output model."""
        ...


class GroqProvider:
    """LLMProvider for Groq. SDK retries are off, so every HTTP request is made here and counted."""

    def __new__(cls, *args: Any, **kwargs: Any) -> "GroqProvider":
        """M7 part 2b, test-only: while config's switch is on (GSS_E2E_FIXTURE_REPLIES=1, set only by make e2e),
        creating a GroqProvider gives a FixtureReplies instead, so no request can reach Groq (Python then skips
        __init__, so no client is made). Off, the default, this is plain object creation. Subclasses never switch."""
        fixtures = e2e_fixture_replies() if cls is GroqProvider else None
        if fixtures is not None:
            return FixtureReplies(fixtures)  # type: ignore[return-value]  # the same provider methods, duck-typed
        return super().__new__(cls)

    def __init__(self, api_key: str, timeout_seconds: float, *, allow_retries: bool = True) -> None:
        """Create the client. allow_retries=False turns off the JSON retry and the 429 wait (smoke.py uses this)."""
        self._client = groq.Groq(api_key=api_key, timeout=timeout_seconds, max_retries=0)
        self._allow_retries = allow_retries
        self.calls_made = 0  # every HTTP request, including failed ones and retries
        self.last_model_served: str | None = None  # model ID the provider reports, to catch silent substitution
        self.last_finish_reason: str | None = None  # the last request's finish_reason; None when it got no reply

    def text_json(
        self, model: str, prompt: str, output: type[T], *, system: str | None = None, max_tokens: int = DEFAULT_MAX_TOKENS
    ) -> T:
        """Ask the text model (gpt-oss family) for JSON. Its reasoning is left out of the reply."""
        messages: list[dict[str, Any]] = [{"role": "system", "content": system}] if system else []
        messages.append({"role": "user", "content": prompt})
        # gpt-oss rejects reasoning_format; include_reasoning=False keeps reasoning out of the response.
        options: dict[str, Any] = {"reasoning_effort": "medium", "include_reasoning": False}
        return self._json_call(model, messages, output, max_tokens, options)

    def vision_json(
        self, model: str, prompt: str, images: Sequence[ImageInput], output: type[T], *, max_tokens: int = DEFAULT_MAX_TOKENS
    ) -> T:
        """Ask the vision model (Qwen family) for JSON about images, with reasoning off."""
        content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        content += [{"type": "image_url", "image_url": {"url": _data_url(image)}} for image in images]
        # One user message and no system prompt: Groq documents images only in user messages.
        # Qwen in JSON mode needs reasoning_format "hidden" or "parsed" ("raw" is a 400); effort "none" = instruct mode.
        options: dict[str, Any] = {"reasoning_effort": "none", "reasoning_format": "hidden"}
        return self._json_call(model, [{"role": "user", "content": content}], output, max_tokens, options)

    def _json_call(
        self, model: str, messages: list[dict[str, Any]], output: type[T], max_tokens: int, options: dict[str, Any]
    ) -> T:
        """Request JSON for the output's schema. Per call: at most one JSON retry and one 429 wait (3 requests)."""
        # Best-effort schema mode accepts Pydantic's schema as is; every reply is still validated strictly here.
        response_format = {"type": "json_schema", "json_schema": {"name": output.__name__, "schema": output.model_json_schema()}}
        json_retry_left = wait_left = self._allow_retries
        # Each pass sends one request, then returns, raises, or uses up one of the two allowances: at most 3 passes.
        while True:
            try:
                return _parse(self._request(model, messages, response_format, max_tokens, options), output)
            except groq.RateLimitError as error:
                wait = _retry_after_seconds(error)
                if not wait_left or wait is None or wait > MAX_RETRY_AFTER_SECONDS:
                    raise LLMRateLimited(f"{model}: rate limited ({_describe(error)})", wait, code=_error_code(error)) from None
                wait_left = False
                time.sleep(wait)
            except _BadReply as problem:
                if not json_retry_left:
                    retried = " after one retry" if self._allow_retries else ""
                    raise LLMInvalidOutput(
                        f"{model}: reply did not match the schema{retried} ({problem.reason})",
                        code=problem.code,
                        stop_reason=self.last_finish_reason,
                    ) from None
                json_retry_left = False
                messages = messages + [
                    {"role": "assistant", "content": problem.reply[:MAX_ECHO_CHARS]},
                    {
                        "role": "user",
                        "content": f"That reply did not match the required JSON schema ({problem.feedback}). "
                        "Reply again with only one JSON object that matches the schema.",
                    },
                ]

    def _request(
        self, model: str, messages: list[dict[str, Any]], response_format: dict[str, Any], max_tokens: int, options: dict[str, Any]
    ) -> str:
        """Send exactly one HTTP request and return the reply text. A 429 is re-raised for _json_call to handle."""
        self.calls_made += 1
        self.last_finish_reason = None  # stays None unless this request gets a reply
        try:
            response = self._client.chat.completions.create(
                model=model,
                messages=messages,  # type: ignore[arg-type]  # plain dicts in the SDK's message shape
                response_format=response_format,  # type: ignore[arg-type]
                max_completion_tokens=max_tokens,
                temperature=TEMPERATURE,
                **options,
            )
        except groq.RateLimitError:
            raise
        except groq.BadRequestError as error:
            if _is_schema_failure(error):
                # The provider's message may quote the reply, so it goes only into the retry feedback.
                raise _BadReply(
                    "provider schema check failed (HTTP 400)", _provider_message(error), _failed_generation(error), code=_error_code(error)
                ) from None
            raise LLMUnavailable(f"{model}: request rejected ({_describe(error)})", code=_error_code(error)) from None
        except groq.APITimeoutError:
            raise LLMUnavailable(f"{model}: no reply within the request timeout") from None
        except groq.APIConnectionError:
            raise LLMUnavailable(f"{model}: could not connect to Groq") from None
        except groq.APIStatusError as error:
            raise LLMUnavailable(f"{model}: {_describe(error)}", code=_error_code(error)) from None
        except groq.APIError:
            raise LLMUnavailable(f"{model}: unexpected response from Groq") from None
        self.last_model_served = response.model
        choice = response.choices[0]
        self.last_finish_reason = _short_code(choice.finish_reason)
        if choice.finish_reason == "length":
            # Retrying with the same budget would be cut off again, so this is not retried.
            raise LLMInvalidOutput(f"{model}: reply was cut off at {max_tokens} tokens", stop_reason="length")
        return choice.message.content or ""


class _BadReply(Exception):
    """Internal: a reply that failed JSON or schema validation, kept for the single retry."""

    def __init__(self, reason: str, feedback: str, reply: str, *, code: str | None = None) -> None:
        """reason and code are content-free (safe for error messages); feedback and reply go back to the model only."""
        super().__init__(reason)
        self.reason = reason
        self.feedback = feedback
        self.reply = reply
        self.code = code


def _parse(reply: str, output: type[T]) -> T:
    """Strictly validate reply text against the output model, or raise _BadReply."""
    if not reply.strip():
        raise _BadReply("empty reply", "the reply was empty", reply)
    try:
        return output.model_validate_json(reply, strict=True)  # strict: no silent type coercion (spec 13.5)
    except ValidationError as error:
        problems = error.errors(include_url=False, include_input=False)
        # Error types (e.g. "missing", "json_invalid") are content-free; field paths and messages can echo the reply.
        reason = "validation failed: " + ", ".join(sorted({item["type"] for item in problems}))
        feedback = "; ".join(f"{'.'.join(str(part) for part in item['loc']) or 'reply'}: {item['msg']}" for item in problems[:5])
        raise _BadReply(reason, feedback, reply) from None


def _data_url(image: ImageInput) -> str:
    """Encode an image as a base64 data URL, the form Groq accepts for local images."""
    return f"data:{image.mime_type};base64,{base64.b64encode(image.data).decode('ascii')}"


def _error_fields(error: groq.APIStatusError) -> dict[str, Any]:
    """The 'error' object from a provider error body, or an empty dict if the body is not JSON."""
    body = error.body
    if isinstance(body, dict):
        inner = body.get("error", body)
        if isinstance(inner, dict):
            return inner
    return {}


def _provider_message(error: groq.APIStatusError) -> str:
    """The provider's own error message text, or an empty string."""
    message = _error_fields(error).get("message")
    return message if isinstance(message, str) else ""


def _describe(error: groq.APIStatusError) -> str:
    """HTTP status plus the provider's own short code and message. Never the raw body, which can echo model output."""
    fields = _error_fields(error)
    parts = [f"HTTP {error.status_code}"]
    if isinstance(fields.get("code"), str):
        parts.append(fields["code"])
    if isinstance(fields.get("message"), str):
        parts.append(fields["message"][:200])
    return ", ".join(parts)


def _short_code(value: object) -> str | None:
    """value when it is a short identifier (letters, digits, _ . -), else None. Provider codes and finish reasons
    look like this; anything else is dropped, because an error body can echo model output."""
    return value if isinstance(value, str) and _SHORT_CODE.fullmatch(value) else None


def _error_code(error: groq.APIStatusError) -> str | None:
    """The provider's short error code from the error body (for example json_validate_failed), or None."""
    return _short_code(_error_fields(error).get("code"))


def _is_schema_failure(error: groq.BadRequestError) -> bool:
    """Whether a 400 means the generated JSON failed validation (worth one retry), not a bad request."""
    fields = _error_fields(error)
    message = fields.get("message") if isinstance(fields.get("message"), str) else ""
    return (
        bool(fields.get("failed_generation"))
        or fields.get("code") == "json_validate_failed"
        or "does not match the expected schema" in message
    )


def _failed_generation(error: groq.BadRequestError) -> str:
    """The rejected generation from a 400 body (documented as a string, sometimes an object), as text."""
    value = _error_fields(error).get("failed_generation")
    if isinstance(value, str):
        return value
    return json.dumps(value) if value else ""


def _retry_after_seconds(error: groq.APIStatusError) -> float | None:
    """Seconds from the retry-after header, or None when it is missing or not a usable number."""
    value = error.response.headers.get("retry-after")
    try:
        seconds = float(value) if value is not None else None
    except ValueError:
        return None
    if seconds is None or not math.isfinite(seconds) or seconds < 0:
        return None
    return seconds


# Additions for M5 (photo reading and card wording). Everything above is unchanged, because other modules import it.

REQUESTS_PER_CALL = 3  # the most requests one call can send: the first, one JSON retry and one rate-limit wait


def is_bad_request(error: LLMError) -> bool:
    """True when the provider refused the request itself with HTTP 400, rather than the reply failing the schema.

    D13 uses this: if Groq refuses a JSON schema sent alongside an image, the reader asks again in JSON-object mode.
    _request raises LLMUnavailable while handling the SDK's error, so that error is the exception's context."""
    return isinstance(error, LLMUnavailable) and isinstance(error.__context__, groq.BadRequestError)


def vision_json_object(
    provider: GroqProvider,
    model: str,
    prompt: str,
    images: Sequence[ImageInput],
    output: type[T],
    *,
    max_tokens: int = DEFAULT_MAX_TOKENS,
) -> T:
    """D13 fallback for a vision call: JSON-object mode, with the output's JSON schema written into the prompt instead
    of sent as a response format. The reply is still validated strictly, within the same limits as every call here:
    at most one JSON retry and one short rate-limit wait (3 requests), each counted in provider.calls_made."""
    schema = json.dumps(output.model_json_schema(), separators=(",", ":"))
    content: list[dict[str, Any]] = [
        {"type": "text", "text": f"{prompt}\n\nReply with one JSON object that matches this JSON schema:\n{schema}"}
    ]
    content += [{"type": "image_url", "image_url": {"url": _data_url(image)}} for image in images]
    messages: list[dict[str, Any]] = [{"role": "user", "content": content}]
    options: dict[str, Any] = {"reasoning_effort": "none", "reasoning_format": "hidden"}  # as in vision_json
    # The same loop as GroqProvider._json_call, which is left unchanged; only the response format differs.
    json_retry_left = wait_left = provider._allow_retries
    while True:
        try:
            return _parse(provider._request(model, messages, {"type": "json_object"}, max_tokens, options), output)
        except groq.RateLimitError as error:
            wait = _retry_after_seconds(error)
            if not wait_left or wait is None or wait > MAX_RETRY_AFTER_SECONDS:
                raise LLMRateLimited(f"{model}: rate limited ({_describe(error)})", wait, code=_error_code(error)) from None
            wait_left = False
            time.sleep(wait)
        except _BadReply as problem:
            if not json_retry_left:
                retried = " after one retry" if provider._allow_retries else ""
                raise LLMInvalidOutput(
                    f"{model}: reply did not match the schema{retried} ({problem.reason})",
                    code=problem.code,
                    stop_reason=getattr(provider, "last_finish_reason", None),  # FixtureReplies has none
                ) from None
            json_retry_left = False
            messages = messages + [
                {"role": "assistant", "content": problem.reply[:MAX_ECHO_CHARS]},
                {
                    "role": "user",
                    "content": f"That reply did not match the required JSON schema ({problem.feedback}). "
                    "Reply again with only one JSON object that matches the schema.",
                },
            ]


@dataclass
class ModelSession:
    """One session's model access (D3): its own provider, so calls_made counts only this session's requests; the
    model IDs from config.yaml; and the session's request budget (max_model_calls_per_session)."""

    provider: GroqProvider
    vision_model: str
    text_model: str
    max_requests: int

    def allows(self) -> bool:
        """Whether one more call fits the budget even if it needs all REQUESTS_PER_CALL requests."""
        return self.provider.calls_made + REQUESTS_PER_CALL <= self.max_requests


# M7 part 2b: the test-only stand-in for the browser smoke tests (make e2e). Everything above is unchanged except
# GroqProvider.__new__, which hands this out only while config.py's switch is on.


class FixtureReplies:
    """Answers every model call from the labelled replies in eval/fixtures/model_replies.yaml and never touches the
    network. The text jobs follow the same matching rules as eval/driver.py's FixtureProvider (mode 3); the photo
    reader gets the labelled "reading" entry whatever the photo shows. Calls are counted like GroqProvider's."""

    def __init__(self, path: Path) -> None:
        """Load the replies (data only, so yaml.safe_load)."""
        self.fixtures: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        self.calls_made = 0
        self.last_model_served: str | None = None
        self._allow_retries = False  # read by vision_json_object; there is nothing here to retry

    def text_json(
        self, model: str, prompt: str, output: type[T], *, system: str | None = None, max_tokens: int = DEFAULT_MAX_TOKENS
    ) -> T:
        """The labelled reply for the request's output type; a rubric reply is matched by the explanation quoted in the
        prompt. A job labelled "unavailable" fails as an outage would and anything unmatched fails as invalid output,
        so the app takes its own fallback, exactly as in the offline evaluation."""
        self.calls_made += 1
        name = output.__name__
        if name == "ModelHypotheses":
            return output.model_validate(self.fixtures["hypotheses"])
        if name == "ModelRubric":
            for item in self.fixtures.get("rubric", []):
                if item["explanation"] in prompt:
                    return output.model_validate(item["reply"])
            raise LLMInvalidOutput("fixture replies: no rubric reply for this explanation")
        job = {"_Rewording": "rewording", "_CardWordings": "card_wording"}.get(name, name)
        if self.fixtures.get(job) == "unavailable":
            raise LLMUnavailable(f"fixture replies: {job} is labelled unavailable")
        raise LLMInvalidOutput(f"fixture replies: no reply for {job}")

    def vision_json(
        self, model: str, prompt: str, images: Sequence[ImageInput], output: type[T], *, max_tokens: int = DEFAULT_MAX_TOKENS
    ) -> T:
        """The labelled photo reading. Without one, the reading fails as an outage would (the student types instead)."""
        self.calls_made += 1
        if "reading" not in self.fixtures:
            raise LLMUnavailable("fixture replies: no labelled reading")
        return output.model_validate(self.fixtures["reading"])

    def _request(self, *args: Any, **kwargs: Any) -> str:
        """vision_json_object (the D13 fallback) sends raw requests through this; with fixtures there are none."""
        self.calls_made += 1
        raise LLMUnavailable("fixture replies: no raw requests")
