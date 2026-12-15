from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

POLICY_DIR = Path(__file__).resolve().parent.parent / "policies"

_FILE_BY_TYPE = {
    "exam_deferral": "exam_deferral.json",
    "credit_transfer": "credit_transfer.json",
    "late_course_drop": "late_course_drop.json",
}


@lru_cache(maxsize=8)
def load_policy(petition_type: str) -> dict[str, Any]:
    if petition_type not in _FILE_BY_TYPE:
        raise KeyError(f"unknown petition_type: {petition_type}")
    path = POLICY_DIR / _FILE_BY_TYPE[petition_type]
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def list_policy_ids(petition_type: str) -> list[str]:
    policy = load_policy(petition_type)
    ids = [policy["policy_id"]]
    ids.extend(rule["id"] for rule in policy.get("rules", []))
    return ids


def known_citation_roots() -> set[str]:
    roots: set[str] = set()
    for ptype in _FILE_BY_TYPE:
        policy = load_policy(ptype)
        roots.add(policy["policy_id"])
        roots.update(rule["id"] for rule in policy.get("rules", []))
    return roots


def rules_as_text(petition_type: str) -> str:
    policy = load_policy(petition_type)
    lines = [f"{policy['policy_id']} — {policy['title']}", policy["summary"], ""]
    for rule in policy["rules"]:
        lines.append(f"- {rule['id']}: {rule['text']}")
    lines.append("")
    lines.append("Allowed actions: " + ", ".join(policy["allowed_actions"]))
    return "\n".join(lines)
