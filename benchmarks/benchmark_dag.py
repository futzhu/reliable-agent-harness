"""Synthetic sequential versus bounded-DAG benchmark; not a business result."""
import argparse
import asyncio
import json
import statistics
import tempfile
import time
from pathlib import Path

from pydantic import BaseModel

from reliable_agent_harness import Runtime, RuntimeConfig, ToolRegistry, ToolSpec


class TaskArgs(BaseModel):
    value: int


async def sleepy(value: int, delay_ms: int):
    await asyncio.sleep(delay_ms / 1000)
    return {"value": value}


async def run_once(tasks: int, delay_ms: int, parallelism: int, dag: bool):
    registry = ToolRegistry()
    registry.register(ToolSpec(name="sleep", callable=lambda value: sleepy(value, delay_ms), args_model=TaskArgs, read_only=True))
    with tempfile.TemporaryDirectory() as folder:
        runtime = Runtime(registry, RuntimeConfig(max_parallel=parallelism, checkpoint_path=str(Path(folder) / "s.sqlite"), trace_path=str(Path(folder) / "t.jsonl")))
        start = time.perf_counter()
        if dag:
            await runtime.execute_dag({str(i): {"tool": "sleep", "args": {"value": i}} for i in range(tasks)})
        else:
            for i in range(tasks):
                await runtime.execute_tool("sleep", {"value": i}, idempotency_key=f"seq:{i}")
        return (time.perf_counter() - start) * 1000


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tasks", type=int, default=8)
    parser.add_argument("--delay-ms", type=int, default=20)
    parser.add_argument("--parallelism", "--max-parallel", type=int, default=2)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if min(args.tasks, args.delay_ms, args.parallelism, args.repeats) < 1:
        parser.error("tasks, delay-ms, parallelism, and repeats must be positive")
    sequential = [asyncio.run(run_once(args.tasks, args.delay_ms, args.parallelism, False)) for _ in range(args.repeats)]
    bounded = [asyncio.run(run_once(args.tasks, args.delay_ms, args.parallelism, True)) for _ in range(args.repeats)]
    result = {"synthetic": True, "config": vars(args) | {"output": str(args.output) if args.output else None}, "sequential_ms": sequential, "bounded_dag_ms": bounded, "sequential_median_ms": statistics.median(sequential), "bounded_dag_median_ms": statistics.median(bounded), "speedup": statistics.median(sequential) / statistics.median(bounded), "concurrency": args.parallelism}
    print(json.dumps(result, indent=2))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
