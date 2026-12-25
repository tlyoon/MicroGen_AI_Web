"""Fail-closed automated student-publication release gate (no human review required).

Per owner-authorized policy MICROGEN_AUTOMATED_STUDENT_PUBLICATION_NO_HUMAN_REVIEW_V1
(development_specs/automated_student_publication_policy_v1.json), slides and videos
may be approved for student publication without manual human review ONLY after all
automated technical, visual, decoded-pixel, decoded-audio, TTS-fidelity, and
voice-consistency QA gates pass with exact SHA-256 provenance.

Low-level technical verifiers (production_video_contract, encoded_highlight_pixels,
encoded_part_audio_fidelity) intentionally keep their own narrow scopes unchanged.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

from .beamer_anchor_contract import verify_tex_anchor_coverage
from .encoded_highlight_pixels import verify_encoded_highlight_pixels
from .encoded_part_audio_fidelity import verify_encoded_part_audio
from .figure_legibility import audit_wide_figure_legibility
from .pdf_visual_clearance import audit_raster_image_text_clearance
from .production_video_contract import verify_series

SCHEMA_VERSION = 1
POLICY_ID = "MICROGEN_AUTOMATED_STUDENT_PUBLICATION_NO_HUMAN_REVIEW_V1"
DEFAULT_POLICY_REL = Path("development_specs/automated_student_publication_policy_v1.json")
RELEASE_RECEIPT_FILENAME = "student_release_receipt.json"


class ReleaseGateError(ValueError):
    """Automated student publication blocked due to missing, stale, or failed QA evidence."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ReleaseGateError(message)


def _strict_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, val in pairs:
        if key in out:
            raise ReleaseGateError(f"Duplicate JSON key: {key}")
        out[key] = val
    return out


def _read_json(path: Path) -> dict[str, Any]:
    _require(
        path.is_file() and not path.is_symlink() and path.stat().st_size <= 10_000_000,
        f"Missing, symlinked, or oversized JSON file: {path}",
    )
    try:
        obj = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_strict_pairs)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ReleaseGateError(f"Invalid JSON in {path}: {exc}") from exc
    _require(isinstance(obj, dict), f"Expected JSON object in {path}")
    return obj


def _write_json_new(path: Path, data: dict[str, Any]) -> None:
    _require(path.parent.is_dir(), f"Parent directory does not exist: {path.parent}")
    _require(not path.exists() and not path.is_symlink(), f"Refusing to overwrite existing release receipt: {path}")
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def _sha256_file(path: Path) -> str:
    _require(path.is_file() and not path.is_symlink(), f"Missing file for digest: {path}")
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_automated_release_policy(policy_path: Path | None = None) -> dict[str, Any]:
    """Load and strictly validate the automated student-publication policy."""
    path = (
        policy_path.expanduser().resolve()
        if policy_path is not None
        else (Path(__file__).resolve().parent.parent / DEFAULT_POLICY_REL)
    )
    policy = _read_json(path)
    _require(
        policy.get("schema_version") == SCHEMA_VERSION
        and policy.get("policy_id") == POLICY_ID
        and policy.get("human_review_required") is False,
        f"Invalid or unsupported automated student publication policy: {path}",
    )
    gates = policy.get("automated_gates")
    _require(isinstance(gates, dict), "Automated release policy missing automated_gates")
    for bool_key in (
        "require_zero_stale_workspace_stages",
        "require_series_media_contract",
        "require_pdf_raster_clearance",
        "require_figure_legibility",
        "require_latex_anchor_coverage",
        "require_decoded_highlight_pixel_qa",
        "require_decoded_audio_temporal_qa",
        "require_tts_fidelity_qa",
    ):
        _require(gates.get(bool_key) is True, f"Automated release policy cannot disable gate: {bool_key}")
    min_corr = gates.get("min_audio_window_correlation")
    max_shift = gates.get("max_audio_global_shift_samples")
    min_fid = gates.get("min_tts_fidelity_percent")
    max_rev = gates.get("max_tts_review_slides")
    min_vc_segs = gates.get("require_voice_consistency_qa_min_segments")
    min_vc_sim = gates.get("min_voice_similarity_percent")
    _require(
        type(min_corr) in (int, float) and math.isfinite(min_corr) and 0.78 <= min_corr <= 1.0,
        "Invalid min_audio_window_correlation in policy",
    )
    _require(
        type(max_shift) is int and 0 <= max_shift <= 1920,
        "Invalid max_audio_global_shift_samples in policy",
    )
    _require(
        type(min_fid) in (int, float) and math.isfinite(min_fid) and 99.0 <= min_fid <= 100.0,
        "Invalid min_tts_fidelity_percent in policy",
    )
    _require(type(max_rev) is int and max_rev == 0, "Invalid max_tts_review_slides in policy")
    _require(
        type(min_vc_segs) is int and min_vc_segs >= 2,
        "Invalid require_voice_consistency_qa_min_segments in policy",
    )
    _require(
        type(min_vc_sim) in (int, float) and math.isfinite(min_vc_sim) and 95.0 <= min_vc_sim <= 100.0,
        "Invalid min_voice_similarity_percent in policy",
    )
    return {"policy": policy, "policy_path": str(path), "policy_sha256": _sha256_file(path)}


