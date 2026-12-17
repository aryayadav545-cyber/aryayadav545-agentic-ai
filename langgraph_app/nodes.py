from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from langgraph.types import Command, Send, interrupt

from shared.guardrails import deterministic_policy_check
from shared.llm import classify_petition, draft_decision, llm_substance_check
from shared.policy_loader import load_policy
from shared.schema import HitlDecision, PetitionDecision, PetitionType

from .state import PetitionState

MAX_REVISIONS = 2


def _event(node: str, **payload: Any) -> list[dict[str, Any]]:
    return [
        {
            "ts": datetime.now(timezone.utc).isoformat(),
            "node": node,
            **payload,
        }
    ]


def classify_node(state: PetitionState) -> Command[Literal["specialist_exam_deferral", "specialist_credit_transfer", "specialist_late_course_drop"]]:
    """Adaptive routing via Command — skips re-entry on HITL reject path."""
    ptype = classify_petition(state["petition_text"])
    policy = load_policy(ptype.value)
    target = {
        PetitionType.exam_deferral: "specialist_exam_deferral",
        PetitionType.credit_transfer: "specialist_credit_transfer",
        PetitionType.late_course_drop: "specialist_late_course_drop",
    }[ptype]
    return Command(
        update={
            "petition_type": ptype.value,
            "policy": policy,
            "events": _event("classify", petition_type=ptype.value, route=target),
        },
        goto=target,
    )


def _specialist(state: PetitionState, expected: PetitionType) -> dict[str, Any]:
    # Specialist branch is loaded with that category's rules (already on state.policy).
    # Command/Send routing guarantees we only land here for the matched type.
    feedback = state.get("critic_feedback") or ""
    decision = draft_decision(
        state["petition_text"],
        expected,
        feedback=feedback,
    )
    return {
        "draft": decision.model_dump(mode="json"),
        "events": _event(
            f"specialist_{expected.value}",
            policy_id=state.get("policy", {}).get("policy_id"),
            action=decision.recommended_action,
            citation=decision.policy_citation,
        ),
    }


def specialist_exam_deferral(state: PetitionState) -> dict[str, Any]:
    return _specialist(state, PetitionType.exam_deferral)


def specialist_credit_transfer(state: PetitionState) -> dict[str, Any]:
    return _specialist(state, PetitionType.credit_transfer)


def specialist_late_course_drop(state: PetitionState) -> dict[str, Any]:
    return _specialist(state, PetitionType.late_course_drop)


def policy_critic(state: PetitionState) -> dict[str, Any]:
    draft = PetitionDecision.model_validate(state["draft"])
    det_ok, det_msg = deterministic_policy_check(draft)
    llm_ok, llm_msg = (False, "skipped_after_deterministic_fail")
    if det_ok:
        llm_ok, llm_msg = llm_substance_check(state["petition_text"], draft)

    passed = det_ok and llm_ok
    feedback = det_msg if not det_ok else llm_msg
    return {
        "critic_passed": passed,
        "critic_feedback": feedback if not passed else "",
        "events": _event(
            "policy_critic",
            passed=passed,
            deterministic_ok=det_ok,
            llm_ok=llm_ok,
            feedback=feedback,
            revision_count=state.get("revision_count", 0),
        ),
    }


def revise_draft(state: PetitionState) -> Command[Literal["specialist_exam_deferral", "specialist_credit_transfer", "specialist_late_course_drop", "faculty_hitl"]]:
    """Re-draft without re-classification. Caps automated revisions at 2."""
    count = int(state.get("revision_count") or 0) + 1
    ptype = state["petition_type"]
    target = {
        "exam_deferral": "specialist_exam_deferral",
        "credit_transfer": "specialist_credit_transfer",
        "late_course_drop": "specialist_late_course_drop",
    }[ptype]

    if count > MAX_REVISIONS:
        # Force HITL with last draft + critic notes rather than looping forever.
        return Command(
            update={
                "revision_count": count,
                "events": _event("revise_draft", forced_hitl=True, revision_count=count),
            },
            goto="faculty_hitl",
        )

    return Command(
        update={
            "revision_count": count,
            "events": _event("revise_draft", revision_count=count, goto=target),
        },
        goto=target,
    )


def after_critic(state: PetitionState) -> Literal["revise_draft", "faculty_hitl"]:
    if state.get("critic_passed"):
        return "faculty_hitl"
    if int(state.get("revision_count") or 0) >= MAX_REVISIONS:
        return "faculty_hitl"
    return "revise_draft"


def faculty_hitl(state: PetitionState) -> Command[Literal["revise_after_hitl", "finalize"]]:
    """Freeze before final decision. Resume with Command(resume=...)."""
    payload = interrupt(
        {
            "prompt": "Faculty review required before issuance",
            "draft": state.get("draft"),
            "critic_feedback": state.get("critic_feedback"),
            "revision_count": state.get("revision_count", 0),
            "actions": ["approve", "edit", "reject"],
        }
    )
    decision = HitlDecision.model_validate(payload)
    events = _event("faculty_hitl", action=decision.action)

    if decision.action == "approve":
        return Command(
            update={"hitl_payload": decision.model_dump(), "events": events},
            goto="finalize",
        )

    if decision.action == "edit":
        if decision.edited_decision is None:
            raise ValueError("edit requires edited_decision")
        return Command(
            update={
                "hitl_payload": decision.model_dump(),
                "draft": decision.edited_decision.model_dump(),
                "events": events,
            },
            goto="finalize",
        )

    # reject with feedback → revise specialist draft, DO NOT re-classify
    return Command(
        update={
            "hitl_payload": decision.model_dump(),
            "critic_feedback": decision.feedback or "faculty rejected draft",
            "critic_passed": False,
            "events": events,
        },
        goto="revise_after_hitl",
    )


def revise_after_hitl(state: PetitionState) -> Command[Literal["specialist_exam_deferral", "specialist_credit_transfer", "specialist_late_course_drop"]]:
    """HITL reject path: rebuild draft for the SAME petition_type only."""
    ptype = state["petition_type"]
    target = {
        "exam_deferral": "specialist_exam_deferral",
        "credit_transfer": "specialist_credit_transfer",
        "late_course_drop": "specialist_late_course_drop",
    }[ptype]
    # Note: we intentionally do not clear petition_type / do not goto classify.
    return Command(
        update={
            "events": _event("revise_after_hitl", preserved_type=ptype, goto=target),
        },
        goto=target,
    )


def finalize(state: PetitionState) -> dict[str, Any]:
    decision = PetitionDecision.model_validate(state["draft"])
    return {
        "final_decision": decision.model_dump(mode="json"),
        "events": _event("finalize", decision=decision.model_dump(mode="json")),
    }


def fanout_demo_send(petition_text: str) -> Send:
    """Send-based dispatch into classify, as an alternative to Command routing."""
    return Send("classify", {"petition_text": petition_text, "events": []})
