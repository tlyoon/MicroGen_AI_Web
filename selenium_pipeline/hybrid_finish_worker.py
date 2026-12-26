"""Detached native Python finish queue & worker for MicroGen_AI_Web.

Policy ID: MICROGEN_PORTABLE_WINDOWS_MULTI_PC_QUOTA_V1

Decouples all deterministic post-authoring Python stages (preflight, stage-tts,
Gemini TTS API, Two-Tier TTS fidelity QA + repair, automatic pause selection,
FFmpeg composition, voice consistency, midpoint seek audit, release packaging,
SHA-256 Drive publishing, and claim completion) from the Antigravity agent
process tree.

Once Antigravity finishes authoring ``storyboard_authored.json`` + ``slides.tex``
and visually inspects ``slides.pdf``, it enqueues an immutable job receipt into
``%LOCALAPPDATA%\\Microvid\\work\\finish_queue\\pending\\`` and moves on (or
halts safely on a 5-hour/daily/weekly quota window). A standalone background
worker drains the queue with zero Antigravity quota consumption and active
``ClaimLease`` heartbeats.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from typing import Any, Callable
import uuid

from .multi_pc_coordinator import SubchapterClaimCoordinator, is_subchapter_published
from .windows_bootstrap import (
    POLICY_ID,
    microvid_finish_queue_dir,
    safe_slug,
    subchapter_workspace_dir,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
FINISH_JOB_SCHEMA_VERSION = 1
FINISH_JOB_KIND = "MICROGEN_FINISH_JOB_V1"
DEFAULT_POLL_INTERVAL_S = 15.0
DEFAULT_MAX_ATTEMPTS = 2
DEFAULT_RETRY_BACKOFF_S = 60.0
DEFAULT_STALE_RUNNING_S = 1800.0

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259


class WorkerLockBusyError(RuntimeError):
    """Raised when another live finish worker already holds the queue lock."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def is_pid_alive(pid: int) -> bool:
    """Return True if ``pid`` refers to a live OS process on Windows or POSIX."""
    try:
        pid_int = int(pid)
    except (TypeError, ValueError):
        return False
    if pid_int <= 0:
        return False

    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid_int)
        if not handle:
            return False
        try:
            exit_code = wintypes.DWORD(0)
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return exit_code.value == _STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)

    try:
        os.kill(pid_int, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _queue_dirs(queue_dir: Path) -> dict[str, Path]:
    root = Path(queue_dir).expanduser().resolve()
    dirs = {
        "root": root,
        "pending": root / "pending",
        "running": root / "running",
        "completed": root / "completed",
        "failed": root / "failed",
    }
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    return dirs


def _resolve_subchapter_workspace(
    source_root: Path,
    subchapter: str,
    workspace: Path | None = None,
) -> tuple[Path, Path, Path]:
    root = Path(source_root).expanduser().resolve()
    ch = subchapter.split(".", 1)[0]
    source_dir = root / ch / subchapter
    ws = (
        Path(workspace).expanduser().resolve()
        if workspace is not None
        else subchapter_workspace_dir(root, subchapter, create=False)
    )
    return root, source_dir, ws


def compute_finish_content_fingerprint(ws: Path) -> str:
    """Compute a deterministic SHA-256 over the plan and authored part artifacts."""
    plan_path = ws / "lesson_plan.json"
    if not plan_path.is_file():
        raise FileNotFoundError(f"Missing lesson_plan.json in workspace: {ws}")
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    parts = plan.get("parts") or []
    if not parts:
        raise ValueError(f"lesson_plan.json contains no parts in workspace: {ws}")

    h = hashlib.sha256()
    h.update(b"lesson_plan.json\0")
    h.update(plan_path.read_bytes())
    for part in sorted(parts, key=lambda p: str(p.get("part_id", ""))):
        pid = str(part["part_id"])
        pdir = ws / "parts" / pid
        for rel in ("storyboard_authored.json", "slides.tex"):
            fpath = pdir / rel
            if not fpath.is_file():
                raise FileNotFoundError(f"Missing required authored artifact: {fpath}")
            h.update(f"\0{pid}/{rel}\0".encode("utf-8"))
            h.update(fpath.read_bytes())
    return h.hexdigest()


class FinishWorkerLock:
    """Single-instance, live-PID-guarded lock for a finish queue directory."""

    def __init__(
        self,
        queue_dir: Path,
        *,
        pid_alive_fn: Callable[[int], bool] | None = None,
    ) -> None:
        self.dirs = _queue_dirs(queue_dir)
        self.lock_path = self.dirs["root"] / "worker.lock.json"
        self.host = socket.gethostname()
        self.pid = os.getpid()
        self.token = uuid.uuid4().hex[:12]
        self._pid_alive = pid_alive_fn or is_pid_alive
        self._acquired = False

    def acquire(self) -> FinishWorkerLock:
        existing = _read_json(self.lock_path)
        if existing:
            ex_host = str(existing.get("host", ""))
            ex_pid = int(existing.get("pid", 0) or 0)
            if ex_host == self.host and ex_pid != self.pid and self._pid_alive(ex_pid):
                raise WorkerLockBusyError(
                    f"Finish worker already running on host={ex_host} pid={ex_pid}"
                )
        payload = {
            "policy_id": POLICY_ID,
            "host": self.host,
            "pid": self.pid,
            "token": self.token,
            "started_utc": _utc_now(),
            "heartbeat_epoch": time.time(),
            "heartbeat_utc": _utc_now(),
        }
        _atomic_write_json(self.lock_path, payload)
        # Re-read to reduce race risk across simultaneous starters.
        confirm = _read_json(self.lock_path)
        if not confirm or confirm.get("token") != self.token:
            raise WorkerLockBusyError("Lost finish worker lock acquisition race")
        self._acquired = True
        return self

    def heartbeat(self) -> None:
        if not self._acquired:
            return
        existing = _read_json(self.lock_path) or {}
        if existing.get("token") != self.token:
            return
        existing["heartbeat_epoch"] = time.time()
        existing["heartbeat_utc"] = _utc_now()
        _atomic_write_json(self.lock_path, existing)

    def release(self) -> None:
        if not self._acquired:
            return
        existing = _read_json(self.lock_path)
        if existing and existing.get("token") == self.token:
            try:
                self.lock_path.unlink(missing_ok=True)
            except OSError:
                pass
        self._acquired = False

    def __enter__(self) -> FinishWorkerLock:
        return self.acquire()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()


def _write_worker_heartbeat(
    queue_dir: Path,
    *,
    state: str,
    current_job_id: str | None = None,
    processed_count: int = 0,
) -> None:
    dirs = _queue_dirs(queue_dir)
    _atomic_write_json(
        dirs["root"] / "worker_heartbeat.json",
        {
            "policy_id": POLICY_ID,
            "host": socket.gethostname(),
            "pid": os.getpid(),
            "state": state,
            "current_job_id": current_job_id,
            "processed_count": processed_count,
            "updated_utc": _utc_now(),
            "updated_epoch": time.time(),
        },
    )


def enqueue_finish_job(
    *,
    source_root: Path,
    subchapter: str,
    domain: str = "physics",
    workspace: Path | None = None,
    coord_dir: Path | None = None,
    queue_dir: Path | None = None,
    qa_mode: str = "two_tier",
    spot_check_rate: float = 0.075,
    thinking_level: str = "low",
    local_asr_model: str = "small.en",
    pause_after_ms: str = "auto",
    archive_dir_name: str | None = None,
    complete_claim: bool = True,
    run_preflight: bool = True,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
) -> dict[str, Any]:
    """Validate authored subchapter artifacts and enqueue an immutable finish job."""
    qdir = Path(queue_dir).expanduser().resolve() if queue_dir is not None else microvid_finish_queue_dir()
    dirs = _queue_dirs(qdir)
    root, source_dir, ws = _resolve_subchapter_workspace(source_root, subchapter, workspace=workspace)

    published, receipt_status = is_subchapter_published(source_dir)
    if published:
        return {
            "status": "ALREADY_PUBLISHED",
            "policy_id": POLICY_ID,
            "subchapter": subchapter,
            "source_dir": str(source_dir),
            "receipt_status": receipt_status,
        }

    # Verify required authored files and compute content fingerprint before queuing.
    content_fingerprint = compute_finish_content_fingerprint(ws)

    if run_preflight:
        from .hybrid_runner import cmd_preflight

        cmd_preflight(
            source_root=root,
            subchapter=subchapter,
            domain=domain,
            workspace=ws,
        )

    job_id = f"{safe_slug(root.name)}__{safe_slug(subchapter)}"
    pending_path = dirs["pending"] / f"{job_id}.job.json"
    running_path = dirs["running"] / f"{job_id}.job.json"

    for existing_state, existing_path in (("running", running_path), ("pending", pending_path)):
        if existing_path.is_file():
            existing = _read_json(existing_path)
            if existing and existing.get("content_fingerprint") == content_fingerprint:
                return {
                    "status": "ALREADY_QUEUED",
                    "policy_id": POLICY_ID,
                    "job_id": job_id,
                    "queue_state": existing_state,
                    "job_path": str(existing_path),
                    "content_fingerprint": content_fingerprint,
                }

    now_epoch = time.time()
    job_payload: dict[str, Any] = {
        "schema_version": FINISH_JOB_SCHEMA_VERSION,
        "kind": FINISH_JOB_KIND,
        "policy_id": POLICY_ID,
        "job_id": job_id,
        "book": root.name,
        "source_root": str(root),
        "subchapter": subchapter,
        "domain": domain,
        "workspace": str(ws),
        "coord_dir": str(Path(coord_dir).expanduser().resolve()) if coord_dir is not None else None,
        "qa_mode": qa_mode,
        "spot_check_rate": float(spot_check_rate),
        "thinking_level": thinking_level,
        "local_asr_model": local_asr_model,
        "pause_after_ms": str(pause_after_ms),
        "archive_dir_name": archive_dir_name,
        "complete_claim": bool(complete_claim),
        "content_fingerprint": content_fingerprint,
        "enqueued_host": socket.gethostname(),
        "enqueued_utc": _utc_now(),
        "enqueued_epoch": now_epoch,
        "not_before_epoch": now_epoch,
        "attempts": 0,
        "max_attempts": max(1, int(max_attempts)),
    }
    _atomic_write_json(pending_path, job_payload)

    if complete_claim:
        coord = SubchapterClaimCoordinator(coord_dir=coord_dir, source_root=root)
        coord.update_claim_metadata(
            root,
            subchapter,
            stage="finish_queued",
            state="finish_queued",
            extra={"finish_job_id": job_id, "workspace": str(ws)},
        )

    return {
        "status": "ENQUEUED",
        "policy_id": POLICY_ID,
        "job_id": job_id,
        "job_path": str(pending_path),
        "queue_dir": str(qdir),
        "content_fingerprint": content_fingerprint,
    }


def reclaim_stale_running_jobs(
    queue_dir: Path,
    *,
    stale_s: float = DEFAULT_STALE_RUNNING_S,
    now_epoch: float | None = None,
    pid_alive_fn: Callable[[int], bool] | None = None,
) -> list[dict[str, Any]]:
    """Recover running jobs whose owning worker died or stopped heartbeating."""
    dirs = _queue_dirs(queue_dir)
    now_ts = time.time() if now_epoch is None else float(now_epoch)
    alive = pid_alive_fn or is_pid_alive
    cur_host = socket.gethostname()
    reclaimed: list[dict[str, Any]] = []

    for rpath in sorted(dirs["running"].glob("*.job.json")):
        job = _read_json(rpath)
        if not job:
            continue
        job_host = str(job.get("host", ""))
        worker_pid = int(job.get("worker_pid", 0) or 0)
        hb_epoch = float(job.get("heartbeat_epoch", job.get("started_epoch", 0.0)) or 0.0)
        dead_local = job_host == cur_host and not alive(worker_pid)
        stale_hb = (now_ts - hb_epoch) > float(stale_s)
        if not (dead_local or stale_hb):
            continue

        job_id = str(job.get("job_id", rpath.stem))
        attempts = int(job.get("attempts", 0) or 0)
        max_attempts = int(job.get("max_attempts", DEFAULT_MAX_ATTEMPTS) or DEFAULT_MAX_ATTEMPTS)
        reason = "DEAD_WORKER_PID" if dead_local else "STALE_HEARTBEAT"

        if attempts < max_attempts:
            job["recovered_from_crash_utc"] = _utc_now()
            job["recovery_reason"] = reason
            job["not_before_epoch"] = now_ts
            job.pop("worker_pid", None)
            dst = dirs["pending"] / f"{job_id}.job.json"
            _atomic_write_json(dst, job)
            rpath.unlink(missing_ok=True)
            reclaimed.append({"job_id": job_id, "action": "REQUEUED", "reason": reason, "attempts": attempts})
        else:
            job["failed_utc"] = _utc_now()
            job["failure_reason"] = "STALE_WORKER_MAX_ATTEMPTS_EXCEEDED"
            job["recovery_reason"] = reason
            dst = dirs["failed"] / f"{job_id}__{_utc_stamp()}.failed.json"
            _atomic_write_json(dst, job)
            rpath.unlink(missing_ok=True)
            reclaimed.append({"job_id": job_id, "action": "FAILED", "reason": reason, "attempts": attempts})

    return reclaimed


def _default_finish_runner(job: dict[str, Any]) -> dict[str, Any]:
    from .hybrid_runner import cmd_finish

    return cmd_finish(
        source_root=Path(job["source_root"]),
        subchapter=str(job["subchapter"]),
        domain=str(job.get("domain", "physics")),
        workspace=Path(job["workspace"]) if job.get("workspace") else None,
        coord_dir=Path(job["coord_dir"]) if job.get("coord_dir") else None,
        qa_mode=str(job.get("qa_mode", "two_tier")),
        spot_check_rate=float(job.get("spot_check_rate", 0.075)),
        thinking_level=str(job.get("thinking_level", "low")),
        local_asr_model=str(job.get("local_asr_model", "small.en")),
        pause_after_ms=str(job.get("pause_after_ms", "auto")),
        archive_dir_name=job.get("archive_dir_name"),
        complete_claim=bool(job.get("complete_claim", True)),
    )


def process_one_job(
    queue_dir: Path,
    *,
    runner_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    now_epoch: float | None = None,
    retry_backoff_s: float = DEFAULT_RETRY_BACKOFF_S,
    stale_s: float = DEFAULT_STALE_RUNNING_S,
    pid_alive_fn: Callable[[int], bool] | None = None,
) -> dict[str, Any] | None:
    """Claim and run the oldest eligible pending finish job, or return None."""
    dirs = _queue_dirs(queue_dir)
    now_ts = time.time() if now_epoch is None else float(now_epoch)
    reclaim_stale_running_jobs(
        dirs["root"],
        stale_s=stale_s,
        now_epoch=now_ts,
        pid_alive_fn=pid_alive_fn,
    )

    candidates: list[tuple[float, Path, dict[str, Any]]] = []
    for path in sorted(dirs["pending"].glob("*.job.json")):
        job = _read_json(path)
        if not job:
            continue
        not_before = float(job.get("not_before_epoch", 0.0) or 0.0)
        if not_before <= now_ts:
            enq_epoch = float(job.get("enqueued_epoch", 0.0) or 0.0)
            candidates.append((enq_epoch, path, job))
    if not candidates:
        return None

    candidates.sort(key=lambda item: (item[0], item[1].name))
    _, pending_path, job = candidates[0]
    job_id = str(job.get("job_id", pending_path.stem))
    running_path = dirs["running"] / f"{job_id}.job.json"

    running_job = dict(job)
    running_job["host"] = socket.gethostname()
    running_job["worker_pid"] = os.getpid()
    running_job["started_utc"] = _utc_now()
    running_job["started_epoch"] = now_ts
    running_job["heartbeat_epoch"] = now_ts
    running_job["heartbeat_utc"] = _utc_now()
    running_job["attempts"] = int(job.get("attempts", 0) or 0) + 1

    _atomic_write_json(running_path, running_job)
    pending_path.unlink(missing_ok=True)
    _write_worker_heartbeat(dirs["root"], state="running", current_job_id=job_id)

    exec_fn = runner_fn or _default_finish_runner
    try:
        result = exec_fn(running_job)
    except Exception as exc:
        err_msg = f"{type(exc).__name__}: {exc}"
        attempts = int(running_job["attempts"])
        max_attempts = int(running_job.get("max_attempts", DEFAULT_MAX_ATTEMPTS) or DEFAULT_MAX_ATTEMPTS)
        running_job["last_error"] = err_msg[-4000:]
        running_job["last_failed_utc"] = _utc_now()
        running_job.pop("worker_pid", None)
        if attempts < max_attempts:
            running_job["not_before_epoch"] = time.time() + max(0.0, float(retry_backoff_s))
            _atomic_write_json(pending_path, running_job)
            running_path.unlink(missing_ok=True)
            return {
                "status": "RETRY_SCHEDULED",
                "job_id": job_id,
                "attempts": attempts,
                "max_attempts": max_attempts,
                "error": err_msg,
                "pending_path": str(pending_path),
            }
        failed_path = dirs["failed"] / f"{job_id}__{_utc_stamp()}.failed.json"
        running_job["failed_utc"] = _utc_now()
        running_job["failure_reason"] = "MAX_ATTEMPTS_EXCEEDED"
        _atomic_write_json(failed_path, running_job)
        running_path.unlink(missing_ok=True)
        return {
            "status": "FAILED",
            "job_id": job_id,
            "attempts": attempts,
            "max_attempts": max_attempts,
            "error": err_msg,
            "failed_path": str(failed_path),
        }

    done_path = dirs["completed"] / f"{job_id}__{_utc_stamp()}.done.json"
    done_payload = {
        "schema_version": FINISH_JOB_SCHEMA_VERSION,
        "kind": FINISH_JOB_KIND,
        "job_id": job_id,
        "subchapter": running_job.get("subchapter"),
        "source_root": running_job.get("source_root"),
        "attempts": running_job["attempts"],
        "completed_utc": _utc_now(),
        "host": socket.gethostname(),
        "result": result,
    }
    _atomic_write_json(done_path, done_payload)
    running_path.unlink(missing_ok=True)
    return {
        "status": "COMPLETED",
        "job_id": job_id,
        "done_path": str(done_path),
        "result": result,
    }


def drain_finish_queue(
    queue_dir: Path,
    *,
    max_jobs: int | None = None,
    runner_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    retry_backoff_s: float = DEFAULT_RETRY_BACKOFF_S,
    stale_s: float = DEFAULT_STALE_RUNNING_S,
    pid_alive_fn: Callable[[int], bool] | None = None,
) -> dict[str, Any]:
    """Drain all eligible pending finish jobs under a single-instance worker lock."""
    dirs = _queue_dirs(queue_dir)
    lock = FinishWorkerLock(dirs["root"], pid_alive_fn=pid_alive_fn)
    try:
        lock.acquire()
    except WorkerLockBusyError as exc:
        return {"status": "WORKER_ALREADY_RUNNING", "detail": str(exc), "queue_dir": str(dirs["root"])}

    results: list[dict[str, Any]] = []
    try:
        while max_jobs is None or len(results) < max_jobs:
            lock.heartbeat()
            outcome = process_one_job(
                dirs["root"],
                runner_fn=runner_fn,
                retry_backoff_s=retry_backoff_s,
                stale_s=stale_s,
                pid_alive_fn=pid_alive_fn,
            )
            if outcome is None:
                break
            results.append(outcome)
            _write_worker_heartbeat(dirs["root"], state="idle", processed_count=len(results))
        _write_worker_heartbeat(dirs["root"], state="stopped", processed_count=len(results))
    finally:
        lock.release()

    return {
        "status": "DRAIN_COMPLETE",
        "policy_id": POLICY_ID,
        "queue_dir": str(dirs["root"]),
        "processed_count": len(results),
        "results": results,
    }


def watch_finish_queue(
    queue_dir: Path,
    *,
    poll_interval_s: float = DEFAULT_POLL_INTERVAL_S,
    idle_exit_s: float | None = None,
    max_iterations: int | None = None,
    runner_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    retry_backoff_s: float = DEFAULT_RETRY_BACKOFF_S,
    stale_s: float = DEFAULT_STALE_RUNNING_S,
    pid_alive_fn: Callable[[int], bool] | None = None,
) -> dict[str, Any]:
    """Poll and drain the finish queue until idle timeout or max_iterations."""
    dirs = _queue_dirs(queue_dir)
    lock = FinishWorkerLock(dirs["root"], pid_alive_fn=pid_alive_fn)
    try:
        lock.acquire()
    except WorkerLockBusyError as exc:
        return {"status": "WORKER_ALREADY_RUNNING", "detail": str(exc), "queue_dir": str(dirs["root"])}

    results: list[dict[str, Any]] = []
    iterations = 0
    last_work_ts = time.time()
    try:
        while max_iterations is None or iterations < max_iterations:
            iterations += 1
            lock.heartbeat()
            outcome = process_one_job(
                dirs["root"],
                runner_fn=runner_fn,
                retry_backoff_s=retry_backoff_s,
                stale_s=stale_s,
                pid_alive_fn=pid_alive_fn,
            )
            if outcome is not None:
                results.append(outcome)
                last_work_ts = time.time()
                _write_worker_heartbeat(dirs["root"], state="idle", processed_count=len(results))
                continue

            _write_worker_heartbeat(dirs["root"], state="idle", processed_count=len(results))
            if idle_exit_s is not None and (time.time() - last_work_ts) >= float(idle_exit_s):
                break
            if max_iterations is not None and iterations >= max_iterations:
                break
            time.sleep(max(0.1, float(poll_interval_s)))
        _write_worker_heartbeat(dirs["root"], state="stopped", processed_count=len(results))
    finally:
        lock.release()

    return {
        "status": "WATCH_STOPPED",
        "policy_id": POLICY_ID,
        "queue_dir": str(dirs["root"]),
        "iterations": iterations,
        "processed_count": len(results),
        "results": results,
    }


def _active_worker_pid(queue_dir: Path, *, pid_alive_fn: Callable[[int], bool] | None = None) -> int | None:
    lock_path = Path(queue_dir).expanduser().resolve() / "worker.lock.json"
    data = _read_json(lock_path)
    if not data:
        return None
    if str(data.get("host", "")) != socket.gethostname():
        return None
    pid = int(data.get("pid", 0) or 0)
    alive = pid_alive_fn or is_pid_alive
    return pid if alive(pid) else None


def spawn_detached_finish_worker(
    queue_dir: Path,
    *,
    python_exe: Path | None = None,
    poll_interval_s: float = DEFAULT_POLL_INTERVAL_S,
    idle_exit_s: float | None = 1800.0,
    pid_alive_fn: Callable[[int], bool] | None = None,
) -> dict[str, Any]:
    """Launch a detached finish worker process outside Antigravity's process tree."""
    dirs = _queue_dirs(queue_dir)
    existing_pid = _active_worker_pid(dirs["root"], pid_alive_fn=pid_alive_fn)
    if existing_pid is not None:
        return {
            "status": "ALREADY_RUNNING",
            "policy_id": POLICY_ID,
            "pid": existing_pid,
            "queue_dir": str(dirs["root"]),
        }

    py = str(Path(python_exe).expanduser().resolve()) if python_exe else sys.executable
    cmd = [
        py,
        "-m",
        "selenium_pipeline.hybrid_finish_worker",
        "watch",
        "--queue-dir",
        str(dirs["root"]),
        "--poll-interval",
        str(poll_interval_s),
    ]
    if idle_exit_s is not None:
        cmd.extend(["--idle-exit", str(idle_exit_s)])

    log_path = dirs["root"] / "worker.log"
    creationflags = 0
    popen_kwargs: dict[str, Any] = {
        "cwd": str(REPO_ROOT),
        "stdin": subprocess.DEVNULL,
        "close_fds": True,
    }
    if sys.platform == "win32":
        creationflags = (
            getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        )
        popen_kwargs["creationflags"] = creationflags
    else:
        popen_kwargs["start_new_session"] = True

    with open(log_path, "ab") as log_f:
        proc = subprocess.Popen(cmd, stdout=log_f, stderr=subprocess.STDOUT, **popen_kwargs)

    return {
        "status": "SPAWNED",
        "policy_id": POLICY_ID,
        "pid": proc.pid,
        "queue_dir": str(dirs["root"]),
        "log_path": str(log_path),
        "command": cmd,
    }


def finish_queue_status(
    queue_dir: Path,
    *,
    pid_alive_fn: Callable[[int], bool] | None = None,
) -> dict[str, Any]:
    """Return live status summary for the detached finish queue."""
    dirs = _queue_dirs(queue_dir)
    worker_pid = _active_worker_pid(dirs["root"], pid_alive_fn=pid_alive_fn)

    def _collect(folder: Path) -> list[str]:
        ids: list[str] = []
        for p in sorted(folder.glob("*.json")):
            data = _read_json(p)
            ids.append(str(data.get("job_id", p.stem)) if data else p.stem)
        return ids

    pending = _collect(dirs["pending"])
    running = _collect(dirs["running"])
    completed = _collect(dirs["completed"])
    failed = _collect(dirs["failed"])
    return {
        "policy_id": POLICY_ID,
        "queue_dir": str(dirs["root"]),
        "worker_running": worker_pid is not None,
        "worker_pid": worker_pid,
        "pending_count": len(pending),
        "running_count": len(running),
        "completed_count": len(completed),
        "failed_count": len(failed),
        "pending": pending,
        "running": running,
        "completed": completed,
        "failed": failed,
        "heartbeat": _read_json(dirs["root"] / "worker_heartbeat.json"),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Detached native Python finish queue & worker for MAW Hybrid Default Mode"
    )
    ap.add_argument("action", choices=("enqueue", "drain", "watch", "spawn", "status"))
    ap.add_argument("--queue-dir", type=Path, default=None)
    ap.add_argument("--source-root", type=Path, default=None)
    ap.add_argument("--subchapter", default=None)
    ap.add_argument("--domain", default="physics")
    ap.add_argument("--workspace", type=Path, default=None)
    ap.add_argument("--coord-dir", type=Path, default=None)
    ap.add_argument("--qa-mode", choices=("two_tier", "full_gemini"), default="two_tier")
    ap.add_argument("--spot-check-rate", type=float, default=0.075)
    ap.add_argument("--thinking-level", choices=("low", "medium", "high"), default="low")
    ap.add_argument("--local-asr-model", default="small.en")
    ap.add_argument("--pause-after-ms", default="auto")
    ap.add_argument("--archive-dir", default=None)
    ap.add_argument("--no-claim", action="store_true")
    ap.add_argument("--skip-preflight", action="store_true")
    ap.add_argument("--no-spawn-worker", action="store_true")
    ap.add_argument("--max-jobs", type=int, default=None)
    ap.add_argument("--poll-interval", type=float, default=DEFAULT_POLL_INTERVAL_S)
    ap.add_argument("--idle-exit", type=float, default=1800.0)
    ap.add_argument("--max-attempts", type=int, default=DEFAULT_MAX_ATTEMPTS)
    args = ap.parse_args(argv)

    qdir = args.queue_dir if args.queue_dir is not None else microvid_finish_queue_dir()

    if args.action == "enqueue":
        if not args.source_root or not args.subchapter:
            ap.error("enqueue requires --source-root and --subchapter")
        res = enqueue_finish_job(
            source_root=args.source_root,
            subchapter=args.subchapter,
            domain=args.domain,
            workspace=args.workspace,
            coord_dir=args.coord_dir,
            queue_dir=qdir,
            qa_mode=args.qa_mode,
            spot_check_rate=args.spot_check_rate,
            thinking_level=args.thinking_level,
            local_asr_model=args.local_asr_model,
            pause_after_ms=args.pause_after_ms,
            archive_dir_name=args.archive_dir,
            complete_claim=not args.no_claim,
            run_preflight=not args.skip_preflight,
            max_attempts=args.max_attempts,
        )
        if res.get("status") == "ENQUEUED" and not args.no_spawn_worker:
            res["worker"] = spawn_detached_finish_worker(qdir, poll_interval_s=args.poll_interval)
    elif args.action == "drain":
        res = drain_finish_queue(qdir, max_jobs=args.max_jobs)
    elif args.action == "watch":
        idle = args.idle_exit if args.idle_exit and args.idle_exit > 0 else None
        res = watch_finish_queue(qdir, poll_interval_s=args.poll_interval, idle_exit_s=idle)
    elif args.action == "spawn":
        idle = args.idle_exit if args.idle_exit and args.idle_exit > 0 else None
        res = spawn_detached_finish_worker(qdir, poll_interval_s=args.poll_interval, idle_exit_s=idle)
    else:
        res = finish_queue_status(qdir)

    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
