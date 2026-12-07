"""Read the frontier's immutable recovery work and admit bounded V7.1 checks."""

from __future__ import annotations

import csv
from dataclasses import dataclass
import os
from pathlib import Path
import re
import socket
import stat
import subprocess

from .acceptance_completion_scheduler_v1 import _gate_matrix, verify_receipt_identity
from .development_acceptance_frontier_v1 import (
    HEX, KIND, MECHANISM, SIGNATURE, _acceptance, _original_campaign_identity,
    digest, read_json, require,
)
from .development_continuity_executor_v71 import SAFE_ACTIONS, require_recovery
from .development_persistent_selenium_author_v1 import MAX_CONTEXT, MAX_REPLY, validate_job
from .recovery_registry import lookup_mechanism

BRANCH = "work/yoga6-outcome-handoff-v6"
WORK_DIRECTORY = "academic_recovery_work_items_v1"
JOB_ID = re.compile(r"[a-z][a-z0-9_]{6,75}\Z")
WORK_FIELDS = {
    "schema_version", "classification", "academic_receipt_sha256",
    "protected_main_sha", "job_id", "original_reply_sha256",
    "independent_test_sha256", "independent_test", "target",
    "source_job_manifest_sha256", "new_model_send_authorized",
    "academic_acceptance_authorized", "provider_sends", "paid_api_requests",
    "student_publication_authorized",
}
UNKNOWN_SEND = {"SEND_CLAIMED_UNCERTAIN", "PROVIDER_SEND_UNCERTAIN_NO_REPLAY"}
ACTION = "verify_file_sha256"


class Hold(ValueError):
    def __init__(self, code: str, reason: str, next_action: str):
        super().__init__(reason)
        self.code = code
        self.next_action = next_action

    def as_record(self) -> dict:
        return {"code": self.code, "reason": str(self), "next_allowed_action": self.next_action}


def _command(*args: str) -> str:
    return subprocess.run(args, capture_output=True, text=True, check=True, timeout=15).stdout.strip()


def _git(repo: Path, *args: str) -> str:
    return _command("git", "-C", str(repo), *args)


def windows_sid() -> str:
    return next(csv.reader([_command("whoami.exe", "/user", "/fo", "csv", "/nh")]))[1]


