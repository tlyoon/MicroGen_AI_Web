"""Fail-closed, cross-session MicroGen continuity checks; no external writes."""
from __future__ import annotations
import hashlib, json, os, re, subprocess
from pathlib import Path
from .development_universal_integration_contract_v1 import load_contract

REPO="tlyoon/MicroGen_AI_Web"
REQUIRED_CI=("offline-regressions","Full offline suite (Windows, Python 3.12)")
CONTRACT_PATHS=("AGENTS.md","development_specs/universal_verified_code_continuation_contract_v1.json","docs/MicroGen_Universal_Verified_Code_Integration_and_Continuation_Contract_20261204.md", "development_specs/hp_protected_integration_v1.json")
SHA=re.compile(r"[a-f0-9]{40}\Z")
TASK=re.compile(r"[A-Za-z][A-Za-z0-9_-]{1,59}\Z")

class ContinuityHold(ValueError):pass
def require(test,reason):
    if not test:raise ContinuityHold(reason)
def _sha(v):return type(v) is str and bool(SHA.fullmatch(v))
def git(repo,*args):
    p=subprocess.run(["git","-C",str(repo),*args],capture_output=True,text=True,timeout=45,
                     creationflags=subprocess.CREATE_NO_WINDOW)
    require(p.returncode==0,"GIT_READ_UNAVAILABLE")
    return p.stdout.rstrip("\r\n")
def live_main(repo,main_provider=None):
    repo=Path(repo).resolve(strict=True)
    load_contract(repo)
    remotes=git(repo,"remote").splitlines()
    remote="github" if "github" in remotes else "origin"
    require(remote in remotes,"GIT_READ_UNAVAILABLE")
    url=git(repo,"remote","get-url",remote)
    require(url in ("https://github.com/"+REPO,"https://github.com/"+REPO+".git"),"WRONG_REMOTE")
    if main_provider is None:
        lines=git(repo,"ls-remote",remote,"refs/heads/main").splitlines()
        require(len(lines)==1 and len(lines[0].split())==2,"MAIN_IDENTITY_UNAVAILABLE")
        head=lines[0].split()[0]
    else:head=main_provider()
    require(_sha(head),"MAIN_SHA_NOT_VERIFIED")
    return head
def _crlf_only_checkout_match(repo,main_sha,local,remote):
    """Allow pure LF->CRLF Windows checkout conversion only on a clean exact-HEAD checkout."""
    if not (b"\r\n" in local and b"\r" not in remote
            and b"\r" not in local.replace(b"\r\n",b"")
            and not local.startswith(b"\xef\xbb\xbf")
            and local.replace(b"\r\n",b"\n")==remote):
        return False
    try:
        return (git(repo,"rev-parse","HEAD")==main_sha
                and not git(repo,"--no-optional-locks","status",
                            "--porcelain=v1","--untracked-files=all"))
    except ContinuityHold:
        return False
def compare_contract(repo,main_sha,read_blob=None):
    """Check local contract bytes against current protected-main blobs."""
    load_contract(repo)
    require(_sha(main_sha),"MAIN_NOT_VERIFIED")
    read_blob=read_blob or (lambda name:subprocess.run(
        ["git","-C",str(repo),"show",main_sha+":"+name],capture_output=True,
        timeout=45,check=True).stdout)
    hashes={}
    for name in CONTRACT_PATHS:
        remote=read_blob(name)
        require(type(remote) is bytes and len(remote)>40,"LATEST_CONTRACT_MISSING_"+name)
        local=(Path(repo)/name).read_bytes()
        require(local==remote or _crlf_only_checkout_match(repo,main_sha,local,remote),
                "STALE_CONTRACT_"+name)
        hashes[name]=hashlib.sha256(remote).hexdigest()
    return {"status":"LATEST_CONTRACT_VERIFIED","main_sha":main_sha,"hashes":hashes}
def pr_disposition(pr,main_sha,ci=None):
    require(type(pr) is dict and type(pr.get("number")) is int,"INVALID_PR")
    require(_sha(main_sha),"MAIN_NOT_VERIFIED")
    head=pr.get("head",{}).get("sha");base=pr.get("base",{}).get("sha")
    require(_sha(head) and _sha(base),"INVALID_PR_HEAD_BASE")
    row={"number":pr["number"],"head_sha":head}
    def status(value):return {**row,"status":value}
    if pr.get("state")=="closed":return status("CLOSED_REQUIRE_DISPOSITION_PROOF")
    if pr.get("draft"):return status("DRAFT_NOT_READY")
    if pr["base"].get("ref")!="main":return status("DEPENDENCY_BRANCH_REVIEW")
    if pr.get("mergeable_state")=="dirty":return status("MERGE_CONFLICT_REQUIRES_REPAIR")
    if pr.get("mergeable_state")=="behind" or base!=main_sha:
        return {**status("HEAD_PINNED_REFRESH_AND_RETEST"),"expected_head_sha":head}
    if ci is None or ci.get("head_sha")!=head or ci.get("base_sha")!=main_sha:
        return status("WAIT_EXACT_HEAD_BASE_CI")
    jobs=ci.get("jobs") or {}
    if any(jobs.get(x)=="failure" for x in REQUIRED_CI):return status("FIX_FAILED_CI")
    if any(jobs.get(x)!="success" for x in REQUIRED_CI):return status("WAIT_EXACT_HEAD_BASE_CI")
    if pr.get("mergeable_state") not in ("clean","blocked"):return status("RECHECK_MERGEABLE")
    return status("PROTECTED_AUTOMERGE_ELIGIBLE")
