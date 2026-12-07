"""Read the *current* Yoga6 code-development ledger without mutating it.

The original run-13 Yoga6 owner JSON is immutable and keeps reporting HELD.
It cannot describe independent later source-development PRs or a verified
exhausted source-only technical scope. This source-only witness never equates
GitHub code integration with G2/G3 academic acceptance. No provider sends,
claims, GitHub writes, subprocesses or mutable SQLite transactions.
"""
from __future__ import annotations

import hashlib
import json
from contextlib import closing
from pathlib import Path
import re
import sqlite3


LEDGER_DIR = "reviewed_next_task_v1"
LEDGER_NAME = "reviewed_codex_dispatch_v1.sqlite3"
SAFE = frozenset({
    "VERIFIED_TECHNICAL_SCOPE_EXHAUSTED",
    "INTEGRATED",
    "DRY_RUN_ELIGIBLE",
    "POSTWORKER_PROMOTION_PENDING",
    "PROCESS_STARTED",
    "MODEL_EXITED",
    "MODEL_FAILED",
    "MODEL_FAILED_OR_UNCERTAIN_NO_REPLAY",
    "MODEL_INTENT",
    "CLAIM_INTENT",
    "REMOTE_TASK_CLAIM_VERIFIED",
    "DRY_RUN_SETTLEMENT_READY",
    "DRY_RUN_POSTWORKER_RECONCILIATION_REQUIRED",
    "WAIT_FRESH_APPROVED_TASK",
    "HELD_REVIEW",
    "HELD",
    "HELD_CODEX_TASK_QA",
    "HELD_CODEX_APPROVED_TASKS_QA_UNACCEPTED",
    "HELD_CLAIM_NO_REPLAY",
    "HELD_TASK_RECONCILIATION",
})
HEX40 = re.compile("[a-f0-9]{40}\\Z")
HEX64 = re.compile("[a-f0-9]{64}\\Z")


