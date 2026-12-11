"""Stage the next independently specified MicroGen code job without human prompting.

Only immutable, SHA-pinned, pre-authored test specifications in a local
catalog may become a code-generation request. Does not call the model, GitHub
merge or publish. Existing unsafe/uncertain jobs are NEVER replayed.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess

from .development_five_gates_v1 import REPO, global_claim_ref
from .development_persistent_selenium_author_v1 import read, validate_job
from .recovery_registry import lookup_mechanism
from .development_global_task_claim_v1 import reserve_task

KIND="autonomous_independent_test_job_selection"
SIGNATURE="CODE_AUTHOR_RUNNING_WITHOUT_NEW_SOURCE_PINNED_ELIGIBLE_JOB"
MECHANISM="STAGE_APPROVED_TEST_SHA_TO_DISTINCT_GIT_WORKTREE_ONCE"
RENEW_SIGNATURE="SOURCE_PINNED_CATALOG_EXHAUSTED_LOCAL_COPY_WHILE_REVIEWED_GIT_MAIN_ADVANCES"
RENEW_MECHANISM="ADMIT_CLEAN_MAIN_TRACKED_CATALOG_SPECS_NO_REPLAY"
CATALOG_INPUT_SIGNATURE="REVIEWED_CATALOG_PATH_PASSED_TO_BYTE_PARSER"
CATALOG_INPUT_MECHANISM="READ_GIT_PINNED_CATALOG_BYTES_BEFORE_PARSING"
SETTLEMENT_SIGNATURE="FRESH_PC_BACKLOG_MISSING_ALREADY_INTEGRATED_SOURCE_JOB"
SETTLEMENT_MECHANISM="RECONCILE_PROTECTED_MAIN_SOURCE_TEST_PAIR_BEFORE_GLOBAL_CLAIM"
SCHEMA="MICROGEN_SOURCE_PINNED_NEXT_JOB_CATALOG_V1"
CATALOG_RELATIVE="development_specs/approved_source_jobs_v1.json"
CATALOG_SHA256="cbec12b6286e0d9225cb8b7ca8933f6c71dd31b21810e4f074f569ac6ca46a7c"
CATALOG_MAX_BYTES=40_000
SHA64=re.compile(r"^[a-f0-9]{64}$")
ID=re.compile(r"^[a-z][a-z0-9_]{6,50}$")
MAX_SPECS=20
MAIN_QUERY = ["gh", "api", f"repos/{REPO}/commits/main", "--jq", ".sha"]


def need(value,reason):
    if not value:
        raise ValueError(reason)


def sha(path):
    need(path.is_file() and not path.is_symlink(),"Missing or redirected original test")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cmd(args,timeout=60):
    out=subprocess.run(args,text=True,capture_output=True,timeout=timeout)
    need(out.returncode==0,
         "Local Git or GitHub main identity unavailable: "+out.stderr[-180:])
    return out.stdout.strip()


def _catalog(data: bytes, *, reviewed_main: bool):
    need(type(data) is bytes and 0 < len(data) <= CATALOG_MAX_BYTES,
         "Approved next-task catalog must be nonempty bounded bytes")
    if not reviewed_main:
        need(hashlib.sha256(data).hexdigest()==CATALOG_SHA256,
             "Approved next-task catalog SHA differs from reviewed Git source")
    value=json.loads(data.decode("utf8"))
    need(type(value) is dict and set(value)=={
        "schema_version","status","jobs","paid_api_authorized",
        "student_publication_authorized"}
         and value["schema_version"]==1 and value["status"]==SCHEMA
         and value["paid_api_authorized"] is False
         and value["student_publication_authorized"] is False
         and type(value["jobs"]) is list
         and 1<=len(value["jobs"])<=MAX_SPECS,
         "Independent code task catalog not safely admitted")
    keys=set()
    targets=set()
    tests=set()
    for row in value["jobs"]:
        need(type(row) is dict and set(row)=={
            "job_id","spec_path","spec_sha256","test","target",
            "instruction","selenium_mode"}
             and type(row["job_id"]) is str and ID.fullmatch(row["job_id"])
             and row["job_id"] not in keys
             and type(row["spec_path"]) is str
             and re.fullmatch(r"specs/[a-z0-9_]+\.py",row["spec_path"])
             and type(row["spec_sha256"]) is str
             and SHA64.fullmatch(row["spec_sha256"])
             and type(row["test"]) is str
             and re.fullmatch(r"tests/test_[a-z0-9_]+\.py",row["test"])
             and row["test"] not in tests
             and type(row["target"]) is str
             and re.fullmatch(r"selenium_pipeline/[a-z0-9_]+\.py",
                              row["target"])
             and row["target"] not in targets
             and type(row["instruction"]) is str
             and 60<=len(row["instruction"])<=3500
             and row["selenium_mode"] in ("hydrogen","neon"),
             "Invalid original next-code task contract")
        keys.add(row["job_id"])
        targets.add(row["target"])
        tests.add(row["test"])
    return value


class ExistingSourcePairHold(ValueError):
    """Do not create another claim when original source evidence is ambiguous."""
    def __init__(self, job_id, reason):
        self.job_id = job_id
        self.reason = reason
        super().__init__(f"EXISTING_SOURCE_PAIR_{reason}: {job_id}")


def _git_blobs(repo_root, current, paths, git):
    entries = {}
    listing = git(["git", "-C", str(repo_root), "ls-tree", current,
                   "--", *paths])
    for row in listing.splitlines():
        match = re.fullmatch(r"(100644|100755) blob ([0-9a-f]{40})\t(.+)", row)
        need(match and match[3] in paths and match[3] not in entries,
             "UNTRUSTED_GIT_ENTRY")
        entries[match[3]] = match[2]
    return entries


def _blob_id(data):
    return hashlib.sha1(f"blob {len(data)}\0".encode("ascii") + data).hexdigest()


def read_pinned_file(repo_root, current, relative, git, *, maximum):
    path = repo_root / relative
    need(path.resolve() == path and not path.is_symlink() and path.is_file()
         and 0 < path.stat().st_size <= maximum, "Unsafe reviewed Git file: " + relative)
    data = path.read_bytes()
    need(_git_blobs(repo_root, current, (relative,), git).get(relative) == _blob_id(data),
         "Reviewed file differs from pinned Git source: " + relative)
    return data


def read_pinned_catalog(repo_root, current, git=cmd):
    """Parse catalog bytes verified against the caller's exact Git commit."""
    need(lookup_mechanism(KIND, CATALOG_INPUT_SIGNATURE) == CATALOG_INPUT_MECHANISM,
         "Pinned catalog byte reader missing from recovery registry")
    data = read_pinned_file(repo_root, current, CATALOG_RELATIVE, git,
                            maximum=CATALOG_MAX_BYTES)
    return _catalog(data, reviewed_main=True)


