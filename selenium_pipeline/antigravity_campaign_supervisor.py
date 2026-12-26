"""Provider-free native Windows campaign supervisor & Antigravity auto-resume.

Policy ID: MICROGEN_ANTIGRAVITY_CAMPAIGN_SUPERVISOR_V1

Runs periodically (e.g. every 10 minutes via Windows Task Scheduler using
``scripts/Watch-MicroGenCampaign.ps1``) in pure Python with ZERO Antigravity
LLM quota consumed while waiting:

1. Always reconciles and drains/spawns the detached Python finish queue FIRST,
   so deterministic TTS/QA/FFmpeg/release/publish work completes even while
   Antigravity is paused on a 5-hour, daily, or weekly quota window.
2. Reconciles any previously launched ``agy`` session (live PID guard, quota
   halt parsing, reset-time persistence, auth hold, progress reset, failure
   circuit breaker).
3. Respects persisted ``resume_after_utc`` and checks the lightweight
   read-only ``agy usage`` shell command before dispatching any new session.
4. Resumes paused/unfinished subchapters from their exact on-disk stage with a
   durable launch intent written before spawning (no duplicate sessions or
   uncertain replays).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
from typing import Any, Callable
import uuid

from .hybrid_finish_worker import (
    _atomic_write_json,
    _read_json,
    drain_finish_queue,
    finish_queue_status,
    is_pid_alive,
    reclaim_stale_running_jobs,
    spawn_detached_finish_worker,
)
from .hybrid_runner import inspect_subchapter_stage
from .multi_pc_coordinator import SubchapterClaimCoordinator, parse_chapter_spec
from .windows_bootstrap import (
    microvid_campaigns_dir,
    microvid_finish_queue_dir,
    safe_slug,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
SUPERVISOR_POLICY_ID = "MICROGEN_ANTIGRAVITY_CAMPAIGN_SUPERVISOR_V1"
CAMPAIGN_SCHEMA_VERSION = 1
DEFAULT_MAX_CONSECUTIVE_FAILURES = 3
DEFAULT_RESET_SAFETY_BUFFER_S = 120

_QUOTA_HALT_PATTERNS = (
    re.compile(r"\b5[\s-]?hour(?:s|ly)?\s+(?:quota|limit)\b", re.IGNORECASE),
    re.compile(r"\bdaily\s+(?:quota|limit)\b", re.IGNORECASE),
    re.compile(r"\bweekly\s+(?:quota|limit)\b", re.IGNORECASE),
    re.compile(r"\bquota\s+(?:exceeded|exhausted|reached|limit)\b", re.IGNORECASE),
    re.compile(r"\busage\s+limit\b", re.IGNORECASE),
    re.compile(r"\brate\s+limit\s+exceeded\b", re.IGNORECASE),
    re.compile(r"\bresource[_\s-]?exhausted\b", re.IGNORECASE),
    re.compile(r"\blimit\s+reached\b", re.IGNORECASE),
    re.compile(r"\bout\s+of\s+quota\b", re.IGNORECASE),
    re.compile(r"\bhttp\s*429\b|\bstatus[:\s]+429\b|\berror\s+429\b", re.IGNORECASE),
    re.compile(r"\b0%\s+remaining\b|\b100%\s+used\b", re.IGNORECASE),
)

_AUTH_REQUIRED_PATTERNS = (
    re.compile(r"\bnot\s+logged\s+in\b", re.IGNORECASE),
    re.compile(r"\bauthentication\s+required\b", re.IGNORECASE),
    re.compile(r"\blogin\s+required\b", re.IGNORECASE),
    re.compile(r"\bplease\s+sign\s+in\b", re.IGNORECASE),
    re.compile(r"\breauthenticate\b", re.IGNORECASE),
)

_ISO_TS_RE = re.compile(
    r"\b(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2}))\b"
)
_REL_PHRASE_RE = re.compile(
    r"(?:resets?\s+in|try\s+again\s+in|retry\s+(?:after|in)|available\s+in|wait)\s+"
    r"((?:\d+\s*(?:d|days?|h|hrs?|hours?|m|mins?|minutes?|s|secs?|seconds?)[\s,]*)+)",
    re.IGNORECASE,
)
_REL_UNIT_RE = re.compile(
    r"(\d+)\s*(d|days?|h|hrs?|hours?|m|mins?|minutes?|s|secs?|seconds?)\b",
    re.IGNORECASE,
)
_MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
_NAMED_DATE_1_RE = re.compile(
    r"\b([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(\d{4})(?:\s+at)?\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(UTC|Z)?\b",
    re.IGNORECASE,
)
_NAMED_DATE_2_RE = re.compile(
    r"\b(\d{1,2})\s+([A-Za-z]{3,9})\s+(\d{4})(?:\s+at)?\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(UTC|Z)?\b",
    re.IGNORECASE,
)

_FALLBACK_COOLDOWN_S = {
    "5h": 30 * 60,
    "daily": 60 * 60,
    "weekly": 120 * 60,
    "unknown": 30 * 60,
}

_TERMINAL_OR_HELD_STATUSES = frozenset({
    "COMPLETED",
    "PAUSED_MANUAL",
    "HELD_FAILURE",
    "HELD_AUTH_REQUIRED",
})


def _utc_now(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def _iso_utc(dt: datetime) -> str:
    return _utc_now(dt).isoformat()


def _parse_iso_utc(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def is_auth_required(text: str) -> bool:
    """Return True if output indicates missing/expired Antigravity authentication."""
    sample = str(text or "")
    return any(pat.search(sample) for pat in _AUTH_REQUIRED_PATTERNS)


def _detect_quota_scope(text: str) -> str:
    low = text.lower()
    if "weekly" in low:
        return "weekly"
    if "daily" in low or "per-day" in low or "per day" in low:
        return "daily"
    if re.search(r"\b(?:5|five)[\s-]?hour", low):
        return "5h"
    return "unknown"


_USAGE_PCT_RE = re.compile(r"(?<!\d)(\d{1,3}(?:\.\d+)?)\s*%")


def _parse_agy_usage_table(
    text: str,
    *,
    now_dt: datetime,
    safety_buffer_s: int = DEFAULT_RESET_SAFETY_BUFFER_S,
) -> dict[str, Any] | None:
    """Parse structured ``agy usage`` remaining/used percentage rows.

    Real ``agy usage`` prints rows such as:
        Gemini Models\\tWeekly Limit Remaining\\t23%\\t2026-12-28T13:24:10Z
        Gemini Models\\tFive Hour Limit Remaining\\t97%\\t2026-12-26T14:55:09Z
    When Gemini rows exist, only Gemini rows gate MAW readiness (Claude/GPT rows
    are reported for context without blocking Gemini sessions).
    """
    rows: list[dict[str, Any]] = []
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        low = line.lower()
        has_remaining = "remaining" in low
        has_used = bool(re.search(r"\bused\b", low))
        if not (has_remaining or has_used):
            continue
        m_pct = _USAGE_PCT_RE.search(line)
        if not m_pct:
            continue
        pct = float(m_pct.group(1))
        remaining_pct = pct if has_remaining else max(0.0, 100.0 - pct)
        scope = _detect_quota_scope(line)
        reset_dt, reset_src = _extract_reset_datetime(line, now_dt)
        is_gemini = "gemini" in low
        is_other_provider = any(tok in low for tok in ("claude", "gpt", "openai", "anthropic")) and not is_gemini
        rows.append(
            {
                "line": line,
                "scope": scope,
                "remaining_pct": remaining_pct,
                "reset_dt": reset_dt,
                "reset_source": reset_src,
                "is_gemini": is_gemini,
                "is_other_provider": is_other_provider,
            }
        )

    if not rows:
        return None

    gemini_rows = [r for r in rows if r["is_gemini"]]
    relevant = gemini_rows if gemini_rows else [r for r in rows if not r["is_other_provider"]]
    if not relevant:
        relevant = rows

    summary = [
        {
            "scope": r["scope"],
            "remaining_pct": r["remaining_pct"],
            "is_gemini": r["is_gemini"],
            "reset_utc": _iso_utc(r["reset_dt"]) if r["reset_dt"] is not None else None,
        }
        for r in relevant
    ]

    exhausted = [r for r in relevant if r["remaining_pct"] <= 0.0]
    if not exhausted:
        return {
            "status": "AVAILABLE",
            "quota_scope": None,
            "resume_after_utc": None,
            "reset_source": None,
            "usage_rows": summary,
        }

    # Pick the exhausted window that requires waiting the longest (e.g. weekly > 5h if both are 0%).
    best_row = None
    best_resume_dt: datetime | None = None
    best_reset_src: str | None = None
    for r in exhausted:
        if r["reset_dt"] is not None:
            cand_dt = r["reset_dt"] + timedelta(seconds=max(0, int(safety_buffer_s)))
            cand_src = r["reset_source"]
        else:
            cooldown_s = _FALLBACK_COOLDOWN_S.get(r["scope"], _FALLBACK_COOLDOWN_S["unknown"])
            cand_dt = now_dt + timedelta(seconds=cooldown_s)
            cand_src = f"fallback_cooldown_{r['scope']}"
        if best_resume_dt is None or cand_dt > best_resume_dt:
            best_row = r
            best_resume_dt = cand_dt
            best_reset_src = cand_src

    assert best_row is not None and best_resume_dt is not None
    return {
        "status": "EXHAUSTED",
        "quota_scope": best_row["scope"],
        "resume_after_utc": _iso_utc(best_resume_dt),
        "reset_source": best_reset_src,
        "usage_rows": summary,
    }


def _extract_reset_datetime(text: str, now_dt: datetime) -> tuple[datetime | None, str | None]:
    m_iso = _ISO_TS_RE.search(text)
    if m_iso:
        parsed = _parse_iso_utc(m_iso.group(1).replace(" ", "T"))
        if parsed is not None:
            return parsed, "iso_timestamp"

    m_rel = _REL_PHRASE_RE.search(text)
    if m_rel:
        total_s = 0
        for num_s, unit in _REL_UNIT_RE.findall(m_rel.group(1)):
            val = int(num_s)
            u = unit.lower()
            if u.startswith("d"):
                total_s += val * 86400
            elif u.startswith("h"):
                total_s += val * 3600
            elif u.startswith("m"):
                total_s += val * 60
            elif u.startswith("s"):
                total_s += val
        if total_s > 0:
            return now_dt + timedelta(seconds=total_s), "relative_duration"

    for pat, order in ((_NAMED_DATE_1_RE, "mdy"), (_NAMED_DATE_2_RE, "dmy")):
        m = pat.search(text)
        if not m:
            continue
        if order == "mdy":
            mon_s, day_s, year_s, hr_s, min_s, sec_s, _ = m.groups()
        else:
            day_s, mon_s, year_s, hr_s, min_s, sec_s, _ = m.groups()
        mon = _MONTH_MAP.get(mon_s.lower())
        if mon is None:
            continue
        try:
            dt = datetime(
                int(year_s),
                mon,
                int(day_s),
                int(hr_s),
                int(min_s),
                int(sec_s or 0),
                tzinfo=timezone.utc,
            )
            return dt, "named_date"
        except ValueError:
            continue

    return None, None


def parse_quota_halt_info(
    text: str,
    *,
    now: datetime | None = None,
    safety_buffer_s: int = DEFAULT_RESET_SAFETY_BUFFER_S,
) -> dict[str, Any]:
    """Parse Antigravity quota-halt scope and reset time from CLI/log text."""
    now_dt = _utc_now(now)
    raw_sample = str(text or "")
    # Ignore informational usage-table lines that show >0% remaining (e.g. "Weekly Limit Remaining\t23%").
    filtered_lines: list[str] = []
    for ln in raw_sample.splitlines():
        low = ln.lower()
        if "remaining" in low:
            m_pct = _USAGE_PCT_RE.search(ln)
            if m_pct and float(m_pct.group(1)) > 0.0:
                continue
        filtered_lines.append(ln)
    sample = "\n".join(filtered_lines)
    matched = [pat.pattern for pat in _QUOTA_HALT_PATTERNS if pat.search(sample)]
    if not matched:
        return {
            "is_quota_halt": False,
            "quota_scope": None,
            "resume_after_utc": None,
            "reset_source": None,
            "matched_patterns": [],
        }

    scope = _detect_quota_scope(sample)
    reset_dt, reset_src = _extract_reset_datetime(sample, now_dt)
    if reset_dt is not None:
        resume_dt = reset_dt + timedelta(seconds=max(0, int(safety_buffer_s)))
    else:
        cooldown_s = _FALLBACK_COOLDOWN_S.get(scope, _FALLBACK_COOLDOWN_S["unknown"])
        resume_dt = now_dt + timedelta(seconds=cooldown_s)
        reset_src = f"fallback_cooldown_{scope}"

    return {
        "is_quota_halt": True,
        "quota_scope": scope,
        "resume_after_utc": _iso_utc(resume_dt),
        "reset_source": reset_src,
        "matched_patterns": matched[:5],
    }


def find_agy_executable(explicit: str | None = None) -> str | None:
    """Locate the Antigravity CLI executable portably across Windows/POSIX."""
    if explicit:
        p = Path(explicit).expanduser()
        if p.is_file():
            return str(p.resolve())
        found = shutil.which(explicit)
        if found:
            return found

    for name in ("agy", "agy.cmd", "agy.exe"):
        found = shutil.which(name)
        if found:
            return found

    local_app = os.environ.get("LOCALAPPDATA", "")
    app_data = os.environ.get("APPDATA", "")
    user_prof = os.environ.get("USERPROFILE", str(Path.home()))
    candidates = [
        Path(local_app) / "Programs" / "Antigravity" / "agy.exe" if local_app else None,
        Path(app_data) / "npm" / "agy.cmd" if app_data else None,
        Path(user_prof) / ".local" / "bin" / "agy.exe",
        Path(user_prof) / ".local" / "bin" / "agy",
    ]
    for c in candidates:
        if c is not None and c.is_file():
            return str(c.resolve())
    return None


def probe_agy_quota(
    agy_executable: str,
    *,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    timeout_s: float = 30.0,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Run the read-only ``agy usage`` shell probe (zero LLM model turn)."""
    now_dt = _utc_now(now)
    try:
        proc = runner(
            [str(agy_executable), "usage"],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
    except Exception as exc:
        return {
            "status": "PROBE_UNAVAILABLE",
            "quota_scope": None,
            "resume_after_utc": None,
            "checked_utc": _iso_utc(now_dt),
            "raw_excerpt": f"{type(exc).__name__}: {exc}"[:1000],
        }

    combined = f"{proc.stdout or ''}\n{proc.stderr or ''}".strip()
    excerpt = combined[:1200]

    if is_auth_required(combined):
        return {
            "status": "AUTH_REQUIRED",
            "quota_scope": None,
            "resume_after_utc": None,
            "checked_utc": _iso_utc(now_dt),
            "raw_excerpt": excerpt,
        }

    if proc.returncode == 0:
        table_result = _parse_agy_usage_table(combined, now_dt=now_dt)
        if table_result is not None:
            return {
                **table_result,
                "checked_utc": _iso_utc(now_dt),
                "raw_excerpt": excerpt,
            }

    qinfo = parse_quota_halt_info(combined, now=now_dt)
    if qinfo["is_quota_halt"]:
        return {
            "status": "EXHAUSTED",
            "quota_scope": qinfo["quota_scope"],
            "resume_after_utc": qinfo["resume_after_utc"],
            "reset_source": qinfo["reset_source"],
            "checked_utc": _iso_utc(now_dt),
            "raw_excerpt": excerpt,
        }

    if proc.returncode == 0:
        return {
            "status": "AVAILABLE",
            "quota_scope": None,
            "resume_after_utc": None,
            "checked_utc": _iso_utc(now_dt),
            "raw_excerpt": excerpt,
        }

    return {
        "status": "PROBE_UNAVAILABLE",
        "quota_scope": None,
        "resume_after_utc": None,
        "checked_utc": _iso_utc(now_dt),
        "returncode": proc.returncode,
        "raw_excerpt": excerpt,
    }


def default_campaign_path(
    campaign_id: str,
    environ: dict[str, str] | None = None,
) -> Path:
    return microvid_campaigns_dir(environ, create=True) / f"{safe_slug(campaign_id)}.campaign.json"


def _events_path(campaign_path: Path) -> Path:
    return campaign_path.with_suffix(".events.jsonl")


def _append_event(campaign_path: Path, event: dict[str, Any]) -> None:
    payload = dict(event)
    payload.setdefault("ts_utc", _iso_utc(_utc_now()))
    ep = _events_path(campaign_path)
    ep.parent.mkdir(parents=True, exist_ok=True)
    with open(ep, "a", encoding="utf-8") as f:
        f.write(json.dumps(payload, ensure_ascii=False) + "\n")


def _save_campaign(campaign_path: Path, campaign: dict[str, Any]) -> None:
    campaign["updated_utc"] = _iso_utc(_utc_now())
    _atomic_write_json(campaign_path, campaign)


def _load_campaign(campaign_path: Path) -> dict[str, Any]:
    data = _read_json(campaign_path)
    if not data:
        raise FileNotFoundError(f"Campaign file missing or invalid JSON: {campaign_path}")
    return data


def init_campaign(
    *,
    campaign_id: str,
    source_root: Path,
    chapters: str | None = None,
    skip: str = "",
    domain: str = "physics",
    coord_dir: Path | None = None,
    queue_dir: Path | None = None,
    campaign_file: Path | None = None,
    agy_executable: str | None = None,
    agy_mode: str = "accept-edits",
    agy_model: str | None = None,
    agy_effort: str | None = None,
    dangerously_skip_permissions: bool = False,
    release_unauthored_claims_on_quota_halt: bool = False,
    max_consecutive_failures: int = DEFAULT_MAX_CONSECUTIVE_FAILURES,
    settle_s: float = 10.0,
) -> dict[str, Any]:
    """Create or update a persistent MAW campaign manifest."""
    cpath = (
        Path(campaign_file).expanduser().resolve()
        if campaign_file is not None
        else default_campaign_path(campaign_id)
    )
    qdir = Path(queue_dir).expanduser().resolve() if queue_dir is not None else microvid_finish_queue_dir()
    root = Path(source_root).expanduser().resolve()
    skip_list = [s.strip() for s in skip.split(",") if s.strip()]
    parsed_chapters = parse_chapter_spec(chapters)

    payload: dict[str, Any] = {
        "schema_version": CAMPAIGN_SCHEMA_VERSION,
        "policy_id": SUPERVISOR_POLICY_ID,
        "campaign_id": campaign_id,
        "host": socket.gethostname(),
        "status": "READY",
        "source_root": str(root),
        "chapters": parsed_chapters,
        "skip": skip_list,
        "domain": domain,
        "coord_dir": str(Path(coord_dir).expanduser().resolve()) if coord_dir is not None else None,
        "queue_dir": str(qdir),
        "agy_executable": agy_executable,
        "agy_mode": agy_mode,
        "agy_model": agy_model,
        "agy_effort": agy_effort,
        "dangerously_skip_permissions": bool(dangerously_skip_permissions),
        "release_unauthored_claims_on_quota_halt": bool(release_unauthored_claims_on_quota_halt),
        "max_consecutive_failures": max(1, int(max_consecutive_failures)),
        "settle_s": float(settle_s),
        "consecutive_failures": 0,
        "quota_state": {
            "halted": False,
            "quota_scope": None,
            "paused_utc": None,
            "resume_after_utc": None,
            "reason": None,
        },
        "active_session": None,
        "last_decision": None,
        "created_utc": _iso_utc(_utc_now()),
        "updated_utc": _iso_utc(_utc_now()),
    }
    _save_campaign(cpath, payload)
    _append_event(cpath, {"event": "CAMPAIGN_INITIALIZED", "campaign_id": campaign_id, "source_root": str(root)})
    return {"status": "CAMPAIGN_INITIALIZED", "campaign_file": str(cpath), "campaign": payload}


class _SupervisorLock:
    def __init__(self, campaign_path: Path, *, pid_alive_fn: Callable[[int], bool] | None = None) -> None:
        self.lock_path = campaign_path.with_suffix(".supervisor.lock.json")
        self.host = socket.gethostname()
        self.pid = os.getpid()
        self.token = uuid.uuid4().hex[:12]
        self._pid_alive = pid_alive_fn or is_pid_alive
        self._acquired = False

    def acquire(self) -> bool:
        existing = _read_json(self.lock_path)
        if existing:
            ex_host = str(existing.get("host", ""))
            ex_pid = int(existing.get("pid", 0) or 0)
            if ex_host == self.host and ex_pid != self.pid and self._pid_alive(ex_pid):
                return False
        _atomic_write_json(
            self.lock_path,
            {"host": self.host, "pid": self.pid, "token": self.token, "started_utc": _iso_utc(_utc_now())},
        )
        confirm = _read_json(self.lock_path)
        if not confirm or confirm.get("token") != self.token:
            return False
        self._acquired = True
        return True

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


def build_resume_prompt(
    campaign: dict[str, Any],
    subchapter: str,
    stage_info: dict[str, Any],
) -> str:
    """Build a compact stage-aware prompt that hands deterministic finishing to Python."""
    source_root = campaign["source_root"]
    domain = campaign.get("domain", "physics")
    coord_dir = campaign.get("coord_dir")
    queue_dir = campaign.get("queue_dir")
    ws = stage_info.get("workspace", "")
    stage = stage_info.get("stage", "unstarted")
    missing_parts = stage_info.get("missing_parts") or []

    coord_flag = f' --coord-dir "{coord_dir}"' if coord_dir else ""
    queue_flag = f' --queue-dir "{queue_dir}"' if queue_dir else ""
    ws_flag = f' --workspace "{ws}"' if ws else ""
    missing_note = f"Missing part artifacts: {', '.join(missing_parts)}." if missing_parts else ""

    return (
        f"Continue MAW Hybrid Default Mode production for subchapter {subchapter} "
        f"(campaign={campaign['campaign_id']}, domain={domain}).\n"
        f"Source root: {source_root}\n"
        f"Workspace: {ws}\n"
        f"Current verified stage on disk: {stage}. {missing_note}\n"
        "Preserve all already-completed artifacts in the workspace and do NOT redo finished stages.\n"
        "Use `python -m selenium_pipeline.hybrid_runner`:\n"
        f"- If unstarted: run `prepare --source-root \"{source_root}\" --subchapter {subchapter}{ws_flag}{coord_flag}`.\n"
        f"- If prepared_needs_outline: inspect source.pdf, write outline_reviewed.json, then run `plan`.\n"
        f"- If outlined_needs_plan: run `plan --source-root \"{source_root}\" --subchapter {subchapter}{ws_flag}`.\n"
        "- If planned_needs_authoring: author missing storyboard_authored.json and slides.tex, then run `preflight`.\n"
        "- Visually inspect every page of each compiled slides.pdf with MediaResolution='low' and resolve any layout issues.\n"
        "- IMPORTANT: Once preflight and visual PDF inspection pass, DO NOT run TTS/FFmpeg synchronously. "
        "Hand off all deterministic finishing stages to the detached Python worker by running:\n"
        f"  `python -m selenium_pipeline.hybrid_runner enqueue-finish --source-root \"{source_root}\" "
        f"--subchapter {subchapter} --domain {domain}{ws_flag}{coord_flag}{queue_flag}`\n"
        "Stop cleanly after enqueue-finish confirms ENQUEUED or ALREADY_QUEUED."
    )


def _find_host_unfinished_claim(
    coord: SubchapterClaimCoordinator,
    source_root: Path,
    chapters: list[int] | None,
    skip: set[str],
    queue_dir: Path,
) -> tuple[str, dict[str, Any]] | None:
    status = coord.fleet_status(source_root, chapters=chapters, skip=skip)
    for item in status["active_claims"]:
        if item.get("host") != coord.host:
            continue
        sub = str(item["subchapter"])
        stage_info = inspect_subchapter_stage(source_root, sub, queue_dir=queue_dir)
        if stage_info["stage"] in ("published", "finish_queued", "finish_running"):
            continue
        return sub, stage_info
    return None


def _reconcile_exited_session(
    campaign_path: Path,
    campaign: dict[str, Any],
    *,
    now_dt: datetime,
    coord: SubchapterClaimCoordinator,
    queue_dir: Path,
    drain_worker_fn: Callable[[Path], dict[str, Any]] | None,
    spawn_worker_fn: Callable[[Path], dict[str, Any]] | None,
    inline_drain_finish: bool,
) -> dict[str, Any]:
    session = campaign["active_session"]
    sub = str(session["subchapter"])
    stage_before = str(session.get("stage_before", "unstarted"))
    result_path = Path(session["result_path"]) if session.get("result_path") else None
    log_path = Path(session["log_path"]) if session.get("log_path") else None

    result_data = _read_json(result_path) if result_path and result_path.is_file() else None
    log_text = ""
    if log_path and log_path.is_file():
        try:
            log_text = log_path.read_text(encoding="utf-8", errors="replace")[-12000:]
        except OSError:
            log_text = ""

    combined_text = "\n".join(
        part for part in (
            str((result_data or {}).get("stdout_tail", "")),
            str((result_data or {}).get("stderr_tail", "")),
            log_text,
        ) if part
    )
    exit_code = (result_data or {}).get("exit_code")
    stage_after_info = inspect_subchapter_stage(Path(campaign["source_root"]), sub, queue_dir=queue_dir)
    stage_after = stage_after_info["stage"]

    auth_hit = bool((result_data or {}).get("auth_required")) or is_auth_required(combined_text)
    quota_info = (result_data or {}).get("quota_info")
    if not isinstance(quota_info, dict) or not quota_info.get("is_quota_halt"):
        quota_info = parse_quota_halt_info(combined_text, now=now_dt)

    campaign["active_session"] = None

    if quota_info.get("is_quota_halt"):
        scope = str(quota_info.get("quota_scope") or "unknown")
        resume_after_utc = quota_info.get("resume_after_utc")
        campaign["status"] = "HELD_QUOTA_WAIT"
        campaign["quota_state"] = {
            "halted": True,
            "quota_scope": scope,
            "paused_utc": _iso_utc(now_dt),
            "resume_after_utc": resume_after_utc,
            "reason": f"agy_session_quota_halt:{scope}",
            "reset_source": quota_info.get("reset_source"),
        }
        claim_action = None
        if stage_after not in ("published", "finish_queued", "finish_running"):
            claim_action = coord.pause_claim_for_quota(
                Path(campaign["source_root"]),
                sub,
                quota_scope=scope,
                resume_after_utc=resume_after_utc,
                last_completed_stage=stage_after,
                workspace=Path(stage_after_info["workspace"]),
                release_for_other_pcs=bool(campaign.get("release_unauthored_claims_on_quota_halt", False)),
                now_epoch=now_dt.timestamp(),
            )
        campaign["last_decision"] = "RECORDED_QUOTA_HALT"
        _save_campaign(campaign_path, campaign)
        _append_event(
            campaign_path,
            {
                "event": "RECORDED_QUOTA_HALT",
                "subchapter": sub,
                "quota_scope": scope,
                "resume_after_utc": resume_after_utc,
                "stage_after": stage_after,
                "claim_action": claim_action,
            },
        )
        return {
            "decision": "RECORDED_QUOTA_HALT",
            "subchapter": sub,
            "quota_scope": scope,
            "resume_after_utc": resume_after_utc,
            "stage_after": stage_after,
            "claim_action": claim_action,
        }

    if auth_hit:
        campaign["status"] = "HELD_AUTH_REQUIRED"
        campaign["last_decision"] = "HELD_AUTH_REQUIRED"
        _save_campaign(campaign_path, campaign)
        _append_event(campaign_path, {"event": "HELD_AUTH_REQUIRED", "subchapter": sub})
        return {"decision": "HELD_AUTH_REQUIRED", "subchapter": sub}

    progressed = (stage_after != stage_before) or (stage_after in ("published", "finish_queued", "finish_running"))
    if exit_code == 0 or progressed:
        campaign["consecutive_failures"] = 0
        campaign["quota_state"]["halted"] = False
        campaign["status"] = "READY"
        campaign["last_decision"] = "SESSION_COMPLETED_OR_PROGRESSED"
        _save_campaign(campaign_path, campaign)
        _append_event(
            campaign_path,
            {
                "event": "SESSION_RECONCILED_OK",
                "subchapter": sub,
                "exit_code": exit_code,
                "stage_before": stage_before,
                "stage_after": stage_after,
            },
        )
        fq = finish_queue_status(queue_dir)
        if fq["pending_count"] > 0 and not fq["worker_running"]:
            if inline_drain_finish and drain_worker_fn is not None:
                drain_worker_fn(queue_dir)
            elif spawn_worker_fn is not None:
                spawn_worker_fn(queue_dir)
        return {
            "decision": "SESSION_RECONCILED_OK",
            "subchapter": sub,
            "stage_before": stage_before,
            "stage_after": stage_after,
            "exit_code": exit_code,
        }

    failures = int(campaign.get("consecutive_failures", 0) or 0) + 1
    campaign["consecutive_failures"] = failures
    max_fail = int(campaign.get("max_consecutive_failures", DEFAULT_MAX_CONSECUTIVE_FAILURES))
    if failures >= max_fail:
        campaign["status"] = "HELD_FAILURE"
        decision = "HELD_FAILURE"
    else:
        campaign["status"] = "READY"
        decision = "SESSION_FAILED_RETRYABLE"
    campaign["last_decision"] = decision
    _save_campaign(campaign_path, campaign)
    _append_event(
        campaign_path,
        {
            "event": decision,
            "subchapter": sub,
            "exit_code": exit_code,
            "consecutive_failures": failures,
            "max_consecutive_failures": max_fail,
        },
    )
    return {
        "decision": decision,
        "subchapter": sub,
        "exit_code": exit_code,
        "consecutive_failures": failures,
        "max_consecutive_failures": max_fail,
    }


def _default_spawn_agy_session(campaign_path: Path, intent: dict[str, Any]) -> int:
    cmd = [
        sys.executable,
        "-m",
        "selenium_pipeline.antigravity_campaign_supervisor",
        "run-session",
        "--campaign-file",
        str(campaign_path),
        "--intent-id",
        str(intent["intent_id"]),
    ]
    log_path = Path(intent["log_path"])
    log_path.parent.mkdir(parents=True, exist_ok=True)
    kwargs: dict[str, Any] = {
        "cwd": str(REPO_ROOT),
        "stdin": subprocess.DEVNULL,
        "close_fds": True,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        )
    else:
        kwargs["start_new_session"] = True
    with open(log_path, "ab") as log_f:
        proc = subprocess.Popen(cmd, stdout=log_f, stderr=subprocess.STDOUT, **kwargs)
    return int(proc.pid)


def run_agy_session(
    campaign_path: Path,
    intent_id: str,
    *,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> dict[str, Any]:
    """Execute one pre-registered ``agy`` headless session intent and persist its result."""
    cpath = Path(campaign_path).expanduser().resolve()
    campaign = _load_campaign(cpath)
    session = campaign.get("active_session") or {}
    if session.get("intent_id") != intent_id:
        raise RuntimeError(f"Intent mismatch for {cpath}: expected {intent_id}, got {session.get('intent_id')}")

    prompt_path = Path(session["prompt_path"])
    result_path = Path(session["result_path"])
    log_path = Path(session["log_path"])
    prompt_text = prompt_path.read_text(encoding="utf-8")

    agy_exe = find_agy_executable(campaign.get("agy_executable"))
    if not agy_exe:
        err_payload = {
            "intent_id": intent_id,
            "subchapter": session["subchapter"],
            "exit_code": 127,
            "finished_utc": _iso_utc(_utc_now()),
            "stdout_tail": "",
            "stderr_tail": "AGY_EXECUTABLE_NOT_FOUND",
            "quota_info": {"is_quota_halt": False},
            "auth_required": False,
        }
        _atomic_write_json(result_path, err_payload)
        return err_payload

    cmd = [
        agy_exe,
        "-p",
        prompt_text,
        "--mode",
        str(campaign.get("agy_mode") or "accept-edits"),
        "--add-dir",
        str(campaign["source_root"]),
    ]
    if campaign.get("agy_model"):
        cmd.extend(["--model", str(campaign["agy_model"])])
    if campaign.get("agy_effort"):
        cmd.extend(["--effort", str(campaign["agy_effort"])])
    if campaign.get("dangerously_skip_permissions"):
        cmd.append("--dangerously-skip-permissions")

    proc = runner(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True, check=False)
    stdout_text = proc.stdout or ""
    stderr_text = proc.stderr or ""
    with open(log_path, "a", encoding="utf-8") as lf:
        lf.write(f"\n=== AGY STDOUT ({intent_id}) ===\n{stdout_text}\n=== AGY STDERR ===\n{stderr_text}\n")

    combined = f"{stdout_text}\n{stderr_text}"
    res_payload = {
        "intent_id": intent_id,
        "subchapter": session["subchapter"],
        "exit_code": int(proc.returncode),
        "finished_utc": _iso_utc(_utc_now()),
        "stdout_tail": stdout_text[-4000:],
        "stderr_tail": stderr_text[-4000:],
        "quota_info": parse_quota_halt_info(combined),
        "auth_required": is_auth_required(combined),
    }
    _atomic_write_json(result_path, res_payload)

    # Immediately kick finish worker if this session enqueued a new job.
    qdir = Path(campaign["queue_dir"])
    fq = finish_queue_status(qdir)
    if fq["pending_count"] > 0 and not fq["worker_running"]:
        spawn_detached_finish_worker(qdir)
    return res_payload


def run_supervisor_tick(
    campaign_path: Path,
    *,
    now: datetime | None = None,
    dry_run: bool = False,
    inline_drain_finish: bool = False,
    probe_fn: Callable[[], dict[str, Any]] | None = None,
    spawn_agy_fn: Callable[[Path, dict[str, Any]], int] | None = None,
    spawn_worker_fn: Callable[[Path], dict[str, Any]] | None = None,
    drain_worker_fn: Callable[[Path], dict[str, Any]] | None = None,
    pid_alive_fn: Callable[[int], bool] | None = None,
) -> dict[str, Any]:
    """Run one provider-free supervisor tick for a persistent MAW campaign."""
    cpath = Path(campaign_path).expanduser().resolve()
    now_dt = _utc_now(now)
    alive = pid_alive_fn or is_pid_alive
    lock = _SupervisorLock(cpath, pid_alive_fn=alive)
    if not lock.acquire():
        return {"decision": "SUPERVISOR_LOCK_BUSY", "campaign_file": str(cpath)}

    try:
        campaign = _load_campaign(cpath)
        source_root = Path(campaign["source_root"])
        chapters = campaign.get("chapters")
        skip = set(campaign.get("skip") or [])
        coord_dir = Path(campaign["coord_dir"]) if campaign.get("coord_dir") else None
        queue_dir = Path(campaign.get("queue_dir") or microvid_finish_queue_dir())
        coord = SubchapterClaimCoordinator(
            coord_dir=coord_dir,
            source_root=source_root,
            settle_s=float(campaign.get("settle_s", 10.0)),
        )
        _drain_fn = drain_worker_fn or drain_finish_queue
        _spawn_w_fn = spawn_worker_fn or spawn_detached_finish_worker

        # Step A: Deterministic Python automation ALWAYS runs first, even during quota waits.
        reclaimed = reclaim_stale_running_jobs(queue_dir, pid_alive_fn=alive)
        fq_before = finish_queue_status(queue_dir, pid_alive_fn=alive)
        finish_action: dict[str, Any] | None = None
        if fq_before["pending_count"] > 0 and not fq_before["worker_running"]:
            if inline_drain_finish:
                finish_action = _drain_fn(queue_dir)
            elif not dry_run:
                finish_action = _spawn_w_fn(queue_dir)
        fq_after = finish_queue_status(queue_dir, pid_alive_fn=alive)

        # Step B: Reconcile any active/exited agy session.
        if campaign.get("active_session"):
            sess = campaign["active_session"]
            sess_pid = int(sess.get("pid", 0) or 0)
            if sess_pid > 0 and alive(sess_pid):
                return {
                    "decision": "SESSION_ALREADY_RUNNING",
                    "campaign_id": campaign["campaign_id"],
                    "subchapter": sess.get("subchapter"),
                    "pid": sess_pid,
                    "reclaimed_finish_jobs": reclaimed,
                    "finish_action": finish_action,
                    "finish_queue": fq_after,
                }
            rec = _reconcile_exited_session(
                cpath,
                campaign,
                now_dt=now_dt,
                coord=coord,
                queue_dir=queue_dir,
                drain_worker_fn=_drain_fn,
                spawn_worker_fn=_spawn_w_fn,
                inline_drain_finish=inline_drain_finish,
            )
            rec["reclaimed_finish_jobs"] = reclaimed
            rec["finish_action"] = finish_action
            rec["finish_queue"] = finish_queue_status(queue_dir, pid_alive_fn=alive)
            if rec["decision"] in (
                "RECORDED_QUOTA_HALT",
                "HELD_AUTH_REQUIRED",
                "HELD_FAILURE",
                "SESSION_FAILED_RETRYABLE",
            ):
                return rec
            campaign = _load_campaign(cpath)

        # Step C: Terminal or manually held campaign state.
        fleet = coord.fleet_status(source_root, chapters=chapters, skip=skip)
        if (
            fleet["total"] > 0
            and fleet["published_count"] >= fleet["total"]
            and fq_after["pending_count"] == 0
            and fq_after["running_count"] == 0
        ):
            campaign["status"] = "COMPLETED"
            campaign["last_decision"] = "CAMPAIGN_COMPLETED"
            _save_campaign(cpath, campaign)
            _append_event(cpath, {"event": "CAMPAIGN_COMPLETED", "published_count": fleet["published_count"]})
            return {
                "decision": "CAMPAIGN_COMPLETED",
                "campaign_id": campaign["campaign_id"],
                "fleet": fleet,
                "finish_action": finish_action,
                "finish_queue": fq_after,
            }

        cur_status = str(campaign.get("status", "READY"))
        if cur_status in _TERMINAL_OR_HELD_STATUSES:
            return {
                "decision": cur_status,
                "campaign_id": campaign["campaign_id"],
                "finish_action": finish_action,
                "finish_queue": fq_after,
            }

        # Step D: Respect persisted quota wait window (zero LLM / agy calls while waiting).
        qstate = campaign.get("quota_state") or {}
        if qstate.get("halted"):
            resume_dt = _parse_iso_utc(qstate.get("resume_after_utc"))
            if resume_dt is not None and now_dt < resume_dt:
                campaign["status"] = "HELD_QUOTA_WAIT"
                campaign["last_decision"] = "HELD_QUOTA_WAIT"
                _save_campaign(cpath, campaign)
                return {
                    "decision": "HELD_QUOTA_WAIT",
                    "campaign_id": campaign["campaign_id"],
                    "quota_scope": qstate.get("quota_scope"),
                    "resume_after_utc": qstate.get("resume_after_utc"),
                    "finish_action": finish_action,
                    "finish_queue": fq_after,
                }

        # Step E: Confirm there is work needing Antigravity before probing/spawning.
        existing_host_work = _find_host_unfinished_claim(coord, source_root, chapters, skip, queue_dir)
        unclaimed_needing_agy = [
            sub for sub in fleet["unclaimed"]
            if inspect_subchapter_stage(source_root, sub, queue_dir=queue_dir)["stage"]
            not in ("published", "finish_queued", "finish_running")
        ]
        if existing_host_work is None and not unclaimed_needing_agy:
            return {
                "decision": "WAITING_FOR_FINISH_QUEUE_OR_PEERS",
                "campaign_id": campaign["campaign_id"],
                "finish_action": finish_action,
                "finish_queue": fq_after,
                "fleet": fleet,
            }

        # Step F: Read-only agy usage probe.
        if probe_fn is not None:
            probe = probe_fn()
        else:
            agy_exe = find_agy_executable(campaign.get("agy_executable"))
            if not agy_exe:
                probe = {
                    "status": "PROBE_UNAVAILABLE",
                    "raw_excerpt": "AGY_EXECUTABLE_NOT_FOUND",
                }
            else:
                probe = probe_agy_quota(agy_exe, now=now_dt)

        pstatus = str(probe.get("status", "PROBE_UNAVAILABLE"))
        if pstatus == "EXHAUSTED":
            campaign["status"] = "HELD_QUOTA_WAIT"
            campaign["quota_state"] = {
                "halted": True,
                "quota_scope": probe.get("quota_scope") or "unknown",
                "paused_utc": _iso_utc(now_dt),
                "resume_after_utc": probe.get("resume_after_utc"),
                "reason": "agy_usage_probe_exhausted",
            }
            campaign["last_decision"] = "HELD_QUOTA_WAIT_PROBE"
            _save_campaign(cpath, campaign)
            return {
                "decision": "HELD_QUOTA_WAIT_PROBE",
                "campaign_id": campaign["campaign_id"],
                "probe": probe,
                "finish_action": finish_action,
                "finish_queue": fq_after,
            }
        if pstatus == "AUTH_REQUIRED":
            campaign["status"] = "HELD_AUTH_REQUIRED"
            campaign["last_decision"] = "HELD_AUTH_REQUIRED"
            _save_campaign(cpath, campaign)
            return {
                "decision": "HELD_AUTH_REQUIRED",
                "campaign_id": campaign["campaign_id"],
                "probe": probe,
                "finish_action": finish_action,
                "finish_queue": fq_after,
            }
        if pstatus == "PROBE_UNAVAILABLE" and qstate.get("halted"):
            resume_dt = _parse_iso_utc(qstate.get("resume_after_utc"))
            if resume_dt is None or now_dt < resume_dt:
                return {
                    "decision": "HELD_QUOTA_PROBE_UNAVAILABLE",
                    "campaign_id": campaign["campaign_id"],
                    "probe": probe,
                    "finish_action": finish_action,
                    "finish_queue": fq_after,
                }

        # Step G: Select/claim subchapter and dispatch detached agy session with durable intent.
        if existing_host_work is not None:
            target_sub, stage_info = existing_host_work
            if not dry_run:
                coord.update_claim_metadata(source_root, target_sub, state="active", stage=stage_info["stage"])
        else:
            target_sub = unclaimed_needing_agy[0]
            stage_info = inspect_subchapter_stage(source_root, target_sub, queue_dir=queue_dir)
            if not dry_run:
                lease = coord.claim_subchapter(
                    source_root,
                    target_sub,
                    allow_same_host_reclaim=True,
                    raise_on_conflict=False,
                )
                if lease is None:
                    return {
                        "decision": "WAITING_FOR_FINISH_QUEUE_OR_PEERS",
                        "campaign_id": campaign["campaign_id"],
                        "finish_action": finish_action,
                        "finish_queue": fq_after,
                    }

        if dry_run:
            return {
                "decision": "DRY_RUN_READY_TO_DISPATCH",
                "campaign_id": campaign["campaign_id"],
                "subchapter": target_sub,
                "stage_info": stage_info,
                "probe": probe,
                "finish_action": finish_action,
                "finish_queue": fq_after,
            }

        sessions_dir = cpath.parent / f"{safe_slug(campaign['campaign_id'])}_sessions"
        sessions_dir.mkdir(parents=True, exist_ok=True)
        intent_id = f"{_utc_stamp()}_{uuid.uuid4().hex[:8]}"
        prompt_path = sessions_dir / f"{intent_id}.prompt.txt"
        log_path = sessions_dir / f"{intent_id}.log"
        result_path = sessions_dir / f"{intent_id}.result.json"

        prompt_text = build_resume_prompt(campaign, target_sub, stage_info)
        prompt_path.write_text(prompt_text, encoding="utf-8")

        intent = {
            "intent_id": intent_id,
            "subchapter": target_sub,
            "stage_before": stage_info["stage"],
            "prompt_path": str(prompt_path),
            "log_path": str(log_path),
            "result_path": str(result_path),
            "dispatched_utc": _iso_utc(now_dt),
            "pid": None,
        }
        campaign["active_session"] = intent
        campaign["status"] = "ACTIVE"
        campaign["quota_state"]["halted"] = False
        campaign["last_decision"] = "DISPATCHING_AGY_SESSION"
        _save_campaign(cpath, campaign)

        spawner = spawn_agy_fn or _default_spawn_agy_session
        pid = int(spawner(cpath, intent))
        campaign["active_session"]["pid"] = pid
        campaign["last_decision"] = "DISPATCHED_AGY_SESSION"
        _save_campaign(cpath, campaign)
        _append_event(
            cpath,
            {
                "event": "DISPATCHED_AGY_SESSION",
                "intent_id": intent_id,
                "subchapter": target_sub,
                "stage_before": stage_info["stage"],
                "pid": pid,
            },
        )
        return {
            "decision": "DISPATCHED_AGY_SESSION",
            "campaign_id": campaign["campaign_id"],
            "intent_id": intent_id,
            "subchapter": target_sub,
            "stage_before": stage_info["stage"],
            "pid": pid,
            "finish_action": finish_action,
            "finish_queue": fq_after,
        }
    finally:
        lock.release()


def record_manual_quota_halt(
    campaign_path: Path,
    *,
    message: str,
    now: datetime | None = None,
    release_for_other_pcs: bool | None = None,
) -> dict[str, Any]:
    """Manually record a quota halt (e.g. from an interactive session) into campaign state."""
    cpath = Path(campaign_path).expanduser().resolve()
    now_dt = _utc_now(now)
    campaign = _load_campaign(cpath)
    qinfo = parse_quota_halt_info(message, now=now_dt)
    scope = str(qinfo.get("quota_scope") or _detect_quota_scope(message))
    resume_after = qinfo.get("resume_after_utc")
    if not resume_after:
        resume_after = _iso_utc(now_dt + timedelta(seconds=_FALLBACK_COOLDOWN_S.get(scope, 1800)))

    campaign["status"] = "HELD_QUOTA_WAIT"
    campaign["quota_state"] = {
        "halted": True,
        "quota_scope": scope,
        "paused_utc": _iso_utc(now_dt),
        "resume_after_utc": resume_after,
        "reason": "manual_quota_halt_recorded",
        "reset_source": qinfo.get("reset_source") or f"fallback_cooldown_{scope}",
    }
    campaign["last_decision"] = "HELD_QUOTA_WAIT"
    _save_campaign(cpath, campaign)

    coord = SubchapterClaimCoordinator(
        coord_dir=Path(campaign["coord_dir"]) if campaign.get("coord_dir") else None,
        source_root=Path(campaign["source_root"]),
    )
    queue_dir = Path(campaign.get("queue_dir") or microvid_finish_queue_dir())
    release_flag = (
        bool(campaign.get("release_unauthored_claims_on_quota_halt", False))
        if release_for_other_pcs is None
        else bool(release_for_other_pcs)
    )
    claim_actions: list[dict[str, Any]] = []
    fleet = coord.fleet_status(
        Path(campaign["source_root"]),
        chapters=campaign.get("chapters"),
        skip=set(campaign.get("skip") or []),
    )
    for item in fleet["active_claims"]:
        if item.get("host") != coord.host:
            continue
        sub = str(item["subchapter"])
        stage_info = inspect_subchapter_stage(Path(campaign["source_root"]), sub, queue_dir=queue_dir)
        if stage_info["stage"] in ("published", "finish_queued", "finish_running"):
            continue
        claim_actions.append(
            coord.pause_claim_for_quota(
                Path(campaign["source_root"]),
                sub,
                quota_scope=scope,
                resume_after_utc=resume_after,
                last_completed_stage=stage_info["stage"],
                workspace=Path(stage_info["workspace"]),
                release_for_other_pcs=release_flag,
                now_epoch=now_dt.timestamp(),
            )
        )
    return {
        "status": "HELD_QUOTA_WAIT",
        "quota_scope": scope,
        "resume_after_utc": resume_after,
        "claim_actions": claim_actions,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Provider-free native Windows campaign supervisor & Antigravity auto-resume"
    )
    ap.add_argument("action", choices=("init", "tick", "status", "record-quota-halt", "clear-hold", "run-session"))
    ap.add_argument("--campaign-id", default="default")
    ap.add_argument("--campaign-file", type=Path, default=None)
    ap.add_argument("--source-root", type=Path, default=None)
    ap.add_argument("--chapters", default=None)
    ap.add_argument("--skip", default="")
    ap.add_argument("--domain", default="physics")
    ap.add_argument("--coord-dir", type=Path, default=None)
    ap.add_argument("--queue-dir", type=Path, default=None)
    ap.add_argument("--agy-exe", default=None)
    ap.add_argument("--agy-mode", default="accept-edits")
    ap.add_argument("--agy-model", default=None)
    ap.add_argument("--agy-effort", default=None)
    ap.add_argument("--dangerously-skip-permissions", action="store_true")
    ap.add_argument("--release-on-quota", action="store_true")
    ap.add_argument("--max-consecutive-failures", type=int, default=DEFAULT_MAX_CONSECUTIVE_FAILURES)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--inline-drain-finish", action="store_true")
    ap.add_argument("--message", default="")
    ap.add_argument("--intent-id", default="")
    args = ap.parse_args(argv)

    cpath = (
        Path(args.campaign_file).expanduser().resolve()
        if args.campaign_file is not None
        else default_campaign_path(args.campaign_id)
    )

    if args.action == "init":
        if not args.source_root:
            ap.error("init requires --source-root")
        res = init_campaign(
            campaign_id=args.campaign_id,
            source_root=args.source_root,
            chapters=args.chapters,
            skip=args.skip,
            domain=args.domain,
            coord_dir=args.coord_dir,
            queue_dir=args.queue_dir,
            campaign_file=cpath,
            agy_executable=args.agy_exe,
            agy_mode=args.agy_mode,
            agy_model=args.agy_model,
            agy_effort=args.agy_effort,
            dangerously_skip_permissions=args.dangerously_skip_permissions,
            release_unauthored_claims_on_quota_halt=args.release_on_quota,
            max_consecutive_failures=args.max_consecutive_failures,
        )
    elif args.action == "tick":
        res = run_supervisor_tick(
            cpath,
            dry_run=args.dry_run,
            inline_drain_finish=args.inline_drain_finish,
        )
    elif args.action == "status":
        camp = _load_campaign(cpath)
        qdir = Path(camp.get("queue_dir") or microvid_finish_queue_dir())
        res = {
            "campaign_file": str(cpath),
            "campaign": camp,
            "finish_queue": finish_queue_status(qdir),
        }
    elif args.action == "record-quota-halt":
        if not args.message:
            ap.error("record-quota-halt requires --message")
        res = record_manual_quota_halt(cpath, message=args.message)
    elif args.action == "clear-hold":
        camp = _load_campaign(cpath)
        camp["status"] = "READY"
        camp["consecutive_failures"] = 0
        camp["quota_state"]["halted"] = False
        camp["last_decision"] = "HOLD_CLEARED"
        _save_campaign(cpath, camp)
        _append_event(cpath, {"event": "HOLD_CLEARED"})
        res = {"status": "READY", "campaign_file": str(cpath)}
    else:
        if not args.intent_id:
            ap.error("run-session requires --intent-id")
        res = run_agy_session(cpath, args.intent_id)

    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