def _verify_pixel_qa(pixel_qa: dict[str, Any], *, expected_events: int, part_id: str) -> None:
    _require(
        pixel_qa.get("status") == "encoded_highlight_pixels_checked_semantics_unreviewed",
        f"{part_id}: invalid decoded pixel QA status",
    )
    count = pixel_qa.get("count_events")
    win_count = pixel_qa.get("time_window_samples_checked")
    pause_count = pixel_qa.get("pause_samples_checked")
    checks = pixel_qa.get("checks")
    win_checks = pixel_qa.get("time_window_checks")
    pause_checks = pixel_qa.get("pause_checks")
    _require(
        type(count) is int and count == expected_events
        and isinstance(checks, list) and len(checks) == expected_events
        and type(win_count) is int and win_count >= expected_events
        and isinstance(win_checks, list) and len(win_checks) == win_count
        and type(pause_count) is int and pause_count >= 0
        and isinstance(pause_checks, list) and len(pause_checks) == pause_count,
        f"{part_id}: incomplete decoded MP4 highlight pixel QA evidence",
    )


def _verify_audio_qa(
    audio_qa: dict[str, Any],
    *,
    min_corr: float,
    max_shift: int,
    part_id: str,
) -> None:
    _require(
        audio_qa.get("status") == "ACTUAL_DECODED_PART_AUDIO_TEMPORAL_INTEGRITY",
        f"{part_id}: invalid decoded MP4 audio temporal QA status",
    )
    scores = audio_qa.get("window_correlations")
    lag = audio_qa.get("global_shift_pcm_samples")
    dec_dur = audio_qa.get("decoded_audio_duration_s")
    vid_dur = audio_qa.get("video_container_duration_s")
    _require(
        isinstance(scores, list) and len(scores) >= 3
        and all(type(x) in (int, float) and math.isfinite(x) for x in scores)
        and min(scores) >= min_corr and max(scores) <= 1.000001,
        f"{part_id}: decoded MP4 audio waveform correlation below threshold",
    )
    _require(type(lag) is int and abs(lag) <= max_shift, f"{part_id}: decoded MP4 audio lag exceeds limit")
    _require(
        type(dec_dur) in (int, float) and type(vid_dur) in (int, float)
        and abs(dec_dur - vid_dur) <= 0.2,
        f"{part_id}: decoded MP4 audio and container durations disagree",
    )


