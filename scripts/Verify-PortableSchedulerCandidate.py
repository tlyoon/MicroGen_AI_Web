"""Source-bound HP QA and executable next-stage artifact. No remote writes.

Run under independent reviewer custody to produce separate QA, then use
--check-handoff to verify preserved source/raw receipts. This script never
claims reviewer acceptance, commits source, registers a task, installs an
owner, dispatches a model, or infers a successor start from an artifact.
"""
import argparse
from datetime import datetime, timezone
import difflib
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

TASK = "hp-portable-scheduler-activation-20261212a"
BASE = "19b3a7fd7062167db0f398aa7a7009ed0dec03b9"
TESTS = [
    "tests/test_development_portable_scheduler_v1.py",
    "tests/test_development_zenbook_owner_identity_bridge.py",
    "tests/test_development_zenbook_owner_executor_v1.py",
    "tests/test_development_zenbook_native_supervisor_v1.py",
    "tests/test_development_zenbook_postworker_v1.py",
    "tests/test_development_windows_native_owner_recovery.py",
    "tests/test_development_five_gates_v1.py",
    "tests/test_registry_pin_dependency_graph.py",
    "tests/test_recovery_registry_capacity_v2.py",
    "tests/test_recovery_integrity_baseline_20261201.py",
]
HOLDS = [
    "Independent reviewer acceptance and original raw QA under separate custody are not author receipts.",
    "No commit/push/PR/merge is authorized in this author session.",
    "PR773 must merge with both exact-head Windows CI jobs before combined rebase, pin regeneration and integrated Windows QA.",
    "Both source lanes require protected integration, merged-file verification and guarded HP source refresh.",
    "The combined installed guard must implement held owner/source/ACL/journal ports and the live loaded-process handshake; current action fails closed.",
    "Current HP native machine-local enrollment/readback is not installed or authorized by this source candidate.",
    "Each register_disabled/enable/start/stop requires its own exact operation/plan native console approval. No actual task mutation is allowed here.",
    "A reviewed distinct dispatch must have a verified atomic claim and actual retained process start/ack. This handoff is not successor acceptance.",
    "Original Zenbook M3 candidate remains unavailable; preserve its task and claim, no recreation.",
]


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encoded(value):
    return (json.dumps(value,sort_keys=True,indent=2)+"\n").encode("utf8")


def git(repo,*args):
    result = subprocess.run(["git","--no-replace-objects","-C",str(repo),*args],capture_output=True,timeout=40,check=True)
    if result.stderr:
        raise ValueError("Git readback stderr requires reconciliation")
    return result.stdout


def files(repo):
    names = git(repo,"ls-files","--cached","--others","--exclude-standard","-z").split(b"\0")
    result = {}
    for raw in names:
        if not raw: continue
        name = raw.decode("utf8")
        path = repo/name
        if not path.is_file() or path.is_symlink() or path.stat().st_nlink != 1:
            raise ValueError("Source missing or redirected: "+name)
        result[name] = sha(path.read_bytes())
    return result


def immutable(root,raw,suffix):
    path = root/(sha(raw)+suffix)
    if path.exists():
        if path.is_symlink() or path.read_bytes() != raw:
            raise ValueError("Immutable artifact collision")
    else:
        with path.open("xb") as stream:
            stream.write(raw);stream.flush();os.fsync(stream.fileno())
    return {"file":str(path),"sha256":sha(raw),"size":len(raw)}


def patch(repo):
    raw = git(repo,"diff","--no-ext-diff","--no-textconv","--binary","HEAD")
    for item in git(repo,"ls-files","--others","--exclude-standard","-z").split(b"\0"):
        if not item: continue
        name = item.decode("utf8")
        text = (repo/name).read_bytes().decode("utf8")
        if not text.endswith("\n"): raise ValueError("New source requires final newline")
        diff = difflib.unified_diff([],text.splitlines(keepends=True),fromfile="/dev/null",tofile="b/"+name)
        raw += ("diff --git a/"+name+" b/"+name+"\nnew file mode 100644\n"+"".join(diff)).encode("utf8")
    return raw


