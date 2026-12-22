"""Independent offline & fault-injection tests for automated no-human-review student release gate."""
from __future__ import annotations

import copy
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

from selenium_pipeline.lecture_release_gate import (
    POLICY_ID,
    RELEASE_RECEIPT_FILENAME,
    ReleaseGateError,
    evaluate_automated_student_release,
    load_automated_release_policy,
    verify_student_release_receipt,
)
from selenium_pipeline.series_orchestrator import (
    run_accept_wavs,
    run_compose_part,
    run_inspect_part,
    run_package_series,
    run_plan_stage,
    run_prepare_parts,
    run_stage_tts,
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


def _write_wav(path: Path, duration_s: float = 0.65, freq_hz: float = 240.0) -> None:
    rate = 24000
    frames = int(duration_s * rate)
    pcm = b"".join(
        struct.pack("<h", int(3200 * math.sin(2.0 * math.pi * freq_hz * i / rate)))
        for i in range(frames)
    )
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(pcm)


def _make_instrumented_pdf(pdf_path: Path, storyboard: dict) -> None:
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


class AutomatedStudentReleaseGateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source_root = self.root / "Sources"
        self.source_pdf = self.source_root / "11" / "11.5" / "source.pdf"
        _write_pdf(
            self.source_pdf,
            [
                "Page 1 explains spinning top precession, gravitational torque, and angular momentum.",
                "Page 2 derives precessional angular frequency and rapid spin validity conditions.",
            ],
        )
        self.workspace = self.root / "series_workspace"

    def _build_packaged_series(self) -> tuple[Path, dict]:
        draft = run_plan_stage(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            domain="physics",
        )
        outline = {
            "schema_version": 1,
            "source_sha256": draft["source_sha256"],
            "profile": {"id": "physics", "version": "1.0.0"},
            "title": "Spinning Tops and Precession",
            "scope": {"included_pages": [1, 2], "excluded_pages": []},
            "approval": {
                "status": "approved",
                "reviewed_by": "Automated Pipeline QA",
                "coverage_note": "Both pages of the synthetic physics source are covered.",
            },
            "concepts": [
                {
                    "concept_id": "c1",
                    "title": "Gravitational torque and precession",
                    "source_pages": [1],
                    "evidence": [{
                        "page": 1,
                        "kind": "text",
                        "excerpt": "Page 1 explains spinning top precession, gravitational torque",
                    }],
                    "estimated_teaching_s": 120,
                    "prerequisites": [],
                    "boundary_after": "preferred",
                    "planned_slides": 1,
                },
                {
                    "concept_id": "c2",
                    "title": "Precessional angular frequency",
                    "source_pages": [2],
                    "evidence": [{
                        "page": 2,
                        "kind": "text",
                        "excerpt": "Page 2 derives precessional angular frequency and rapid spin",
                    }],
                    "estimated_teaching_s": 120,
                    "prerequisites": ["c1"],
                    "boundary_after": "preferred",
                    "planned_slides": 1,
                },
            ],
        }
        outline_path = self.root / "outline.json"
        outline_path.write_text(json.dumps(outline, indent=2), encoding="utf-8")
        run_plan_stage(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            domain="physics",
            outline_path=outline_path,
        )
        run_prepare_parts(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            outline_path=outline_path,
            domain="physics",
        )
        pdir = self.workspace / "parts" / "part_01"
        board = json.loads((pdir / "storyboard_draft.json").read_text(encoding="utf-8"))
        for idx, seg in enumerate(board["narration_segments"], 1):
            if "REVIEW REQUIRED" in seg["spoken_text"]:
                seg["spoken_text"] = f"Automated source grounded explanation for segment {idx} with clear terminology."
        board_path = self.root / "part_01_authored.json"
        board_path.write_text(json.dumps(board, indent=2), encoding="utf-8")
        run_inspect_part(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            outline_path=outline_path,
            part_id="part_01",
            storyboard_path=board_path,
            domain="physics",
        )
        receipt_path = self.root / "part_01_review.json"
        receipt_path.write_text(
            json.dumps({
                "status": "approved",
                "storyboard_sha256": canonical_sha256(board),
                "reviewed_by": "Automated Pipeline QA",
                "review_note": "Automated storyboard review receipt for release gate test.",
            }),
            encoding="utf-8",
        )
        staged = run_stage_tts(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            outline_path=outline_path,
            part_id="part_01",
            storyboard_path=board_path,
            review_receipt_path=receipt_path,
            domain="physics",
        )
        tts_dir = Path(staged["tts_job_dir"])
        slides_meta = []
        durations = (1.4, 1.8, 1.2, 1.4)
        for idx, seg in enumerate(board["narration_segments"], 1):
            dur = durations[(idx - 1) % len(durations)]
            _write_wav(tts_dir / f"slide{idx}.wav", duration_s=dur, freq_hz=220.0 + idx * 35.0)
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
        run_accept_wavs(workspace=self.workspace, part_id="part_01", pause_after_ms=150)
        inst_pdf = self.root / "part_01_inst.pdf"
        _make_instrumented_pdf(inst_pdf, board)
        run_compose_part(
            workspace=self.workspace,
            part_id="part_01",
            storyboard_path=board_path,
            instrumented_pdf=inst_pdf,
            scale=1.5,
        )
        run_package_series(
            source_root=self.source_root,
            source_pdf=self.source_pdf,
            workspace=self.workspace,
            domain="physics",
            outline_path=outline_path,
        )
        return outline_path, board

    def _write_passing_tts_and_voice_qa(self, board: dict) -> tuple[Path, Path]:
        pdir = self.workspace / "parts" / "part_01"
        tts_dir = pdir / "tts_job"
        segs = board["narration_segments"]
        fidelity = {
            "version": 1,
            "model": "gemini-3.8-flash",
            "threshold_percent": 99.0,
            "summary": {
                "slides": len(segs),
                "passed": len(segs),
                "review": 0,
                "mean_fidelity_percent": 100.0,
                "minimum_fidelity_percent": 100.0,
                "blocking_failures": 0,
            },
            "slides": [
                {
                    "slide": idx,
                    "audio_file": f"slide{idx}.wav",
                    "ground_truth": seg["spoken_text"],
                    "transcript": seg["spoken_text"],
                    "fidelity_percent": 100.0,
                    "status": "pass",
                    "pronunciation_issues": [],
                    "critical_token_issues": [],
                    "audio_defects": [],
                }
                for idx, seg in enumerate(segs, 1)
            ],
        }
        fid_path = tts_dir / "tts_fidelity_report.json"
        fid_path.write_text(json.dumps(fidelity, indent=2), encoding="utf-8")
        vc_path = pdir / "voice_consistency_qa.json"
        vc_path.write_text(
            json.dumps({
                f"slide{len(segs)}.wav": {
                    "same_voice": True,
                    "similarity_percent": 98.0,
                    "material_differences": [],
                    "threshold_percent": 95.0,
                    "accepted": True,
                }
            }, indent=2),
            encoding="utf-8",
        )
        return fid_path, vc_path

    def test_tracked_policy_loads_and_rejects_weakened_policy(self):
        loaded = load_automated_release_policy()
        self.assertEqual(loaded["policy"]["policy_id"], POLICY_ID)
        self.assertIs(loaded["policy"]["human_review_required"], False)

        weak = copy.deepcopy(loaded["policy"])
        weak["automated_gates"]["require_tts_fidelity_qa"] = False
        weak_path = self.root / "weak_policy.json"
        weak_path.write_text(json.dumps(weak, indent=2), encoding="utf-8")
        with self.assertRaisesRegex(ReleaseGateError, "cannot disable gate"):
            load_automated_release_policy(weak_path)

    def test_automated_release_requires_all_qa_gates_and_approves_without_human_review(self):
        outline_path, board = self._build_packaged_series()
        bundle = self.workspace / "series_bundle"

        # Fault injection 1: missing tts_fidelity_report.json must block release
        with self.assertRaisesRegex(ReleaseGateError, "tts_fidelity_report.json"):
            evaluate_automated_student_release(
                source_root=self.source_root,
                source_pdf=self.source_pdf,
                workspace=self.workspace,
                domain="physics",
                outline_path=outline_path,
                scale=1.5,
            )
        self.assertFalse((bundle / RELEASE_RECEIPT_FILENAME).exists())

        fid_path, vc_path = self._write_passing_tts_and_voice_qa(board)

        # Fault injection 2: stale ground_truth text in tts_fidelity_report.json must block
        bad_fid = json.loads(fid_path.read_text(encoding="utf-8"))
        bad_fid["slides"][0]["ground_truth"] = "Stale mismatched text"
        fid_path.write_text(json.dumps(bad_fid, indent=2), encoding="utf-8")
        with self.assertRaisesRegex(ReleaseGateError, "ground_truth mismatch"):
            evaluate_automated_student_release(
                source_root=self.source_root,
                source_pdf=self.source_pdf,
                workspace=self.workspace,
                domain="physics",
                outline_path=outline_path,
                scale=1.5,
            )
        self._write_passing_tts_and_voice_qa(board)

        # Fault injection 3: voice consistency failure must block
        bad_vc = json.loads(vc_path.read_text(encoding="utf-8"))
        k = next(iter(bad_vc))
        bad_vc[k]["accepted"] = False
        bad_vc[k]["similarity_percent"] = 82.0
        vc_path.write_text(json.dumps(bad_vc, indent=2), encoding="utf-8")
        with self.assertRaisesRegex(ReleaseGateError, "voice consistency QA failed"):
            evaluate_automated_student_release(
                source_root=self.source_root,
                source_pdf=self.source_pdf,
                workspace=self.workspace,
                domain="physics",
                outline_path=outline_path,
                scale=1.5,
            )
        self._write_passing_tts_and_voice_qa(board)

        # Pass via CLI: release-series automatically runs missing offline pixel/audio QA and approves
        proc_rel = subprocess.run(
            [
                sys.executable, "-m", "selenium_pipeline", "series", "release-series",
                "--source-root", str(self.source_root),
                "--source-pdf", str(self.source_pdf),
                "--workspace", str(self.workspace),
                "--domain", "physics",
                "--outline", str(outline_path),
                "--scale", "1.5",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=90,
        )
        self.assertEqual(proc_rel.returncode, 0, proc_rel.stdout + proc_rel.stderr)
        released = json.loads(proc_rel.stdout)
        self.assertEqual(released["status"], "APPROVED_FOR_STUDENT_PUBLICATION_AUTOMATED_QA")
        self.assertIs(released["human_review_required"], False)
        self.assertIs(released["human_academic_review_verified"], False)
        self.assertIs(released["automated_qa_verified"], True)
        self.assertIs(released["student_publication_permitted"], True)
        self.assertTrue((bundle / RELEASE_RECEIPT_FILENAME).is_file())

        # Independent verify-release CLI succeeds
        proc_ver = subprocess.run(
            [
                sys.executable, "-m", "selenium_pipeline", "series", "verify-release",
                "--series-folder", str(bundle),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc_ver.returncode, 0, proc_ver.stdout + proc_ver.stderr)
        verified = json.loads(proc_ver.stdout)
        self.assertEqual(verified["status"], "STUDENT_PUBLICATION_RELEASE_VERIFIED")
        self.assertIs(verified["student_publication_permitted"], True)
        self.assertIs(verified["human_review_required"], False)

        # Fault injection 4: refuse overwrite on second release-series call
        with self.assertRaisesRegex(ReleaseGateError, "Refusing to overwrite existing student release receipt"):
            evaluate_automated_student_release(
                source_root=self.source_root,
                source_pdf=self.source_pdf,
                workspace=self.workspace,
                domain="physics",
                outline_path=outline_path,
                scale=1.5,
            )

        # Fault injection 5: tampering with part_01.mp4 invalidates verify-release
        with (bundle / "part_01" / "part_01.mp4").open("ab") as handle:
            handle.write(b"\x00")
        with self.assertRaises(Exception):
            verify_student_release_receipt(bundle)
        proc_bad = subprocess.run(
            [
                sys.executable, "-m", "selenium_pipeline", "series", "verify-release",
                "--series-folder", str(bundle),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc_bad.returncode, 2, proc_bad.stdout + proc_bad.stderr)
        self.assertIn("Series orchestrator blocked:", proc_bad.stderr)


if __name__ == "__main__":
    unittest.main()