def _verify_tts_fidelity(
    report: dict[str, Any],
    *,
    storyboard: dict[str, Any],
    min_fidelity: float,
    part_id: str,
) -> None:
    segments = storyboard.get("narration_segments")
    _require(isinstance(segments, list) and bool(segments), f"{part_id}: storyboard missing narration_segments")
    summary = report.get("summary")
    slides = report.get("slides")
    _require(isinstance(summary, dict) and isinstance(slides, list), f"{part_id}: malformed tts_fidelity_report.json")
    expected_n = len(segments)
    _require(
        summary.get("slides") == expected_n
        and summary.get("passed") == expected_n
        and summary.get("review") == 0
        and summary.get("blocking_failures", 0) == 0
        and type(summary.get("minimum_fidelity_percent")) in (int, float)
        and summary["minimum_fidelity_percent"] >= min_fidelity
        and len(slides) == expected_n,
        f"{part_id}: TTS fidelity QA did not pass all {expected_n} segments at >={min_fidelity}%",
    )
    for idx, (seg, row) in enumerate(zip(segments, slides), 1):
        _require(isinstance(row, dict), f"{part_id}: invalid TTS fidelity entry at segment {idx}")
        _require(
            row.get("slide") == idx
            and row.get("status") == "pass"
            and type(row.get("fidelity_percent")) in (int, float)
            and row["fidelity_percent"] >= min_fidelity,
            f"{part_id}: TTS fidelity failed at segment {idx}",
        )
        _require(
            row.get("ground_truth") == seg["spoken_text"],
            f"{part_id}: stale tts_fidelity_report.json ground_truth mismatch at segment {idx}",
        )
        _require(
            not row.get("audio_defects"),
            f"{part_id}: TTS audio_defects reported at segment {idx}",
        )
        _require(
            not row.get("critical_token_issues"),
            f"{part_id}: TTS critical_token_issues reported at segment {idx}",
        )
        pron = row.get("pronunciation_issues") or []
        _require(
            not any(isinstance(p, dict) and p.get("severity") == "major" for p in pron),
            f"{part_id}: major TTS pronunciation_issues reported at segment {idx}",
        )

    two_tier = summary.get("two_tier_audit")
    if isinstance(two_tier, dict) and two_tier.get("qa_mode") == "two_tier":
        from .tts_two_tier_qa import MIN_SPOT_CHECK_RATE, POLICY_ID as TWO_TIER_POLICY_ID

        _require(
            two_tier.get("policy_id") == TWO_TIER_POLICY_ID,
            f"{part_id}: unexpected two_tier_audit policy_id: {two_tier.get('policy_id')!r}",
        )
        rate = two_tier.get("spot_check_rate")
        _require(
            type(rate) in (int, float) and math.isfinite(rate) and MIN_SPOT_CHECK_RATE <= rate <= 1.0,
            f"{part_id}: invalid two-tier spot_check_rate: {rate!r}",
        )
        t1_slides = [r for r in slides if r.get("qa_tier") == "tier1_local"]
        t2_slides = [r for r in slides if r.get("qa_tier") == "tier2_gemini"]
        _require(
            len(t1_slides) + len(t2_slides) == expected_n
            and two_tier.get("tier1_local_passed") == len(t1_slides)
            and two_tier.get("tier2_gemini_checked") == len(t2_slides),
            f"{part_id}: two_tier_audit slide tier counts disagree with per-slide provenance",
        )
        for row in t1_slides:
            _require(
                float(row.get("fidelity_percent", 0.0)) == 100.0,
                f"{part_id}: tier1_local pass requires exact 100.0% word fidelity at slide {row.get('slide')}",
            )
            _require(
                not row.get("escalation_reasons"),
                f"{part_id}: unescalated trigger on tier1_local slide {row.get('slide')}",
            )
            dsp = row.get("dsp_audit")
            _require(
                isinstance(dsp, dict) and dsp.get("passed") is True,
                f"{part_id}: tier1_local slide {row.get('slide')} missing clean dsp_audit",
            )
        spot_failures = two_tier.get("spot_check_failures")
        _require(isinstance(spot_failures, list), f"{part_id}: malformed spot_check_failures")
        if spot_failures:
            _require(
                len(t1_slides) == 0 and two_tier.get("spot_check_full_escalation_triggered") is True,
                f"{part_id}: spot-check failure requires full Tier-2 escalation with 0 tier1_local passes",
            )
        actual_spot_checked = [r for r in t2_slides if r.get("spot_checked") is True]
        reported_spot = two_tier.get("spot_checked_clean_clips")
        clean_candidates = two_tier.get("tier1_clean_candidates")
        _require(
            type(reported_spot) is int
            and reported_spot == len(actual_spot_checked)
            and type(clean_candidates) is int
            and clean_candidates >= len(t1_slides) + reported_spot,
            f"{part_id}: two_tier_audit spot-check provenance mismatch",
        )
        if len(t1_slides) > 0:
            min_required_spot = max(1, math.ceil(clean_candidates * MIN_SPOT_CHECK_RATE))
            _require(
                reported_spot >= min_required_spot,
                f"{part_id}: insufficient random Gemini spot-checks "
                f"({reported_spot} < required {min_required_spot} for {clean_candidates} clean clips)",
            )


