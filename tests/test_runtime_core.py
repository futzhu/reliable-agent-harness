import asyncio

from pydantic import BaseModel

from reliable_agent_harness import Runtime, RuntimeConfig, ToolRegistry, ToolSpec


class Args(BaseModel):
    value: int


def test_idempotent_tool_execution(tmp_path):
    calls = []

    def tool(value: int):
        calls.append(value)
        return {"tool_name": "read", "status": "success", "evidence_ids": ["e1"], "data": {"value": value}}

    registry = ToolRegistry()
    registry.register(ToolSpec(name="read", callable=tool, args_model=Args, read_only=True))
    runtime = Runtime(registry, RuntimeConfig(
        checkpoint_path=str(tmp_path / "state.sqlite"),
        trace_path=str(tmp_path / "trace.jsonl"),
    ))
    first = asyncio.run(runtime.execute_tool("read", {"value": 1}, idempotency_key="same"))
    second = asyncio.run(runtime.execute_tool("read", {"value": 1}, idempotency_key="same"))
    assert first == second
    assert calls == [1]


def test_dag_rejects_cycles(tmp_path):
    registry = ToolRegistry()
    registry.register(ToolSpec(name="read", callable=lambda value: {"value": value}, args_model=Args, read_only=True))
    runtime = Runtime(registry, RuntimeConfig(
        checkpoint_path=str(tmp_path / "state.sqlite"),
        trace_path=str(tmp_path / "trace.jsonl"),
    ))
    try:
        runtime.topological_order({"a": {"depends_on": ["b"]}, "b": {"depends_on": ["a"]}})
    except ValueError as exc:
        assert "cycle" in str(exc)
    else:
        raise AssertionError("cycle was not rejected")
