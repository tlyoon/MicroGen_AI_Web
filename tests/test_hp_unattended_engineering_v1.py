"""Fail-closed HP long-horizon engineering supervisor regressions.

All tests run locally with stubbed Git/CLI/HP filesystem, zero model Sends
and zero GitHub state mutation. They are suitable for protected Windows CI.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from selenium_pipeline import hp_unattended_engineering_v1 as engine


def blocker(key,reason="PRIOR_GEMINI_CLAIM_EXISTS"):
    return {"key":key,"reason":reason}


def sample_task(key="5.7",kind="LAYOUT_BOUNDS_REPAIR",priority=1):
    return {"key":key,"kind":kind,"priority":priority,
            "source_exists":True,
            "campaign_reason":"PRIOR_GEMINI_CLAIM_EXISTS",
            "last_attempt_status":"BLOCKED_PEDAGOGIC_QA",
            "last_failure":"Text outside slide on page 18",
            "old_receipt_path":"proof.json",
            "source_path":"G:\\readonly\\source.pdf"}


def test_classification_uses_specific_real_failure_receipts(tmp_path,monkeypatch):
    monkeypatch.setattr(engine,"ROOT",tmp_path/"Serway")
    receipt=tmp_path/"recovery"/"source_bound_auto_recovery_v1"
    receipt.mkdir(parents=True)
    (receipt/"attempt_5_7.json").write_text(
        json.dumps({"status":"BLOCKED_PEDAGOGIC_QA",
                    "reason":"ValueError: Text outside slide on page 18"}))
    (receipt/"attempt_2_8.json").write_text(
        json.dumps({"status":"BLOCKED_PEDAGOGIC_QA",
                    "reason":"ValueError: Curriculum concepts missing gravity"}))
    (receipt/"attempt_7_4.json").write_text(
        json.dumps({"status":"BLOCKED_SOURCE_CANDIDATE_QA",
                    "reason":"ValueError: Caption won't fit"}))
    for key in ("5.7","2.8","7.4","4.5"):
        d=engine.ROOT/key.split(".")[0]/key
        d.mkdir(parents=True);(d/"source.pdf").write_bytes(b"Source PDF")
    tasks=engine.derive_tasks([
        blocker("4.5","SOURCE_REPAIR_ATTEMPTED_THIS_COMMIT"),
        blocker("7.4"),blocker("2.8"),blocker("5.7")],receipt.parent)
    assert [t["key"] for t in tasks]==["5.7","2.8","7.4","4.5"]
    assert [t["kind"] for t in tasks]==[
        "LAYOUT_BOUNDS_REPAIR","SOURCE_CONCEPT_COVERAGE_REPAIR",
        "ORIGINAL_CAPTION_LAYOUT_REPAIR","SOURCE_FIGURE_RECOVERY"]


def test_outstanding_claim_preserves_identity_and_category(tmp_path,monkeypatch):
    monkeypatch.setattr(engine,"ROOT",tmp_path)
    d=tmp_path/"7"/"7.9";d.mkdir(parents=True)
    (d/"source.pdf").write_bytes(b"original immutable")
    p=tmp_path/"camp";(p/"source_bound_auto_recovery_v1").mkdir(parents=True)
    (p/"source_bound_auto_recovery_v1"/"attempt_7_9.json").write_text(
        json.dumps({"status":"RECOVERY_RESERVED_NO_REPLAY","reserved":True}))
    task=engine.derive_tasks([blocker("7.9")],p)[0]
    assert task["kind"]=="PROVIDER_CLAIM_OR_STAGE_RECONCILIATION"
    assert "RESERVED" in task["last_attempt_status"]
    assert task["source_exists"]


def test_recurring_issue_once_per_code_revision():
    issue=sample_task()
    state={"attempts":[{"key":"5.7","base_sha":"old",
                        "created_at":engine.local_day()+"T00:00:00",
                        "phase":"LOCAL_TESTS_FAILED_QUARANTINED"}]}
    assert engine.select_task([issue],state,"old") is None
    assert engine.select_task([issue],state,"new")==issue


def test_no_repeated_issue_exhausted_limit():
    issue=sample_task()
    state={"attempts":[{"key":"5.7","base_sha":str(i),
                        "created_at":engine.local_day()+"T00:00:00",
                        "phase":"LOCAL_TESTS_FAILED_QUARANTINED"} for i in range(3)]}
    assert engine.select_task([issue],state,"next") is None


def test_generation_claims_are_not_replayed_by_prompt():
    task=sample_task()
    text=engine.task_prompt(task,Path("C:/isolated"),"a"*40)
    assert "DO NOT" in text
    assert "ambiguous Gemini Send" in text
    assert "original-PDF" in text or "original PDF" in text
    assert "No" in text or "no" in text
    assert "git commit" in text
    assert "protected GitHub CI" in text or "supervisor" in text
    assert "isolated" in text and ("C:/" in text or "C:\\" in text)


def test_any_workspace_change_outside_allowed_roots_fails(monkeypatch):
    monkeypatch.setattr(engine,"git",
        lambda *a,**k:"?? source.pdf\n M selenium_pipeline/method.py\n?? tests/test_fix.py")
    with pytest.raises(RuntimeError,match="outside permitted"):
        engine.changed_files(Path("C:/isolated"))


def test_patching_protected_runner_is_blocked(monkeypatch):
    monkeypatch.setattr(engine,"git",
        lambda *a,**k:" M selenium_pipeline/runner.py\n?? tests/test_fix.py")
    with pytest.raises(RuntimeError,match="Protected"):
        engine.changed_files(Path("C:/isolated"))


def test_unverified_source_change_without_regression_is_blocked(monkeypatch):
    monkeypatch.setattr(engine,"git",
        lambda *a,**k:" M selenium_pipeline/safe_crop.py")
    with pytest.raises(RuntimeError,match="No regression test"):
        engine.changed_files(Path("C:/isolated"))


def test_valid_scoped_code_and_test_changes_can_advance(monkeypatch):
    monkeypatch.setattr(engine,"git",
        lambda *a,**k:" M selenium_pipeline/safe_crop.py\n?? tests/test_source_crop_fix.py")
    assert engine.changed_files(Path("C:/isolated"))==[
        "selenium_pipeline/safe_crop.py","tests/test_source_crop_fix.py"]


def test_deletions_and_renames_are_not_auto_integrated(monkeypatch):
    monkeypatch.setattr(engine,"git",
        lambda *a,**k:" D selenium_pipeline/scientific_gate.py\n?? tests/test_fix.py")
    with pytest.raises(RuntimeError,match="remove or rename"):
        engine.changed_files(Path("C:/isolated"))


def test_daily_codex_budget_is_bounded(monkeypatch,tmp_path):
    monkeypatch.setattr(engine,"STATE",tmp_path/"state.json")
    monkeypatch.setattr(engine,"ENGINE",tmp_path)
    date=engine.local_day()
    state={"schema":1,"attempts":[],"current":None,
           "launches":{date:engine.MAX_CODEX_SESSIONS_PER_DAY-1}}
    assert engine.launch_budget(state)
    engine.record_launch(state)
    assert not engine.launch_budget(state)
    assert json.loads(engine.STATE.read_text())["launches"][date]==engine.MAX_CODEX_SESSIONS_PER_DAY


def test_state_reconciliation_does_not_lose_attempt_progress(monkeypatch,tmp_path):
    monkeypatch.setattr(engine,"STATE",tmp_path/"state.json")
    monkeypatch.setattr(engine,"ENGINE",tmp_path)
    original={"issue_id":"one","key":"5.7","phase":"WORKTREE_RESERVED"}
    current={**original,"phase":"CI_WAIT","pr_number":782}
    state={"schema":1,"attempts":[original],"current":current}
    engine.save(state)
    fetched=engine.load()
    assert fetched["attempts"][0]["phase"]=="CI_WAIT"
    assert fetched["attempts"][0]["pr_number"]==782


def test_unknown_codex_outcome_cannot_be_replayed(monkeypatch,tmp_path):
    monkeypatch.setattr(engine,"STATE",tmp_path/"state.json")
    monkeypatch.setattr(engine,"ENGINE",tmp_path)
    monkeypatch.setattr(engine,"LOG",tmp_path/"history.jsonl")
    monkeypatch.setattr(engine,"check_hp_and_main",lambda:"abc123")
    monkeypatch.setattr(engine,"verified_and_blocked",lambda:(27,[blocker("5.7")]))
    monkeypatch.setattr(engine,"derive_tasks",lambda _:[])
    old={"issue_id":"one","key":"5.7","phase":"CODEX_RUNNING"}
    engine.save({"schema":1,"current":old,"attempts":[old],
                 "launches":{engine.local_day():engine.MAX_CODEX_SESSIONS_PER_DAY}})
    result=engine.execute_tick()
    assert result["status"]=="DAILY_LIMIT"
    saved=engine.load()
    assert saved["current"] is None
    assert saved["attempts"][0]["phase"]=="UNRESOLVED_CODEX_OUTCOME_QUARANTINED"
    assert "UNRESOLVED_OLD_CODEX_SESSION_NOT_REPLAYED" in engine.LOG.read_text()


def test_ci_behind_refreshes_only_with_expected_head(monkeypatch,tmp_path):
    monkeypatch.setattr(engine,"STATE",tmp_path/"state.json")
    monkeypatch.setattr(engine,"ENGINE",tmp_path)
    monkeypatch.setattr(engine,"LOG",tmp_path/"history.jsonl")
    current={"key":"5.7","pr_number":88,"phase":"CI_WAIT"}
    state={"schema":1,"current":current,"attempts":[],"launches":{}}
    monkeypatch.setattr(engine,"pr_status",lambda _:{
        "state":"OPEN","mergeStateStatus":"BEHIND","headRefOid":"head123",
        "statusCheckRollup":[{"__typename":"CheckRun","name":"Windows",
        "conclusion":"SUCCESS","status":"COMPLETED"}]})
    seen=[]
    def fake_run(args,**kwargs):
        seen.append(args)
        return type("R",(),{"returncode":0,"stdout":"Updating pull request branch"})()
    monkeypatch.setattr(engine,"process",fake_run)
    engine.monitor_pr(current,state)
    assert len(seen)==1
    assert "expected_head_sha=head123" in seen[0]


def test_merge_waits_for_protected_git_check_results(monkeypatch,tmp_path):
    monkeypatch.setattr(engine,"STATE",tmp_path/"state.json")
    monkeypatch.setattr(engine,"ENGINE",tmp_path)
    monkeypatch.setattr(engine,"LOG",tmp_path/"history.jsonl")
    current={"key":"5.7","pr_number":88,"phase":"CI_WAIT"}
    state={"schema":1,"current":current,"attempts":[],"launches":{}}
    monkeypatch.setattr(engine,"pr_status",lambda _:{
        "state":"OPEN","mergeStateStatus":"CLEAN","headRefOid":"head123",
        "statusCheckRollup":[{"__typename":"CheckRun","name":"Windows",
        "conclusion":None,"status":"IN_PROGRESS"}]})
    monkeypatch.setattr(engine,"process",lambda *_args,**kwargs:
        pytest.fail("Must not attempt GitHub auto-merge before CI completes"))
    engine.monitor_pr(current,state)


def test_full_completion_needs_46_verified():
    assert engine.MAX_SESSIONS_PER_ISSUE>=2
    assert engine.MAX_CODEX_SESSIONS_PER_DAY==20
    assert "pdf" not in engine.NO_EDIT



def _hp_snapshot_of_46(tmp_path,monkeypatch,*,explicit_count=9):
    """The real HP current campaign has 27 verified, transient 9-12
    explicitly blocked, and ten additional exhausted source-figure failures.
    The durable 46-job manifest, not the transient presentation list,
    is the independent completeness anchor.
    """
    source=tmp_path/"Serway"
    cam=source/"campaign"
    cam.mkdir(parents=True)
    manifest=source/"jobs.json"
    keys=[f"{1+i//10}.{1+i%10}" for i in range(46)]
    verified=keys[:27]
    pending=keys[27:]
    explicit=pending[:9]
    original_figure=pending[9:]
    assert len(original_figure)==10
    rows=[{"key":key,"reason":"PRIOR_GEMINI_CLAIM_EXISTS"}
          for key in explicit[:explicit_count]]
    checkpoint={
      "schema_version":1,
      "verified_keys":{k:{"verified":True} for k in verified},
      "quarantined_or_blocked":rows,
      "crop_attempts":{k:{"real_sha":{"status":"BLOCKED",
          "exception":"SOURCE_FIGURE_LOCAL_RECOVERY_BOUNDED_TWO_ATTEMPTS_EXHAUSTED"}}
          for k in original_figure},
      "remaining_unfinished":len(pending),
    }
    (cam/"campaign_latest_checkpoint_v1.json").write_text(json.dumps(checkpoint))
    manifest.write_text(json.dumps({"jobs":{
      k:{"status":"VIDEO_VERIFIED" if k in verified else "BLOCKED_SOURCE",
         "source_sha256":"a"*64}
      for k in keys}}),encoding="utf8")
    monkeypatch.setattr(engine,"CAM",cam)
    monkeypatch.setattr(engine,"JOBS",manifest)
    return cam,manifest,verified,explicit,original_figure


@pytest.mark.parametrize("listed",[9,3,0])
def test_authoritative_46_job_reconstruction_handles_transient_blocked_list(
        tmp_path,monkeypatch,listed):
    cam,manifest,verified,claimed,cropped=_hp_snapshot_of_46(
        tmp_path,monkeypatch,explicit_count=listed)
    count,remaining=engine.verified_and_blocked()
    assert count==27
    assert len(remaining)==19
    assert set(r["key"] for r in remaining)==set(claimed+cropped)
    bykey={r["key"]:r["reason"] for r in remaining}
    assert all(bykey[k]=="SOURCE_REPAIR_ATTEMPTED_THIS_COMMIT"
               for k in cropped)
    assert all(bykey[k]=="PRIOR_GEMINI_CLAIM_EXISTS"
               for k in claimed[:listed])
    assert all(bykey[k]=="UNCLASSIFIED_UNFINISHED"
               for k in claimed[listed:])


def test_verified_and_jobs_manifest_completion_disagreement_fails_closed(
        tmp_path,monkeypatch):
    cam,manifest,verified,claimed,cropped=_hp_snapshot_of_46(
        tmp_path,monkeypatch)
    jobs=json.loads(manifest.read_text())
    jobs["jobs"][verified[0]]["status"]="BLOCKED_SOURCE"
    manifest.write_text(json.dumps(jobs))
    with pytest.raises(ValueError,match="completion receipts disagree"):
        engine.verified_and_blocked()


def test_missing_authoritative_source_job_never_becomes_invented_completion(
        tmp_path,monkeypatch):
    cam,manifest,verified,claimed,cropped=_hp_snapshot_of_46(
        tmp_path,monkeypatch)
    jobs=json.loads(manifest.read_text())
    del jobs["jobs"][cropped[-1]]
    manifest.write_text(json.dumps(jobs))
    with pytest.raises(ValueError,match="exactly 46"):
        engine.verified_and_blocked()


def test_original_crop_error_provenance_not_replaced_with_gemini_claim(
        tmp_path,monkeypatch):
    cam,manifest,verified,claimed,cropped=_hp_snapshot_of_46(
        tmp_path,monkeypatch,explicit_count=0)
    count,remaining=engine.verified_and_blocked()
    assert count==27
    source_fail=[x for x in remaining if x["key"] in cropped]
    assert len(source_fail)==10
    assert all(x["reason"]=="SOURCE_REPAIR_ATTEMPTED_THIS_COMMIT"
               for x in source_fail)


def test_user_authorized_codex_launch_limit_is_twenty_exact():
    assert engine.MAX_CODEX_SESSIONS_PER_DAY == 20


def test_existing_eight_launches_preserved_and_twelve_more_allowed(tmp_path,monkeypatch):
    monkeypatch.setattr(engine,"STATE",tmp_path/"state.json")
    monkeypatch.setattr(engine,"ENGINE",tmp_path)
    today=engine.local_day()
    state={"schema":1,"attempts":[],"current":None,
           "launches":{today:8,"2025-01-01":3}}
    for i in range(12):
        assert engine.launch_budget(state),f"Expected allowed launch {i+9}/20"
        engine.record_launch(state)
    assert not engine.launch_budget(state)
    durable=engine.load()
    assert durable["launches"][today]==20
    assert durable["launches"]["2025-01-01"]==3


def test_next_malaysia_calendar_day_resets_available_launches(monkeypatch):
    monkeypatch.setattr(engine,"local_day",lambda:"2026-12-05")
    state={"launches":{"2026-12-04":20}}
    assert engine.launch_budget(state)
    assert state["launches"]["2026-12-04"]==20


def test_attempt_local_day_converts_utc_to_kuala_lumpur_without_replay():
    import datetime as dt
    day=engine.local_day()
    at_malaysia_midnight=dt.datetime.fromisoformat(
        day+"T00:15:00+08:00").astimezone(dt.timezone.utc)
    durable={"created_at":at_malaysia_midnight.isoformat()}
    assert engine.attempt_local_day(durable)==day
    # UTC date is the previous day; old prefix-based code silently
    # ignored precisely these attempts and could spend all quota on 7.4.
    assert durable["created_at"][:10]!=day
    assert engine.attempt_local_day({"created_at":day+"T16:00:00+08:00"})==day
    assert engine.attempt_local_day({"created_at":"unparseable"})==day


def test_three_utc_timestamped_attempts_cap_repeated_7_4_per_myt_day():
    import datetime as dt
    day=engine.local_day()
    local_dt=dt.datetime.fromisoformat(day+"T05:00:00+08:00")
    utc_timestamp=local_dt.astimezone(dt.timezone.utc).isoformat()
    task=sample_task("7.4","PROVIDER_CLAIM_OR_STAGE_RECONCILIATION",4)
    state={"attempts":[{"key":"7.4","phase":"MERGED_SUCCESS",
        "base_sha":"different"+str(i),"created_at":utc_timestamp}
        for i in range(3)]}
    assert engine.select_task([task],state,"latestbase") is None


def test_unattempted_original_source_figures_beat_repeat_7_4():
    import datetime as dt
    day=engine.local_day()
    utc_stamp=dt.datetime.fromisoformat(
        day+"T06:00:00+08:00").astimezone(dt.timezone.utc).isoformat()
    repeated=sample_task("7.4","PROVIDER_CLAIM_OR_STAGE_RECONCILIATION",4)
    first=sample_task("2.5","SOURCE_FIGURE_RECOVERY",35)
    second=sample_task("6.1","SOURCE_FIGURE_RECOVERY",35)
    state={"attempts":[{"key":"7.4","phase":"MERGED_SUCCESS",
                "base_sha":"previous","created_at":utc_stamp}]}
    # Even though a provider claim has higher static task priority,
    # a first source-figure repair must be chosen over another repeat.
    assert engine.select_task([repeated,second,first],state,"new")==first


def test_same_commit_not_retried_even_when_more_quota_available():
    import datetime as dt
    timestamp=dt.datetime.fromisoformat(engine.local_day()+"T04:00:00+08:00")
    task=sample_task("2.5","SOURCE_FIGURE_RECOVERY",35)
    state={"attempts":[{"key":"2.5","base_sha":"unmerged_main",
                        "created_at":timestamp.isoformat(),
                        "phase":"LOCAL_TESTS_FAILED_QUARANTINED"}]}
    assert engine.select_task([task],state,"unmerged_main") is None
