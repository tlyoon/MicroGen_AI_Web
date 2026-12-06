import pytest

from selenium_pipeline.g3_caption_latex_inventory_v1 import (
    compare_g3_caption_latex_inventory,
)


def _assert_technical_result(result):
    assert type(result) is dict
    assert set(result) == {
        "technical_caption_latex_match",
        "missing_ids",
        "unexpected_ids",
        "invalid_input",
        "independent_scientific_acceptance",
        "independent_visual_semantic_acceptance",
        "student_publication_authorized",
    }
    assert result["independent_scientific_acceptance"] is False
    assert result["independent_visual_semantic_acceptance"] is False
    assert result["student_publication_authorized"] is False


def test_case_distinct_ids_match_when_both_inventories_contain_each_variant():
    result = compare_g3_caption_latex_inventory(
        ["8.3a", "8.2", "8.3A"],
        ["8.3A", "8.3a", "8.2"],
    )

    _assert_technical_result(result)
    assert result["invalid_input"] is False
    assert result["technical_caption_latex_match"] is True
    assert result["missing_ids"] == []
    assert result["unexpected_ids"] == []


def test_case_only_drift_reports_sorted_missing_and_unexpected_ids():
    result = compare_g3_caption_latex_inventory(
        ["fig_8-4", "8.2", "Fig_8-9"],
        ["fig_8-9", "Fig_8-4", "8.2"],
    )

    _assert_technical_result(result)
    assert result["invalid_input"] is False
    assert result["technical_caption_latex_match"] is False
    assert result["missing_ids"] == ["Fig_8-9", "fig_8-4"]
    assert result["unexpected_ids"] == ["Fig_8-4", "fig_8-9"]


@pytest.mark.parametrize(
    ("source_caption_ids", "latex_figure_ids"),
    [
        pytest.param(["8.3A", "8.3a", "8.3A"], ["8.3a", "8.3A"], id="source"),
        pytest.param(["8.3A", "8.3a"], ["8.3a", "8.3A", "8.3a"], id="latex"),
    ],
)
def test_case_identical_duplicate_is_invalid(source_caption_ids, latex_figure_ids):
    result = compare_g3_caption_latex_inventory(source_caption_ids, latex_figure_ids)

    _assert_technical_result(result)
    assert result["invalid_input"] is True
    assert result["technical_caption_latex_match"] is False
    assert result["missing_ids"] == []
    assert result["unexpected_ids"] == []
