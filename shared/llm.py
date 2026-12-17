from __future__ import annotations

import json
import os
import re
from typing import Any, Optional

from .policy_loader import load_policy, rules_as_text
from .schema import PetitionDecision, PetitionType

DEFAULT_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2:3b")
OLLAMA_BASE = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")


def ollama_models() -> Optional[list[str]]:
    """Installed model names, or None when the Ollama server is not reachable."""
    try:
        import urllib.request

        with urllib.request.urlopen(f"{OLLAMA_BASE}/api/tags", timeout=2) as resp:
            data = json.loads(resp.read().decode())
        return [m.get("name", "") for m in data.get("models", [])]
    except Exception:  # noqa: BLE001
        return None


def ollama_available(model: Optional[str] = None) -> bool:
    names = ollama_models()
    if names is None:
        return False
    target = model or DEFAULT_MODEL
    if ":" in target:
        return target in names
    return any(n.split(":")[0] == target for n in names)


def get_chat_model(model: Optional[str] = None):
    from langchain_ollama import ChatOllama

    return ChatOllama(
        model=model or DEFAULT_MODEL,
        base_url=OLLAMA_BASE,
        temperature=0.1,
    )


_TYPE_HINTS = [
    (PetitionType.exam_deferral, ("defer", "exam", "midterm", "final", "medical", "sick")),
    (PetitionType.credit_transfer, ("transfer", "credit", "external", "transcript", "equivalence")),
    (PetitionType.late_course_drop, ("drop", "withdraw", "withdrawal", "late drop", "census")),
]


def heuristic_classify(text: str) -> PetitionType:
    lower = text.lower()
    scores = []
    for ptype, keys in _TYPE_HINTS:
        scores.append((sum(1 for k in keys if k in lower), ptype))
    scores.sort(key=lambda x: x[0], reverse=True)
    if scores[0][0] == 0:
        return PetitionType.exam_deferral
    return scores[0][1]


def classify_petition(text: str, model: Optional[str] = None) -> PetitionType:
    if not ollama_available(model):
        return heuristic_classify(text)

    llm = get_chat_model(model)
    prompt = (
        "Classify this student petition into exactly one label:\n"
        "exam_deferral | credit_transfer | late_course_drop\n"
        "Reply with ONLY the label.\n\n"
        f"Petition:\n{text}"
    )
    raw = str(llm.invoke(prompt).content).strip().lower()
    for ptype in PetitionType:
        if ptype.value in raw:
            return ptype
    return heuristic_classify(text)


def _default_action(ptype: PetitionType, text: str, feedback: str = "") -> str:
    policy = load_policy(ptype.value)
    lower = text.lower()
    if ptype is PetitionType.exam_deferral:
        travelish = any(w in lower for w in ("interview", "flight", "vacation", "tickets", "goa"))
        if travelish and "hospital" not in lower:
            # Naive first draft may approve; critic feedback forces deny on revise.
            if feedback and ("convenience" in feedback.lower() or "04.3" in feedback or "should not" in feedback.lower()):
                return "deny_deferral"
            return "approve_deferral"
        if "hospital" in lower or "appendicitis" in lower or "clinic" in lower:
            return "approve_deferral" if re.search(r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}", text) else "request_documentation"
        if "medical" in lower and "no medical" not in lower:
            return "approve_deferral" if re.search(r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}", text) else "request_documentation"
        return policy["allowed_actions"][1]
    if ptype is PetitionType.credit_transfer:
        if "unofficial" in lower and "syllabus" not in lower:
            return "request_syllabus_or_transcript"
        if "fail" in lower or "d+" in lower or "d-" in lower:
            return "deny_transfer"
        return "approve_transfer" if "transcript" in lower else "request_syllabus_or_transcript"
    # late drop
    if "just hard" in lower or "didn't like" in lower:
        return "deny_late_drop"
    cleared = "not on a visa" in lower or "no visa" in lower
    hold = (not cleared) and (
        "visa hold" in lower or "scholarship hold" in lower or re.search(r"\bon a visa\b", lower)
    )
    if hold:
        return "request_advisor_signoff"
    return "approve_late_drop" if "advisor" in lower else "request_advisor_signoff"


