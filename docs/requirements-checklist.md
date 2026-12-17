# STAI343 requirement checklist

| Paper requirement | Where it is met |
|---|---|
| Programs Office scenario, 3 categories, local rule files | `policies/exam_deferral.json`, `credit_transfer.json`, `late_course_drop.json`, `shared/policy_loader.py` |
| Adaptive routing to a specialist loaded with that category's rules | `classify_node` in `langgraph_app/nodes.py` (`Command(goto=...)`); `@router route_petition` in `crewai_app/flow.py` |
| Policy Critic: deterministic check | `shared/guardrails.py` `deterministic_policy_check` (under 90 words, known policy id, allowed action) |
| Policy Critic: LLM substance check | `llm_substance_check` in `shared/llm.py`, called after the deterministic check passes |
| Max 2 automated revisions | `MAX_REVISIONS = 2` in `langgraph_app/nodes.py` and `crewai_app/flow.py` |
| HITL freeze before the final decision | `interrupt()` in `faculty_hitl`; CrewAI `faculty_gate` with `@persist()` |
| Approve / Edit / Reject with feedback | `HitlDecision` in `shared/schema.py`; handled in both `faculty_hitl` and `faculty_gate` |
| Reject does not re-run classification | `revise_after_hitl` goes straight to the specialist; checked in `scripts/demo_failures.py` demo 3 and the notebook |
| Pydantic output with the 4 fields | `PetitionDecision` in `shared/schema.py` |
| Mermaid diagram: nodes, conditional edges, subgraphs, HITL pause | `docs/langgraph.mmd`, `docs/langgraph.png`, `docs/langgraph.svg`, `docs/architecture.md` |
| CrewAI Flow diagram | `docs/crewai_flow.mmd`, `docs/crewai_flow.png`, `docs/crewai_flow.svg` |
| LangGraph on local Ollama (`StateGraph`) | `langgraph_app/graph.py`, `shared/llm.py` (default `llama3.2:3b`) |
| Explicit state schema and reducers | `PetitionState`, `append_events` in `langgraph_app/state.py` |
| `Command` or `Send` | `Command` in every routing node; `Send` helper `fanout_demo_send` |
| Checkpointer with `interrupt()` / `Command(resume=...)` | `MemorySaver` in `compile_graph`; `langgraph_app/run.py` |
| Structured telemetry | run tags and metadata in `langgraph_app/run.py`; reducer-appended `events` in state |
| CrewAI Flow outside, Crew inside | `crewai_app/flow.py`, `crewai_app/crew_factory.py` |
| `agents.yaml`, `tasks.yaml` | `crewai_app/config/agents.yaml`, `crewai_app/config/tasks.yaml` |
| `output_pydantic` and Task Guardrail | `build_draft_task` in `crewai_app/crew_factory.py` (`guardrail=crewai_task_guardrail`) |
| `@router` and `@persist()` | `crewai_app/flow.py` |
| Comparative defense: primitive placement and one porting tradeoff | `DEFENSE.md` |
| Failure tracing for the viva | `scripts/demo_failures.py`, `walkthrough.ipynb` |
| Single repository, no cloud keys | whole repo; Ollama only |
