"""Independent offline & fault-injection tests for unified Blueprint v1/v2 series orchestrator."""
from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import wave

import pymupdf

from selenium_pipeline.highlight_video_preview import ffmpeg_path, probe_mp4
from selenium_pipeline.series_orchestrator import (
    SeriesOrchestratorError,
    assess_series_workspace,
    run_compose_part,
    run_inspect_part,
    run_plan_stage,
    run_prepare_parts,
)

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


if __name__ == "__main__":
    unittest.main()
