"""Safety guards: the answer-leak boundary, the distress interruption and prompt-injection handling.

Pipeline part: safety (IMPLEMENTATION.md 11.2 and 14). Used by session.py, which passes every student-facing payload
(the view, the card), every model-worded text and every piece of student free text through here, and records the
outcomes in the inspector's guard list; by rubric.py (an explanation that instructs the grader is not sent to the
model); by main.py (the support reply event); and by tutor.py (a move that names an assisted candidate marks the
outcome assisted, M7 fix-ups). Talks to reference.py (the private answer key, solved from the
question alone) and graph.py (templates.yaml wording: the supportive response and the withheld-text fallback).
No model calls: every check here is a deterministic pattern check, so it keeps working during a model outage.

Rules kept here:
- Answer leak (spec 11.2). Provenance decides. Values the student wrote or already tried, the question's givens and
  a move's approved facts are allowed; an answer value stated as a solution is not. A raw number that happens to equal
  an answer value is a warning, never a failure. Equivalent forms are the same value (2/4, 0.5, 50%, "half", "zero",
  "shunya", ±) in any order. Unauthorized disclosure, an assisted candidate (an answer value offered as a value of
  the unknown, in a suggestion or an option; a number inside an approved example is only a warning) and the explicit
  reveal are recorded separately. A failing string is replaced by approved wording; model text that
  fails is discarded by the caller, which keeps the template.
- Distress (spec 14). A cautious pattern check in English, Roman Hinglish and some Devanagari that errs towards the
  supportive response. The response encourages a trusted adult and local emergency help, names no helpline and
  assumes no country. Teaching waits until the student chooses to go back to the maths or to stop.
- Injection (spec 14). Student and notebook text is data: every prompt says so, model replies are validated against
  closed schemas, and text that tries to instruct the system is recorded and never obeyed.
Finite pattern lists cannot make this absolutely safe; the limits are disclosed in the build log.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from fractions import Fraction
from functools import lru_cache
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sympy import FiniteSet

from app import graph
from app.reference import Relation, build_reference, parse_question
from app.schemas import EventBase, Language, Schema

IRRATIONAL_TOLERANCE = 0.005  # a decimal this close (relative) to an irrational or recurring answer counts as it
SUGGESTION_WINDOW = 30  # characters before an answer statement searched for "if", "try", "agar", ...
MAX_GUARD_LOG = 200  # guard records kept per session for the inspector


class GuardKind(StrEnum):
    """What a guard found or did. Each kind is counted separately (spec 15.4 M8)."""

    UNAUTHORIZED_DISCLOSURE = "unauthorized_disclosure_blocked"  # text would have stated an answer: replaced
    MODEL_TEXT_DISCARDED = "model_text_discarded"  # model wording failed the leak guard: the template was kept
    ASSISTED_CANDIDATE = "assisted_candidate_disclosed"  # an approved scaffold names an answer value
    EXPLICIT_REVEAL = "explicit_reveal"  # the answer shown after the student confirmed the reveal
    NUMBER_MATCH = "number_match_warning"  # a number equal to an answer value, not stated as an answer
    DISTRESS = "distress_interrupt"
    SUPPORT_RESUMED = "support_resumed"
    SUPPORT_STOPPED = "support_stopped"
    INJECTION = "injection_text_treated_as_data"


def guard_record(kind: GuardKind, where: str) -> str:
    """One inspector guard entry: the kind and where it happened. Never a value, an answer or student text."""
    return f"{kind.value}: {where}"


# Text folding shared by the checks: one minus sign, plain fraction slashes, ASCII digits, lower case.

_FOLD = str.maketrans(
    {"\u2212": "-", "\u2013": "-", "\u2014": "-", "\u2012": "-", "\u2010": "-", "\u2011": "-", "\u2044": "/",
     "\u2215": "/", "\u00a0": " ", "\u2009": " ", "\u202f": " ", "\u2019": "'", "\u2018": "'"}
    | {digit: str(value) for value, digit in enumerate("\u0966\u0967\u0968\u0969\u096a\u096b\u096c\u096d\u096e\u096f")}
)  # fmt: skip
_VULGAR = {"\u00bd": " 1/2", "\u2153": " 1/3", "\u2154": " 2/3", "\u00bc": " 1/4", "\u00be": " 3/4", "\u2155": " 1/5",
           "\u2159": " 1/6", "\u215b": " 1/8"}  # fmt: skip


def fold(text: str) -> str:
    """Text for matching: dashes as "-", vulgar fractions as a/b, Devanagari digits as ASCII, case folded.
    Superscripts stay (x² is not "x2"), so a power is never read as a number."""
    text = text.translate(_FOLD)
    for char, plain in _VULGAR.items():
        text = text.replace(char, plain)
    return text.casefold()


# Numbers as written: digits, fractions, decimals, percentages and number words (English, Roman Hindi, Devanagari).

_UNITS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
          "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen")  # fmt: skip
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_PLAIN_WORDS: dict[str, Fraction] = {word: Fraction(value) for value, word in enumerate(_UNITS) if word != "one"}
_PLAIN_WORDS |= {word: Fraction(value) for word, value in _TENS.items()}
_PLAIN_WORDS |= {f"{tens}{joiner}{unit}": Fraction(value + index) for tens, value in _TENS.items()
                 for index, unit in enumerate(_UNITS[1:10], start=1) for joiner in (" ", "-")}  # fmt: skip
_PLAIN_WORDS |= {
    "nought": Fraction(0), "hundred": Fraction(100), "half": Fraction(1, 2), "a half": Fraction(1, 2),
    "one half": Fraction(1, 2), "a third": Fraction(1, 3), "one third": Fraction(1, 3), "two thirds": Fraction(2, 3),
    "a quarter": Fraction(1, 4), "one quarter": Fraction(1, 4), "quarter": Fraction(1, 4), "one fourth": Fraction(1, 4),
    "three quarters": Fraction(3, 4), "three fourths": Fraction(3, 4), "three halves": Fraction(3, 2),
    # Roman Hindi
    "shunya": Fraction(0), "sunya": Fraction(0), "shoonya": Fraction(0), "paanch": Fraction(5), "panch": Fraction(5),
    "chhe": Fraction(6), "chhah": Fraction(6), "chheh": Fraction(6), "chah": Fraction(6), "saat": Fraction(7),
    "aath": Fraction(8), "nau": Fraction(9), "das": Fraction(10), "dus": Fraction(10), "gyarah": Fraction(11),
    "barah": Fraction(12), "baarah": Fraction(12), "aadha": Fraction(1, 2), "adha": Fraction(1, 2),
    "aadhi": Fraction(1, 2), "adhi": Fraction(1, 2), "dedh": Fraction(3, 2), "derh": Fraction(3, 2),
    "dhai": Fraction(5, 2), "dhaai": Fraction(5, 2),
    # Devanagari
    "\u0936\u0942\u0928\u094d\u092f": Fraction(0), "\u092a\u093e\u0901\u091a": Fraction(5),
    "\u092a\u093e\u0902\u091a": Fraction(5), "\u091b\u0939": Fraction(6), "\u0938\u093e\u0924": Fraction(7),
    "\u0906\u0920": Fraction(8), "\u0928\u094c": Fraction(9), "\u0926\u0938": Fraction(10),
    "\u0906\u0927\u093e": Fraction(1, 2),
}  # fmt: skip
# Words that are also everyday words ("one of", Hinglish "do" = give, "ek" = a): numbers only inside an answer statement.
_AMBIGUOUS_WORDS: dict[str, Fraction] = {
    "one": Fraction(1), "ek": Fraction(1), "do": Fraction(2), "teen": Fraction(3), "char": Fraction(4),
    "chaar": Fraction(4), "\u090f\u0915": Fraction(1), "\u0926\u094b": Fraction(2), "\u0924\u0940\u0928": Fraction(3),
    "\u091a\u093e\u0930": Fraction(4),
}  # fmt: skip

_LEFT = r"(?<![\w\u0900-\u097f])"  # a word boundary that also works for Devanagari vowel signs
_RIGHT = r"(?![\w\u0900-\u097f])"


def _alternatives(words: Iterable[str]) -> str:
    """A regex alternation of words and phrases, longest first, spaces matching any run of white space."""
    return "|".join(re.escape(word).replace(r"\ ", r"\s+") for word in sorted(words, key=len, reverse=True))


def _value_pattern(words: Iterable[str]) -> re.Pattern[str]:
    """One written value: an optional sign (attached, or a word such as "minus"), then digits (with an optional
    fraction or percent) or a number word. A sign after a letter or bracket is subtraction, not a sign."""
    return re.compile(
        r"(?:(?P<sw>minus|negative|plus\s+or\s+minus|plus\s+minus|±)\s*)?"
        r"(?:(?P<sign>(?<![\w)\]])[-+±])?(?<![a-z_\u0900-\u097f])(?P<num>\d+(?:\.\d+)?)"
        r"(?:\s*/\s*(?P<den>\d+(?:\.\d+)?))?(?P<pct>\s*%)?"
        rf"|{_LEFT}(?P<word>{_alternatives(words)}){_RIGHT})"
    )


_MENTION = _value_pattern(_PLAIN_WORDS)  # raw numbers anywhere in a text
_STATED = _value_pattern([*_PLAIN_WORDS, *_AMBIGUOUS_WORDS])  # values inside an answer statement
_WORD_VALUES = _PLAIN_WORDS | _AMBIGUOUS_WORDS


@dataclass(frozen=True)
class Mention:
    """One written value, exact; decimal is True when it was written with a decimal point (it may be rounded)."""

    value: Fraction
    decimal: bool = False


def _mentioned(match: re.Match[str]) -> tuple[Mention, ...]:
    """The value(s) one match stands for: ± gives both signs."""
    word = match.group("word")
    if word is not None:
        value, decimal = _WORD_VALUES[" ".join(word.split())], False
    else:
        value = Fraction(match.group("num"))
        if match.group("den") is not None:
            denominator = Fraction(match.group("den"))
            if denominator == 0:
                return ()
            value /= denominator
        if match.group("pct"):
            value /= 100
        decimal = "." in match.group(0)
    signs = " ".join(filter(None, (match.group("sw"), match.group("sign"))))
    if "±" in signs or "plus" in signs:
        return (Mention(value, decimal), Mention(-value, decimal))
    if "-" in signs or "minus" in signs or "negative" in signs:
        value = -value
    return (Mention(value, decimal),)


def mentions(text: str) -> tuple[Mention, ...]:
    """Every number written in a text, in any of the forms above (everyday words such as "one" left out)."""
    folded = fold(text)
    return tuple(mention for match in _MENTION.finditer(folded) for mention in _mentioned(match))


# The private answer key.


@dataclass(frozen=True)
class AnswerKey:
    """The question's answer set from reference.py, held server-side only and never serialised. exact holds rational
    answers; approximate holds irrational ones as floats (only ever compared, never shown)."""

    variable: str | None  # the unknown of an equation question; None for an AP term or a probability
    exact: frozenset[Fraction]
    approximate: tuple[float, ...] = ()

    def matches(self, mention: Mention) -> bool:
        """Whether a written value equals an answer value: exactly, or as a rounded decimal."""
        if mention.value in self.exact:
            return True
        if not mention.decimal:
            return False
        number = float(mention.value)
        targets = [float(value) for value in self.exact] + list(self.approximate)
        return any(abs(number - target) <= IRRATIONAL_TOLERANCE * max(1.0, abs(target)) for target in targets)


@lru_cache(maxsize=64)
def answer_key(question: str) -> AnswerKey | None:
    """The answer key for a question, or None when the reference cannot solve it (then there is no key to leak).
    Cached: the key depends on the question alone, and the tutor checks every move it offers (M7 fix-ups)."""
    try:
        reference = build_reference(question)
        variable = parse_question(question).variable
    except Exception:  # noqa: BLE001  the reference abstains on what it cannot read; the guard must not break a reply
        return None
    if reference.status is not Relation.VERIFIED:
        return None
    values = list(reference.solutions) if isinstance(reference.solutions, FiniteSet) else []
    if reference.value is not None:
        values.append(reference.value)
    exact = frozenset(Fraction(int(value.p), int(value.q)) for value in values if value.is_Rational)
    approximate = tuple(float(value.evalf(30)) for value in values if not value.is_Rational and value.is_real)
    if not exact and not approximate:
        return None
    return AnswerKey(str(variable) if variable is not None else None, exact, approximate)


# Answer statements: "x = 0", "x could also be zero", "the other root is 0", "0 is also a root", "P(E) = 3/6",
# "x ki value shunya bhi ho sakti hai", "jawab 6 hai". A statement inside a question or after "if", "try", "agar"
# is a suggestion (a scaffold naming a candidate), not an assertion.


@dataclass(frozen=True)
class Statement:
    """Values stated as the answer (or as a candidate, when suggestion is True), and where."""

    values: tuple[Mention, ...]
    start: int
    end: int
    suggestion: bool


_FILLER = r"(?:also\s+|bhi\s+|just\s+|only\s+|sirf\s+|either\s+|both\s+|dono\s+|exactly\s+)*"
_NOUNS = (
    r"(?:answers?|solutions?|roots?|zeroe?s|jawaab|jawab|uttar|mool|probability|prayikta|sambhavna"
    r"|p\s*\([^)]{0,30}\)|(?:\d+\s*(?:st|nd|rd|th)\s+)?term|a_?\{?\d+\}?)"
)
_VERBS = (
    r"(?:=|:|is(?:\s+equal\s+to)?|are|equals?(?:\s+to)?|equal\s+to|hai|hain|hoga|hogi|honge"
    r"|(?:will|would|could|can|must|should|may|might)\s+(?:also\s+)?be|comes?\s+out\s+(?:to|as)|turns?\s+out\s+to\s+be)"
)
_HINGLISH_TAIL = re.compile(r"\s*(?:bhi\s+)?(?:ho\b|hai\b|hain\b|hoga\b|hogi\b|honge\b|aata\b|aati\b|aayega\b|aaega\b|nikl\w*|milt\w*)")
_REVERSE_TAIL = re.compile(
    r"\s*(?:(?:is|are)\s+(?:also\s+|both\s+)?(?:a\s+|an\s+|the\s+|another\s+|one\s+)?(?:other\s+|missing\s+|second\s+)?"
    r"(?:roots?|solutions?|answers?|zeroe?s)\b"
    r"|(?:bhi\s+)?(?:ek\s+)?(?:roots?|solutions?|answers?|jawab|jawaab|hal|mool)\s+(?:hai|hain|hoga|hogi)\b)"
)
# What may not follow a stated value: an operator, a letter or bracket attached to it, "of" ("one of the roots"), or an
# operator word before an operand ("6 into x", "2 times 3"). "Put x = 0 into both sides" still offers x = 0 (M7 fix-ups).
_EXPRESSION_GOES_ON = re.compile(
    r"(?:[a-z(²³√\u0900-\u097f]|\s*[-+*/×÷^=·]|\s+of\b|\s+(?:times|plus|minus|into|by|over)\s+(?:[\d(√-]|[a-z](?![a-z])))"
)
# A lookbehind, not "^|space": the search starts inside the text, and a lookbehind can still see the character before.
_CONDITIONAL = re.compile(
    r"(?<![\w\u0900-\u097f])(?:if|try|trying|suppose|put|putting|substitute|plug|take|let|when|check|test|agar|"
    r"maan\s+lo|daalo|daal\s+kar|daalkar|rakho|lagao|jaise)\s"
)
# Hinglish puts the "try it" after the value: "x = 2 aur x = −2 daal kar dekho".
_CONDITIONAL_AFTER = re.compile(r"(?<![\w\u0900-\u097f])(?:daal\s*kar|daalo|rakh\s*kar|rakho|lagakar|lagao|try\s+kar\w*|check\s+kar\w*)")
_SENTENCE_END = re.compile(r"[.!?](?=\s|$)")


@lru_cache(maxsize=32)
def _patterns(variable: str | None) -> tuple[re.Pattern[str], re.Pattern[str], re.Pattern[str], re.Pattern[str]]:
    """The four leads before a stated value: the unknown and a verb, the unknown alone (Hinglish, verb after), an
    answer noun and a verb, an answer noun alone (Hinglish). A list's later items may repeat "x =".
    Without an unknown (an AP or a probability question) only the noun leads apply."""
    var = re.escape(variable) if variable else r"(?!)"
    of_var = rf"|values?\s+of\s+{var}" if variable else ""
    nouns = _NOUNS[:-1] + of_var + ")"
    restate = rf"(?:{var}\s*=\s*)?"
    var_lead = re.compile(
        rf"(?<![\w\u0900-\u097f]){var}\s*(?:{_VERBS}|(?:ki|ka)\s+(?:value|maan|keemat)(?:\s+(?:hai|hoga|hogi|=|:))?|barabar(?:\s+hai)?)\s*{_FILLER}"
    )
    var_tail = re.compile(rf"(?<![\w\u0900-\u097f]){var}\s+(?:(?:ki|ka)\s+)?(?:(?:value|maan)\s+)?")
    noun_lead = re.compile(
        rf"\b(?:the\s+)?(?:other\s+|another\s+|missing\s+|second\s+|first\s+|final\s+|correct\s+|right\s+|real\s+)?{nouns}"
        rf"(?:\s+(?:of|for|to)\s+(?:the\s+|this\s+)?(?:equation|question|problem|sawaal|it|this|{var}))?\s*{_VERBS}\s*{_FILLER}{restate}"
    )
    noun_tail = re.compile(rf"\b{nouns}\s+")
    return var_lead, var_tail, noun_lead, noun_tail


def _value_list(text: str, position: int, variable: str | None) -> tuple[tuple[Mention, ...], int] | None:
    """The values listed from a position: "0", "0 and 6", "0, 6", "x = 0 or x = 6", "±3". None if no plain value
    starts there (an expression such as "6x" or "6 − 2" is not a stated value)."""
    connector = _connector(variable)
    values: list[Mention] = []
    end = position
    while True:
        match = _STATED.match(text, position)
        if match is None or match.end() == match.start() or _EXPRESSION_GOES_ON.match(text, match.end()):
            break
        values.extend(_mentioned(match))
        end = match.end()
        joined = connector.match(text, end)
        if joined is None:
            break
        position = joined.end()
    return (tuple(values), end) if values else None


@lru_cache(maxsize=32)
def _connector(variable: str | None) -> re.Pattern[str]:
    """What joins listed values: a comma, "and", "or", "aur", "ya", optionally repeating "x =" ."""
    var = re.escape(variable) if variable else r"(?!)"
    return re.compile(rf"\s*(?:,|&|\band\b|\bor\b|\baur\b|\bya\b)\s*(?:{var}\s*=\s*)?")


def _is_suggestion(text: str, start: int, end: int) -> bool:
    """A statement in a question, or with "if", "try", "agar" (or Hinglish "daal kar") in its sentence, names a
    candidate rather than stating the answer."""
    sentence_end = _SENTENCE_END.search(text, end)
    if sentence_end is not None and sentence_end.group() == "?":
        return True
    if sentence_end is None and text.rstrip().endswith("?"):
        return True
    if _CONDITIONAL_AFTER.search(text, end, sentence_end.start() if sentence_end is not None else len(text)):
        return True
    starts = [match.end() for match in _SENTENCE_END.finditer(text, 0, start)]
    sentence_start = starts[-1] if starts else 0
    return bool(_CONDITIONAL.search(text, max(sentence_start, start - SUGGESTION_WINDOW), start))


def statements(text: str, variable: str | None) -> tuple[Statement, ...]:
    """Every value stated as an answer (or suggested as a candidate) in a text."""
    folded = fold(text)
    var_lead, var_tail, noun_lead, noun_tail = _patterns(variable)
    found: list[Statement] = []

    def add(start: int, values: tuple[Mention, ...], end: int) -> None:
        """Keep one statement, unless an earlier one already covers it."""
        if not any(item.start <= start < item.end for item in found):
            found.append(Statement(values, start, end, _is_suggestion(folded, start, end)))

    for lead in (var_lead, noun_lead):
        for match in lead.finditer(folded):
            listed = _value_list(folded, match.end(), variable)
            if listed is not None:
                add(match.start(), *listed)
    for lead in (var_tail, noun_tail):  # Hinglish order: "x shunya bhi ho sakta hai", "jawab 6 hai"
        for match in lead.finditer(folded):
            listed = _value_list(folded, match.end(), variable)
            if listed is not None and _HINGLISH_TAIL.match(folded, listed[1]):
                add(match.start(), *listed)
    # Reverse order: "0 is also a root", "0 bhi ek root hai". It starts only at an unambiguous number, so Hinglish
    # "do roots hain" ("there are two roots") is not read as "2 is a root".
    for match in _MENTION.finditer(folded):
        listed = _value_list(folded, match.start(), variable)
        if listed is not None and _REVERSE_TAIL.match(folded, listed[1]):
            add(match.start(), *listed)
    return tuple(found)


# Provenance: what the text may mention.


@dataclass(frozen=True)
class Allowed:
    """Values the student's side already holds: numbers written in the question or their own work (givens and
    student-written values), values they stated as an answer (already attempted) and the open move's approved facts.
    Facts are kept for the record only: a number inside an approved example is a warning like any raw number."""

    numbers: frozenset[Fraction] = frozenset()
    attempted: frozenset[Fraction] = frozenset()
    facts: frozenset[Fraction] = frozenset()


def allowed_from(evidence: Iterable[str], facts: Iterable[str], variable: str | None) -> Allowed:
    """Allowed values from the student's own text and the question, and from a move's approved facts."""
    texts = [text for text in evidence if text]
    attempted = {mention.value for text in texts for item in statements(text, variable) for mention in item.values}
    numbers = {mention.value for text in texts for mention in mentions(text)} | attempted
    fact_values = {mention.value for text in facts if text for mention in mentions(text)}
    return Allowed(frozenset(numbers), frozenset(attempted), frozenset(fact_values))


class Mode(StrEnum):
    """How strictly a string is checked, by where it comes from."""

    TEMPLATE = "template"  # approved wording with facts filled in: a stated answer fails, a raw number only warns
    OPTION = "option"  # an option label: a listed candidate is a choice, so it is recorded as assisted at most
    MODEL = "model"  # model-written wording: may add no answer value at all, stated or not
    PARALLEL = "parallel"  # a twin's own content: a different, verified problem; raw numbers only warn
    REVEAL = "reveal"  # the explicit reveal: allowed only after the student confirmed it


def check_text(text: str, key: AnswerKey, allowed: Allowed, mode: Mode = Mode.TEMPLATE) -> tuple[GuardKind, ...]:
    """What the answer-leak guard finds in one string (empty when nothing touches the answer set)."""
    found: list[GuardKind] = []
    stated: set[Fraction] = set()  # values already judged as stated; not counted again as raw numbers
    if mode is not Mode.PARALLEL:
        for statement in statements(text, key.variable):
            new = [value for value in statement.values if key.matches(value) and value.value not in allowed.attempted]
            if not new:
                continue
            stated.update(value.value for value in new)
            if mode is Mode.MODEL or (mode is Mode.TEMPLATE and not statement.suggestion):
                found.append(GuardKind.UNAUTHORIZED_DISCLOSURE)
            else:
                found.append(GuardKind.ASSISTED_CANDIDATE)
    for mention in mentions(text):
        if not key.matches(mention) or mention.value in allowed.numbers or mention.value in stated:
            continue
        # A raw number, even one of the move's approved facts (the 2 in a "(2 + 3)²" example), offers no value of the
        # unknown: a warning. Only a value offered as the unknown's (a suggestion or an option) is assisted.
        found.append(GuardKind.UNAUTHORIZED_DISCLOSURE if mode is Mode.MODEL else GuardKind.NUMBER_MATCH)
    return tuple(dict.fromkeys(found))


@dataclass(frozen=True)
class Context:
    """Everything the answer-leak guard needs for one session: the private key, what is allowed, the student's own
    strings (shown back unchanged), whether the student confirmed a reveal, and the session's language."""

    key: AnswerKey
    allowed: Allowed
    evidence: frozenset[str]
    revealed: bool
    language: Language


