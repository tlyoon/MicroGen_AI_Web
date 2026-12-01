"""A transient executor owner cannot permanently consume a valid plan."""

from selenium_pipeline.development_continuity_executor_v71 import _exclusive
from selenium_pipeline.development_continuity_handoff_v71 import scan_and_dispatch
from tests.test_development_global_handoff_v71 import ROOT, run_handoff, source, task


def test_native_lock_contention_preserves_same_plan_for_retry(tmp_path):
    witness = source(tmp_path)
    inbox, state = run_handoff(tmp_path, {"next_g3.json": [task("g3_media", witness)]})
    with _exclusive(state / "handoffs" / "next_g3"):
        first = scan_and_dispatch(handoff_dir=inbox, state_dir=state, repo_root=ROOT)
        assert first["new_worker_starts"] == 0
        assert first["outcomes"][0]["status"] == "HANDOFF_EXECUTOR_BUSY_RECHECK_ORIGINAL_CLAIM"
    second = scan_and_dispatch(handoff_dir=inbox, state_dir=state, repo_root=ROOT)
    assert second["new_worker_starts"] == 1
    assert scan_and_dispatch(handoff_dir=inbox, state_dir=state,
                             repo_root=ROOT)["new_worker_starts"] == 0
