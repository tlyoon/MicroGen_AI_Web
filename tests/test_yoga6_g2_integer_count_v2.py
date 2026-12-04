"""Independent fault witness for the source-only G2 scheduler."""
import json
from pathlib import Path

from tests.test_acceptance_completion_scheduler_v1 import good_g2, roots, run


def test_boolean_agreement_count_is_held(roots):
    def invalid_g2(**kwargs):
        return dict(good_g2(**kwargs), original_total=1, total_two_pass_AI_agreements=True)

    result = run(roots, g2_runner=invalid_g2)
    receipt = json.loads(Path(result["receipt"]).read_bytes())
    assert "G2_SOURCE" in receipt["independent_workstreams_held"]
    assert receipt["academically_accepted_gates"] == 0
    assert receipt["actions"]["G3_SCIENCE"]["original_possible_model_sends_reserved"] == 4
    assert receipt["actions"]["G3_MEDIA"]["source_video_pages_pixel_witnessed"] == 32


def test_integer_agreement_count_is_preserved(roots):
    result = run(roots)
    assert result["G2_source_AI_agreed"] == 29
    assert result["G2_source_AI_required"] == 85
    assert result["academically_accepted_gates"] == 0
