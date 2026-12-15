from __future__ import annotations

from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


class PetitionType(str, Enum):
    exam_deferral = "exam_deferral"
    credit_transfer = "credit_transfer"
    late_course_drop = "late_course_drop"


class PetitionDecision(BaseModel):
    """Final structured output required by the paper."""

    petition_type: PetitionType
    recommended_action: str = Field(..., min_length=3)
    policy_citation: str = Field(
        ...,
        description="Must cite a concrete policy id, e.g. PO-EX-04.2",
    )
    decision_memo: str = Field(
        ...,
        description="Formal recommendation for the faculty reviewer",
    )

    @field_validator("decision_memo")
    @classmethod
    def strip_memo(cls, v: str) -> str:
        return " ".join(v.split())


class HitlDecision(BaseModel):
    action: Literal["approve", "edit", "reject"]
    feedback: Optional[str] = None
    edited_decision: Optional[PetitionDecision] = None


class CriticResult(BaseModel):
    passed: bool
    feedback: str
    deterministic_ok: bool
    llm_ok: bool
