from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

import yaml
from crewai import Agent, Crew, LLM, Process, Task

from shared.guardrails import crewai_task_guardrail
from shared.llm import DEFAULT_MODEL, OLLAMA_BASE, draft_decision, ollama_available
from shared.policy_loader import rules_as_text
from shared.schema import PetitionDecision, PetitionType

CONFIG_DIR = Path(__file__).resolve().parent / "config"


def _load_yaml(name: str) -> dict[str, Any]:
    with (CONFIG_DIR / name).open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def build_llm() -> Optional[LLM]:
    if not ollama_available():
        return None
    # CrewAI / LiteLLM style local endpoint
    return LLM(
        model=f"ollama/{DEFAULT_MODEL}",
        base_url=OLLAMA_BASE,
        temperature=0.1,
        api_key=os.environ.get("OLLAMA_API_KEY", "ollama"),
    )


def build_agents(llm: Optional[LLM] = None) -> dict[str, Agent]:
    raw = _load_yaml("agents.yaml")
    agents: dict[str, Agent] = {}
    for key, cfg in raw.items():
        agents[key] = Agent(
            role=cfg["role"],
            goal=cfg["goal"],
            backstory=cfg["backstory"],
            llm=llm,
            verbose=False,
            allow_delegation=False,
        )
    return agents


def build_draft_task(
    agents: dict[str, Agent],
    *,
    petition_text: str,
    petition_type: str,
    feedback: str = "",
) -> Task:
    tasks_cfg = _load_yaml("tasks.yaml")["draft_recommendation"]
    description = tasks_cfg["description"].format(
        petition_type=petition_type,
        policy_text=rules_as_text(petition_type),
        petition_text=petition_text,
        feedback=feedback or "(none)",
    )
    return Task(
        description=description,
        expected_output=tasks_cfg["expected_output"],
        agent=agents["policy_drafter"],
        output_pydantic=PetitionDecision,
        guardrail=crewai_task_guardrail,  # deterministic Task Guardrail
        guardrail_max_retries=1,
    )


def run_specialist_crew(
    *,
    petition_text: str,
    petition_type: str,
    feedback: str = "",
) -> PetitionDecision:
    """Flow-outside / Crew-inside: one specialist crew per routed category."""
    llm = build_llm()
    if llm is None:
        # Local fallback keeps the pipeline explainable when Ollama is down.
        decision = draft_decision(
            petition_text,
            PetitionType(petition_type),
            feedback=feedback,
        )
        ok, msg = crewai_task_guardrail(type("T", (), {"pydantic": decision})())
        if not ok:
            # one deterministic repair attempt: force a valid citation/action
            from shared.policy_loader import load_policy

            policy = load_policy(petition_type)
            decision.policy_citation = policy["rules"][0]["id"]
            decision.recommended_action = policy["allowed_actions"][1]
            decision.decision_memo = (
                f"Revised draft under {decision.policy_citation}: case needs "
                f"{decision.recommended_action.replace('_', ' ')}. Faculty should "
                f"confirm documents before issuance. Feedback noted: {feedback[:60]}"
            )
            ok, msg = crewai_task_guardrail(type("T", (), {"pydantic": decision})())
            if not ok:
                raise RuntimeError(f"guardrail still failing after repair: {msg}")
        return decision

    agents = build_agents(llm)
    task = build_draft_task(
        agents,
        petition_text=petition_text,
        petition_type=petition_type,
        feedback=feedback,
    )
    crew = Crew(
        agents=[agents["policy_drafter"]],
        tasks=[task],
        process=Process.sequential,
        verbose=False,
    )
    result = crew.kickoff()
    if getattr(result, "pydantic", None) is not None:
        return result.pydantic  # type: ignore[return-value]
    return PetitionDecision.model_validate_json(str(result))