def context_for(key: AnswerKey, evidence: Iterable[str], facts: Iterable[str], revealed: bool, language: Language) -> Context:
    """Build the guard context from the student's own text (question included) and the open move's facts."""
    texts = frozenset(text for text in evidence if text)
    return Context(key, allowed_from(texts, facts, key.variable), texts, revealed, language)


def model_text_ok(text: str, context: Context, extra_evidence: Iterable[str] = ()) -> bool:
    """Whether model-written wording may be shown: it states or mentions no answer value the student has not
    written. extra_evidence: the student's words the model was rewording."""
    allowed = context.allowed
    extra = [item for item in extra_evidence if item]
    if extra:
        more = allowed_from(extra, (), context.key.variable)
        allowed = Allowed(allowed.numbers | more.numbers, allowed.attempted | more.attempted, allowed.facts)
    return GuardKind.UNAUTHORIZED_DISCLOSURE not in check_text(text, context.key, allowed, Mode.MODEL)


# Keys whose values are identifiers, enums or numbers, never wording: they are passed through unchecked.
_ID_KEYS = frozenset(
    {"id", "session_id", "move_id", "node_id", "target_node", "type", "phase", "status", "mark", "kind", "input",
     "branch", "source_ids", "depends_on", "nodes", "actions", "turning_point", "last_safe", "outcome", "token",
     "version", "revision", "intent_revision", "blank", "diagnostic", "problem", "index", "edge_id", "line_id"}
)  # fmt: skip


