"""Offline regression for Yoga6 protected-main descendant reconciliation."""
from __future__ import annotations
import importlib.util
import hashlib
from pathlib import Path
import pytest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/"scripts"/"Finalize-Yoga6V12-AfterProtectedMergeV1.py"
GUARD=ROOT/"scripts"/"Run-Yoga6V12-PostMerge-Guard.ps1"
spec=importlib.util.spec_from_file_location("yoga6_v12_moving_main", SOURCE)
module=importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(module)
HEAD=module.EXPECTED_PR_HEAD
MERGE="4ba8d70c19013ac42cbc691db043c8744ced7279"
TIP="10f8658633a6255912db68dea2a85a94931b3dbe"

def gh_data(path: str, *, protected=True, ahead=True):
    if path=="pulls/708":
        return {"number":708, "head":{"sha":HEAD,
                 "ref":"fix/yoga6-v12-clean-main-drift-20261203"},
                "base":{"ref":"main"}, "state":"closed", "merged":True,
                "merge_commit_sha":MERGE}
    if path=="branches/main":
        return {"protected":protected,"commit":{"sha":TIP}}
    if path.startswith("compare/"):
        assert path==f"compare/{MERGE}...{TIP}"
        return {"status":"ahead" if ahead else "diverged",
                "merge_base_commit":{"sha":MERGE if ahead else module.ORIGINAL}}
    if path.startswith("actions/runs?"):
        assert "head_sha="+HEAD in path
        return {"workflow_runs":[
            {"head_sha":HEAD,"event":"pull_request",
             "name":"MicroGen reliability regressions",
             "status":"completed","conclusion":"success","id":47122032822}]}
    if path=="actions/runs/47122032822/jobs?per_page=100":
        return {"jobs":[{"name":name,"status":"completed","conclusion":"success"}
                        for name in ("offline-regressions",
                                     "Full offline suite (Windows, Python 3.12)")]}
    raise AssertionError("Unexpected GitHub read "+path)

def test_protected_descendant_is_accepted_after_exact_head_ci():
    with patch.object(module,"gh",side_effect=gh_data):
        assert module.protected_merge()==TIP

def test_unrelated_protected_main_is_held():
    with patch.object(module,"gh",side_effect=lambda p:gh_data(p,ahead=False)):
        with pytest.raises(module.Hold,match="PROTECTED_MAIN_NOT_DESCENDED_FROM_PR708"):
            module.protected_merge()

def test_unprotected_main_is_rejected():
    with patch.object(module,"gh",side_effect=lambda p:gh_data(p,protected=False)):
        with pytest.raises(module.Hold,match="CURRENT_MAIN_NOT_PROTECTED"):
            module.protected_merge()

def test_failed_exact_ci_does_not_allow_refresh():
    def failed_jobs(p):
        x=gh_data(p)
        if p=="actions/runs/47122032822/jobs?per_page=100":
            x["jobs"][1]["conclusion"]="failure"
        return x
    with patch.object(module,"gh",side_effect=failed_jobs):
        with pytest.raises(module.Hold,match="EXACT_HEAD_CI_JOBS_NOT_PASSED"):
            module.protected_merge()

def run_fixture(args, modified=False, **kwargs):
    args=list(map(str,args))
    if args[:3]==["git","remote","get-url"]:
        return "https://github.com/tlyoon/MicroGen_AI_Web.git"
    if args[:3]==["git","rev-parse","refs/remotes/github/main"]:
        return TIP
    if args[:2]==["git","merge-base"]:return MERGE
    if args[:3]==["git","rev-parse","FETCH_HEAD"]:return HEAD
    if args[:2]==["git","fetch"]:return ""
    if args[:2]==["git","rev-parse"] and ":" in args[-1]:
        if modified and args[-1]==TIP+":"+module.PATHS[0]:
            return "changed"
        return "verified-original"
    raise AssertionError(args)

def test_blob_integrity_over_merged_pr_and_current_main():
    with patch.object(module,"run",side_effect=run_fixture),patch.object(
            module,"gh",return_value={"merge_commit_sha":MERGE}):
        module.verify_merge_tree(TIP)

def test_changed_tested_file_blocks_refresh():
    with patch.object(module,"run",
             side_effect=lambda a,**k:run_fixture(a,modified=True,**k)),patch.object(
             module,"gh",return_value={"merge_commit_sha":MERGE}):
        with pytest.raises(module.Hold,match="TESTED_PR708_FILE_CHANGED_IN_PROTECTED_MAIN"):
            module.verify_merge_tree(TIP)

def test_guard_pins_exact_bytes_and_git_disables_windows_crlf_translation():
    expected=hashlib.sha256(SOURCE.read_bytes()).hexdigest().upper()
    assert expected in GUARD.read_text(encoding="utf8")
    rules=set((ROOT/".gitattributes").read_text(encoding="utf8").splitlines())
    assert "scripts/Finalize-Yoga6V12-AfterProtectedMergeV1.py -text" in rules
    assert "scripts/Run-Yoga6V12-PostMerge-Guard.ps1 -text" in rules

def test_fail_closed_no_unapproved_model_or_force_reset():
    body=SOURCE.read_text(encoding="utf8")
    for required in ("INDEPENDENT_SOURCE_QA_NOT_ATTESTED","refs/pull/708/head",
                     "RECONCILED_AND_RESTARTED","--ci-recovery"):
        assert required in body
    for forbidden in ("--admin","reset\",\"--hard","codex exec","ask_gemini"):
        assert forbidden not in body