def run(root,command,repo,env,timeout=600):
    try:
        result = subprocess.run(command,cwd=repo,env=env,capture_output=True,timeout=timeout)
        code,stdout,stderr = result.returncode,result.stdout,result.stderr
    except subprocess.TimeoutExpired as exc:
        code,stdout,stderr = None,exc.stdout or b"",exc.stderr or b""
    row = {"command":command,"exit_code":code,"stdout":immutable(root,stdout,".stdout"),"stderr":immutable(root,stderr,".stderr")}
    print(json.dumps({"command":command[1:5],"exit_code":code,"stdout":row["stdout"]["file"]}),flush=True)
    return row


def source_review(repo):
    sys.path.insert(0,str(repo))
    from selenium_pipeline.development_repair_pr_gate_v2 import verify_pr
    changed = git(repo,"diff","--name-only","HEAD").decode("utf8").splitlines()
    changed += [x.decode("utf8") for x in git(repo,"ls-files","--others","--exclude-standard","-z").split(b"\0") if x]
    previous = json.loads(git(repo,"show","HEAD:selenium_pipeline/recovery_registry_v1.json"))
    current = json.loads((repo/"selenium_pipeline/recovery_registry_v1.json").read_bytes())
    return verify_pr(event={"pull_request":{"created_at":"2026-12-12T00:00:00Z","title":"Repair HP portable Scheduler activation","labels":[]}},
        changed=changed,previous_registry=previous,current_registry=current,
        read_review=lambda name:json.loads((repo/name).read_bytes()),repo=repo)


