"""Windows fault-injection for legitimate concurrent PR inventory changes.

The snapshot and the GitHub second fetch are deliberately distinct reads.
New, closed or updated PRs must never cause a fatal bootstrap failure and
must never authorize a stale GitHub branch write. Exact stable identities may
proceed through the existing protected head-pinned update contract.
"""
import json
from pathlib import Path

import pytest

from selenium_pipeline import development_session_bootstrap_v2 as boot
from selenium_pipeline.development_five_gates_v1 import ContinuityHold

MAIN="a"*40
NEXT="b"*40
HEAD="c"*40
DIFFERENT="d"*40


def snapshot(items=None, main=MAIN):
    if items is None:
        items=[{"number":100,"head_sha":HEAD,"status":"HEAD_PINNED_REFRESH_AND_RETEST"}]
    return {
        "schema_version":2, "status":"GLOBAL_HANDOFF_DISCOVERED",
        "main_sha":main,"open_prs":items,"unresolved_pr_count":len(items),
    }


def pr(number=100, head=HEAD, base=MAIN):
    return {"number":number,"state":"open","draft":False,
            "head":{"sha":head,"repo":{"full_name":boot.REPO}},
            "base":{"ref":"main","sha":base},
            "mergeable_state":"behind",
            "created_at":"2026-12-07T02:00:00Z"}


@pytest.mark.parametrize("reason,live,main,expected", [
    ("new PR", [pr(),pr(101,DIFFERENT)], MAIN, "new_pr_numbers"),
    ("closed PR", [], MAIN, "closed_pr_numbers"),
    ("revised head", [pr(head=DIFFERENT)], MAIN, "revised_pr_numbers"),
    ("same count different PR", [pr(101)], MAIN, "new_pr_numbers"),
    ("main advanced", [pr()], NEXT, "current_main_sha"),
])
def test_concurrent_pr_inventory_change_is_explicit_no_write(reason,live,main,expected):
    result=boot.safe_refresh_inventory(snapshot(),live,main)
    assert result["status"] == "PR_INVENTORY_ADVANCED_RECHECK_NEXT_CYCLE"
    assert result["github_mutation_authorized"] is False
    assert expected in result
    assert result["source_main_sha"] == MAIN


def test_exact_identity_stays_valid_without_second_count_only_guess():
    result=boot.safe_refresh_inventory(snapshot(),[pr()],MAIN)
    assert result["status"] == "EXACT_PR_INVENTORY_STABLE"
    assert result["github_mutation_authorized"] is True


@pytest.mark.parametrize("malformed", [
    [{"number":100,"head":{"sha":"unsafe"}}],
    [{"number":100,"head":None}],
    [pr(),pr()],
    [{"number":None,"head":{"sha":HEAD}}],
])
def test_invalid_live_identities_fail_closed(malformed):
    with pytest.raises(ContinuityHold):
        boot.safe_refresh_inventory(snapshot(),malformed,MAIN)


def test_read_only_live_inventory_race_does_not_break_controller(tmp_path,monkeypatch,capsys):
    record=snapshot()
    monkeypatch.setattr(boot,"snapshot",lambda **kwargs:dict(record))
    monkeypatch.setattr(boot,"fresh_open_prs",lambda:[pr(),pr(101,DIFFERENT)])
    monkeypatch.setattr(boot,"live_main",lambda repo:MAIN)
    def forbidden(*args,**kwargs):
        raise AssertionError("GitHub branch writes must be impossible on race")
    monkeypatch.setattr(boot,"refresh_behind",forbidden)
    monkeypatch.setattr(boot,"pr_disposition",forbidden)
    code=boot.main(["--check","--repo",str(tmp_path),"--state-dir",str(tmp_path),
                    "--apply-pr-refresh"])
    assert code==0
    result=json.loads(capsys.readouterr().out)
    assert result["refresh_deferred"] is True
    assert result["refresh_results"][0]["status"]=="PR_INVENTORY_ADVANCED_RECHECK_NEXT_CYCLE"
    assert list(tmp_path.glob("pr_refresh_*.json"))==[]


