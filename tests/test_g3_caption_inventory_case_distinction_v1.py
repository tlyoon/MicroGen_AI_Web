"""Regression coverage for case-sensitive PDF caption and PNG inventory IDs."""

from selenium_pipeline.g3_pdf_caption_png_inventory_v1 import (
    compare_g3_pdf_caption_png_inventory,
)


def test_case_distinct_caption_ids_can_coexist_in_both_inventories():
    result = compare_g3_pdf_caption_png_inventory(
        ["Fig_12A", "Fig_12a"],
        ["Fig_12a", "Fig_12A"],
    )

    assert result["invalid_input"] is False
    assert result["technical_caption_coverage_match"] is True
    assert result["missing_png_caption_ids"] == []
    assert result["orphan_png_caption_ids"] == []
    assert result["independent_scientific_acceptance"] is False
    assert result["student_publication_authorized"] is False


def test_case_only_mismatch_reports_missing_and_orphan_caption_ids():
    result = compare_g3_pdf_caption_png_inventory(
        ["Fig_12A", "Fig_13"],
        ["Fig_13", "Fig_12a"],
    )

    assert result["invalid_input"] is False
    assert result["technical_caption_coverage_match"] is False
    assert result["missing_png_caption_ids"] == ["Fig_12A"]
    assert result["orphan_png_caption_ids"] == ["Fig_12a"]
    assert result["independent_scientific_acceptance"] is False
    assert result["student_publication_authorized"] is False