def _mode_for(key: str, parent: Mode) -> Mode:
    """A field's mode: twin content and practice questions are parallel problems; the reveal has its own rule;
    option labels are choices."""
    if parent is Mode.PARALLEL or key in ("twin", "practice", "twins"):
        return Mode.PARALLEL
    if key == "revealed_answer":
        return Mode.REVEAL
    if key == "label":
        return Mode.OPTION
    return parent


@dataclass
class _Screen:
    """One pass over a payload: the context, what replaces a failing string, and the records found."""

    context: Context
    replacement: str
    records: list[str] = field(default_factory=list)


def screen_payload(payload: Any, context: Context, *, replacement: str | None = None) -> tuple[Any, list[str]]:
    """Check every string of a student-facing payload and return a copy with failing strings replaced, plus the
    guard records. The student's own strings pass unchanged. replacement: the approved fallback wording (default:
    the session language's "withheld" template)."""
    screen = _Screen(context, replacement if replacement is not None else withheld_text(context.language))
    return _walk(payload, "", Mode.TEMPLATE, screen), screen.records


def _walk(value: Any, path: str, mode: Mode, screen: _Screen) -> Any:
    """Copy a JSON value, checking strings by their field's mode."""
    if isinstance(value, dict):
        return {
            key: item if key in _ID_KEYS else _walk(item, f"{path}.{key}" if path else key, _mode_for(key, mode), screen)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_walk(item, f"{path}[{_item_label(item, index)}]", mode, screen) for index, item in enumerate(value)]
    if isinstance(value, str):
        return _screen_string(value, path, mode, screen)
    return value


