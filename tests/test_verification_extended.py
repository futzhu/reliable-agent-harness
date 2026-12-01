from reliable_agent_harness.verification import risk_aware_verification_route, verify_report


def test_missing_and_existing_citations():
    missing = verify_report("evidence supports vehicle", [{"evidence_id": "1"}], "evidence_ready")
    present = verify_report("evidence 1 supports vehicle", [{"evidence_id": "1"}], "evidence_ready")
    assert missing["issues"] and not present["issues"]


def test_gate_conflict_and_risk_route():
    report = "liability conclusion"
    check = verify_report(report, [{"evidence_id": "1"}], "evidence_conflict")
    route = risk_aware_verification_route(report, [], "insufficient_evidence")
    assert check["safe_to_finalize"] is False
    assert route["business_risk"] == "high"
    assert route["tier"] == "medium"


def test_safe_to_finalize_boundaries():
    assert verify_report("evidence 1 is available", [{"evidence_id": "1"}], "evidence_ready")["safe_to_finalize"]
    assert not verify_report("liability is certain", [], "evidence_conflict")["safe_to_finalize"]
