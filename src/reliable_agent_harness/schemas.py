from typing import Any, Literal

from pydantic import BaseModel, Field


class ToolResult(BaseModel):
    tool_name: str
    status: Literal["success", "error"]
    data: dict[str, Any] = Field(default_factory=dict)
    evidence_ids: list[str] = Field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None
    retryable: bool = False
    latency_ms: int = 0

class AgentOutput(BaseModel):
    status: Literal["completed", "needs_human_review", "insufficient_evidence", "failed"]
    summary: str = ""
    liability_suggestion: dict[str, Any] | None = None
    missing_evidence: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    reason: str = ""