def reconcile_source_pair(*, repo_root, current, job_id, target, test,
                          original_test, git):
    """Exclude a settled source identity using its original independent test bytes."""
    need(lookup_mechanism(KIND, SETTLEMENT_SIGNATURE) == SETTLEMENT_MECHANISM,
         "Cross-PC source settlement recovery is not registered")
    try:
        entries = _git_blobs(repo_root, current, (target, test), git)
    except ValueError as exc:
        raise ExistingSourcePairHold(job_id, "UNTRUSTED_GIT_ENTRY") from exc
    for relative in (target, test):
        path = repo_root / relative
        if path.is_symlink() or path.resolve() != path:
            raise ExistingSourcePairHold(job_id, "REDIRECTED_PATH")
        if relative not in entries:
            if path.exists():
                raise ExistingSourcePairHold(job_id, "UNTRACKED_PATH")
        elif not path.is_file():
            raise ExistingSourcePairHold(job_id, "MISSING_WORKTREE_FILE")
        elif git(["git", "-C", str(repo_root), "hash-object",
                  "--path=" + relative, relative]) != entries[relative]:
            raise ExistingSourcePairHold(job_id, "WORKTREE_BLOB_MISMATCH")
    if not entries:
        return False
    if len(entries) != 2:
        raise ExistingSourcePairHold(job_id, "PARTIAL")
    if entries[test] != _blob_id(original_test):
        raise ExistingSourcePairHold(job_id, "ORIGINAL_TEST_SHA_MISMATCH")
    return True


