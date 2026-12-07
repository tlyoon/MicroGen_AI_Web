"""Reviewed, deterministic Yoga6 G2/G3 frontier probes.

These are independent negative witnesses for *already approved* requirements,
not invented academic success or arbitrary Python from a model. The main
task selector can add future reviewed profiles of either supported family
without new imperative dispatch logic. Every probe must prove a gap against
the original baseline and reject its own fault in isolated Windows QA.
"""
from __future__ import annotations

PROBES = {
    "review_provenance": ("second_review_evidence_invalid",),
    "highlight_timing": ("second_segment_negative_start",),
}
TEST = "test_rejects_frontier_regression"
MARKER = "YOGA6_INDEPENDENT_FRONTIER_WITNESS"

PROVENANCE_TEST = '''
from selenium_pipeline.__MODULE__ import __FUNCTION__

SOURCE = "a" * 64
FLAGS = __FLAGS__

def _review(reviewer, request, evidence=SOURCE):
    return {"reviewer_id": reviewer, "request_id": request,
            "source_sha256": SOURCE, "evidence_sha256": evidence}

def test_unchanged_frontier_control():
    observed = __FUNCTION__(SOURCE, _review("neon", "send-one"),
                            _review("hydrogen", "send-two"))
    assert type(observed) is dict and observed["__OUTPUT__"] is True
    assert observed["invalid_input"] is False
    assert observed["conflicting_fields"] == []
    assert all(observed[flag] is False for flag in FLAGS)

def test_rejects_frontier_regression():
    observed = __FUNCTION__(SOURCE, _review("neon", "send-one"),
                            _review("hydrogen", "send-two", evidence="bad-sha"))
    assert type(observed) is dict
    assert observed["invalid_input"] is True, "YOGA6_INDEPENDENT_FRONTIER_WITNESS"
    assert observed["__OUTPUT__"] is False
    assert observed["conflicting_fields"] == []
    assert all(observed[flag] is False for flag in FLAGS)
'''.lstrip()

PROVENANCE_FAULT = '''

_original = __FUNCTION__

def __FUNCTION__(expected_source_sha256, first_review, second_review):
    if (type(second_review) is dict and
            second_review.get("evidence_sha256") == "bad-sha"):
        second_review = {**second_review, "evidence_sha256": "a" * 64}
    return _original(expected_source_sha256, first_review, second_review)
'''

TIMING_TEST = '''
from selenium_pipeline.__MODULE__ import __FUNCTION__

FLAGS = __FLAGS__

def _segment(element, narration, start, end):
    return {"element_id": element, "narration_id": narration,
            "start_ms": start, "end_ms": end}

def test_unchanged_frontier_control():
    observed = __FUNCTION__(500, [_segment("A", "one", 0, 100),
                                  _segment("B", "two", 100, 200)])
    assert type(observed) is dict and observed["__OUTPUT__"] is True
    assert observed["invalid_input"] is False
    assert observed["mismatched_segments"] == []
    assert all(observed[flag] is False for flag in FLAGS)

def test_rejects_frontier_regression():
    observed = __FUNCTION__(500, [_segment("A", "one", 0, 100),
                                  _segment("B", "two", -1, 200)])
    assert type(observed) is dict
    assert observed["invalid_input"] is True, "YOGA6_INDEPENDENT_FRONTIER_WITNESS"
    assert observed["__OUTPUT__"] is False
    assert observed["mismatched_segments"] == []
    assert all(observed[flag] is False for flag in FLAGS)
'''.lstrip()

TIMING_FAULT = '''

_original = __FUNCTION__

def __FUNCTION__(slide_duration_ms, segments):
    if (type(segments) is list and len(segments) == 2
            and type(segments[1]) is dict
            and segments[1].get("start_ms") == -1):
        segments = [segments[0], {**segments[1], "start_ms": 100}]
    return _original(slide_duration_ms, segments)
'''


def compile_case(rule, case):
    """Return exact safe target and fault bytes for one source-reviewed family."""
    kind = rule["kind"]
    if kind == "review_provenance":
        if case != PROBES[kind][0]:
            raise ValueError("FRONTIER_CASE_NOT_REVIEWED")
        body, fault = PROVENANCE_TEST, PROVENANCE_FAULT
    elif kind == "highlight_timing":
        if case != PROBES[kind][0]:
            raise ValueError("FRONTIER_CASE_NOT_REVIEWED")
        body, fault = TIMING_TEST, TIMING_FAULT
    else:
        raise ValueError("FRONTIER_KIND_NOT_REVIEWED")
    for old, new in (
        ("__MODULE__", rule["id"]),
        ("__FUNCTION__", rule["function"]),
        ("__OUTPUT__", rule["output"]),
        ("__FLAGS__", repr(tuple(rule["false_flags"]))),
    ):
        body = body.replace(old, new)
        fault = fault.replace(old, new)
    compile(body, "<reviewed-yoga6-frontier-test>", "exec")
    compile(fault, "<reviewed-yoga6-frontier-fault>", "exec")
    if not all(flag in body for flag in rule["false_flags"]):
        raise ValueError("REVIEWED_ACCEPTANCE_FLAGS_MISSING")
    return body.encode("utf8"), fault.encode("utf8")
