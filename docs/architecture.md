# Architecture

The release has two execution surfaces:

1. `runtime.py` is the framework-independent runtime. `ToolRegistry` validates schemas and permissions; `Runtime` owns state transitions, tool execution, bounded async DAG scheduling, idempotency, checkpoint writes, and event traces.
2. `graph.py` and `optimized.py` preserve the LangGraph integration reference. They are optional live integration code and require the private business tool/database layer that is not shipped here.

The public offline path uses only `runtime.py` and `verification.py`. It intentionally does not create a fake model call. The demo exercises a real tool registration, schema validation, checkpoint write, evidence propagation, and deterministic verification.