def _claim_owner():
    host = socket.gethostname().strip().upper()
    configured = os.environ.get("COMPUTERNAME", "").strip().upper()
    need(re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,62}", host)
         and (not configured or configured == host),
         "Original code owner PC identity missing or conflicting")
    return host


def _remote_claim_sha(ident, git):
    ref = global_claim_ref(ident)
    matching = json.loads(git(["gh", "api", f"repos/{REPO}/git/matching-refs/"
                               + ref.removeprefix("refs/")]))
    need(type(matching) is list and all(type(row) is dict
         and isinstance(row.get("ref"), str) for row in matching),
         "GitHub global claim lookup returned unexpected evidence")
    exact = [row for row in matching if row["ref"] == ref]
    if not exact:
        return None
    obj = exact[0].get("object")
    need(len(exact) == 1 and type(obj) is dict and obj.get("type") == "commit"
         and re.fullmatch(r"[a-f0-9]{40}", str(obj.get("sha"))),
         "GitHub global claim ref is ambiguous")
    return obj["sha"]


def _claim_paths(backlog_root, ident):
    state = backlog_root / "state"
    need(state.is_dir() and state.resolve() == state and not state.is_symlink(),
         "Original claim store redirected")
    return (state / f"{ident}_github_global_claim_attempt.json",
            state / f"{ident}_github_global_claim.json")


def _claim_attempt(backlog_root, ident, current, owner):
    return {"status": "GLOBAL_CLAIM_ATTEMPT_RECONCILE_NO_REPLAY", "task_id": ident,
            "owner_pc": owner, "main_sha": current, "backlog_root": str(backlog_root)}


def _write_claim(path, payload):
    with path.open("xb") as stream:
        stream.write((json.dumps(payload, sort_keys=True, indent=2) + "\n").encode("utf8"))
        stream.flush()
        os.fsync(stream.fileno())


def reserve_new_job(*, backlog_root, ident, current, git):
    """Reserve one new identity or return the evidence holding that identity."""
    attempt, receipt = _claim_paths(backlog_root, ident)
    local_state = backlog_root / "state" / ident
    if any(path.exists() or path.is_symlink() for path in (attempt, receipt, local_state)):
        return "ORIGINAL_LOCAL_CLAIM_RECONCILIATION_REQUIRED"
    if git is not cmd:
        return None  # offline Git fixture, with no claim or model dispatch
    if _remote_claim_sha(ident, git) is not None:
        return "ORIGINAL_GLOBAL_CLAIM_RECONCILIATION_REQUIRED"
    owner = _claim_owner()
    need(git(MAIN_QUERY) == current, "PROTECTED_MAIN_CHANGED_BEFORE_GLOBAL_CLAIM")
    # An exclusive, durable intent prevents a repeat POST after an ambiguous
    # response, even when the ref is still absent during a later read.
    _write_claim(attempt, _claim_attempt(backlog_root, ident, current, owner))
    _write_claim(receipt, reserve_task(task_id=ident, owner_pc=owner,
                                    verified_main_sha=current))
    return None


def verify_staged_base(repo, base, current, test, original_test, git):
    need(git(["git", "-C", str(repo), "rev-list", "--parents", "-n", "1", base])
         == f"{base} {current}", "Staged job base is not the pinned protected-main parent")
    need(read_pinned_file(repo, base, test, git, maximum=12000) == original_test,
         "Staged independent test differs from original bytes")
    need(git(MAIN_QUERY) == current, "PROTECTED_MAIN_CHANGED_BEFORE_JOB_ADMISSION")