def test_stable_approved_pr_refresh_preserves_no_replay_claim(tmp_path,monkeypatch,capsys):
    record=snapshot()
    monkeypatch.setattr(boot,"snapshot",lambda **kwargs:dict(record))
    monkeypatch.setattr(boot,"fresh_open_prs",lambda:[pr()])
    monkeypatch.setattr(boot,"live_main",lambda repo:MAIN)
    submitted=[]
    def reviewed_refresh(*,pr,main_sha,apply):
        assert (pr["number"],main_sha,apply)==(100,MAIN,True)
        submitted.append(pr["head"]["sha"])
        return {"status":"UPDATE_SUBMITTED_VERIFY_HEAD_AND_RERUN_CI"}
    monkeypatch.setattr(boot,"refresh_behind",reviewed_refresh)
    params=["--check","--repo",str(tmp_path),"--state-dir",str(tmp_path),
            "--apply-pr-refresh"]
    assert boot.main(params)==0
    result=json.loads(capsys.readouterr().out)
    assert result["refresh_results"]==[
        {"status":"UPDATE_SUBMITTED_VERIFY_HEAD_AND_RERUN_CI"}]
    assert submitted==[HEAD]
    claim=tmp_path/("pr_refresh_100_"+HEAD+".json")
    assert claim.is_file()
    assert json.loads(claim.read_bytes())["status"]=="REMOTE_UPDATE_OUTCOME_UNCERTAIN_NO_REPLAY"
    with pytest.raises(ContinuityHold,match="PR_REFRESH_ALREADY_ATTEMPTED"):
        boot.main(params)
    assert submitted==[HEAD]


def test_pr_head_changes_during_enumeration_are_safe_retry_not_blind_accept(
        monkeypatch):
    expected = pr()
    changed = pr(head=DIFFERENT)

    def api(path):
        if path.endswith("&page=1"):
            return [expected]
        if path.endswith("/pulls/100"):
            return changed
        raise AssertionError("Unexpected GitHub API: " + path)

    monkeypatch.setattr(boot,"gh_api",api)
    with pytest.raises(boot.PRInventoryChanged,
                       match="PR_HEAD_CHANGED_DURING_ENUMERATION"):
        boot.fresh_open_prs()


def test_pr_enumeration_race_in_initial_snapshot_returns_no_write(tmp_path,monkeypatch,capsys):
    def raced_snapshot(**kwargs):
        raise boot.PRInventoryChanged("PR_HEAD_CHANGED_DURING_ENUMERATION")

    monkeypatch.setattr(boot,"snapshot",raced_snapshot)
    assert boot.main(["--check","--repo",str(tmp_path),
                      "--state-dir",str(tmp_path),"--apply-pr-refresh"]) == 0
    output=json.loads(capsys.readouterr().out)
    assert output["status"]=="PR_INVENTORY_CHANGED_DURING_DISCOVERY_NO_REMOTE_WRITE"
    assert output["github_mutation_authorized"] is False
    assert output["model_sends"]==0
    assert list(tmp_path.iterdir())==[]


def test_pr_enumeration_race_during_refresh_returns_no_write(tmp_path,monkeypatch,capsys):
    record=snapshot()
    monkeypatch.setattr(boot,"snapshot",lambda **kwargs:dict(record))
    def race():
        raise boot.PRInventoryChanged("PR_HEAD_CHANGED_DURING_ENUMERATION")
    monkeypatch.setattr(boot,"fresh_open_prs",race)
    monkeypatch.setattr(boot,"live_main",lambda repo:MAIN)
    def forbidden(*args,**kwargs):
        raise AssertionError("No GitHub branch write on an inventory race")
    monkeypatch.setattr(boot,"refresh_behind",forbidden)
    assert boot.main(["--check","--repo",str(tmp_path),
                      "--state-dir",str(tmp_path),"--apply-pr-refresh"])==0
    output=json.loads(capsys.readouterr().out)
    assert output["refresh_deferred"] is True
    assert output["refresh_results"][0]["status"] == (
        "PR_INVENTORY_CHANGED_DURING_DISCOVERY_NO_REMOTE_WRITE")
    assert list(tmp_path.glob("pr_refresh_*.json"))==[]
