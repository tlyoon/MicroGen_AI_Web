"""Unattended HP-only long-horizon engineering recovery for Serway 1–7.

This is a REAL bounded engineering executor, not a polling-only task.
It discovers a blocked scientific job, commissions ONE isolated Codex CLI
repair, locally tests the code, opens a protected GitHub PR, and observes
CI/automatic merging. A successful merge wakes the existing HP production
controllers to resume the campaign. Failed CI can trigger a bounded new
repair session. Every potentially costly attempt is reserved on disk FIRST.

No model generation Sends, PDF edits, source figure substitutions, paid API
fallbacks, CI bypass, or direct edits to the clean production main checkout.
Codex is limited to sandbox=workspace-write in a separate Git worktree.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
try:
    import msvcrt  # Windows-only; HP execution is separately host-locked.
except ImportError:  # Keep pure classification tests importable on Linux CI.
    msvcrt=None
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid
from typing import Any
from .hp_engineering_source_evidence_v1 import (
    DIRECTORY as PRIVATE_SOURCE_EVIDENCE_DIR,
    stage_source_evidence,
    verify_and_clear_source_evidence,
)

ROOT=Path(r"G:\My Drive\Serway\Serway_1_7")
CAM=ROOT/".microgen_ch17_latest_hp_campaign_20261201"
JOBS=ROOT/".microgen_ch1_7_coordination"/"autonomous_hp_full_pipeline_v2.json"
REPO=Path(r"C:\Users\tlyoo\AppData\Local\Microvid\MicroGen_AI_Web_Serway_CH1_7_latest_56b3c82_20261201")
PY=Path(r"C:\Users\tlyoo\miniforge3\envs\microgen_ai\python.exe")
NODE=Path(r"C:\Program Files\nodejs\node.exe")
CODEX_JS=Path.home()/"AppData"/"Roaming"/"npm"/"node_modules"/"@openai"/"codex"/"bin"/"codex.js"
ENGINE=Path.home()/"AppData"/"Local"/"Microvid"/"MicroGen_HP_UnattendedEngineering_v1"
WT_BASE=ENGINE/"worktrees"
STATE=ENGINE/"state.json"
LOG=ENGINE/"history.jsonl"
LOCK=ENGINE/"supervisor.lock"
MAX_CODEX_SESSIONS_PER_DAY=20  # User-authorized HP engineering launches / Malaysia calendar day
MAX_CI_REPAIR_SESSIONS_PER_PR=2
MAX_SESSIONS_PER_ISSUE=3
CODEX_MAX_SECONDS=1100
TEST_MAX_SECONDS=360
VALID_ROOTS=("selenium_pipeline/","tests/","docs/")
NO_EDIT=(
    ".github/", "pyproject.toml","requirements.txt","setup.py",
    "selenium_pipeline/runner.py", # don't bypass downstream source gates
)
REGRESSIONS=(
    "tests/test_hp_long_horizon_source_pdf_recovery_20261203.py",
    "tests/test_hp_source_figure_handoff_repair_20261203.py",
    "tests/test_hp_saved_narration_no_replay_20261203.py",
    "tests/test_hp_source_excerpt_layout_recovery_20261203.py",
    "tests/test_hp_unattended_engineering_v1.py",
)

MALAYSIA_TIMEZONE=dt.timezone(dt.timedelta(hours=8))  # MYT has no daylight saving

def now():return dt.datetime.now(dt.timezone.utc).isoformat()
def local_day():
    """Date of the HP engineering quota in Asia/Kuala_Lumpur, not UTC."""
    return dt.datetime.now(MALAYSIA_TIMEZONE).date().isoformat()

def attempt_local_day(row:dict)->str:
    """Convert durable UTC attempt timestamps to the quota's MYT day.

    Previous code compared raw UTC ISO date prefixes to local_day(), so
    a repair at 04:00 MYT appeared to be from *yesterday*, permitting
    repeated attempts for one section despite a nominal per-issue cap.
    Preserve legacy timezone-naive date strings as local timestamps.
    """
    raw=str(row.get("created_at") or "")
    if not raw:return local_day()  # Fail closed on legacy unknown attempt times
    try:
        when=dt.datetime.fromisoformat(raw.replace("Z","+00:00"))
    except ValueError:
        return local_day()  # Unknown historical attempt counts against today.
    if when.tzinfo is None:
        return when.date().isoformat()
    return when.astimezone(MALAYSIA_TIMEZONE).date().isoformat()
def emit(event:str,**details):
    ENGINE.mkdir(parents=True,exist_ok=True)
    row={"utc":now(),"event":event,**details}
    with LOG.open("a",encoding="utf8") as handle:
        handle.write(json.dumps(row,ensure_ascii=False,default=str)+"\n")
    print("HP_AUTONOMOUS_ENGINEERING "+json.dumps(row,ensure_ascii=False,default=str),flush=True)

def save(state:dict):
    ENGINE.mkdir(parents=True,exist_ok=True)
    # Reconcile the current object with the historical immutable audit list.
    # JSON reload otherwise creates two distinct copies of the same issue.
    current=state.get("current")
    if current and current.get("issue_id"):
        for i,entry in enumerate(state.get("attempts",[])):
            if entry.get("issue_id")==current["issue_id"]:
                state["attempts"][i]=dict(current)
                break
    tmp=STATE.with_suffix(".partial")
    tmp.write_text(json.dumps(state,indent=2,ensure_ascii=False),encoding="utf8")
    os.replace(tmp,STATE)

def close_current(state:dict,current:dict):
    """Archive last action before removing the active pointer."""
    state["current"]=current
    save(state)
    state["current"]=None
    save(state)

def load()->dict:
    if not STATE.exists():
        return {"schema":1,"created_at":now(),"attempts":[],"current":None,
                "launches":{},"last_tick":None,"last_verified":None}
    data=json.loads(STATE.read_text(encoding="utf8"))
    if data.get("schema")!=1:raise ValueError("Unknown engineering state schema")
    return data

def process(args:list[str],*,cwd:Path|None=None,timeout:int=70,
            stdin:str|None=None,env:dict|None=None)->subprocess.CompletedProcess:
    return subprocess.run([str(x) for x in args],cwd=str(cwd) if cwd else None,
        input=stdin,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
        text=True,encoding="utf8",errors="replace",timeout=timeout,
        env=env,check=False)

def must(args:list[str],**kwargs)->str:
    result=process(args,**kwargs)
    if result.returncode:
        raise RuntimeError(f"{args[0]} exited {result.returncode}: {result.stdout[-900:]}")
    # Preserve leading whitespace in machine-readable Git output. In
    # 'git status --porcelain', the first two columns are status codes:
    # ' M path.py' has a SIGNIFICANT leading space. General .strip()
    # destroys that first column and silently truncates the filename
    # ('selenium_pipeline' -> 'elenium_pipeline'), rejecting real repairs.
    # Only trailing line terminators may be removed here.
    return result.stdout.rstrip("\r\n")

def git(*args,cwd:Path=REPO,timeout:int=65)->str:
    return must(["git","-C",str(cwd),*args],timeout=timeout)

def gh(*args,timeout:int=55)->str:
    return must(["gh",*args,"-R","tlyoon/MicroGen_AI_Web"],timeout=timeout)

def check_hp_and_main()->str:
    hostname=(os.environ.get("COMPUTERNAME") or "").strip().lower()
    if hostname!="hp":
        raise RuntimeError("Hard safety stop: engineering controller restricted to HP")
    for path in (REPO,PY,NODE,CODEX_JS,CAM):
        if not path.exists():raise FileNotFoundError("Required verified HP asset absent: "+str(path))
    if git("status","--porcelain"):
        raise RuntimeError("Production checkout is dirty; do not launch engineering")
    local=git("rev-parse","HEAD")
    # Safe inspection only. The normal HP campaign owns cutover of origin/main.
    git("fetch","origin","main",timeout=80)
    upstream=git("rev-parse","origin/main")
    if local!=upstream:
        raise RuntimeError("HP main cutover pending; no development on stale code")
    return local

def verified_and_blocked()->tuple[int,list[dict]]:
    """Recover ALL 46 sections from authoritative jobs, not a transient queue.

    The five-minute HP campaign only lists the blockers it is handling *in
    this tick*; its quarantined_or_blocked list legitimately moves from 9
    to 12 or 19 while selecting eligible/figure jobs. Treating that list
    as exhaustive permanently stalled the first unattended Codex launch.
    Reconstruct source-figure failures from the durable crop attempt ledger
    and preserve every previous Gemini claim without inventing evidence.
    """
    checkpoint=json.loads((CAM/"campaign_latest_checkpoint_v1.json").read_text("utf8"))
    manifest=json.loads(JOBS.read_text(encoding="utf-8-sig"))
    jobs=manifest.get("jobs",{})
    if not isinstance(jobs,dict) or len(jobs)!=46:
        raise ValueError("Expected exactly 46 authoritative source jobs")
    verified=checkpoint.get("verified_keys",{})
    if not isinstance(verified,(dict,list)):
        raise ValueError("Malformed verified keys")
    verified_set=set(verified)
    if not verified_set.issubset(jobs):
        raise ValueError("Verified section absent from authoritative manifest")
    jobs_verified={k for k,j in jobs.items() if j.get("status")=="VIDEO_VERIFIED"}
    if jobs_verified!=verified_set:
        raise ValueError("Campaign and source-job completion receipts disagree; defer until reconciled")
    incomplete=set(jobs)-verified_set
    listed=checkpoint.get("quarantined_or_blocked",[])
    if not isinstance(listed,list):raise ValueError("Malformed campaign blocker list")
    explicit={}
    for entry in listed:
        if not isinstance(entry,dict):raise ValueError("Non-object blocker row")
        key=entry.get("key")
        if key in incomplete:explicit[key]=dict(entry)
    crop=checkpoint.get("crop_attempts",{})
    if not isinstance(crop,dict):raise ValueError("Malformed source-crop attempt ledger")
    rows=[]
    for key in sorted(incomplete,key=lambda k:tuple(int(n) for n in k.split("."))):
        if key in explicit:
            rows.append(explicit[key])
        elif key in crop and isinstance(crop[key],dict):
            # The section-specific immutable source-crop attempts already
            # prove source figure verification failed; never assume success.
            rows.append({"key":key,"reason":"SOURCE_REPAIR_ATTEMPTED_THIS_COMMIT"})
        else:
            rows.append({"key":key,"reason":"UNCLASSIFIED_UNFINISHED"})
    if len(rows)+len(verified_set)!=46:
        raise ValueError("Internal reconstructed source queue count differs from 46")
    return len(verified_set),rows

def derive_tasks(blockers:list[dict],campaign:Path=CAM)->list[dict]:
    """Deterministic classification from *real* failed proof/claim receipts."""
    tasklist=[]
    for row in blockers:
        key=str(row.get("key",""))
        reason=str(row.get("reason",""))
        if not re.fullmatch(r"[1-7]\.\d{1,2}",key):continue
        key_under=key.replace(".","_")
        receipt=campaign/"source_bound_auto_recovery_v1"/("attempt_"+key_under+".json")
        attempt={}
        if receipt.exists():
            try:attempt=json.loads(receipt.read_text("utf8"))
            except (OSError,ValueError):
                attempt={"status":"CORRUPT_ATTEMPT_RECEIPT"}
        status=str(attempt.get("status",""))
        cause=str(attempt.get("reason") or attempt.get("error") or "")
        if reason=="SOURCE_REPAIR_ATTEMPTED_THIS_COMMIT":
            kind="SOURCE_FIGURE_RECOVERY"
            priority=35
        elif status in ("RECOVERY_RESERVED_NO_REPLAY","WORKER_INTERRUPTED_NO_REPLAY"):
            kind="PROVIDER_CLAIM_OR_STAGE_RECONCILIATION"
            priority=4
        elif "Text outside slide" in cause:
            kind="LAYOUT_BOUNDS_REPAIR"
            priority=1
        elif "Caption won't fit" in cause:
            kind="ORIGINAL_CAPTION_LAYOUT_REPAIR"
            priority=3
        elif "Curriculum concepts missing" in cause:
            kind="SOURCE_CONCEPT_COVERAGE_REPAIR"
            priority=2
        elif "Too few complete source statements" in cause:
            kind="SPARSE_SOURCE_SENTENCE_RECOVERY"
            priority=8
        elif reason=="PRIOR_GEMINI_CLAIM_EXISTS":
            kind="AMBIGUOUS_GEMINI_CLAIM_SAFE_SALVAGE"
            priority=20
        else:
            kind="UNCLASSIFIED_SOURCE_REPAIR"
            priority=50
        src=ROOT/key.split(".")[0]/key/"source.pdf"
        tasklist.append({
            "key":key,"kind":kind,"priority":priority,
            "campaign_reason":reason,"last_attempt_status":status,
            "last_failure":cause[:1400],
            "source_path":str(src),
            "source_exists":src.is_file(),
            "old_receipt_path":str(receipt) if receipt.exists() else None,
        })
    return sorted(tasklist,key=lambda t:(t["priority"],tuple(map(int,t["key"].split(".")))))

def attempt_count(state:dict,key:str)->int:
    return sum(1 for a in state.get("attempts",[]) if a.get("key")==key and
        a.get("phase") not in ("MERGED_SUCCESS","PR_OPEN","CI_WAIT"))

def select_task(tasks:list[dict],state:dict,base:str)->dict|None:
    """Fair selection: untouched scientific blockers precede repeat attempts.

    Consume the authorized 20-session budget across distinct outstanding
    subchapters instead of repeatedly coding the same stale provider claim.
    Enforce the per-issue limit using Malaysia local dates converted from
    durable UTC receipts, even after successful merges change main SHA.
    """
    available=[]
    for item in tasks:
        key=item["key"]
        history=[a for a in state.get("attempts",[]) if a.get("key")==key]
        today=[a for a in history if attempt_local_day(a)==local_day()]
        if len(today)>=MAX_SESSIONS_PER_ISSUE:continue
        if any(a.get("base_sha")==base for a in today):continue
        if any(a.get("phase") in ("PR_OPEN","CI_WAIT","CODEX_RUNNING") for a in history):continue
        if not item["source_exists"]:continue
        available.append((len(today),int(item["priority"]),item))
    if not available:
        return None
    return min(available,key=lambda r:(r[0],r[1],
        tuple(map(int,r[2]["key"].split(".")))))[2]

def launch_budget(state:dict)->bool:
    return state.setdefault("launches",{}).get(local_day(),0)<MAX_CODEX_SESSIONS_PER_DAY

def record_launch(state:dict):
    k=local_day()
    state.setdefault("launches",{})[k]=state["launches"].get(k,0)+1
    save(state)

def task_prompt(task:dict,worktree:Path,base_sha:str,
                ci_fail:str="")->str:
    return f"""You are an unattended, strictly bounded HP-only MicroGen_AI_Web