def _verify_voice_consistency(
    vc_report: dict[str, Any],
    *,
    min_similarity: float,
    part_id: str,
) -> None:
    _require(isinstance(vc_report, dict) and bool(vc_report), f"{part_id}: voice_consistency_qa.json is empty")
    for clip_name, entry in vc_report.items():
        _require(isinstance(entry, dict), f"{part_id}: invalid voice consistency entry for {clip_name}")
        sim = entry.get("similarity_percent")
        diffs = entry.get("material_differences")
        _require(
            entry.get("accepted") is True
            and entry.get("same_voice") is True
            and type(sim) in (int, float) and math.isfinite(sim) and sim >= min_similarity
            and isinstance(diffs, list) and not diffs,
            f"{part_id}: voice consistency QA failed for {clip_name}",
        )


def evaluate_automated_student_release(
    *,
    source_root: Path,
    source_pdf: Path,
    workspace: Path,
    series_folder: Path | None = None,
    domain: str | None = None,
    profile_file: Path | None = None,
    outline_path: Path | None = None,
    policy_path: Path | None = None,
    run_missing_offline_qa: bool = True,
    scale: float = 2.0,
    probe=None,
) -> dict[str, Any]:
    """Verify all automated QA gates and issue a no-human-review student release receipt."""
    from .series_orchestrator import (
        STATE_FILENAME,
        _validate_workspace_isolation,
        _write_state,
        assess_series_workspace,
    )

    loaded = load_automated_release_policy(policy_path)
    gates = loaded["policy"]["automated_gates"]

    ws = _validate_workspace_isolation(workspace, source_root)
    _require(ws.is_dir(), f"Workspace does not exist: {ws}")
    bundle = _validate_workspace_isolation(series_folder or (ws / "series_bundle"), source_root)
    _require(bundle.is_dir(), f"Packaged series bundle does not exist: {bundle}")
    receipt_path = bundle / RELEASE_RECEIPT_FILENAME
    _require(
        not receipt_path.exists() and not receipt_path.is_symlink(),
        f"Refusing to overwrite existing student release receipt: {receipt_path}",
    )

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
        "STALE_UPSTREAM_CHANGED: cannot approve student release with stale stages: "
        + ", ".join(assessment["stale_stages"]),
    )

    series_verified = verify_series(bundle, probe=probe)
    completion = _read_json(bundle / "lecture_completion.json")
    _require(
        completion.get("source_sha256") == assessment["source_sha256"],
        "Packaged series bundle source_sha256 disagrees with current source.pdf",
    )

    parts_evidence: list[dict[str, Any]] = []
    for part_row in series_verified["parts"]:
        pid = part_row["part_id"]
        ws_part = ws / "parts" / pid
        bundle_part = bundle / pid
        _require(ws_part.is_dir(), f"Workspace part directory missing for {pid}: {ws_part}")

        clean_pdf = ws_part / "clean_slides.pdf"
        _require(clean_pdf.is_file(), f"{pid}: missing clean_slides.pdf")
        clearance_issues = audit_raster_image_text_clearance(clean_pdf)
        if clearance_issues:
            raise ReleaseGateError(
                f"{pid}: PDF raster figure/body-text clearance failed: {clearance_issues[0]}"
            )

        storyboard_file = ws_part / "tts_job" / "storyboard.json"
        storyboard = _read_json(storyboard_file)
        timeline = _read_json(ws_part / "narration_timeline.json")
        geometry = _read_json(ws_part / "element_geometry.json")
        expected_events = len(timeline.get("events", []))
        _require(expected_events > 0, f"{pid}: timeline has no highlight events")

        tex_file = ws_part / f"{pid}_slides.tex"
        if tex_file.is_file() and not tex_file.is_symlink():
            tex_text = tex_file.read_text(encoding="utf-8")
            legibility_issues = audit_wide_figure_legibility(tex_text, ws_part)
            if legibility_issues:
                raise ReleaseGateError(
                    f"{pid}: figure legibility gate failed: {legibility_issues[0]}"
                )
            verify_tex_anchor_coverage(tex_text, storyboard)

        pixel_qa_path = ws_part / "encoded_pixel_qa.json"
        if not pixel_qa_path.is_file() and run_missing_offline_qa:
            pixel_qa = verify_encoded_highlight_pixels(
                mp4=bundle_part / f"{pid}.mp4",
                frames_dir=ws_part / "preview_work",
                geometry=geometry,
                timeline=timeline,
                scale=scale,
            )
            _write_json_new(pixel_qa_path, pixel_qa)
        else:
            pixel_qa = _read_json(pixel_qa_path)
        _verify_pixel_qa(pixel_qa, expected_events=expected_events, part_id=pid)

        audio_qa_path = ws_part / "encoded_audio_qa.json"
        if not audio_qa_path.is_file() and run_missing_offline_qa:
            audio_qa = verify_encoded_part_audio(
                mp4=bundle_part / f"{pid}.mp4",
                wav=bundle_part / "narration.wav",
            )
            _write_json_new(audio_qa_path, audio_qa)
        else:
            audio_qa = _read_json(audio_qa_path)
        _verify_audio_qa(
            audio_qa,
            min_corr=gates["min_audio_window_correlation"],
            max_shift=gates["max_audio_global_shift_samples"],
            part_id=pid,
        )

        tts_fid_path = ws_part / "tts_job" / "tts_fidelity_report.json"
        tts_fid = _read_json(tts_fid_path)
        _verify_tts_fidelity(
            tts_fid,
            storyboard=storyboard,
            min_fidelity=gates["min_tts_fidelity_percent"],
            part_id=pid,
        )

        vc_path = ws_part / "voice_consistency_qa.json"
        vc_sha: str | None = None
        if len(storyboard["narration_segments"]) >= gates["require_voice_consistency_qa_min_segments"] or vc_path.is_file():
            vc_report = _read_json(vc_path)
            _verify_voice_consistency(
                vc_report,
                min_similarity=gates["min_voice_similarity_percent"],
                part_id=pid,
            )
            vc_sha = _sha256_file(vc_path)

        parts_evidence.append({
            "part_id": pid,
            "duration_s": part_row["duration_s"],
            "highlight_events": part_row["highlight_events"],
            "mp4_sha256": _sha256_file(bundle_part / f"{pid}.mp4"),
            "wav_sha256": _sha256_file(bundle_part / "narration.wav"),
            "clean_pdf_sha256": _sha256_file(clean_pdf),
            "encoded_pixel_qa_sha256": _sha256_file(pixel_qa_path),
            "encoded_audio_qa_sha256": _sha256_file(audio_qa_path),
            "tts_fidelity_report_sha256": _sha256_file(tts_fid_path),
            "voice_consistency_qa_sha256": vc_sha,
            "tts_mean_fidelity_percent": tts_fid["summary"]["mean_fidelity_percent"],
            "tts_minimum_fidelity_percent": tts_fid["summary"]["minimum_fidelity_percent"],
        })

    release_receipt = {
        "schema_version": SCHEMA_VERSION,
        "status": "APPROVED_FOR_STUDENT_PUBLICATION_AUTOMATED_QA",
        "policy_id": POLICY_ID,
        "policy_sha256": loaded["policy_sha256"],
        "human_review_required": False,
        "human_academic_review_verified": False,
        "automated_qa_verified": True,
        "student_publication_permitted": True,
        "source_sha256": assessment["source_sha256"],
        "lecture_completion_sha256": _sha256_file(bundle / "lecture_completion.json"),
        "series_folder": str(bundle),
        "total_duration_s": series_verified["total_duration_s"],
        "parts": parts_evidence,
    }
    _write_json_new(receipt_path, release_receipt)

    state_path = ws / STATE_FILENAME
    if state_path.is_file():
        state = _read_json(state_path)
        state["student_release_receipt"] = str(receipt_path)
        state["student_publication_permitted"] = True
        state["human_review_required"] = False
        _write_state(ws, state)

    return {
        "status": "APPROVED_FOR_STUDENT_PUBLICATION_AUTOMATED_QA",
        "policy_id": POLICY_ID,
        "human_review_required": False,
        "human_academic_review_verified": False,
        "automated_qa_verified": True,
        "student_publication_permitted": True,
        "release_receipt_path": str(receipt_path),
        "release_receipt_sha256": _sha256_file(receipt_path),
        "series_folder": str(bundle),
        "total_duration_s": series_verified["total_duration_s"],
        "parts": parts_evidence,
    }


