"""A nested overlap cannot shorten the still-active narration interval."""

from selenium_pipeline.g3_highlight_speech_timing_v1 import compare_g3_highlight_speech_timing


def test_nested_interval_does_not_hide_collision_with_earlier_interval():
    intervals = [(0, 900), (100, 400), (450, 600), (900, 1000)]
    segments = [dict(element_id=f"element{i}", narration_id=f"speech{i}",
                     start_ms=start, end_ms=end)
                for i, (start, end) in enumerate(intervals)]
    result = compare_g3_highlight_speech_timing(1000, segments)
    assert result["mismatched_segments"] == [2, 3]
    assert result["invalid_input"] is False
    assert result["technical_highlight_segment_timing_match"] is False
    assert result["independent_video_acceptance"] is False
    assert result["student_publication_authorized"] is False
