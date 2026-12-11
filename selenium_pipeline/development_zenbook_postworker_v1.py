"""Accept Zenbook engineering results and journal the next evidence operation."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import time

from .development_academic_handoff_v6 import _under
from .development_ci_gated_merge_v1 import REPO, inspect
from .development_five_gates_v1 import (
    SHA, TASK, ContinuityHold, global_claim_ref, require, verify_global_claim,
)
from .development_universal_integration_contract_v1 import load_contract
from .development_yoga6_evidence_graph_v1 import owner_journal
from .development_yoga6_next_task_v1 import encode, sha
from .recovery_registry import lookup_mechanism


KIND = "zenbook_engineering_postworker"
SIGNATURE = "ZENBOOK_TERMINAL_WORKER_RESULT_WITHOUT_DURABLE_POSTWORKER_CUSTODY"
MECHANISM = "ATOMIC_OWNER_BOUND_TERMINAL_ACCEPTANCE_AND_NEXT_EVIDENCE_INTENT"
OFFLINE = "ZENBOOK_ENGINEERING_OFFLINE"
NATIVE = "ZENBOOK_ENGINEERING_NATIVE"
ARTIFACT_LIMIT = 16 * 1024 * 1024
RECORD_LIMIT = 128 * 1024
WINDOWS_EPOCH = 116444736000000000
SLOTS_PER_SECOND = 10_000_000
HEX = re.compile(r"[a-f0-9]{64}\Z")
SID = re.compile(r"S-1-(?:[0-9]+-)*[0-9]+\Z")
WAKE_ENROLLMENT = "approved Zenbook owner registration and native entrypoint readback"


def now_100ns():
    return WINDOWS_EPOCH + time.time_ns() // 100


def fields(value, names, reason):
    require(type(value) is dict and value.keys() == set(names.split()), reason)


def pinned(value, pattern=HEX):
    return type(value) is str and pattern.fullmatch(value) is not None


def unique_fields(pairs):
    value = dict(pairs)
    require(len(value) == len(pairs), "AMBIGUOUS_POSTWORKER_RECORD")
    return value


class Artifacts:
    """Owner-exported content addresses. File names supplied by workers are never used."""

    def __init__(self, root):
        self.root = _under(root, root / "objects")

    def read(self, digest, limit=ARTIFACT_LIMIT):
        require(pinned(digest), "POSTWORKER_ARTIFACT_DIGEST_INVALID")
        path = _under(self.root, self.root / digest)
        require(path.is_file(), "ORIGINAL_POSTWORKER_ARTIFACT_UNAVAILABLE")
        with path.open("rb") as stream:
            body = stream.read(limit + 1)
        require(len(body) <= limit and sha(body) == digest, "POSTWORKER_ARTIFACT_BYTES_CHANGED")
        return body

    def record(self, digest):
        return json.loads(self.read(digest, RECORD_LIMIT).decode("utf-8"), object_pairs_hook=unique_fields)


def verify_attempt(store, owner, attempt_sha, start_sha, *, _scope=OFFLINE):
    """Bind the result to the independently selected attempt and original start."""
    fields(owner, "scope pc machine sid boot_sha256", "POSTWORKER_OWNER_SCHEMA")
    require(owner["scope"] in (OFFLINE, NATIVE) and owner["pc"] == "ZENBOOK"
            and type(owner["machine"]) is str and 0 < len(owner["machine"]) <= 255
            and pinned(owner["sid"], SID) and pinned(owner["boot_sha256"]),
            "ZENBOOK_OWNER_REQUIRED")
    require(owner["scope"] == _scope, "NATIVE_EVIDENCE_REQUIRES_ENROLLED_ZENBOOK_ADAPTER")
    attempt = store.record(attempt_sha)
    fields(attempt, "owner lane task objective_sha256 base worktree_sha256 nonce "
           "claim_sha256 launch_sha256 budget_sha256 image_sha256 command_sha256 "
           "transport deadline_100ns", "POSTWORKER_ATTEMPT_SCHEMA")
    require(attempt["owner"] == owner and pinned(attempt["lane"], TASK)
            and attempt["lane"] == attempt["lane"].lower()
            and pinned(attempt["base"], SHA), "POSTWORKER_OWNER_LANE_OR_BASE_MISMATCH")
    for name in ("objective_sha256", "worktree_sha256", "nonce", "image_sha256", "command_sha256"):
        require(pinned(attempt[name]), "POSTWORKER_ATTEMPT_IDENTITY_INVALID")
    require(attempt["transport"] == "offline", "POSTWORKER_TRANSPORT_OUTSIDE_SCOPE")
    claim = verify_global_claim(attempt["task"], owner["pc"], global_claim_ref(attempt["task"]),
                                attempt["base"], attempt["base"])
    # The owner supplies the original readback and launch/budget journal exports.
    # The claim description alone cannot certify who reserved the remote ref.
    require(store.record(attempt["claim_sha256"]) == claim, "POSTWORKER_ORIGINAL_CLAIM_MISMATCH")
    launch = store.record(attempt["launch_sha256"])
    launch_fields = ("owner task nonce base worktree_sha256 image_sha256 command_sha256 "
                     "transport claim_sha256")
    require(launch == {name: attempt[name] for name in launch_fields.split()},
            "POSTWORKER_ORIGINAL_LAUNCH_MISMATCH")
    budget = store.record(attempt["budget_sha256"])
    fields(budget, "launch_sha256 accounting original_ledger_sha256", "POSTWORKER_BUDGET_SCHEMA")
    require(budget["launch_sha256"] == attempt["launch_sha256"]
            and budget["accounting"] == "provider_free"
            and store.read(budget["original_ledger_sha256"], RECORD_LIMIT),
            "POSTWORKER_ORIGINAL_BUDGET_MISMATCH")
    start = store.record(start_sha)
    fields(start, "attempt_sha256 pid parent_pid session_id creation_100ns image_sha256 "
           "command_sha256", "POSTWORKER_START_SCHEMA")
    require(start["attempt_sha256"] == attempt_sha
            and start["image_sha256"] == attempt["image_sha256"]
            and start["command_sha256"] == attempt["command_sha256"]
            and type(start["pid"]) is int and start["pid"] > 0
            and type(start["parent_pid"]) is int and start["parent_pid"] > 0
            and start["parent_pid"] != start["pid"]
            and type(start["session_id"]) is int and start["session_id"] >= 0
            and type(start["creation_100ns"]) is int
            and type(attempt["deadline_100ns"]) is int
            and WINDOWS_EPOCH < start["creation_100ns"] < attempt["deadline_100ns"]
            and start["creation_100ns"] <= now_100ns(),
            "POSTWORKER_ORIGINAL_START_MISMATCH")
    return attempt, start


def verify_terminal(store, attempt, start, start_sha, result_sha, witness_sha):
    result = store.record(result_sha)
    fields(result, "start_sha256 exit_code outcome stdout_sha256 stderr_sha256 candidate hold",
           "POSTWORKER_RESULT_SCHEMA")
    witness = store.record(witness_sha)
    fields(witness, "result_sha256 start_sha256 pid creation_100ns exit_100ns "
           "exit_code stdout_sha256 stderr_sha256", "POSTWORKER_EXIT_WITNESS_SCHEMA")
    require(result["start_sha256"] == start_sha
            and witness["result_sha256"] == result_sha and witness["start_sha256"] == start_sha
            and type(witness["pid"]) is int and witness["pid"] == start["pid"]
            and type(witness["creation_100ns"]) is int
            and witness["creation_100ns"] == start["creation_100ns"]
            and type(witness["exit_100ns"]) is int
            and start["creation_100ns"] <= witness["exit_100ns"] <= now_100ns()
            and type(result["exit_code"]) is int and type(witness["exit_code"]) is int
            and witness["exit_code"] == result["exit_code"],
            "POSTWORKER_RESULT_AND_PROCESS_WITNESS_MISMATCH")
    for name in ("stdout_sha256", "stderr_sha256"):
        require(witness[name] == result[name], "POSTWORKER_CAPTURE_MISMATCH")
        store.read(result[name])
    candidate = result["candidate"]
    if candidate is not None:
        fields(candidate, "base tree patch_sha256", "POSTWORKER_CANDIDATE_SCHEMA")
        require(candidate["base"] == attempt["base"] and pinned(candidate["tree"], SHA)
                and store.read(candidate["patch_sha256"]), "POSTWORKER_CANDIDATE_MISMATCH")
    hold = result["hold"]
    if result["outcome"] == "completed":
        require(result["exit_code"] == 0 and candidate is not None and hold is None,
                "POSTWORKER_INCOMPLETE_CANDIDATE")
    else:
        require(result["outcome"] == "dependency_held" or
                (result["outcome"] in ("failed", "timed_out") and result["exit_code"] != 0),
                "POSTWORKER_TERMINAL_DISPOSITION_INVALID")
        fields(hold, "reason wake evidence_sha256", "POSTWORKER_ORIGINAL_HOLD_SCHEMA")
        require(all(type(hold[key]) is str and 0 < len(hold[key].strip()) <= 512
                    for key in ("reason", "wake")) and store.read(hold["evidence_sha256"]),
                "POSTWORKER_ORIGINAL_HOLD_EVIDENCE_INVALID")
    return result


def operation(binding, kind, wake):
    return {"id": sha(encode({"binding": binding, "kind": kind})), "kind": kind, "wake": wake}


def scoped_journal(root, scope, *, _scope=OFFLINE):
    # The offline caller can never open the native database.
    require(scope == _scope and scope in (OFFLINE, NATIVE),
            "NATIVE_EVIDENCE_REQUIRES_ENROLLED_ZENBOOK_ADAPTER")
    return owner_journal(_under(root, root / scope.lower()))


def reconcile(root, *, owner, attempt_sha, start_sha, result_sha=None, witness_sha=None,
              _scope=OFFLINE):
    """Record custody and one pending operation in the same SQLite transaction.

    Only the enrolled adapter selects the native namespace. The caller
    supplies exact pointers from the independent launch/exit observer.
    """
    require(lookup_mechanism(KIND, SIGNATURE) == MECHANISM, "ZENBOOK_POSTWORKER_REGISTRY_MISSING")
    store = Artifacts(root)
    attempt, start = verify_attempt(store, owner, attempt_sha, start_sha, _scope=_scope)
    lane = "lane:" + attempt["lane"]
    with scoped_journal(root, owner["scope"], _scope=_scope) as journal:
        stable_owner = {key: owner[key] for key in ("scope", "pc", "machine", "sid")}
        require(journal.read("owner") in (None, stable_owner), "POSTWORKER_JOURNAL_OWNER_CHANGED")
        prior = journal.read(lane)
        if prior is not None:
            require(prior["attempt_sha256"] == attempt_sha and prior["start_sha256"] == start_sha,
                    "POSTWORKER_LANE_OWNED_BY_ANOTHER_ATTEMPT")
            if prior["result_sha256"] is not None:
                require((result_sha is None and witness_sha is None) or (prior["result_sha256"] == result_sha
                        and prior["witness_sha256"] == witness_sha), "POSTWORKER_TERMINAL_CONFLICT")
                return prior, 0
        process = {"owner": owner, "pid": start["pid"], "creation": start["creation_100ns"],
                   "session": start["session_id"]}
        indexes = ("task:" + attempt["task"].lower(), "nonce:" + attempt["nonce"],
                   "objective:" + attempt["objective_sha256"],
                   "launch:" + attempt["launch_sha256"], "process:" + sha(encode(process)))
        identity = {"attempt_sha256": attempt_sha, "start_sha256": start_sha}
        for key in indexes:
            require(journal.read(key) in (None, identity), "POSTWORKER_DUPLICATE_ATTEMPT_IDENTITY")
        if result_sha is None or witness_sha is None:
            expired = ((prior is not None and prior["status"] == "HELD_WORKER_DEADLINE_EXPIRED")
                       or now_100ns() >= attempt["deadline_100ns"])
            status = "HELD_WORKER_DEADLINE_EXPIRED" if expired else "AWAITING_TERMINAL_EVIDENCE"
            pending = operation(identity, "READ_ORIGINAL_TERMINAL", "original result and independent exit receipt")
            result = None
        else:
            result = verify_terminal(store, attempt, start, start_sha, result_sha, witness_sha)
            if result["outcome"] == "completed":
                status, kind, wake = "POSTWORKER_ACCEPTED", "VERIFY_INDEPENDENT_QA", "independent QA receipt"
            else:
                status = ("HELD_ORIGINAL_TERMINAL_DEPENDENCY" if result["outcome"] == "dependency_held"
                          else "HELD_ORIGINAL_TERMINAL_FAILURE")
                kind, wake = "REVIEW_ORIGINAL_TERMINAL_HOLD", result["hold"]["wake"]
            pending = operation({**identity, "result_sha256": result_sha, "witness_sha256": witness_sha},
                                kind, wake)
        state = {**identity, "owner": owner, "lane": attempt["lane"], "task": attempt["task"],
                 "objective_sha256": attempt["objective_sha256"], "base": attempt["base"],
                 "claim_sha256": attempt["claim_sha256"], "budget_sha256": attempt["budget_sha256"],
                 "observed_result_sha256": result_sha, "observed_witness_sha256": witness_sha,
                 "status": status, "result_sha256": result_sha if result else None,
                 "witness_sha256": witness_sha if result else None,
                 "exit_code": result["exit_code"] if result else None,
                 "outcome": result["outcome"] if result else None,
                 "hold": result["hold"] if result else None,
                 "candidate": result["candidate"] if result else None,
                 "pending": pending, "generation": 0, "lease": None}
        if state == prior:
            return prior, 0
        with journal.db:
            journal._record("owner", stable_owner)
            for key in indexes:
                journal._record(key, identity)
            journal._record(lane, state)
        return state, int(result is not None)


def qa_state(journal, owner, lane, effect_id):
    require(pinned(lane, TASK), "POSTWORKER_LANE_INVALID")
    state = journal.read("lane:" + lane)
    require(state is not None and state["owner"] == owner, "POSTWORKER_OWNER_OR_LANE_MISMATCH")
    require(state["pending"]["id"] == effect_id and state["pending"]["kind"] == "VERIFY_INDEPENDENT_QA",
            "POSTWORKER_PENDING_EFFECT_CHANGED")
    return state


def lease_qa_readback(root, *, owner, lane, effect_id, expected_generation, consumer_sha,
                      ttl_seconds=60, _scope=OFFLINE):
    """Fence readers. Recovery of an expired lease permits readback only."""
    require(pinned(consumer_sha) and type(ttl_seconds) is int and 1 <= ttl_seconds <= 300
            and type(expected_generation) is int, "POSTWORKER_LEASE_SCOPE_INVALID")
    with scoped_journal(root, owner["scope"], _scope=_scope) as journal:
        state = qa_state(journal, owner, lane, effect_id)
        now = now_100ns()
        lease = state["lease"]
        require(state["generation"] == expected_generation, "POSTWORKER_STALE_GENERATION")
        require(lease is None or now >= lease["expires_100ns"], "POSTWORKER_READBACK_LEASE_BUSY")
        state["generation"] += 1
        state["lease"] = {"consumer_sha256": consumer_sha, "issued_100ns": now,
                          "expires_100ns": now + ttl_seconds * SLOTS_PER_SECOND}
        journal.record("lane:" + lane, state)
        return state


def verify_qa(store, state, qa_sha):
    qa = store.record(qa_sha)
    fields(qa, "effect_id result_sha256 candidate platform exit_code evidence_sha256",
           "POSTWORKER_QA_SCHEMA")
    require(qa["effect_id"] == state["pending"]["id"] and qa["result_sha256"] == state["result_sha256"]
            and qa["candidate"] == state["candidate"] and qa["platform"] == "Windows"
            and type(qa["exit_code"]) is int and store.read(qa["evidence_sha256"])
            and store.read(state["candidate"]["patch_sha256"]),
            "POSTWORKER_QA_EVIDENCE_MISMATCH")
    return qa


def accept_qa_readback(root, *, owner, lane, effect_id, generation, consumer_sha, qa_sha,
                       _scope=OFFLINE):
    """Attach independent Windows QA evidence. Never execute a test command here."""
    store = Artifacts(root)
    with scoped_journal(root, owner["scope"], _scope=_scope) as journal:
        require(pinned(lane, TASK), "POSTWORKER_LANE_INVALID")
        prior = journal.read("lane:" + lane)
        acknowledgement = {"effect_id": effect_id, "generation": generation,
                           "consumer_sha256": consumer_sha, "qa_sha256": qa_sha}
        if (prior is not None and prior["owner"] == owner
                and type(generation) is int and prior.get("qa_acknowledgement") == acknowledgement):
            return prior, 0
        state = qa_state(journal, owner, lane, effect_id)
        lease = state["lease"]
        now = now_100ns()
        require(type(generation) is int and state["generation"] == generation and lease
                and lease["consumer_sha256"] == consumer_sha
                and lease["issued_100ns"] <= now < lease["expires_100ns"],
                "POSTWORKER_STALE_OR_EXPIRED_GENERATION")
        qa = verify_qa(store, state, qa_sha)
        passed = qa["exit_code"] == 0
        state.update(status="QA_VERIFIED" if passed else "HELD_INDEPENDENT_QA_FAILED",
                     qa_sha256=qa_sha, qa_acknowledgement=acknowledgement, lease=None, pending=operation(
                         {"qa_sha256": qa_sha, "prior_effect": effect_id},
                         "REVIEW_CANDIDATE" if passed else "REVIEW_QA_FAILURE",
                         "independent protected source review" if passed else "reviewed QA failure disposition"))
        journal.record("lane:" + lane, state)
        return state, 1


def inspect_reviewed_ci(state, review, *, fetch):
    """Read-only bridge to the existing protected CI gate for a reviewed candidate."""
    fields(review, "result_sha256 qa_sha256 candidate pr head base", "POSTWORKER_REVIEW_SCHEMA")
    require(state["status"] == "QA_VERIFIED" and review["qa_sha256"] == state["qa_sha256"]
            and review["result_sha256"] == state["result_sha256"]
            and review["candidate"] == state["candidate"] and review["base"] == state["base"]
            and pinned(review["head"], SHA), "POSTWORKER_REVIEW_NOT_BOUND_TO_QA_AND_CANDIDATE")
    captured = {}

    def read(path):
        value = fetch(path)
        if "/actions/runs?" in path:
            captured.update(value)
        return value

    proof = inspect(pr_number=review["pr"], fetch=read)
    head, base = review["head"], review["base"]
    require(proof["head_sha"] == head and proof["base_sha"] == base, "POSTWORKER_CI_HEAD_OR_BASE_CHANGED")
    matching = [run for run in captured["workflow_runs"] if run["id"] == proof["workflow_run_id"]
                and run["run_attempt"] == proof["workflow_run_attempt"]]
    require(len(matching) == 1 and [
        (p.get("head", {}).get("sha"), p.get("base", {}).get("sha"),
         p.get("base", {}).get("ref"), p.get("number"))
        for p in matching[0].get("pull_requests", [])
    ] == [(head, base, "main", review["pr"])], "POSTWORKER_CI_RUN_BASE_NOT_ATTESTED")
    commit = fetch(f"repos/{REPO}/git/commits/{head}")
    pr = fetch(f"repos/{REPO}/pulls/{review['pr']}")
    main = fetch(f"repos/{REPO}/branches/main")
    require(commit.get("sha") == head and commit.get("tree", {}).get("sha") == state["candidate"]["tree"]
            and pr.get("number") == review["pr"] and pr.get("state") == "open"
            and pr.get("draft") is False and pr.get("merged_at") is None and pr.get("mergeable") is True
            and pr.get("head", {}).get("sha") == head
            and pr.get("head", {}).get("repo", {}).get("full_name") == REPO
            and pr.get("base", {}).get("sha") == base and pr.get("base", {}).get("ref") == "main"
            and pr.get("base", {}).get("repo", {}).get("full_name") == REPO
            and main.get("name") == "main" and main.get("protected") is True
            and main.get("commit", {}).get("sha") == base,
            "POSTWORKER_PROTECTED_HEAD_BASE_OR_TREE_CHANGED")
    return proof


def _read_qa(root, state, qa_sha, *, _scope=OFFLINE):
    if state.get("qa_sha256") == qa_sha:
        return state, 0
    require(state["pending"]["kind"] == "VERIFY_INDEPENDENT_QA", "POSTWORKER_PENDING_EFFECT_CHANGED")
    verify_qa(Artifacts(root), state, qa_sha)
    owner, lane, effect_id = state["owner"], state["lane"], state["pending"]["id"]
    consumer = sha(encode({"adapter": _scope, "qa_sha256": qa_sha}))
    lease = state["lease"]
    if lease is None or now_100ns() >= lease["expires_100ns"]:
        state = lease_qa_readback(root, owner=owner, lane=lane, effect_id=effect_id,
                                  expected_generation=state["generation"], consumer_sha=consumer, _scope=_scope)
    return accept_qa_readback(root, owner=owner, lane=lane, effect_id=effect_id,
                              generation=state["generation"], consumer_sha=consumer, qa_sha=qa_sha, _scope=_scope)


def offline_qa(root, state, qa_sha):
    return _read_qa(root, state, qa_sha)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-root", required=True, type=Path)
    parser.add_argument("--offline-bundle-sha")
    parser.add_argument("--offline-qa-sha")
    args = parser.parse_args(argv)
    if args.offline_qa_sha is not None and args.offline_bundle_sha is None:
        parser.error("--offline-qa-sha requires --offline-bundle-sha")
    load_contract(Path(__file__).resolve().parents[1])
    root = args.state_root.absolute()
    require(root.is_dir(), "ZENBOOK_POSTWORKER_LOCAL_STATE_ROOT_REQUIRED")
    hold = {"status": "HELD_ZENBOOK_NATIVE_ENROLLMENT_UNATTESTED", "wake": WAKE_ENROLLMENT}
    summary = {"live_enrollment": hold, "engineering_receipts_accepted": 0,
               "academic_advancement": 0, "new_model_sends": 0,
               "new_paid_gemini_API_calls": 0, "student_publication_authorized": False}
    with scoped_journal(root, OFFLINE) as journal:
        journal.record("enrollment", hold)
    if args.offline_bundle_sha is None:
        summary.update(hold)
    else:
        try:
            bundle = Artifacts(root).record(args.offline_bundle_sha)
            fields(bundle, "owner attempt_sha start_sha result_sha witness_sha", "POSTWORKER_BUNDLE_SCHEMA")
            require(type(bundle["owner"]) is dict and bundle["owner"].get("scope") == OFFLINE,
                    "NATIVE_EVIDENCE_REQUIRES_ENROLLED_ZENBOOK_ADAPTER")
            state, accepted = reconcile(root, **bundle)
            summary.update(status=state["status"], evidence=state, engineering_receipts_accepted=accepted)
            if args.offline_qa_sha is not None:
                state, accepted = offline_qa(root, state, args.offline_qa_sha)
                summary.update(status=state["status"], evidence=state,
                               independent_qa_receipts_accepted=accepted)
        except (ValueError, OSError) as exc:
            reason = str(exc) if isinstance(exc, ContinuityHold) else type(exc).__name__
            rejection = {"status": "HELD_POSTWORKER_EVIDENCE_UNAVAILABLE_OR_INVALID",
                         "bundle_sha256": args.offline_bundle_sha if pinned(args.offline_bundle_sha) else None,
                         "reason": reason, "wake": "verified original evidence for the same attempt"}
            with scoped_journal(root, OFFLINE) as journal:
                journal.record("rejection:" + sha(encode(rejection)), rejection)
            summary.update(rejection)
    print(json.dumps(summary, sort_keys=True))
    return 0
