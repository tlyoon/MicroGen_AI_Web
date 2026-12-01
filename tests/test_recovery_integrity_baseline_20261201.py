"""CI guard: source-integrated historical recovery mechanisms cannot silently disappear.

This guard snapshots only identities already present in an accepted main commit.
Additional recoveries remain allowed; explicitly superseding a verified old
recovery requires intentional revision of the protected baseline, with review.
No network, model call, media publication or external system required.
"""
from __future__ import annotations

import json
from pathlib import Path

from selenium_pipeline.recovery_registry import load_registry, lookup_mechanism

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "development_specs" / "recovery_integrity_baseline_20261201.json"


def _discrepancies(baseline: dict, registry: dict) -> tuple[list[str], list[str]]:
    current = {entry["id"]: entry for entry in registry["entries"]}
    missing = []
    modified = []
    for expected in baseline["entries"]:
        observed = current.get(expected["id"])
        if observed is None:
            missing.append(expected["id"])
        elif any(observed.get(field) != value for field, value in expected.items()):
            modified.append(expected["id"])
    return missing, modified


def test_every_previously_integrated_recovery_remains_present_and_enabled():
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    assert baseline["schema_version"] == 1
    expected = baseline["entries"]
    assert len(expected) == 161
    assert len({item["id"] for item in expected}) == len(expected)
    assert all(item["enabled"] is True for item in expected)
    current = load_registry()
    missing, modified = _discrepancies(baseline, current)
    assert not missing, "Historic recoveries deleted from main: " + ", ".join(missing)
    assert not modified, "Historic recoveries changed or disabled: " + ", ".join(modified)


def test_guard_detects_deleted_or_mutated_historical_recovery():
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    current = load_registry()
    original = current["entries"]
    selected = baseline["entries"][0]
    omitted = {"entries": [e for e in original if e["id"] != selected["id"]]}
    missing, changed = _discrepancies(baseline, omitted)
    assert missing == [selected["id"]] and not changed
    altered = {"entries": [dict(e, enabled=False) if e["id"] == selected["id"] else e
                           for e in original]}
    missing, changed = _discrepancies(baseline, altered)
    assert not missing and changed == [selected["id"]]


def test_recent_windows_and_academic_failure_mechanisms_still_resolve():
    assert lookup_mechanism(
        "v71_daemon_heartbeat_read_recovery", "WINDOWS_HEARTBEAT_READ_DENIED"
    ) == "RETRY_ORIGINAL_HEARTBEAT_READ_WITHIN_BOUND"
    assert lookup_mechanism(
        "yoga6_dev_code_supervisor", "V7_G2_SOURCE_AGREEMENT_STALL"
    ) == "ESCALATE_DISTINCT_VERIFIED_OBSERVATIONS_WITHOUT_NEW_SOURCE_AGREEMENT"
