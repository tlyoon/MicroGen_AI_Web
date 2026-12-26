"""Arbitrary N-PC (N >= 1, N > 2) subchapter work coordination for MicroGen_AI_Web.

Policy ID: MICROGEN_PORTABLE_WINDOWS_MULTI_PC_QUOTA_V1

Supports BOTH coordination patterns seamlessly across an arbitrary number of
concurrent Windows PCs:
1. Explicit chapter / subchapter assignment per PC (e.g. PC 1 runs --chapters 22-24,
   PC 2 runs --chapters 25-27, PC 3 runs --chapters 28-30) with fail-closed overlap
   detection so two PCs can never collide on the same subchapter.
2. Dynamic shared fleet queue (all N PCs run against the same book --source-root
   and --chapters 22-30, atomically claiming the next unfinished subchapter).

Cross-PC safety model:
- Each active claim is a unique host-stamped JSON file in a shared coordination
  directory (default: <MICROGEN_GEMINI_LANE_DIR>/../subchapter_claims, or
  MICROGEN_COORDINATION_DIR/subchapter_claims, or %LOCALAPPDATA%\\Microvid\\work\\claims).
- Two-phase settle + deterministic tie-break on (created_utc, host, pid, token):
  if two PCs claim the same subchapter within a cloud-drive sync window, the
  loser immediately yields its claim file and moves to the next unclaimed item.
- Lease TTL + periodic heartbeat: if any PC crashes or loses power, its expired
  claim is automatically archived to expired/ so any healthy PC recovers it.
- Completed subchapters are verified against Drive student_release_receipt.json
  AND recorded under completed/.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import socket
import threading
import time
from typing import Any
import uuid

from .windows_bootstrap import (
    POLICY_ID,
    microvid_work_dir,
    read_microvid_env_settings,
    safe_slug,
)

SUBCHAPTER_RE = re.compile(r"^(\d+)\.(\d+)$")
APPROVED_RELEASE_STATUSES = frozenset({
    "APPROVED_FOR_STUDENT_PUBLICATION_AUTOMATED_QA",
    "STUDENT_PUBLICATION_RELEASE_VERIFIED",
})


class MultiPCClaimError(RuntimeError):
    """Raised when an explicit subchapter claim conflicts with another active PC."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def parse_chapter_spec(spec: str | None) -> list[int] | None:
    """Parse chapter lists like '22-24,27' or '10,11,12,13,14,8,9' preserving order."""
    if spec is None or not str(spec).strip():
        return None
    ordered: list[int] = []
    seen: set[int] = set()
    for part in str(spec).split(","):
        tok = part.strip()
        if not tok:
            continue
        if "-" in tok:
            bounds = tok.split("-", 1)
            start, end = int(bounds[0].strip()), int(bounds[1].strip())
            step = 1 if end >= start else -1
            for ch in range(start, end + step, step):
                if ch not in seen:
                    seen.add(ch)
                    ordered.append(ch)
        else:
            ch = int(tok)
            if ch not in seen:
                seen.add(ch)
                ordered.append(ch)
    return ordered


def _find_shared_drive_root(source_root: Path | None) -> Path | None:
    """If ``source_root`` lies under a Google Drive ``My Drive`` mount, return that mount root."""
    if source_root is None:
        return None
    resolved = Path(source_root).expanduser().resolve()
    for ancestor in (resolved, *resolved.parents):
        if ancestor.name.lower() == "my drive":
            return ancestor
    return None


def default_coordination_dir(
    environ: dict[str, str] | None = None,
    *,
    source_root: Path | None = None,
) -> Path:
    """Resolve the shared N-PC subchapter claims directory."""
    env = dict(os.environ if environ is None else environ)
    env_file_settings = read_microvid_env_settings(env)

    explicit = (
        env.get("MICROGEN_COORDINATION_DIR", "").strip()
        or env_file_settings.get("MICROGEN_COORDINATION_DIR", "").strip()
    )
    if explicit:
        return Path(explicit).expanduser().resolve() / "subchapter_claims"

    lane_dir = (
        env.get("MICROGEN_GEMINI_LANE_DIR", "").strip()
        or env_file_settings.get("MICROGEN_GEMINI_LANE_DIR", "").strip()
    )
    if lane_dir:
        return Path(lane_dir).expanduser().resolve().parent / "subchapter_claims"

    drive_root = _find_shared_drive_root(source_root)
    if drive_root is not None:
        return drive_root / "MicroGen_Coordination" / "subchapter_claims"

    return microvid_work_dir(env, create=True) / "claims"


