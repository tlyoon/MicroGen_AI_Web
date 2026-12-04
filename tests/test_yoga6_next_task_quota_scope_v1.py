"""Independent Windows tests: old provider quota history is immutable but scoped."""

from datetime import datetime, timedelta
import json

import pytest

from selenium_pipeline import development_yoga6_next_task_v1 as lane
from selenium_pipeline.development_five_gates_v1 import ContinuityHold


def _historical_ledger():
    now = datetime.now()
    expiry = (now + timedelta(days=2)).isoformat(timespec="seconds")
    row = {
        "retry_after": expiry, "launches": 9,
        "log_sha256": "1" * 64, "receipt_sha256": "2" * 64,
    }
    return {
        "launches": 13, "per_day": 1, "day": "2026-12-03",
        "quota_history": [row], "quota": None,
        "owner_reset_retry": {
            "approval_note": "OWNER_EXPLICITLY_CONFIRMED_PROVIDER_RESET_20261202",
            "for_launch": 9, "log_sha256": row["log_sha256"],
            "receipt_sha256": row["receipt_sha256"],
            "previous_provider_hint": expiry,
        },
        "owner_ci_launch": {"charged": 1, "local_day": "2026-12-03"},
        "owner_ci_outcome": {"exit": 1, "receipt_sha256": "3" * 64},
        "owner_ci_14": {"charged": 1, "local_day": "2026-12-03"},
        "owner_ci_14_outcome": {"exit": 0, "receipt_sha256": "4" * 64},
    }


def _native_budget(fx, monkeypatch, doc):
    monkeypatch.setattr(lane, "OWNER_ROOT", fx)
    (fx / "automatic_continuation_v1.json").write_text(json.dumps(doc), encoding="utf-8")
    return lane.native_budget()


def test_original_historical_refusal_does_not_block_distinct_reviewed_task(tmp_path, monkeypatch):
    row = _native_budget(tmp_path, monkeypatch, _historical_ledger())
    assert row[0] == datetime.now().date().isoformat()
    assert row[2] == 15
    assert row[1] == (3 if row[0] == "2026-12-03" else 0)


@pytest.mark.parametrize("field,value", [
    ("approval_note", "NOT_APPROVED"),
    ("for_launch", 13),
    ("log_sha256", "e" * 64),
    ("previous_provider_hint", "2099-01-01T00:00:00"),
])
def test_missing_or_false_reset_cannot_bypass_active_quota(tmp_path, monkeypatch, field, value):
    doc = _historical_ledger()
    doc["owner_reset_retry"][field] = value
    with pytest.raises(ContinuityHold, match="CODEX_PROVIDER_QUOTA_HOLD"):
        _native_budget(tmp_path, monkeypatch, doc)


def test_new_unsettled_provider_refusal_remains_blocking(tmp_path, monkeypatch):
    doc = _historical_ledger()
    doc["quota_history"].append({
        "retry_after": (datetime.now() + timedelta(days=7)).isoformat(timespec="seconds"),
        "launches": 13, "log_sha256": "6" * 64, "receipt_sha256": "7" * 64,
    })
    with pytest.raises(ContinuityHold, match="CODEX_PROVIDER_QUOTA_HOLD"):
        _native_budget(tmp_path, monkeypatch, doc)
