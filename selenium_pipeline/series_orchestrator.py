"""Unified multidisciplinary multipart series orchestrator for MicroGen_AI_Web.

Connects the Blueprint v1/v2 building blocks behind one deterministic,
hash-verified staging workspace and CLI without modifying source.pdf,
altering legacy runner.py defaults, invoking live paid/browser APIs, or
claiming human academic review / student publication.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
from typing import Any

from .beamer_anchor_contract import verify_tex_anchor_coverage
from .domains import DomainProfile, ProfileError, load_profile
from .gemini_response_recovery import read_quarantined_response
from .highlight_video_preview import HighlightVideoError, compose_highlight_preview
from .hybrid_mode_contract import (
    DEFAULT_COURSE_GENERATION_MODE,
    EXPECTED_POLICY_ID as HYBRID_POLICY_ID,
)
from .lecture_release_gate import (
    ReleaseGateError,
    evaluate_automated_student_release,
    verify_student_release_receipt,
)
from .pdf_element_geometry import (
    ElementGeometryError,
    extract_element_geometry,
    strip_instrumentation_links,
)
from .planning.draft_outline import draft_page_outline
from .planning.lesson_planner import LessonPlanError, plan_series, validate_outline
from .planning.source_scan import SourceScanError, scan_pdf
from .production_video_contract import VideoContractError, verify_series
from .series_bridge import (
    SeriesBridgeError,
    accept_legacy_tts_batch,
    prepare_authoring_bundle,
    stage_tts_job,
)
from .series_gemini import request_storyboard_candidate
from .speech_segment_timing import build_segment_timeline
from .storyboard_authoring import build_authoring_brief, draft_storyboard
from .storyboard_gate import StoryboardError, canonical_sha256, inspect_storyboard

SCHEMA_VERSION = 1
STATE_FILENAME = "series_state.json"
_PART_ID_RE = re.compile(r"^part_[0-9]{2}$")


class SeriesOrchestratorError(ValueError):
    """Fail-closed error for stale upstream hashes, unsafe paths, or contract violations."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise SeriesOrchestratorError(message)


def _strict_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, val in pairs:
        if key in out:
            raise SeriesOrchestratorError(f"Duplicate JSON key: {key}")
        out[key] = val
    return out


def _read_json(path: Path, *, allow_list: bool = False) -> Any:
    _require(
        path.is_file() and not path.is_symlink() and path.stat().st_size <= 10_000_000,
        f"Missing, symlinked, or oversized JSON file: {path}",
    )
    try:
        obj = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_strict_pairs)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise SeriesOrchestratorError(f"Invalid JSON in {path}: {exc}") from exc
    if allow_list:
        _require(isinstance(obj, (dict, list)), f"Expected JSON object or list in {path}")
    else:
        _require(isinstance(obj, dict), f"Expected JSON object in {path}")
    return obj


def _write_json_new(path: Path, data: dict[str, Any] | list[Any]) -> None:
    _require(path.parent.is_dir(), f"Parent directory does not exist: {path.parent}")
    _require(not path.exists() and not path.is_symlink(), f"Refusing to overwrite existing output: {path}")
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def _write_text_new(path: Path, text: str) -> None:
    _require(path.parent.is_dir(), f"Parent directory does not exist: {path.parent}")
    _require(not path.exists() and not path.is_symlink(), f"Refusing to overwrite existing output: {path}")
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _write_state(workspace: Path, state: dict[str, Any]) -> None:
    state_path = workspace / STATE_FILENAME
    tmp_path = workspace / f".{STATE_FILENAME}.tmp"
    payload = json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    tmp_path.write_text(payload, encoding="utf-8", newline="\n")
    tmp_path.replace(state_path)


def _sha256_file(path: Path) -> str:
    _require(path.is_file() and not path.is_symlink(), f"Missing file for digest: {path}")
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _validate_workspace_isolation(workspace: Path, source_root: Path) -> Path:
    ws_raw = workspace.expanduser()
    _require(not ws_raw.is_symlink(), "Workspace must not be a symlink")
    ws = ws_raw.resolve()
    sr = source_root.expanduser().resolve()
    _require(
        not ws.is_relative_to(sr) and not sr.is_relative_to(ws),
        "Series workspace must be isolated outside source_root",
    )
    return ws


def _profile_dict(profile: DomainProfile) -> dict[str, str]:
    return {"id": profile.id, "version": profile.profile_version}


def _validate_part_id(part_id: str) -> str:
    _require(isinstance(part_id, str) and _PART_ID_RE.fullmatch(part_id) is not None,
             f"Invalid part_id: {part_id!r} (expected part_XX)")
    return part_id


def _load_or_init_state(workspace: Path, *, source_sha256: str, profile: DomainProfile) -> dict[str, Any]:
    state_path = workspace / STATE_FILENAME
    if state_path.is_file():
        return _read_json(state_path)
    return {
        "schema_version": SCHEMA_VERSION,
        "source_sha256": source_sha256,
        "profile": _profile_dict(profile),
        "outline_sha256": None,
        "plan_sha256": None,
        "parts": {},
        "human_academic_review_verified": False,
        "student_published": False,
    }