def verify_student_release_receipt(series_folder: Path, *, probe=None) -> dict[str, Any]:
    """Fail-closed re-verification of an existing automated student release receipt."""
    bundle = Path(series_folder).expanduser().resolve()
    receipt = _read_json(bundle / RELEASE_RECEIPT_FILENAME)
    _require(
        receipt.get("schema_version") == SCHEMA_VERSION
        and receipt.get("status") == "APPROVED_FOR_STUDENT_PUBLICATION_AUTOMATED_QA"
        and receipt.get("policy_id") == POLICY_ID
        and receipt.get("human_review_required") is False
        and receipt.get("automated_qa_verified") is True
        and receipt.get("student_publication_permitted") is True,
        "Invalid or unapproved student_release_receipt.json",
    )
    verified = verify_series(bundle, probe=probe)
    _require(
        _sha256_file(bundle / "source.pdf") == receipt.get("source_sha256")
        and _sha256_file(bundle / "lecture_completion.json") == receipt.get("lecture_completion_sha256"),
        "Student release receipt is stale for source.pdf or lecture_completion.json",
    )
    parts = receipt.get("parts")
    _require(
        isinstance(parts, list) and len(parts) == len(verified["parts"]),
        "Student release receipt part list disagrees with verified series",
    )
    for row, vrow in zip(parts, verified["parts"]):
        pid = vrow["part_id"]
        _require(row.get("part_id") == pid, f"Part order mismatch in release receipt: {pid}")
        _require(
            _sha256_file(bundle / pid / f"{pid}.mp4") == row.get("mp4_sha256")
            and _sha256_file(bundle / pid / "narration.wav") == row.get("wav_sha256"),
            f"Media hash mismatch after release approval for {pid}",
        )
    return {
        "status": "STUDENT_PUBLICATION_RELEASE_VERIFIED",
        "policy_id": POLICY_ID,
        "human_review_required": False,
        "automated_qa_verified": True,
        "student_publication_permitted": True,
        "total_duration_s": verified["total_duration_s"],
        "parts": verified["parts"],
    }
