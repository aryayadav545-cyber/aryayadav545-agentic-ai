# PetitionGate architecture

## LangGraph (primary)

```mermaid
flowchart TB
  START([START]) --> classify

  subgraph Intake["Intake (runs once per petition)"]
    classify[classify]
  end

  classify -->|"Command goto by petition_type"| Specialists

  subgraph Specialists["Specialist handlers (rules loaded per category)"]
    direction LR
    S1[specialist_exam_deferral]
    S2[specialist_credit_transfer]
    S3[specialist_late_course_drop]
  end

  S1 --> critic
  S2 --> critic
  S3 --> critic

  subgraph CriticLoop["Reflection: deterministic guardrail + LLM check, max 2 revisions"]
    critic[policy_critic]
    revise[revise_draft]
    critic -->|"fail and revision_count under 2"| revise
  end

  revise -->|"Command goto same specialist (no re-classify)"| Specialists
  critic -->|"pass, or revision cap hit"| faculty_hitl

  subgraph HumanGate["Human-in-the-loop"]
    faculty_hitl{{"faculty_hitl: interrupt() PAUSE, checkpointed"}}
    revise_after_hitl[revise_after_hitl]
    faculty_hitl -->|"reject + feedback"| revise_after_hitl
  end

  revise_after_hitl -->|"same petition_type (no re-classify)"| Specialists
  faculty_hitl -->|"approve, or edit (Command resume)"| finalize[finalize]
  finalize --> END([END])

  classDef pause fill:#ffe08a,stroke:#b8860b,stroke-width:3px;
  class faculty_hitl pause;
```

Notes:
- Adaptive routing uses `Command(goto=...)` from `classify` (also `Send` helper exported for viva).
- State schema: `PetitionState` with an `events` reducer for telemetry.
- Checkpointer: `MemorySaver` (swap for Sqlite in longer sessions).
- HITL: `interrupt()` → resume with `Command(resume={action, feedback, edited_decision})`.

## CrewAI Flow (variant)

```mermaid
flowchart TB
  subgraph FlowOutside["Flow @persist"]
    R[receive_petition / classify once] --> RT{router: route_petition}
    RT -->|exam_deferral| D1[specialist_exam_deferral]
    RT -->|credit_transfer| D2[specialist_credit_transfer]
    RT -->|late_course_drop| D3[specialist_late_course_drop]

    subgraph CrewInside["Crew inside (agents.yaml + tasks.yaml)"]
      D1 --> C1[policy_drafter Task<br/>output_pydantic + guardrail]
      D2 --> C1
      D3 --> C1
    end

    C1 --> PC[policy_critic]
    PC --> AC{router: after_critic}
    AC -->|needs_auto_revise| AR[auto_revise ≤2]
    AR --> PC
    AC -->|to_faculty_gate| FG[faculty_gate HITL]
    FG -->|approve/edit| FZ[finalize]
    FG -->|reject feedback| REV[revise_after_hitl<br/>same petition_type]
    REV --> FZ
    FG -->|no hitl yet| PAUSE[[persisted pause]]
  end
```

Parity target: same categories, same shared `PetitionDecision`, same deterministic guardrail, same max-2 critic loop, same “reject does not re-classify” rule.