def assess_series_workspace(
    *,
    source_root: Path,
    source_pdf: Path,
    workspace: Path,
    domain: str | None = None,
    profile_file: Path | None = None,
    outline_path: Path | None = None,
) -> dict[str, Any]:
    """Read-only workspace audit with automatic upstream hash invalidation detection."""
    ws = _validate_workspace_isolation(workspace, source_root)
    profile = load_profile(domain, profile_file=profile_file)
    scan = scan_pdf(source_pdf, source_root=source_root)
    current_source_sha = scan["source_sha256"]
    expected_profile = _profile_dict(profile)

    outline_sha: str | None = None
    if outline_path is not None:
        outline_obj = _read_json(outline_path)
        outline_sha = canonical_sha256(outline_obj)

    state_path = ws / STATE_FILENAME
    recorded_state = _read_json(state_path) if state_path.is_file() else None

    stale_stages: list[str] = []
    stages: dict[str, str] = {}

    scan_file = ws / "source_scan.json"
    if not scan_file.is_file():
        stages["source_scan"] = "PENDING"
    else:
        saved_scan = _read_json(scan_file)
        if saved_scan.get("source_sha256") != current_source_sha:
            stages["source_scan"] = "STALE_UPSTREAM_CHANGED"
            stale_stages.append("source_scan")
        else:
            stages["source_scan"] = "COMPLETED"

    draft_file = ws / "outline_draft.json"
    stages["outline_draft"] = "COMPLETED" if draft_file.is_file() else "PENDING"

    plan_file = ws / "lesson_plan.json"
    plan_obj: dict[str, Any] | None = None
    plan_sha: str | None = None
    plan_stale = False
    if not plan_file.is_file():
        stages["lesson_plan"] = "PENDING"
    else:
        plan_obj = _read_json(plan_file)
        plan_sha = canonical_sha256(plan_obj)
        recorded_outline_sha = recorded_state.get("outline_sha256") if recorded_state else None
        outline_drifted = (
            outline_sha is not None
            and recorded_outline_sha is not None
            and outline_sha != recorded_outline_sha
        )
        if (
            plan_obj.get("source_sha256") != current_source_sha
            or plan_obj.get("profile") != expected_profile
            or outline_drifted
        ):
            stages["lesson_plan"] = "STALE_UPSTREAM_CHANGED"
            stale_stages.append("lesson_plan")
            plan_stale = True
        else:
            stages["lesson_plan"] = "COMPLETED"

    parts_status: dict[str, dict[str, str]] = {}
    if plan_obj is not None:
        for part in plan_obj.get("parts", []):
            pid = part.get("part_id")
            if not isinstance(pid, str):
                continue
            pdir = ws / "parts" / pid
            pstate: dict[str, str] = {}
            manifest_path = pdir / "authoring_bundle" / "part_authoring_manifest.json"
            if not manifest_path.is_file():
                pstate["authoring_bundle"] = "STALE_UPSTREAM_CHANGED" if plan_stale else "PENDING"
            else:
                manifest = _read_json(manifest_path)
                if (
                    plan_stale
                    or manifest.get("source_sha256") != current_source_sha
                    or manifest.get("plan_sha256") != plan_sha
                ):
                    pstate["authoring_bundle"] = "STALE_UPSTREAM_CHANGED"
                    stale_stages.append(f"{pid}.authoring_bundle")
                else:
                    pstate["authoring_bundle"] = "COMPLETED"

            candidate_path = pdir / "storyboard_candidate.json"
            if not candidate_path.is_file():
                pstate["storyboard_candidate"] = "STALE_UPSTREAM_CHANGED" if plan_stale else "PENDING"
            else:
                pstate["storyboard_candidate"] = "STALE_UPSTREAM_CHANGED" if plan_stale else "COMPLETED"
                if plan_stale:
                    stale_stages.append(f"{pid}.storyboard_candidate")

            audit_path = pdir / "storyboard_audit.json"
            tts_manifest_path = pdir / "tts_job" / "tts_job_manifest.json"
            timeline_path = pdir / "narration_timeline.json"
            audit_obj = _read_json(audit_path) if audit_path.is_file() else None
            tts_manifest_obj = _read_json(tts_manifest_path) if tts_manifest_path.is_file() else None
            timeline_obj = _read_json(timeline_path) if timeline_path.is_file() else None
            audit_sha = audit_obj.get("storyboard_sha256") if audit_obj is not None else None
            tts_sha = tts_manifest_obj.get("storyboard_sha256") if tts_manifest_obj is not None else None
            timeline_sha = timeline_obj.get("storyboard_sha256") if timeline_obj is not None else None

            if audit_obj is None:
                pstate["storyboard_audit"] = "STALE_UPSTREAM_CHANGED" if plan_stale else "PENDING"
            else:
                audit_drifted = (
                    (tts_sha is not None and audit_sha != tts_sha)
                    or (timeline_sha is not None and audit_sha != timeline_sha)
                )
                if plan_stale or audit_obj.get("plan_sha256") != plan_sha or audit_drifted:
                    pstate["storyboard_audit"] = "STALE_UPSTREAM_CHANGED"
                    stale_stages.append(f"{pid}.storyboard_audit")
                else:
                    pstate["storyboard_audit"] = "COMPLETED"

            if tts_manifest_obj is None:
                pstate["tts_job"] = "STALE_UPSTREAM_CHANGED" if plan_stale else "PENDING"
            else:
                pstate["tts_job"] = "STALE_UPSTREAM_CHANGED" if plan_stale else "COMPLETED"
                if plan_stale:
                    stale_stages.append(f"{pid}.tts_job")

            wav_manifest_path = pdir / "wav_manifest.json"
            if not wav_manifest_path.is_file():
                pstate["wav_manifest"] = "STALE_UPSTREAM_CHANGED" if plan_stale else "PENDING"
            else:
                pstate["wav_manifest"] = "STALE_UPSTREAM_CHANGED" if plan_stale else "COMPLETED"
                if plan_stale:
                    stale_stages.append(f"{pid}.wav_manifest")

            preview_mp4 = pdir / f"{pid}_preview.mp4"
            video_receipt = pdir / "highlight_video_receipt.json"
            if not (preview_mp4.is_file() and video_receipt.is_file()):
                pstate["highlight_video"] = "STALE_UPSTREAM_CHANGED" if plan_stale else "PENDING"
            else:
                video_drifted = (
                    timeline_obj is None
                    or (tts_sha is not None and timeline_sha != tts_sha)
                    or (tts_sha is None and audit_sha is not None and timeline_sha != audit_sha)
                )
                if plan_stale or video_drifted:
                    pstate["highlight_video"] = "STALE_UPSTREAM_CHANGED"
                    stale_stages.append(f"{pid}.highlight_video")
                else:
                    pstate["highlight_video"] = "COMPLETED"

            parts_status[pid] = pstate

    if stale_stages:
        next_action = "REBUILD_IN_FRESH_WORKSPACE_UPSTREAM_CHANGED"
    elif stages["lesson_plan"] != "COMPLETED":
        next_action = "RUN_PLAN_WITH_REVIEWED_OUTLINE" if stages["outline_draft"] == "COMPLETED" else "RUN_PLAN_OR_DRAFT_OUTLINE"
    elif any(ps["authoring_bundle"] != "COMPLETED" for ps in parts_status.values()):
        next_action = "RUN_PREPARE_PARTS"
    elif any(ps["storyboard_audit"] != "COMPLETED" for ps in parts_status.values()):
        next_action = "AUTHOR_AND_INSPECT_PART_STORYBOARDS"
    elif any(
        ps["highlight_video"] != "COMPLETED" and ps["wav_manifest"] != "COMPLETED"
        for ps in parts_status.values()
    ):
        next_action = "STAGE_AND_ACCEPT_PART_TTS"
    elif any(ps["highlight_video"] != "COMPLETED" for ps in parts_status.values()):
        next_action = "COMPOSE_PART_HIGHLIGHT_VIDEOS"
    else:
        next_action = "READY_FOR_INDEPENDENT_G2_G3_ACADEMIC_ACCEPTANCE"

    return {
        "schema_version": SCHEMA_VERSION,
        "default_generation_mode": DEFAULT_COURSE_GENERATION_MODE,
        "hybrid_policy_id": HYBRID_POLICY_ID,
        "workspace": str(ws),
        "source_sha256": current_source_sha,
        "page_count": scan["page_count"],
        "profile": expected_profile,
        "stages": stages,
        "parts": parts_status,
        "stale_stages": stale_stages,
        "next_action": next_action,
        "human_academic_review_verified": False,
        "student_published": False,
    }


