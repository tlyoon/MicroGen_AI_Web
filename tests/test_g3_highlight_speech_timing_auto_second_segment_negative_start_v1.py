from selenium_pipeline.g3_highlight_speech_timing_v1 import compare_g3_highlight_speech_timing

FLAGS = ('independent_video_acceptance', 'independent_acoustic_acceptance', 'independent_scientific_acceptance', 'student_publication_authorized')

def _segment(element, narration, start, end):
    return {"element_id": element, "narration_id": narration,
            "start_ms": start, "end_ms": end}

def test_unchanged_frontier_control():
    observed = compare_g3_highlight_speech_timing(500, [_segment("A", "one", 0, 100),
                                  _segment("B", "two", 100, 200)])
    assert type(observed) is dict and observed["technical_highlight_segment_timing_match"] is True
    assert observed["invalid_input"] is False
    assert observed["mismatched_segments"] == []
    assert all(observed[flag] is False for flag in FLAGS)

def test_rejects_frontier_regression():
    observed = compare_g3_highlight_speech_timing(500, [_segment("A", "one", 0, 100),
                                  _segment("B", "two", -1, 200)])
    assert type(observed) is dict
    assert observed["invalid_input"] is True, "YOGA6_INDEPENDENT_FRONTIER_WITNESS"
    assert observed["technical_highlight_segment_timing_match"] is False
    assert observed["mismatched_segments"] == []
    assert all(observed[flag] is False for flag in FLAGS)
