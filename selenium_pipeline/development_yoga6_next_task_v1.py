"""Select and dispatch only separately reviewed Yoga6 Codex source tasks."""
from __future__ import annotations

import argparse
from contextlib import closing
import csv
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

from .development_five_gates_v1 import (
    ContinuityHold, REPO, compare_contract, git, global_claim_ref, require,
)
from .development_global_task_claim_v1 import reserve_task
from .development_session_bootstrap_v2 import GitHubDiscoveryUnavailable, gh_api
from .development_yoga6_automatic_admission_v1 import (
    Discovery, PREFIX as AUTOMATIC_HOLD_PREFIX, audit_reviewed_tree,
)
from .development_yoga6_postworker_v1 import (guarded_owner_refresh_for_test_only,
                                             verify_or_prepare_pr)
from .development_universal_integration_contract_v1 import ContractViolation
from .recovery_registry import lookup_mechanism

CATALOG = "development_specs/yoga6_codex_candidates_v1.json"
APPROVALS = "development_specs/yoga6_codex_approvals_v1.json"
SIGNATURE = "YOGA6_CERTIFIED_SOURCE_WITH_CONSUMED_LEGACY_SUCCESSOR"
MECHANISM = "SELECT_REVIEWED_CODEX_TASK_AND_RESERVE_DISTINCT_GLOBAL_CLAIM"
OWNER = "YOGA6"
SID = "S-1-5-21-3136185603-1853341429-1595714501-1001"
SETTLEMENT_MAIN = "d25d1a4184483aa3ab3807b67fe43a0db84702b3"
OWNER_REPO = Path(r"C:\Users\User\AppData\Local\BrilliantContentGenerator\runs\microgen-yoga6-work-v3-20261129\longhorizon-outcome-dev-v7-20261201")
RUNTIME = Path(r"C:\Users\User\AppData\Local\Microvid\MicroGen_AI_Web_Work_v3")
OWNER_ROOT = RUNTIME / "LongHorizonV7_20261201"
INTEGRATION = RUNTIME / "VerifiedGitIntegrationV1"
LEDGER = "reviewed_codex_dispatch_v1.sqlite3"
MAX_DAILY, MAX_LIFETIME = 10, 64
SHA256 = re.compile(r"[a-f0-9]{64}\Z")
SOURCE_SHA = re.compile(r"[a-f0-9]{40}\Z")
TASK_ID = re.compile(r"codex-[a-f0-9]{48}\Z")
PATHS = {
    "source": re.compile(r"selenium_pipeline/[a-z][a-z0-9_]+\.py\Z"),
    "test": re.compile(r"tests/test_[a-z0-9_]+\.py\Z"),
    "target": re.compile(r"(?:selenium_pipeline/[a-z][a-z0-9_]+|tests/test_[a-z0-9_]+)\.py\Z"),
}
TASK_FIELDS = {"id", "objective", "instruction", "source", "source_sha256",
               "test", "test_sha256", "target", "requires"}
APPROVAL_FIELDS = {"task_id", "task_sha256", "reviewed_base", "reviewer",
                   "review_file", "review_sha256", "owner_sid", "owner_pc", "purpose",
                   "student_publication_authorized"}
REVIEW_PATH = re.compile(r"development_specs/source_reviews/[a-z][a-z0-9_]+\.json\Z")


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def sha(body):
    return hashlib.sha256(body).hexdigest()


def identity(objective):
    # Stable across approval renewals, file revisions and unrelated main advances.
    return "codex-" + sha(objective.encode())[:48]


