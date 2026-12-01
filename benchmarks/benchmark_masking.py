"""Synthetic Observation Masking benchmark; character counts are not tokens."""
import argparse
import json
import statistics
import tempfile
import time
from pathlib import Path

from pydantic import BaseModel

from reliable_agent_harness import Runtime, RuntimeConfig, ToolRegistry


class ToolMessage(BaseModel):
    type: str = "tool"
    content: str
    tool_call_id: str


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tool-messages", type=int, default=8)
    parser.add_argument("--payload-chars", type=int, default=2000)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if min(args.tool_messages, args.payload_chars, args.repeats) < 1:
        parser.error("tool-messages, payload-chars, and repeats must be positive")
    messages = [ToolMessage(content="x" * args.payload_chars, tool_call_id=f"t{i}") for i in range(args.tool_messages)]
    with tempfile.TemporaryDirectory() as folder:
        runtime = Runtime(ToolRegistry(), RuntimeConfig(checkpoint_path=str(Path(folder) / "s.sqlite"), trace_path=str(Path(folder) / "t.jsonl")))
        rows = []
        for keep_recent in (0, 2, 4, 8):
            for enabled in (False, True):
                runtime.config.observation_masking = enabled
                for _ in range(args.repeats):
                    start = time.perf_counter()
                    output = runtime.mask_messages(messages, keep_recent)
                    elapsed = (time.perf_counter() - start) * 1000
                    before = sum(len(str(m.content)) for m in messages)
                    after = sum(len(str(m.content)) for m in output)
                    rows.append({"keep_recent": keep_recent, "masking_enabled": enabled, "messages_before": len(messages), "messages_after": len(output), "chars_before": before, "chars_after": after, "char_reduction": 1 - after / before, "structure_preserved": [m.type for m in messages] == [m.type for m in output], "tool_call_id_preserved": [m.tool_call_id for m in messages] == [m.tool_call_id for m in output], "elapsed_ms": elapsed})
    result = {"synthetic": True, "config": vars(args) | {"output": str(args.output) if args.output else None}, "rows": rows, "median_elapsed_ms": statistics.median(r["elapsed_ms"] for r in rows), "note": "Character reduction is not token reduction and does not establish semantic quality."}
    print(json.dumps(result, indent=2))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
