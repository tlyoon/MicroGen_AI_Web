"""Source-bound Zeno/stagnation and recurring-blocker governor for MicroGen.

A heartbeat, commit, passed test, PR, or controller run is NEVER an academic
progress event. This code never calls a model, writes source, merges GitHub,
changes Windows Task Scheduler, or authorizes student publication.
Only a registered allowlisted existing recovery may be invoked, with an
independent result receipt. Unknown/repeated failures stage immutable
root-cause *engineering* work items rather than recycling identical sends.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

from .recovery_registry import lookup_mechanism
from .development_zeno_live_code_v1 import read_live_dispatch, DispatchEvidenceHold

KIND="global_checkpoint_handoff"
SIGNATURE="REPEATED_CODE_DEVELOPMENT_BLOCKER_WITHOUT_VERIFIED_PROGRESS"
MECHANISM="EVIDENCE_GATED_RECOVERY_REUSE_THEN_DISTINCT_ROOT_CAUSE_ESCALATION"
HEX40=re.compile(r"[a-f0-9]{40}\Z")
HEX64=re.compile(r"[a-f0-9]{64}\Z")
MAX_STREAK=10000
STATE_NAME="development_zeno_progress_governor_v1.json"
PROGRESS_KEYS=("g2_two_pass_agreements","independent_academic_gates_accepted")
# Exact approved producer statuses, not generic substring interpretation.
LIVE_BLOCKERS=(
    "SOURCE_PROMOTION_HELD","GITHUB_WINDOWS_CI_FAILED_HELD",
    "CERTIFIED_MAIN_SOURCE_CUTOVER_HELD",
    "ACADEMIC_FRONTIER_EVIDENCE_HELD",
    "NEW_SOURCE_JOB_ADMISSION_HELD",
    "SOURCE_G2G3_REQUIREMENT_TEST_JOBS_EXHAUSTED",
    "AUTONOMOUS_CODE_CYCLE_HELD",
)
# Existing safe recovery integration points, registered and verified elsewhere.
ALLOWED_RECOVERY_ACTIONS={
    "SOURCE_G2G3_REQUIREMENT_TEST_JOBS_EXHAUSTED":
        ("academic_evidence_frontier_recovery",
         "G2G3_TECHNICAL_QUEUE_EXHAUSTED_WITH_OPEN_INDEPENDENT_ACCEPTANCE_GATES"),
    "GITHUB_WINDOWS_CI_FAILED_HELD":
        ("autonomous_verified_candidate_promotion",
         "EXACT_HEAD_WINDOWS_CI_FAILURE_SOURCE_CODE_REQUIRES_REPAIR"),
}
ZERO="0"*64

class RecoveryAuditHold(ValueError):
    pass

def need(ok,reason):
    if not ok:raise RecoveryAuditHold(reason)

def _canonical(row):
    return (json.dumps(row,sort_keys=True,ensure_ascii=False,
                       separators=(",",":"))+"\n").encode("utf8")

def _hash(blob):
    return hashlib.sha256(blob).hexdigest()

def _safe_state_dir(root):
    root=Path(root).absolute()
    need(root.is_dir() and not root.is_symlink(),"ORIGINAL_CONTROL_STATE_DIR_UNAVAILABLE")
    return root

def _read_state(path):
    if not path.exists() and not path.is_symlink():
        return {"schema_version":1,"seq":0,"last_event_hash":ZERO,
                "last_signature":None,"last_strategy":None,
                "repeat_count":0,"nonprogress_cycles":0,
                "engineering_nonprogress_cycles":0,
                "metric_campaign":None,"academic_high_water":{},
                "strategies_attempted":{},"closed_objective_count":0}
    need(path.is_file() and not path.is_symlink()
         and 0<path.stat().st_size<100000,"CORRUPT_GOVERNOR_STATE")
    state=json.loads(path.read_text("utf8"))
    need(type(state) is dict and state.get("schema_version")==1
         and type(state.get("seq")) is int and 0<=state["seq"]<1000000
         and type(state.get("last_event_hash")) is str
         and HEX64.fullmatch(state["last_event_hash"])
         and type(state.get("repeat_count")) is int
         and 0<=state["repeat_count"]<=MAX_STREAK
         and type(state.get("nonprogress_cycles")) is int
         and 0<=state["nonprogress_cycles"]<=MAX_STREAK
         and type(state.get("engineering_nonprogress_cycles",0)) is int
         and 0<=state.get("engineering_nonprogress_cycles",0)<=MAX_STREAK
         and type(state.get("academic_high_water")) is dict
         and type(state.get("strategies_attempted")) is dict,
         "CORRUPT_GOVERNOR_STATE")
    return state

def _atomic_json(path,data):
    need(not path.is_symlink(),"REDIRECTED_RECOVERY_STATE")
    raw=_canonical(data)
    temp=path.with_name(path.name+".tmp."+uuid.uuid4().hex)
    try:
        with temp.open("xb") as f:
            f.write(raw);f.flush();os.fsync(f.fileno())
        os.replace(temp,path)
    finally:
        if temp.exists():temp.unlink()
    need(path.read_bytes()==raw,"RECOVERY_CHECKPOINT_WRITE_NOT_VERIFIED")

def _verify_last_event(root,state):
    if state["seq"]==0:
        need(state["last_event_hash"]==ZERO,
             "UNINITIALIZED_RECOVERY_CHAIN_HASH_INVALID")
        return
    folder=root/"development_zeno_events_v1"
    need(folder.is_dir() and not folder.is_symlink(),
         "RECOVERY_EVENT_CHAIN_DIRECTORY_MISSING")
    hits=list(folder.glob(f"{state['seq']:08d}_*.json"))
    need(len(hits)==1 and hits[0].is_file()
         and not hits[0].is_symlink(),
         "RECOVERY_LAST_EVENT_MISSING_OR_AMBIGUOUS")
    raw=hits[0].read_bytes()
    need(_hash(raw)==state["last_event_hash"]
         and hits[0].stem.endswith(state["last_event_hash"]),
         "RECOVERY_LAST_EVENT_HASH_MISMATCH")

def _append_event(root,state,event):
    """Write-once SHA-addressed event, with predecessor hash for audit."""
    folder=root/"development_zeno_events_v1"
    folder.mkdir(exist_ok=True)
    need(folder.is_dir() and not folder.is_symlink(),
         "RECOVERY_EVENT_STORAGE_REDIRECTED")
    data={"schema_version":1,"sequence":state["seq"]+1,
          "previous_sha256":state["last_event_hash"],"event":event}
    raw=_canonical(data)
    sha=_hash(raw)
    path=folder/(f"{state['seq']+1:08d}_{sha}.json")
    siblings=list(folder.glob(f"{state['seq']+1:08d}_*.json"))
    need(not siblings or siblings==[path],
         "INTERRUPTED_RECOVERY_EVENT_REQUIRES_RECONCILIATION")
    if path.exists():
        need(not path.is_symlink() and path.read_bytes()==raw,
             "ALTERED_REPLAYED_RECOVERY_EVENT")
    else:
        with path.open("xb") as f:
            f.write(raw);f.flush();os.fsync(f.fileno())
    need(_hash(path.read_bytes())==sha,"RECOVERY_EVENT_HASH_MISMATCH")
    state["seq"]+=1
    state["last_event_hash"]=sha

def _blocker(summary):
    if summary.get("verified_dispatch_hold") is not None:
        return "YOGA6_CERTIFIED_SOURCE_AWAITING_AUTHORIZED_DISPATCH"
    specified=summary.get("registered_blocker")
    if specified is not None:
        need(type(specified) is dict and
             all(type(specified.get(k)) is str
                 and re.fullmatch(r"[A-Z0-9_]{6,110}" if k=="signature"
                 else r"[a-z0-9_]{6,90}",specified[k])
                 for k in ("kind","signature"))
             and type(specified.get("trace_sha256")) is str
             and HEX64.fullmatch(specified["trace_sha256"]),
             "UNTRUSTED_SOURCE_BLOCKER_SIGNATURE")
        return specified["kind"]+":"+specified["signature"]
    if summary.get("status")=="CURRENT_PROTECTED_MAIN_DISPATCH_UNOBSERVED":
        return "CURRENT_MAIN_CODE_CHECKPOINT_NOT_YET_VERIFIED"
    if summary.get("live_engineering_reason")=="MODEL_FAILED":
        return "CURRENT_REVIEWED_CODEX_MODEL_FAILED"
    if summary.get("status")=="AUTONOMOUS_CODE_CYCLE_HELD":
        return "AUTONOMOUS_CODE_CYCLE_HELD"
    for row in summary.get("jobs",[]):
        if type(row) is dict and row.get("status") in LIVE_BLOCKERS:
            return row["status"]
    for key in ("source_sync","new_job","academic_frontier"):
        row=summary.get(key)
        if type(row) is dict and row.get("status") in LIVE_BLOCKERS:
            return row["status"]
    return "NO_VERIFIED_OBJECTIVE_PROGRESS"

def _verified_academic(summary):
    """Only original independently validated acceptance-frontier proof counts."""
    row=summary.get("academic_frontier")
    if type(row) is not dict:
        return None
    receipt=row.get("academic_receipt_sha256")
    metrics=row.get("g2_acceptance_high_water")
    original=row.get("original_campaign_identity")
    need(type(receipt) is str and HEX64.fullmatch(receipt)
         and type(metrics) is dict and original is not None,
         "ACADEMIC_PROGRESS_WITHOUT_INDEPENDENT_RECEIPT")
    # A source-only partial G2 hold may legitimately have no G2 count.
    # Carry the existing certified high water; do not infer an acceptance.
    need(all(k in metrics for k in PROGRESS_KEYS),
         "ACCEPTANCE_PROGRESS_KEYS_MISSING")
    return original,{k:metrics[k] for k in PROGRESS_KEYS}

def _progress(state,acceptance):
    if acceptance is None:return False
    campaign,metrics=acceptance
    for name,value in tuple(metrics.items()):
        if value is None:
            need(name=="g2_two_pass_agreements",
                 "UNEXPLAINED_MISSING_ACADEMIC_ACCEPTANCE")
            metrics[name]=state["academic_high_water"].get(name,0)
    need(all(type(value) is int and value>=0 for value in metrics.values()),
         "INVALID_ACADEMIC_METRIC")
    old_campaign=state["metric_campaign"]
    need(old_campaign is None or old_campaign==campaign,
         "ACCEPTANCE_CAMPAIGN_CHANGED_REQUIRES_VERIFICATION")
    prior=state["academic_high_water"]
    for name,value in metrics.items():
        need(value >= prior.get(name,0),
             "ACADEMIC_ACCEPTANCE_REGRESSION_MUST_INVESTIGATE")
    moved=any(metrics[k]>prior.get(k,0) for k in PROGRESS_KEYS)
    state["academic_high_water"]=metrics
    state["metric_campaign"]=campaign
    return moved

def decide(summary,state,*,known_lookup=lookup_mechanism):
    """Strategy selection is a pure, bounded, dependency-aware decision."""
    live=summary.get("engineering_dispatch")
    if live is not None:
        code_status=live["status"]
        if code_status=="VERIFIED_TECHNICAL_SCOPE_EXHAUSTED":
            if "academic_continuation" in summary:
                return {"status":summary["academic_continuation"]["status"],
                        "blocker":summary["academic_continuation"]["reason"],
                        "academic_acceptance":False}
            return {"status":"REVIEWED_ENGINEERING_SCOPE_COMPLETE",
                    "blocker":"NO_INDEPENDENTLY_VERIFIED_UNTESTED_SOURCE_GAP",
                    "next":"NEW_REVIEWED_REQUIREMENT_OR_G2G3_ACCEPTANCE_EVIDENCE",
                    "academic_acceptance":False}
        if code_status=="INTEGRATED":
            return {"status":"CODE_INTEGRATED_ACADEMIC_ACCEPTANCE_STILL_PENDING",
                    "blocker":"NO_NEW_ACADEMIC_ACCEPTANCE_EVIDENCE",
                    "source_task":live.get("task_id"),"academic_acceptance":False}
        if code_status in ("DRY_RUN_ELIGIBLE","PROCESS_STARTED",
                           "POSTWORKER_PROMOTION_PENDING", "MODEL_EXITED",
                           "MODEL_INTENT", "CLAIM_INTENT",
                           "REMOTE_TASK_CLAIM_VERIFIED",
                           "DRY_RUN_SETTLEMENT_READY",
                           "DRY_RUN_POSTWORKER_RECONCILIATION_REQUIRED",
                           "WAIT_FRESH_APPROVED_TASK"):
            return {"status":"REVIEWED_CODE_TASK_IN_PROGRESS",
                    "blocker":"CODE_TASK_AWAITING_VERIFIED_NEXT_PHASE",
                    "source_task":live.get("task_id"),"academic_acceptance":False}
    reason=_blocker(summary)
    count=state["repeat_count"]
    if summary.get("status")=="CURRENT_PROTECTED_MAIN_DISPATCH_UNOBSERVED":
        if count>=4:
            return {"status":"ARCHITECTURAL_ROOT_CAUSE_ESCALATION",
                    "blocker":reason,
                    "next":"VERIFY_CURRENT_SOURCE_CODE_DISPATCH_CHECKPOINT_OR_REPAIR",
                    "no_identical_strategy_replay":True}
        return {"status":"WAIT_CURRENT_MAIN_DISPATCH_CHECKPOINT",
                "blocker":reason,"academic_acceptance":False}
    nonprogress=state["nonprogress_cycles"]
    if reason == "YOGA6_CERTIFIED_SOURCE_AWAITING_AUTHORIZED_DISPATCH":
        return {"status":"HELD", "blocker":reason,
                "dispatch_handoff":summary["verified_dispatch_hold"]}
    if count<=1:
        return {"status":"CONTINUE_ORIGINAL_VERIFIED_STAGE",
                "blocker":reason,"repeated":count}
    specified=summary.get("registered_blocker")
    if specified is not None:
        known=(specified["kind"],specified["signature"])
    else:
        known=ALLOWED_RECOVERY_ACTIONS.get(reason)
    method=known_lookup(*known) if known else None
    if summary.get("known_repair_exhausted") is True:
        method=None
    if known and method:
        if count==2 and not state["strategies_attempted"].get(reason):
            return {"status":"AUTO_REUSE_REGISTERED_REPAIR",
                    "blocker":reason,"registry_kind":known[0],
                    "registry_signature":known[1],"mechanism":method}
        if count<=3:
            return {"status":"VERIFY_PRIOR_REPAIR_INTEGRATION_AND_ACTIVATION",
                    "blocker":reason,"mechanism":method}
    if count>=4 or nonprogress>=6:
        return {"status":"ARCHITECTURAL_ROOT_CAUSE_ESCALATION",
                "blocker":reason,
                "next":"DISTINCT_SUBSYSTEM_INVESTIGATION_AND_FAULT_INJECTION",
                "no_identical_strategy_replay":True}
    return {"status":"STAGE_DISTINCT_ROOT_CAUSE_REPRODUCER",
            "blocker":reason,
            "next":"DESIGN_DIFFERENT_VERIFIABLE_RECOVERY",
            "no_identical_strategy_replay":True}

def _stage_work(root,main_sha,action,state):
    """Source-pinned engineering handoff, not an executable model request."""
    if action["status"] not in (
        "STAGE_DISTINCT_ROOT_CAUSE_REPRODUCER",
        "ARCHITECTURAL_ROOT_CAUSE_ESCALATION"):
        return None
    folder=root/"development_root_cause_work_v1"
    folder.mkdir(exist_ok=True)
    need(folder.is_dir() and not folder.is_symlink(),
         "ROOT_CAUSE_WORK_QUEUE_REDIRECTED")
    family={"blocker":action["blocker"],"source_main_sha":main_sha,
            "required_phase":action["status"],
            "prior_registry_reuse_attempted":
            bool(state["strategies_attempted"].get(action["blocker"]))}
    key=_hash(_canonical(family))
    work=folder/("next_rootcause_"+key+".json")
    payload={"schema_version":1,"status":"SOURCE_PINNED_REPAIR_REPRODUCTION_ONLY",
             **family,"required_evidence":[
               "historical_failure_replay","underlying_cause",
               "independent_windows_regression","adverse_fault_injection",
               "reviewed_reusable_registry_handler","protected_merge",
               "guarded_refresh","actual_next_task_start"],
             "new_model_sends":0,"paid_api_authorized":False,
             "student_publication_authorized":False}
    raw=_canonical(payload)
    if work.exists():
        need(not work.is_symlink() and work.read_bytes()==raw,
             "ROOT_CAUSE_WORK_ID_REUSED_WITH_CHANGED_EVIDENCE")
    else:
        with work.open("xb") as f:
            f.write(raw);f.flush();os.fsync(f.fileno())
    return str(work)

def observe(*,state_dir,summary,main_sha,known_lookup=lookup_mechanism,
            verified_known_dispatch=None,evidence_driven=False):
    """One real controller cycle, append-only evidence, safe recovery plan."""
    need(type(summary) is dict,"CONTROLLER_CYCLE_EVIDENCE_MISSING")
    need(type(main_sha) is str and HEX40.fullmatch(main_sha),
         "SOURCE_MAIN_SHA_NOT_ATTESTED")
    need(known_lookup(KIND,SIGNATURE)==MECHANISM,
         "ZENO_GOVERNOR_NOT_IN_EXECUTABLE_REGISTRY")
    root=_safe_state_dir(state_dir)
    path=root/STATE_NAME
    state=_read_state(path)
    _verify_last_event(root,state)
    engineering=summary.get("engineering_dispatch")
    engineering_moved=False
    if engineering is not None:
        need(type(engineering) is dict and
             type(engineering.get("status")) is str and
             engineering.get("main_sha")==main_sha and
             type(engineering.get("evidence_sha256")) is str and
             HEX64.fullmatch(engineering["evidence_sha256"]) and
             engineering.get("academic_progress") is False and
             engineering.get("student_publication_authorized") is False,
             "ENGINEERING_PROGRESS_WITHOUT_SOURCE_RECEIPT")
        if engineering["status"]=="INTEGRATED":
            engineering_moved=(state.get("last_engineering_integrated_sha256")
                               != engineering["evidence_sha256"])
            if engineering_moved:
                state["last_engineering_integrated_sha256"]=engineering["evidence_sha256"]
    if engineering is not None and (engineering_moved or not evidence_driven):
        state["engineering_nonprogress_cycles"] = (0 if engineering_moved else
            min(MAX_STREAK,state.get("engineering_nonprogress_cycles",0)+1))
    verified=_verified_academic(summary)
    baseline = ("academic_continuation" in summary and state["metric_campaign"] is None)
    moved=_progress(state,verified)
    if baseline:
        moved=False
    reason=_blocker(summary)
    if moved:
        state["repeat_count"]=0
        state["nonprogress_cycles"]=0
        state["strategies_attempted"]={}
    elif not evidence_driven:
        state["nonprogress_cycles"]=min(MAX_STREAK,state["nonprogress_cycles"]+1)
        state["repeat_count"]=(min(MAX_STREAK,state["repeat_count"]+1)
            if reason==state["last_signature"] else 1)
    state["last_signature"]=reason
    if evidence_driven:
        # V12's dependency graph owns scheduling. A missing executable handler
        # or independent receipt is a wait, regardless of the legacy streak.
        action={"status": "V12_DEPENDENCY_EVIDENCE_OBSERVED", "blocker": reason,
                "academic_acceptance": False}
    else:
        action=decide(summary,state,known_lookup=known_lookup)
    work=_stage_work(root,main_sha,action,state)
    event={"blocker_signature":reason,"academic_progress_delta":bool(moved),
           "engineering_progress_delta":bool(engineering_moved),
           "engineering_nonprogress_cycles":state.get("engineering_nonprogress_cycles",0),
           "academic_high_water":state["academic_high_water"],
           "repeat_count":state["repeat_count"],
           "nonprogress_cycles":state["nonprogress_cycles"],
           "decision":action,"source_main_sha":main_sha,
           "root_cause_work_item":work,"new_model_sends":0,
           "student_publication_authorized":False}
    if engineering is not None:
        event["engineering_code_evidence"] = engineering
    if "academic_continuation" in summary:
        event["academic_continuation"] = summary["academic_continuation"]
    if action["status"]=="AUTO_REUSE_REGISTERED_REPAIR":
        if verified_known_dispatch is None:
            # A registry lookup is NOT execution or resolution evidence.
            # Preserve the exact suggested mechanism for the existing owner
            # to execute with real source, authorization and test receipts.
            action["status"]="REGISTERED_REPAIR_FOUND_AWAITING_EXECUTION_PROOF"
            event["decision"]=action
        else:
            witness=verified_known_dispatch(action)
            need(type(witness) is dict and
                 witness.get("status")=="EXISTING_REPAIR_INDEPENDENTLY_VERIFIED"
                 and witness.get("mechanism")==action["mechanism"]
                 and witness.get("main_sha")==main_sha
                 and isinstance(witness.get("verification_receipt_sha256"),str)
                 and HEX64.fullmatch(witness["verification_receipt_sha256"])
                 and witness.get("new_model_sends")==0
                 and witness.get("student_publication_authorized") is False,
                 "REGISTERED_REPAIR_NOT_INDEPENDENTLY_VERIFIED")
            state["strategies_attempted"][reason]=action["mechanism"]
            action["status"]="EXISTING_REPAIR_EXECUTED_WITH_VERIFIED_RECEIPT"
            event["decision"]=action
            event["independent_repair_receipt_sha256"]=witness[
                "verification_receipt_sha256"]
    _append_event(root,state,event)
    _atomic_json(path,state)
    return {"schema_version":1,"status":action["status"],
            "source_main_sha":main_sha,"progress_verified":bool(moved),
            "engineering_progress_verified":bool(engineering_moved),
            "engineering_code_status":engineering.get("status") if engineering else None,
            "engineering_nonprogress_cycles":state.get("engineering_nonprogress_cycles",0),
            "academic_nonprogress_cycles":state["nonprogress_cycles"],
            "high_water":state["academic_high_water"],
            "nonprogress_cycles":state["nonprogress_cycles"],
            "repeat_count":state["repeat_count"],
            "known_repair":action.get("mechanism"),
            "root_cause_work_item":work,
            "last_event_sha256":state["last_event_hash"],
            "provider_sends":0,"student_publication_authorized":False,
            **({"academic_continuation":event["academic_continuation"]}
               if "academic_continuation" in event else {})}

def owner_observation(*,state_dir,owner_ledger,repo,preflight=False,
                      reconcile_academic=None,evidence_driven=False,read_main=None):
    """Read real Yoga6 native owner state, no model/PR mutation or fake progress."""
    import subprocess
    from .development_universal_integration_contract_v1 import load_contract
    root=_safe_state_dir(state_dir)
    repo=Path(repo).absolute()
    load_contract(repo)
    def git(*args):
        p=subprocess.run(["git","-C",str(repo),*args],capture_output=True,
            text=True,timeout=40)
        need(p.returncode==0,"OWNER_PROTECTED_MAIN_IDENTITY_UNAVAILABLE")
        return p.stdout.strip()
    head=git("rev-parse","HEAD")
    remote = (git("ls-remote","github","refs/heads/main").split() if read_main is None
              else [read_main(), "refs/heads/main"])
    need(HEX40.fullmatch(head) and remote==[head,"refs/heads/main"],
         "STALE_OWNER_CODE_REQUIRES_GUARDED_MAIN_REFRESH")
    owner=Path(owner_ledger).absolute()
    need(owner.is_file() and not owner.is_symlink() and
         owner.stat().st_size<500000,"ORIGINAL_OWNER_LEDGER_NOT_AVAILABLE")
    raw=owner.read_bytes()
    original=json.loads(raw.decode("utf-8-sig"))
    need(type(original) is dict and
         type(original.get("launches")) is int and
         type(original.get("last")) is dict and
         type(original["last"].get("state")) is str,
         "ORIGINAL_OWNER_RUN_RECORD_INVALID")
    last=original["last"]
    note=str(last.get("note",""))[:500]
    summary={"status":("AUTONOMOUS_CODE_CYCLE_HELD"
                        if last["state"]=="HELD" else
                        "NO_VERIFIED_OBJECTIVE_PROGRESS"),
             "owner_launches":original["launches"],
             "original_owner_ledger_sha256":_hash(raw),
             "new_model_sends":0,"student_publication_authorized":False}
    if last["state"] == "HELD" and "settlement_handoff" in last:
        name = last["settlement_handoff"]
        match = re.fullmatch(r"transport_dispatch_hold_([a-f0-9]{64})\.json", name)
        need(match is not None, "INVALID_YOGA6_DISPATCH_HANDOFF_IDENTITY")
        handoff = root / name
        need(handoff.is_file() and not handoff.is_symlink() and handoff.stat().st_size < 10000,
             "ORIGINAL_YOGA6_DISPATCH_HANDOFF_MISSING")
        body = handoff.read_bytes()
        need(_hash(body) == match[1], "ORIGINAL_YOGA6_DISPATCH_HANDOFF_CHANGED")
        receipt = json.loads(body)
        proof = receipt["source_settlement"]
        need(receipt.get("status") == "HELD" and receipt.get("owner") == "YOGA6"
             and receipt.get("reason") == note and receipt.get("provider_sends") == 0
             and proof.get("status") == "CERTIFIED_RUN13_SOURCE_SETTLEMENT"
             and proof.get("historical_model_exit") == 1
             and type(proof.get("main_sha")) is str and HEX40.fullmatch(proof["main_sha"]),
             "YOGA6_DISPATCH_HANDOFF_DOES_NOT_MATCH_LIVE_OWNER_HOLD")
        if proof["main_sha"] != head:
            # The original immutable run-13 hold stays on its own main SHA.
            # A current guarded owner can carry it forward as history only.
            git("merge-base", "--is-ancestor", proof["main_sha"], head)
        summary["verified_dispatch_hold"] = name
    if "Transport timeout has no preserved source requiring repair" in note:
        summary["registered_blocker"]={
            "kind":"yoga6_dev_code_supervisor",
            "signature":"YOGA6_V13_CODEX_WORKSPACE_ROUTING_DISCOVERY_TIMED_OUT",
            "trace_sha256":_hash(raw)}
        # Historical repair already attempted, and native owner explicitly
        # attests that there is no preserved source eligible for its reuse.
        summary["known_repair_exhausted"]=True
    # The run-13 owner ledger is immutable historical evidence, not the live
    # selector state. Read the independently hash-verified, current-main Codex
    # dispatch ledger before classifying this engineering cycle. G2/G3
    # academic acceptance remains entirely separate.
    try:
        live = read_live_dispatch(root, head)
    except DispatchEvidenceHold as exc:
        raise RecoveryAuditHold(str(exc)) from exc
    if live is None and (root/"reviewed_next_task_v1"/
                         "reviewed_codex_dispatch_v1.sqlite3").is_file():
        # Distinguish the short guarded-main cutover window from a repeated
        # failure in immutable run-13 history; the new selector has not yet
        # emitted a checkpoint bound to this protected main revision.
        summary["status"]="CURRENT_PROTECTED_MAIN_DISPATCH_UNOBSERVED"
        summary["historical_owner_state"]=last["state"]
        for name in ("registered_blocker", "known_repair_exhausted",
                     "verified_dispatch_hold"):
            if name in summary:
                summary["historical_" + name]=summary.pop(name)
    if live is not None:
        if live["status"] == "INTEGRATED":
            # A ledger row is not enough to assert integrated GitHub source.
            # Confirm its attested target really exists in protected main.
            git("cat-file", "-e", f"{head}:{live['target']}")
        summary["engineering_dispatch"] = live
        summary["historical_owner_state"] = last["state"]
        # The old transport failure remains in its verified original journal,
        # but must not masquerade as the *current* code-development blocker.
        for name in ("registered_blocker", "known_repair_exhausted",
                     "verified_dispatch_hold"):
            if name in summary:
                summary["historical_" + name] = summary.pop(name)
        if live["status"].startswith(("HELD", "MODEL_FAILED")):
            summary["status"] = "AUTONOMOUS_CODE_CYCLE_HELD"
            summary["live_engineering_reason"] = (
                "MODEL_FAILED" if live["status"].startswith("MODEL_FAILED")
                else live.get("reason"))
        else:
            summary["status"] = "VERIFIED_CURRENT_CODE_DISPATCH_EVIDENCE"
    if preflight or reconcile_academic is not None:
        need(lookup_mechanism(KIND,SIGNATURE)==MECHANISM,
             "ZENO_GOVERNOR_NOT_IN_EXECUTABLE_REGISTRY")
        _verify_last_event(root,_read_state(root/STATE_NAME))
    if preflight:
        return {"status":"OWNER_GOVERNOR_PREFLIGHT_VERIFIED","source_main_sha":head}
    if reconcile_academic is not None:
        need(live is not None and live.get("technical_scope_verified") is True,
             "SELECTOR_EXHAUSTION_NOT_IN_CURRENT_MAIN_JOURNAL")
        continuation, acceptance = reconcile_academic(repo=repo,owner_root=root,head=head,dispatch=live)
        summary["academic_continuation"] = continuation
        if acceptance is not None:
            continuation["academic_receipt_sha256"] = acceptance["academic_receipt_sha256"]
            continuation["unchanged_evidence_cycles"] = acceptance["unchanged_cycles"]
            continuation["stall_escalation"] = acceptance["stall_escalation"]
            # The original G2 workstream may be unreadable. Its first partial
            # receipt supplies gate evidence while accepted counts stay unknown.
            if acceptance["g2_acceptance_high_water"]["g2_required"] is not None:
                summary["academic_frontier"] = acceptance
    result=observe(state_dir=root,summary=summary,main_sha=head,evidence_driven=evidence_driven)
    if "verified_dispatch_hold" in summary:
        result["dispatch_handoff"] = summary["verified_dispatch_hold"]
        result["hold_reason"] = note
    result["owner_ledger_sha256"]=_hash(raw)
    result["actual_owner_launches"]=original["launches"]
    return result

def main(argv=None):
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--owner-observe",action="store_true")
    mode.add_argument("--owner-preflight",action="store_true")
    parser.add_argument("--reconcile-academic-main")
    parser.add_argument("--repo",type=Path,required=True)
    parser.add_argument("--owner-ledger",type=Path,required=True)
    parser.add_argument("--state-dir",type=Path,required=True)
    a=parser.parse_args(argv)
    reconcile_academic=None
    if a.reconcile_academic_main is not None:
        need(a.owner_observe and HEX40.fullmatch(a.reconcile_academic_main),
             "EXPLICIT_NATIVE_OWNER_OBSERVATION_REQUIRED")
        from .development_yoga6_academic_frontier_v12 import reconcile_native
        def reconcile_academic(**kwargs):
            need(kwargs["head"]==a.reconcile_academic_main,
                 "SELECTOR_MAIN_MOVED_BEFORE_ACADEMIC_FRONTIER_HANDOFF")
            return reconcile_native(**kwargs)
    out=owner_observation(state_dir=a.state_dir,
                          owner_ledger=a.owner_ledger,repo=a.repo,preflight=a.owner_preflight,
                          reconcile_academic=reconcile_academic)
    print(json.dumps(out,indent=2,sort_keys=True))
    return 0

if __name__=="__main__":
    raise SystemExit(main())