def check_handoff(path, expected_sha, repo):
    raw = path.read_bytes()
    if path.is_symlink() or sha(raw) != expected_sha: raise ValueError("Handoff identity changed")
    data = json.loads(raw)
    if data["task"] != TASK or data["base"] != BASE or data["successor_started"] is not False:
        raise ValueError("Handoff task/authority drift")
    for artifact in [data["source"],data["candidate_patch"],data["review"],*[
            item for row in data["checks"] for item in (row["stdout"],row["stderr"])]]:
        p = Path(artifact["file"])
        if p.parent != path.parent or p.is_symlink() or p.stat().st_nlink != 1 or p.stat().st_size != artifact["size"] or sha(p.read_bytes()) != artifact["sha256"]:
            raise ValueError("Original handoff artifact unavailable or changed")
    if json.loads(Path(data["source"]["file"]).read_bytes()) != files(repo):
        raise ValueError("Candidate source changed: preserve, rebase and rerun QA")
    return {"status":"HELD_REVIEWED_DISPATCH_AND_INTEGRATION_PREREQUISITES", "artifacts_verified":True,
            "qa_command":data["next_stage"]["command"],"holds":data["holds"],
            "reviewer_accepted":False,"successor_started":False,"activation_authorized":False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",type=Path,default=Path.cwd())
    parser.add_argument("--output-root",type=Path)
    parser.add_argument("--fixture-root",type=Path)
    parser.add_argument("--check-handoff",type=Path)
    parser.add_argument("--handoff-sha256")
    args = parser.parse_args()
    repo = args.repo.resolve(strict=True)
    if args.check_handoff:
        print(json.dumps(check_handoff(args.check_handoff,args.handoff_sha256,repo),sort_keys=True))
        return 2  # An intentional actionable hold, never a completed handover.
    if os.name != "nt" or sys.version_info[:2] != (3,12): raise ValueError("Windows Python 3.12 required")
    root,scratch = args.output_root.resolve(strict=True),args.fixture_root.resolve(strict=True)
    if any(p == repo or repo in p.parents or p.is_symlink() for p in (root,scratch)):
        raise ValueError("Evidence and fixtures must be outside the checkout")
    if subprocess.run(["git","-C",str(scratch),"rev-parse","--show-toplevel"],capture_output=True).returncode == 0:
        raise ValueError("Fixtures must be outside every Git checkout")
    work = scratch/("ps-"+uuid.uuid4().hex[:12]);work.mkdir()
    temp = work/"temp";temp.mkdir()
    env = dict(os.environ,TMP=str(temp),TEMP=str(temp),PYTHONDONTWRITEBYTECODE="1")
    base = git(repo,"rev-parse","HEAD").decode().strip()
    if base != BASE: raise ValueError("Independent lane base changed; review composition/rebase before QA")
    before = files(repo)
    source = immutable(root,encoded(before),".source-manifest.json")
    candidate = immutable(root,patch(repo),".candidate.patch")
    review = immutable(root,encoded(source_review(repo)),".review-gate.json")
    commands = [
        [sys.executable,"-B","-m","selenium_pipeline.development_universal_integration_contract_v1","--check","--repo",str(repo)],
        [sys.executable,"-B","scripts/Refresh-MicroGenRegistryIntegrityPins.py","--repo",str(repo),"--check"],
        [sys.executable,"-B","-m","unittest","-v","tests.test_universal_development_contract_v1"],
        [sys.executable,"-B","-m","pytest","-q","-s","-r","s","--tb=short","-p","no:cacheprovider","--basetemp",str(work/"pytest"),*TESTS],
    ]
    checks = [run(root,command,repo,env) for command in commands]
    # Independently reconstruct this complete patch in a separate index; do
    # not touch the checkout/index, create a commit/ref or replay a push.
    index = work/"candidate.index"
    objects = work/"objects";objects.mkdir()
    original_objects = Path(git(repo,"rev-parse","--git-path","objects").decode().strip())
    if not original_objects.is_absolute(): original_objects = (repo/original_objects).resolve(strict=True)
    # A worktree shares a read-only predecessor object store. Write new patch
    # blobs/trees only in this run's isolated scratch store, read originals as
    # alternates. No sandbox escalation or original Git database write.
    index_env = dict(env,GIT_INDEX_FILE=str(index),GIT_OBJECT_DIRECTORY=objects.as_posix(),
                     GIT_ALTERNATE_OBJECT_DIRECTORIES=original_objects.as_posix())
    reconstruction = []
    reconstruction.append(run(root,["git","read-tree",BASE],repo,index_env))
    reconstruction.append(run(root,["git","apply","--cached","--binary",candidate["file"]],repo,index_env))
    reconstruction.append(run(root,["git","write-tree"],repo,index_env))
    checks.extend(reconstruction)
    tree = Path(reconstruction[-1]["stdout"]["file"]).read_text().strip() if all(c["exit_code"] == 0 for c in reconstruction) else None
    tree_verified = False
    if tree:
        listing = run(root,["git","ls-tree","-r","-z",tree],repo,index_env)
        checks.append(listing)
        if listing["exit_code"] == 0:
            actual = {}
            for row in Path(listing["stdout"]["file"]).read_bytes().split(b"\0"):
                if not row: continue
                meta,name = row.split(b"\t",1)
                mode,kind,oid = meta.split()
                if mode not in (b"100644",b"100755") or kind != b"blob": raise ValueError("Candidate tree contains non-source object")
                actual[name.decode("utf8")] = oid.decode("ascii")
            expected = {}
            for name in before:
                body = (repo/name).read_bytes()
                expected[name] = hashlib.sha1(b"blob "+str(len(body)).encode("ascii")+b"\0"+body).hexdigest()
            tree_verified = actual == expected
    unchanged = files(repo) == before
    passed = unchanged and tree_verified and all(c["exit_code"] == 0 for c in checks)
    data = {"schema":1,"task":TASK,"pc":"HP","base":base,"generated_utc":datetime.now(timezone.utc).isoformat(),
        "source":source,"candidate_patch":candidate,"candidate_tree":tree,"candidate_commit":None,"candidate_ref":None,
        "review":review,"checks":checks,"source_unchanged_during_qa":unchanged,
        "candidate_tree_matches_all_exact_source_bytes":tree_verified,
        "status":"AUTHOR_QA_PASSED_WITH_EXPLICIT_HOLDS" if passed else "HELD_AUTHOR_QA_FAILURE",
        "independent_qa_accepted":False,"protected_merge":False,"owner_refreshed":False,"successor_started":False,
        "scheduler_mutated":False,"enrollment_performed":False,"academic_progress":False,"holds":HOLDS,
        "next_stage":{"task":"hp-portable-scheduler-independent-review-20261212a","role":"independent HP reviewer, no extra author",
            "command":[sys.executable,"-B",str(repo/"scripts/Verify-PortableSchedulerCandidate.py"),"--repo",str(repo),
                       "--output-root",str(root),"--fixture-root",str(scratch)],
            "reviewed_dispatch_prerequisites":["Independently authorize reviewer custody and exact candidate manifest/patch.",
                "Reconcile existing claim and original acceptance; no repeated/uncertain sends.",
                "Use a distinct reviewed task/atomic claim for any actual successor.",
                "Capture actual process start and retained terminal evidence, not a handoff receipt."]}}
    saved = immutable(root,encoded(data),".session-handoff.json")
    print(json.dumps({"handoff":saved,"status":data["status"],"candidate_tree":tree}),flush=True)
    return 0 if passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
