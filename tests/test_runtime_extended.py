import asyncio

import pytest
from pydantic import BaseModel, ValidationError

from reliable_agent_harness import Runtime, RuntimeConfig, ToolRegistry, ToolSpec


class Args(BaseModel):
    value: int


class FakeMessage(BaseModel):
    type: str
    content: str
    tool_call_id: str | None = None


def make_runtime(tmp_path, **kwargs):
    registry = ToolRegistry()
    return registry, Runtime(registry, RuntimeConfig(
        checkpoint_path=str(tmp_path / "state.sqlite"),
        trace_path=str(tmp_path / "trace.jsonl"),
        **kwargs,
    ))


def test_schema_validation_and_invalid_parallelism(tmp_path):
    registry, runtime = make_runtime(tmp_path)
    registry.register(ToolSpec(name="read", callable=lambda value: value, args_model=Args, read_only=True))
    with pytest.raises(ValidationError):
        asyncio.run(runtime.execute_tool("read", {"value": "bad"}))
    with pytest.raises(ValueError, match="max_parallel"):
        RuntimeConfig(max_parallel=0)
    with pytest.raises(TypeError):
        RuntimeConfig(max_parallel=1.5)
    with pytest.raises(TypeError):
        RuntimeConfig(max_steps=True)


def test_dag_idempotency_uses_run_and_arguments(tmp_path):
    calls = []

    def read(value):
        calls.append(value)
        return {"value": value}

    registry, runtime = make_runtime(tmp_path)
    registry.register(ToolSpec(name="read", callable=read, args_model=Args, read_only=True))
    asyncio.run(runtime.execute_dag({"node": {"tool": "read", "args": {"value": 1}}}, run_id="r1"))
    asyncio.run(runtime.execute_dag({"node": {"tool": "read", "args": {"value": 2}}}, run_id="r1"))
    asyncio.run(runtime.execute_dag({"node": {"tool": "read", "args": {"value": 2}}}, run_id="r2"))
    asyncio.run(runtime.execute_dag({"node": {"tool": "read", "args": {"value": 2}}}, run_id="r2"))
    assert calls == [1, 2, 2]


def test_timeout_and_idempotent_replay(tmp_path):
    calls = []

    async def slow(value):
        calls.append(value)
        await asyncio.sleep(0.03)

    registry, runtime = make_runtime(tmp_path)
    registry.register(ToolSpec(name="slow", callable=slow, args_model=Args, timeout_s=0.001))
    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(runtime.execute_tool("slow", {"value": 1}))

    registry._tools["slow"].timeout_s = 1
    result = asyncio.run(runtime.execute_tool("slow", {"value": 2}, idempotency_key="x"))
    replay = asyncio.run(runtime.execute_tool("slow", {"value": 2}, idempotency_key="x"))
    assert result == replay and calls == [1, 2]


def test_independent_parallel_limit_and_write_rejection(tmp_path):
    active = 0
    peak = 0

    async def read(value):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return value

    def write(value):
        return value

    registry, runtime = make_runtime(tmp_path, max_parallel=2)
    registry.register(ToolSpec(name="read", callable=read, args_model=Args, read_only=True))
    registry.register(ToolSpec(name="write", callable=write, args_model=Args, read_only=False))
    asyncio.run(runtime.execute_independent([("read", {"value": i}) for i in range(5)]))
    assert peak <= 2
    with pytest.raises(ValueError, match="duplicate parallel write"):
        asyncio.run(runtime.execute_independent([("write", {"value": 1}), ("write", {"value": 2})]))