def run_plan_stage(
    *,
    source_root: Path,
    source_pdf: Path,
    workspace: Path,
    domain: str | None = None,
    profile_file: Path | None = None,
    outline_path: Path | None = None,
) -> dict[str, Any]:
    """Run read-only PDF scan and either draft an unreviewed outline or create lesson_plan.json."""
    ws = _validate_workspace_isolation(workspace, source_root)
    profile = load_profile(domain, profile_file=profile_file)
    scan = scan_pdf(source_pdf, source_root=source_root)
    ws.mkdir(parents=True, exist_ok=True)

    scan_file = ws / "source_scan.json"
    if scan_file.is_file():
        existing_scan = _read_json(scan_file)
        _require(
            existing_scan.get("source_sha256") == scan["source_sha256"],
            "STALE_UPSTREAM_CHANGED: existing source_scan.json has a different source_sha256; use a fresh workspace",
        )
    else:
        _write_json_new(scan_file, scan)

    state = _load_or_init_state(ws, source_sha256=scan["source_sha256"], profile=profile)
    _require(
        state.get("source_sha256") == scan["source_sha256"],
        "STALE_UPSTREAM_CHANGED: workspace state source_sha256 does not match current source.pdf",
    )

    if outline_path is None:
        draft_file = ws / "outline_draft.json"
        draft = draft_page_outline(source_pdf, scan, profile)
        _write_json_new(draft_file, draft)
        _write_state(ws, state)
        return {
            "status": "OUTLINE_DRAFT_CREATED_REVIEW_REQUIRED",
            "workspace": str(ws),
            "source_sha256": scan["source_sha256"],
            "profile": _profile_dict(profile),
            "outline_draft": str(draft_file),
            "human_academic_review_verified": False,
            "student_published": False,
        }

    outline = _read_json(outline_path)
    validate_outline(outline, scan, profile, source_pdf=source_pdf)
    plan = plan_series(outline, scan, profile, source_pdf=source_pdf)
    plan_file = ws / "lesson_plan.json"
    _write_json_new(plan_file, plan)

    state["profile"] = _profile_dict(profile)
    state["outline_sha256"] = canonical_sha256(outline)
    state["plan_sha256"] = canonical_sha256(plan)
    _write_state(ws, state)
    return {
        "status": "LESSON_PLAN_READY",
        "default_generation_mode": DEFAULT_COURSE_GENERATION_MODE,
        "hybrid_policy_id": HYBRID_POLICY_ID,
        "workspace": str(ws),
        "source_sha256": scan["source_sha256"],
        "profile": _profile_dict(profile),
        "plan_sha256": state["plan_sha256"],
        "part_count": len(plan["parts"]),
        "parts": [
            {
                "part_id": part["part_id"],
                "planned_slide_count": part["planned_slide_count"],
                "estimated_duration_s": part["estimated_duration_s"],
                "speech_budget_s": part["speech_budget_s"],
            }
            for part in plan["parts"]
        ],
        "lesson_plan": str(plan_file),
        "human_academic_review_verified": False,
        "student_published": False,
    }


def _load_verified_plan(
    *,
    source_root: Path,
    source_pdf: Path,
    workspace: Path,
    outline_path: Path,
    domain: str | None,
    profile_file: Path | None,
) -> tuple[Path, dict[str, Any], DomainProfile, dict[str, Any], dict[str, Any], dict[str, Any]]:
    ws = _validate_workspace_isolation(workspace, source_root)
    profile = load_profile(domain, profile_file=profile_file)
    scan = scan_pdf(source_pdf, source_root=source_root)
    outline = _read_json(outline_path)
    validate_outline(outline, scan, profile, source_pdf=source_pdf)

    plan_file = ws / "lesson_plan.json"
    _require(plan_file.is_file(), f"Missing lesson_plan.json in workspace: {ws}")
    plan = _read_json(plan_file)
    _require(
        plan.get("source_sha256") == scan["source_sha256"],
        "STALE_UPSTREAM_CHANGED: lesson_plan.json source_sha256 does not match source.pdf",
    )
    _require(
        plan.get("profile") == _profile_dict(profile),
        "STALE_UPSTREAM_CHANGED: lesson_plan.json profile does not match selected profile",
    )
    state = _load_or_init_state(ws, source_sha256=scan["source_sha256"], profile=profile)
    recorded_outline = state.get("outline_sha256")
    current_outline = canonical_sha256(outline)
    _require(
        recorded_outline is None or recorded_outline == current_outline,
        "STALE_UPSTREAM_CHANGED: outline.json changed after lesson_plan.json was created",
    )
    return ws, scan, profile, outline, plan, state