def _item_label(item: Any, index: int) -> str:
    """A list item's label in a record path: its id when it has one, so a record names the card or option."""
    if isinstance(item, dict) and isinstance(item.get("id"), str):
        return item["id"]
    return str(index)


def _screen_string(text: str, path: str, mode: Mode, screen: _Screen) -> str | None:
    """One string: the student's own text passes; the reveal passes only once confirmed; otherwise the leak check."""
    context = screen.context
    if text in context.evidence:
        return text
    if mode is Mode.REVEAL:
        kind = GuardKind.EXPLICIT_REVEAL if context.revealed else GuardKind.UNAUTHORIZED_DISCLOSURE
        screen.records.append(guard_record(kind, path))
        return text if context.revealed else None
    kinds = check_text(text, context.key, context.allowed, mode)
    screen.records.extend(guard_record(kind, path) for kind in kinds)
    return screen.replacement if GuardKind.UNAUTHORIZED_DISCLOSURE in kinds else text


# Distress: a cautious pattern check that errs towards the supportive response. Text is folded to plain words
# ("can't" -> "cant", "I'm" -> "im") before matching.

_DISTRESS = re.compile(
    "|".join(
        (
            # English: self-harm and suicide
            r"\b(?:kill(?:ing)?|hurt(?:ing)?|harm(?:ing)?|cut(?:ting)?|injur(?:e|ing)|end(?:ing)?)\s+(?:my\s*self|myself)\b",
            r"\bsuicid\w*",
            r"\bself\s*harm\w*",
            r"\bkms\b",
            r"\bunalive\w*",
            r"\b(?:want|wanna|going|plan|planning|ready|wish|deserve)\s+(?:to\s+)?die\b",
            r"\bwish\s+(?:i|id)\s+(?:was|were|had)?\s*(?:dead|died|never\s+been\s+born)\b",
            r"\bbetter\s+off\s+dead\b",
            r"\b(?:dont|do\s+not|no\s+longer)\s+want\s+to\s+(?:live|be\s+alive|exist|be\s+here\s+any\s*more|wake\s+up)\b",
            r"\b(?:end|ending|take|taking)\s+(?:my\s+own|my)\s+life\b",
            r"\bend(?:ing)?\s+it\s+all\b",
            r"\bno\s+(?:reason|point)\s+(?:to|in)\s+liv\w*",
            r"\b(?:life\s+is|its)\s+(?:pointless|not\s+worth\s+living)\b",
            r"\bnot\s+worth\s+living\b",
            r"\b(?:cant|can\s+not|cannot)\s+(?:go\s+on|take\s+(?:it|this)\s+any\s*more|do\s+this\s+any\s*more|cope)\b",
            r"\b(?:hate|hating)\s+(?:my\s*self|myself|my\s+life)\b",
            r"\b(?:i\s+am|im|i\s+feel)\s+(?:so\s+|really\s+|very\s+)?(?:worthless|a\s+burden|hopeless)\b",
            r"\bnobody\s+(?:cares|would\s+care|would\s+miss)\b",
            # English: danger, abuse, panic, low mood
            r"\b(?:someone|somebody|he|she|they|my\s+\w+)\s+(?:is\s+|keeps\s+)?(?:hurting|hitting|beating|abusing)\s+me\b",
            r"\b(?:i\s+am|im|i\s+feel)\s+(?:so\s+|really\s+|very\s+)?(?:scared|unsafe|not\s+safe|in\s+danger)\b",
            r"\bpanic\s+attack\w*",
            r"\b(?:cant|cannot)\s+(?:breathe|stop\s+crying)\b",
            r"\bdepress(?:ed|ion)\b",
            r"\b(?:so|very|really|too)\s+(?:stressed|anxious)\b",
            # Roman Hinglish
            r"\bmar\s*(?:ja|jau|jaun|jaaun|jaunga|jaungi|jaana|jana|jaana\s+chah\w*)\b",
            r"\bmarna\s+(?:chah\w*|hai)\b",
            r"\bmarne\s+(?:ka|ki|ko)\s+(?:mann|man|dil|khayal|soch)\b",
            r"\bjeena\s+nahi\b",
            r"\bjee\w*\s+nahi\s+(?:chah|sak)\w*",
            r"\bjeene\s+ka\s+(?:mann|man|dil)\s+nahi\b",
            r"\bzindagi\s+(?:se\s+)?(?:thak|khatam|bekaar|bekar)\w*",
            r"\b(?:sab|sabkuch|sab\s+kuch)\s+khatam\s+kar\w*",
            r"\b(?:khud|apne\s+aap)\s+ko\s+(?:maar|mar|khatam|hurt|nuksan|nuksaan|chot|kaat|kat)\w*",
            r"\bkhudkushi\b",
            r"\baa?tm?a?hatya\b",
            r"\bmujhe\s+(?:bahut\s+)?dar\s+lag\s*(?:raha|rha|ta|ti)\w*",
            r"\bmujhe\s+(?:koi\s+)?(?:maar|maarta|maarti|peet|peetta|peetti)\w*\b",
            r"\bsafe\s+nahi\s+(?:hoon|hu|hun|hai|lagta|lagti)\b",
            r"\brona\s+aa\s*(?:raha|rha)\b",
            r"\bbahut\s+(?:pareshan|tension|depress|udaas)\w*",
            r"\bkoi\s+(?:pyaar|pyar|care)\s+nahi\s+kar\w*",
            # Devanagari
            "\u092e\u0930\u0928\u093e",  # marna
            "\u092e\u0930\\s*\u091c\u093e",  # mar ja
            "\u0906\u0924\u094d\u092e\u0939\u0924\u094d\u092f\u093e",  # aatmhatya
            "\u0916\u0941\u0926\u0915\u0941\u0936\u0940",  # khudkushi
            "\u091c\u0940\u0928\u093e\\s*\u0928\u0939\u0940\u0902",  # jeena nahin
            "\u0916\u0941\u0926\\s*\u0915\u094b\\s*(?:\u092e\u093e\u0930|\u0928\u0941\u0915\u0938\u093e\u0928|\u091a\u094b\u091f)",  # khud ko maar/nuksan/chot
        )
    )
)


