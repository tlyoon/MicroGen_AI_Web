from selenium_pipeline.g3_caption_latex_inventory_v1 import compare_g3_caption_latex_inventory


def test_unchanged_set_coverage_control():
    result = compare_g3_caption_latex_inventory(['Fig_8-4', '8.3A'], ['8.3A', 'Fig_8-4'])
    assert result['technical_caption_latex_match'] is True
    assert result['invalid_input'] is False
    assert result['missing_ids'] == []
    assert result['unexpected_ids'] == []
    assert sorted(result) == ['independent_scientific_acceptance', 'independent_visual_semantic_acceptance', 'invalid_input', 'missing_ids', 'student_publication_authorized', 'technical_caption_latex_match', 'unexpected_ids']
    assert result['independent_scientific_acceptance'] is False
    assert result['independent_visual_semantic_acceptance'] is False
    assert result['student_publication_authorized'] is False


def test_rejects_set_coverage_regression():
    result = compare_g3_caption_latex_inventory(['Fig_8-4', '8.3A'], ['Fig_8-4'])
    assert result['technical_caption_latex_match'] is False, 'YOGA6_INDEPENDENT_SET_COVERAGE_WITNESS'
    assert result['invalid_input'] is False, 'YOGA6_INDEPENDENT_SET_COVERAGE_WITNESS'
    assert result['missing_ids'] == ['8.3A'], 'YOGA6_INDEPENDENT_SET_COVERAGE_WITNESS'
    assert result['unexpected_ids'] == [], 'YOGA6_INDEPENDENT_SET_COVERAGE_WITNESS'
    assert sorted(result) == ['independent_scientific_acceptance', 'independent_visual_semantic_acceptance', 'invalid_input', 'missing_ids', 'student_publication_authorized', 'technical_caption_latex_match', 'unexpected_ids']
    assert result['independent_scientific_acceptance'] is False
    assert result['independent_visual_semantic_acceptance'] is False
    assert result['student_publication_authorized'] is False