def verify_new_send_claim(backlog_root, repo, job):
    """Verify new auto-staged jobs again at the worker's first-Send boundary."""
    ident = job["job_id"]
    attempt, receipt = _claim_paths(backlog_root, ident)
    claim = read(receipt)
    parent = claim.get("main_sha")
    owner = _claim_owner()
    need(type(parent) is str and re.fullmatch(r"[a-f0-9]{40}", parent)
         and claim == {"status": "REMOTE_TASK_CLAIM_VERIFIED", "task_id": ident,
                       "owner_pc": owner, "main_sha": parent}
         and read(attempt) == _claim_attempt(backlog_root, ident, parent, owner),
         "Original auto-staged claim does not match this owner and backlog")
    base = job["base_sha"]
    need(cmd(["git", "-C", str(repo), "rev-list", "--parents", "-n", "1", base])
         == f"{base} {parent}" and _remote_claim_sha(ident, cmd) == parent
         and cmd(MAIN_QUERY) == parent, "Auto-staged claim or protected main changed before Send")


def select(*,catalog_path:Path,backlog_root:Path,repo_root:Path,
           git=cmd):
    need(lookup_mechanism(KIND,SIGNATURE)==MECHANISM,
         "New source-pinned job selection repair missing from registry")
    catalog_path=Path(catalog_path).absolute()
    backlog_root=Path(backlog_root).absolute()
    repo_root=Path(repo_root).absolute()
    need(backlog_root.is_dir() and not backlog_root.is_symlink()
         and repo_root.is_dir() and not repo_root.is_symlink()
         and (backlog_root/"inbox").is_dir()
         and (backlog_root/"state").is_dir()
         and (backlog_root/"inbox").resolve()==backlog_root/"inbox"
         and not (backlog_root/"inbox").is_symlink()
         and not repo_root.is_relative_to(backlog_root)
         and not backlog_root.is_relative_to(repo_root),
         "Source/main and original code-job inbox not isolated")
    current=git(["git","-C",str(repo_root),"rev-parse","HEAD"])
    remote=git(MAIN_QUERY)
    need(re.fullmatch(r"[a-f0-9]{40}",current) and remote==current
         and git(["git","-C",str(repo_root),"status","--porcelain"])=="",
         "Only clean exact-current protected GitHub main can stage new code")
    # Prefer the code-reviewed catalog in the exact clean GitHub main tree.
    # This allows new independent test jobs to become eligible after CI and
    # guarded deployment without editing an unreviewed mutable local catalog.
    # Keep the legacy hardcoded-SHA catalog for older isolated installations.
    main_catalog=repo_root/CATALOG_RELATIVE
    reviewed_main=main_catalog.exists() or main_catalog.is_symlink()
    if reviewed_main:
        need(lookup_mechanism(KIND,RENEW_SIGNATURE)==RENEW_MECHANISM,
             "Verified-main source-catalog renewal absent from registry")
        catalog_path=main_catalog
        catalog = read_pinned_catalog(repo_root, current, git)
    else:
        need(catalog_path.is_file() and not catalog_path.is_symlink()
             and catalog_path.resolve()==catalog_path
             and 0 < catalog_path.stat().st_size <= CATALOG_MAX_BYTES,
             "Missing or oversized approved independent-test catalog")
        catalog = _catalog(catalog_path.read_bytes(), reviewed_main=False)
    reconciled=[]
    held_claims={}
    for row in catalog["jobs"]:
        ident=row["job_id"]
        manifest=backlog_root/"inbox"/(ident+".json")
        need(not manifest.is_symlink(),"Original code job manifest redirected")
        if manifest.exists():
            # Never modify or recycle an existing original job identity.
            need(manifest.is_file(),"Original job path not a regular file")
            continue
        spec=(catalog_path.parent/row["spec_path"]).absolute()
        need(spec.is_relative_to(catalog_path.parent)
             and spec.resolve()==spec and not spec.is_symlink(),
             "Approved independent test escaped original catalog")
        if reviewed_main:
            original_test=read_pinned_file(repo_root,current,spec.relative_to(repo_root).as_posix(),
                                           git,maximum=11999)
        else:
            need(spec.is_file() and spec.stat().st_size<12000,
                 "Original independent test specimen missing or oversized")
            original_test=spec.read_bytes()
        need(hashlib.sha256(original_test).hexdigest()==row["spec_sha256"],
             "Original independent test specimen changed")
        # Cross-PC settlement must precede the global claim and any write.
        if reconcile_source_pair(repo_root=repo_root, current=current,
                                 job_id=ident, target=row["target"], test=row["test"],
                                 original_test=original_test, git=git):
            reconciled.append(ident)
            continue
        # Preserve exact first approved main source under one new branch.
        worktrees=backlog_root.parent/"MICROGEN_AUTONOMOUS_CODE_WORKTREES_V1"
        need(worktrees.is_dir() and worktrees.resolve()==worktrees and not worktrees.is_symlink()
             and not worktrees.is_relative_to(backlog_root)
             and not backlog_root.is_relative_to(worktrees),
             "Independent source-authoring worktree parent not present")
        repo=worktrees/("job_"+ident)
        if repo.exists() or repo.is_symlink():
            held_claims[ident]="ORIGINAL_WORKTREE_RECONCILIATION_REQUIRED"
            continue
        held=reserve_new_job(backlog_root=backlog_root, ident=ident, current=current, git=git)
        if held:
            held_claims[ident]=held
            continue
        branch="feature/approved_"+ident
        # The catalog is owner-authored; commit the independent test BEFORE
        # any model request. If preparation fails, do not mutate the job inbox.
        git(["git","-C",str(repo_root),"worktree","add","-b",branch,
             str(repo),current],timeout=90)
        path=repo/row["test"]
        try:
            path.parent.mkdir(parents=True,exist_ok=True)
            need(not path.parent.is_symlink(),
                 "Original independent test destination redirected")
            with path.open("xb") as stream:
                stream.write(original_test)
                stream.flush()
                os.fsync(stream.fileno())
            need(sha(path)==row["spec_sha256"],
                 "Independent test copy lost identity")
            git(["git","-C",str(repo),"add","--",row["test"]])
            git(["git","-C",str(repo),"commit","-m",
                 "Pin independent source-test "+ident])
            base=git(["git","-C",str(repo),"rev-parse","HEAD"])
            verify_staged_base(repo,base,current,row["test"],original_test,git)
            job={
                "schema_version":1,"project":"MicroGen_AI_Web",
                "job_id":ident,"authorized":True,
                "repo":str(repo),"base_sha":base,"branch":branch,
                "target":row["target"],"target_original_sha256":None,
                "test":row["test"],"test_sha256":row["spec_sha256"],
                "context_path":row["test"],
                "context_sha256":row["spec_sha256"],
                "instruction":row["instruction"],
                "selenium_mode":row["selenium_mode"],
                "max_wait_seconds":150,
                "browser_model_claims":1,
                "paid_api":False,"student_publication":False,
            }
            payload=(json.dumps(job,sort_keys=True,indent=2)+"\n").encode("utf8")
            # Source-pinned job identity is claimed ONCE atomically.
            with manifest.open("xb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            validate_job(root=backlog_root,file=manifest)
        except Exception:
            # Never delete a partially written worktree or untrusted claim
            # whose side-effect may have occurred. Surface to recovery.
            raise
        return {"status":"NEW_ELIGIBLE_CODING_JOB_STAGED",
                "job":ident,"source_commit":base,
                "reconciled_source_jobs":reconciled,
                "held_source_claims":held_claims,
                "manifest_sha256":sha(manifest),
                "test_sha256":row["spec_sha256"],
                "model_sends":0,"paid_api_requests":0,
                "student_publication_authorized":False}
    # When the pre-reviewed finite catalog is exhausted, construct new
    # independent technical tests from verified unresolved G2/G3 milestones.
    # The compiler itself is reviewed on protected GitHub main and requires
    # a live source checkpoint; it never generates scientific acceptance.
    from .development_g2g3_requirement_task_factory_v1 import derive
    result=derive(backlog_root=backlog_root,repo_root=repo_root,git=git)
    result["reconciled_source_jobs"]=reconciled+result.get("reconciled_source_jobs",[])
    result["held_source_claims"]={**held_claims,**result.get("held_source_claims",{})}
    if result["held_source_claims"] and "job" not in result:
        result["status"]="ORIGINAL_SOURCE_CLAIM_RECONCILIATION_HELD"
    return result
