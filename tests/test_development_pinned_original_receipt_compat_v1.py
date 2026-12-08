"""Immutable original academic receipt schema drift is not academic acceptance."""
from copy import deepcopy

import pytest

from selenium_pipeline.acceptance_completion_scheduler_v1 import _gate_matrix
from selenium_pipeline.development_acceptance_frontier_v1 import (
    HISTORICAL_G3_ZERO_COUNTERS, HISTORICAL_RECEIPT_20261125_SHA256,
    _pinned_original_gate_matrix_matches,
)


def fixture():
    expected = _gate_matrix({})
    source = deepcopy(expected)
    row = next(row for row in source
               if row["gate_id"] == "G3_WITHIN_SLIDE_VISUAL_HIGHLIGHT_QA")
    current = next(row for row in expected
                   if row["gate_id"] == "G3_WITHIN_SLIDE_VISUAL_HIGHLIGHT_QA")
    assert all(type(current[key]) is int and current[key] == 0
               for key in HISTORICAL_G3_ZERO_COUNTERS)
    for key in HISTORICAL_G3_ZERO_COUNTERS:
        del row[key]
    return source, expected


def test_original_pinned_legacy_zero_worklist_schema_is_accepted_read_only():
    actual, expected = fixture()
    witness = deepcopy(actual), deepcopy(expected)
    assert _pinned_original_gate_matrix_matches(
        HISTORICAL_RECEIPT_20261125_SHA256, actual, expected)
    assert witness == (actual, expected)


def test_new_exact_schema_is_accepted_without_old_pin():
    _, expected = fixture()
    assert _pinned_original_gate_matrix_matches("0"*64, expected, expected)


@pytest.mark.parametrize("mutation", ["different_pin", "status", "accepted",
                                       "one_counter_present", "nonzero_current",
                                       "other_gate", "missing_gate"])
def test_legacy_schema_does_not_relax_acceptance_or_arbitrary_receipts(mutation):
    actual, expected = fixture()
    pin = HISTORICAL_RECEIPT_20261125_SHA256
    if mutation == "different_pin":
        pin = "b"*64
    elif mutation == "status":
        actual[0]["status"] = "ACCEPTED"
    elif mutation == "accepted":
        actual[0]["accepted"] = True
    elif mutation == "one_counter_present":
        actual[5][HISTORICAL_G3_ZERO_COUNTERS[0]] = 0
    elif mutation == "nonzero_current":
        expected[5][HISTORICAL_G3_ZERO_COUNTERS[1]] = 1
    elif mutation == "other_gate":
        actual[4]["gate_id"] = "FORGED_VIDEO_QA"
    elif mutation == "missing_gate":
        actual.pop()
    assert not _pinned_original_gate_matrix_matches(pin, actual, expected)