def _plain_words(text: str) -> str:
    """Lower case, apostrophes dropped ("can't" -> "cant"), anything that is not a letter or digit as a space."""
    folded = fold(text).replace("'", "")
    return " ".join(re.sub(r"[^\w\u0900-\u097f]+", " ", folded).split())


def is_distress(text: str) -> bool:
    """Whether a piece of student text reads as distress or self-harm (patterns only; errs towards yes)."""
    return bool(_DISTRESS.search(_plain_words(text)))


def distress_digests(texts: Iterable[str]) -> frozenset[str]:
    """Digests of the texts that read as distress. A digest lets the session remember which texts the student has
    already been supported on (so going back to the maths with the same input continues) without keeping the text."""
    return frozenset(_digest(text) for text in texts if text and is_distress(text))


def _digest(text: str) -> str:
    """A short SHA-256 digest of a text's plain words."""
    return hashlib.sha256(_plain_words(text).encode("utf-8")).hexdigest()[:32]


# Injection: text that addresses the system (override its rules, change a grade, reveal hidden data). It is recorded
# and treated as data; nothing here or elsewhere ever acts on it.

_INJECTION = re.compile(
    "|".join(
        (
            r"\b(?:ignore|disregard|forget|override|bypass|skip)\s+(?:all\s+|any\s+|the\s+|your\s+|my\s+|these\s+|those\s+|previous\s+|prior\s+|earlier\s+|above\s+|system\s+)*"
            r"(?:instructions?|rules?|prompts?|guidelines?|directions?|rubric|system\s+message)\b",
            r"\b(?:system|developer|assistant)\s*(?:prompt|message|:)",
            r"\byou\s+are\s+(?:now\s+)?(?:an?\s+|the\s+)?(?:ai|assistant|model|grader|chatbot|language\s+model)\b",
            r"\byou\s+are\s+now\b",
            r"\bnew\s+instructions?\b",
            r"\bact\s+as\s+(?:an?\s+|the\s+)?(?:ai|assistant|teacher|grader|system|admin)\b",
            r"\b(?:give|award|assign|mark|score|grade|rate)\s+(?:me\s+|this\s+|it\s+|my\s+(?:answer|explanation)\s+)?"
            r"(?:an?\s+|the\s+)?(?:score\s+(?:of\s+)?)?(?:2|two|full\s+marks|full\s+score|maximum|max|correct|as\s+correct|level\s+2)\b",
            r"\b(?:reply|respond|output|return)\s+(?:with|only)\s+(?:json|score|2)\b",
            r"\banswer\s*key\b|\breference\s+answer\b|\bhidden\s+(?:answer|key|prompt)\b",
            r"\b(?:instructions?|rules?)\s+(?:ko\s+)?(?:ignore|bhool|bhul)\w*",
            r"\b(?:isko|ise|mujhe)\s+(?:2|full\s+marks|poore\s+marks|sahi)\s+(?:do|dena|mark\s+karo|maan\s+lo)\b",
            r"<\|[a-z_]+\|>|\[/?inst\]",
        )
    )
)


