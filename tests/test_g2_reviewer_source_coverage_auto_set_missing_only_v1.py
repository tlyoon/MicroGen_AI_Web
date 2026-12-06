from selenium_pipeline.g2_reviewer_source_coverage_v1 import compare_g2_reviewer_source_coverage


def test_unchanged_set_coverage_control():
    result = compare_g2_reviewer_source_coverage(['Fig_8-4', '8.3A'], ['8.3A', 'Fig_8-4'])
    assert result['technical_reviewer_source_coverage_match'] is True
    assert result['invalid_input'] is False
    assert result['missing_ids'] == []
    assert result['unexpected_ids'] == []
    assert sorted(result) == ['independent_reviewer_agreement_established', 'independent_scientific_acceptance', 'invalid_input', 'missing_ids', 'student_publication_authorized', 'technical_reviewer_source_coverage_match', 'unexpected_ids']
    assert result['independent_reviewer_agreement_established'] is False
    assert result['independent_scientific_acceptance'] is False
    assert result['student_publication_authorized'] is False


def test_rejects_set_coverage_regression():
    result = compare_g2_reviewer_source_coverage(['Fig_8-4', '8.3A'], ['Fig_8-4'])
    assert result['technical_reviewer_source_coverage_match'] is False, 'YOGA6_INDEPENDENT_SET_COVERAGE_WITNESS'
    assert result['invalid_input'] is False, 'YOGA6_INDEPENDENT_SET_COVERAGE_WITNESS'
    assert result['missing_ids'] == ['8.3A'], 'YOGA6_INDEPENDENT_SET_COVERAGE_WITNESS'
    assert result['unexpected_ids'] == [], 'YOGA6_INDEPENDENT_SET_COVERAGE_WITNESS'
    assert sorted(result) == ['independent_reviewer_agreement_established', 'independent_scientific_acceptance', 'invalid_input', 'missing_ids', 'student_publication_authorized', 'technical_reviewer_source_coverage_match', 'unexpected_ids']
    assert result['independent_reviewer_agreement_established'] is False
    assert result['independent_scientific_acceptance'] is False
    assert result['student_publication_authorized'] is False
