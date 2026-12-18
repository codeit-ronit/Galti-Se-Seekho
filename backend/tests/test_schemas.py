"""Tests for the typed session schemas: the canonical example validates and invalid data is rejected.

Pipeline part: shared-type tests. Talks to schemas.py and tests/fixtures/session_canonical.json. No network.
The fixture is the example from IMPLEMENTATION.md section 13.3 with one change: phase is "PROBE"
rather than "DIAGNOSE", because DIAGNOSE is an attempt route, not a state in the section 10 state machine.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.schemas import AttemptRoute, MoveType, Phase, Regime, Session, Stage

FIXTURE = Path(__file__).parent / "fixtures" / "session_canonical.json"


def load_fixture() -> dict[str, Any]:
    """Return a fresh copy of the canonical session example."""
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def set_path(data: dict[str, Any], path: tuple[str, ...], value: Any) -> None:
    """Overwrite one nested field, e.g. ("learner", "regime")."""
    for key in path[:-1]:
        data = data[key]
    data[path[-1]] = value


def test_canonical_example_validates() -> None:
    """The specification's example parses into typed enums and nested models."""
    session = Session.model_validate(load_fixture())
    assert session.phase is Phase.PROBE
    assert session.attempt_route is AttemptRoute.DIAGNOSE
    assert session.learner.regime is Regime.WORKING
    assert session.active_break is not None and session.active_break.stage is Stage.PROCESS
    assert session.pending_move is not None and session.pending_move.type is MoveType.PROBE
    assert session.graph is not None and session.graph.nodes[0].math.conditions == ["x != 0"]


def test_json_round_trip_is_lossless() -> None:
    """Serialising and reading back gives the same data, with enums as plain strings."""
    original = load_fixture()
    assert json.loads(Session.model_validate(original).model_dump_json()) == original


def test_new_session_needs_only_identity_phase_and_learner() -> None:
    """At upload time there is no question, route, graph, break or pending move yet."""
    session = Session.model_validate(
        {
            "session_id": "s1",
            "version": 0,
            "phase": "UPLOAD",
            "learner": {"grip": 0, "regime": "WORKING", "rung": 0, "substantive_turns": 0},
        }
    )
    assert session.question is None and session.graph is None and session.pending_move is None


@pytest.mark.parametrize(
    ("path", "bad_value"),
    [
        (("phase",), "DIAGNOSING"),  # not a state-machine phase
        (("attempt_route",), "GUESS"),  # not an attempt route
        (("learner", "regime"), "SPEEDY"),  # not a regime
        (("pending_move", "type"), "LECTURE"),  # not in the move catalogue
        (("active_break", "stage"), "guessing"),  # not a thinking stage
        (("learner", "grip"), 8.5),  # Grip is clamped to [-8, 8]
        (("learner", "rung"), 6),  # the ladder is R0-R5
        (("learner", "substantive_turns"), -1),
        (("graph", "revision"), 0),
        (("version",), "twelve"),
    ],
)
def test_invalid_values_are_rejected(path: tuple[str, ...], bad_value: Any) -> None:
    """Values outside the specification's enumerations and ranges fail validation."""
    data = load_fixture()
    set_path(data, path, bad_value)
    with pytest.raises(ValidationError):
        Session.model_validate(data)


def test_unknown_fields_are_rejected() -> None:
    """Stray fields, such as a leaked answer key, fail validation instead of passing silently."""
    data = load_fixture()
    data["answer_key"] = ["0", "6"]
    with pytest.raises(ValidationError):
        Session.model_validate(data)


def test_missing_required_field_is_rejected() -> None:
    """A session without learner state is invalid."""
    data = load_fixture()
    del data["learner"]
    with pytest.raises(ValidationError):
        Session.model_validate(data)
