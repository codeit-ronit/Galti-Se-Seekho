"""Live smoke test: exactly two Groq requests, one per configured model, printing model ID, latency and result.

Pipeline part: model access (a manual check run by `make smoke`; never part of `make test`).
Talks to: config.py (model IDs, timeout, key from .env) and llm.py (GroqProvider), which calls the Groq API.
Retries are off, so each model gets exactly one request. A missing key, unavailable model or rate limit
is printed as a blocker. No other model is ever substituted.
"""

import io
import sys
import time
from collections.abc import Callable

from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, ConfigDict

from app.config import load_settings
from app.llm import GroqProvider, ImageInput, LLMError, LLMRateLimited

EXPECTED_TEXT = "x^2 = 6x"


class TinyReply(BaseModel):
    """The tiny JSON object asked of the text model."""

    model_config = ConfigDict(extra="forbid")

    ok: bool
    sum: int


class Transcription(BaseModel):
    """The exact text the vision model read from the test image."""

    model_config = ConfigDict(extra="forbid")

    text: str


def make_test_png(text: str = EXPECTED_TEXT) -> bytes:
    """Draw the text in black on a white background with Pillow and return the PNG bytes."""
    image = Image.new("RGB", (480, 140), "white")
    draw = ImageDraw.Draw(image)
    draw.text((30, 35), text, fill="black", font=ImageFont.load_default(size=56))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def run_check(label: str, model: str, provider: GroqProvider, call: Callable[[], BaseModel]) -> BaseModel | None:
    """Make one live call and print the model ID, latency and result, or the blocker. Returns the result."""
    provider.last_model_served = None
    start = time.perf_counter()
    try:
        result = call()
    except LLMError as error:
        latency = time.perf_counter() - start
        wait = f" retry_after={error.retry_after_seconds}s" if isinstance(error, LLMRateLimited) else ""
        print(f"[BLOCKER] {label}: model={model} latency={latency:.2f}s {type(error).__name__}: {error}{wait}")
        return None
    latency = time.perf_counter() - start
    served = provider.last_model_served
    mismatch = "" if served == model else " (WARNING: served model differs from the requested one)"
    print(f"[OK] {label}: model={model} served={served} latency={latency:.2f}s result={result.model_dump_json()}{mismatch}")
    return result


def main() -> int:
    """Run both smoke calls. Exit code: 0 if both work, 1 if either is blocked, 2 if no key is set."""
    settings = load_settings()
    if settings.groq_api_key is None or not settings.groq_key_configured:
        print("[BLOCKER] GROQ_API_KEY is not set. Add it to .env (see .env.example). No live calls were made.")
        return 2

    provider = GroqProvider(
        settings.groq_api_key.get_secret_value(), settings.request_timeout_seconds, allow_retries=False
    )
    text_model, vision_model = settings.models.text, settings.models.vision
    print("Groq smoke test: one request per model, retries off.")

    text_result = run_check(
        "text JSON",
        text_model,
        provider,
        lambda: provider.text_json(
            text_model,
            "Reply with only a JSON object with two fields: ok (the boolean true) and sum (the integer value of 2 + 3).",
            TinyReply,
        ),
    )
    vision_result = run_check(
        "vision transcription",
        vision_model,
        provider,
        lambda: provider.vision_json(
            vision_model,
            "Transcribe the text in this image exactly as written, character for character. "
            "Do not solve, correct or explain it. Reply with only a JSON object with one field: text.",
            [ImageInput(make_test_png(), "image/png")],
            Transcription,
        ),
    )

    if isinstance(vision_result, Transcription):
        verdict = "exact match" if vision_result.text.strip() == EXPECTED_TEXT else "differs"
        print(f"Expected transcription {EXPECTED_TEXT!r}: {verdict}")
    print(f"Live requests made: {provider.calls_made}")
    return 0 if text_result is not None and vision_result is not None else 1


if __name__ == "__main__":
    sys.exit(main())