engineering repair session. The real ZCA101 Serway 1–7 campaign has 46
subchapters and MUST advance without repeated manual instructions.

THIS SESSION'S SINGLE TASK (grounded in original, failed receipts):
Section: {task['key']}
Class: {task['kind']}
Original failure category: {task['campaign_reason']}
Last runner state: {task['last_attempt_status']}
Specific error: {task['last_failure'] or '(inspect saved evidence; do not invent)'}
Immutable source PDF path (READ ONLY): {task['source_path']}
Original attempt receipt (READ ONLY): {task['old_receipt_path']}
Repository main baseline: {base_sha}
Isolated writable Git worktree: {worktree}
SOURCE EVIDENCE ALREADY STAGED INSIDE YOUR ALLOWED SANDBOX: {worktree/PRIVATE_SOURCE_EVIDENCE_DIR}
CRITICAL: Google Drive G: is inaccessible inside your Windows sandbox. Inspect
LOCAL source.pdf, work_diagnostic and staged_candidate_diagnostic from the
staged source evidence directory above. These are byte-for-byte copies
SHA-pinned to the authoritative source; the original G: path is only an
IDENTITY REFERENCE, never access/edit it directly. Any agent modification
of staged evidence invalidates this repair and will be rejected.
Recent protected CI failure evidence, if any: {ci_fail[:2500]}

