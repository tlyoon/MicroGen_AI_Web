from selenium_pipeline.g3_wav_slide_alignment_v1 import compare_g3_wav_slide_alignment


def test_unchanged_alignment_control():
    result = compare_g3_wav_slide_alignment([17, 42, 1], [17, 42, 1])
    assert result['technical_wav_slide_match'] is True
    assert result['invalid_input'] is False
    assert result['mismatched_positions'] == []
    assert sorted(result) == ['independent_acoustic_acceptance', 'independent_scientific_acceptance', 'invalid_input', 'mismatched_positions', 'student_publication_authorized', 'technical_wav_slide_match']
    assert result['independent_acoustic_acceptance'] is False
    assert result['independent_scientific_acceptance'] is False
    assert result['student_publication_authorized'] is False


def test_rejects_alignment_regression():
    result = compare_g3_wav_slide_alignment([17, 42, 1], [17.0, 42, 1])
    assert result['technical_wav_slide_match'] is False, 'YOGA6_INDEPENDENT_ALIGNMENT_WITNESS'
    assert result['invalid_input'] is True, 'YOGA6_INDEPENDENT_ALIGNMENT_WITNESS'
    assert result['mismatched_positions'] == [], 'YOGA6_INDEPENDENT_ALIGNMENT_WITNESS'
    assert sorted(result) == ['independent_acoustic_acceptance', 'independent_scientific_acceptance', 'invalid_input', 'mismatched_positions', 'student_publication_authorized', 'technical_wav_slide_match']
    assert result['independent_acoustic_acceptance'] is False
    assert result['independent_scientific_acceptance'] is False
    assert result['student_publication_authorized'] is False