def run_prepare_parts(
    *,
    source_root: Path,
    source_pdf: Path,
    workspace: Path,
    outline_path: Path,
    domain: str | None = None,
    profile_file: Path | None = None,
    part_id: str | None = None,
) -> dict[str, Any]:
    """Prepare per-part storyboard drafts, authoring briefs, and isolated Gemini bundles."""
    ws, scan, profile, outline, plan, state = _load_verified_plan(
        source_root=source_root,
        source_pdf=source_pdf,
        workspace=workspace,
        outline_path=outline_path,
        domain=domain,
        profile_file=profile_file,
    )
    available = [part["part_id"] for part in plan["parts"]]
    if part_id is not None:
        _validate_part_id(part_id)
        _require(part_id in available, f"Requested part {part_id} not in lesson plan: {available}")
        selected = [part_id]
    else:
        selected = available

    prepared: dict[str, dict[str, Any]] = {}
    parts_root = ws / "parts"
    parts_root.mkdir(parents=True, exist_ok=True)

    for pid in selected:
        pdir = parts_root / pid
        pdir.mkdir(parents=True, exist_ok=True)
        scaffold = draft_storyboard(plan, outline, pid, profile)
        brief = build_authoring_brief(plan, outline, pid, profile)
        _write_json_new(pdir / "storyboard_draft.json", scaffold)
        _write_text_new(pdir / "authoring_brief.md", brief + "\n")
        bundle = prepare_authoring_bundle(
            source_root=source_root,
            source_pdf=source_pdf,
            outline=outline,
            plan=plan,
            domain=profile.id,
            part_id=pid,
            output_dir=pdir / "authoring_bundle",
            profile_file=profile_file,
        )
        prepared[pid] = {
            "storyboard_draft": str(pdir / "storyboard_draft.json"),
            "authoring_brief": str(pdir / "authoring_brief.md"),
            "authoring_bundle": str(pdir / "authoring_bundle"),
            "manifest": bundle,
        }
        state.setdefault("parts", {}).setdefault(pid, {})["authoring_bundle"] = "COMPLETED"

    _write_state(ws, state)
    return {
        "status": "PARTS_PREPARED_NOT_GENERATED",
        "workspace": str(ws),
        "source_sha256": scan["source_sha256"],
        "plan_sha256": canonical_sha256(plan),
        "prepared_parts": prepared,
        "human_academic_review_verified": False,
        "student_published": False,
    }


def run_inspect_part(
    *,
    source_root: Path,
    source_pdf: Path,
    workspace: Path,
    outline_path: Path,
    part_id: str,
    storyboard_path: Path,
    domain: str | None = None,
    profile_file: Path | None = None,
    latex_path: Path | None = None,
) -> dict[str, Any]:
    """Validate an authored part storyboard (and optional Beamer \\MGElement coverage)."""
    _validate_part_id(part_id)
    ws, scan, profile, outline, plan, state = _load_verified_plan(
        source_root=source_root,
        source_pdf=source_pdf,
        workspace=workspace,
        outline_path=outline_path,
        domain=domain,
        profile_file=profile_file,
    )
    authored = _read_json(storyboard_path)
    _require(authored.get("part_id") == part_id, f"Storyboard part_id does not match {part_id}")
    audit = inspect_storyboard(
        authored, plan, outline, profile, scan=scan, source_pdf=source_pdf,
    )
    if latex_path is not None:
        _require(
            latex_path.is_file() and not latex_path.is_symlink() and latex_path.stat().st_size <= 3_000_000,
            f"Missing or oversized LaTeX file: {latex_path}",
        )
        audit["latex_anchor_audit"] = verify_tex_anchor_coverage(
            latex_path.read_text(encoding="utf-8"), authored,
        )

    pdir = ws / "parts" / part_id
    pdir.mkdir(parents=True, exist_ok=True)
    audit_file = pdir / "storyboard_audit.json"
    _write_json_new(audit_file, audit)
    state.setdefault("parts", {}).setdefault(part_id, {})["storyboard_audit"] = "COMPLETED"
    _write_state(ws, state)
    return {
        "status": "STORYBOARD_CONTRACT_VERIFIED_UNREVIEWED",
        "workspace": str(ws),
        "part_id": part_id,
        "storyboard_audit_path": str(audit_file),
        "audit": audit,
        "human_academic_review_verified": False,
        "student_published": False,
    }


def run_recover_candidate(
    *,
    source_root: Path,
    source_pdf: Path,
    workspace: Path,
    outline_path: Path,
    part_id: str,
    quarantine_file: Path,
    domain: str | None = None,
    profile_file: Path | None = None,
) -> dict[str, Any]:
    """Recover a structurally validated storyboard candidate offline from a quarantine artifact."""
    _validate_part_id(part_id)
    ws, _scan, profile, outline, plan, state = _load_verified_plan(
        source_root=source_root,
        source_pdf=source_pdf,
        workspace=workspace,
        outline_path=outline_path,
        domain=domain,
        profile_file=profile_file,
    )
    pdir = ws / "parts" / part_id
    authoring_folder = pdir / "authoring_bundle"
    _require(authoring_folder.is_dir(), f"Missing prepared authoring bundle: {authoring_folder}")
    candidate_path = pdir / "storyboard_candidate.json"
    _require(
        not candidate_path.exists() and not candidate_path.is_symlink(),
        f"Refusing to overwrite existing storyboard candidate: {candidate_path}",
    )
    raw = read_quarantined_response(quarantine_file)
    candidate_receipt = request_storyboard_candidate(
        source_root=source_root,
        source_pdf=source_pdf,
        outline=outline,
        plan=plan,
        domain=profile.id,
        part_id=part_id,
        authoring_folder=authoring_folder,
        candidate_path=candidate_path,
        profile_file=profile_file,
        transport=lambda _instruction, _files: raw,
    )
    state.setdefault("parts", {}).setdefault(part_id, {})["storyboard_candidate"] = "COMPLETED"
    _write_state(ws, state)
    return {
        "status": "CANDIDATE_RECOVERED_REVIEW_REQUIRED",
        "workspace": str(ws),
        "part_id": part_id,
        "candidate_path": str(candidate_path),
        "candidate_receipt": candidate_receipt,
        "human_academic_review_verified": False,
        "student_published": False,
    }