def test_dag_order_limit_and_failure_propagation(tmp_path):
    active = 0
    peak = 0
    started = []
    finished = []

    async def task(value):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        started.append(value)
        try:
            await asyncio.sleep(0.02)
            return {"value": value}
        finally:
            finished.append(value)
            active -= 1

    registry, runtime = make_runtime(tmp_path, max_parallel=2)
    registry.register(ToolSpec(name="task", callable=task, args_model=Args, read_only=True))
    result = asyncio.run(runtime.execute_dag({
        "a": {"tool": "task", "args": {"value": 1}},
        "b": {"tool": "task", "args": {"value": 2}},
        "d": {"tool": "task", "args": {"value": 4}},
        "e": {"tool": "task", "args": {"value": 5}},
        "f": {"tool": "task", "args": {"value": 6}},
        "c": {"tool": "task", "args": {"value": 3}, "depends_on": ["a"]},
    }))
    assert peak <= 2
    assert peak == 2
    assert finished.index(1) < started.index(3)
    assert {result[name]["value"] for name in result} == {1, 2, 3, 4, 5, 6}

    with pytest.raises(ValueError, match="unknown dependency"):
        asyncio.run(runtime.execute_dag({"a": {"depends_on": ["missing"]}}))

    failing = ToolRegistry()
    failing.register(ToolSpec(name="task", callable=lambda value: (_ for _ in ()).throw(RuntimeError("boom")), args_model=Args, read_only=True))
    failed_runtime = Runtime(failing, RuntimeConfig(checkpoint_path=str(tmp_path / "f.sqlite"), trace_path=str(tmp_path / "f.jsonl")))
    failed = asyncio.run(failed_runtime.execute_dag({"a": {"tool": "task", "args": {"value": 1}}, "b": {"tool": "task", "args": {"value": 2}, "depends_on": ["a"]}}))
    assert isinstance(failed["a"], Exception) and isinstance(failed["b"], Exception)

    with pytest.raises(ValueError, match="cycle"):
        failed_runtime.topological_order({"a": {"depends_on": ["b"]}, "b": {"depends_on": ["a"]}})


def test_dag_write_protection_and_ordered_writes(tmp_path):
    calls = []

    def write(value):
        calls.append(value)
        return {"value": value}

    registry, runtime = make_runtime(tmp_path, max_parallel=2)
    registry.register(ToolSpec(name="write", callable=write, args_model=Args, read_only=False))
    with pytest.raises(ValueError, match="duplicate parallel write"):
        asyncio.run(runtime.execute_dag({"a": {"tool": "write", "args": {"value": 1}}, "b": {"tool": "write", "args": {"value": 2}}}))
    result = asyncio.run(runtime.execute_dag({"a": {"tool": "write", "args": {"value": 1}}, "b": {"tool": "write", "args": {"value": 2}, "depends_on": ["a"]}}))
    assert result["b"]["value"] == 2 and calls == [1, 2]


def test_checkpoint_masking_and_message_protocol(tmp_path):
    registry, runtime = make_runtime(tmp_path, observation_masking=True)
    messages = [FakeMessage(type="human", content="task"), FakeMessage(type="tool", content="x" * 1500, tool_call_id="t1"), FakeMessage(type="ai", content="recent")]
    masked = runtime.mask_messages(messages, keep_recent=1)
    assert len(masked) == len(messages)
    assert masked[0].type == "human" and masked[1].tool_call_id == "t1"
    assert "masked" in masked[1].content and masked[2].content == "recent"
    assert runtime.mask_messages(messages, keep_recent=4) == messages
    runtime.config.observation_masking = False
    assert runtime.mask_messages(messages) is messages
    runtime.state["phase_marker"] = "saved"
    runtime._checkpoint()
    restored = Runtime(registry, RuntimeConfig(checkpoint_path=str(tmp_path / "state.sqlite"), trace_path=str(tmp_path / "r.jsonl")))
    assert restored.load_checkpoint()["state"]["phase_marker"] == "saved"


def test_multiturn_terminal_protocol(tmp_path):
    registry, runtime = make_runtime(tmp_path)
    registry.register(ToolSpec(name="read", callable=lambda value: {"tool_name": "read", "status": "success", "evidence_ids": ["e1"]}, args_model=Args, read_only=True))

    class Response:
        def __init__(self, content="", tool_calls=None):
            self.content = content
            self.tool_calls = tool_calls or []
            self.usage_metadata = {"total_tokens": 1}

    responses = iter([
        Response(tool_calls=[{"id": "gate-1", "name": "check_evidence_gate", "args": {"value": 1}}]),
        Response(content="review required"),
    ])

    # The synthetic tool returns the same shape as the public runtime expects.
    registry.register(ToolSpec(name="check_evidence_gate", callable=lambda value: {"tool_name": "check_evidence_gate", "status": "success", "data": {"final_status": "insufficient_evidence"}}, args_model=Args, read_only=True))

    async def llm(messages, tools, bindings):
        return next(responses)

    result = asyncio.run(runtime.run_loop([], llm))
    assert result["status"] == "needs_human_review"
    assert runtime.state["gate_status"] == "insufficient_evidence"