def redirected(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


@dataclass(frozen=True)
class Checkout:
    repo: Path
    head: str
    owner_sid: str
    branch: str = BRANCH

    def observe(self) -> str:
        require(os.name == "nt" and socket.gethostname().upper() == "YOGA6",
                "Physical Windows YOGA6 required")
        require(re.fullmatch(r"S-1-5-21-(?:[0-9]+-){3}[0-9]+", self.owner_sid)
                and windows_sid() == self.owner_sid, "Windows execution owner SID differs")
        require(not redirected(self.repo)
                and Path(self.git("rev-parse", "--show-toplevel")).resolve() == self.repo.resolve()
                and self.git("branch", "--show-current") == self.branch,
                "Unexpected checkout or branch")
        head = self.git("rev-parse", "HEAD")
        require(re.fullmatch(r"[a-f0-9]{40}", self.head) and head == self.head,
                "Runtime checkout HEAD differs from exact admission")
        return head

    def git(self, *args: str) -> str:
        return _git(self.repo, *args)


@dataclass(frozen=True)
class Frontier:
    control: Path
    backlog: Path
    acceptance: Path
    originals: Path

    def roots(self) -> tuple[Path, ...]:
        return self.control, self.backlog, self.acceptance, self.originals

    def candidates(self) -> list[Path]:
        root = self.control / WORK_DIRECTORY
        try:
            mode = root.lstat().st_mode
        except FileNotFoundError:
            return []
        require(not redirected(root), "Frontier work directory is redirected")
        require(stat.S_ISDIR(mode), "Frontier work directory is invalid")
        candidates = []
        with os.scandir(root) as entries:
            for index, entry in enumerate(entries, 1):
                require(index <= 64, "Frontier directory exceeds the bounded inspection batch")
                if entry.name.lower().endswith(".json"):
                    candidates.append(root / entry.name)
                    require(len(candidates) <= 12, "Frontier queue exceeds the bounded handoff batch")
        return sorted(candidates)


def _under(root: Path, path: Path) -> Path:
    root, path = root.absolute(), path.absolute()
    require(path.is_relative_to(root) and path.resolve().is_relative_to(root.resolve())
            and all(not redirected(p) for p in (path, *path.parents) if p.is_relative_to(root)),
            "Original evidence escaped its attested directory or was redirected")
    return path


def _pinned_file(path: Path, size: int, expected: str, description: str) -> None:
    require(path.is_file() and 0 < path.stat().st_size <= size
            and digest(path.read_bytes()) == expected, description)


def original_git_metadata(originals: Path, job_repo: Path) -> Path:
    git_path = _under(job_repo, job_repo / ".git")
    if git_path.is_file():
        require(git_path.stat().st_size <= 4096, "Unbounded original worktree Git pointer")
        line = git_path.read_text(encoding="utf8").strip()
        require(line.startswith("gitdir: "), "Invalid original worktree Git pointer")
        metadata = _under(originals, (job_repo / line[8:]).resolve())
        relative_common = _under(metadata, metadata / "commondir")
        if relative_common.is_file():
            require(relative_common.stat().st_size <= 4096, "Unbounded original worktree common path")
            _under(originals, (metadata / relative_common.read_text(encoding="utf8").strip()).resolve())
    return git_path


def _receipt(frontier: Frontier, sha: str) -> tuple[dict, list]:
    candidates = sorted(frontier.acceptance.glob("*.json"))
    require(len(candidates) <= 64, "Too many scheduler receipts for bounded intake")
    for path in candidates:
        if not HEX.fullmatch(path.stem):
            continue
        try:
            path = _under(frontier.acceptance, path)
            matches = (path.is_file() and 0 < path.stat().st_size <= 2_000_000
                       and digest(path.read_bytes()) == sha)
        except (ValueError, OSError):
            continue
        if matches:
            receipt, observed = read_json(path, 2_000_000)
            require(observed == sha, "Original scheduler receipt changed during intake")
            verify_receipt_identity(receipt, filename=path.name, file_sha256=observed)
            metrics, gates = _acceptance(receipt)
            _original_campaign_identity(receipt)
            require(gates == _gate_matrix(receipt["actions"]),
                    "Stored gates disagree with the scheduler's independent evidence contract")
            return metrics, gates
    raise Hold("SCHEDULER_RECEIPT_REQUIRED", "Exact original scheduler receipt SHA is missing",
               "Supply the original completion scheduler receipt in the isolated acceptance root")


def _git_bound_sha(repo: Path, head: str, relative: str, limit: int) -> str | None:
    path = _under(repo, repo / relative)
    tracked = _git(repo, "ls-tree", head, "--", relative)
    if not tracked:
        require(not path.exists(), f"Untracked original input at exact HEAD: {relative}")
        return None
    require(re.fullmatch(r"100(?:644|755) blob [a-f0-9]{40}\t" + re.escape(relative), tracked)
            and path.is_file() and path.stat().st_size <= limit,
            f"Exact-head source unavailable: {relative}")
    committed = subprocess.run(
        ["git", "-C", str(repo), "cat-file", "blob", f"{head}:{relative}"],
        capture_output=True, check=True, timeout=15).stdout
    current = path.read_bytes()
    require(current in (committed, committed.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")),
            f"Source bytes changed from exact HEAD: {relative}")
    return digest(current)


def _registered_handler() -> None:
    require(ACTION in SAFE_ACTIONS and lookup_mechanism(KIND, SIGNATURE) == MECHANISM,
            "Frontier recovery or offline integrity handler is unregistered")
    require_recovery("IMMUTABLE_GLOBAL_OFFLINE_HANDOFF")
    require(lookup_mechanism("global_checkpoint_handoff", "V71_IMMUTABLE_INDEPENDENT_OFFLINE_HANDOFF")
            == "DISCOVER_SOURCE_PINNED_OFFLINE_PLANS_AFTER_LOCAL_BATCH",
            "Offline handoff recovery is unregistered")


def admit(*, frontier: Frontier, work_file: Path, checkout: Checkout,
          original_frontier_head: str | None = None, historical_export: Path | None = None) -> dict:
    """Re-attest the original inputs and form a two-step immutable offline plan."""
    checkout.observe()
    path = _under(frontier.control / WORK_DIRECTORY, work_file)
    ident = path.stem
    work, work_sha = read_json(path)
    require(JOB_ID.fullmatch(ident) and set(work) == WORK_FIELDS
            and work["job_id"] == ident and type(work["schema_version"]) is int
            and work["schema_version"] == 1
            and work["classification"] == "PINNED_UNSAFE_REPLY_NEEDS_NEW_TESTED_CODE"
            and all(work[k] is False for k in ("new_model_send_authorized",
                    "academic_acceptance_authorized", "student_publication_authorized"))
            and all(type(work[k]) is int and work[k] == 0
                    for k in ("provider_sends", "paid_api_requests"))
            and all(type(work[k]) is str and HEX.fullmatch(work[k])
                    for k in ("academic_receipt_sha256", "original_reply_sha256",
                              "independent_test_sha256", "source_job_manifest_sha256")),
            "Invalid original academic_recovery_work_items_v1 classification or pins")
    if original_frontier_head is not None:
        require(re.fullmatch(r"[a-f0-9]{40}", original_frontier_head) is not None,
                "Invalid separately attested original frontier revision")
        checkout.git("merge-base", "--is-ancestor", original_frontier_head, checkout.head)
    if work["protected_main_sha"] != (original_frontier_head or checkout.head):
        raise Hold("FRONTIER_HEAD_MISMATCH", "Original frontier HEAD differs from the admitted checkout",
                   "Re-attest the staged recovery at the exact observed source revision")

    inbox = _under(frontier.backlog, frontier.backlog / "inbox" / path.name)
    ledger = _under(frontier.backlog, frontier.backlog / "state" / ident / "coding_state.json")
    original, job_sha = read_json(inbox)
    reservation, reservation_sha = read_json(ledger)
    if reservation.get("status") in UNKNOWN_SEND:
        raise Hold("ORIGINAL_SEND_OUTCOME_UNKNOWN", "One possible original Selenium Send is unresolved",
                   "Reconcile only the original claim and saved result using the owning validator")
    require(original["job_id"] == ident and reservation.get("job_id") == ident
            and job_sha == work["source_job_manifest_sha256"] == reservation.get("job_sha256")
            and original["base_sha"] == reservation.get("base_sha")
            and reservation.get("status") == "UNSAFE_MODEL_REPLY_QUARANTINED"
            and all(type(reservation.get(k)) is int and reservation[k] == value
                    for k, value in (("model_claims", 1), ("model_sends", 1), ("paid_api_requests", 0)))
            and reservation.get("student_publication_authorized") is False,
            "Original one-Send reservation or source manifest changed")
    require(work["target"] == original["target"]
            and re.fullmatch(r"selenium_pipeline/[a-z][a-z0-9_]*\.py", original["target"])
            and re.fullmatch(r"tests/test_[a-z0-9_]+\.py", original["test"])
            and original["context_path"] == original["test"],
            "Original target or independent context is unsupported")
    declared_repo = Path(original["repo"])
    require(declared_repo.is_absolute()
            and Path(work["independent_test"]) == declared_repo / original["test"],
            "Staged work no longer names the original independent test path")
    job_repo = _under(frontier.originals, historical_export or declared_repo)
    test = _under(job_repo, job_repo / original["test"])
    _under(job_repo, job_repo / original["target"])
    original_git_metadata(frontier.originals, job_repo)
    test_sha = work["independent_test_sha256"]
    require(test_sha == original["test_sha256"], "Original independent test pin differs")
    _pinned_file(test, 11_999, test_sha, "Original independent test bytes changed")
    reply = _under(frontier.backlog, ledger.with_name("original_model_reply.txt"))
    reply_sha = work["original_reply_sha256"]
    require(reservation.get("model_reply_sha256") == reply_sha, "Original reply SHA differs")
    _pinned_file(reply, MAX_REPLY, reply_sha, "Original quarantined reply bytes changed")
    validate_job(root=frontier.backlog, file=inbox, historical_export=historical_export)
    require(_git_bound_sha(job_repo, original["base_sha"], original["test"], 11_999) == test_sha
            and _git_bound_sha(job_repo, original["base_sha"], original["target"], MAX_CONTEXT)
            == original["target_original_sha256"],
            "Original base does not bind the recorded independent test and source target")
    target_sha = _git_bound_sha(checkout.repo, checkout.head, original["target"], MAX_CONTEXT)
    metrics, gates = _receipt(frontier, work["academic_receipt_sha256"])
    _registered_handler()
    checkout.observe()

    tasks = [
        {"id": name, "workstream": "academic_recovery_source_integrity",
         "action": ACTION, "params": {"path": str(file), "sha256": sha},
         "depends_on": deps, "max_attempts": 1, "authorized": True}
        for name, file, sha, deps in (
            ("independent_test_pin", test, test_sha, []),
            ("quarantined_reply_pin", reply, reply_sha, ["independent_test_pin"]),
        )
    ]
    return {
        "fingerprint": digest(f"{job_sha}:{test_sha}:{reply_sha}".encode("ascii")),
        "work_sha256": work_sha, "reservation_sha256": reservation_sha,
        "scheduler_receipt_sha256": work["academic_receipt_sha256"],
        "original_base_sha": original["base_sha"], "checkout_target_sha256": target_sha,
        "original_model_claims": 1, "original_possible_sends": 1,
        "original_g3_send_budget": {"cap": metrics["g3_original_send_cap"],
                                   "reserved": metrics["g3_original_sends_reserved"]},
        # Use the scheduler's evidence obligations. Updating the V5 cursor
        # still requires the actual original queue and owning review validator.
        "scheduler_evidence_obligations": [
            {"gate_id": gate["gate_id"], "next_action": gate["next_action"],
             "status": (gate["status"] if not gate["accepted"]
                        else "OWNING_EVIDENCE_REVALIDATION_REQUIRED")}
            for gate in gates if gate["gate_id"] != "G3_ORIGINAL_VIDEO_PAGE_TECHNICAL"
        ],
        "plan": {"schema_version": 1, "project": "MicroGen_AI_Web", "tasks": tasks},
    }
