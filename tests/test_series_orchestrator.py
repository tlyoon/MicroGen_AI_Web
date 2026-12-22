"""Independent offline & fault-injection tests for unified Blueprint v1/v2 series orchestrator."""
from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave

import pymupdf

from selenium_pipeline.gemini_response_recovery import quarantine_snapshot
from selenium_pipeline.highlight_video_preview import ffmpeg_path, probe_mp4
from selenium_pipeline.production_video_contract import VideoContractError
from selenium_pipeline.series_bridge import SeriesBridgeError
from selenium_pipeline.series_orchestrator import (
    SeriesOrchestratorError,
    assess_series_workspace,
    run_accept_wavs,
    run_compose_part,
    run_inspect_part,
    run_plan_stage,
    run_prepare_parts,
    run_recover_candidate,
    run_stage_tts,
    run_verify_series,
)
from selenium_pipeline.storyboard_gate import canonical_sha256

ROOT = Path(__file__).resolve().parents[1]


def _write_pdf(path: Path, page_texts: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open() as doc:
        for text in page_texts:
            page = doc.new_page(width=400, height=300)
            page.insert_text((45, 90), text, fontsize=10)
        doc.save(path)


def _write_wav(path: Path, duration_s: float = 0.6, freq_hz: float = 220.0) -> None:
    rate = 16000
    frames = int(duration_s * rate)
    pcm = b"".join(
        struct.pack("<h", int(1400 * math.sin(2.0 * math.pi * freq_hz * i / rate)))
        for i in range(frames)
    )
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(pcm)


def _make_instrumented_pdf_for_storyboard(pdf_path: Path, storyboard: dict) -> None:
    with pymupdf.open() as doc:
        for slide in storyboard["slides"]:
            page = doc.new_page(width=360, height=270)
            for idx, elem in enumerate(slide["elements"]):
                y0 = 40 + idx * 45
                rect = pymupdf.Rect(40, y0, 260, y0 + 28)
                page.draw_rect(rect, color=(0.2, 0.2, 0.4), fill=(0.94, 0.94, 0.98))
                page.insert_text((48, y0 + 18), elem["element_id"], fontsize=8)
                page.insert_link({
                    "kind": pymupdf.LINK_URI,
                    "from": rect,
                    "uri": f"microgen-element:{elem['element_id']}",
                })
        doc.save(pdf_path)


def _make_latex_for_storyboard(storyboard: dict) -> str:
    lines = [r"\documentclass{beamer}", r"\begin{document}"]
    for slide in storyboard["slides"]:
        lines.append(r"\begin{frame}{" + slide["title"] + "}")
        for elem in slide["elements"]:
            lines.append(r"\MGElement{" + elem["element_id"] + "}{Content}")
        lines.append(r"\end{frame}")
    lines.append(r"\end{document}")
    return "\n".join(lines) + "\n"


class UnifiedSeriesOrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source_root = self.root / "Sources"
        self.source_pdf = self.source_root / "2" / "2.2" / "source.pdf"
        _write_pdf(
            self.source_pdf,
            [
                "Page 1 introduces limits and epsilon-delta intuition with definitions.",
                "Page 2 derives algebraic limit laws and worked calculus examples.",
                "Page 3 explains one-sided limits, continuity, and common pitfalls.",
                "Page 4 covers intermediate value applications and concluding summary.",
            ],
        )
        self.workspace = self.root / "series_workspace"

    def _build_approved_outline(self, scan_sha: str, *, domain: str = "mathematics",
                                per_concept_s: int = 220) -> Path:
        outline = {
            "schema_version": 1,
            "source_sha256": scan_sha,
            "profile": {"id": domain, "version": "1.0.0"},
            "title": "Limits and continuity",
            "scope": {"included_pages": [1, 2, 3, 4], "excluded_pages": []},
            "approval": {
                "status": "approved",
                "reviewed_by": "Independent reviewer",
                "coverage_note": "All four pages of the synthetic source are covered.",
            },
            "concepts": [
                {
                    "concept_id": "c1",
                    "title": "Limit intuition",
                    "source_pages": [1],
                    "evidence": [{
                        "page": 1,
                        "kind": "text",
                        "excerpt": "Page 1 introduces limits and epsilon-delta intuition",
                    }],
                    "estimated_teaching_s": per_concept_s,
                    "prerequisites": [],
                    "boundary_after": "preferred",
                    "planned_slides": 2,
                },
                {
                    "concept_id": "c2",
                    "title": "Algebraic limit laws",
                    "source_pages": [2],
                    "evidence": [{
                        "page": 2,
                        "kind": "text",
                        "excerpt": "Page 2 derives algebraic limit laws and worked calculus",
                    }],
                    "estimated_teaching_s": per_concept_s,
                    "prerequisites": ["c1"],
                    "boundary_after": "preferred",
                    "planned_slides": 2,
                },
                {
                    "concept_id": "c3",
                    "title": "One-sided limits and continuity",
                    "source_pages": [3],
                    "evidence": [{
                        "page": 3,
                        "kind": "text",
                        "excerpt": "Page 3 explains one-sided limits, continuity, and common",
                    }],
                    "estimated_teaching_s": per_concept_s,
                    "prerequisites": ["c2"],
                    "boundary_after": "preferred",
                    "planned_slides": 2,
                },
                {
                    "concept_id": "c4",
                    "title": "Intermediate value applications",
                    "source_pages": [4],
                    "evidence": [{
                        "page": 4,
                        "kind": "text",
                        "excerpt": "Page 4 covers intermediate value applications and concluding",
                    }],
                    "estimated_teaching_s": per_concept_s,
                    "prerequisites": ["c3"],
                    "boundary_after": "preferred",
                    "planned_slides": 2,
                },
            ],
        }
        outline_path = self.root / f"outline_{domain}.json"
        outline_path.write_text(json.dumps(outline, indent=2), encoding="utf-8")
        return outline_path

    def test_end_to_end_multipart_plan_prepare_inspect_and_compose_highlight_video(self):
        # Step 1: initial read-only status
        status0 = assess_series_workspace(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            domain="mathematics",
        )
        self.assertEqual(status0["next_action"], "RUN_PLAN_OR_DRAFT_OUTLINE")
        self.assertFalse(status0["human_academic_review_verified"])
        self.assertFalse(status0["student_published"])

        # Step 2: draft outline when no reviewed outline is provided
        draft_res = run_plan_stage(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            domain="mathematics",
        )
        self.assertEqual(draft_res["status"], "OUTLINE_DRAFT_CREATED_REVIEW_REQUIRED")
        self.assertTrue((self.workspace / "outline_draft.json").is_file())

        # Step 3: plan top-down multipart series (4 x 220s -> splits into 2 parts < 600s)
        outline_path = self._build_approved_outline(draft_res["source_sha256"], domain="mathematics", per_concept_s=220)
        plan_res = run_plan_stage(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            domain="mathematics",
            outline_path=outline_path,
        )
        self.assertEqual(plan_res["status"], "LESSON_PLAN_READY")
        self.assertEqual(plan_res["part_count"], 2)
        for part in plan_res["parts"]:
            self.assertLess(part["estimated_duration_s"]["max"], 630.0)

        # Step 4: prepare both parts (storyboard drafts, briefs, isolated authoring bundles)
        prep_res = run_prepare_parts(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            outline_path=outline_path,
            domain="mathematics",
        )
        self.assertEqual(prep_res["status"], "PARTS_PREPARED_NOT_GENERATED")
        self.assertEqual(sorted(prep_res["prepared_parts"]), ["part_01", "part_02"])

        # Step 5: author part_01 storyboard from draft + inspect with Beamer \MGElement anchors
        draft_board = json.loads(
            (self.workspace / "parts" / "part_01" / "storyboard_draft.json").read_text(encoding="utf-8")
        )
        authored = copy.deepcopy(draft_board)
        for seg in authored["narration_segments"]:
            if "REVIEW REQUIRED" in seg["spoken_text"]:
                seg["spoken_text"] = (
                    "Explain this mathematical concept clearly using exact definitions from the source."
                )
        authored_path = self.root / "part_01_authored.json"
        authored_path.write_text(json.dumps(authored, indent=2), encoding="utf-8")

        latex_path = self.root / "part_01.tex"
        latex_path.write_text(_make_latex_for_storyboard(authored), encoding="utf-8")

        inspect_res = run_inspect_part(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            outline_path=outline_path,
            part_id="part_01",
            storyboard_path=authored_path,
            domain="mathematics",
            latex_path=latex_path,
        )
        self.assertEqual(inspect_res["status"], "STORYBOARD_CONTRACT_VERIFIED_UNREVIEWED")
        self.assertIn("latex_anchor_audit", inspect_res["audit"])

        # Step 6: compose highlight MP4 for part_01 (geometry -> clean -> timeline -> FFmpeg VFR MP4)
        inst_pdf = self.root / "part_01_instrumented.pdf"
        _make_instrumented_pdf_for_storyboard(inst_pdf, authored)
        audio_dir = self.root / "part_01_audio"
        audio_dir.mkdir()
        manifest = []
        for idx, seg in enumerate(authored["narration_segments"], 1):
            wav_name = f"seg_{idx:02d}.wav"
            _write_wav(audio_dir / wav_name, duration_s=0.45, freq_hz=200.0 + idx * 15.0)
            manifest.append({
                "segment_id": seg["segment_id"],
                "filename": wav_name,
                "speech_sha256": hashlib.sha256(seg["spoken_text"].encode("utf-8")).hexdigest(),
                "voice_id": "Kore",
                "pause_after_ms": 80 if idx < len(authored["narration_segments"]) else 0,
            })
        manifest_path = self.root / "part_01_manifest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        comp_res = run_compose_part(
            workspace=self.workspace,
            part_id="part_01",
            storyboard_path=authored_path,
            instrumented_pdf=inst_pdf,
            wav_manifest_path=manifest_path,
            audio_root=audio_dir,
            scale=1.5,
        )
        self.assertEqual(comp_res["status"], "HIGHLIGHT_PREVIEW_COMPOSED_UNREVIEWED")
        mp4 = Path(comp_res["output_mp4"])
        self.assertTrue(mp4.is_file())
        self.assertLess(comp_res["duration_s"], 630.0)
        self.assertTrue(probe_mp4(mp4, exe=ffmpeg_path())["audio"])

        # Refuses overwrite on second compose call
        with self.assertRaisesRegex(SeriesOrchestratorError, "Refusing to overwrite"):
            run_compose_part(
                workspace=self.workspace,
                part_id="part_01",
                storyboard_path=authored_path,
                instrumented_pdf=inst_pdf,
                wav_manifest_path=manifest_path,
                audio_root=audio_dir,
            )

        # Status reflects part_01 completed and part_02 still pending
        status_mid = assess_series_workspace(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            domain="mathematics",
            outline_path=outline_path,
        )
        self.assertEqual(status_mid["stale_stages"], [])
        self.assertEqual(status_mid["parts"]["part_01"]["highlight_video"], "COMPLETED")
        self.assertEqual(status_mid["parts"]["part_02"]["storyboard_audit"], "PENDING")
        self.assertEqual(status_mid["next_action"], "AUTHOR_AND_INSPECT_PART_STORYBOARDS")

    def test_upstream_source_or_outline_change_invalidates_downstream_stages(self):
        scan_sha = assess_series_workspace(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            domain="physics",
        )["source_sha256"]
        outline_path = self._build_approved_outline(scan_sha, domain="physics", per_concept_s=90)
        run_plan_stage(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            domain="physics",
            outline_path=outline_path,
        )

        # Fault injection 1: modify outline.json without replanning
        mutated_outline = json.loads(outline_path.read_text(encoding="utf-8"))
        mutated_outline["title"] = "Updated Physics Title"
        outline_path.write_text(json.dumps(mutated_outline, indent=2), encoding="utf-8")

        stale_outline = assess_series_workspace(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            domain="physics",
            outline_path=outline_path,
        )
        self.assertEqual(stale_outline["stages"]["lesson_plan"], "STALE_UPSTREAM_CHANGED")
        self.assertEqual(stale_outline["next_action"], "REBUILD_IN_FRESH_WORKSPACE_UPSTREAM_CHANGED")
        with self.assertRaisesRegex(SeriesOrchestratorError, "STALE_UPSTREAM_CHANGED"):
            run_prepare_parts(
                source_root=self.source_root,
                source_pdf=self.source_pdf,
                workspace=self.workspace,
                outline_path=outline_path,
                domain="physics",
            )

        # Fault injection 2: mutate source.pdf
        _write_pdf(
            self.source_pdf,
            [
                "Page 1 revised content for invalidation test.",
                "Page 2 revised content.",
                "Page 3 revised content.",
                "Page 4 revised content.",
            ],
        )
        stale_source = assess_series_workspace(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            domain="physics",
        )
        self.assertEqual(stale_source["stages"]["source_scan"], "STALE_UPSTREAM_CHANGED")
        self.assertEqual(stale_source["stages"]["lesson_plan"], "STALE_UPSTREAM_CHANGED")
        self.assertIn("source_scan", stale_source["stale_stages"])

    def test_custom_domain_profile_and_package_cli_dispatch(self):
        # Custom chemistry profile proves multidisciplinary non-physics execution
        chem_profile = json.loads((ROOT / "selenium_pipeline/domains/profiles/physics.json").read_text(encoding="utf-8"))
        chem_profile["id"] = "chemistry"
        chem_profile["display_name"] = "Chemistry"
        chem_path = self.root / "chemistry.json"
        chem_path.write_text(json.dumps(chem_profile, indent=2), encoding="utf-8")

        proc = subprocess.run(
            [
                sys.executable, "-m", "selenium_pipeline", "series", "status",
                "--source-root", str(self.source_root),
                "--source-pdf", str(self.source_pdf),
                "--workspace", str(self.workspace),
                "--domain", "chemistry",
                "--profile-file", str(chem_path),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["profile"], {"id": "chemistry", "version": "1.0.0"})
        self.assertEqual(payload["next_action"], "RUN_PLAN_OR_DRAFT_OUTLINE")

    def test_workspace_inside_source_root_is_rejected(self):
        nested = self.source_root / "2" / "2.2" / ".unsafe_series_work"
        with self.assertRaisesRegex(SeriesOrchestratorError, "isolated outside source_root"):
            assess_series_workspace(
                source_root=self.source_root,
                source_pdf=self.source_pdf,
                workspace=nested,
                domain="general",
            )

    def _prepare_authored_part_01(self, *, domain: str = "mathematics", per_concept_s: int = 220):
        draft_res = run_plan_stage(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            domain=domain,
        )
        outline_path = self._build_approved_outline(
            draft_res["source_sha256"], domain=domain, per_concept_s=per_concept_s,
        )
        run_plan_stage(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            domain=domain,
            outline_path=outline_path,
        )
        run_prepare_parts(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            outline_path=outline_path,
            domain=domain,
        )
        draft_board = json.loads(
            (self.workspace / "parts" / "part_01" / "storyboard_draft.json").read_text(encoding="utf-8")
        )
        authored = copy.deepcopy(draft_board)
        for seg in authored["narration_segments"]:
            if "REVIEW REQUIRED" in seg["spoken_text"]:
                seg["spoken_text"] = (
                    "Explain this mathematical concept clearly using exact definitions from the source."
                )
        authored_path = self.root / "part_01_authored.json"
        authored_path.write_text(json.dumps(authored, indent=2), encoding="utf-8")
        return outline_path, authored, authored_path

    def test_recover_candidate_from_quarantine_file_offline(self):
        outline_path, authored, _authored_path = self._prepare_authored_part_01()
        fenced = "```json\n" + json.dumps(authored, indent=2) + "\n```"
        q_dir = self.root / "quarantine"
        snap = quarantine_snapshot(
            {"text": fenced, "generating": False, "capture_status": "visible_model_response"},
            directory=q_dir,
            reason="offline_recovery_test",
        )
        res = run_recover_candidate(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            outline_path=outline_path,
            part_id="part_01",
            quarantine_file=snap["raw_path"],
            domain="mathematics",
        )
        self.assertEqual(res["status"], "CANDIDATE_RECOVERED_REVIEW_REQUIRED")
        self.assertFalse(res["human_academic_review_verified"])
        self.assertFalse(res["student_published"])
        candidate_file = Path(res["candidate_path"])
        self.assertTrue(candidate_file.is_file())
        self.assertEqual(json.loads(candidate_file.read_text(encoding="utf-8")), authored)

        status = assess_series_workspace(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            domain="mathematics",
            outline_path=outline_path,
        )
        self.assertEqual(status["parts"]["part_01"]["storyboard_candidate"], "COMPLETED")
        self.assertEqual(status["parts"]["part_02"]["storyboard_candidate"], "PENDING")

    def test_stage_tts_accept_wavs_and_default_compose_part(self):
        outline_path, authored, authored_path = self._prepare_authored_part_01()
        run_inspect_part(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            outline_path=outline_path,
            part_id="part_01",
            storyboard_path=authored_path,
            domain="mathematics",
        )

        # Fault injection: stale storyboard_sha256 in review receipt must fail closed before creating tts_job/
        bad_receipt_path = self.root / "bad_review_receipt.json"
        bad_receipt_path.write_text(
            json.dumps({
                "status": "approved",
                "storyboard_sha256": "0" * 64,
                "reviewed_by": "Independent Reviewer",
                "review_note": "Mismatched hash must be rejected by stage-tts.",
            }),
            encoding="utf-8",
        )
        with self.assertRaises(SeriesBridgeError):
            run_stage_tts(
                source_root=self.source_root,
                source_pdf=self.source_pdf,
                workspace=self.workspace,
                outline_path=outline_path,
                part_id="part_01",
                storyboard_path=authored_path,
                review_receipt_path=bad_receipt_path,
                domain="mathematics",
            )
        self.assertFalse((self.workspace / "parts" / "part_01" / "tts_job").exists())

        # Valid review receipt
        receipt_path = self.root / "part_01_review_receipt.json"
        receipt_path.write_text(
            json.dumps({
                "status": "approved",
                "storyboard_sha256": canonical_sha256(authored),
                "reviewed_by": "Independent Reviewer",
                "review_note": "Synthetic storyboard structurally and textually approved for TTS staging test.",
            }),
            encoding="utf-8",
        )
        staged = run_stage_tts(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            outline_path=outline_path,
            part_id="part_01",
            storyboard_path=authored_path,
            review_receipt_path=receipt_path,
            domain="mathematics",
        )
        self.assertEqual(staged["status"], "TTS_JOB_STAGED_NOT_SYNTHESIZED")
        self.assertFalse(staged["human_academic_review_verified"])
        tts_dir = Path(staged["tts_job_dir"])
        self.assertTrue((tts_dir / "tts_job_manifest.json").is_file())

        # Simulate generated PCM WAVs and tts_input_manifest.json inside tts_job/
        slides_meta = []
        for idx, seg in enumerate(authored["narration_segments"], 1):
            wav_path = tts_dir / f"slide{idx}.wav"
            _write_wav(wav_path, duration_s=0.45, freq_hz=210.0 + idx * 12.0)
            slides_meta.append({
                "slide": idx,
                "source_text": seg["spoken_text"],
                "tts_text": seg["spoken_text"],
                "provider": "gemini",
                "model": "gemini-3.8-flash-lite-tts",
                "voice": "Kore",
            })
        (tts_dir / "tts_input_manifest.json").write_text(
            json.dumps({"slides": slides_meta}, indent=2), encoding="utf-8",
        )

        accepted = run_accept_wavs(
            workspace=self.workspace,
            part_id="part_01",
            pause_after_ms=80,
        )
        self.assertEqual(accepted["status"], "WAV_MANIFEST_ACCEPTED_ACOUSTIC_QA_PENDING")
        self.assertEqual(accepted["segment_count"], len(authored["narration_segments"]))
        self.assertTrue(Path(accepted["wav_manifest_path"]).is_file())

        status = assess_series_workspace(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            domain="mathematics",
            outline_path=outline_path,
        )
        self.assertEqual(status["parts"]["part_01"]["tts_job"], "COMPLETED")
        self.assertEqual(status["parts"]["part_01"]["wav_manifest"], "COMPLETED")

        # Compose using default staged wav_manifest.json and tts_job/ (no explicit --manifest/--audio-root)
        inst_pdf = self.root / "part_01_default_inst.pdf"
        _make_instrumented_pdf_for_storyboard(inst_pdf, authored)
        comp = run_compose_part(
            workspace=self.workspace,
            part_id="part_01",
            storyboard_path=authored_path,
            instrumented_pdf=inst_pdf,
            scale=1.5,
        )
        self.assertEqual(comp["status"], "HIGHLIGHT_PREVIEW_COMPOSED_UNREVIEWED")
        mp4 = Path(comp["output_mp4"])
        self.assertTrue(mp4.is_file())
        self.assertLess(comp["duration_s"], 630.0)
        self.assertTrue(probe_mp4(mp4, exe=ffmpeg_path())["audio"])

    def test_verify_series_passes_valid_bundle_and_rejects_tampered_receipt(self):
        # Reuse a real composed MP4 + WAV + timeline from the orchestrator
        _outline_path, authored, authored_path = self._prepare_authored_part_01()
        inst_pdf = self.root / "verify_inst.pdf"
        _make_instrumented_pdf_for_storyboard(inst_pdf, authored)
        audio_dir = self.root / "verify_audio"
        audio_dir.mkdir()
        manifest = []
        for idx, seg in enumerate(authored["narration_segments"], 1):
            wav_name = f"seg_{idx:02d}.wav"
            _write_wav(audio_dir / wav_name, duration_s=0.45, freq_hz=200.0 + idx * 15.0)
            manifest.append({
                "segment_id": seg["segment_id"],
                "filename": wav_name,
                "speech_sha256": hashlib.sha256(seg["spoken_text"].encode("utf-8")).hexdigest(),
                "voice_id": "Kore",
                "pause_after_ms": 80 if idx < len(authored["narration_segments"]) else 0,
            })
        manifest_path = self.root / "verify_manifest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        comp = run_compose_part(
            workspace=self.workspace,
            part_id="part_01",
            storyboard_path=authored_path,
            instrumented_pdf=inst_pdf,
            wav_manifest_path=manifest_path,
            audio_root=audio_dir,
            scale=1.5,
        )

        # Build a self-contained production_video_contract bundle
        bundle = self.root / "series_bundle"
        part_dir = bundle / "part_01"
        part_dir.mkdir(parents=True)
        shutil.copy2(self.source_pdf, bundle / "source.pdf")
        shutil.copy2(comp["output_mp4"], part_dir / "part_01.mp4")
        ws_part = self.workspace / "parts" / "part_01"
        shutil.copy2(ws_part / "narration.wav", part_dir / "narration.wav")

        timeline = json.loads((ws_part / "narration_timeline.json").read_text(encoding="utf-8"))
        video_receipt = json.loads((ws_part / "highlight_video_receipt.json").read_text(encoding="utf-8"))
        wav_sha = hashlib.sha256((part_dir / "narration.wav").read_bytes()).hexdigest()
        mp4_sha = hashlib.sha256((part_dir / "part_01.mp4").read_bytes()).hexdigest()
        events = [
            {
                "slide_id": ev["slide_id"],
                "target_id": ev["element_ids"][0],
                "start_ms": ev["start_ms"],
                "end_ms": ev["end_ms"],
            }
            for ev in timeline["events"]
        ]
        cues = {
            "status": "approved_audio_timed_visual_cues",
            "audio_sha256": wav_sha,
            "events": events,
        }
        alignment = {
            "status": "verified_final_audio_alignment",
            "audio_sha256": wav_sha,
            "duration_ms": timeline["duration_ms"],
            "events": events,
        }
        (part_dir / "visual_cues.json").write_text(json.dumps(cues, indent=2), encoding="utf-8")
        (part_dir / "narration_alignment.json").write_text(json.dumps(alignment, indent=2), encoding="utf-8")
        part_receipt = {
            "schema_version": 1,
            "part_id": "part_01",
            "status": "accepted_synchronized_part",
            "renderer": "audio_timed_highlight_renderer",
            "unverified": False,
            "mp4_sha256": mp4_sha,
            "audio_sha256": wav_sha,
            "visual_cues_sha256": hashlib.sha256((part_dir / "visual_cues.json").read_bytes()).hexdigest(),
            "alignment_sha256": hashlib.sha256((part_dir / "narration_alignment.json").read_bytes()).hexdigest(),
            "duration_s": video_receipt["duration_s"],
            "encoded_transition_qa": video_receipt["encoded_transition_qa"],
        }
        (part_dir / "part_receipt.json").write_text(json.dumps(part_receipt, indent=2), encoding="utf-8")
        completion = {
            "schema_version": 1,
            "status": "accepted_synchronized_series",
            "source_sha256": hashlib.sha256((bundle / "source.pdf").read_bytes()).hexdigest(),
            "parts": [
                {
                    "part_id": "part_01",
                    "receipt_sha256": hashlib.sha256((part_dir / "part_receipt.json").read_bytes()).hexdigest(),
                }
            ],
        }
        (bundle / "lecture_completion.json").write_text(json.dumps(completion, indent=2), encoding="utf-8")

        verified = run_verify_series(series_folder=bundle)
        self.assertEqual(verified["status"], "accepted_synchronized_series")
        self.assertEqual(verified["verification_scope"], "technical_media_only")
        self.assertFalse(verified["human_academic_approval_verified"])
        self.assertFalse(verified["student_publication_permitted"])

        # Fault injection: tamper with part_01.mp4 -> must reject in both Python API and CLI
        with (part_dir / "part_01.mp4").open("ab") as handle:
            handle.write(b"\x00")
        with self.assertRaises(VideoContractError):
            run_verify_series(series_folder=bundle)

        proc = subprocess.run(
            [
                sys.executable, "-m", "selenium_pipeline", "series", "verify-series",
                "--series-folder", str(bundle),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("Series orchestrator blocked:", proc.stderr)


if __name__ == "__main__":
    unittest.main()