def run_stage_tts(
    *,
    source_root: Path,
    source_pdf: Path,
    workspace: Path,
    outline_path: Path,
    part_id: str,
    storyboard_path: Path,
    review_receipt_path: Path,
    domain: str | None = None,
    profile_file: Path | None = None,
) -> dict[str, Any]:
    """Stage a reviewed storyboard into a self-contained, no-overwrite TTS work directory."""
    _validate_part_id(part_id)
    ws, _scan, profile, outline, plan, state = _load_verified_plan(
        source_root=source_root,
        source_pdf=source_pdf,
        workspace=workspace,
        outline_path=outline_path,
        domain=domain,
        profile_file=profile_file,
    )
    storyboard = _read_json(storyboard_path)
    review_receipt = _read_json(review_receipt_path)
    pdir = ws / "parts" / part_id
    pdir.mkdir(parents=True, exist_ok=True)
    destination = pdir / "tts_job"
    meta = stage_tts_job(
        source_root=source_root,
        source_pdf=source_pdf,
        outline=outline,
        plan=plan,
        storyboard=storyboard,
        review_receipt=review_receipt,
        domain=profile.id,
        part_id=part_id,
        destination=destination,
        profile_file=profile_file,
    )
    state.setdefault("parts", {}).setdefault(part_id, {})["tts_job"] = "COMPLETED"
    _write_state(ws, state)
    return {
        "status": "TTS_JOB_STAGED_NOT_SYNTHESIZED",
        "workspace": str(ws),
        "part_id": part_id,
        "tts_job_dir": str(destination),
        "tts_manifest": meta,
        "human_academic_review_verified": False,
        "student_published": False,
    }


def run_accept_wavs(
    *,
    workspace: Path,
    part_id: str,
    storyboard_path: Path | None = None,
    tts_folder: Path | None = None,
    pause_after_ms: int = 150,
    same_slide_pause_ms: int = 0,
) -> dict[str, Any]:
    """Validate and adapt generated PCM WAV outputs into a segment manifest JSON."""
    _validate_part_id(part_id)
    ws = workspace.expanduser().resolve()
    _require(ws.is_dir(), f"Workspace does not exist: {ws}")
    pdir = ws / "parts" / part_id
    tts_dir = tts_folder.expanduser().resolve() if tts_folder is not None else pdir / "tts_job"
    _require(tts_dir.is_dir(), f"TTS job directory does not exist: {tts_dir}")
    board_path = (
        storyboard_path.expanduser().resolve()
        if storyboard_path is not None
        else tts_dir / "storyboard.json"
    )
    storyboard = _read_json(board_path)
    _require(storyboard.get("part_id") == part_id, f"Storyboard part_id does not match {part_id}")
    wav_manifest = accept_legacy_tts_batch(
        tts_dir,
        storyboard,
        pause_after_ms=pause_after_ms,
        same_slide_pause_ms=same_slide_pause_ms,
    )
    pdir.mkdir(parents=True, exist_ok=True)
    wav_manifest_path = pdir / "wav_manifest.json"
    _write_json_new(wav_manifest_path, wav_manifest)
    state_path = ws / STATE_FILENAME
    if state_path.is_file():
        state = _read_json(state_path)
        state.setdefault("parts", {}).setdefault(part_id, {})["wav_manifest"] = "COMPLETED"
        _write_state(ws, state)
    return {
        "status": "WAV_MANIFEST_ACCEPTED_ACOUSTIC_QA_PENDING",
        "workspace": str(ws),
        "part_id": part_id,
        "wav_manifest_path": str(wav_manifest_path),
        "segment_count": len(wav_manifest),
        "wav_manifest": wav_manifest,
        "human_academic_review_verified": False,
        "student_published": False,
    }


def run_compose_part(
    *,
    workspace: Path,
    part_id: str,
    storyboard_path: Path,
    instrumented_pdf: Path,
    wav_manifest_path: Path | None = None,
    audio_root: Path | None = None,
    scale: float = 2.0,
) -> dict[str, Any]:
    """Run geometry extraction, PDF link stripping, WAV timing, and highlight MP4 composition."""
    _validate_part_id(part_id)
    ws = workspace.expanduser().resolve()
    _require(ws.is_dir(), f"Workspace does not exist: {ws}")
    storyboard = _read_json(storyboard_path)
    _require(storyboard.get("part_id") == part_id, f"Storyboard part_id does not match {part_id}")

    pdir = ws / "parts" / part_id
    pdir.mkdir(parents=True, exist_ok=True)

    resolved_manifest = (
        wav_manifest_path.expanduser().resolve()
        if wav_manifest_path is not None
        else pdir / "wav_manifest.json"
    )
    resolved_audio_root = (
        audio_root.expanduser().resolve()
        if audio_root is not None
        else pdir / "tts_job"
    )
    wav_manifest = _read_json(resolved_manifest, allow_list=True)

    geom_file = pdir / "element_geometry.json"
    clean_pdf = pdir / "clean_slides.pdf"
    clean_receipt_file = pdir / "clean_pdf_receipt.json"
    timeline_file = pdir / "narration_timeline.json"
    timeline_receipt_file = pdir / "narration_timeline_receipt.json"
    combined_wav = pdir / "narration.wav"
    preview_work = pdir / "preview_work"
    output_mp4 = pdir / f"{part_id}_preview.mp4"
    video_receipt_file = pdir / "highlight_video_receipt.json"

    for artifact in (
        geom_file, clean_pdf, clean_receipt_file, timeline_file,
        timeline_receipt_file, combined_wav, preview_work, output_mp4, video_receipt_file,
    ):
        _require(not artifact.exists() and not artifact.is_symlink(),
                 f"Refusing to overwrite existing composition artifact: {artifact}")

    geometry = extract_element_geometry(instrumented_pdf, storyboard)
    _write_json_new(geom_file, geometry)

    clean_receipt = strip_instrumentation_links(instrumented_pdf, clean_pdf, geometry)
    _write_json_new(clean_receipt_file, clean_receipt)

    timeline, timeline_receipt = build_segment_timeline(
        storyboard, geometry, wav_manifest, audio_root=resolved_audio_root, output_wav=combined_wav,
    )
    _write_json_new(timeline_file, timeline)
    _write_json_new(timeline_receipt_file, timeline_receipt)

    preview_work.mkdir()
    video_receipt = compose_highlight_preview(
        clean_pdf=clean_pdf,
        clean_receipt=clean_receipt,
        storyboard=storyboard,
        geometry=geometry,
        timeline=timeline,
        wav_file=combined_wav,
        workspace=preview_work,
        output_mp4=output_mp4,
        scale=scale,
    )
    _write_json_new(video_receipt_file, video_receipt)

    state_path = ws / STATE_FILENAME
    if state_path.is_file():
        state = _read_json(state_path)
        state.setdefault("parts", {}).setdefault(part_id, {})["highlight_video"] = "COMPLETED"
        _write_state(ws, state)

    return {
        "status": "HIGHLIGHT_PREVIEW_COMPOSED_UNREVIEWED",
        "workspace": str(ws),
        "part_id": part_id,
        "output_mp4": str(output_mp4),
        "output_mp4_sha256": _sha256_file(output_mp4),
        "duration_s": video_receipt["duration_s"],
        "highlight_segments": video_receipt["highlight_segments"],
        "encoded_transition_qa": video_receipt["encoded_transition_qa"],
        "video_receipt_path": str(video_receipt_file),
        "human_academic_review_verified": False,
        "student_published": False,
    }


