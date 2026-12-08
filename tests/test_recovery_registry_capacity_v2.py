"""Bounded append-only recovery registry growth beyond the obsolete 200-rule limit."""
import json

import pytest

from selenium_pipeline.recovery_registry import (
    MAX_REGISTRY_BYTES, MAX_REGISTRY_ENTRIES, _HANDLERS, _STATUS,
    load_registry, lookup_mechanism,
)


def test_reviewed_201st_rule_can_be_loaded_and_dispatched():
    registry = load_registry()
    assert len(registry["entries"]) >= 201
    assert len(registry["entries"]) < MAX_REGISTRY_ENTRIES
    assert lookup_mechanism(
        "academic_evidence_frontier_recovery",
        "PINNED_ORIGINAL_G2G3_RECEIPT_ZERO_COUNTER_SCHEMA_DRIFT",
    ) == "SOURCE_HASH_BOUND_G3_NONACADEMIC_ZERO_COUNTER_ADAPTER"


def test_2049_distinct_well_formed_rules_are_rejected_by_finite_entry_bound(tmp_path):
    rows = []
    for index in range(MAX_REGISTRY_ENTRIES + 1):
        rows.append({
            "id": f"RULE_{index:05d}",
            "match_type": "selection_action",
            "signature": f"SIGNATURE_{index:05d}",
            "mechanism": "TESTED_HANDLER",
            "classification": "REVIEWED",
            "handler": _HANDLERS["selection_action"],
            "preconditions": "Protected source",
            "verification_test": "tests/test_recovery_registry_capacity_v2.py",
            "last_verified_date": "2026-12-08",
            "environment": "Windows",
            "retry_policy": "Hold without replay",
            "enabled": True,
        })
    path = tmp_path / "oversized_rule_count.json"
    body = json.dumps({"schema_version": 1, "status": _STATUS, "entries": rows})
    assert len(body.encode("utf8")) < MAX_REGISTRY_BYTES
    path.write_text(body, encoding="utf8")
    with pytest.raises(ValueError, match="Invalid persistent recovery registry structure"):
        load_registry(path)


def test_capacity_growth_still_rejects_duplicate_signature(tmp_path):
    current = load_registry()
    current["entries"].append(dict(current["entries"][-1]))
    path = tmp_path / "duplicate.json"
    path.write_text(json.dumps(current), encoding="utf8")
    with pytest.raises(ValueError, match="Duplicate or ambiguous"):
        load_registry(path)