def reconcile(prs,main_sha,ci_lookup=None):
    require(type(prs) is list and len(prs)<=1000,"OPEN_PR_INVENTORY_INCOMPLETE")
    seen=set();items=[]
    for pr in prs:
        require(pr.get("number") not in seen,"DUPLICATED_PR_NUMBER")
        seen.add(pr.get("number"))
        items.append(pr_disposition(pr,main_sha,ci_lookup(pr) if ci_lookup else None))
    return {"status":"ALL_OPEN_PRS_ACCOUNTED","main_sha":main_sha,
            "items":items,"unresolved_count":len(items)}
def _entries(d):
    require(type(d) is dict and type(d.get("entries")) is list,"REGISTRY_INVALID")
    seen={}
    for item in d["entries"]:
        require(type(item) is dict and type(item.get("id")) is str
                and item["id"] not in seen,"RECOVERY_RULE_COLLISION")
        seen[item["id"]]=item
    return seen
def validate_repair(previous,current,changed_files,is_blocker_fix,repo):
    old=_entries(previous);new=_entries(current)
    require(all(k in new and new[k]==v for k,v in old.items()),
            "HISTORICAL_RECOVERY_RULE_MUTATED")
    added=[v for k,v in new.items() if k not in old]
    if not is_blocker_fix:return {"status":"NON_BLOCKER_CHANGE","added":len(added)}
    require("selenium_pipeline/recovery_registry_v1.json" in changed_files and added,
            "BLOCKER_FIX_NOT_REGISTERED")
    require(any(x.startswith(("selenium_pipeline/","scripts/")) for x in changed_files),
            "BLOCKER_FIX_NOT_IMPLEMENTED")
    for item in added:
        require(item.get("enabled") is True and all(type(item.get(k)) is str and item[k].strip()
            for k in ("signature","mechanism","handler","preconditions","verification_test")),
            "REGISTERED_REPAIR_INCOMPLETE")
        test=item["verification_test"].split("::",1)[0]
        p=Path(repo)/test
        require(test.startswith("tests/") and test.endswith(".py") and
            test in changed_files and p.is_file() and not p.is_symlink(),
            "REPAIR_REPRODUCTION_REGRESSION_MISSING")
    return {"status":"REPAIR_REGISTERED_TESTED_AND_REUSABLE","added":len(added)}
def is_repair_pr(pr):
    names=[v.get("name","").lower() for v in pr.get("labels",[]) if type(v) is dict]
    title=str(pr.get("title","")).lower()
    return "blocker-repair" in names or any(re.search(r"\b"+k+r"\b",title)
            for k in ("repair","recovery","recover","blocker","fix","regression"))
def handoff_write(state_dir,payload):
    """Immutable hash-named record; NOT a distributed GitHub task lease."""
    d=Path(state_dir)
    require(d.is_dir() and not d.is_symlink(),"HANDOFF_STORAGE_INVALID")
    require(type(payload) is dict and _sha(payload.get("main_sha"))
            and type(payload.get("open_prs")) is list
            and type(payload.get("contract_sha256")) is str
            and len(payload["contract_sha256"])==64,"HANDOFF_EVIDENCE_INVALID")
    raw=json.dumps({"schema_version":1,"kind":"MICROGEN_SESSION_HANDOFF",
                    "record":payload},sort_keys=True,indent=2).encode()
    sha=hashlib.sha256(raw).hexdigest()
    target=d/("handoff_"+sha+".json")
    if target.exists():
        require(not target.is_symlink() and target.read_bytes()==raw,
                "HANDOFF_SOURCE_ALTERED")
        return target
    temp=d/("."+sha+".pending")
    try:
        with temp.open("xb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
        try:
            os.link(temp,target)
        except FileExistsError:
            require(target.read_bytes()==raw,"COMPETING_HANDOFF_RECORD")
        except OSError as exc:
            # Google Drive mounted Windows virtual filesystems may refuse
            # hardlinks (WinError 1). These are immutable context MIRRORS,
            # never a distributed lock. Exclusive create avoids overwrites.
            if getattr(exc,"winerror",None)!=1 and exc.errno not in (1,38):
                raise
            try:
                with target.open("xb") as dest:
                    dest.write(raw);dest.flush();os.fsync(dest.fileno())
            except FileExistsError:
                require(target.read_bytes()==raw,"COMPETING_DRIVE_HANDOFF_RECORD")
    finally:
        if temp.exists():temp.unlink()
    require(hashlib.sha256(target.read_bytes()).hexdigest()==sha,"HANDOFF_WRITE_NOT_VERIFIED")
    return target
def global_claim_ref(task_id):
    """A real global claim requires an atomic GitHub create-ref and read-back."""
    require(type(task_id) is str and bool(TASK.fullmatch(task_id)),"TASK_ID_INVALID")
    return "refs/heads/microgen-task-claims/"+task_id
def verify_global_claim(task_id,owner_pc,ref,sha,main_sha):
    require(ref==global_claim_ref(task_id) and _sha(sha) and sha==main_sha
            and type(owner_pc) is str and bool(owner_pc.strip()),
            "NO_ATOMIC_GITHUB_TASK_CLAIM")
    return {"status":"REMOTE_TASK_CLAIM_VERIFIED","task_id":task_id,
            "owner_pc":owner_pc,"main_sha":main_sha}