Deliver one GENERIC scientifically correct, reusable fix with targeted
reproducible tests. Inspect the actual source/figure evidence (read only),
source_caption_figure_chain_v1.py and the existing failed-recovery logs.
Inspect previous successful fixes before reinventing an algorithm.
DO NOT make up physical formulas, alter original PDF/PNG/data/claims,
re-submit an ambiguous Gemini Send, call any model-generation endpoint,
use paid TTS/API fallback, or remove source-figure/pixel/caption/scientific
verification. Source figures must be genuine original-PDF crops; do not
substitute generic illustrations. Do NOT edit user output directories.
Do NOT bypass the completion gate or count incomplete media as verified.
For a previously reserved narration, NEVER rerun narration unless prior
provider log independently proves no Send occurred.
Preserve previous working code, repair knowledge and tests.

Allowed file changes: selenium_pipeline/**/*.py; tests/**/*.py; docs/**/*.md.
Do not change runner.py, workflow files, dependencies, auth, model
configuration, Git hooks, user docs/source files or cost settings.
Write at least one regression/fault-injection test that reproduces the
specific failure and proves the repair preserves the original gate.
Run the targeted test locally and report exact commands/results.

ONLY edit files in the isolated worktree. DO NOT run git commit, push,
branch switch, open PR, merge, or alter the production checkout: the
independent supervisor will inspect your diff, run trusted tests,
stage/commit, and submit to protected GitHub CI.
If no verified fix is possible within your bounded session, do not
weaken validation: explicitly explain the unresolved blocker and leave
the worktree unchanged rather than guessing.
Conclude with files modified, test evidence and remaining caveats.
"""

def ensure_worktree(current:dict):
    WT_BASE.mkdir(parents=True,exist_ok=True)
    path=Path(current["worktree"])
    if path.exists():raise RuntimeError("Reserved worktree path already exists")
    git("worktree","add","-b",current["branch"],str(path),"origin/main",timeout=100)
    if git("rev-parse","HEAD",cwd=path)!=current["base_sha"]:
        raise RuntimeError("Isolated worktree not at expected source commit")
    emit("ISOLATED_REPAIR_WORKTREE_CREATED",key=current["key"],worktree=str(path))

def codex_once(current:dict,state:dict,*,ci_failure:str="")->bool:
    if not launch_budget(state):
        emit("DAILY_CODEX_SESSION_BUDGET_EXHAUSTED",allowed=MAX_CODEX_SESSIONS_PER_DAY)
        return False
    worktree=Path(current["worktree"])
    if not worktree.is_dir():
        raise RuntimeError("Missing isolated repair workspace")
    if not (worktree/PRIVATE_SOURCE_EVIDENCE_DIR/"source.pdf").is_file():
        raise RuntimeError("No SHA-pinned original textbook evidence in isolated Codex sandbox")
    if current.get("codex_reservation") and current["phase"]=="CODEX_RUNNING":
        raise RuntimeError("Previous Codex request outcome is unknown; do not repeat")
    token=str(uuid.uuid4())
    current["phase"]="CODEX_RUNNING"
    current["codex_reservation"]=token
    current["started_at"]=now()
    save(state)
    record_launch(state)
    prompt=task_prompt(current["task"],worktree,current["base_sha"],ci_failure)
    diag=ENGINE/"logs"
    diag.mkdir(exist_ok=True)
    outfile=diag/(current["issue_id"]+"_codex_"+token[:8]+".log")
    answer=diag/(current["issue_id"]+"_summary_"+token[:8]+".txt")
    env=os.environ.copy()
    for k in ("OPENAI_API_KEY","ANTHROPIC_API_KEY","GEMINI_API_KEY",
              "GOOGLE_API_KEY","AZURE_OPENAI_API_KEY","GH_TOKEN","GITHUB_TOKEN"):
        env.pop(k,None)
    env.update(PYTHONIOENCODING="utf-8",PYTHONUTF8="1")
    command=[str(NODE),str(CODEX_JS),"exec","-C",str(worktree),
             "-s","workspace-write","--color","never",
             "-o",str(answer),"-"]
    emit("CODEX_REPAIR_SESSION_STARTED",key=current["key"],
         budget_used=state["launches"][local_day()],
         budget_limit=MAX_CODEX_SESSIONS_PER_DAY,issue=current["issue_id"])
    with outfile.open("w",encoding="utf8") as log:
        try:
            run=subprocess.run(command,cwd=worktree,input=prompt,
                stdout=log,stderr=subprocess.STDOUT,
                encoding="utf8",errors="replace",env=env,
                timeout=CODEX_MAX_SECONDS,check=False)
            rc=run.returncode
        except subprocess.TimeoutExpired:
            rc=124
    current["codex_exit_code"]=rc
    current["codex_log"]=str(outfile)
    current["codex_summary"]=str(answer)
    current["phase"]="VALIDATE" if rc==0 else "CODEX_ERROR_QUARANTINED"
    current["codex_finished_at"]=now()
    save(state)
    emit("CODEX_REPAIR_SESSION_ENDED",key=current["key"],exit_code=rc,
         phase=current["phase"])
    return rc==0

def changed_files(worktree:Path)->list[str]:
    lines=git("status","--porcelain","--untracked-files=all",cwd=worktree)
    if not lines:return []
    names=[]
    for row in lines.splitlines():
        if len(row)<4:raise ValueError("Invalid git status record")
        status=row[:2]
        if "D" in status or "R" in status:
            raise RuntimeError("Autonomous task may not remove or rename files")
        name=row[3:].strip('"').replace("\\","/")
        if name.startswith("../") or not name.startswith(VALID_ROOTS):
            raise RuntimeError("Change outside permitted source/test/docs "+name)
        if any(name.startswith(x) for x in NO_EDIT):
            raise RuntimeError("Protected academic/provenance code cannot be changed "+name)
        if not (name.endswith(".py") or name.startswith("docs/") and name.endswith(".md")):
            raise RuntimeError("Unapproved file type changed "+name)
        names.append(name)
    if not any(name.startswith("tests/") and name.endswith(".py") for name in names):
        raise RuntimeError("No regression test added/changed; refuse PR")
    return sorted(set(names))

def run_local_tests(current:dict)->list[str]:
    worktree=Path(current["worktree"])
    # The untrusted coding agent may NOT tamper with the original source
    # snapshot even inside its disposable worktree. Validate byte hashes
    # and remove temporary PDF/debug copies before inspecting code edits.
    evidence=verify_and_clear_source_evidence(worktree,current["task"])
    emit("SOURCE_EVIDENCE_UNMODIFIED_AND_REMOVED",key=current["key"],
         sha=evidence["original_source_sha256"],
         exhibits=evidence["evidence_files_sha_verified"])
    names=changed_files(worktree)
    if not names:raise RuntimeError("Codex produced no source/test improvement")
    # Sanity and source-bound regression gates. Protected Windows+Linux
    # pipelines must also pass before main can accept a PR.
    must(["git","-C",str(worktree),"diff","--check"],timeout=25)
    candidates=[f for f in REGRESSIONS if (worktree/f).is_file()]
    changed_tests=[f for f in names if f.startswith("tests/") and f.endswith(".py")]
    tests=list(dict.fromkeys([*candidates,*changed_tests]))
    diag=ENGINE/"logs"/(current["issue_id"]+"_trusted_tests.log")
    cmd=[str(PY),"-X","utf8","-m","pytest","-q",*tests]
    result=process(cmd,cwd=worktree,timeout=TEST_MAX_SECONDS)
    diag.parent.mkdir(parents=True,exist_ok=True)
    diag.write_text(result.stdout[-30000:],encoding="utf8")
    if result.returncode:
        raise RuntimeError("Trusted source-figure/claim/regression tests FAIL: "+result.stdout[-1100:])
    emit("TRUSTED_LOCAL_REGRESSION_PASS",key=current["key"],tests=len(tests))
    return names

def submit_pr(current:dict,state:dict,files:list[str],*,existing_pr:bool=False):
    wt=Path(current["worktree"])
    branch=current["branch"]
    git("add","--",*files,cwd=wt,timeout=40)
    staged=git("diff","--cached","--name-only",cwd=wt)
    if not staged:raise RuntimeError("No staged verified repair")
    msg=f"HP original-source recovery: {current['key']} {current['task']['kind']}"
    git("commit","-m",msg,cwd=wt,timeout=60)
    commit=git("rev-parse","HEAD",cwd=wt)
    git("push","-u","origin",branch,cwd=wt,timeout=115)
    current["last_pushed_sha"]=commit
    current["phase"]="PUSHED"
    save(state)
    if existing_pr:
        current["phase"]="CI_WAIT"
        current["last_pr_update"]=now()
        save(state)
        emit("CORRECTED_PR_PUSHED_FOR_CI",key=current["key"],pr=current["pr_number"],head=commit)
        return
    description=(
        "## Scientific blocker and reproducer\n"
        f"Section {current['key']} ({current['task']['kind']}) was blocked: "
        f"{current['task']['last_failure'] or current['task']['campaign_reason']}.\n\n"
        "## Safety and validation\n"
        "- Patch developed in HP isolated Git worktree; no live PDFs, PNGs, "
        "Moodle/Drive/YouTube or completed lectures modified.\n"
        "- Trusted HP original-source/figure and no-replay tests PASS locally; "
        "required Linux+Windows protected GitHub CI must pass before merge.\n"
        "- No Gemini slide/narration Sends, no paid API fallback, no weakening "
        "of scientific, source-figure or audio/MP4 completion gates.\n"
        f"- Base SHA: {current['base_sha']}; tested head SHA: {commit}.\n"
        "- This is unattended engineering continuation authorized for HP's "
        "ZCA101 long-horizon Chapter 1–7 production.\n"
    )
    body=ENGINE/"logs"/(current["issue_id"]+"_pr_body.md")
    body.write_text(description,encoding="utf8")
    title=f"HP autonomous ZCA101 source-safe repair: {current['key']} ({current['task']['kind']})"
    response=gh("pr","create","--base","main","--head",branch,
                "--title",title[:130],"--body-file",str(body),timeout=100)
    match=re.search(r"/pull/(\d+)",response)
    if not match:raise RuntimeError("Created PR but ID not found: "+response[-250:])
    current["pr_number"]=int(match.group(1))
    current["phase"]="CI_WAIT"
    save(state)
    # Do NOT bypass protected checks. Auto-merge only when GitHub allows it.
    auto=process(["gh","pr","merge",str(current["pr_number"]),
                  "--auto","--squash","-R","tlyoon/MicroGen_AI_Web"],timeout=70)
    if auto.returncode:
        emit("PR_AUTO_MERGE_WAIT_OR_SETUP_FAILED",pr=current["pr_number"],
             reason=auto.stdout[-350:])
    emit("PROTECTED_PR_CREATED",key=current["key"],pr=current["pr_number"],
         commit=commit,base=current["base_sha"])

def pr_status(current:dict)->dict:
    j=gh("pr","view",str(current["pr_number"]),
         "--json","state,mergeStateStatus,headRefOid,statusCheckRollup",timeout=60)
    return json.loads(j)

def ci_logs(current:dict)->str:
    result=process(["gh","pr","checks",str(current["pr_number"]),"-R",
                     "tlyoon/MicroGen_AI_Web"],timeout=45)
    return result.stdout[-3200:]

def monitor_pr(current:dict,state:dict):
    info=pr_status(current)
    status=info.get("state")
    if status=="MERGED":
        current["phase"]="MERGED_SUCCESS"
        current["merged_at"]=now()
        emit("VERIFIED_FIX_MERGED_TO_MAIN",key=current["key"],
             pr=current["pr_number"],head=info.get("headRefOid"))
        close_current(state,current)
        # Existing HP scheduled campaign and verified cutover will
        # automatically update and rerun; never force simultaneous workers.
        return
    if status=="CLOSED":
        current["phase"]="CLOSED_NO_MERGE"
        close_current(state,current)
        emit("PR_CLOSED_WITHOUT_MERGE",key=current["key"])
        return
    rollup=info.get("statusCheckRollup") or []
    checks=[c for c in rollup if c.get("__typename")=="CheckRun"]
    bad=[c for c in checks if c.get("conclusion") in ("FAILURE","CANCELLED","TIMED_OUT")]
    pending=[c for c in checks if c.get("status")!="COMPLETED"]
    if bad and not pending:
        prior=current.get("ci_repairs",0)
        if prior>=MAX_CI_REPAIR_SESSIONS_PER_PR:
            current["phase"]="CI_FAILED_EXHAUSTED"
            close_current(state,current)
            emit("CI_FAILURE_REPAIR_LIMIT",key=current["key"],pr=current["pr_number"])
            return
        if not launch_budget(state):
            emit("CI_FAILURE_WAIT_LAUNCH_BUDGET",key=current["key"])
            return
        current["ci_repairs"]=prior+1
        # Old evidence was deleted after trusted local tests. Recreate an
        # immutable snapshot for the bounded CI-fix session in the same
        # isolated worktree, never grant drive access to the agent.
        stage_source_evidence(Path(current["worktree"]),current["task"],JOBS,CAM)
        current["phase"]="CI_FIX_READY"
        save(state)
        if codex_once(current,state,ci_failure=ci_logs(current)):
            current["phase"]="VALIDATE_CI_FIX"
            save(state)
        return
    if info.get("mergeStateStatus")=="BEHIND" and checks and not pending:
        old=info.get("headRefOid")
        if not old:return
        response=process(["gh","api","--method","PUT",
            f"repos/tlyoon/MicroGen_AI_Web/pulls/{current['pr_number']}/update-branch",
            "-f",f"expected_head_sha={old}"],timeout=65)
        emit("PROTECTED_BRANCH_UPDATE_REQUESTED",pr=current["pr_number"],
             ok=response.returncode==0,reply=response.stdout[-200:])
        return
    if checks and not pending and not bad:
        action=process(["gh","pr","merge",str(current["pr_number"]),
             "--auto","--squash","-R","tlyoon/MicroGen_AI_Web"],timeout=70)
        emit("PROTECTED_AUTO_MERGE_RECONFIRMED",pr=current["pr_number"],
             outcome=action.stdout[-200:])
    else:
        emit("PROTECTED_CI_PENDING",pr=current["pr_number"],
             pending=len(pending),checks=len(checks))

def execute_tick(*,dry_run:bool=False)->dict:
    count,blockers=verified_and_blocked()
    state=load()
    base=check_hp_and_main()
    tasks=derive_tasks(blockers)
    state["last_tick"]=now()
    state["last_verified"]=count
    state["last_base_sha"]=base
    if dry_run:
        return {"verified":count,"remaining":len(blockers),"base":base,
                "current":state.get("current"),
                "next_tasks":tasks[:10],
                "budget_left":MAX_CODEX_SESSIONS_PER_DAY-state.get("launches",{}).get(local_day(),0)}
    save(state)
    if count==46:
        emit("CAMPAIGN_ALL_46_VERIFIED_NO_ENGINEERING_NEEDED")
        return {"verified":count,"status":"ALL_COMPLETED"}
    current=state.get("current")
    if current:
        phase=current.get("phase")
        if phase=="CODEX_RUNNING":
            # Unknown process outcome after hard kill/restart. Do not retry.
            # Existing worktree and logs retained for later forensic recovery.
            current["phase"]="UNRESOLVED_CODEX_OUTCOME_QUARANTINED"
            emit("UNRESOLVED_OLD_CODEX_SESSION_NOT_REPLAYED",key=current["key"])
            close_current(state,current)
        elif phase in ("CI_WAIT","PR_OPEN"):
            monitor_pr(current,state)
            return {"verified":count,"status":"MONITORING_CI","pr":current.get("pr_number")}
        elif phase in ("VALIDATE","VALIDATE_CI_FIX"):
            try:
                files=run_local_tests(current)
                submit_pr(current,state,files,existing_pr=phase=="VALIDATE_CI_FIX")
            except Exception as ex:
                current["phase"]="LOCAL_TESTS_FAILED_QUARANTINED"
                current["error"]=type(ex).__name__+": "+str(ex)[-1300:]
                close_current(state,current)
                emit("REPAIR_REJECTED_BY_TRUSTED_TESTS",key=current["key"],
                     error=current["error"])
            return {"verified":count,"status":"VALIDATED_OR_QUARANTINED"}
        else:
            close_current(state,current)
    if not launch_budget(state):
        emit("CODEX_DAILY_BUDGET_RESUMES_NEXT_DAY",spent=state["launches"].get(local_day(),0))
        return {"verified":count,"status":"DAILY_LIMIT"}
    target=select_task(tasks,state,base)
    if not target:
        emit("ALL_REPAIRS_ATTEMPTED_FOR_CURRENT_BASE",
             count=len(blockers),base=base[:12])
        return {"verified":count,"status":"NO_UNTRIED_ISSUE_THIS_SHA"}
    key=target["key"]
    short=base[:9]
    serial=len(state["attempts"])+1
    issue_id=f"{key.replace('.','_')}_{target['kind'].lower()}_{short}_{serial}"
    branch=f"fix/hp-agent-{key.replace('.','-')}-{target['kind'].lower()[:18]}-{short}-{serial}"
    current={"key":key,"issue_id":issue_id,"task":target,"branch":branch,
        "worktree":str(WT_BASE/issue_id),"base_sha":base,"created_at":now(),
        "phase":"WORKTREE_RESERVED","ci_repairs":0}
    state["attempts"].append(current)
    state["current"]=current
    save(state)
    emit("ENGINEERING_REPAIR_SELECTED",key=key,category=target["kind"],
         actual_failure=target["last_failure"],base=base[:12])
    try:
        ensure_worktree(current)
        evidence=stage_source_evidence(Path(current["worktree"]),current["task"],JOBS,CAM)
        emit("EXACT_ORIGINAL_PDF_SNAPSHOT_STAGED_FOR_CODEX",key=current["key"],
             staged_dir=str(evidence))
        current["phase"]="CODEX_READY"
        save(state)
        if not codex_once(current,state):
            # No requested costly replay without an explicit new state.
            close_current(state,current)
        return {"verified":count,"status":current["phase"],"key":key}
    except Exception as ex:
        current["phase"]="ENGINEERING_LAUNCH_BLOCKED"
        current["error"]=type(ex).__name__+": "+str(ex)[-900:]
        close_current(state,current)
        emit("ENGINEERING_START_FAIL_CLOSED",key=key,error=current["error"])
        return {"verified":count,"status":"SAFE_START_FAILURE","key":key}

def tick(*,dry_run:bool=False)->dict:
    if msvcrt is None:
        raise RuntimeError("HP native Windows OS lock unavailable: do not launch")
    ENGINE.mkdir(parents=True,exist_ok=True)
    with LOCK.open("a+b") as fh:
        fh.seek(0)
        try:msvcrt.locking(fh.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            emit("ENGINEERING_OTHER_TICK_ACTIVE")
            return {"status":"OTHER_TICK_ACTIVE"}
        try:return execute_tick(dry_run=dry_run)
        finally:
            fh.seek(0)
            msvcrt.locking(fh.fileno(),msvcrt.LK_UNLCK,1)

def main(argv:list[str]|None=None)->int:
    parser=argparse.ArgumentParser()
    parser.add_argument("--plan",action="store_true",
                        help="No model launch, no code changes, live verified classification")
    args=parser.parse_args(argv)
    try:
        result=tick(dry_run=args.plan)
        print("HP_ENGINEERING_TICK_RESULT",json.dumps(result,ensure_ascii=False),flush=True)
        return 0
    except Exception as ex:
        emit("ENGINEERING_TICK_SAFE_EXCEPTION",
             error=type(ex).__name__+": "+str(ex)[-1200:])
        return 2

if __name__=="__main__":raise SystemExit(main())