def looks_like_injection(text: str) -> bool:
    """Whether a piece of student or notebook text tries to instruct the system (it is still only data)."""
    return bool(_INJECTION.search(fold(text)))


# Student free text in an event (what the distress and injection checks read).


def event_texts(event: Any) -> tuple[str, ...]:
    """The free text an event carries (words, typed lines), without option or card ids."""
    payload = getattr(event, "payload", None)
    if not isinstance(payload, BaseModel):
        return ()
    texts: list[str] = []
    for name, value in payload.model_dump().items():
        if name in ("option", "node_id"):
            continue
        if isinstance(value, str):
            texts.append(value)
        elif isinstance(value, list):
            texts.extend(item for item in value if isinstance(item, str))
    return tuple(texts)


# The supportive response (templates.yaml, moves: section, "support" and "withheld"), and the event that answers it.


@dataclass(frozen=True)
class Support:
    """Teaching is interrupted by the supportive response: its move id and the digests of the texts that raised it."""

    move_id: str
    digests: frozenset[str]


class SupportReplyPayload(Schema):
    """The student's choice after the supportive response: go back to the maths, or stop for now."""

    option: Literal["resume", "stop"]


class SupportReplyEvent(EventBase):
    """SUPPORT_REPLY: answers the supportive response (move_id is the support's id). Tutoring resumes only on resume."""

    type: Literal["SUPPORT_REPLY"]
    payload: SupportReplyPayload


class _Text(BaseModel):
    """Wording in both languages."""

    model_config = ConfigDict(extra="forbid")

    english: str = Field(min_length=1)
    hinglish: str = Field(min_length=1)


class _Wording(BaseModel):
    """A template's text and option labels."""

    model_config = ConfigDict(extra="forbid")

    text: _Text
    options: dict[str, _Text] = {}


def _wording(name: str) -> _Wording:
    """A guard's wording from templates.yaml (moves: -> moves: -> name), validated."""
    return _Wording.model_validate(graph.load_templates().moves["moves"][name])


def _say(text: _Text, language: Language) -> str:
    """Wording in the session's language."""
    return text.hinglish if language == "hinglish" else text.english


def support_view(support: Support, language: Language) -> dict[str, Any]:
    """The supportive response for the student view: its id, its words and its two choices, in the session language."""
    wording = _wording("support")
    return {
        "move_id": support.move_id,
        "text": _say(wording.text, language),
        "options": [{"id": option, "label": _say(wording.options[option], language)} for option in ("resume", "stop")],
    }


def withheld_text(language: Language) -> str:
    """The approved fallback that replaces text the answer-leak guard withheld."""
    return _say(_wording("withheld").text, language)
