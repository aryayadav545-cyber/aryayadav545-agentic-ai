# PetitionGate architecture

## LangGraph (primary)

```mermaid
flowchart TB
  subgraph Intake
    START([START]) --> classify[classify]
  end

  subgraph Specialists["Specialist handlers (rules loaded per category)"]
    classify -->|Command goto| S1[specialist_exam_deferral]
    classify -->|Command goto| S2[specialist_credit_transfer]
    classify -->|Command goto| S3[specialist_late_course_drop]
  end

  subgraph CriticLoop["Reflection + deterministic guardrail"]
    S1 --> critic[policy_critic]
    S2 --> critic
    S3 --> critic
    critic -->|fail and revisions under 2| revise[revise_draft]
    revise -->|Command goto same specialist<br/>no re-classify| S1
    revise -->|Command| S2
    revise -->|Command| S3
    critic -->|pass or cap hit| HITL
  end

  subgraph HITL["Human-in-the-loop pause"]
    HITL[faculty_hitl<br/>interrupt]
    HITL -->|Approve / Edit<br/>Command resume| FIN[finalize]
    HITL -->|Reject + feedback<br/>Command → revise_after_hitl| RAH[revise_after_hitl]
    RAH -->|same petition_type only| S1
    RAH --> S2
    RAH --> S3
  end

  FIN --> END([END])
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
