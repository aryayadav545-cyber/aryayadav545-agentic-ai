# PetitionGate — Programs Office Policy Desk

STAI343 end-term (Arya Yadav). Local agent desk that triages student petitions into **Exam Deferral**, **Credit Transfer**, or **Late Course Drop**, drafts a recommendation against a tiny JSON rulebook, runs a Policy Critic (deterministic + LLM, max 2 revisions), then pauses for faculty Approve / Edit / Reject-with-feedback **without re-running classification**.

Two implementations of the same workflow:

1. **LangGraph (primary)** — `StateGraph`, `Command`, checkpointer, `interrupt()` / `Command(resume=...)`, telemetry tags  
2. **CrewAI (variant)** — Flow outside / Crew inside, `agents.yaml` + `tasks.yaml`, `output_pydantic`, Task Guardrail, `@router`, `@persist()`

No cloud API keys. Ollama only.

Repository: https://github.com/aryayadav545-cyber/aryayadav545-agentic-ai

## Layout

```
policies/               # per-category institutional rules (JSON)
shared/                 # PetitionDecision, guardrails, policy loader, llm helpers
langgraph_app/          # primary graph
crewai_app/             # Flow + Crew parity
  config/agents.yaml
  config/tasks.yaml
fixtures/petitions/     # 6 goldens (2 per category: happy + should-fail)
docs/architecture.md    # Mermaid LangGraph + CrewAI diagrams (.mmd sources, .png and .svg renders)
docs/requirements-checklist.md  # paper requirement -> file map
walkthrough.ipynb       # run everything cell by cell
DEFENSE.md              # primitive placement + one porting tradeoff
scripts/demo_failures.py
```

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Ollama (local)
ollama pull llama3.2:3b   # default model; override with: export OLLAMA_MODEL=<name>
ollama serve              # if not already running
```

If Ollama or the model is not available, both runners fall back to a simple keyword classifier and drafter, so routing, guardrails, the HITL pause and the schema checks still run. Install the model to exercise the LLM drafting and substance check.

## Run LangGraph (primary)

```bash
# happy path → HITL approve
python -m langgraph_app.run \
  --petition fixtures/petitions/deferral_happy.txt \
  --hitl approve --show-events

# HITL reject (no re-classify) then auto-approve second pause
python -m langgraph_app.run \
  --petition fixtures/petitions/late_drop_happy.txt \
  --hitl reject --feedback "deadline already passed — revise memo" --show-events
```

Resume mechanics (what the CLI wraps):

1. Graph hits `faculty_hitl` → `interrupt({draft, ...})`  
2. Faculty payload resumed with `Command(resume={"action": "approve"|"edit"|"reject", ...})`  
3. Reject goes to `revise_after_hitl` → same specialist; `classify` is not re-entered  

Telemetry: run config includes `tags=["petitiongate","langgraph","primary"]` and state `events` (reducer-appended).

## Run CrewAI (variant)

```bash
python -m crewai_app.run \
  --petition fixtures/petitions/credit_happy.txt \
  --hitl approve --show-events

# persist pause, then resume
python -m crewai_app.run --petition fixtures/petitions/credit_happy.txt --hitl pause
python -m crewai_app.run --resume-id <state_id> --hitl approve
```

## Notebook walkthrough

Open the project folder in VS Code, open `walkthrough.ipynb` (Jupyter extension) and pick the repo's `.venv` as the kernel.
Run the cells top to bottom from the repo root; each stage has its own heading and imports the repo code directly.
The notebook checks for Ollama in its first cell and prints what to do if the model is missing.

## Three scripted failure demos

```bash
python scripts/demo_failures.py
```

1. **Guardrail trip** — memo >90 words + fake citation → deterministic fail  
2. **Critic revision** — travel deferral with a seeded bad first draft (fake citation) → critic fails, revision loop runs, `revision_count` ≥ 1  
3. **HITL reject** — faculty reject feedback → `revise_after_hitl` with `classify` exactly once  

## Fixtures

| File | Category | Intent |
|---|---|---|
| `deferral_happy.txt` | exam_deferral | documented medical deferral |
| `deferral_should_fail.txt` | exam_deferral | travel convenience (should not approve) |
| `credit_happy.txt` | credit_transfer | official transcript + syllabus |
| `credit_should_fail.txt` | credit_transfer | pass/fail bootcamp screenshot |
| `late_drop_happy.txt` | late_course_drop | advisor sign-off, documented cause |
| `late_drop_should_fail.txt` | late_course_drop | “just hard”, no advisor |

## Paper deliverables checklist

- [x] Mermaid LangGraph architecture (nodes, conditional edges, subgraphs, HITL) — `docs/architecture.md` / `docs/langgraph.mmd`  
- [x] CrewAI Flow diagram — same + `docs/crewai_flow.mmd`  
- [x] LangGraph primary on Ollama-capable stack (`StateGraph`, schemas/reducers, `Command`/`Send`, checkpointer, `interrupt`/`resume`, telemetry)  
- [x] CrewAI Flow→Crew (`agents.yaml`, `tasks.yaml`, `output_pydantic`, deterministic Task Guardrail, `@router`, `@persist()`)  
- [x] `DEFENSE.md` — primitives, deterministic vs LLM, one concrete porting tradeoff  
- [x] Shared schema/guardrails/policy loader; Pydantic fields exactly as specified  