def is_subchapter_published(subchapter_dir: Path) -> tuple[bool, str | None]:
    """Return True if subchapter_dir already has a verified student release receipt."""
    receipt = subchapter_dir / "student_release_receipt.json"
    if not receipt.is_file():
        return False, None
    try:
        data = json.loads(receipt.read_text(encoding="utf-8"))
        status = str(data.get("status", ""))
        return status in APPROVED_RELEASE_STATUSES, status
    except (OSError, ValueError):
        return False, None


def discover_subchapters(
    source_root: Path,
    *,
    chapters: list[int] | None = None,
    skip: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Discover all valid <ch>/<ch>.<sec>/source.pdf subchapters in deterministic order."""
    root = Path(source_root).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Source root does not exist: {root}")
    skip_set = {s.strip() for s in (skip or set()) if s.strip()}

    if chapters is None:
        chapter_nums = sorted(
            int(p.name) for p in root.iterdir() if p.is_dir() and p.name.isdigit()
        )
    else:
        chapter_nums = list(chapters)

    items: list[dict[str, Any]] = []
    for ch in chapter_nums:
        ch_dir = root / str(ch)
        if not ch_dir.is_dir():
            continue
        subs: list[tuple[int, str, Path]] = []
        for child in ch_dir.iterdir():
            if not child.is_dir():
                continue
            m = SUBCHAPTER_RE.fullmatch(child.name)
            if not m or int(m.group(1)) != ch:
                continue
            if not (child / "source.pdf").is_file():
                continue
            subs.append((int(m.group(2)), child.name, child))
        for _, sub_name, sub_dir in sorted(subs, key=lambda t: t[0]):
            if sub_name in skip_set:
                continue
            published, receipt_status = is_subchapter_published(sub_dir)
            items.append({
                "chapter": ch,
                "subchapter": sub_name,
                "source_dir": str(sub_dir),
                "source_pdf": str(sub_dir / "source.pdf"),
                "published": published,
                "receipt_status": receipt_status,
            })
    return items


class ClaimLease:
    """Active claim lease with background heartbeat refresher for an N-PC worker."""

    def __init__(
        self,
        coordinator: SubchapterClaimCoordinator,
        claim_path: Path,
        payload: dict[str, Any],
        *,
        heartbeat_s: float = 60.0,
    ) -> None:
        self.coordinator = coordinator
        self.claim_path = claim_path
        self.payload = payload
        self.heartbeat_s = max(1.0, float(heartbeat_s))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start_heartbeat(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop_heartbeat(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def _loop(self) -> None:
        while not self._stop.wait(self.heartbeat_s):
            self.coordinator.refresh_claim(self.claim_path)

    def __enter__(self) -> ClaimLease:
        self.start_heartbeat()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop_heartbeat()


class SubchapterClaimCoordinator:
    """File-backed, settle-verified, lease-protected N-PC subchapter coordinator."""

    def __init__(
        self,
        coord_dir: Path | None = None,
        *,
        source_root: Path | None = None,
        host: str | None = None,
        worker_id: str | None = None,
        lease_ttl_s: float = 1800.0,
        settle_s: float = 10.0,
        environ: dict[str, str] | None = None,
    ) -> None:
        self.root = (
            Path(coord_dir).expanduser().resolve()
            if coord_dir is not None
            else default_coordination_dir(environ, source_root=source_root)
        )
        self.active_dir = self.root / "active"
        self.completed_dir = self.root / "completed"
        self.expired_dir = self.root / "expired"
        self.released_dir = self.root / "released"
        self.host = host or socket.gethostname()
        self.worker_id = worker_id or f"{safe_slug(self.host)}_pid{os.getpid()}"
        self.lease_ttl_s = max(5.0, float(lease_ttl_s))
        self.settle_s = max(0.0, float(settle_s))

    def _ensure_dirs(self) -> None:
        for d in (self.active_dir, self.completed_dir, self.expired_dir, self.released_dir):
            d.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def claim_key(source_root: Path, subchapter: str) -> str:
        return f"{safe_slug(Path(source_root).name)}__{safe_slug(subchapter)}"

    def _read_claim(self, path: Path) -> dict[str, Any] | None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def _is_stale(self, path: Path, payload: dict[str, Any] | None, now: float) -> bool:
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return False
        hb = float((payload or {}).get("heartbeat_epoch", mtime) or mtime)
        ttl = float((payload or {}).get("lease_ttl_s", self.lease_ttl_s) or self.lease_ttl_s)
        latest = max(mtime, hb)
        return (now - latest) > ttl

    def prune_stale_claims(self, *, now: float | None = None) -> list[str]:
        """Archive any expired active claims whose PC stopped heartbeating."""
        self._ensure_dirs()
        ts = time.time() if now is None else float(now)
        pruned: list[str] = []
        for path in sorted(self.active_dir.glob("*.claim.json")):
            payload = self._read_claim(path)
            if self._is_stale(path, payload, ts):
                dst = self.expired_dir / f"{path.stem}.expired.{_utc_stamp()}.json"
                try:
                    path.replace(dst)
                    pruned.append(path.name)
                except OSError:
                    try:
                        path.unlink(missing_ok=True)
                        pruned.append(path.name)
                    except OSError:
                        pass
        return pruned

    def list_active_claims(self, *, now: float | None = None) -> dict[str, list[tuple[Path, dict[str, Any]]]]:
        """Return active non-stale claims grouped by claim_key."""
        self.prune_stale_claims(now=now)
        grouped: dict[str, list[tuple[Path, dict[str, Any]]]] = {}
        for path in sorted(self.active_dir.glob("*.claim.json")):
            payload = self._read_claim(path)
            if not payload:
                continue
            key = str(payload.get("claim_key", ""))
            if not key:
                continue
            grouped.setdefault(key, []).append((path, payload))
        return grouped

    @staticmethod
    def _rank_key(payload: dict[str, Any]) -> tuple[str, str, int, str]:
        return (
            str(payload.get("created_utc", "")),
            str(payload.get("host", "")),
            int(payload.get("pid", 0)),
            str(payload.get("token", "")),
        )

    def refresh_claim(self, claim_path: Path) -> bool:
        """Update heartbeat timestamp on an active claim file."""
        if not claim_path.is_file():
            return False
        payload = self._read_claim(claim_path)
        if not payload:
            return False
        payload["heartbeat_epoch"] = time.time()
        payload["heartbeat_utc"] = _utc_now()
        try:
            tmp = claim_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            os.replace(tmp, claim_path)
            return True
        except OSError:
            return False

    def claim_subchapter(
        self,
        source_root: Path,
        subchapter: str,
        *,
        allow_same_host_reclaim: bool = True,
        raise_on_conflict: bool = True,
    ) -> ClaimLease | None:
        """Atomically claim one specific subchapter with settle-window tie-breaking."""
        self._ensure_dirs()
        key = self.claim_key(source_root, subchapter)
        existing = self.list_active_claims().get(key, [])
        for path, payload in existing:
            if allow_same_host_reclaim and payload.get("host") == self.host:
                self.refresh_claim(path)
                return ClaimLease(self, path, payload)
            if raise_on_conflict:
                raise MultiPCClaimError(
                    f"Subchapter {subchapter} ({Path(source_root).name}) is already claimed by "
                    f"host={payload.get('host')} worker={payload.get('worker_id')} "
                    f"since {payload.get('created_utc')}."
                )
            return None

        token = uuid.uuid4().hex[:12]
        now_epoch = time.time()
        payload = {
            "policy_id": POLICY_ID,
            "claim_key": key,
            "book": Path(source_root).name,
            "source_root": str(Path(source_root).expanduser().resolve()),
            "subchapter": subchapter,
            "host": self.host,
            "worker_id": self.worker_id,
            "pid": os.getpid(),
            "token": token,
            "created_utc": _utc_now(),
            "heartbeat_utc": _utc_now(),
            "heartbeat_epoch": now_epoch,
            "lease_ttl_s": self.lease_ttl_s,
        }
        fname = f"{key}__{_utc_stamp()}__{safe_slug(self.host)}__{token}.claim.json"
        claim_path = self.active_dir / fname
        claim_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

        if self.settle_s > 0:
            time.sleep(self.settle_s)

        # Two-phase deterministic tie-break across all N PCs
        contenders = self.list_active_claims().get(key, [])
        if not contenders:
            raise MultiPCClaimError(f"Claim disappeared during settle window for {subchapter}")
        contenders.sort(key=lambda item: self._rank_key(item[1]))
        winner_path, winner_payload = contenders[0]
        if winner_payload.get("token") != token:
            # Another PC won the race cleanly — yield our claim file immediately!
            try:
                claim_path.unlink(missing_ok=True)
            except OSError:
                pass
            if raise_on_conflict:
                raise MultiPCClaimError(
                    f"Lost concurrent claim race for {subchapter} to host={winner_payload.get('host')} "
                    f"(worker={winner_payload.get('worker_id')})."
                )
            return None

        return ClaimLease(self, winner_path, winner_payload)

    def claim_next(
        self,
        source_root: Path,
        *,
        chapters: list[int] | None = None,
        skip: set[str] | None = None,
        include_published: bool = False,
    ) -> ClaimLease | None:
        """Dynamically claim the next unfinished, unclaimed subchapter across N PCs."""
        candidates = discover_subchapters(source_root, chapters=chapters, skip=skip)
        for item in candidates:
            if item["published"] and not include_published:
                continue
            lease = self.claim_subchapter(
                source_root,
                item["subchapter"],
                allow_same_host_reclaim=False,
                raise_on_conflict=False,
            )
            if lease is not None:
                return lease
        return None

    def complete_claim(
        self,
        source_root: Path,
        subchapter: str,
        *,
        release_receipt_sha256: str | None = None,
        metrics: dict[str, Any] | None = None,
    ) -> Path:
        """Archive this PC's active claim into completed/ upon verified publication."""
        self._ensure_dirs()
        key = self.claim_key(source_root, subchapter)
        active = self.list_active_claims().get(key, [])
        done_payload: dict[str, Any] = {
            "policy_id": POLICY_ID,
            "claim_key": key,
            "book": Path(source_root).name,
            "subchapter": subchapter,
            "host": self.host,
            "worker_id": self.worker_id,
            "completed_utc": _utc_now(),
            "release_receipt_sha256": release_receipt_sha256,
            "metrics": metrics or {},
        }
        for path, payload in active:
            if payload.get("host") == self.host:
                done_payload["created_utc"] = payload.get("created_utc")
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
        dst = self.completed_dir / f"{key}__{_utc_stamp()}__{safe_slug(self.host)}.done.json"
        dst.write_text(json.dumps(done_payload, indent=2), encoding="utf-8")
        return dst

    def release_claim(
        self,
        source_root: Path,
        subchapter: str,
        *,
        reason: str = "operator_released",
    ) -> int:
        """Release active claim(s) held by this host for the given subchapter."""
        self._ensure_dirs()
        key = self.claim_key(source_root, subchapter)
        released = 0
        for path, payload in self.list_active_claims().get(key, []):
            if payload.get("host") == self.host:
                payload["released_utc"] = _utc_now()
                payload["release_reason"] = reason
                dst = self.released_dir / f"{path.stem}.released.{_utc_stamp()}.json"
                dst.write_text(json.dumps(payload, indent=2), encoding="utf-8")
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
                released += 1
        return released

    def get_host_claim_lease(
        self,
        source_root: Path,
        subchapter: str,
        *,
        heartbeat_s: float = 60.0,
    ) -> ClaimLease | None:
        """Find this host's active claim, refresh it immediately, and return a ClaimLease."""
        self._ensure_dirs()
        key = self.claim_key(source_root, subchapter)
        for path, payload in self.list_active_claims().get(key, []):
            if payload.get("host") == self.host:
                self.refresh_claim(path)
                refreshed = self._read_claim(path) or payload
                return ClaimLease(self, path, refreshed, heartbeat_s=heartbeat_s)
        return None

    def update_claim_metadata(
        self,
        source_root: Path,
        subchapter: str,
        *,
        stage: str | None = None,
        state: str | None = None,
        lease_ttl_s: float | None = None,
        extra: dict[str, Any] | None = None,
    ) -> bool:
        """Atomically update metadata and heartbeat on this host's active claim."""
        self._ensure_dirs()
        key = self.claim_key(source_root, subchapter)
        for path, payload in self.list_active_claims().get(key, []):
            if payload.get("host") != self.host:
                continue
            updated = dict(payload)
            updated["heartbeat_epoch"] = time.time()
            updated["heartbeat_utc"] = _utc_now()
            if stage is not None:
                updated["stage"] = stage
            if state is not None:
                updated["state"] = state
            if lease_ttl_s is not None:
                updated["lease_ttl_s"] = max(5.0, float(lease_ttl_s))
            if extra:
                updated.update(extra)
            try:
                tmp = path.with_suffix(".tmp")
                tmp.write_text(json.dumps(updated, indent=2), encoding="utf-8")
                os.replace(tmp, path)
                return True
            except OSError:
                return False
        return False

    def pause_claim_for_quota(
        self,
        source_root: Path,
        subchapter: str,
        *,
        quota_scope: str,
        resume_after_utc: str | None = None,
        last_completed_stage: str | None = None,
        workspace: Path | None = None,
        release_for_other_pcs: bool = False,
        now_epoch: float | None = None,
    ) -> dict[str, Any]:
        """Transition this host's active claim on an Antigravity quota halt.

        When ``release_for_other_pcs=True``, releases the claim immediately so
        another PC with available quota can claim it. Otherwise extends the
        lease TTL (capped at 8 days) and marks ``state='paused_quota'`` so local
        workspace progress is preserved until quota resets.
        """
        if release_for_other_pcs:
            count = self.release_claim(
                source_root,
                subchapter,
                reason=f"paused_quota:{quota_scope}",
            )
            return {
                "action": "released_for_fleet",
                "subchapter": subchapter,
                "quota_scope": quota_scope,
                "released_count": count,
            }

        now_ts = time.time() if now_epoch is None else float(now_epoch)
        target_ttl = self.lease_ttl_s
        if resume_after_utc:
            try:
                parsed = datetime.fromisoformat(str(resume_after_utc).replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                delta = parsed.timestamp() - now_ts
                if delta > 0:
                    target_ttl = min(max(self.lease_ttl_s, delta + 1800.0), 691200.0)
            except ValueError:
                pass

        extra: dict[str, Any] = {
            "quota_scope": quota_scope,
            "resume_after_utc": resume_after_utc,
            "workspace": str(workspace) if workspace else None,
            "paused_utc": _utc_now(),
        }
        updated = self.update_claim_metadata(
            source_root,
            subchapter,
            stage=last_completed_stage,
            state="paused_quota",
            lease_ttl_s=target_ttl,
            extra=extra,
        )
        return {
            "action": "held_paused_quota",
            "subchapter": subchapter,
            "quota_scope": quota_scope,
            "resume_after_utc": resume_after_utc,
            "lease_ttl_s": target_ttl,
            "updated": updated,
        }

    def fleet_status(
        self,
        source_root: Path,
        *,
        chapters: list[int] | None = None,
        skip: set[str] | None = None,
    ) -> dict[str, Any]:
        """Return live N-PC progress across published, actively-claimed, and unclaimed work."""
        candidates = discover_subchapters(source_root, chapters=chapters, skip=skip)
        active_map = self.list_active_claims()
        published_list: list[str] = []
        active_list: list[dict[str, Any]] = []
        unclaimed_list: list[str] = []
        active_hosts: set[str] = set()

        for item in candidates:
            sub = item["subchapter"]
            key = self.claim_key(source_root, sub)
            if item["published"]:
                published_list.append(sub)
            elif key in active_map:
                _, payload = active_map[key][0]
                host_name = str(payload.get("host", "unknown"))
                active_hosts.add(host_name)
                active_list.append({
                    "subchapter": sub,
                    "host": host_name,
                    "worker_id": payload.get("worker_id"),
                    "created_utc": payload.get("created_utc"),
                    "heartbeat_utc": payload.get("heartbeat_utc"),
                    "state": payload.get("state", "active"),
                    "stage": payload.get("stage"),
                    "resume_after_utc": payload.get("resume_after_utc"),
                })
            else:
                unclaimed_list.append(sub)

        return {
            "policy_id": POLICY_ID,
            "source_root": str(Path(source_root).expanduser().resolve()),
            "coordination_dir": str(self.root),
            "host": self.host,
            "chapters": chapters,
            "total": len(candidates),
            "published_count": len(published_list),
            "active_count": len(active_list),
            "unclaimed_count": len(unclaimed_list),
            "active_hosts": sorted(active_hosts),
            "published": published_list,
            "active_claims": active_list,
            "unclaimed": unclaimed_list,
        }
