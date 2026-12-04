"""One-time, source-pinned Yoga6 V12 dirty-successor reconciliation.

No writes until PR 708 has passed exact-head CI and GitHub reports a protected
squash merge. Archives and original receipts remain immutable. Re-entrant
checkpoint permits retry after an interruption. The next Codex model request
is delegated to the existing budgeted and QA-gated native controller.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone

ROOT = Path(r"C:\Users\User\AppData\Local\Microvid\MicroGen_AI_Web_Work_v3\V12DriftRecovery_20261203")
REPO = Path(r"C:\Users\User\AppData\Local\BrilliantContentGenerator\runs\microgen-yoga6-work-v3-20261129\longhorizon-outcome-dev-v7-20261201")
INTEGRATOR = Path(r"C:\Users\User\AppData\Local\Microvid\MicroGen_AI_Web_Work_v3\VerifiedGitIntegrationV1\verified_git_integration_v1.py")
INTEGRATION_STATE = INTEGRATOR.with_name("verified_integration_receipts_v1.json")
QA = INTEGRATOR.parent / "q1a6dc4178defbfc389ba" / "1"
TASK = "MicroGen_AI_Web_Yoga6_LongHorizon_Autonomous_v12"
PR = 708
EXPECTED_PR_HEAD = "0083c6f7c7725e026a7b2057c71e8e13e797b3bb"
MAIN_BEFORE = "4edacb9223222ac2e4f28d6e8c2a4102560828e6"
ORIGINAL = "68f895cde407d565a8a29a491b15f22b28c4ba43"
PATHS = (
    "scripts/Invoke-Yoga6LongHorizonCodexAutoV8.ps1",
    "scripts/Run-Yoga6LongHorizonV8-Guard.ps1",
    "scripts/Run-Yoga6LongHorizonV10-Guard.ps1",
    "tests/test_yoga6_v12_continuation_pin.py",
)
TRACKED = PATHS[:-1]
RECEIPT = ROOT / "finalize_v12_receipt.json"

class Hold(Exception):
    pass

def need(ok, why):
    if not ok:
        raise Hold(why)

def sha(data):
    return hashlib.sha256(data).hexdigest().upper()

def run(argv, cwd=REPO, timeout=100, *, allow_failure=False):
    p=subprocess.run([str(v) for v in argv], cwd=str(cwd), capture_output=True,
                     encoding="utf-8", errors="replace", timeout=timeout)
    if p.returncode and not allow_failure:
        raise Hold("COMMAND_EXIT_"+str(p.returncode)+"_"+str(argv[0]).split("\\")[-1])
    return p.stdout.rstrip("\r\n")

def gh(part):
    return json.loads(run(["gh", "api", "repos/tlyoon/MicroGen_AI_Web/"+part]))

def write_receipt(phase, **extra):
    obj={"version":1,"phase":phase, "time_utc":datetime.now(timezone.utc).isoformat(),
         "source":str(REPO),"candidate_commit":EXPECTED_PR_HEAD,"pr":PR,
         "student_publication_authorized":False, **extra}
    tmp=RECEIPT.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj,sort_keys=True,indent=2)+"\n",encoding="utf8")
    os.replace(tmp,RECEIPT)

def task_state():
    # User-owned Task Scheduler state is verified before any source modifications.
    return run(["powershell.exe","-NoProfile","-NonInteractive","-Command",
                "([string](Get-ScheduledTask -TaskName '"+TASK+"').State)"],timeout=25)

def task_change(action):
    cmd = ("Enable-ScheduledTask" if action=="enable"
           else "Disable-ScheduledTask" if action=="disable"
           else "Start-ScheduledTask")
    run(["powershell.exe","-NoProfile","-NonInteractive","-Command",
         cmd+" -TaskName '"+TASK+"' | Out-Null"],timeout=25)

def verify_source(pinned):
    need(os.environ.get("COMPUTERNAME","").upper()=="YOGA6", "OWNER_YOGA6_REQUIRED")
    need(run(["git","branch","--show-current"])=="work/yoga6-outcome-longhorizon-v12",
         "SOURCE_BRANCH_CHANGED")
    head=run(["git","rev-parse","HEAD"])
    prior=json.loads(RECEIPT.read_text("utf8")) if RECEIPT.exists() else {}
    allowed={ORIGINAL,pinned.get("protected_merged_main")}
    if prior.get("pr")==PR and prior.get("phase") in {
        "V12_REFRESH_SUCCESSFUL","RECONCILED_AND_RESTARTED"}:
        allowed.add(prior.get("merged_main"))
    need(head in allowed,"SOURCE_HEAD_CHANGED")
    status=run(["git","status","--porcelain=v1","--untracked-files=all"])
    paths={line[3:].replace("\\","/") for line in status.splitlines() if line}
    need(paths<=set(PATHS), "UNREVIEWED_SOURCE_CHANGES_PRESENT")
    # Before the source is cleaned, both archived originals and already-restored
    # HEAD files are acceptable, to recover after an interrupted transaction.
    for rel in PATHS:
        obj=REPO / rel
        if not obj.exists():
            need(rel==PATHS[-1], "TRACKED_SOURCE_DISAPPEARED_"+rel)
            continue
        actual=sha(obj.read_bytes())
        if actual==pinned["source_sha256"][rel]:
            continue
        expected_head=run(["git","show",head+":"+rel],allow_failure=True)
        # For restored files use their Git blob hashes, never decoded stdout.
        blob=run(["git","hash-object","--",str(obj)])
        expected=run(["git","rev-parse",head+":"+rel],allow_failure=True)
        need(blob==expected and bool(expected), "SOURCE_CHANGED_UNEXPECTEDLY_"+rel)
    original_qa=json.loads((QA/"result.json").read_text(encoding="utf8"))
    need(original_qa["status"]=="PASSED" and original_qa["exit"]==0
         and original_qa["summary"].startswith("219 passed, 86 skipped")
         and sha((QA/"pytest.log").read_bytes()).lower()==original_qa["test_sha"],
         "INDEPENDENT_SOURCE_QA_NOT_ATTESTED")
    return head

def protected_merge():
    pr=gh("pulls/"+str(PR))
    need(pr["number"]==PR and pr["head"]["sha"]==EXPECTED_PR_HEAD
         and pr["head"]["ref"]=="fix/yoga6-v12-clean-main-drift-20261203"
         and pr["base"]["ref"]=="main", "GITHUB_PR_IDENTITY_CHANGED")
    if not pr.get("merged"):
        need(pr["state"]=="open","PR_CLOSED_WITHOUT_MERGE")
        return None
    merged=pr.get("merge_commit_sha")
    need(isinstance(merged,str) and len(merged)==40,"MERGED_SHA_NOT_ATTESTED")
    main=gh("branches/main")
    tip=main["commit"]["sha"]
    need(main.get("protected") is True and isinstance(tip,str) and len(tip)==40,
         "CURRENT_MAIN_NOT_PROTECTED")
    # Protected main may advance again after this exact PR was CI-tested/merged.
    # Require immutable GitHub ancestry, not equality with its historical tip.
    if tip!=merged:
        compare=gh("compare/"+merged+"..."+tip)
        need(compare.get("status")=="ahead" and
             compare.get("merge_base_commit",{}).get("sha")==merged,
             "PROTECTED_MAIN_NOT_DESCENDED_FROM_PR708")
    listing=gh("actions/runs?head_sha="+EXPECTED_PR_HEAD+"&event=pull_request&per_page=30")
    runs=[r for r in listing.get("workflow_runs",[])
          if r.get("head_sha")==EXPECTED_PR_HEAD and r.get("event")=="pull_request"
          and r.get("name")=="MicroGen reliability regressions"
          and r.get("status")=="completed" and r.get("conclusion")=="success"]
    need(len(runs)==1, "EXACT_HEAD_GITHUB_CI_NOT_SUCCESSFUL")
    jobs=gh("actions/runs/"+str(runs[0]["id"])+"/jobs?per_page=100")["jobs"]
    required={"Full offline suite (Windows, Python 3.12)","offline-regressions"}
    need({j["name"] for j in jobs}==required
         and all(j["status"]=="completed" and j["conclusion"]=="success" for j in jobs),
         "EXACT_HEAD_CI_JOBS_NOT_PASSED")
    return tip

def verify_merge_tree(tip):
    # Verify the reviewed PR head, exact protected merge, and latest main.
    pr=gh("pulls/"+str(PR))
    merged=pr["merge_commit_sha"]
    need(merged!=tip or len(tip)==40,"MERGED_SHA_INVALID")
    need(run(["git","remote","get-url","github"])==
         "https://github.com/tlyoon/MicroGen_AI_Web.git",
         "GITHUB_REMOTE_CHANGED")
    run(["git","fetch","github","main"],timeout=120)
    need(run(["git","rev-parse","refs/remotes/github/main"])==tip,
         "REMOTE_MAIN_MOVED_DURING_VERIFICATION")
    need(run(["git","merge-base",merged,tip])==merged,
         "PR708_MERGE_NOT_IN_MAIN_ANCESTRY")
    run(["git","fetch","github","refs/pull/708/head"],timeout=120)
    need(run(["git","rev-parse","FETCH_HEAD"])==EXPECTED_PR_HEAD,
         "PR708_HEAD_CHANGED")
    for p in PATHS:
        original=run(["git","rev-parse",EXPECTED_PR_HEAD+":"+p])
        merged_blob=run(["git","rev-parse",merged+":"+p])
        published=run(["git","rev-parse",tip+":"+p])
        need(original==merged_blob==published,
             "TESTED_PR708_FILE_CHANGED_IN_PROTECTED_MAIN_"+p)

def finish():
    pinned=json.loads((ROOT/"recovery_receipt.json").read_text(encoding="utf8"))
    need(pinned["status"]=="REBASED_CANDIDATE_EXACT_SHA_PRESERVED"
         and pinned["original_head"]==ORIGINAL
         and pinned["protected_main"]==MAIN_BEFORE
         and set(pinned["source_sha256"])==set(PATHS),"ARCHIVED_SOURCE_RECORD_CHANGED")
    need(sha((ROOT/"v12_original_tested_source.patch").read_bytes())==pinned["diff_sha256"],
         "ORIGINAL_SOURCE_PATCH_CHANGED")
    head=verify_source(pinned)
    merged=protected_merge()
    if not merged:
        return {"status":"WAITING_FOR_PROTECTED_PR_708","source_preserved":True}
    verify_merge_tree(merged)
    write_receipt("MERGED_SOURCE_ATTESTED", merged_main=merged, original_head=head)
    if head==merged:
        # An interrupted run may already have completed this source refresh.
        task_change("enable")
        task_change("start")
        write_receipt("RECONCILED_AND_RESTARTED", merged_main=merged)
        return {"status":"RECONCILED_AND_RESTARTED","merge":merged}
    state=task_state()
    if state=="Running":
        return {"status":"WAITING_FOR_SCHEDULER_TO_FINISH","source_preserved":True}
    need(state in {"Ready","Disabled"},"OWNER_SCHEDULER_STATE_UNEXPECTED")
    task_change("disable")
    try:
        # Exact old-source hashes and merge tree already verified; the
        # original uncommitted changes now have a protected and tested home.
        run(["git","restore","--worktree","--",*TRACKED])
        extra=REPO/PATHS[-1]
        if extra.exists():
            need(sha(extra.read_bytes())==pinned["source_sha256"][PATHS[-1]],
                 "UNTRACKED_SOURCE_CHANGED")
            extra.unlink()
        need(not run(["git","status","--porcelain=v1","--untracked-files=all"]),
             "SOURCE_STILL_DIRTY_AFTER_VERIFIED_RECOVERY")
        write_receipt("CLEAN_SOURCE_RECOVERED",merged_main=merged)
        output=run([sys.executable,"-B","-I",str(INTEGRATOR),
                    "--mode","continue","--repo",str(REPO),"--state",
                    str(INTEGRATION_STATE),"--ci-recovery"],timeout=180)
        result=json.loads(output)
        need(result.get("branch")=="work/yoga6-outcome-longhorizon-v12"
             and result.get("status") in {"SUCCESSOR_BASE_REFRESHED",
                                          "AWAITING_DISTINCT_TESTED_SOURCE"},
             "SOURCE_REFRESH_NOT_RECONCILED_"+result.get("status","UNKNOWN"))
        need(run(["git","rev-parse","HEAD"])==merged,
             "V12_DID_NOT_FOLLOW_PROTECTED_MAIN")
        write_receipt("V12_REFRESH_SUCCESSFUL",merged_main=merged,
                      integrator_status=result["status"])
    finally:
        task_change("enable")
    task_change("start")
    write_receipt("RECONCILED_AND_RESTARTED",merged_main=merged)
    return {"status":"RECONCILED_AND_RESTARTED","merge":merged}

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--check",action="store_true")
    a=parser.parse_args()
    try:
        if a.check:
            pinned=json.loads((ROOT/"recovery_receipt.json").read_text(encoding="utf8"))
            verify_source(pinned)
            out={"status":"SOURCE_PRESERVED_CHECK_OK"}
        else:out=finish()
    except (Hold,ValueError,KeyError,TypeError,OSError,subprocess.TimeoutExpired) as exc:
        out={"status":"HELD","reason":str(exc) if isinstance(exc,Hold) else type(exc).__name__}
    print(json.dumps(out,sort_keys=True))
    raise SystemExit(2 if out["status"]=="HELD" else 0)
