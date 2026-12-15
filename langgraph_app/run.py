from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from langgraph.types import Command

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from langgraph_app.graph import compile_graph  # noqa: E402
from langgraph_app.state import empty_state  # noqa: E402
from shared.llm import ollama_available, DEFAULT_MODEL  # noqa: E402
from shared.schema import PetitionDecision  # noqa: E402


def _read_petition(path: str | None, inline: str | None) -> str:
    if inline:
        return inline
    if not path:
        raise SystemExit("provide --petition FILE or --text ...")
    return Path(path).read_text(encoding="utf-8")


def run_until_hitl(petition_text: str, thread_id: str = "desk-1"):
    graph = compile_graph()
    config = {
        "configurable": {"thread_id": thread_id},
        "tags": ["petitiongate", "langgraph", "primary"],
        "metadata": {
            "project": "PetitionGate",
            "model": DEFAULT_MODEL,
            "ollama": ollama_available(),
        },
    }
    result = graph.invoke(empty_state(petition_text), config=config)
    return graph, config, result


def resume_hitl(graph, config, action: str, feedback: str = "", edited: dict | None = None):
    payload: dict = {"action": action, "feedback": feedback or None}
    if edited:
        payload["edited_decision"] = edited
    return graph.invoke(Command(resume=payload), config=config)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="PetitionGate LangGraph runner")
    p.add_argument("--petition", help="path to petition text file")
    p.add_argument("--text", help="inline petition text")
    p.add_argument("--thread-id", default="desk-1")
    p.add_argument(
        "--hitl",
        choices=["approve", "edit", "reject"],
        default="approve",
        help="faculty action used when the graph pauses",
    )
    p.add_argument("--feedback", default="deadline already passed — revise memo")
    p.add_argument("--show-events", action="store_true")
    args = p.parse_args(argv)

    petition = _read_petition(args.petition, args.text)
    print(f"ollama_available={ollama_available()} model={DEFAULT_MODEL}")

    graph, config, paused = run_until_hitl(petition, thread_id=args.thread_id)
    snap = graph.get_state(config)
    print("--- interrupted for HITL ---")
    print(json.dumps(snap.tasks[0].interrupts[0].value if snap.tasks else paused.get("draft"), indent=2, default=str))

    edited = None
    if args.hitl == "edit" and paused.get("draft"):
        edited = dict(paused["draft"])
        edited["decision_memo"] = "Faculty edit: " + edited.get("decision_memo", "")[:200]

    final = resume_hitl(graph, config, args.hitl, feedback=args.feedback, edited=edited)

    # reject path returns to specialist → critic → HITL again; auto-approve second pass for CLI convenience
    snap = graph.get_state(config)
    if snap.next:
        print("--- second HITL pause (after reject/revise); auto-approving ---")
        final = resume_hitl(graph, config, "approve")

    decision = final.get("final_decision")
    print("--- final PetitionDecision ---")
    print(json.dumps(decision, indent=2))
    PetitionDecision.model_validate(decision)

    if args.show_events:
        print("--- telemetry events ---")
        print(json.dumps(final.get("events", []), indent=2))

    # sanity: classification happened once at start; reject path must not re-add classify after first
    nodes = [e.get("node") for e in final.get("events", [])]
    if args.hitl == "reject":
        classify_idxs = [i for i, n in enumerate(nodes) if n == "classify"]
        revise_idxs = [i for i, n in enumerate(nodes) if n == "revise_after_hitl"]
        if classify_idxs and revise_idxs and any(c > revise_idxs[0] for c in classify_idxs):
            print("WARNING: classify ran after HITL reject — violates paper constraint")
            return 2
        print("HITL reject check: classify was not re-run after reject (ok)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
