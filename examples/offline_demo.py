"""Run a deterministic, data-free harness demonstration.

This is a replay-style demo. It does not call a model, access accident data,
or claim to reproduce the production traffic-accident deployment.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from pydantic import BaseModel

from reliable_agent_harness import Runtime, RuntimeConfig, ToolRegistry, ToolSpec
from reliable_agent_harness.verification import verify_report


class EvidenceArgs(BaseModel):
    case_id: str


def get_evidence(case_id: str) -> dict:
    return {
        "tool_name": "get_case_evidence",
        "status": "success",
        "evidence_ids": ["1"],
        "data": {"case_id": case_id, "vehicle_count": 2, "source": "synthetic_demo"},
    }


async def main() -> None:
    registry = ToolRegistry()
    registry.register(ToolSpec(
        name="get_case_evidence",
        callable=get_evidence,
        args_model=EvidenceArgs,
        read_only=True,
    ))
    runtime = Runtime(registry, RuntimeConfig(
        checkpoint_path=".demo/runtime.sqlite",
        trace_path=".demo/runtime.trace.jsonl",
        observation_masking=True,
    ))
    result = await runtime.execute_tool("get_case_evidence", {"case_id": "DEMO-001"})
    runtime._update_terminal_evidence(result)
    report = "Evidence 1 supports vehicle_count=2."
    quality = verify_report(report, [{"evidence_id": "1"}], "evidence_ready")
    payload = {"replay_demo": True, "tool_result": result, "verification": quality}
    Path(".demo").mkdir(exist_ok=True)
    Path(".demo/result.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