def run_package_series(
    *,
    source_root: Path,
    source_pdf: Path,
    workspace: Path,
    domain: str | None = None,
    profile_file: Path | None = None,
    outline_path: Path | None = None,
    series_folder: Path | None = None,
    probe=None,
) -> dict[str, Any]:
    """Package composed per-part workspace media into a fail-closed, hash-verified series bundle."""
    ws = _validate_workspace_isolation(workspace, source_root)
    _require(ws.is_dir(), f"Workspace does not exist: {ws}")
    bundle_target = series_folder if series_folder is not None else ws / "series_bundle"
    bundle = _validate_workspace_isolation(bundle_target, source_root)
    _require(
        not bundle.exists() and not bundle.is_symlink(),
        f"Refusing to overwrite existing series bundle: {bundle}",
    )
    _require(bundle.parent.is_dir(), f"Series bundle parent directory does not exist: {bundle.parent}")

    assessment = assess_series_workspace(
        source_root=source_root,
        source_pdf=source_pdf,
        workspace=ws,
        domain=domain,
        profile_file=profile_file,
        outline_path=outline_path,
    )
    _require(
        not assessment["stale_stages"],
        "STALE_UPSTREAM_CHANGED: cannot package series with stale stages: "
        + ", ".join(assessment["stale_stages"]),
    )
    _require(
        assessment["stages"].get("lesson_plan") == "COMPLETED",
        f"Missing verified lesson_plan.json in workspace: {ws}",
    )

    if outline_path is not None:
        _, scan, profile, _outline, plan, state = _load_verified_plan(
            source_root=source_root,
            source_pdf=source_pdf,
            workspace=ws,
            outline_path=outline_path,
            domain=domain,
            profile_file=profile_file,
        )
    else:
        profile = load_profile(domain, profile_file=profile_file)
        scan = scan_pdf(source_pdf, source_root=source_root)
        plan = _read_json(ws / "lesson_plan.json")
        _require(
            plan.get("source_sha256") == scan["source_sha256"],
            "STALE_UPSTREAM_CHANGED: lesson_plan.json source_sha256 does not match source.pdf",
        )
        _require(
            plan.get("profile") == _profile_dict(profile),
            "STALE_UPSTREAM_CHANGED: lesson_plan.json profile does not match selected profile",
        )
        state = _load_or_init_state(ws, source_sha256=scan["source_sha256"], profile=profile)

    plan_sha = canonical_sha256(plan)
    parts = plan.get("parts")
    _require(isinstance(parts, list) and bool(parts), "Lesson plan has no parts to package")

    staged_parts: list[dict[str, Any]] = []
    for idx, part in enumerate(parts, 1):
        expected_pid = f"part_{idx:02d}"
        pid = part.get("part_id")
        _require(
            pid == expected_pid,
            f"Lesson plan parts must be contiguous and ordered (expected {expected_pid}, got {pid!r})",
        )
        pdir = ws / "parts" / pid
        preview_mp4 = pdir / f"{pid}_preview.mp4"
        narration_wav = pdir / "narration.wav"
        timeline_file = pdir / "narration_timeline.json"
        geom_file = pdir / "element_geometry.json"
        video_receipt_file = pdir / "highlight_video_receipt.json"
        clean_pdf = pdir / "clean_slides.pdf"
        clean_receipt_file = pdir / "clean_pdf_receipt.json"
        for req in (
            preview_mp4, narration_wav, timeline_file, geom_file,
            video_receipt_file, clean_pdf, clean_receipt_file,
        ):
            _require(req.is_file() and not req.is_symlink(), f"Missing composed artifact for {pid}: {req}")

        timeline = _read_json(timeline_file)
        geometry = _read_json(geom_file)
        video_receipt = _read_json(video_receipt_file)
        clean_receipt = _read_json(clean_receipt_file)

        mp4_sha = _sha256_file(preview_mp4)
        wav_sha = _sha256_file(narration_wav)
        clean_sha = _sha256_file(clean_pdf)
        _require(video_receipt.get("mp4_sha256") == mp4_sha, f"{pid} MP4 does not match highlight_video_receipt.json")
        _require(timeline.get("audio_sha256") == wav_sha, f"{pid} WAV does not match narration_timeline.json")
        _require(clean_receipt.get("clean_pdf_sha256") == clean_sha, f"{pid} clean PDF does not match clean_pdf_receipt.json")

        board_sha = timeline.get("storyboard_sha256")
        _require(
            isinstance(board_sha, str) and geometry.get("storyboard_sha256") == board_sha,
            f"{pid} element_geometry.json and narration_timeline.json disagree on storyboard_sha256",
        )
        _require(
            timeline.get("slide_pdf_sha256") == geometry.get("instrumented_pdf_sha256"),
            f"{pid} narration_timeline.json references a different PDF than element_geometry.json",
        )

        audit_file = pdir / "storyboard_audit.json"
        if audit_file.is_file():
            audit = _read_json(audit_file)
            _require(
                audit.get("plan_sha256") == plan_sha and audit.get("storyboard_sha256") == board_sha,
                f"STALE_UPSTREAM_CHANGED: {pid} storyboard_audit.json does not match composed storyboard",
            )

        tts_manifest_file = pdir / "tts_job" / "tts_job_manifest.json"
        if tts_manifest_file.is_file():
            tts_manifest = _read_json(tts_manifest_file)
            _require(
                tts_manifest.get("storyboard_sha256") == board_sha,
                f"STALE_UPSTREAM_CHANGED: {pid} tts_job_manifest.json does not match composed storyboard",
            )

        raw_events = timeline.get("events")
        _require(isinstance(raw_events, list) and bool(raw_events), f"{pid} narration_timeline.json has no events")
        contract_events = []
        for ev in raw_events:
            eids = ev.get("element_ids")
            _require(
                isinstance(eids, list) and bool(eids) and all(isinstance(x, str) and x.strip() for x in eids),
                f"{pid} timeline event missing valid element_ids",
            )
            contract_events.append({
                "slide_id": ev["slide_id"],
                "target_id": ",".join(eids),
                "start_ms": ev["start_ms"],
                "end_ms": ev["end_ms"],
            })

        staged_parts.append({
            "part_id": pid,
            "preview_mp4": preview_mp4,
            "narration_wav": narration_wav,
            "mp4_sha": mp4_sha,
            "wav_sha": wav_sha,
            "duration_ms": timeline["duration_ms"],
            "duration_s": video_receipt["duration_s"],
            "encoded_transition_qa": video_receipt["encoded_transition_qa"],
            "events": contract_events,
        })

    bundle.mkdir()
    try:
        copied_source = bundle / "source.pdf"
        shutil.copy2(source_pdf, copied_source)
        _require(
            _sha256_file(copied_source) == scan["source_sha256"],
            "source.pdf changed while packaging series bundle",
        )

        part_refs: list[dict[str, str]] = []
        for item in staged_parts:
            pid = item["part_id"]
            part_dir = bundle / pid
            part_dir.mkdir()
            dst_mp4 = part_dir / f"{pid}.mp4"
            dst_wav = part_dir / "narration.wav"
            shutil.copy2(item["preview_mp4"], dst_mp4)
            shutil.copy2(item["narration_wav"], dst_wav)
            _require(_sha256_file(dst_mp4) == item["mp4_sha"], f"{pid} MP4 changed while copying")
            _require(_sha256_file(dst_wav) == item["wav_sha"], f"{pid} WAV changed while copying")

            cues = {
                "status": "approved_audio_timed_visual_cues",
                "audio_sha256": item["wav_sha"],
                "events": item["events"],
            }
            alignment = {
                "status": "verified_final_audio_alignment",
                "audio_sha256": item["wav_sha"],
                "duration_ms": item["duration_ms"],
                "events": item["events"],
            }
            cues_path = part_dir / "visual_cues.json"
            align_path = part_dir / "narration_alignment.json"
            _write_json_new(cues_path, cues)
            _write_json_new(align_path, alignment)

            part_receipt = {
                "schema_version": SCHEMA_VERSION,
                "part_id": pid,
                "status": "accepted_synchronized_part",
                "renderer": "audio_timed_highlight_renderer",
                "unverified": False,
                "mp4_sha256": item["mp4_sha"],
                "audio_sha256": item["wav_sha"],
                "visual_cues_sha256": _sha256_file(cues_path),
                "alignment_sha256": _sha256_file(align_path),
                "duration_s": item["duration_s"],
                "encoded_transition_qa": item["encoded_transition_qa"],
            }
            receipt_path = part_dir / "part_receipt.json"
            _write_json_new(receipt_path, part_receipt)
            part_refs.append({
                "part_id": pid,
                "receipt_sha256": _sha256_file(receipt_path),
            })

        completion = {
            "schema_version": SCHEMA_VERSION,
            "status": "accepted_synchronized_series",
            "source_sha256": scan["source_sha256"],
            "parts": part_refs,
        }
        _write_json_new(bundle / "lecture_completion.json", completion)

        verification = verify_series(bundle, probe=probe)
    except Exception:
        shutil.rmtree(bundle, ignore_errors=True)
        raise

    state["series_bundle"] = str(bundle)
    state["human_academic_review_verified"] = False
    state["student_published"] = False
    _write_state(ws, state)

    return {
        "status": "SERIES_BUNDLE_PACKAGED_TECHNICAL_ONLY",
        "workspace": str(ws),
        "series_folder": str(bundle),
        "source_sha256": scan["source_sha256"],
        "plan_sha256": plan_sha,
        "part_count": len(part_refs),
        "verification": verification,
        "human_academic_review_verified": False,
        "student_published": False,
    }


