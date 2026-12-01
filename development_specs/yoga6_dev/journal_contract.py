"""Small recovery journals must still belong to the exact pinned plan."""

import json

from selenium_pipeline.development_continuity_journal_recovery_v71 import recover_journal
from tests.test_development_continuity_journal_recovery_v71 import real_plan


def test_small_recovery_journal_refuses_changed_plan_without_writing(tmp_path):
    plan, state = real_plan(tmp_path)
    journal = state / "state.json"
    original = journal.read_bytes()
    updated_plan = json.loads(plan.read_bytes())
    updated_plan["tasks"][-1]["authorized"] = True
    plan.write_text(json.dumps(updated_plan), encoding="utf8")

    held = False
    try:
        recover_journal(state_dir=state, plan_path=plan)
    except ValueError as error:
        assert "identity changed" in str(error)
        held = True

    assert held, "Recovery accepted a different plan for the original journal"
    assert journal.read_bytes() == original
    assert not (state / "journal_archive").exists()
