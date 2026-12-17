from __future__ import annotations

from typing import Any, Optional

from crewai.flow.flow import Flow, listen, or_, persist, router, start
from pydantic import BaseModel, Field

from shared.guardrails import deterministic_policy_check
from shared.llm import classify_petition, llm_substance_check
from shared.policy_loader import load_policy
from shared.schema import PetitionDecision, PetitionType

from .crew_factory import run_specialist_crew

MAX_REVISIONS = 2


class FlowState(BaseModel):
    petition_text: str = ""
    petition_type: Optional[str] = None
    draft: Optional[dict[str, Any]] = None
    revision_count: int = 0
    critic_feedback: str = ""
    critic_passed: bool = False
    hitl_action: Optional[str] = None  # approve | edit | reject
    hitl_feedback: str = ""
    hitl_edited: Optional[dict[str, Any]] = None
    awaiting_hitl: bool = False
    final_decision: Optional[dict[str, Any]] = None
    events: list[dict[str, Any]] = Field(default_factory=list)
    # when True, HITL reject already applied once — next faculty gate auto-finalizes if approve set
    post_hitl_revise: bool = False


def _evt(state: FlowState, node: str, **payload: Any) -> None:
    state.events.append({"node": node, **payload})


@persist()
class PetitionGateFlow(Flow[FlowState]):
    """Flow on the outside, Crew on the inside.

    @persist() keeps state across the faculty pause so reject→revise does not
    re-enter classification.
    """

    @start()
    def receive_petition(self) -> str:
        if not self.state.petition_text:
            raise ValueError("petition_text required in kickoff inputs")
        # Classification runs only here — never again after HITL reject.
        if not self.state.petition_type:
            ptype = classify_petition(self.state.petition_text)
            self.state.petition_type = ptype.value
            _evt(self.state, "classify", petition_type=ptype.value)
        load_policy(self.state.petition_type)  # ensure rules file exists
        return self.state.petition_type

    @router(receive_petition)
    def route_petition(self) -> str:
        """Adaptive routing — return label listened by specialist methods."""
        assert self.state.petition_type
        _evt(self.state, "router", route=self.state.petition_type)
        return self.state.petition_type

    def _draft_with_crew(self) -> PetitionDecision:
        if self.state.hitl_action and self.state.draft and not self.state.post_hitl_revise:
            # restored after the faculty pause: reuse the persisted draft instead of drafting again
            return PetitionDecision.model_validate(self.state.draft)
        decision = run_specialist_crew(
            petition_text=self.state.petition_text,
            petition_type=self.state.petition_type or "",
            feedback=self.state.critic_feedback,
        )
        self.state.draft = decision.model_dump(mode="json")
        _evt(
            self.state,
            f"specialist_{self.state.petition_type}",
            action=decision.recommended_action,
            citation=decision.policy_citation,
        )
        return decision

    @listen("exam_deferral")
    def specialist_exam_deferral(self) -> str:
        self._draft_with_crew()
        return "drafted"

    @listen("credit_transfer")
    def specialist_credit_transfer(self) -> str:
        self._draft_with_crew()
        return "drafted"

    @listen("late_course_drop")
    def specialist_late_course_drop(self) -> str:
        self._draft_with_crew()
        return "drafted"

    @listen(or_(specialist_exam_deferral, specialist_credit_transfer, specialist_late_course_drop))
    def policy_critic(self) -> str:
        decision = PetitionDecision.model_validate(self.state.draft)
        det_ok, det_msg = deterministic_policy_check(decision)
        llm_ok, llm_msg = (False, "skipped")
        if det_ok:
            llm_ok, llm_msg = llm_substance_check(self.state.petition_text, decision)
        passed = det_ok and llm_ok
        self.state.critic_passed = passed
        self.state.critic_feedback = "" if passed else (det_msg if not det_ok else llm_msg)
        _evt(
            self.state,
            "policy_critic",
            passed=passed,
            deterministic_ok=det_ok,
            llm_ok=llm_ok,
            feedback=self.state.critic_feedback,
        )
        if passed:
            return "ready_for_hitl"
        if self.state.revision_count >= MAX_REVISIONS:
            return "ready_for_hitl"
        return "needs_revision"

    @router(policy_critic)
    def after_critic(self) -> str:
        if self.state.critic_passed or self.state.revision_count >= MAX_REVISIONS:
            return "to_faculty_gate"
        return "needs_auto_revise"

    @listen("needs_auto_revise")
    def auto_revise(self) -> str:
        # Keep revisions inside this step so the Flow graph stays shallow.
        while self.state.revision_count < MAX_REVISIONS and not self.state.critic_passed:
            self.state.revision_count += 1
            _evt(self.state, "revise_draft", revision_count=self.state.revision_count)
            self._draft_with_crew()
            self.policy_critic()
        return "ready_for_hitl"

    @listen(or_("to_faculty_gate", auto_revise))
    def faculty_gate(self) -> str:
        """HITL pause point. If no decision yet, persist and stop for resume."""
        if not self.state.hitl_action:
            self.state.awaiting_hitl = True
            _evt(self.state, "faculty_hitl", status="paused")
            return "paused"

        action = self.state.hitl_action
        _evt(self.state, "faculty_hitl", action=action)
        self.state.awaiting_hitl = False

        if action == "approve":
            return "finalize"
        if action == "edit":
            if not self.state.hitl_edited:
                raise ValueError("edit requires hitl_edited")
            self.state.draft = self.state.hitl_edited
            return "finalize"

        # reject with feedback — revise WITHOUT re-classification
        self.state.critic_feedback = self.state.hitl_feedback or "faculty rejected draft"
        self.state.critic_passed = False
        self.state.post_hitl_revise = True
        _evt(self.state, "revise_after_hitl", preserved_type=self.state.petition_type)
        self._draft_with_crew()
        self.policy_critic()
        return "finalize"

    @listen(faculty_gate)
    def finalize(self) -> dict[str, Any]:
        if self.state.awaiting_hitl and not self.state.hitl_action:
            return {
                "status": "awaiting_hitl",
                "draft": self.state.draft,
                "petition_type": self.state.petition_type,
                "events": self.state.events,
                "state_id": str(getattr(self.state, "id", "")),
            }
        decision = PetitionDecision.model_validate(self.state.draft)
        self.state.final_decision = decision.model_dump(mode="json")
        _evt(self.state, "finalize", decision=self.state.final_decision)
        return {
            "status": "final",
            "final_decision": self.state.final_decision,
            "events": self.state.events,
            "petition_type": self.state.petition_type,
        }
