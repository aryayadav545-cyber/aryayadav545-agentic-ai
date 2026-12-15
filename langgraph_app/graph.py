from __future__ import annotations

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from .nodes import (
    after_critic,
    classify_node,
    faculty_hitl,
    finalize,
    policy_critic,
    revise_after_hitl,
    revise_draft,
    specialist_credit_transfer,
    specialist_exam_deferral,
    specialist_late_course_drop,
)
from .state import PetitionState


def build_graph() -> StateGraph:
    g = StateGraph(PetitionState)

    g.add_node("classify", classify_node)
    g.add_node("specialist_exam_deferral", specialist_exam_deferral)
    g.add_node("specialist_credit_transfer", specialist_credit_transfer)
    g.add_node("specialist_late_course_drop", specialist_late_course_drop)
    g.add_node("policy_critic", policy_critic)
    g.add_node("revise_draft", revise_draft)
    g.add_node("faculty_hitl", faculty_hitl)
    g.add_node("revise_after_hitl", revise_after_hitl)
    g.add_node("finalize", finalize)

    g.add_edge(START, "classify")
    # classify uses Command(goto=specialist_*)
    for specialist in (
        "specialist_exam_deferral",
        "specialist_credit_transfer",
        "specialist_late_course_drop",
    ):
        g.add_edge(specialist, "policy_critic")

    g.add_conditional_edges(
        "policy_critic",
        after_critic,
        {
            "revise_draft": "revise_draft",
            "faculty_hitl": "faculty_hitl",
        },
    )
    # revise_draft / faculty_hitl / revise_after_hitl navigate via Command
    g.add_edge("finalize", END)
    return g


def compile_graph(checkpointer: MemorySaver | None = None):
    saver = checkpointer or MemorySaver()
    return build_graph().compile(checkpointer=saver)
