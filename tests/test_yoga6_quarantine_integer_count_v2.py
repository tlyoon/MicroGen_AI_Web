"""Independent witness for strict historical claim accounting."""
import json

from selenium_pipeline.development_acceptance_frontier_v1 import _quarantines
from tests.test_development_acceptance_frontier_v1 import original_quarantine, setup


def test_boolean_claim_and_send_counters_are_held(setup):
    original_quarantine(setup)
    _, backlog, _, repo = setup
    checkpoint, = backlog.glob("state/*/coding_state.json")
    original = json.loads(checkpoint.read_bytes())
    for field, invalid in (("model_claims", True), ("model_sends", True),
                           ("paid_api_requests", False)):
        checkpoint.write_text(json.dumps(dict(original, **{field: invalid})), encoding="utf8")
        held = False
        try:
            _quarantines(backlog, repo)
        except ValueError as exc:
            held = "Original quarantined one-Send identity changed" in str(exc)
        assert held, f"{field} did not hold the original historical claim"


def test_integer_claims_still_stage_source_test_evidence(setup):
    original_quarantine(setup)
    _, backlog, _, repo = setup
    [proposal] = _quarantines(backlog, repo)
    assert proposal["new_model_send_authorized"] is False
    assert proposal["academic_acceptance_authorized"] is False
