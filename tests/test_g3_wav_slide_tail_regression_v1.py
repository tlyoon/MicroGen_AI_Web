"""Synthetic regressions for source-slide and WAV narration segment alignment."""

import pytest

from selenium_pipeline.g3_wav_slide_alignment_v1 import compare_g3_wav_slide_alignment


def _assert_alignment_result(result, *, technical_match, positions, invalid_input):
    assert type(result) is dict
    assert set(result) == {
        "technical_wav_slide_match",
        "mismatched_positions",
        "invalid_input",
        "independent_acoustic_acceptance",
        "independent_scientific_acceptance",
        "student_publication_authorized",
    }
    assert result["technical_wav_slide_match"] is technical_match
    assert result["invalid_input"] is invalid_input
    reported_positions = result["mismatched_positions"]
    assert type(reported_positions) is list
    assert all(type(position) is int for position in reported_positions)
    assert reported_positions == positions
    assert result["independent_acoustic_acceptance"] is False
    assert result["independent_scientific_acceptance"] is False
    assert result["student_publication_authorized"] is False


def test_matching_sparse_slide_ids_are_a_technical_match():
    result = compare_g3_wav_slide_alignment([4, 11, 27], [4, 11, 27])

    _assert_alignment_result(result, technical_match=True, positions=[], invalid_input=False)


@pytest.mark.parametrize(
    ("source_slide_ids", "wav_segment_slide_ids", "positions"),
    [
        pytest.param([4, 11, 27, 46, 73], [4, 11, 27], [4, 5], id="missing-wav-tail"),
        pytest.param([4, 11, 27], [4, 11, 27, 46, 73], [4, 5], id="extra-wav-tail"),
        pytest.param(
            [4, 11, 27, 46, 73], [46, 11, 27, 4, 73], [1, 4], id="reordered-pair"
        ),
        pytest.param(
            [4, 11, 27, 46, 73], [27, 11, 4], [1, 3, 4, 5], id="reorder-and-missing-tail"
        ),
    ],
)
def test_valid_mismatches_report_one_based_positions(
    source_slide_ids, wav_segment_slide_ids, positions
):
    result = compare_g3_wav_slide_alignment(source_slide_ids, wav_segment_slide_ids)

    _assert_alignment_result(
        result, technical_match=False, positions=positions, invalid_input=False
    )


@pytest.mark.parametrize("invalid_side", ["source", "wav"])
@pytest.mark.parametrize(
    "invalid_id",
    [
        pytest.param(17, id="repeated-id"),
        pytest.param(True, id="true"),
        pytest.param(False, id="false"),
        pytest.param(0, id="zero"),
        pytest.param(-9, id="negative"),
    ],
)
def test_invalid_slide_id_on_either_side_is_rejected(invalid_side, invalid_id):
    valid_ids = [17, 42, 1]
    invalid_ids = [17, 42, invalid_id]
    source_slide_ids, wav_segment_slide_ids = (
        (invalid_ids, valid_ids) if invalid_side == "source" else (valid_ids, invalid_ids)
    )

    result = compare_g3_wav_slide_alignment(source_slide_ids, wav_segment_slide_ids)

    _assert_alignment_result(result, technical_match=False, positions=[], invalid_input=True)
