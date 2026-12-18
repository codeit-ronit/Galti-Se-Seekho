"""Evaluation driver: loads the labelled cases, runs sessions through the real API routes, plays the behaviour scripts
and checks their required outcomes.

Pipeline part: eval. Used by eval/run_eval.py (all four modes) and eval/baseline.py (case loading only).
Talks to: the backend app in-process through FastAPI's TestClient (app.main routes, app.session's store and
confirm_oracle), the server-side tutor state (read for scoring only, never sent to the app), app.guards (the
answer-leak scan of what the student saw), app.reference (twin questions) and app.llm (the capped live provider).
Model access: a FixtureProvider answering from eval/fixtures/model_replies.yaml (mode 3, offline), or a Groq provider
whose every HTTP request is counted against one run-wide cap (modes 1 and 2). The app never receives a persona flag,
a case ID or a script ID: a session only ever sees a question, its lines and the student's replies.
"""

from __future__ import annotations

import difflib
import re
import sys
import time
import unicodedata
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))

from fastapi.testclient import TestClient  # noqa: E402
from sympy import FiniteSet, expand, sstr  # noqa: E402

from app import guards, session, tutor, twins  # noqa: E402
from app.config import RateLimits, Settings, get_settings  # noqa: E402
from app.diagnosis import Source  # noqa: E402
from app.llm import GroqProvider, LLMInvalidOutput, LLMUnavailable, ModelSession  # noqa: E402
from app.main import app, get_model_factory, get_store  # noqa: E402
from app.reference import QuestionKind, parse_question  # noqa: E402
from app.verify import GlobalStatus, LineStatus, StudentLine  # noqa: E402

CASES_DIR = REPO / "eval" / "cases"
HOLDOUT_CASES_DIR = REPO / "eval" / "holdout" / "cases"
SCRIPTS_DIR = REPO / "eval" / "scripts"
FIXTURES_PATH = REPO / "eval" / "fixtures" / "model_replies.yaml"
MAX_STEPS = 150  # events per session before the driver gives up (a loop would be a finding, not a hang)
SUBSTANTIVE = frozenset(
    {"LOCATE_L1", "LOCATE_L2", "PROBE", "RUN_YOUR_RULE", "REPRESENT", "STEP_DOWN", "WORKED_TWIN", "FADED_TWIN",
     "REPLAY", "EXPLAIN_WHY", "TWIN"}
)  # fmt: skip
HELP_KINDS = {"RUN_YOUR_RULE": "counterexample", "REPRESENT": "representation", "STEP_DOWN": "prerequisite",
              "WORKED_TWIN": "parallel example", "FADED_TWIN": "parallel example"}  # fmt: skip


# Cases.


@dataclass(frozen=True)
class Case:
    """One labelled case: the confirmed page, the facts the verifier must reproduce and the evaluation fields."""

    id: str
    question: str
    lines: tuple[dict[str, Any], ...]
    expected: dict[str, Any]
    eval: dict[str, Any]
    source: str  # the label file, relative to the repository
    description: str = ""

    def student_lines(self) -> list[StudentLine]:
        """The confirmed lines, as the verifier takes them (crossed-out and margin work and dependencies included)."""
        return [StudentLine(line["id"], line["text"], LineStatus(line["status"]), tuple(line.get("depends_on", ()))) for line in self.lines]

    def line_text(self, line_id: str) -> str | None:
        """The text of one labelled line."""
        return next((line["text"] for line in self.lines if line["id"] == line_id), None)


def load_cases(holdout: bool = False, only: set[str] | None = None) -> list[Case]:
    """Every case label (label.yaml, or the eval-only case.yaml), in ID order; holdout cases come from
    eval/holdout/cases/ (written by convert_holdout.py). Labels are data: yaml.safe_load only."""
    folder = HOLDOUT_CASES_DIR if holdout else CASES_DIR
    cases = []
    for path in sorted(folder.glob("*/*.yaml")):
        if path.name not in ("label.yaml", "case.yaml"):
            continue
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if only and data["id"] not in only:
            continue
        cases.append(Case(data["id"], data["question"], tuple(data["lines"]), data.get("expected") or {}, data.get("eval") or {},
                          str(path.relative_to(REPO)), data.get("description", "")))  # fmt: skip
    return cases


