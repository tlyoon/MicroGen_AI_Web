"""Synthetic source-page and MP4 segment order regressions."""

import pytest

from selenium_pipeline.g3_mp4_page_alignment_v1 import compare_g3_mp4_page_alignment


def _assert_technical_result(result):
    assert type(result) is dict
    assert set(result) == {
        "technical_mp4_page_match",
        "mismatched_positions",
        "invalid_input",
        "independent_video_acceptance",
        "independent_scientific_acceptance",
        "student_publication_authorized",
    }
    assert result["independent_video_acceptance"] is False
    assert result["independent_scientific_acceptance"] is False
    assert result["student_publication_authorized"] is False


def test_matching_sparse_page_order_is_a_technical_match():
    result = compare_g3_mp4_page_alignment([12, 4, 27, 9], [12, 4, 27, 9])

    _assert_technical_result(result)
    assert result["technical_mp4_page_match"] is True
    assert result["invalid_input"] is False
    assert result["mismatched_positions"] == []


def test_swapped_middle_pages_report_both_one_based_positions():
    result = compare_g3_mp4_page_alignment([12, 4, 27, 9], [12, 27, 4, 9])

    _assert_technical_result(result)
    assert result["technical_mp4_page_match"] is False
    assert result["invalid_input"] is False
    assert result["mismatched_positions"] == [2, 3]


def test_missing_trailing_pages_report_every_missing_segment_position():
    result = compare_g3_mp4_page_alignment([12, 4, 27, 9, 35], [12, 4, 27])

    _assert_technical_result(result)
    assert result["technical_mp4_page_match"] is False
    assert result["invalid_input"] is False
    assert result["mismatched_positions"] == [4, 5]


def test_extra_trailing_pages_report_every_extra_segment_position():
    result = compare_g3_mp4_page_alignment([12, 4, 27], [12, 4, 27, 9, 35])

    _assert_technical_result(result)
    assert result["technical_mp4_page_match"] is False
    assert result["invalid_input"] is False
    assert result["mismatched_positions"] == [4, 5]


@pytest.mark.parametrize(
    ("source_pages", "segment_pages"),
    [
        pytest.param([8, 21, 8], [8, 21, 1], id="source-duplicate"),
        pytest.param([8, 21, 0], [8, 21, 1], id="source-zero"),
        pytest.param([8, 21, -4], [8, 21, 1], id="source-negative"),
        pytest.param([8, 21, True], [8, 21, 1], id="source-true"),
        pytest.param([8, 21, False], [8, 21, 1], id="source-false"),
        pytest.param([8, 21, 1], [8, 21, 8], id="segment-duplicate"),
        pytest.param([8, 21, 1], [8, 21, 0], id="segment-zero"),
        pytest.param([8, 21, 1], [8, 21, -4], id="segment-negative"),
        pytest.param([8, 21, 1], [8, 21, True], id="segment-true"),
        pytest.param([8, 21, 1], [8, 21, False], id="segment-false"),
    ],
)
def test_invalid_page_indices_are_rejected_on_either_side(source_pages, segment_pages):
    result = compare_g3_mp4_page_alignment(source_pages, segment_pages)

    _assert_technical_result(result)
    assert result["technical_mp4_page_match"] is False
    assert result["invalid_input"] is True
    assert result["mismatched_positions"] == []
