import json

from selenium_pipeline import development_continuity_executor_v71 as executor


def _held_plan(tmp_path):
    path = tmp_path / "plan.json"
    task = {"id": "held", "action": "verify_file_sha256", "workstream": "source",
            "params": {"path": str(tmp_path / "input"), "sha256": "0" * 64},
            "depends_on": [], "max_attempts": 1, "authorized": False}
    path.write_text(json.dumps({"schema_version": 1, "project": "MicroGen_AI_Web",
                                "tasks": [task]}), encoding="utf8")
    return dict(plan_path=path, state_dir=tmp_path / "state", repo_root=tmp_path)


def test_unchanged_receipt_wait_preserves_journal(tmp_path):
    args = _held_plan(tmp_path)
    initial = executor.execute(**args)
    token = "b" * 32
    initial["tasks"]["held"] = {"status": "dispatched", "attempts": 1,
                                "active": {"token": token, "launch_reserved": True}}
    executor._atomic_json(args["state_dir"] / "state.json", initial)
    first = executor.execute(**args)
    for _ in range(4):
        assert executor.execute(**args) == first, "Unchanged wait rewrote the executor journal"


def test_first_receipt_wait_is_recorded(tmp_path):
    args = _held_plan(tmp_path)
    initial = executor.execute(**args)
    token = "a" * 32
    initial["tasks"]["held"] = {"status": "dispatched", "attempts": 1,
                                "active": {"token": token, "launch_reserved": True}}
    executor._atomic_json(args["state_dir"] / "state.json", initial)
    actual = executor.execute(**args)
    assert actual["tasks"]["held"]["status"] == "awaiting_receipt"
    assert actual["tasks"]["held"]["evidence"]["old_token"] == token
    assert actual["events"][-2]["event"] == "uncertain_worker_pending_receipt"
