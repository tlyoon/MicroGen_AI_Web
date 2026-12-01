"""An exhausted dispatch budget must report the actual remaining gate."""

from selenium_pipeline.development_continuity_executor_v71 import execute
from tests.test_development_continuity_executor_v71 import ROOT, build, sample, task


def test_dispatch_bound_does_not_label_blocked_dependency_eligible(tmp_path):
    witness = sample(tmp_path)
    plan, state = build(tmp_path, [
        task("g2_evidence", witness, authorized=False, workstream="g2"),
        task("g2_followup", witness, deps=["g2_evidence"], workstream="g2"),
        task("g3_media", witness, workstream="g3"),
    ])
    report = execute(plan_path=plan, state_dir=state, repo_root=ROOT,
                     max_dispatch=1)
    assert report["tasks"]["g3_media"]["status"] == "passed"
    assert report["tasks"]["g2_followup"]["status"] == "pending"
    assert report["status"] == "BLOCKED_OR_AWAITING_EVIDENCE"
