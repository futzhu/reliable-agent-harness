from reliable_agent_harness.verification import risk_aware_verification_route, verify_report


def test_report_verification_keeps_business_gate_separate():
    report = "证据 e1 支持车辆数量为2。"
    evidence = [{"evidence_id": "e1"}]
    check = verify_report(report, evidence, "insufficient_evidence")
    route = risk_aware_verification_route(report, evidence, "insufficient_evidence")
    assert check["safe_to_finalize"] is True
    assert route["business_risk"] == "high"
    # The report uses an evidence reference but does not expose a field-level
    # citation format that this conservative checker can verify, so it enters
    # bounded reflection rather than being treated as business completion.
    assert route["report_risk"] == "medium"
