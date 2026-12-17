#!/usr/bin/env python3
"""Three failure demos: guardrail trip, critic-driven revision, HITL reject without re-classification."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from langgraph.types import Command

from langgraph_app import nodes
from langgraph_app.graph import compile_graph
from langgraph_app.state import empty_state
from shared.guardrails import deterministic_policy_check
from shared.llm import draft_decision
from shared.schema import PetitionDecision, PetitionType


def demo_guardrail_trip() -> None:
    print("\n=== Demo 1: deterministic guardrail trip ===")
    bad = PetitionDecision(
        petition_type=PetitionType.exam_deferral,
        recommended_action="approve_deferral",
        policy_citation="PO-FAKE-99",
        decision_memo=" ".join(["word"] * 95),
    )
    ok, msg = deterministic_policy_check(bad)
    print("passed=", ok)
    print("msg=", msg)
    assert not ok


def _bad_first_draft():
    """First specialist call returns a non-compliant draft; later calls use the real drafter."""
    calls = {"n": 0}

    def draft(petition_text, petition_type, feedback="", model=None):
        calls["n"] += 1
        if calls["n"] == 1:
            return PetitionDecision(
                petition_type=petition_type,
                recommended_action="approve_deferral",
                policy_citation="PO-FAKE-99",
                decision_memo="Approved so the student can keep the flight tickets.",
            )
        return draft_decision(petition_text, petition_type, feedback=feedback, model=model)

    return draft


def demo_critic_revision() -> None:
    print("\n=== Demo 2: critic forces revision (travel deferral) ===")
    text = (ROOT / "fixtures/petitions/deferral_should_fail.txt").read_text()
    graph = compile_graph()
    config = {
        "configurable": {"thread_id": "demo-critic"},
        "tags": ["petitiongate", "demo", "critic"],
        "metadata": {"demo": "critic_revision"},
    }
    with patch.object(nodes, "draft_decision", _bad_first_draft()):
        graph.invoke(empty_state(text), config=config)
    state = graph.get_state(config)
    events = state.values.get("events", [])
    critic_events = [e for e in events if e.get("node") == "policy_critic"]
    print("critic events:", json.dumps(critic_events, indent=2))
    print("revision_count=", state.values.get("revision_count"))
    assert any(not e.get("passed") for e in critic_events), "expected at least one critic failure"
    assert int(state.values.get("revision_count") or 0) >= 1
    # resume approve so the demo thread finishes cleanly
    if state.next:
        graph.invoke(Command(resume={"action": "approve"}), config=config)


def demo_hitl_reject_no_reclassify() -> None:
    print("\n=== Demo 3: HITL reject without re-classification ===")
    text = (ROOT / "fixtures/petitions/late_drop_happy.txt").read_text()
    graph = compile_graph()
    config = {
        "configurable": {"thread_id": "demo-hitl"},
        "tags": ["petitiongate", "demo", "hitl"],
        "metadata": {"demo": "hitl_reject"},
    }
    graph.invoke(empty_state(text), config=config)
    final = graph.invoke(
        Command(
            resume={
                "action": "reject",
                "feedback": "deadline already passed — revise memo tone",
            }
        ),
        config=config,
    )
    # after reject the graph will hit HITL again; approve to complete
    snap = graph.get_state(config)
    if snap.next:
        final = graph.invoke(Command(resume={"action": "approve"}), config=config)

    nodes = [e["node"] for e in final.get("events", [])]
    print("node trace:", nodes)
    assert nodes.count("classify") == 1, nodes
    assert "revise_after_hitl" in nodes
    print("classify ran exactly once; reject path preserved petition_type (ok)")


if __name__ == "__main__":
    demo_guardrail_trip()
    demo_critic_revision()
    demo_hitl_reject_no_reclassify()
    print("\nAll three demos completed.")
