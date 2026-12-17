"""Local-first conditional Codex policy. No model calls or Scheduler writes.

The guarded native owner binds the reviewed observation, action and independent
verification ports. A registry label or a decision is not authorization.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
from contextlib import contextmanager

from .recovery_registry import lookup_mechanism

POLICY = {
    "check_interval_seconds": 900,
    "provider_free_checks": True,
    "registered_local_repair_first": True,
    "never_nudge_active_worker": True,
    "no_unconditional_codex_polling": True,
    "only_reviewed_distinct_creative_task": True,
    "require_actual_budget_and_owner_authority": True,
    "durable_intent_before_effect_no_replay": True,
    "headless_single_instance": True,
    "preserve_existing_provider_limits_and_content_stop": True,
}
KIND = "conditional_codex_supervision"
SIGNATURE = "AUTHORIZED_ENGINEERING_STALL_WITHOUT_AUTOMATIC_LOCAL_FIRST_RECOVERY"
MECHANISM = "FIFTEEN_MINUTE_LOCAL_FIRST_CONDITIONAL_CODEX"
LOCAL = frozenset({
    "RECONCILE_TERMINAL", "RUN_INDEPENDENT_WINDOWS_TESTS", "REVIEW_SOURCE",
    "VERIFY_EXACT_CI", "PROTECTED_INTEGRATION", "GUARDED_REFRESH",
    "SELECT_DISTINCT_TASK", "RECONCILE_UNCERTAIN_OPERATION", "RECONCILE_STALE_WORKER",
})


class LocalStageRunning(RuntimeError):
    """Native port retained a live local child; no completion is implied."""
    def __init__(self, proof):
        need(type(proof) is dict and proof.get("status") == "RUNNING"
             and type(proof.get("actual_start")) is dict
             and type(proof["actual_start"].get("pid")) is int
             and proof["actual_start"]["pid"] > 0
             and proof["actual_start"].get("creation_100ns", 0) > 0
             and proof.get("provider_calls") == 0, "NATIVE_LOCAL_RUNNING_EVIDENCE_REQUIRED")
        super().__init__("ORIGINAL_LOCAL_STAGE_RUNNING_NO_NUDGE")
        self.proof = proof

def need(ok, reason):
    if not ok:
        raise ValueError(reason)

def matches(value, pattern):
    return type(value) is str and re.fullmatch(pattern, value) is not None

def packed(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
            + "\n").encode("utf8")

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

def decision(action, reason, **extra):
    return {"action": action, "reason": reason, "provider_poll": False,
            "academic_acceptance": False, "student_publication_authorized": False, **extra}

def decide(s, *, lookup=lookup_mechanism):
    need(type(s) is dict, "VERIFIED_SNAPSHOT_REQUIRED")
    need(lookup(KIND, SIGNATURE) == MECHANISM, "CONDITIONAL_POLICY_NOT_REGISTERED")
    main = s.get("main_sha")
    if (not matches(main, "[a-f0-9]{40}") or s.get("local_sha") != main
            or not matches(s.get("evidence_sha256"), "[a-f0-9]{64}")
            or not all(s.get(k) is True for k in ("source_attested", "owner_attested",
                  "owner_acl_attested", "engineering_authorized"))
            or s.get("unsafe_or_unauthorized") is not False):
        return decision("HOLD", "SOURCE_OWNER_OR_AUTHORIZATION_HOLD")
    worker = s.get("worker_state")
    if worker not in ("ACTIVE", "TERMINAL", "ABSENT", "UNKNOWN"):
        return decision("HOLD", "WORKER_STATE_UNVERIFIED")
    if s.get("uncertain_effect") is not False or worker == "UNKNOWN":
        return decision("LOCAL", "RECONCILE_UNCERTAIN_OPERATION", stage="RECONCILE_UNCERTAIN_OPERATION")
    if worker == "ACTIVE":
        if s.get("worker_stale") is True:
            return decision("LOCAL", "RECONCILE_STALE_WORKER", stage="RECONCILE_STALE_WORKER")
        return decision("WAIT", "VERIFIED_WORKER_ACTIVE_NO_CODEX")
    if worker == "TERMINAL" and s.get("terminal_reconciled") is not True:
        return decision("LOCAL", "RECONCILE_TERMINAL", stage="RECONCILE_TERMINAL")
    stage = s.get("local_stage")
    if stage is not None:
        if type(stage) is not str or stage not in LOCAL:
            return decision("HOLD", "UNREVIEWED_LOCAL_STAGE")
        return decision("LOCAL", stage, stage=stage)
    repair = s.get("registered_repair")
    if repair is not None:
        if type(repair) is not dict or repair.get("status") not in ("READY", "EXHAUSTED", "VERIFIED", "UNAVAILABLE"):
            return decision("HOLD", "UNVERIFIED_REPAIR_STATUS")
        try:
            method = lookup(repair.get("kind"), repair.get("signature"))
        except (ValueError, TypeError):
            return decision("HOLD", "REGISTERED_REPAIR_INVALID")
        if not method or method != repair.get("mechanism"):
            return decision("HOLD", "REGISTERED_REPAIR_NOT_MATCHED")
        if repair["status"] == "READY":
            return decision("REPAIR", "REUSE_REGISTERED_REPAIR_FIRST",
                            repair={k:repair[k] for k in ("kind", "signature", "mechanism")})
        if repair["status"] != "EXHAUSTED":
            return decision("WAIT", "REPAIR_VERIFIED_OR_AWAITING_EVIDENCE")
        if not matches(repair.get("failure_receipt_sha256"), "[a-f0-9]{64}"):
            return decision("HOLD", "KNOWN_REPAIR_EXHAUSTION_NOT_PROVEN")
    task = s.get("creative_task")
    if task is None:
        return decision("WAIT", "NO_REVIEWED_CREATIVE_TASK_NO_CODEX")
    if (type(task) is not dict or not matches(task.get("task_id"), "[A-Za-z][A-Za-z0-9_-]{1,59}")
            or task.get("source_main_sha") != main
            or not all(matches(task.get(k), "[a-f0-9]{64}") for k in
                       ("review_sha256", "prompt_sha256", "objective_sha256"))
            or task.get("purpose") not in ("NOVEL_BLOCKER", "NEXT_SOURCE_TASK")
            or task.get("authorized") is not True or task.get("dependencies_verified") is not True
            or not all(s.get(k) is True for k in
                       ("task_unclaimed", "distinct_task_verified", "local_options_exhausted"))):
        return decision("HOLD", "CREATIVE_TASK_NOT_DISTINCT_REVIEWED_OR_READY")
    if repair is not None and task["purpose"] != "NOVEL_BLOCKER":
        return decision("HOLD", "EXHAUSTED_REPAIR_REQUIRES_DISTINCT_ROOT_CAUSE")
    if task["purpose"] == "NOVEL_BLOCKER" and not matches(task.get("blocker_evidence_sha256"), "[a-f0-9]{64}"):
        return decision("HOLD", "ORIGINAL_BLOCKER_EVIDENCE_REQUIRED")
    if s.get("actual_budget_available") is not True:
        return decision("HOLD", "CODEX_BUDGET_UNKNOWN_OR_EXHAUSTED")
    return decision("CODEX", "DISTINCT_REVIEWED_CREATIVE_WORK_REQUIRED",
                    task={k:task[k] for k in ("task_id", "source_main_sha", "review_sha256",
                          "prompt_sha256", "objective_sha256", "purpose")})

def physical(path, directory=False):
    i = path.lstat()
    need(not path.is_symlink() and not (getattr(i,"st_file_attributes",0)&0x400)
         and (stat.S_ISDIR(i.st_mode) if directory else
              stat.S_ISREG(i.st_mode) and i.st_nlink == 1), "REDIRECTED_SUPERVISOR_PATH")

def write_once(path, value):
    raw = packed(value)
    need(len(raw) <= 65536, "OVERSIZE_SUPERVISOR_RECEIPT")
    with path.open("xb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    physical(path)
    need(path.read_bytes() == raw, "SUPERVISOR_RECEIPT_DRIFT")
    return digest(raw)

def read(path):
    physical(path)
    need(0 < path.stat().st_size <= 65536, "INVALID_SUPERVISOR_RECEIPT")
    raw = path.read_bytes()
    value = json.loads(raw)
    need(type(value) is dict and packed(value)==raw, "SUPERVISOR_RECEIPT_CHANGED")
    return value, digest(raw)

@contextmanager
def lock(root):
    import msvcrt
    path=root/"supervisor.lock"
    if path.exists():
        physical(path)
    with path.open("a+b") as f:
        physical(path)
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        except OSError as exc:
            raise ValueError("SUPERVISOR_ALREADY_RUNNING") from exc
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)

def validated_proof(d, sha, proof):
    need(type(proof) is dict and proof.get("verified") is True
         and proof.get("intent_sha256")==sha
         and matches(proof.get("receipt_sha256"),"[a-f0-9]{64}")
         and type(proof.get("codex_invocations")) is int
         and proof.get("effect_status") in ("SUCCEEDED","DEFINITE_FAILURE"),
         "INDEPENDENT_EFFECT_EVIDENCE_REQUIRED")
    action=d["action"]
    count=proof["codex_invocations"]
    if action=="CODEX":
        need(proof.get("task_id")==d["task"]["task_id"],"ORIGINAL_CODEX_TASK_MISMATCH")
        if proof["effect_status"]=="SUCCEEDED":
            need(count==1 and proof.get("claim_verified") is True
                 and proof.get("actual_worker_start_verified") is True,
                 "ORIGINAL_CODEX_CLAIM_AND_START_REQUIRED")
        else:
            # Failure cannot mean "probably not started". Original native
            # terminal evidence or definite rejected pre-launch is required.
            need(count in (0,1) and proof.get("definite_failure_verified") is True,
                 "ORIGINAL_CODEX_FAILURE_NOT_DEFINITE")
    else:
        need(count==0,"LOCAL_REPAIR_MUST_NOT_INVOKE_CODEX")
        if proof["effect_status"]=="DEFINITE_FAILURE":
            need(proof.get("definite_failure_verified") is True,"LOCAL_FAILURE_NOT_DEFINITE")
    return {"verified":True,"intent_sha256":sha,
            "receipt_sha256":proof["receipt_sha256"],"effect_status":proof["effect_status"],
            "codex_invocations":count}

def tick(*, repo, state_dir, observe, current_main, local_step, repair_step, codex_step,
         verify, reconcile_pending=None):
    """One guarded tick, one effect at most; ports are fixed in reviewed native code.

    Actual claim, budget and start evidence must be verified by the installed
    owner adapter. The receipt returned by a port alone is not evidence.
    reconcile_pending is an independently reviewed read-only original-effect
    reader. It must not repeat an uncertain effect. The observer supplies a
    stable effect_id_sha256 tied to original task/blocker/stage evidence, not
    the changing heartbeat, clock, or poll count.
    """
    from .development_universal_integration_contract_v1 import load_contract
    load_contract(Path(repo))
    need(os.name=="nt", "NATIVE_WINDOWS_REQUIRED")
    root=Path(state_dir)
    need(root.is_absolute() and root.is_dir(), "OWNER_STATE_REQUIRED")
    for path in (root,*root.parents):
        physical(path,True)
    need(not root.resolve().is_relative_to(Path(repo).resolve()),"STATE_INSIDE_SOURCE")
    with lock(root):
        s=observe()
        d=decide(s)
        if d["action"]=="HOLD":
            return d
        intents=list(root.glob("*.intent.json"))
        need(len(intents)<=4096,"JOURNAL_CAPACITY_HELD")
        prior=[]
        for path in intents:
            item,sha=read(path)
            need(path.name==sha+".intent.json","INTENT_IDENTITY_CHANGED")
            outcome=root/(sha+".result.json")
            if not outcome.exists():
                # Reconciliation is read-only. It is allowed before another
                # effect, but never across another owner's/source's boundary.
                if (reconcile_pending is None or item.get("owner_pc")!=s.get("owner_pc")
                        or item.get("main_sha")!=s.get("main_sha")
                        or current_main()!=s["main_sha"]):
                    return decision("HOLD","ORIGINAL_EFFECT_UNCERTAIN_NO_REPLAY",intent_sha256=sha)
                try:
                    original=item["decision"]
                    receipt=reconcile_pending(item,sha)
                    proof=verify(original,sha,receipt)
                    final=validated_proof(original,sha,proof)
                    write_once(outcome,final)
                    return decision("VERIFIED_RECONCILIATION","ORIGINAL_EFFECT_READBACK_VERIFIED_NO_REPLAY",
                                    intent_sha256=sha,receipt_sha256=final["receipt_sha256"],
                                    effect_status=final["effect_status"],codex_invocations=0)
                except LocalStageRunning as pending:
                    need(original["action"] == "LOCAL", "ONLY_LOCAL_STAGE_MAY_RUN_ASYNCHRONOUSLY")
                    return decision("WAIT", str(pending), intent_sha256=sha, actual_start=pending.proof["actual_start"])
                except (ValueError,OSError,RuntimeError,TypeError,KeyError):
                    return decision("HOLD","ORIGINAL_EFFECT_UNCERTAIN_NO_REPLAY",intent_sha256=sha)
            old,_=read(outcome)
            need(old.get("intent_sha256")==sha and old.get("verified") is True
                 and old.get("effect_status") in ("SUCCEEDED","DEFINITE_FAILURE")
                 and matches(old.get("receipt_sha256"),"[a-f0-9]{64}"),
                 "ORIGINAL_RESULT_NOT_VERIFIED")
            prior.append(item)
        action=d["action"]
        if action not in ("LOCAL","REPAIR","CODEX"):
            return d
        if current_main()!=s["main_sha"]:
            return decision("HOLD","CURRENT_MAIN_CHANGED_BEFORE_EFFECT")
        need(type(s.get("owner_pc")) is str and s["owner_pc"],"NATIVE_OWNER_PC_REQUIRED")
        effect=s.get("effect_id_sha256")
        if not matches(effect,"[a-f0-9]{64}"):
            return decision("HOLD","STABLE_ORIGINAL_EFFECT_ID_REQUIRED")
        identity={"schema":1,"main_sha":s["main_sha"],"owner_pc":s["owner_pc"],
                  "decision":d,"evidence_sha256":s["evidence_sha256"],
                  "effect_id_sha256":effect}
        if action=="CODEX" and any(x.get("decision",{}).get("task",{}).get("task_id")
                                  ==d["task"]["task_id"] for x in prior):
            return decision("HOLD","ORIGINAL_CODEX_TASK_ALREADY_CLAIMED_NO_REPLAY")
        if any(x.get("effect_id_sha256")==effect and x.get("main_sha")==s["main_sha"]
               and x.get("owner_pc")==s["owner_pc"] for x in prior):
            return decision("WAIT","EXACT_EFFECT_ALREADY_VERIFIED_NO_REPLAY")
        key=digest(packed(identity))
        intent=root/(key+".intent.json")
        if intent.exists():
            return decision("WAIT","EXACT_EFFECT_ALREADY_VERIFIED_NO_REPLAY")
        sha=write_once(intent,identity)
        try:
            receipt={"LOCAL":local_step,"REPAIR":repair_step,"CODEX":codex_step}[action](d,sha)
            proof=verify(d,sha,receipt)
            final=validated_proof(d,sha,proof)
            write_once(root/(key+".result.json"),final)
        except LocalStageRunning as pending:
            need(action == "LOCAL", "ONLY_LOCAL_STAGE_MAY_RUN_ASYNCHRONOUSLY")
            return decision("WAIT", str(pending), intent_sha256=sha, actual_start=pending.proof["actual_start"])
        except (ValueError,OSError,RuntimeError,TypeError,KeyError):
            return decision("HOLD","ORIGINAL_EFFECT_RECONCILIATION_REQUIRED_NO_REPLAY",intent_sha256=sha)
        return decision("VERIFIED" if final["effect_status"]=="SUCCEEDED" else "DEFINITE_FAILURE",
                        d["reason"],intent_sha256=sha,receipt_sha256=final["receipt_sha256"],
                        effect_status=final["effect_status"],codex_invocations=final["codex_invocations"])
