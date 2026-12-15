from __future__ import annotations

import operator
from typing import Annotated, Any, Optional, TypedDict

from shared.schema import PetitionDecision, PetitionType


def append_events(existing: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return (existing or []) + (new or [])


class PetitionState(TypedDict, total=False):
    petition_text: str
    petition_type: Optional[str]
    policy: dict[str, Any]
    draft: Optional[dict[str, Any]]
    revision_count: int
    critic_feedback: str
    critic_passed: bool
    hitl_payload: Optional[dict[str, Any]]
    final_decision: Optional[dict[str, Any]]
    # structured telemetry — reducer appends rather than overwrites
    events: Annotated[list[dict[str, Any]], append_events]


def empty_state(petition_text: str) -> PetitionState:
    return {
        "petition_text": petition_text,
        "petition_type": None,
        "policy": {},
        "draft": None,
        "revision_count": 0,
        "critic_feedback": "",
        "critic_passed": False,
        "hitl_payload": None,
        "final_decision": None,
        "events": [],
    }
