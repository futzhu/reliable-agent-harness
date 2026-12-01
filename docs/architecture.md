# Architecture

```mermaid
flowchart LR
    U[User request] --> L[LLM Adapter]
    L --> R[Agent Runtime]
    R --> T[Tool Registry]
    T --> V[Pydantic Schema Validation]
    V --> X[Tool Execution]
    X --> M[Evidence Memory]
    M --> G[Evidence Gate]
    G --> S[Terminal Status]
    R --> D[Asyncio DAG / Semaphore]
    R --> O[Observation Masking]
    R --> C[SQLite Checkpoint]
    R --> E[JSONL Event Trace]
    G --> H[Human Review]
```

The release has two execution surfaces:

1. `runtime.py` is the framework-independent runtime. `ToolRegistry` validates schemas and permissions; `Runtime` owns state transitions, tool execution, bounded async DAG scheduling, idempotency, checkpoint writes, and event traces.
2. `graph.py` and `optimized.py` preserve the LangGraph integration reference. They are optional live integration code and require the private business tool/database layer that is not shipped here.

The public offline path uses only `runtime.py` and `verification.py`. It intentionally does not create a fake model call. The demo exercises a real tool registration, schema validation, checkpoint write, evidence propagation, and deterministic verification.

## Scope boundaries

- The public core is the framework-independent runtime, registry, validation, masking, checkpoint, trace, and deterministic verification code.
- `graph.py`, `optimized.py`, and `client.py` are optional LangGraph/Qwen-compatible integration references. They require external live dependencies and authorized business infrastructure.
- The real accident database, videos, visual models, credentials, and private traces are not distributed. The offline demo uses synthetic replay data and is not a live model run.
