from __future__ import annotations

import re
from typing import Any

from .policy_loader import list_policy_ids, load_policy
from .schema import PetitionDecision


_CITATION_RE = re.compile(r"PO-[A-Z]+-\d+(?:\.\d+)?")


def memo_word_count(text: str) -> int:
    return len([w for w in text.split() if w.strip()])


def deterministic_policy_check(
    decision: PetitionDecision | dict[str, Any],
    *,
    max_words: int = 90,
) -> tuple[bool, str]:
    """Hard checks shared by LangGraph critic node and CrewAI Task Guardrail.

    Paper example pattern: under 90 words AND cites a specific policy rule.
    """
    if isinstance(decision, dict):
        try:
            decision = PetitionDecision.model_validate(decision)
        except Exception as exc:  # noqa: BLE001 — surface as guardrail failure
            return False, f"schema_invalid: {exc}"

    problems: list[str] = []

    words = memo_word_count(decision.decision_memo)
    if words > max_words:
        problems.append(f"decision_memo has {words} words (max {max_words})")

    citation = decision.policy_citation.strip()
    known = set(list_policy_ids(decision.petition_type.value))
    if citation not in known:
        # also accept a bare match pulled from free text
        found = _CITATION_RE.findall(citation)
        if not found or found[0] not in known:
            problems.append(
                f"policy_citation '{citation}' is not a known rule for "
                f"{decision.petition_type.value}; expected one of {sorted(known)}"
            )

    policy = load_policy(decision.petition_type.value)
    if decision.recommended_action not in policy["allowed_actions"]:
        problems.append(
            f"recommended_action '{decision.recommended_action}' not in "
            f"{policy['allowed_actions']}"
        )

    if not decision.decision_memo.strip():
        problems.append("decision_memo is empty")

    if problems:
        return False, "; ".join(problems)
    return True, "deterministic_ok"


def crewai_task_guardrail(task_output: Any) -> tuple[bool, Any]:
    """CrewAI Task guardrail adapter: (ok, feedback_or_output)."""
    raw = getattr(task_output, "pydantic", None) or getattr(task_output, "json_dict", None)
    if raw is None:
        text = getattr(task_output, "raw", None) or str(task_output)
        try:
            decision = PetitionDecision.model_validate_json(text)
        except Exception:
            # last resort: try to parse python-ish dict
            try:
                import json

                decision = PetitionDecision.model_validate(json.loads(text))
            except Exception as exc:  # noqa: BLE001
                return False, f"could not parse PetitionDecision: {exc}"
    else:
        if isinstance(raw, PetitionDecision):
            decision = raw
        else:
            decision = PetitionDecision.model_validate(raw)

    ok, msg = deterministic_policy_check(decision)
    if not ok:
        return False, msg
    return True, decision