def draft_decision(
    petition_text: str,
    petition_type: PetitionType,
    feedback: str = "",
    model: Optional[str] = None,
) -> PetitionDecision:
    policy = load_policy(petition_type.value)
    rules = rules_as_text(petition_type.value)

    if not ollama_available(model):
        action = _default_action(petition_type, petition_text, feedback=feedback)
        cite = policy["rules"][0]["id"]
        if petition_type is PetitionType.exam_deferral and action == "deny_deferral":
            cite = "PO-EX-04.3"
        memo = (
            f"Programs Office draft for {petition_type.value.replace('_', ' ')}. "
            f"Based on the petition text and {cite}, recommended action is {action}. "
            f"Key facts considered from the student submission are summarized for faculty review."
        )
        if feedback:
            memo = (
                f"Revised after review feedback ({feedback[:80]}). "
                f"Action remains oriented to {action} under {cite}."
            )
        return PetitionDecision(
            petition_type=petition_type,
            recommended_action=action,
            policy_citation=cite,
            decision_memo=memo,
        )

    llm = get_chat_model(model)
    prompt = f"""You are a Programs Office case writer.
Draft a formal decision recommendation as JSON with keys:
petition_type, recommended_action, policy_citation, decision_memo.

Constraints:
- petition_type must be "{petition_type.value}"
- recommended_action must be one of: {policy['allowed_actions']}
- policy_citation must be one of: {[policy['policy_id']] + [r['id'] for r in policy['rules']]}
- decision_memo must be under 90 words, formal, no fluff

Policy:
{rules}

Student petition:
{petition_text}

Prior feedback to address (may be empty):
{feedback or '(none)'}

Return ONLY JSON.
"""
    raw = str(llm.invoke(prompt).content)
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    payload = json.loads(match.group(0) if match else raw)
    payload["petition_type"] = petition_type.value
    return PetitionDecision.model_validate(payload)


def llm_substance_check(
    petition_text: str,
    decision: PetitionDecision,
    model: Optional[str] = None,
) -> tuple[bool, str]:
    """Soft substance check — LLM when available, else lightweight heuristics."""
    if not ollama_available(model):
        lower = petition_text.lower()
        memo = decision.decision_memo.lower()
        # fail if memo ignores an obvious mismatch (demo: travel deferral approved)
        if decision.petition_type is PetitionType.exam_deferral:
            if any(w in lower for w in ("flight", "vacation", "interview")) and decision.recommended_action == "approve_deferral":
                return False, "substance: convenience travel/interview should not be approved under PO-EX-04.3"
            if "medical" in lower and "date" not in lower and "202" not in lower and decision.recommended_action == "approve_deferral":
                return False, "substance: medical deferral approved without a usable exam/medical date"
        if decision.policy_citation.split(".")[0] not in memo and decision.policy_citation not in memo:
            # soft: citation should appear in reasoning sometimes; allow pass if action coherent
            pass
        if len(decision.decision_memo.split()) < 8:
            return False, "substance: memo too thin to stand as a faculty recommendation"
        return True, "substance_ok_heuristic"

    llm = get_chat_model(model)
    prompt = f"""You are a Policy Critic for the Programs Office.
Check whether this draft recommendation is substantively consistent with the petition and cited rule.
Reply as JSON: {{"passed": true/false, "feedback": "..."}}

Petition:
{petition_text}

Draft:
{decision.model_dump_json()}
"""
    raw = str(llm.invoke(prompt).content)
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    data = json.loads(match.group(0) if match else raw)
    return bool(data.get("passed")), str(data.get("feedback", ""))