class DispatchEvidenceHold(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise DispatchEvidenceHold(message)


def read_live_dispatch(root: Path, main_sha: str):
    """A current-main, hash-verified terminal checkpoint or no current data.

    A missing or historical checkpoint is not a new blocker. An altered
    checkpoint *is* a blocker, not an excuse to accept old owner status.
    """
    require(type(main_sha) is str and HEX40.fullmatch(main_sha),
            "CURRENT_MAIN_IDENTITY_MISSING")
    root = Path(root)
    ledger = root / LEDGER_DIR / LEDGER_NAME
    if not ledger.exists() and not ledger.is_symlink():
        return None
    require(ledger.is_file() and not ledger.is_symlink()
            and not ledger.parent.is_symlink() and not ledger.parent.is_junction()
            and 0 < ledger.stat().st_size <= 50_000_000,
            "LIVE_CODE_JOURNAL_MISSING_OR_UNSAFE")
    try:
        with closing(sqlite3.connect(ledger.absolute().as_uri() + "?mode=ro",
                                     uri=True, timeout=12)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            has_tip = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                                 "AND name='checkpoint_tip'").fetchone()
            tip = (db.execute("SELECT sha256 FROM checkpoint_tip WHERE slot=1").fetchone()
                   if has_tip else None)
            if tip is None:
                row = db.execute("SELECT sha256,evidence FROM checkpoints "
                                 "ORDER BY rowid DESC LIMIT 1").fetchone()
            else:
                row = db.execute("SELECT sha256,evidence FROM checkpoints WHERE sha256=?", tip).fetchone()
                require(row is not None, "LIVE_CODE_JOURNAL_TIP_DANGLING")
            return _verify_row(db, row, main_sha)
    except sqlite3.Error as exc:
        raise DispatchEvidenceHold("LIVE_CODE_JOURNAL_UNREADABLE") from exc


def _verify_row(db, row, main_sha):
    if row is None:
        return None
    claimed, data = row
    require(type(claimed) is str and HEX64.fullmatch(claimed)
            and type(data) is bytes and 0 < len(data) < 1_000_000
            and hashlib.sha256(data).hexdigest() == claimed,
            "LIVE_CODE_JOURNAL_RECEIPT_HASH_CHANGED")
    try:
        receipt = json.loads(data.decode("utf8"))
    except (UnicodeError, ValueError) as exc:
        raise DispatchEvidenceHold("LIVE_CODE_JOURNAL_RECEIPT_INVALID") from exc
    require(type(receipt) is dict and type(receipt.get("status")) is str
            and receipt["status"] in SAFE
            and receipt.get("student_publication_authorized") is False
            and receipt.get("academic_progress") is False,
            "LIVE_CODE_JOURNAL_UNAUTHORIZED_STATUS")
    # The owner may have advanced to new GitHub main between native runs.
    # Historical checkpoint must never count as fresh engineering progress.
    if receipt.get("main_sha") != main_sha:
        return None
    result = {
        "status": receipt["status"],
        "main_sha": main_sha,
        "evidence_sha256": claimed,
        "academic_progress": False,
        "student_publication_authorized": False,
    }
    task = receipt.get("task_id")
    if task is not None:
        require(type(task) is str and task.startswith("codex-")
                and len(task) <= 65,
                "LIVE_CODE_TASK_ID_INVALID")
        result["task_id"] = task
    if "worker_start_sha256" in receipt or receipt["status"] == "PROCESS_STARTED":
        start_sha = receipt.get("worker_start_sha256", claimed)
        require(type(start_sha) is str and HEX64.fullmatch(start_sha), "LIVE_WORKER_START_HASH_INVALID")
        start = db.execute("SELECT evidence FROM checkpoints WHERE sha256=?", (start_sha,)).fetchone()
        require(start is not None and hashlib.sha256(start[0]).hexdigest() == start_sha,
                "LIVE_WORKER_START_HASH_CHANGED")
        proof = json.loads(start[0])
        require(proof.get("status") == "PROCESS_STARTED" and task is not None
                and all(proof.get(key) == receipt.get(key) for key in (
                    "task_id", "main_sha", "worktree", "claim_ref", "task_sha256", "approval_sha256"))
                and type(proof.get("pid")) is int and proof["pid"] > 0,
                "LIVE_WORKER_START_DOES_NOT_MATCH_CLAIM")
        result["worker_start"] = {"pid": proof["pid"], "receipt_sha256": start_sha}
    if receipt["status"] == "INTEGRATED":
        require("task_id" in result, "INTEGRATED_TASK_ID_MISSING")
        task_row = db.execute("SELECT target, phase FROM tasks WHERE id=?",
                              (result["task_id"],)).fetchone()
        require(task_row is not None and task_row[1] == "INTEGRATED"
                and type(task_row[0]) is str and re.fullmatch(
                    r"(?:tests/test_[a-z0-9_]+|selenium_pipeline/[a-z][a-z0-9_]+)\.py",
                    task_row[0]),
                "UNATTESTED_SOURCE_INTEGRATION_TARGET")
        result["target"] = task_row[0]
    if receipt["status"] == "VERIFIED_TECHNICAL_SCOPE_EXHAUSTED":
        result["technical_scope_verified"] = (
            receipt.get("reason") == "NO_INDEPENDENTLY_VERIFIED_UNTESTED_SOURCE_GAP"
            and receipt.get("next_dependency") == "NEW_REVIEWED_REQUIREMENT_OR_G2G3_ACCEPTANCE_EVIDENCE"
            and receipt.get("model_send_authorized") is False
            and "candidate_id" in receipt and receipt["candidate_id"] is None
            and task is None
        )
    if receipt["status"].startswith("HELD"):
        reason = receipt.get("reason")
        require(reason is None or (type(reason) is str and len(reason) <= 255),
                "LIVE_CODE_HOLD_REASON_INVALID")
        result["reason"] = reason
    return result
