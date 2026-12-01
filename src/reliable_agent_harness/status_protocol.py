from collections.abc import Iterable
from typing import Any


def normalize_final_status(trace: Iterable[dict[str, Any]], gate: dict[str, Any], summary: str, evidence_ids: list) -> tuple[str, str]:
    trace = list(trace)
    errors = [x for x in trace if x.get('status') == 'error']
    if any('case_not_found' in str(x.get('error_message', '')) for x in errors):
        return 'failed', 'case_not_found'
    if errors and not evidence_ids:
        return 'failed', 'tool_execution_failed'
    gate_status = gate.get('final_status')
    if gate_status in ('insufficient_evidence', 'needs_manual_review'):
        return 'needs_human_review', gate_status
    if gate_status != 'evidence_ready':
        return 'needs_human_review', gate_status or 'gate_not_completed'
    if not evidence_ids:
        return 'needs_human_review', 'required_evidence_missing'
    if not summary.strip():
        return 'failed', 'report_empty'
    return 'completed', 'report_validated'
