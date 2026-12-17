# Comparative architecture defense

PetitionGate is the Programs Office desk from the paper, not a rewritten domain. The interesting part is where control stays in Python versus where an LLM is allowed to speak.

## Why these primitives sit where they do

**Classification → specialist routing (LangGraph `Command`, CrewAI `@router`)**  
The category decision is a closed set of three labels. Once chosen, the graph must load that category’s JSON and stay there. LangGraph’s `Command(goto=...)` makes the branch explicit in the return value of `classify`. CrewAI’s `@router` returns the same labels as listen targets. Both beat burying `if/elif` inside a single mega-prompt.

**Specialist draft (LLM)**  
Wording a faculty-facing memo is generative. The LLM sees only the loaded rulebook for that lane (`policies/*.json`) plus the petition text. It does not get to invent new policy ids.

**Deterministic guardrail (Python, shared)**  
`shared/guardrails.py` enforces: memo ≤ 90 words, `policy_citation` ∈ known rule ids for that type, `recommended_action` ∈ `allowed_actions`. This runs in the LangGraph `policy_critic` node and as a CrewAI Task `guardrail=`. Hard shape checks do not belong in the LLM — they are cheap, stable, and easy to fail on purpose in a demo.

**LLM substance check (after the hard check)**  
Only if the deterministic check passes do we ask the model whether the recommendation actually fits the petition (e.g. vacation travel must not be an approved deferral). Cap is two automated revisions (`revision_count`), then we escalate to faculty anyway.

**HITL (`interrupt` / persisted faculty gate)**  
Issuing the decision is a human act. LangGraph freezes with `interrupt()` and resumes via `Command(resume=...)`. Reject/edit paths call `revise_after_hitl` / specialist re-draft and **never** re-enter `classify`. That constraint is easy to break and easy to demonstrate.

**Telemetry / `@persist`**  
LangGraph appends structured `events` through a reducer and tags the run (`petitiongate`, `langgraph`). CrewAI marks the Flow with `@persist()` so a faculty pause can resume without losing `petition_type`.

## Deterministic Python vs LLM (placement summary)

| Step | Owner | Reason |
|---|---|---|
| Load JSON rules | Python | Source of truth |
| Route to specialist | Graph/Flow primitive | Closed label set |
| Draft memo | LLM | Language generation |
| Word count + citation + allowed action | Python guardrail | Must be exact |
| Substance critique | LLM | Needs reading comprehension |
| Revision cap | Python counter | Must not drift |
| Approve / edit / reject | Human | Paper requirement |
| Final `PetitionDecision` | Pydantic | Paper schema |

## One concrete LangGraph → CrewAI porting tradeoff

**HITL resume semantics.**  
In LangGraph, `interrupt()` + checkpointer + `Command(resume=...)` is a first-class pause: the graph literally stops inside `faculty_hitl`, and reject edges are normal `Command(goto=revise_after_hitl)` transitions that skip `classify` by construction.

CrewAI Flow gives `@persist()` and a faculty gate, but there is no identical `interrupt()` graph node. The pause is modeled as “no `hitl_action` yet → persist and return `awaiting_hitl`”, then a later kickoff/restore supplies the faculty payload. Functionally we can match Approve/Edit/Reject-without-reclassify, but the control surface is coarser: you reason about restored Flow state ids instead of a thread’s next executable node. That is the tradeoff we hit while keeping behavioral parity — not agent count, not prompts.