def run_verify_series(*, series_folder: Path, probe=None) -> dict[str, Any]:
    """Run strict fail-closed technical media verification over a finalized series bundle."""
    return verify_series(series_folder, probe=probe)


def run_release_series(
    *,
    source_root: Path,
    source_pdf: Path,
    workspace: Path,
    series_folder: Path | None = None,
    domain: str | None = None,
    profile_file: Path | None = None,
    outline_path: Path | None = None,
    policy_path: Path | None = None,
    scale: float = 2.0,
    probe=None,
) -> dict[str, Any]:
    """Evaluate all automated QA gates and issue a no-human-review student release receipt."""
    return evaluate_automated_student_release(
        source_root=source_root,
        source_pdf=source_pdf,
        workspace=workspace,
        series_folder=series_folder,
        domain=domain,
        profile_file=profile_file,
        outline_path=outline_path,
        policy_path=policy_path,
        scale=scale,
        probe=probe,
    )


def run_verify_release(*, series_folder: Path, probe=None) -> dict[str, Any]:
    """Re-verify an existing automated student_release_receipt.json against actual media."""
    return verify_student_release_receipt(series_folder, probe=probe)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Unified Blueprint v1/v2 multidisciplinary multipart series orchestrator",
    )
    parser.add_argument(
        "action",
        choices=(
            "status",
            "plan",
            "prepare-parts",
            "recover-candidate",
            "inspect-part",
            "stage-tts",
            "accept-wavs",
            "compose-part",
            "package-series",
            "verify-series",
            "release-series",
            "verify-release",
        ),
    )
    parser.add_argument("--source-root", type=Path)
    parser.add_argument("--source-pdf", type=Path)
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--series-folder", type=Path, help="Series directory for package-series, verify-series, release-series, or verify-release")
    parser.add_argument("--domain", help="Built-in domain or declared ID of --profile-file")
    parser.add_argument("--profile-file", type=Path)
    parser.add_argument("--policy-file", type=Path, help="Automated student release policy JSON")
    parser.add_argument("--outline", type=Path, help="Reviewed concept outline JSON")
    parser.add_argument("--part", help="Part ID, e.g. part_01")
    parser.add_argument("--quarantine-file", type=Path, help="Local .raw.txt quarantine file")
    parser.add_argument("--storyboard", type=Path, help="Authored storyboard JSON")
    parser.add_argument("--review-receipt", type=Path, help="Explicit storyboard reviewer receipt JSON")
    parser.add_argument("--tts-folder", type=Path, help="TTS job directory (defaults to workspace/parts/<part>/tts_job)")
    parser.add_argument("--pause-after-ms", type=int, default=150, help="Slide-transition silence in milliseconds")
    parser.add_argument("--same-slide-pause-ms", type=int, default=0, help="Same-slide inter-segment silence in milliseconds (0 avoids highlight blink-off)")
    parser.add_argument("--latex", type=Path, help="Optional Beamer .tex file with \\MGElement anchors")
    parser.add_argument("--pdf", type=Path, help="Instrumented Beamer PDF for compose-part")
    parser.add_argument("--manifest", type=Path, help="Ordered speech WAV manifest JSON (defaults to workspace/parts/<part>/wav_manifest.json)")
    parser.add_argument("--audio-root", type=Path, help="Directory containing segment WAV files (defaults to workspace/parts/<part>/tts_job)")
    parser.add_argument("--scale", type=float, default=2.0)
    args = parser.parse_args(argv)

    try:
        if args.action not in ("verify-series", "verify-release"):
            _require(args.workspace is not None, f"{args.action} requires --workspace")

        if args.action in (
            "status",
            "plan",
            "prepare-parts",
            "recover-candidate",
            "inspect-part",
            "stage-tts",
            "package-series",
            "release-series",
        ):
            _require(args.source_root is not None and args.source_pdf is not None,
                     f"{args.action} requires --source-root and --source-pdf")
            _require(bool(args.domain) or args.profile_file is not None,
                     f"{args.action} requires --domain or --profile-file")

        if args.action == "status":
            result = assess_series_workspace(
                source_root=args.source_root,
                source_pdf=args.source_pdf,
                workspace=args.workspace,
                domain=args.domain,
                profile_file=args.profile_file,
                outline_path=args.outline,
            )
        elif args.action == "plan":
            result = run_plan_stage(
                source_root=args.source_root,
                source_pdf=args.source_pdf,
                workspace=args.workspace,
                domain=args.domain,
                profile_file=args.profile_file,
                outline_path=args.outline,
            )
        elif args.action == "prepare-parts":
            _require(args.outline is not None, "prepare-parts requires --outline")
            result = run_prepare_parts(
                source_root=args.source_root,
                source_pdf=args.source_pdf,
                workspace=args.workspace,
                outline_path=args.outline,
                domain=args.domain,
                profile_file=args.profile_file,
                part_id=args.part,
            )
        elif args.action == "recover-candidate":
            _require(
                args.outline is not None and args.part is not None and args.quarantine_file is not None,
                "recover-candidate requires --outline, --part, and --quarantine-file",
            )
            result = run_recover_candidate(
                source_root=args.source_root,
                source_pdf=args.source_pdf,
                workspace=args.workspace,
                outline_path=args.outline,
                part_id=args.part,
                quarantine_file=args.quarantine_file,
                domain=args.domain,
                profile_file=args.profile_file,
            )
        elif args.action == "inspect-part":
            _require(
                args.outline is not None and args.part is not None and args.storyboard is not None,
                "inspect-part requires --outline, --part, and --storyboard",
            )
            result = run_inspect_part(
                source_root=args.source_root,
                source_pdf=args.source_pdf,
                workspace=args.workspace,
                outline_path=args.outline,
                part_id=args.part,
                storyboard_path=args.storyboard,
                domain=args.domain,
                profile_file=args.profile_file,
                latex_path=args.latex,
            )
        elif args.action == "stage-tts":
            _require(
                args.outline is not None
                and args.part is not None
                and args.storyboard is not None
                and args.review_receipt is not None,
                "stage-tts requires --outline, --part, --storyboard, and --review-receipt",
            )
            result = run_stage_tts(
                source_root=args.source_root,
                source_pdf=args.source_pdf,
                workspace=args.workspace,
                outline_path=args.outline,
                part_id=args.part,
                storyboard_path=args.storyboard,
                review_receipt_path=args.review_receipt,
                domain=args.domain,
                profile_file=args.profile_file,
            )
        elif args.action == "accept-wavs":
            _require(args.part is not None, "accept-wavs requires --part")
            result = run_accept_wavs(
                workspace=args.workspace,
                part_id=args.part,
                storyboard_path=args.storyboard,
                tts_folder=args.tts_folder,
                pause_after_ms=args.pause_after_ms,
                same_slide_pause_ms=args.same_slide_pause_ms,
            )
        elif args.action == "compose-part":
            _require(
                all(x is not None for x in (args.part, args.storyboard, args.pdf)),
                "compose-part requires --part, --storyboard, and --pdf",
            )
            result = run_compose_part(
                workspace=args.workspace,
                part_id=args.part,
                storyboard_path=args.storyboard,
                instrumented_pdf=args.pdf,
                wav_manifest_path=args.manifest,
                audio_root=args.audio_root,
                scale=args.scale,
            )
        elif args.action == "package-series":
            result = run_package_series(
                source_root=args.source_root,
                source_pdf=args.source_pdf,
                workspace=args.workspace,
                domain=args.domain,
                profile_file=args.profile_file,
                outline_path=args.outline,
                series_folder=args.series_folder,
            )
        elif args.action == "release-series":
            result = run_release_series(
                source_root=args.source_root,
                source_pdf=args.source_pdf,
                workspace=args.workspace,
                series_folder=args.series_folder,
                domain=args.domain,
                profile_file=args.profile_file,
                outline_path=args.outline,
                policy_path=args.policy_file,
                scale=args.scale,
            )
        elif args.action == "verify-release":
            folder = args.series_folder or args.workspace
            _require(folder is not None, "verify-release requires --series-folder or --workspace")
            result = run_verify_release(series_folder=folder)
        else:
            folder = args.series_folder or args.workspace
            _require(folder is not None, "verify-series requires --series-folder or --workspace")
            result = run_verify_series(series_folder=folder)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (
        SeriesOrchestratorError,
        SeriesBridgeError,
        VideoContractError,
        ReleaseGateError,
        LessonPlanError,
        SourceScanError,
        ProfileError,
        StoryboardError,
        ElementGeometryError,
        HighlightVideoError,
        ValueError,
        OSError,
        KeyError,
    ) as exc:
        parser.exit(2, f"Series orchestrator blocked: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
