from selenium_pipeline.g2_two_pass_source_provenance_v1 import compare_g2_two_pass_source_provenance

SOURCE = "a" * 64
FLAGS = ('independent_reviewer_agreement_established', 'independent_scientific_acceptance', 'student_publication_authorized')

def _review(reviewer, request, evidence=SOURCE):
    return {"reviewer_id": reviewer, "request_id": request,
            "source_sha256": SOURCE, "evidence_sha256": evidence}

def test_unchanged_frontier_control():
    observed = compare_g2_two_pass_source_provenance(SOURCE, _review("neon", "send-one"),
                            _review("hydrogen", "send-two"))
    assert type(observed) is dict and observed["technical_two_pass_provenance_match"] is True
    assert observed["invalid_input"] is False
    assert observed["conflicting_fields"] == []
    assert all(observed[flag] is False for flag in FLAGS)

def test_rejects_frontier_regression():
    observed = compare_g2_two_pass_source_provenance(SOURCE, _review("neon", "send-one"),
                            _review("hydrogen", "send-two", evidence="bad-sha"))
    assert type(observed) is dict
    assert observed["invalid_input"] is True, "YOGA6_INDEPENDENT_FRONTIER_WITNESS"
    assert observed["technical_two_pass_provenance_match"] is False
    assert observed["conflicting_fields"] == []
    assert all(observed[flag] is False for flag in FLAGS)
