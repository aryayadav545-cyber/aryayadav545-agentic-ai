from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from crewai_app.flow import PetitionGateFlow  # noqa: E402
from shared.llm import DEFAULT_MODEL, ollama_available  # noqa: E402
from shared.schema import PetitionDecision  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="PetitionGate CrewAI Flow runner")
    p.add_argument("--petition", help="path to petition text")
    p.add_argument("--text", help="inline petition text")
    p.add_argument("--hitl", choices=["approve", "edit", "reject", "pause"], default="approve")
    p.add_argument("--feedback", default="deadline already passed — revise the memo")
    p.add_argument("--show-events", action="store_true")
    p.add_argument("--resume-id", help="restore persisted flow state id then apply --hitl")
    args = p.parse_args(argv)

    if args.resume_id:
        flow = PetitionGateFlow()
        inputs = {
            "id": args.resume_id,
            "hitl_action": None if args.hitl == "pause" else args.hitl,
            "hitl_feedback": args.feedback,
        }
        result = flow.kickoff(inputs=inputs, restore_from_state_id=args.resume_id)
    else:
        if not args.petition and not args.text:
            raise SystemExit("provide --petition or --text")
        text = args.text or Path(args.petition).read_text(encoding="utf-8")
        print(f"ollama_available={ollama_available()} model={DEFAULT_MODEL}")
        flow = PetitionGateFlow()
        inputs = {
            "petition_text": text,
            "hitl_action": None if args.hitl == "pause" else args.hitl,
            "hitl_feedback": args.feedback,
        }
        if args.hitl == "edit":
            # placeholder; real edit filled after a first draft — for one-shot demo we
            # let the flow draft first via a pause... simpler: pre-seed empty and
            # switch to approve-after path. For edit demo, run pause then resume.
            inputs["hitl_action"] = "approve"  # replaced below after dry structure
            # Actually for edit we need a draft first. Two-step:
            inputs["hitl_action"] = None

        result = flow.kickoff(inputs=inputs)

        if args.hitl == "edit" and isinstance(result, dict) and result.get("status") == "awaiting_hitl":
            draft = dict(result["draft"])
            draft["decision_memo"] = "Faculty edit: " + draft.get("decision_memo", "")[:200]
            state_id = result.get("state_id") or str(flow.state.id)
            flow2 = PetitionGateFlow()
            result = flow2.kickoff(
                inputs={
                    "hitl_action": "edit",
                    "hitl_edited": draft,
                    "hitl_feedback": args.feedback,
                },
                restore_from_state_id=state_id,
            )

        if args.hitl == "pause" and isinstance(result, dict):
            print("--- paused for HITL ---")
            print(json.dumps(result, indent=2, default=str))
            print(f"resume with: python -m crewai_app.run --resume-id {result.get('state_id') or flow.state.id} --hitl approve")
            return 0

    print(json.dumps(result, indent=2, default=str))
    if isinstance(result, dict) and result.get("final_decision"):
        PetitionDecision.model_validate(result["final_decision"])
        nodes = [e.get("node") for e in result.get("events", [])]
        if args.hitl == "reject":
            if any(n == "revise_after_hitl" for n in nodes) and nodes.count("classify") == 1:
                print("HITL reject check: classify once only (ok)")
            else:
                print("WARNING: unexpected classify/revise pattern", nodes)
                return 2
    if args.show_events and isinstance(result, dict):
        print("--- events ---")
        print(json.dumps(result.get("events", []), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