def matches(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def read_file(path, limit=1_000_000):
    require(path.is_file() and not path.is_symlink() and not path.is_junction()
            and path.resolve() == path.absolute() and path.stat().st_size <= limit,
            "CODEX_EVIDENCE_FILE_UNSAFE")
    return path.read_bytes()


def command(args, *, cwd=None, timeout=60):
    return subprocess.check_output(args, cwd=cwd, stderr=subprocess.PIPE, timeout=timeout)


def pinned_blob(repo, main, path):
    """Use the protected Git blob; distinguish checkout CRLF from source changes.

    Git can consider an old Windows CRLF checkout clean even after a protected
    .gitattributes update. Previous one-off file rewrites reintroduced this
    hold on the next merge. Never rewrite files or relax the authoritative
    Git source/test hash: only an exact LF -> CRLF checkout conversion may
    differ, and only for a clean checkout of the requested protected commit.
    """
    body = command(["git", "cat-file", "blob", f"{main}:{path}"], cwd=repo)
    local = read_file(repo / path)
    if local == body:
        return body
    crlf_only = (b"\r\n" in local and b"\r" not in body
                 and b"\r" not in local.replace(b"\r\n", b"")
                 and local.replace(b"\r\n", b"\n") == body)
    require(crlf_only, "CODEX_PINNED_FILE_BYTES_CHANGED")
    require(git(repo, "rev-parse", "HEAD") == main
            and not git(repo, "--no-optional-locks", "status",
                        "--porcelain=v1", "--untracked-files=all"),
            "CODEX_PINNED_FILE_BYTES_CHANGED")
    return body


def load_catalog(doc, approvals, selenium_ids):
    require(type(doc) is dict and type(approvals) is dict
            and doc.get("schema_version") == 1 and doc.get("kind") == "YOGA6_CODEX_CANDIDATES"
            and approvals.get("schema_version") == 1
            and approvals.get("kind") == "YOGA6_REVIEWED_CODEX_AUTHORIZATIONS",
            "CODEX_CATALOG_SCHEMA_INVALID")
    tasks, permits, settled = doc.get("candidates"), approvals.get("approvals"), approvals.get("settlements")
    require(all(type(rows) is list and len(rows) <= 64 for rows in (tasks, permits, settled)),
            "CODEX_CATALOG_NOT_BOUNDED")
    catalog = {}
    targets = set()
    for row in tasks:
        require(type(row) is dict and row.keys() == TASK_FIELDS
                and matches(re.compile(r"[a-z][a-z0-9_]{2,79}"), row["objective"])
                and row["id"] == identity(row["objective"])
                and row["id"] not in catalog and row["objective"] not in selenium_ids
                and all(matches(pattern, row[field]) for field, pattern in PATHS.items())
                and row["target"] != row["test"] and row["target"] not in targets
                and type(row["instruction"]) is str and 0 < len(row["instruction"]) <= 2000
                and all(matches(SHA256, row[key]) for key in ("source_sha256", "test_sha256"))
                and type(row["requires"]) is list and len(row["requires"]) <= 64
                and all(matches(TASK_ID, task_id) and task_id != row["id"] for task_id in row["requires"]),
                "CODEX_CANDIDATE_INVALID")
        catalog[row["id"]] = row
        targets.add(row["target"])
    approved = {}
    for row in permits:
        require(type(row) is dict and row.keys() == APPROVAL_FIELDS
                and matches(TASK_ID, row["task_id"]) and row["task_id"] in catalog
                and row["task_id"] not in approved
                and row["task_sha256"] == sha(encode(catalog[row["task_id"]]))
                and matches(SOURCE_SHA, row["reviewed_base"])
                and matches(re.compile(r"[A-Za-z0-9-]{1,39}"), row["reviewer"])
                and matches(REVIEW_PATH, row["review_file"])
                and matches(SHA256, row["review_sha256"])
                and row["owner_sid"] == SID and row["owner_pc"] == OWNER
                and row["purpose"] == "APPROVED_CODEX_MODEL_SEND"
                and row["student_publication_authorized"] is False,
                "CODEX_APPROVAL_INVALID")
        approved[row["task_id"]] = row
    completions = {}
    for row in settled:
        require(type(row) is dict and row.keys() == {"task_id", "result_sha256"}
                and matches(TASK_ID, row["task_id"]) and row["task_id"] in catalog
                and row["task_id"] not in completions
                and matches(SHA256, row["result_sha256"]), "CODEX_SETTLEMENT_INVALID")
        completions[row["task_id"]] = row["result_sha256"]
    return catalog, approved, completions


def outcome(status, **values):
    return {"status": status, "student_publication_authorized": False,
            "academic_progress": False, **values}


class DispatchLedger:
    """One local owner journal, with committed intents before external effects."""

    def __init__(self, db):
        self.db = db
        db.executescript("""
            PRAGMA synchronous=FULL;
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY, target TEXT UNIQUE NOT NULL, phase TEXT NOT NULL,
                local_day TEXT, evidence BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS checkpoints (
                sha256 TEXT PRIMARY KEY, evidence BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS checkpoint_tip (
                slot INTEGER PRIMARY KEY CHECK (slot=1), sha256 TEXT NOT NULL
            );
        """)

    def record(self, result):
        body = encode(result)
        digest = sha(body)
        self.db.execute("INSERT OR IGNORE INTO checkpoints VALUES (?, ?)", (digest, body))
        # A previously seen result can become current again after another
        # checkpoint. Preserve the original bytes and move only the pointer.
        self.db.execute("INSERT INTO checkpoint_tip VALUES (1, ?) "
                        "ON CONFLICT(slot) DO UPDATE SET sha256=excluded.sha256", (digest,))
        return result

    def checkpoint(self, result):
        with self.db:
            return self.record(result)

    def transition(self, task_id, before, after, evidence, day=None):
        with self.db:
            row = self.db.execute(
                "UPDATE tasks SET phase=?, evidence=?, local_day=coalesce(?,local_day) WHERE id=? AND phase=?",
                (after, encode(evidence), day, task_id, before))
            require(row.rowcount == 1, "CODEX_TASK_PHASE_CHANGED")
            self.record(evidence)

    def reserve(self, task, main, budget, proof):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            prior = self.db.execute("SELECT 1 FROM tasks WHERE id=? OR target=?",
                                    (task["id"], task["target"])).fetchone()
            require(prior is None, "CODEX_TASK_ALREADY_CONSUMED")
            require(self.active() is None, "CODEX_OTHER_TASK_PENDING_RECONCILIATION")
            self.check_budget(budget)
            evidence = outcome("CLAIM_INTENT", task_id=task["id"], main_sha=main, **proof)
            self.db.execute("INSERT INTO tasks VALUES (?,?,?,NULL,?)",
                            (task["id"], task["target"], "CLAIM_INTENT", encode(evidence)))
            self.record(evidence)

    def active(self):
        return self.db.execute(
            "SELECT id,target,phase,evidence FROM tasks WHERE phase != 'INTEGRATED'").fetchone()

    def consumed(self):
        rows = self.db.execute("SELECT id,target FROM tasks").fetchall()
        return {row[0] for row in rows}, {row[1] for row in rows}

    def check_budget(self, budget):
        day, daily, lifetime = budget
        counts = self.db.execute(
            "SELECT count(CASE WHEN local_day=? THEN 1 END), count(local_day) FROM tasks", (day,)
        ).fetchone()
        require(daily + counts[0] < MAX_DAILY, "CODEX_DAILY_QUOTA_EXHAUSTED")
        require(lifetime + counts[1] < MAX_LIFETIME, "CODEX_LIFETIME_QUOTA_EXHAUSTED")


def verify_pins(pin, task):
    for field in ("source", "test"):
        require(sha(pin(task[field])) == task[field + "_sha256"], "CODEX_TASK_SOURCE_OR_TEST_HASH_CHANGED")


def verify_claim(receipt, task_id, main):
    require(receipt == {"status": "REMOTE_TASK_CLAIM_VERIFIED", "task_id": task_id,
                        "owner_pc": OWNER, "main_sha": main}, "CODEX_GLOBAL_CLAIM_UNATTESTED")


def select_and_dispatch(*, ledger, main, parent, catalog, approvals, settlements, pin,
                        recheck, qa, budget, review, claim, prepare, launch, observe_claim,
                        dry_run=False, promote=None, reviewed_ancestor=None, automatic=None):
    """The production adapters are installed only by the native owner entrypoint."""
    active = ledger.active()
    verified_claim = None
    pending_automatic = None
    if active:
        task_id, target, phase, raw = active
        evidence = json.loads(raw)
        if phase == "CLAIM_INTENT":
            observation = observe_claim(global_claim_ref(task_id), evidence["main_sha"])
            return ledger.checkpoint(outcome("HELD_CLAIM_NO_REPLAY", task_id=task_id,
                                             main_sha=main, ref_observation=observation))
        if phase == "CLAIM_VERIFIED" and evidence["main_sha"] == main:
            verified_claim = evidence
            if "automatic_admission" in evidence:
                require(automatic is not None, "CODEX_AUTOMATIC_POLICY_UNAVAILABLE")
                pending_automatic = automatic.restore(task_id, evidence)
                require(pending_automatic.task["target"] == target, "CODEX_CLAIMED_TASK_CHANGED")
        elif phase == "MODEL_EXITED":
            if settlements.get(task_id) == evidence.get("result_sha256"):
                if dry_run:
                    return outcome("DRY_RUN_SETTLEMENT_READY", task_id=task_id)
                require(sha(pin(target)) == settlements[task_id],
                        "CODEX_MERGED_TASK_RESULT_CHANGED")
                ledger.transition(task_id, phase, "INTEGRATED",
                                  outcome("INTEGRATED", task_id=task_id, main_sha=main,
                                          result_sha256=settlements[task_id]))
            elif promote is not None:
                if "automatic_admission" in evidence:
                    require(automatic is not None, "CODEX_AUTOMATIC_POLICY_UNAVAILABLE")
                    task = automatic.restore(task_id, evidence).task
                else:
                    task = catalog.get(task_id)
                require(task is not None and task["target"] == target,
                        "POSTWORKER_TASK_CATALOG_CHANGED")
                # A dry-run may inspect but cannot submit another GitHub write.
                if dry_run:
                    return outcome("DRY_RUN_POSTWORKER_RECONCILIATION_REQUIRED", task_id=task_id)
                report = promote(task, evidence, main)
                require(type(report) is dict and type(report.get("status")) is str,
                        "POSTWORKER_RECONCILIATION_RESULT_INVALID")
                if report["status"] != "PROTECTED_POSTWORKER_INTEGRATED":
                    return ledger.checkpoint(outcome("POSTWORKER_PROMOTION_PENDING",
                                                     task_id=task_id, phase=phase,
                                                     main_sha=main, promotion=report))
                require(report.get("result_sha256") == evidence["result_sha256"]
                        and matches(SOURCE_SHA, report.get("merge_sha"))
                        and type(report.get("ci_run")) is int,
                        "POSTWORKER_PROTECTED_RESULT_UNATTESTED")
                require(sha(pin(target)) == evidence["result_sha256"],
                        "POSTWORKER_MERGED_RESULT_BYTES_CHANGED")
                ledger.transition(task_id, phase, "INTEGRATED",
                                  outcome("INTEGRATED", task_id=task_id, main_sha=main,
                                          result_sha256=evidence["result_sha256"],
                                          protected_pr=report["pr"],
                                          protected_merge=report["merge_sha"],
                                          exact_head_windows_ci=report["ci_run"],
                                          owner_source_refresh=report["owner_refresh"]))
            else:
                return ledger.checkpoint(outcome("HELD_TASK_RECONCILIATION",
                                                 task_id=task_id, phase=phase, main_sha=main))
        else:
            return ledger.checkpoint(outcome("HELD_TASK_RECONCILIATION",
                                             task_id=task_id, phase=phase, main_sha=main))

    integrated = {row[0] for row in ledger.db.execute("SELECT id FROM tasks WHERE phase='INTEGRATED'")}
    consumed, targets = ledger.consumed()
    ready = [task for task in catalog.values() if task["id"] not in consumed and task["target"] not in targets
             and set(task["requires"]) <= integrated]
    if verified_claim and pending_automatic is None:
        task = catalog.get(verified_claim["task_id"])
        require(task is not None and set(task["requires"]) <= integrated, "CODEX_CLAIMED_TASK_CHANGED")
        ready = [task]
    reserved_targets = targets | {task["target"] for task in catalog.values()}
    # A source review survives only a separately verified protected-main
    # ancestor chain; task SHA pins and independent review remain required.
    eligible = [task for task in ready if task["id"] in approvals
                and (approvals[task["id"]]["reviewed_base"] == parent
                     or (reviewed_ancestor is not None and reviewed_ancestor(
                         approvals[task["id"]]["reviewed_base"])))]
    derived = None
    if automatic is not None and (pending_automatic is not None
                                  or (not eligible and verified_claim is None)):
        derived = automatic.select(consumed | catalog.keys(), reserved_targets,
                                   pending=pending_automatic)
    if not eligible and derived is None:
        require(verified_claim is None, "CODEX_CLAIMED_TASK_APPROVAL_CHANGED")
        recommendation = ready[0] if ready else None
        if automatic is not None:
            if recommendation:
                return ledger.checkpoint(outcome(
                    "HELD_REVIEW", main_sha=main,
                    reason="CODEX_CANDIDATE_REQUIRES_SOURCE_REVIEW",
                    candidate_id=recommendation["id"],
                ))
            # This is a *verified absence of safe source-code work*, not a
            # recoverable failure. An empty reviewed policy cannot authorize
            # arbitrary model writes. Report the missing engineering scope
            # explicitly instead of replaying the same failed dispatch every
            # five minutes or disguising academic evidence as code progress.
            return ledger.checkpoint(outcome(
                "VERIFIED_TECHNICAL_SCOPE_EXHAUSTED", main_sha=main,
                reason="NO_INDEPENDENTLY_VERIFIED_UNTESTED_SOURCE_GAP",
                next_dependency="NEW_REVIEWED_REQUIREMENT_OR_G2G3_ACCEPTANCE_EVIDENCE",
                model_send_authorized=False, candidate_id=None,
            ))
        qa_sha = None
        if recommendation:
            verify_pins(pin, recommendation)
            qa_sha = qa(recommendation)
        return ledger.checkpoint(outcome("WAIT_FRESH_APPROVED_TASK", main_sha=main,
                                         candidate_id=recommendation["id"] if recommendation else None,
                                         candidate_qa_log_sha256=qa_sha))

    ledger.check_budget(budget())
    if derived is not None:
        selected = derived.task
        task_id = selected["id"]
        approval = derived.permit(main)
        qa_sha = sha(encode(approval["qa"]))
        review_witness = {"review_kind": approval["kind"], "policy_sha256": approval["policy_sha256"]}
    else:
        for selected in eligible:
            task_id = selected["id"]
            approval = approvals[task_id]
            verify_pins(pin, selected)
            review_witness = review(approval)
            qa_sha = qa(selected)
            if matches(SHA256, qa_sha):
                break
            ledger.checkpoint(outcome("HELD_CODEX_TASK_QA", task_id=task_id, main_sha=main))
        else:
            return ledger.checkpoint(outcome("HELD_CODEX_APPROVED_TASKS_QA_UNACCEPTED", main_sha=main))

    def verify_selected():
        if derived is None:
            verify_pins(pin, selected)
        else:
            automatic.verify_unsent(derived)

    recheck()
    verify_selected()
    if dry_run:
        details = {"automatic_admission": approval, "target": selected["target"]} if derived else {}
        return outcome("DRY_RUN_ELIGIBLE", task_id=task_id, main_sha=main, **details)

    proof = {"task_sha256": sha(encode(selected)), "approval_sha256": sha(encode(approval)),
             "qa_log_sha256": qa_sha, "claim_ref": global_claim_ref(task_id),
             "review": review_witness}
    if derived is not None:
        proof["automatic_admission"] = approval
    worktree = prepare(selected)
    recheck()
    verify_selected()
    if verified_claim:
        require(all(verified_claim.get(key) == value for key, value in proof.items())
                and observe_claim(proof["claim_ref"], main) == "CLAIM_REF_AT_EXPECTED_MAIN",
                "CODEX_PRE_SEND_CLAIM_RECONCILIATION_FAILED")
    else:
        ledger.reserve(selected, main, budget(), proof)
        receipt = claim(task_id, main)
        verify_claim(receipt, task_id, main)
        ledger.transition(task_id, "CLAIM_INTENT", "CLAIM_VERIFIED",
                          outcome(**receipt, **proof))
    recheck()
    verify_selected()
    charge = budget()
    ledger.check_budget(charge)
    # This charge is durable even if the process dies before returning a PID.
    intent = outcome("MODEL_INTENT", task_id=task_id, main_sha=main, worktree=str(worktree), **proof)
    ledger.transition(task_id, "CLAIM_VERIFIED", "MODEL_INTENT", intent, day=charge[0])
    recheck()

    start_sha = None

    def started(pid):
        nonlocal start_sha
        require(type(pid) is int and pid > 0, "CODEX_PROCESS_START_UNVERIFIED")
        start = {**intent, "status": "PROCESS_STARTED", "pid": pid}
        ledger.transition(task_id, "MODEL_INTENT", "PROCESS_STARTED", start)
        start_sha = sha(encode(start))

    terminal = launch(selected, worktree, started)
    require(type(terminal.get("exit")) is int and matches(SHA256, terminal.get("log_sha256")),
            "CODEX_PROCESS_OUTCOME_UNVERIFIED")
    passed = terminal["exit"] == 0 and matches(SHA256, terminal.get("result_sha256"))
    status = "MODEL_EXITED" if passed else "MODEL_FAILED_OR_UNCERTAIN_NO_REPLAY"
    require(start_sha is not None, "CODEX_PROCESS_START_UNVERIFIED")
    result = outcome(status, task_id=task_id, main_sha=main, worktree=str(worktree),
                     worker_start_sha256=start_sha, **proof, **terminal)
    ledger.transition(task_id, "PROCESS_STARTED", status, result)
    return result


def run_qa(repo, state, main, task):
    """Run the independently authored baseline at most once per pinned input."""
    key = sha(encode({"main_sha": main, "test_sha256": task["test_sha256"],
                      "source_sha256": task["source_sha256"]}))
    directory = state / ("qa_" + key)
    try:
        directory.mkdir()
    except FileExistsError:
        pass
    else:
        log = directory / "pytest.log"
        config = directory / "pytest.ini"
        config.write_text("[pytest]\n", encoding="utf-8")
        with log.open("xb") as stream:
            env = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
            for name in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTHONPATH"):
                env.pop(name, None)
            proc = subprocess.run([sys.executable, "-B", "-m", "pytest", "-c", str(config),
                                   "--rootdir", str(repo), "-p", "no:cacheprovider",
                                   "--noconftest", "-q", task["test"]],
                                  cwd=repo, env=env, stdout=stream, stderr=subprocess.STDOUT, timeout=180)
            stream.flush()
            os.fsync(stream.fileno())
        receipt = {"identity": key, "exit": proc.returncode, "log_sha256": sha(read_file(log))}
        body = encode(receipt)
        with (directory / ("result_" + sha(body) + ".json")).open("xb") as stream:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
    results = list(directory.glob("result_*.json"))
    require(len(results) == 1, "CODEX_INDEPENDENT_QA_INCOMPLETE")
    body = read_file(results[0])
    require(results[0].stem == "result_" + sha(body), "CODEX_INDEPENDENT_QA_RECEIPT_CHANGED")
    receipt = json.loads(body)
    require(receipt["identity"] == key and sha(read_file(directory / "pytest.log")) == receipt["log_sha256"],
            "CODEX_INDEPENDENT_QA_RECEIPT_CHANGED")
    return receipt["log_sha256"] if receipt["exit"] == 0 else None


def native_budget():
    data = json.loads(read_file(OWNER_ROOT / "automatic_continuation_v1.json").decode("utf-8-sig"))
    now = datetime.now()
    day = now.date().isoformat()
    require(data["launches"] == 13 and "safety_stop" not in data
            and type(data["per_day"]) is int and 0 <= data["per_day"] <= MAX_DAILY
            and datetime.fromisoformat(data["day"]).date() <= now.date(),
            "CODEX_ORIGINAL_OWNER_BUDGET_UNATTESTED")
    daily = data["per_day"] if data["day"] == day else 0
    for field, outcome_field, expected_exit in (
        ("owner_ci_launch", "owner_ci_outcome", 1), ("owner_ci_14", "owner_ci_14_outcome", 0)
    ):
        require(data[field]["charged"] == 1 and data[field]["local_day"] == "2026-12-03"
                and data[outcome_field]["exit"] == expected_exit
                and matches(SHA256, data[outcome_field]["receipt_sha256"].lower()),
                "CODEX_ORIGINAL_OWNER_SIDECAR_CHARGE_UNATTESTED")
        daily += data[field]["local_day"] == day
    # A consumed historical owner reset settles only its original quota record.
    # It does not renew the budget or authorize another provider request.
    hints = [*data.get("quota_history", ())]
    if data.get("quota"):
        hints.append(data["quota"])
    permit = data.get("owner_reset_retry", {})
    for row in hints:
        if datetime.fromisoformat(row["retry_after"]).timestamp() <= now.timestamp():
            continue
        require(permit.get("approval_note") == "OWNER_EXPLICITLY_CONFIRMED_PROVIDER_RESET_20261202"
                and permit.get("for_launch") == row["launches"] < data["launches"]
                and permit.get("log_sha256") == row["log_sha256"]
                and permit.get("receipt_sha256") == row["receipt_sha256"]
                and permit.get("previous_provider_hint") == row["retry_after"], "CODEX_PROVIDER_QUOTA_HOLD")
    return day, daily, data["launches"] + 2


def github_main():
    row = gh_api("repos/" + REPO + "/branches/main")
    require(row.get("protected") is True and row.get("name") == "main"
            and matches(SOURCE_SHA, row.get("commit", {}).get("sha")), "CODEX_PROTECTED_MAIN_UNVERIFIED")
    return row["commit"]["sha"]


def native_review(approval, settlement, pin):
    """Independent source-review evidence, not a fictitious GitHub reviewer.

    Only the protected main's exact reviewed source is eligible. The repo's
    only collaborator is the PR author, so a different GitHub collaborator's
    APPROVED review is an impossible gate. We do NOT claim one exists.
    """
    prefix = "repos/" + REPO + "/pulls/" + str(settlement["main_pr"])
    pull = gh_api(prefix)
    head = settlement["main_pr_head"]
    require(pull.get("merged") is True and pull.get("base", {}).get("ref") == "main"
            and pull["head"]["sha"] == head
            and pull["merge_commit_sha"] == settlement["main_sha"],
            "CODEX_PROTECTED_MERGE_REVIEW_SOURCE_CHANGED")
    body = pin(approval["review_file"])
    require(sha(body) == approval["review_sha256"], "CODEX_SOURCE_REVIEW_HASH_CHANGED")
    review = json.loads(body)
    require(type(review) is dict and review.get("schema_version") == 1
            and review.get("kind") == "INDEPENDENT_CODEX_SOURCE_REVIEW"
            and review.get("reviewer") == approval["reviewer"]
            and review.get("author") == "codex-gpt-6.2-sol"
            and review.get("reviewer") != review.get("author")
            and review.get("task_id") == approval["task_id"]
            and review.get("task_sha256") == approval["task_sha256"]
            and review.get("reviewed_base") == approval["reviewed_base"]
            and review.get("authorization_basis") == "USER_STANDING_SOURCE_ONLY_LONG_HORIZON"
            and review.get("disposition") == "REVIEWED_SOURCE_ONLY_CODEX_TASK"
            and review.get("student_publication_authorized") is False
            and review.get("paid_fallback_authorized") is False,
            "CODEX_INDEPENDENT_SOURCE_REVIEW_UNATTESTED")
    return {"review_kind": "PROTECTED_MAIN_PINNED_SOURCE_REVIEW",
            "review_sha256": approval["review_sha256"], "reviewer": approval["reviewer"],
            "pr": settlement["main_pr"], "head": head,
            "windows_run": settlement["main_windows_run"]}


def prepare_worktree(repo, state, main, task):
    path = state / task["id"]
    branch = "work/yoga6-reviewed-" + task["id"]
    if not path.exists():
        command(["git", "worktree", "add", "-b", branch, str(path), main], cwd=repo, timeout=120)
    verify_worktree(repo, path, main, task)
    return path


def verify_worktree(repo, path, main, task):
    branch = "work/yoga6-reviewed-" + task["id"]
    require(not path.is_symlink() and not path.is_junction() and path.resolve() == path
            and git(path, "rev-parse", "HEAD") == main
            and git(path, "branch", "--show-current") == branch
            and Path(git(path, "rev-parse", "--show-toplevel")).resolve() == path
            and Path(git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
            == Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
            and not git(path, "--no-optional-locks", "status", "--porcelain=v1", "--untracked-files=all"),
            "CODEX_ISOLATED_WORKTREE_CHANGED")
    verify_pins(lambda name: pinned_blob(path, main, name), task)


def launch_codex(task, worktree, started, *, state, main):
    verify_worktree(OWNER_REPO, worktree, main, task)
    runner = Path(r"C:\Users\User\AppData\Roaming\npm\node_modules\@openai\codex\node_modules\@openai\codex-win32-x64\vendor\x86_64-pc-windows-msvc\bin\codex.exe")
    require(runner.is_file(), "YOGA6_NATIVE_CODEX_EXECUTABLE_MISSING")
    log = state / (task["id"] + ".log")
    prompt = (f"Yoga6 independently reviewed source task {task['id']} at {main}. "
              f"Work only inside the isolated checkout. Edit only {task['target']}. "
              f"Read {task['source']} and preserve {task['test']}. {task['instruction']} "
              "Leave source changes uncommitted for independent Windows QA and protected CI review. "
              "No GitHub writes, remote commands, other workers, paid Gemini, PDFLaTeX, "
              "academic acceptance, student publication, or changes to historical receipts.")
    args = [str(runner), "exec", "-m", "gpt-6.2-sol", "-c", 'model_reasoning_effort="xhigh"',
            "-c", 'approval_policy="never"', "-c", "sandbox_workspace_write.network_access=false",
            "-s", "workspace-write", "--cd", str(worktree), "-"]
    with log.open("xb") as stream:
        child = subprocess.Popen(args, cwd=worktree, stdin=subprocess.PIPE, stdout=stream,
                                 stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
        # Witness the actual OS process before supplying its single prompt.
        try:
            started(child.pid)
        except BaseException:
            child.stdin.close()
            raise
        child.communicate(prompt.encode(), timeout=4 * 60 * 60)
        stream.flush()
        os.fsync(stream.fileno())
    result = {"exit": child.returncode, "log_sha256": sha(read_file(log, limit=100_000_000))}
    if child.returncode == 0 and git(worktree, "rev-parse", "HEAD") == main:
        tracked = git(worktree, "diff", "--name-only", "HEAD").splitlines()
        untracked = git(worktree, "ls-files", "--others", "--exclude-standard").splitlines()
        if set(tracked + untracked) == {task["target"]} and (worktree / task["target"]).is_file():
            result["result_sha256"] = sha(read_file(worktree / task["target"]))
    return result


def observe_remote_claim(ref, main):
    try:
        remote = gh_api("repos/" + REPO + "/git/ref/" + ref.removeprefix("refs/"))
    except (ContinuityHold, OSError, subprocess.SubprocessError):
        return "CLAIM_REF_NOT_INDEPENDENTLY_OBSERVED"
    if remote.get("ref") == ref and remote.get("object", {}).get("sha") == main:
        return "CLAIM_REF_AT_EXPECTED_MAIN"
    return "CLAIM_REF_EVIDENCE_CHANGED"


def verify_native_settlement(integrator, repo, main):
    args = [sys.executable, "-B", "-I", str(integrator), "--mode", "attest-clean-transport",
            "--repo", str(repo), "--state", str(INTEGRATION / "verified_integration_receipts_v1.json"),
            "--owner-root", str(OWNER_ROOT)]
    try:
        settlement = json.loads(command(args, timeout=600))
    except subprocess.CalledProcessError as exc:
        report = json.loads(exc.output)
        reason = str(report.get("reason", "missing protected integration evidence"))[:500]
        if reason.startswith("GitHub read unavailable"):
            raise GitHubDiscoveryUnavailable("GITHUB_DISCOVERY_UNAVAILABLE") from exc
        raise ContinuityHold("CODEX_PROTECTED_SETTLEMENT_HELD: " + reason) from exc
    require(settlement.get("status") == "CERTIFIED_RUN13_SOURCE_SETTLEMENT"
            and settlement.get("main_sha") == main and settlement.get("historical_model_exit") == 1
            and type(settlement.get("main_pr")) is int and settlement["main_pr"] > 0
            and matches(SOURCE_SHA, settlement.get("main_pr_head"))
            and type(settlement.get("main_windows_run")) is int and settlement["main_windows_run"] > 0
            and matches(SHA256, settlement.get("legacy_task_id")), "CODEX_SOURCE_SETTLEMENT_UNVERIFIED")
    return settlement


def owner_discovery(repo, state, main, principal, selenium_ids):
    def target_blob(name):
        entry = git(repo, "ls-tree", main, "--", name)
        if entry:
            return pinned_blob(repo, main, name)
        require(not (repo / name).exists() and not (repo / name).is_symlink(),
                AUTOMATIC_HOLD_PREFIX + "TARGET_ABSENCE_UNATTESTED")
        return None

    return Discovery(lambda name: pinned_blob(repo, main, name), target_blob, state, principal,
                     excluded_ids={identity(job_id) for job_id in selenium_ids},
                     audit=lambda candidate, options: audit_reviewed_tree(repo, main, candidate, options))


def owner_cycle(state, dry_run):
    repo = OWNER_REPO.resolve(strict=True)
    identity_row = list(csv.reader(command(["whoami.exe", "/user", "/fo", "csv", "/nh"]).decode().splitlines()))
    require(sys.platform == "win32" and os.environ.get("COMPUTERNAME") == OWNER
            and len(identity_row) == 1 and identity_row[0][-1] == SID, "CODEX_YOGA6_OWNER_REQUIRED")
    principal = (os.environ["COMPUTERNAME"], identity_row[0][-1])
    main = github_main()
    if git(repo, "rev-parse", "HEAD") != main:
        require(not dry_run, "CODEX_MAIN_ADVANCED_OR_OWNER_REFRESH_REQUIRED")
        # The protected PR has merged, but the owner may still be on its
        # historical main. Only a fully verified TEST-ONLY merge may refresh
        # source automatically; native executable releases use other guards.
        require((state / LEDGER).is_file(), "POSTWORKER_REFRESH_TASK_JOURNAL_MISSING")
        with closing(sqlite3.connect(f"file:{state / LEDGER}?mode=ro", uri=True)) as db:
            active = db.execute(
                "SELECT id,target,phase,evidence FROM tasks WHERE phase != 'INTEGRATED'"
            ).fetchone()
        require(active is not None and active[2] == "MODEL_EXITED",
                "POSTWORKER_MAIN_ADVANCE_NOT_REVIEWED_TASK")
        old_main = git(repo, "rev-parse", "HEAD")
        evidence = json.loads(active[3])
        if "automatic_admission" in evidence:
            # V12's outer verified integrator must update source and its
            # guarded successor journal together before the selector runs.
            raise ContinuityHold("CODEX_AUTOMATIC_GUARDED_INTEGRATOR_REFRESH_REQUIRED")
        prior_catalog = json.loads(pinned_blob(repo, old_main, CATALOG))
        task = next((entry for entry in prior_catalog["candidates"] if entry["id"] == active[0]), None)
        require(task is not None and task["target"] == active[1]
                and task["id"] == active[0], "POSTWORKER_REFRESH_TASK_IDENTITY_CHANGED")
        guarded_owner_refresh_for_test_only(
            repo, state, main, task, evidence)
    owner_ledger = OWNER_ROOT / "automatic_continuation_v1.json"
    owner_sha = sha(read_file(owner_ledger))

    def recheck():
        require(github_main() == main == git(repo, "rev-parse", "HEAD")
                and not git(repo, "--no-optional-locks", "status", "--porcelain=v1", "--untracked-files=all"),
                "CODEX_MAIN_ADVANCED_OR_OWNER_REFRESH_REQUIRED")
        require(sha(read_file(owner_ledger)) == owner_sha, "CODEX_ORIGINAL_OWNER_LEDGER_CHANGED")

    recheck()
    git(repo, "merge-base", "--is-ancestor", SETTLEMENT_MAIN, main)
    parent = git(repo, "rev-parse", "HEAD^")
    pin = lambda name: pinned_blob(repo, main, name)
    compare_contract(repo, main, read_blob=pin)
    require(lookup_mechanism("yoga6_dev_code_supervisor", SIGNATURE) == MECHANISM,
            "CODEX_NEXT_TASK_RECOVERY_NOT_REGISTERED")
    require(lookup_mechanism("yoga6_dev_code_supervisor",
                             "CODEX_MODEL_EXITED_WITH_UNMERGED_SOURCE_ONLY_TEST")
            == "AUTOMATE_REVIEWED_RESULT_TO_PROTECTED_PR_AND_SETTLE_EXACT_HEAD",
            "CODEX_POSTWORKER_AUTONOMOUS_PROMOTION_NOT_REGISTERED")
    require(lookup_mechanism("yoga6_dev_code_supervisor",
                             "YOGA6_REVIEWED_QUEUE_EXHAUSTED_AFTER_PROTECTED_INTEGRATION")
            == "STAGE_DISTINCT_SOURCE_REVIEWED_G3_TASKS_WITH_VERIFIED_PROTECTED_REVIEW_ANCESTRY",
            "CODEX_REVIEWED_QUEUE_RECOVERY_NOT_REGISTERED")
    integrator = INTEGRATION / "verified_git_integration_v1.py"
    require(read_file(integrator) == pin("scripts/verified_git_integration_v1.py"),
            "CODEX_NATIVE_INTEGRATOR_REQUIRES_GUARDED_REFRESH")
    settlement = verify_native_settlement(integrator, repo, main)
    def protected_review_ancestor(base_sha):
        if not matches(SOURCE_SHA, base_sha):
            return False
        def ancestor(before, after):
            result = subprocess.run(["git", "merge-base", "--is-ancestor", before, after],
                cwd=repo, capture_output=True, timeout=30, check=False)
            return result.returncode == 0
        return (ancestor(SETTLEMENT_MAIN, base_sha) and ancestor(base_sha, parent))

    selenium_jobs = json.loads(pin("development_specs/approved_source_jobs_v1.json"))["jobs"]
    selenium_ids = {row["job_id"] for row in selenium_jobs}
    catalog, approvals, settlements = load_catalog(
        json.loads(pin(CATALOG)), json.loads(pin(APPROVALS)), selenium_ids)
    try:
        state.mkdir()
    except FileExistsError:
        require((state / LEDGER).is_file(), "CODEX_DISPATCH_LEDGER_MISSING_NO_RESET")
    require(state.resolve(strict=True) == state and not state.is_junction()
            and not (state / LEDGER).is_symlink(), "CODEX_DISPATCH_STORAGE_UNSAFE")
    with closing(sqlite3.connect(state / LEDGER, timeout=20)) as db:
        ledger = DispatchLedger(db)
        try:
            return select_and_dispatch(
                ledger=ledger, main=main, parent=parent, catalog=catalog, approvals=approvals,
                settlements=settlements, pin=pin, recheck=recheck, budget=native_budget,
                qa=lambda task: run_qa(repo, state, main, task),
                review=lambda approval: native_review(approval, settlement, pin),
                claim=lambda task_id, base: reserve_task(task_id=task_id, owner_pc=OWNER,
                                                        verified_main_sha=base, main_reader=github_main),
                prepare=lambda task: prepare_worktree(repo, state, main, task),
                launch=lambda task, worktree, started: launch_codex(task, worktree, started, state=state, main=main),
                observe_claim=observe_remote_claim, dry_run=dry_run,
                reviewed_ancestor=protected_review_ancestor,
                automatic=owner_discovery(repo, state, main, principal, selenium_ids),
                promote=lambda task, evidence, pinned_main: verify_or_prepare_pr(
                    repo, state, pinned_main, task, evidence))
        except (ContinuityHold, ContractViolation, OSError, ValueError, subprocess.SubprocessError) as exc:
            reason = str(exc) if isinstance(exc, (ContinuityHold, ContractViolation)) else type(exc).__name__
            status = "HELD_REVIEW" if reason.startswith(AUTOMATIC_HOLD_PREFIX) else "HELD"
            return ledger.checkpoint(outcome(status, main_sha=main, reason=reason))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--dispatch", action="store_true")
    opts = parser.parse_args()
    try:
        report = owner_cycle(OWNER_ROOT / "reviewed_next_task_v1", dry_run=opts.check)
    except (ContinuityHold, ContractViolation, OSError, ValueError, KeyError,
            sqlite3.Error, subprocess.SubprocessError) as exc:
        reason = str(exc) if isinstance(exc, (ContinuityHold, ContractViolation)) else type(exc).__name__
        report = outcome("HELD", reason=reason)
    print(json.dumps(report, sort_keys=True))
    return 2 if report["status"].startswith(("HELD", "MODEL_FAILED")) else 0


if __name__ == "__main__":
    raise SystemExit(main())
