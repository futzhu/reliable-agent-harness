# Source map

| Release file | Original source | Role |
|---|---|---|
| `src/reliable_agent_harness/runtime.py` | `backend/agent/runtime_v3.py` | Framework-independent loop, state machine, idempotency, checkpoint and DAG execution |
| `src/reliable_agent_harness/optimized.py` | `backend/agent/optimized.py` | LangGraph optimization reference, Observation Masking, routing and bounded recovery |
| `src/reliable_agent_harness/graph.py` | `backend/agent/graph.py` | Baseline LangGraph graph |
| `src/reliable_agent_harness/verification.py` | `backend/agent/verification_v4.py` | Deterministic evidence checks and risk routing |
| `src/reliable_agent_harness/client.py` | `backend/agent/client.py` | Optional Qwen-compatible client and usage extraction |
| `src/reliable_agent_harness/schemas.py` | `backend/agent/schemas.py` | Structured output schemas |
| `src/reliable_agent_harness/status_protocol.py` | `backend/agent/status_protocol.py` | Terminal safety protocol |

Business database/video adapters and raw experiment directories are intentionally excluded. They depend on private infrastructure and sensitive data.
