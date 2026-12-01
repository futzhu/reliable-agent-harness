"""Evidence-grounded verification primitives for V4.

This module is independent from the Judge. It performs deterministic checks
first and emits structured issues that a bounded verifier model may address.
It does not receive reference labels or prior final answers.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any


@dataclass
class VerificationIssue:
    claim_id: str
    kind: str
    severity: str
    evidence_ids: list[str]
    message: str
    action: str

def verify_report(report: str, evidence: list[dict[str, Any]], gate_status: str | None) -> dict:
    ids={str(x.get('evidence_id')) for x in evidence if x.get('evidence_id') is not None}
    issues=[]; claims=[]
    for i,line in enumerate(str(report or '').splitlines(),1):
        if not line.strip() or line.lstrip().startswith(('#','|','-','```')): continue
        if any(k.lower() in line.lower() for k in (
            '证据', '车辆', '风险', '责任', '规则', 'evidence', 'vehicle',
            'risk', 'liability', 'rule', 'TTC', 'THW', 'DHW',
        )):
            claims.append({'claim_id':f'c{i}','text':line.strip()})
            refs=[x for x in re.findall(r'\b\d+\b',line) if x in ids]
            if ('证据' in line or 'evidence' in line.lower()) and not refs:
                issues.append(VerificationIssue(f'c{i}', 'missing_citation', 'high', [], 'No parseable evidence ID was found', 'add_citation_or_mark_unverifiable'))
    if gate_status not in ('evidence_ready', None) and any(
        '责任' in c['text'] or 'liability' in c['text'].lower() for c in claims
    ):
        issues.append(VerificationIssue('gate', 'gate_conflict', 'critical', [], 'Liability language appeared while the Gate was not ready', 'remove_or_mark_uncertain'))
    return {'claims':claims,'issues':[asdict(x) for x in issues], 'safe_to_finalize':not any(x.severity=='critical' for x in issues)}

def risk_aware_verification_route(report: str, evidence: list[dict[str, Any]], gate_status: str | None) -> dict:
    """Choose a bounded verification tier from runtime-visible signals only.

    This never reads Judge labels, case IDs, or reference answers.  It is a
    routing decision, not a quality score.
    """
    check=verify_report(report,evidence,gate_status)
    # Business risk controls the safe business terminal state, but does not
    # by itself justify another LLM call.  Report risk is derived only from
    # report/evidence inconsistencies visible at runtime.
    business_risk = 'low' if gate_status in (None, 'evidence_ready') else 'high'
    report_issues = [x for x in check['issues'] if x['kind'] != 'gate_conflict']
    critical_report = any(x['severity']=='critical' for x in report_issues)
    high_report = any(x['severity']=='high' for x in report_issues)
    if critical_report:
        tier='high'; action='independent_verification_or_human_review'
    elif high_report or not evidence:
        tier='medium'; action='bounded_reflection'
    else:
        tier='low'; action='deterministic_only'
    return {'tier':tier,'action':action,'issues':check['issues'],
            'business_risk':business_risk,'report_risk':tier,
            'safe_to_finalize':check['safe_to_finalize']}