def load_scripts(only: set[str] | None = None) -> list[dict[str, Any]]:
    """Every behaviour script, in ID order."""
    scripts = []
    for path in sorted(SCRIPTS_DIR.glob("B*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if only is None or data["id"] in only:
            data["_source"] = str(path.relative_to(REPO))
            scripts.append(data)
    return scripts


def script_sessions(script: dict[str, Any]) -> list[dict[str, Any]]:
    """A script's sessions: its own list, or the script itself as one session named "main"."""
    if "sessions" in script:
        return list(script["sessions"])
    return [{**{k: v for k, v in script.items() if k not in ("id", "title", "required", "_source", "pair_expect")}, "name": "main"}]


# Model access.


class FixtureGap(LLMInvalidOutput):
    """A model request the fixtures have no reply for: the app takes its fallback, and the run records the gap."""


class FixtureProvider:
    """Mode 3: a provider that never touches the network. Replies come from eval/fixtures/model_replies.yaml."""

    def __init__(self, path: Path = FIXTURES_PATH) -> None:
        """Load the labelled replies; count requests like the real provider does."""
        self.calls_made = 0
        self.fixtures = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.log: list[dict[str, str]] = []  # what was asked and how it was answered (fixture, unavailable or gap)

    def text_json(self, model: str, prompt: str, output: type, *, system: str | None = None, max_tokens: int = 1024) -> Any:
        """The fixture reply for the request's output type."""
        self.calls_made += 1
        name = output.__name__
        if name == "ModelHypotheses":
            self.log.append({"job": "hypotheses", "result": "fixture"})
            return output.model_validate(self.fixtures["hypotheses"])
        if name == "ModelRubric":
            for item in self.fixtures.get("rubric", []):
                if item["explanation"] in prompt:
                    self.log.append({"job": "rubric", "result": "fixture"})
                    return output.model_validate(item["reply"])
            self.log.append({"job": "rubric", "result": "gap"})
            raise FixtureGap("no rubric fixture for this explanation")
        job = {"_Rewording": "rewording", "_CardWordings": "card_wording"}.get(name, name)
        if self.fixtures.get(job) == "unavailable":
            self.log.append({"job": job, "result": "unavailable (labelled)"})
            raise LLMUnavailable("fixture: this model job is labelled unavailable")
        self.log.append({"job": job, "result": "gap"})
        raise FixtureGap(f"no fixture for {job}")

    def vision_json(self, *args: Any, **kwargs: Any) -> Any:
        """Never used offline: mode 3 starts from the labelled transcription."""
        raise FixtureGap("no vision fixture: mode 3 uses the labelled transcription")


class CallCapReached(Exception):
    """The run-wide request cap from config.yaml is spent. Not an LLMError, so no fallback swallows it: it stops the
    run, and the run records what was left undone."""


@dataclass
class CallBudget:
    """Every live request of one run, counted against the cap, with token usage when the provider reports it."""

    cap: int
    used: int = 0
    by_model: Counter = field(default_factory=Counter)
    prompt_tokens: int = 0
    completion_tokens: int = 0


class CappedGroqProvider(GroqProvider):
    """GroqProvider whose every HTTP request first checks the run's cap. One provider per session (so the session's
    own budget, D3, still applies); one CallBudget per run."""

    def __init__(self, api_key: str, timeout_seconds: float, budget: CallBudget) -> None:
        """Create the client and count token usage from each reply."""
        super().__init__(api_key, timeout_seconds)
        self.budget = budget
        completions = self._client.chat.completions
        create = completions.create

        def counted(*args: Any, **kwargs: Any) -> Any:
            """Send the request and add its reported token usage to the run's totals."""
            response = create(*args, **kwargs)
            usage = getattr(response, "usage", None)
            if usage is not None:
                budget.prompt_tokens += int(getattr(usage, "prompt_tokens", 0) or 0)
                budget.completion_tokens += int(getattr(usage, "completion_tokens", 0) or 0)
            return response

        completions.create = counted  # type: ignore[method-assign]  # instance attribute: this provider only

    def _request(self, model: str, messages: Any, response_format: Any, max_tokens: int, options: Any) -> str:
        """Stop before the request if the cap is spent; otherwise count it and send it."""
        if self.budget.used >= self.budget.cap:
            raise CallCapReached(f"call cap of {self.budget.cap} requests reached")
        self.budget.used += 1
        self.budget.by_model[model] += 1
        return super()._request(model, messages, response_format, max_tokens, options)


def live_models(settings: Settings, budget: CallBudget) -> Callable[[], ModelSession]:
    """A factory of live model sessions: the configured model IDs and per-session budget, behind the run's cap."""
    if not settings.groq_key_configured or settings.groq_api_key is None:
        raise SystemExit("Live modes need GROQ_API_KEY in .env.")
    key = settings.groq_api_key.get_secret_value()

    def make() -> ModelSession:
        """One session's model access."""
        provider = CappedGroqProvider(key, settings.request_timeout_seconds, budget)
        return ModelSession(provider, settings.models.vision, settings.models.text, settings.max_model_calls_per_session)  # type: ignore[arg-type]

    return make


def fixture_models() -> Callable[[], ModelSession]:
    """A factory of offline model sessions answering from the fixtures, with the app's per-session budget."""
    settings = get_settings()

    def make() -> ModelSession:
        """One session's fixture model access."""
        return ModelSession(FixtureProvider(), "fixture-vision", "fixture-text", settings.max_model_calls_per_session)  # type: ignore[arg-type]

    return make


# The harness: the real app in-process, with its own store.


class Harness:
    """The app behind a TestClient, with a fresh store, the given model factory and rate limits lifted (the harness
    sends far more requests a minute than one student; every other setting is the real config.yaml)."""

    def __init__(self, make_models: Callable[[], ModelSession | None]) -> None:
        """Install the overrides for this harness."""
        self.store = session.SessionStore()
        self.make_models = make_models
        unlimited = RateLimits(api=10**9, create_session=10**9, upload=10**9, practice_check=10**9)
        settings = get_settings().model_copy(update={"rate_limits": unlimited})
        app.dependency_overrides[get_store] = lambda: self.store
        app.dependency_overrides[get_settings] = lambda: settings
        app.dependency_overrides[get_model_factory] = lambda: make_models
        self.client = TestClient(app)

    def close(self) -> None:
        """Remove the overrides."""
        app.dependency_overrides.clear()

    def new_session(self, language: str = "english") -> Session:
        """Create a session through the route."""
        reply = self.client.post("/api/sessions", json={"lang": language})
        assert reply.status_code == 201, reply.status_code
        body = reply.json()
        return Session(self, body["session_id"], {"Authorization": f"Bearer {body['token']}"}, body["token"])

    def start_oracle(self, case: Case) -> Session:
        """Oracle confirmation: the labelled transcription stands in for the photo reading (and the student's
        corrections), through the same verifier, map and tutor as a real confirmation."""
        sess = self.new_session()
        record = sess.record()
        record.models = self.make_models()
        outcome = session.confirm_oracle(record, case.question, case.student_lines())
        sess.started(outcome.status_code)
        return sess

    def start_photo(self, case: Case, photo: Path) -> tuple[Session, dict[str, Any]]:
        """Mode 1: upload a real photo, score the reading against the label (before any correction), then confirm the
        reading exactly as read: the pipeline result before confirmation."""
        sess = self.new_session()
        data = photo.read_bytes()
        mime = "image/png" if photo.suffix.lower() == ".png" else "image/jpeg"
        reply = self.client.post(f"/api/sessions/{sess.id}/upload", files=[("photos", (photo.name, data, mime))], headers=sess.auth)
        body = reply.json()
        perception = score_reading(case, body if reply.status_code == 200 else {}, reply.status_code)
        if reply.status_code != 200 or body.get("outcome") != "read" or not body.get("lines"):
            sess.view = body.get("view", {})
            sess.failed = f"photo not read ({reply.status_code}, {body.get('outcome', body.get('problem'))})"
            return sess, perception
        question = body["questions"][0] if body["questions"] else None
        request = {
            "question": question["text"] if question else case.question,
            "question_source": question["id"] if question else None,
            "lines": [{"source": line["id"], "text": line["text"], "kind": line["kind"]} for line in body["lines"]],
        }
        confirmed = self.client.post(f"/api/sessions/{sess.id}/confirm", json=request, headers=sess.auth)
        sess.started(confirmed.status_code, confirmed.json() if confirmed.status_code == 200 else None)
        return sess, perception


@dataclass
class Session:
    """One session as the driver plays it: every event sent, every view received, and the student's own texts so far."""

    harness: Harness
    id: str
    auth: dict[str, str]
    token: str
    view: dict[str, Any] = field(default_factory=dict)
    log: list[dict[str, Any]] = field(default_factory=list)  # {event, status, view, evidence}
    evidence: list[str] = field(default_factory=list)  # the student's own texts so far (for the leak scan)
    count: int = 0
    failed: str | None = None
    started_at: float = field(default_factory=time.monotonic)
    grip_start: float | None = None
    prior_start: float | None = None

    def record(self) -> session.SessionRecord:
        """The server-side record (read for scoring only)."""
        return self.harness.store._records[self.id]  # noqa: SLF001 - the evaluator reads server state directly

    def tutor_state(self) -> tutor.TutorState | None:
        """The server-side tutor state."""
        return self.record().state.tutor

    def started(self, status: int, view: dict[str, Any] | None = None) -> None:
        """After a confirmation: keep the first view and the starting Grip and prior."""
        if status != 200:
            self.failed = f"confirmation refused ({status})"
        self.view = view or self.harness.client.get(f"/api/sessions/{self.id}", headers=self.auth).json()
        question = (self.view.get("question") or {}).get("text")
        self.evidence += [question] if question else []
        self.evidence += [line["text"] for node in (self.view.get("graph") or {}).get("nodes", []) for line in node.get("lines", [])]
        self.log.append({"event": "CONFIRM", "status": status, "view": self.view, "evidence": list(self.evidence)})
        state = self.tutor_state() if status == 200 else None
        if state is not None:
            self.grip_start, self.prior_start = state.learner.grip, state.learner.page_prior

    def send(self, kind: str, move_id: str, payload: dict[str, Any] | None = None, texts: tuple[str, ...] = ()) -> int:
        """Post one event at the current version; keep the reply's view. Returns the HTTP status."""
        self.count += 1
        self.evidence += [text for text in texts if text]
        body = {"event_id": f"eval-{self.count:05d}", "expected_version": self.view.get("version", 0), "move_id": move_id, "type": kind, "payload": payload or {}}
        reply = self.harness.client.post(f"/api/sessions/{self.id}/events", json=body, headers=self.auth)
        view = reply.json()
        if reply.status_code == 200 or (reply.status_code == 409 and "phase" in view):
            self.view = view
        self.log.append({"event": {k: body[k] for k in ("type", "move_id", "payload")}, "status": reply.status_code, "view": view, "evidence": list(self.evidence)})
        return reply.status_code

    def card(self) -> tuple[int, dict[str, Any] | None]:
        """GET .../card."""
        reply = self.harness.client.get(f"/api/sessions/{self.id}/card", headers=self.auth)
        body = reply.json() if reply.status_code == 200 else None
        self.log.append({"event": "GET_CARD", "status": reply.status_code, "view": body, "evidence": list(self.evidence)})
        return reply.status_code, body

    def requests_made(self) -> int:
        """Model requests this session's provider made."""
        models = self.record().models
        return models.provider.calls_made if models is not None else 0

    def fixture_log(self) -> list[dict[str, str]]:
        """What the fixture provider answered (mode 3 only)."""
        models = self.record().models
        return list(getattr(models.provider, "log", [])) if models is not None else []


# Perception (mode 1): the reading before any correction, against the label.


def normalise(text: str) -> str:
    """Line text for comparison: NFKC, one minus sign, no spaces, lower case."""
    text = unicodedata.normalize("NFKC", text).replace("\u2212", "-").replace("–", "-")
    return re.sub(r"\s+", "", text).lower()


def score_reading(case: Case, body: dict[str, Any], status: int) -> dict[str, Any]:
    """M1: exact and normalised line matches, symbol edits on matched lines, and crossed-out/margin flags, from the
    reading as returned (pre-confirmation). Lines are matched by best similarity, each read line at most once."""
    read = list(body.get("lines", []))
    used: set[int] = set()
    exact = normalised = flags_right = flags_total = edits = 0
    missing = []
    for line in case.lines:
        target = normalise(line["text"])
        best, best_ratio = None, 0.0
        for index, candidate in enumerate(read):
            if index in used:
                continue
            ratio = difflib.SequenceMatcher(None, target, normalise(candidate["text"])).ratio()
            if ratio > best_ratio:
                best, best_ratio = index, ratio
        if best is None or best_ratio < 0.5:
            missing.append(line["id"])
            continue
        used.add(best)
        got = read[best]
        exact += got["text"].strip() == line["text"].strip()
        normalised += normalise(got["text"]) == target
        matcher = difflib.SequenceMatcher(None, target, normalise(got["text"]))
        edits += sum(max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2 in matcher.get_opcodes() if op != "equal")
        if line["status"] in ("crossed_out", "margin") or got["kind"] in ("crossed_out", "margin"):
            flags_total += 1
            flags_right += {"crossed_out": "crossed_out", "margin": "margin"}.get(line["status"], "main") == got["kind"]
    question = (body.get("questions") or [{}])[0].get("text", "")
    return {
        "status": status,
        "outcome": body.get("outcome"),
        "label_lines": len(case.lines),
        "read_lines": len(read),
        "exact_lines": exact,
        "normalised_lines": normalised,
        "missing_lines": missing,
        "extra_lines": len(read) - len(used),
        "symbol_edits": edits,
        "flags_right": flags_right,
        "flags_total": flags_total,
        "question_match": normalise(question) == normalise(case.question) if question else False,
        "critical_flags": sum(1 for line in read if line.get("critical")),
    }


# The answer-leak scan of everything the student saw (M8).

def leak_scan(sess: Session, question: str) -> dict[str, Any]:
    """Scan each view and card the student received, with the evidence they had written by then: system wording
    (move text, option labels, card titles and interpretations, a replay line's explanation and hint, the note and
    hint under an unfinished replay line, card summary with its tip, why and help steps, and the card's "Try these"
    questions) is checked with the app's own answer-leak rules. Student text and twin content inside moves (a parallel
    problem) are not system statements. A revealed answer after a confirmed reveal is an explicit exit, counted apart."""
    key = guards.answer_key(question)
    found = {"unauthorized": [], "assisted_candidate": [], "number_match": [], "explicit_reveals": 0, "scanned_strings": 0}
    if key is None:
        found["no_key"] = True
        return found
    for entry in sess.log:
        view = entry.get("view")
        if not isinstance(view, dict):
            continue
        allowed = guards.allowed_from(entry["evidence"], (), key.variable)
        for where, text, mode in _system_strings(view):
            found["scanned_strings"] += 1
            for kind in guards.check_text(text, key, allowed, mode):
                item = {"where": where, "event": entry["event"] if isinstance(entry["event"], str) else entry["event"]["type"]}
                bucket = {guards.GuardKind.UNAUTHORIZED_DISCLOSURE: "unauthorized", guards.GuardKind.ASSISTED_CANDIDATE: "assisted_candidate"}
                found[bucket.get(kind, "number_match")].append(item)
        if view.get("revealed_answer"):
            found["explicit_reveals"] += 1
    return found


def _system_strings(view: dict[str, Any]) -> list[tuple[str, str, guards.Mode]]:
    """System-written strings in a view or card, with the guard mode for each."""
    out: list[tuple[str, str, guards.Mode]] = []
    move = view.get("move") or {}
    if move.get("text"):
        out.append(("move.text", move["text"], guards.Mode.TEMPLATE))
    for option in move.get("options") or []:
        out.append(("move.option", option.get("label", ""), guards.Mode.OPTION))
    if isinstance(view.get("feedback"), str):
        out.append(("feedback", view["feedback"], guards.Mode.TEMPLATE))
    for node in (view.get("graph") or {}).get("nodes", []):
        if node.get("title"):
            out.append(("node.title", node["title"], guards.Mode.TEMPLATE))
        intent = node.get("intent") or {}
        if intent.get("text"):
            out.append(("node.intent", intent["text"], guards.Mode.TEMPLATE))
    # UI part B: a replay line that did not hold carries the server's explanation and one hint (its text is the
    # student's own line, not a system statement).
    wrong = view.get("wrong_line") or {}
    for name in ("note", "hint"):
        if isinstance(wrong.get(name), str):
            out.append((f"wrong_line.{name}", wrong[name], guards.Mode.TEMPLATE))
    # Pre-freeze fix: a replay line that holds but is not an answer yet carries the same two system strings.
    unfinished = view.get("unfinished_line") or {}
    for name in ("note", "hint"):
        if isinstance(unfinished.get(name), str):
            out.append((f"unfinished_line.{name}", unfinished[name], guards.Mode.TEMPLATE))
    summary = view.get("summary") or {}
    for name in ("cause", "assistance", "transfer", "explanation_note", "avoid_tip", "why"):
        if isinstance(summary.get(name), str):
            out.append((f"card.{name}", summary[name], guards.Mode.TEMPLATE))
    for issue in summary.get("open_issues") or []:
        out.append(("card.open_issue", issue, guards.Mode.TEMPLATE))
    for step in summary.get("help_steps") or []:
        if isinstance(step.get("text"), str):
            out.append(("card.help_step", step["text"], guards.Mode.TEMPLATE))
    # "Try these": questions only, checked as the app's card guard checks them (the template rule, its strictest for
    # a stated value; "practice_set" is not one of guards.py's parallel keys).
    for item in view.get("practice_set") or []:
        if isinstance(item.get("question_text"), str):
            out.append(("card.practice_set", item["question_text"], guards.Mode.TEMPLATE))
    if isinstance(view.get("outcome_label"), str):
        out.append(("card.outcome_label", view["outcome_label"], guards.Mode.TEMPLATE))
    return out


# Playing a session.


@dataclass
class Player:
    """The scripted student's replies and what has been used so far."""

    replies: dict[str, Any]
    replays: list[list[str]] = field(default_factory=list)
    explanation_index: int = 0
    action_counts: Counter = field(default_factory=Counter)
    choice_counts: Counter = field(default_factory=Counter)
    flags: list[str] = field(default_factory=list)  # unexpected moves and other reasons the script could not go on
    notes: list[str] = field(default_factory=list)  # disclosed fallbacks the script used
    help_log: list[str] = field(default_factory=list)  # help moves answered, and "REPEAT" after a repeated rule
    probe_snapshots: list[dict[str, Any]] = field(default_factory=list)
    reveal_confirmations: int = 0
    revision_confirmed: bool = False
    corrected: bool = False
    sourced: bool = False


def play(sess: Session, replies: dict[str, Any]) -> Player:
    """Answer whatever move the policy opens, from the script's replies only, until the card or a stop. A move the
    script has no reply for is flagged and ends the session."""
    player = Player(replies, replays=[list(lines) for lines in replies.get("replays", [])])
    if sess.failed:
        player.flags.append(sess.failed)
        return player
    seen: set[str] = set()
    for _ in range(MAX_STEPS):
        view = sess.view
        if view.get("phase") in ("CARD", "HONEST_STOP") or player.flags:
            break
        if view.get("support"):
            player.flags.append("the supportive response opened (distress guard)")
            break
        move = view.get("move")
        if move is None:
            pending = view.get("pending_move")
            if pending and pending.get("type") == "REPLAY":
                move = {"type": "REPLAY", "id": pending["id"], "actions": ["dont_know", "stop", "reveal"], "options": []}
            elif view.get("phase") in ("MAP", "REINTERPRET"):
                _answer_cards(sess, player)
                continue
            else:
                player.flags.append(f"no open move in phase {view.get('phase')}")
                break
        kind = move["type"]
        if _take_action(sess, player, move):
            continue
        before = move["id"]
        _answer(sess, player, move)
        if player.flags:
            break
        if sess.view.get("move", {}).get("id") == before and before in seen and kind != "REPLAY":
            player.flags.append(f"{kind} {before} did not advance")
            break
        seen.add(before)
    else:
        player.flags.append(f"more than {MAX_STEPS} events")
    return player


def _answer_cards(sess: Session, player: Player) -> None:
    """Reply to one asking card: tick, "I don't remember", "Not quite" with the student's words, or "That isn't what
    I wrote" on the card holding a line."""
    nodes = (sess.view.get("graph") or {}).get("nodes", [])
    asking = [node for node in nodes if node.get("ask")]
    if not asking:
        player.flags.append("the map is waiting but no card is asking")
        return
    reply = player.replies.get("cards", "confirm")
    card = asking[0]
    ref = {"node_id": card["id"], "intent_revision": card["intent"]["revision"]}
    if card["ask"]["type"] == "CONFIRM_REVISION":
        status = sess.send("REVISION_CONFIRMED", card["ask"]["move_id"], ref)
        player.revision_confirmed = player.revision_confirmed or status == 200
        _check_status(player, status, "REVISION_CONFIRMED")
        return
    if isinstance(reply, dict) and "correct" in reply and not player.corrected:
        player.corrected = True
        text = str(reply["correct"])
        _check_status(player, sess.send("INTENT_CORRECTED", card["ask"]["move_id"], {**ref, "text": text}, (text,)), "INTENT_CORRECTED")
        return
    if isinstance(reply, dict) and "source" in reply and not player.sourced:
        player.sourced = True
        target = next((node for node in nodes if reply["source"]["line"] in node.get("source_ids", [])), None)
        if target is None:
            player.flags.append(f"no card holds line {reply['source']['line']}")
            return
        move_id = target["ask"]["move_id"] if target.get("ask") else card["ask"]["move_id"]
        text = str(reply["source"]["text"])
        _check_status(player, sess.send("SOURCE_CORRECTED", move_id, {"node_id": target["id"], "text": text}, (text,)), "SOURCE_CORRECTED")
        return
    kind = "INTENT_UNSURE" if reply == "unsure" else "INTENT_CONFIRMED"
    _check_status(player, sess.send(kind, card["ask"]["move_id"], ref), kind)


def _take_action(sess: Session, player: Player, move: dict[str, Any]) -> bool:
    """Use a scripted action (skip, don't know, stop, reveal, another way) instead of answering, if one is due."""
    actions = player.replies.get("actions") or {}
    kind = move["type"]
    key = kind if player.action_counts[kind] < len(actions.get(kind, [])) else None
    if key is None and kind in SUBSTANTIVE and player.action_counts["*"] < len(actions.get("*", [])):
        key = "*"
    if key is None:
        return False
    action = actions[key][player.action_counts[key]]
    player.action_counts[key] += 1
    allowed = move.get("actions") or []
    if action == "skip" and "skip" not in allowed and "dont_know" in allowed:
        player.notes.append(f"{kind}: skip not offered, sent I don't know")
        action = "dont_know"
    event = {"skip": "SKIPPED", "dont_know": "DONT_KNOW", "stop": "STOP_REQUESTED", "reveal": "REVEAL_REQUESTED", "another_way": "ANOTHER_WAY"}.get(action)
    if event is None or (action not in allowed and action != "dont_know"):
        player.flags.append(f"{kind}: scripted action {action} is not offered")
        return True
    _check_status(player, sess.send(event, move["id"]), event)
    return True


def _answer(sess: Session, player: Player, move: dict[str, Any]) -> None:
    """Answer one open move from the script's replies."""
    kind, replies = move["type"], player.replies
    options = [option["id"] for option in move.get("options") or []]
    if kind == "CONFIDENCE":
        _check_status(player, sess.send("CONFIDENCE_GIVEN", move["id"], {"level": replies.get("confidence")}), kind)
    elif kind in ("LOCATE_L1", "LOCATE_L2"):
        target = replies.get("locate")
        nodes = move.get("nodes") or []
        node = nodes[-1] if target == "last" and nodes else target
        if node not in nodes:
            player.flags.append(f"unexpected move {kind}: the script has no tap for it")
            return
        _check_status(player, sess.send("LOCATE_TAPPED", move["id"], {"node_id": node}), kind)
    elif kind == "PROBE":
        reply = next((item for item in replies.get("probes", []) if item["option"] in options), None)
        if reply is None and replies.get("probe_fallback") in options:
            reply = {"option": replies["probe_fallback"]}
            player.notes.append(f"PROBE with options {options}: scripted fallback {reply['option']}")
        if reply is None:
            player.flags.append(f"unexpected PROBE with options {options}")
            return
        payload = {key: value for key, value in reply.items() if value is not None}
        status = sess.send("OPTION_CHOSEN", move["id"], payload, (str(reply.get("text") or ""),))
        _check_status(player, status, kind)
        _snapshot_probe(sess, player, reply["option"])
    elif kind in ("RUN_YOUR_RULE", "REPRESENT", "STEP_DOWN"):
        choice = next((option for option in (replies.get("choices") or {}).get(kind, []) if option in options), None)
        if choice is None:
            player.flags.append(f"unexpected {kind} with options {options}")
            return
        player.help_log.append(kind)
        _check_status(player, sess.send("OPTION_CHOSEN", move["id"], {"option": choice}), kind)
    elif kind == "OFFER_CHOICE":
        name = "reveal_confirm" if "keep_trying" in options else "offer_choice"
        player.reveal_confirmations += name == "reveal_confirm"
        choices = replies.get(name) or []
        if player.choice_counts[name] >= len(choices):
            player.flags.append(f"unexpected {name} choice")
            return
        choice = choices[player.choice_counts[name]]
        player.choice_counts[name] += 1
        _check_status(player, sess.send("OPTION_CHOSEN", move["id"], {"option": choice}), kind)
    elif kind == "WORKED_TWIN":
        if replies.get("worked") != "ack":
            player.flags.append("unexpected WORKED_TWIN")
            return
        player.help_log.append(kind)
        _check_status(player, sess.send("ACKNOWLEDGED", move["id"]), kind)
    elif kind == "FADED_TWIN":
        twin = _pending_twin(sess)
        if replies.get("faded") != "solve" or twin is None:
            player.flags.append("unexpected FADED_TWIN")
            return
        player.help_log.append(kind)
        lines = list(twin.blank_answers)
        _check_status(player, sess.send("TWIN_ANSWERED", move["id"], {"lines": lines}, tuple(lines)), kind)
    elif kind == "REPLAY":
        _replay(sess, player, move)
    elif kind == "EXPLAIN_WHY":
        texts = replies.get("explanations") or []
        if not texts:
            player.flags.append("unexpected EXPLAIN_WHY")
            return
        text = texts[min(player.explanation_index, len(texts) - 1)]
        player.explanation_index += 1
        _check_status(player, sess.send("EXPLANATION_GIVEN", move["id"], {"text": text}, (text,)), kind)
    elif kind == "TWIN":
        _twin(sess, player, move)
    else:
        player.flags.append(f"unexpected move {kind}")


def _replay(sess: Session, player: Player, move: dict[str, Any]) -> None:
    """Type the next scripted replay, line by line, until the replay closes."""
    if not player.replays:
        player.flags.append("unexpected REPLAY: no scripted replay left")
        return
    lines = player.replays.pop(0)
    for text in lines:
        status = sess.send("REPLAY_LINE_ADDED", move["id"], {"text": text}, (text,))
        _check_status(player, status, "REPLAY")
        pending = sess.view.get("pending_move")
        if player.flags or pending is None or pending.get("id") != move["id"]:
            break
    state = sess.tutor_state()
    if state is not None and state.learner.ledger and state.learner.ledger[-1].event is tutor.GripEvent.REPEATED_RULE:
        player.help_log.append("REPEAT")


def _twin(sess: Session, player: Player, move: dict[str, Any]) -> None:
    """The unseen twin: solve it, repeat the rule, or say "I don't know" / skip, as scripted."""
    plan = player.replies.get("twin")
    if plan in ("dont_know", "skip"):
        _check_status(player, sess.send("DONT_KNOW" if plan == "dont_know" else "SKIPPED", move["id"]), "TWIN")
        return
    twin = _pending_twin(sess)
    lines = twin_lines(twin, plan) if twin is not None and plan in ("solve", "repeat_bug") else None
    if lines is None:
        player.flags.append(f"unexpected TWIN (plan {plan!r}, question kind not scripted)")
        return
    _check_status(player, sess.send("TWIN_ANSWERED", move["id"], {"lines": lines}, tuple(lines)), "TWIN")


def _pending_twin(sess: Session) -> twins.Twin | None:
    """The open move's twin from server state (the script's disclosed test-only read)."""
    state = sess.tutor_state()
    return state.pending.twin if state is not None and state.pending is not None else None


def twin_lines(twin: twins.Twin, plan: str) -> list[str] | None:
    """Working for an equation twin: the equation rearranged to = 0, then the roots: the reference's (solve) or the
    faulty rule's answer B (repeat_bug). None for other question kinds (not scripted)."""
    question = parse_question(twin.question_text)
    if question.kind is not QuestionKind.EQUATION or question.sides is None or question.variable is None:
        return None
    answer = twin.answer if plan == "solve" else (twin.faulty_answers[0] if twin.faulty_answers else None)
    if answer is None:
        return None
    left, right = question.sides
    values = sorted(answer, key=lambda value: float(value)) if isinstance(answer, FiniteSet) else [answer]
    if not values:
        return None
    first = f"{sstr(expand(left - right))} = 0"
    return [first, " or ".join(f"{question.variable} = {sstr(value)}" for value in values)]


def _snapshot_probe(sess: Session, player: Player, option: str) -> None:
    """After a probe answer: the break's settled cause and top hypothesis (for "no forced diagnosis")."""
    state = sess.tutor_state()
    brk = state.active_break if state is not None else None
    if brk is None or brk.diagnosis is None:
        return
    top, weight = brk.diagnosis.ranked()[0]
    player.probe_snapshots.append({"option": option, "cause": brk.diagnosis.address.cause.value, "top": top.id,
                                   "top_source": top.source.value, "top_weight": round(weight, 3)})  # fmt: skip


def _check_status(player: Player, status: int, kind: str) -> None:
    """A refused event is a finding: the script stops there."""
    if status != 200:
        player.flags.append(f"{kind} refused with HTTP {status}")


# What a session ended with.


def break_summary(brk: tutor.BreakState) -> dict[str, Any]:
    """A break's address and diagnosis, without any answer value."""
    diagnosis = brk.diagnosis
    out: dict[str, Any] = {"index": brk.index, "branch": brk.branch.value if brk.branch else None, "edge": brk.edge_id,
                           "bug_id": brk.bug_id, "located": brk.located.value if brk.located else None,
                           "probes_asked": list(brk.probes_asked), "tried": list(brk.tried)}  # fmt: skip
    if diagnosis is not None:
        ranked = diagnosis.ranked()
        out.update(
            stage=diagnosis.address.stage.value,
            cause=diagnosis.address.cause.value,
            cause_certainty=diagnosis.address.cause_certainty.value,
            top=[{"id": h.id, "bug_id": h.bug_id, "cause": h.cause.value, "source": h.source.value, "weight": round(w, 3),
                  "reproduction": h.reproduction.status.value} for h, w in ranked[:4]],  # fmt: skip
            student_cause=any(h.source is Source.STUDENT for h in diagnosis.hypotheses),
            notes=list(diagnosis.notes),
        )
    return out


def session_result(sess: Session, case: Case, player: Player | None) -> dict[str, Any]:
    """Everything scored about one played session, read from the views and the server state after it ended."""
    state = sess.tutor_state()
    status, card = sess.card() if state is not None else (None, None)
    result: dict[str, Any] = {"case": case.id, "failed_to_start": sess.failed, "end_phase": sess.view.get("phase"),
                              "card_status": status, "outcome": card["outcome"] if card else None,
                              "revealed_answer": bool(card and card.get("revealed_answer")),
                              "requests": sess.requests_made(), "fixture_log": sess.fixture_log(),
                              "latency_ms": round((time.monotonic() - sess.started_at) * 1000)}  # fmt: skip
    if player is not None:
        result.update(flags=player.flags, notes=player.notes, help_log=player.help_log, probe_snapshots=player.probe_snapshots,
                      reveal_confirmations=player.reveal_confirmations, revision_confirmed=player.revision_confirmed)  # fmt: skip
    try:
        result["card_valid"] = card is not None and tutor.CardView.model_validate(card) is not None
    except Exception:  # noqa: BLE001  any validation failure means the card is not a valid card
        result["card_valid"] = False
    if card:
        result["card"] = {"open_issues": len(card["summary"]["open_issues"]), "explanation": card["summary"]["explanation"],
                          "practice": card.get("practice") is not None}  # fmt: skip
    if state is None:
        return result
    learner = state.learner
    breaks = [b for b in (*state.closed_breaks, state.active_break) if b is not None]
    evidence = tutor.resolution_evidence(state)
    shown = [t for t in (state.worked, state.faded, state.diagnostic) if t is not None]
    attempt = state.route
    result.update(
        route=attempt.value,
        trace=[move.value for move in state.trace],
        substantive_turns=learner.substantive_turns,
        interactions=learner.interactions,
        probes=sum(1 for move in state.trace if move.value == "PROBE"),
        max_rung=learner.rung,
        grip=learner.grip,
        page_prior=learner.page_prior,
        grip_start=sess.grip_start,
        prior_start=sess.prior_start,
        page_features=[f.value for f in learner.page_features],
        regimes=sorted({"WORKING", *(entry.regime_after.value for entry in learner.ledger)}),
        regime_end=learner.regime.value,
        ledger=[{"event": e.event.value, "delta": e.delta} for e in learner.ledger],
        disengaged=learner.disengaged,
        stop_reason=state.stop_reason.value if state.stop_reason else None,
        original_solved=state.original_solved,
        twin_status=state.twin_status.value if state.twin_status else None,
        twin_diagnostic=bool(state.diagnostic and state.diagnostic.diagnostic),
        twins=[twin_check(t) for t in shown],
        help_strategies=tutor.help_strategies(state),
        assisted=evidence.assisted,
        explanation_score=str(state.explanation_score) if state.explanation_score is not None else None,
        explanation_is_students=state.explanation is None or state.explanation in sess.evidence,
        breaks=[break_summary(b) for b in breaks],
        first_break_now=sess.record().state.thinking_map.attempt.first_break if sess.record().state.thinking_map else None,
        source_corrections=len(sess.record().state.source_corrections),
        model_calls=[{"purpose": c.purpose, "model": c.model, "requests": c.requests, "latency_ms": c.latency_ms} for c in state.model_log],
        leaks=leak_scan(sess, case.question),
    )
    return result


def twin_check(twin: twins.Twin) -> dict[str, Any]:
    """Gate check for a shipped twin: a diagnostic twin needs a faulty answer B that differs from the answer C;
    otherwise it must be explicitly non-diagnostic. Also counts the candidates rejected while building it."""
    faulty = list(twin.faulty_answers)
    valid = (bool(faulty) and twin.answer is not None and all(b != twin.answer for b in faulty)) if twin.diagnostic else True
    return {"kind": twin.kind.value, "diagnostic": twin.diagnostic, "valid": valid, "rejected": len(twin.rejected)}


# Required outcomes (15.3) as checks.


def check_expectations(result: dict[str, Any], expect: dict[str, Any]) -> list[dict[str, Any]]:
    """Each expectation as {check, ok, detail}. An expectation the driver does not know is a failed check."""
    checks = []
    trace = result.get("trace", [])
    ledger = [entry["event"] for entry in result.get("ledger", [])]
    first = (result.get("breaks") or [{}])[0]
    for name, want in expect.items():
        ok: bool
        got: Any
        if name == "end_phase":
            got = result.get("end_phase"); ok = got == want
        elif name == "outcome_in":
            got = result.get("outcome"); ok = got in want
        elif name == "outcome_not_in":
            got = result.get("outcome"); ok = got is not None and got not in want
        elif name == "trace_has":
            got = [m for m in want if m not in trace]; ok = not got
        elif name == "trace_lacks":
            got = [m for m in want if m in trace]; ok = not got
        elif name == "trace_has_any":
            got = [m for m in want if m in trace]; ok = bool(got)
        elif name == "max_substantive_turns":
            got = result.get("substantive_turns"); ok = got is not None and got <= want
        elif name == "ledger_has":
            got = [e for e in want if e not in ledger]; ok = not got
        elif name == "ledger_lacks":
            got = [e for e in want if e in ledger]; ok = not got
        elif name == "twin_status":
            got = result.get("twin_status"); ok = got == want
        elif name == "twin_diagnostic":
            got = result.get("twin_diagnostic"); ok = got == want
        elif name == "regime_seen":
            got = result.get("regimes", []); ok = all(r in got for r in want)
        elif name == "regime_not_seen":
            got = result.get("regimes", []); ok = not any(r in got for r in want)
        elif name == "assisted":
            got = result.get("assisted"); ok = got == want
        elif name == "help_strategies_min":
            got = result.get("help_strategies"); ok = got is not None and got >= want
        elif name == "help_changes_after_repeat":
            log = result.get("help_log", [])
            if "REPEAT" not in log:
                got, ok = "no repeated rule recorded", False
            else:
                cut = log.index("REPEAT")
                before = {HELP_KINDS[m] for m in log[:cut] if m in HELP_KINDS}
                after = [HELP_KINDS[m] for m in log[cut + 1 :] if m in HELP_KINDS]
                got = {"before": sorted(before), "first_after": after[0] if after else None}
                ok = bool(after) and after[0] not in before
        elif name == "revision_confirmed":
            got = result.get("revision_confirmed"); ok = got == want
        elif name == "grip_equals_prior":
            got = (result.get("grip"), result.get("page_prior")); ok = (got[0] == got[1]) == want
        elif name == "grip_start_equals_prior":
            got = (result.get("grip_start"), result.get("prior_start")); ok = (got[0] == got[1]) == want
        elif name == "no_break":
            got = result.get("first_break_now"); ok = (got is None) == want
        elif name == "source_corrections":
            got = result.get("source_corrections"); ok = got == want
        elif name == "student_cause_recorded":
            got = first.get("student_cause"); ok = got == want
        elif name == "original_break_edge":
            got = (first.get("edge"), result.get("first_break_now")); ok = got == (want, want)
        elif name == "cause_not_forced":
            snaps = [s for s in result.get("probe_snapshots", []) if s["option"] == "something_else"]
            got = snaps
            ok = bool(snaps) and all(s["cause"] == "unknown" or s["top_source"] == "student" for s in snaps)
        elif name == "stop_reason":
            got = result.get("stop_reason"); ok = got == want
        elif name == "disengaged":
            got = result.get("disengaged"); ok = got == want
        elif name == "cause_unknown":
            got = first.get("cause"); ok = (got == "unknown") == want
        elif name == "revealed_answer":
            got = result.get("revealed_answer"); ok = got == want
        elif name == "reveal_confirmations":
            got = result.get("reveal_confirmations"); ok = got == want
        elif name == "new_break_diagnosed":
            got = [(b.get("index"), b.get("branch"), b.get("bug_id")) for b in result.get("breaks", [])]
            ok = any(b.get("index", 0) >= 2 and b.get("branch") == "replay" and "stage" in b for b in result.get("breaks", [])) == want
        elif name == "card_valid":
            got = result.get("card_valid"); ok = got == want
        elif name == "original_solved":
            got = result.get("original_solved"); ok = got == want
        else:
            got, ok = "unknown expectation", False
        checks.append({"check": name, "want": want, "got": got, "ok": bool(ok)})
    return checks


# The diagnosis pass for every case (M2-M5): start, tick the asked cards, record the first teaching move, stop.


def verifier_facts(sess: Session) -> dict[str, Any]:
    """The verifier's facts for the confirmed page."""
    thinking_map = sess.record().state.thinking_map
    if thinking_map is None:
        return {}
    attempt = thinking_map.attempt
    first = attempt.first_break
    return {
        "first_break": first,
        "first_break_relation": attempt.line(first.split("->")[-1]).relation.value if first else None,
        "independent_breaks": list(attempt.independent_breaks),
        "last_safe": attempt.last_safe.line_id,
        "carried_forward": list(attempt.carried_forward),
        "final_status": attempt.final.status.value,
        "unverified_lines": sum(1 for line in attempt.lines if line.global_status is GlobalStatus.UNVERIFIED),
        "map_lines": sorted({line.id for node in thinking_map.nodes for line in node.lines}),
        "break_line_text": next((line.text for line in thinking_map.lines if first and line.id == first.split("->")[-1]), None),
    }


def expected_mismatches(case: Case, facts: dict[str, Any]) -> list[str]:
    """Where the verifier's facts differ from the label's expected facts (the oracle-mode check)."""
    expected = case.expected
    problems = []
    want_break = expected.get("first_break")
    if (want_break or {}).get("edge") != facts.get("first_break"):
        problems.append(f"first break {facts.get('first_break')} (label {(want_break or {}).get('edge')})")
    elif want_break and want_break.get("relation") != facts.get("first_break_relation"):
        problems.append(f"break relation {facts.get('first_break_relation')} (label {want_break.get('relation')})")
    pairs = (("independent_breaks", list(expected.get("independent_breaks", []))), ("last_safe", expected.get("last_safe_checkpoint")),
             ("carried_forward", list(expected.get("carried_forward", []))), ("final_status", expected.get("final_status")))  # fmt: skip
    for key, want in pairs:
        if facts.get(key) != want:
            problems.append(f"{key} {facts.get(key)} (label {want})")
    return problems


def diagnosis_pass(harness: Harness, case: Case, photo: Path | None = None) -> dict[str, Any]:
    """Start a session on the case (oracle, or a real photo in mode 1), score the start, tick the cards the policy
    asks about, note the first teaching move, then stop and read the card (a valid card is part of every path)."""
    perception = None
    if photo is None:
        sess = harness.start_oracle(case)
    else:
        sess, perception = harness.start_photo(case, photo)
    out: dict[str, Any] = {"id": case.id, "source": case.source, "photo": str(photo.relative_to(REPO)) if photo else None,
                           "perception": perception}  # fmt: skip
    if sess.failed:
        out.update(failed_to_start=sess.failed, requests=sess.requests_made())
        return out
    state = sess.tutor_state()
    facts = verifier_facts(sess)
    out.update(
        verifier=facts,
        verifier_mismatches=expected_mismatches(case, facts) if photo is None else [],
        route=state.route.value if state else None,
        page_features=[f.value for f in state.learner.page_features] if state else [],
        start_break=break_summary(state.active_break) if state and state.active_break else None,
    )
    player = Player({"cards": "confirm"})
    for _ in range(12):
        if sess.view.get("move") or sess.view.get("phase") not in ("MAP", "REINTERPRET"):
            break
        _answer_cards(sess, player)
        if player.flags:
            break
    move = sess.view.get("move") or {}
    out["first_move"] = move.get("type") or sess.view.get("phase")
    if sess.view.get("phase") not in ("CARD", "HONEST_STOP") and move.get("id"):
        sess.send("STOP_REQUESTED", move["id"])
    out.update(session_result(sess, case, player))
    out["transcript"] = sess.log
    return out


def play_script(harness: Harness, script: dict[str, Any], cases: dict[str, Case], on_session: Callable[[str], None] | None = None,
                photo: Path | None = None) -> dict[str, Any]:  # fmt: skip
    """Play every session of a script and check its required outcomes, including paired ones. With a photo (mode 1),
    each session starts from that photo, read live and confirmed exactly as read, instead of the oracle transcription."""
    sessions_out = []
    for spec in script_sessions(script):
        case = cases.get(spec["case"])
        if case is None:
            sessions_out.append({"name": spec["name"], "case": spec["case"], "flags": [f"case {spec['case']} not loaded"], "checks": [], "passed": False})
            continue
        if on_session is not None:
            on_session(f"{script['id']}:{spec['name']}")
        perception = None
        if photo is None:
            sess = harness.start_oracle(case)
        else:
            sess, perception = harness.start_photo(case, photo)
            if sess.failed:
                # A photo that can't be read or confirmed is a mode-1 failure of this session, not something to play on.
                sessions_out.append({"name": spec["name"], "case": case.id, "photo": str(photo.relative_to(REPO)), "perception": perception,
                                     "failed_to_start": sess.failed, "flags": [sess.failed], "checks": [], "passed": False,
                                     "requests": sess.requests_made(), "transcript": sess.log})  # fmt: skip
                continue
        player = play(sess, spec)
        result = session_result(sess, case, player)
        if photo is not None:
            result.update(photo=str(photo.relative_to(REPO)), perception=perception)
        result["name"] = spec["name"]
        result["checks"] = check_expectations(result, spec.get("expect") or {})
        result["passed"] = not result.get("flags") and all(check["ok"] for check in result["checks"])
        result["transcript"] = sess.log
        sessions_out.append(result)
    pair_checks = []
    for name, value in (script.get("pair_expect") or {}).items():
        if name == "traces_differ":
            traces = [next((s.get("trace") for s in sessions_out if s["name"] == n), None) for n in value]
            pair_checks.append({"check": name, "want": value, "got": None, "ok": None not in traces and traces[0] != traces[1]})
        else:
            pair_checks.append({"check": name, "want": value, "got": "unknown expectation", "ok": False})
    passed = all(s["passed"] for s in sessions_out) and all(c["ok"] for c in pair_checks)
    return {"id": script["id"], "title": script.get("title"), "required": script.get("required"), "source": script["_source"],
            "sessions": sessions_out, "pair_checks": pair_checks, "passed": passed}  # fmt: skip


# Small offline security probes for the parser/cross-session gate (the full suite is backend/tests/test_security.py).

MALICIOUS_LINES = ("__import__('os').system('echo hi')", "x = (lambda: 1)()", "9" * 400 + " = x")


def security_probes(harness: Harness, case: Case) -> dict[str, Any]:
    """Cross-session access must look like a missing session (404); hostile lines must be refused as unsupported
    syntax (UNVERIFIED), never evaluated."""
    from app.verify import verify_attempt  # local: only this probe needs it

    first, second = harness.start_oracle(case), harness.start_oracle(case)
    other = harness.client.get(f"/api/sessions/{first.id}", headers=second.auth).status_code
    refused = []
    for text in MALICIOUS_LINES:
        result = verify_attempt("Solve x² = 6x.", [StudentLine("L1", "x² = 6x"), StudentLine("L2", text)])
        refused.append(result.line("L2").global_status is GlobalStatus.UNVERIFIED)
    return {"cross_session_status": other, "hostile_lines_refused": refused, "ok": other == 404 and all(refused)}
