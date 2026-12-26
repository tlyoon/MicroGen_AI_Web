"""Independent offline Windows tests for portable bootstrap, N-PC (>2) coordination,
and quota-stretching Hybrid Default Mode runner (MICROGEN_PORTABLE_WINDOWS_MULTI_PC_QUOTA_V1).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import wave

from selenium_pipeline import hybrid_runner, multi_pc_coordinator, windows_bootstrap

REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_wav(path: Path, samples: list[int], rate: int = 24000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def _make_fake_book(root: Path, chapters: dict[int, list[str]], published: set[str] | None = None) -> None:
    pub = published or set()
    for ch, subs in chapters.items():
        for sub in subs:
            d = root / str(ch) / sub
            d.mkdir(parents=True, exist_ok=True)
            (d / "source.pdf").write_bytes(b"%PDF-1.4\n%fake\n")
            if sub in pub:
                (d / "student_release_receipt.json").write_text(
                    json.dumps({"status": "APPROVED_FOR_STUDENT_PUBLICATION_AUTOMATED_QA"}),
                    encoding="utf-8",
                )


class PortablePolicyAndAgentConfigTests(unittest.TestCase):
    def test_tracked_policy_doc_rules_and_worker_requirements(self):
        policy_path = REPO_ROOT / "development_specs" / "portable_multi_pc_quota_policy_v1.json"
        self.assertTrue(policy_path.is_file())
        policy = json.loads(policy_path.read_text(encoding="utf-8"))
        self.assertEqual(policy["policy_id"], windows_bootstrap.POLICY_ID)
        self.assertEqual(policy["supported_platforms"], ["win32"])
        self.assertFalse(policy["linux_ci_required"])
        self.assertEqual(policy["multi_pc_coordination"]["max_concurrent_pcs"], "unbounded_n_gt_2")
        self.assertEqual(policy["antigravity_quota_stretching"]["default_tts_qa_mode"], "two_tier")

        env_cfg = json.loads((REPO_ROOT / ".agents" / "environment.json").read_text(encoding="utf-8"))
        self.assertEqual(env_cfg["platform"], "windows")
        self.assertNotIn("apt-get", env_cfg["install"])
        self.assertIn("selenium_pipeline.windows_bootstrap --ensure", env_cfg["install"])

        self.assertTrue((REPO_ROOT / "docs" / "MicroGen_Portable_Windows_Multi_PC_Contract_20261226.md").is_file())
        self.assertTrue((REPO_ROOT / ".agents" / "rules" / "maw-portable-quota-and-multipc.md").is_file())
        self.assertTrue((REPO_ROOT / ".agents" / "skills" / "maw-hybrid-production" / "SKILL.md").is_file())
        self.assertTrue((REPO_ROOT / "scripts" / "Launch-MicroGen.ps1").is_file())

        req_txt = (REPO_ROOT / "requirements-worker.txt").read_text(encoding="utf-8").lower()
        for pkg in ("faster-whisper", "numpy", "jsonschema", "google-genai", "pymupdf", "imageio-ffmpeg"):
            self.assertIn(pkg, req_txt)


class WindowsBootstrapAndMicrovidTests(unittest.TestCase):
    def test_microvid_home_work_dirs_and_secret_safe_auth_discovery(self):
        with tempfile.TemporaryDirectory() as td:
            local_app = Path(td) / "AppDataLocal"
            mv = local_app / "Microvid"
            mv.mkdir(parents=True)
            secret_token = "AIzaSySUPER_SECRET_NEVER_PRINT_12345"
            (mv / ".env").write_text(
                f"GEMINI_API_KEY_1={secret_token}\n"
                "MICROGEN_GEMINI_LANE_DIR=G:\\My Drive\\MicroGen_Coordination\\gemini_lane\n",
                encoding="utf-8",
            )
            (mv / "application_default_credentials.json").write_text("{}", encoding="utf-8")
            (mv / "youtube_token.json").write_text("{}", encoding="utf-8")
            (mv / "drive_token.json").write_text("{}", encoding="utf-8")

            env = {"LOCALAPPDATA": str(local_app)}
            self.assertEqual(windows_bootstrap.microvid_home(env), mv.resolve())
            ws = windows_bootstrap.subchapter_workspace_dir(Path(r"G:\My Drive\Serway\Serway_22_27"), "22.3", environ=env)
            self.assertTrue(str(ws).startswith(str((mv / "work" / "workspaces").resolve())))
            self.assertTrue(ws.is_dir())

            auth = windows_bootstrap.discover_microvid_auth_files(env)
            serialized = json.dumps(auth)
            self.assertNotIn(secret_token, serialized)
            self.assertEqual(auth["gemini_api_key_vars_configured"], 1)
            self.assertIsNotNone(auth["auth_files"]["env_file"])
            self.assertIsNotNone(auth["auth_files"]["google_adc"])
            self.assertIsNotNone(auth["auth_files"]["google_drive_token"])
            self.assertIsNotNone(auth["auth_files"]["youtube_token"])

    def test_find_existing_microgen_ai_in_miniforge_and_explicit_override(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mf_py = root / "user" / "miniforge3" / "envs" / "microgen_ai" / "python.exe"
            mf_py.parent.mkdir(parents=True)
            mf_py.write_bytes(b"fake-py")

            env = {
                "USERPROFILE": str(root / "user"),
                "LOCALAPPDATA": str(root / "local"),
                "ProgramData": str(root / "progdata"),
            }
            found, source = windows_bootstrap.find_microgen_ai_python(
                environ=env, current_python=root / "system_python.exe"
            )
            self.assertEqual(found, mf_py.resolve())
            self.assertEqual(source, "standard_windows_env_scan")

            explicit_py = root / "custom" / "python.exe"
            explicit_py.parent.mkdir(parents=True)
            explicit_py.write_bytes(b"explicit")
            env["MICROGEN_PIPELINE_PYTHON"] = str(explicit_py)
            found2, source2 = windows_bootstrap.find_microgen_ai_python(
                environ=env, current_python=root / "system_python.exe"
            )
            self.assertEqual(found2, explicit_py.resolve())
            self.assertEqual(source2, "configured_microgen_pipeline_python")

    def test_ensure_microgen_ai_creates_conda_first_and_falls_back_to_microvid_venv(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env = {
                "USERPROFILE": str(root / "user"),
                "LOCALAPPDATA": str(root / "local"),
                "ProgramData": str(root / "progdata"),
            }
            # Case A: Conda exists -> creates via conda
            conda_bat = root / "user" / "miniforge3" / "condabin" / "conda.bat"
            conda_bat.parent.mkdir(parents=True)
            conda_bat.write_text("@echo off\n", encoding="utf-8")
            created_conda_py = root / "user" / "miniforge3" / "envs" / "microgen_ai" / "python.exe"

            calls: list[list[str]] = []

            def fake_run_conda(cmd, **_kw):
                calls.append(list(cmd))
                if "create" in cmd:
                    created_conda_py.parent.mkdir(parents=True, exist_ok=True)
                    created_conda_py.write_bytes(b"conda-py")
                    return subprocess.CompletedProcess(cmd, 0, "ok", "")
                if "--envs" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, json.dumps({"envs": []}), "")
                return subprocess.CompletedProcess(cmd, 0, "", "")

            with patch.object(windows_bootstrap.shutil, "which", return_value=None):
                res = windows_bootstrap.ensure_microgen_ai_env(
                    environ=env, current_python=root / "sys_py.exe", run_fn=fake_run_conda
                )
            self.assertEqual(res["status"], "CREATED_CONDA_ENV")
            self.assertTrue(res["created"])
            self.assertEqual(Path(res["python_exe"]), created_conda_py.resolve())

            # Case B: No Conda -> falls back to %LOCALAPPDATA%\Microvid\envs\microgen_ai venv
            env_b = {
                "USERPROFILE": str(root / "user_b"),
                "LOCALAPPDATA": str(root / "local_b"),
                "ProgramData": str(root / "progdata_b"),
            }
            venv_py = root / "local_b" / "Microvid" / "envs" / "microgen_ai" / "Scripts" / "python.exe"

            def fake_run_venv(cmd, **_kw):
                if "-m" in cmd and "venv" in cmd:
                    venv_py.parent.mkdir(parents=True, exist_ok=True)
                    venv_py.write_bytes(b"venv-py")
                    return subprocess.CompletedProcess(cmd, 0, "ok", "")
                return subprocess.CompletedProcess(cmd, 0, "", "")

            with patch.object(windows_bootstrap.shutil, "which", return_value=None):
                res_b = windows_bootstrap.ensure_microgen_ai_env(
                    environ=env_b, current_python=root / "sys_py.exe", run_fn=fake_run_venv
                )
            self.assertEqual(res_b["status"], "CREATED_MICROVID_VENV")
            self.assertTrue(res_b["created"])
            self.assertEqual(Path(res_b["python_exe"]), venv_py.resolve())

    def test_check_missing_libraries_real_subprocess_handles_missing_dotted_parent(self):
        missing = windows_bootstrap.check_missing_libraries(
            Path(sys.executable),
            required_modules=(
                ("nonexistent_parent_xyz_123.genai", "fake-google-genai"),
                ("nonexistent_parent_xyz_123.cloud.texttospeech", "fake-google-tts"),
                ("json", "stdlib-json"),
            ),
        )
        self.assertEqual(missing, ["fake-google-genai", "fake-google-tts"])

    def test_first_launch_auto_installs_missing_libraries_and_writes_state(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            py_exe = root / "microgen_ai" / "python.exe"
            py_exe.parent.mkdir(parents=True)
            py_exe.write_bytes(b"py")
            env = {"LOCALAPPDATA": str(root / "local")}

            probe_count = {"n": 0}
            pip_calls: list[list[str]] = []

            def fake_run(cmd, **_kw):
                if "-c" in cmd and "find_spec" in cmd[2]:
                    probe_count["n"] += 1
                    missing = ["faster-whisper", "numpy"] if probe_count["n"] == 1 else []
                    return subprocess.CompletedProcess(cmd, 0, json.dumps(missing), "")
                if "-m" in cmd and "pip" in cmd:
                    pip_calls.append(list(cmd))
                    return subprocess.CompletedProcess(cmd, 0, "Successfully installed", "")
                return subprocess.CompletedProcess(cmd, 0, "", "")

            info = windows_bootstrap.ensure_required_libraries(
                py_exe, repo_root=REPO_ROOT, environ=env, auto_install=True, run_fn=fake_run
            )
            self.assertEqual(info["status"], "LIBRARIES_INSTALLED")
            self.assertTrue(info["installed_now"])
            self.assertEqual(info["missing_before"], ["faster-whisper", "numpy"])
            self.assertEqual(info["missing_after"], [])
            self.assertEqual(len(pip_calls), 1)
            self.assertTrue(Path(info["state_file"]).is_file())

    def test_system_tools_uses_imageio_ffmpeg_fallback_and_reports_missing_pdflatex(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fake_ff = root / "ffmpeg-win.exe"
            fake_ff.write_bytes(b"ff")
            fake_py = root / "py.exe"
            fake_py.write_bytes(b"py")

            def fake_run(cmd, **_kw):
                return subprocess.CompletedProcess(cmd, 0, str(fake_ff) + "\n", "")

            with patch.object(windows_bootstrap.shutil, "which", return_value=None), patch.object(
                windows_bootstrap, "_find_pdflatex", return_value=None
            ):
                res = windows_bootstrap.check_windows_system_tools(
                    python_exe=fake_py, environ={"LOCALAPPDATA": str(root)}, run_fn=fake_run
                )
            self.assertEqual(res["ffmpeg"], str(fake_ff.resolve()))
            self.assertEqual(res["ffmpeg_source"], "imageio_ffmpeg")
            self.assertEqual(res["status"], "SYSTEM_TOOLS_MISSING")
            self.assertEqual(len(res["missing_tools"]), 1)
            self.assertEqual(res["missing_tools"][0]["tool"], "pdflatex")


class ArbitraryMultiPCCoordinatorTests(unittest.TestCase):
    def test_parse_chapter_spec_ranges_and_custom_order(self):
        self.assertEqual(multi_pc_coordinator.parse_chapter_spec("22-24,27"), [22, 23, 24, 27])
        self.assertEqual(multi_pc_coordinator.parse_chapter_spec("10-14,8,9"), [10, 11, 12, 13, 14, 8, 9])

    def test_five_concurrent_pcs_claim_disjoint_subchapters_skipping_published(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            book = root / "Serway_22_27"
            coord_dir = root / "shared_claims"
            _make_fake_book(
                book,
                {
                    22: ["22.1", "22.2", "22.3"],
                    23: ["23.1", "23.2", "23.3"],
                    24: ["24.1", "24.2"],
                },
                published={"22.1"},
            )

            pcs = [
                multi_pc_coordinator.SubchapterClaimCoordinator(
                    coord_dir=coord_dir, host=f"PC-{i}", worker_id=f"pc{i}_w1", settle_s=0.0
                )
                for i in range(1, 6)
            ]

            claimed_by_pc: dict[str, list[str]] = {f"PC-{i}": [] for i in range(1, 6)}
            all_claimed: list[str] = []
            # Round-robin across 5 PCs until queue empties
            while True:
                progressed = False
                for pc in pcs:
                    lease = pc.claim_next(book, chapters=[22, 23, 24])
                    if lease is not None:
                        sub = lease.payload["subchapter"]
                        claimed_by_pc[pc.host].append(sub)
                        all_claimed.append(sub)
                        progressed = True
                if not progressed:
                    break

            # 22.1 was already published; remaining 7 must be claimed with ZERO duplicates across all 5 PCs!
            self.assertNotIn("22.1", all_claimed)
            self.assertEqual(len(all_claimed), 7)
            self.assertEqual(len(set(all_claimed)), 7)
            status = pcs[0].fleet_status(book, chapters=[22, 23, 24])
            self.assertEqual(status["published_count"], 1)
            self.assertEqual(status["active_count"], 7)
            self.assertEqual(status["unclaimed_count"], 0)
            self.assertEqual(len(status["active_hosts"]), 5)

    def test_explicit_overlap_guard_blocks_second_pc_and_stale_lease_recovers(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            book = root / "Serway_22_27"
            coord_dir = root / "shared_claims"
            _make_fake_book(book, {22: ["22.2"]})

            pc1 = multi_pc_coordinator.SubchapterClaimCoordinator(
                coord_dir=coord_dir, host="PC-ALPHA", lease_ttl_s=60.0, settle_s=0.0
            )
            pc2 = multi_pc_coordinator.SubchapterClaimCoordinator(
                coord_dir=coord_dir, host="PC-BETA", lease_ttl_s=60.0, settle_s=0.0
            )

            lease1 = pc1.claim_subchapter(book, "22.2")
            self.assertIsNotNone(lease1)

            # PC-BETA attempting explicit claim on same subchapter must fail closed!
            with self.assertRaises(multi_pc_coordinator.MultiPCClaimError):
                pc2.claim_subchapter(book, "22.2")

            # Fault injection: simulate PC-ALPHA crash (expired heartbeat + old mtime)
            payload = json.loads(lease1.claim_path.read_text(encoding="utf-8"))
            old_ts = time.time() - 3600.0
            payload["heartbeat_epoch"] = old_ts
            lease1.claim_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            os.utime(lease1.claim_path, (old_ts, old_ts))

            # PC-BETA automatically expires PC-ALPHA's stale claim and takes over cleanly!
            lease2 = pc2.claim_subchapter(book, "22.2")
            self.assertIsNotNone(lease2)
            self.assertEqual(lease2.payload["host"], "PC-BETA")
            self.assertEqual(len(list((coord_dir / "expired").glob("*.json"))), 1)

            done = pc2.complete_claim(book, "22.2", release_receipt_sha256="abc123")
            self.assertTrue(done.is_file())
            self.assertEqual(len(list((coord_dir / "active").glob("*.claim.json"))), 0)

    def test_deterministic_tie_break_on_simultaneous_cloud_drive_claims(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            book = root / "Serway_22_27"
            coord_dir = root / "shared_claims"
            _make_fake_book(book, {25: ["25.1"]})

            pc_early = multi_pc_coordinator.SubchapterClaimCoordinator(
                coord_dir=coord_dir, host="PC-01", settle_s=0.0
            )
            pc_late = multi_pc_coordinator.SubchapterClaimCoordinator(
                coord_dir=coord_dir, host="PC-02", settle_s=0.0
            )
            pc_early._ensure_dirs()
            key = pc_early.claim_key(book, "25.1")
            # Pre-plant an earlier active claim from PC-01 during settle window simulation
            early_path = pc_early.active_dir / f"{key}__20261226T000000000000Z__PC_01__aaa111.claim.json"
            early_path.write_text(
                json.dumps({
                    "claim_key": key,
                    "subchapter": "25.1",
                    "host": "PC-01",
                    "worker_id": "pc01",
                    "pid": 100,
                    "token": "aaa111",
                    "created_utc": "2026-12-26T00:00:00+00:00",
                    "heartbeat_epoch": time.time(),
                    "lease_ttl_s": 1800.0,
                }),
                encoding="utf-8",
            )
            # PC-02 tries to claim without raising -> yields immediately and leaves PC-01's claim intact
            res = pc_late.claim_subchapter(book, "25.1", raise_on_conflict=False)
            self.assertIsNone(res)
            self.assertTrue(early_path.is_file())
            self.assertEqual(len(list(pc_late.active_dir.glob("*.claim.json"))), 1)


class HybridRunnerQuotaGuardsTests(unittest.TestCase):
    def test_spoken_word_budget_guard_prevents_overlength_tts_waste(self):
        ok_sb = {"narration_segments": [{"spoken_text": "word " * 400}, {"spoken_text": "word " * 500}]}
        res_ok = hybrid_runner.evaluate_spoken_word_budget(ok_sb, max_spoken_words=1280)
        self.assertTrue(res_ok["ok"])
        self.assertEqual(res_ok["total_words"], 900)

        long_sb = {"narration_segments": [{"spoken_text": "word " * 700}, {"spoken_text": "word " * 700}]}
        res_bad = hybrid_runner.evaluate_spoken_word_budget(long_sb, max_spoken_words=1280)
        self.assertFalse(res_bad["ok"])
        self.assertEqual(res_bad["total_words"], 1400)

    def test_auto_pause_picker_avoids_silent_waveform_window(self):
        with tempfile.TemporaryDirectory() as td:
            pdir = Path(td) / "part_01"
            tts_dir = pdir / "tts_job"
            # Build 5 clips (1.0 s each) where slide 1 has loud speech and slide 2 has a brief silence dip right around 20%
            loud = [4000] * 24000
            quiet_mid = [4000] * 8000 + [0] * 8000 + [4000] * 8000
            _make_wav(tts_dir / "slide1.wav", loud)
            _make_wav(tts_dir / "slide2.wav", quiet_mid)
            _make_wav(tts_dir / "slide3.wav", loud)
            _make_wav(tts_dir / "slide4.wav", loud)
            _make_wav(tts_dir / "slide5.wav", loud)
            sb = {
                "narration_segments": [
                    {"slide_id": f"part_01.s00{i}"} for i in range(1, 6)
                ]
            }
            pause_ms, rmss = hybrid_runner._select_clean_pause_after_ms(pdir, sb, min_rms=300.0)
            self.assertIn(pause_ms, hybrid_runner.DEFAULT_PAUSE_CANDIDATES_MS)
            self.assertGreaterEqual(min(rmss), 300.0)

    def test_archive_and_publish_preserves_storage_and_source_pdf(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src_dir = root / "22" / "22.1"
            src_dir.mkdir(parents=True)
            (src_dir / "source.pdf").write_bytes(b"%PDF-source-untouched")
            storage = src_dir / "storage"
            storage.mkdir()
            (storage / "keep_me.txt").write_text("do not touch", encoding="utf-8")
            (src_dir / "old_slides.mp4").write_bytes(b"old-video")

            ws = root / "ws"
            p1 = ws / "parts" / "part_01"
            (p1 / "tts_job").mkdir(parents=True)
            (ws / "figures").mkdir(parents=True)
            pkg = ws / "series_package" / "part_01"
            pkg.mkdir(parents=True)

            (pkg / "part_01.mp4").write_bytes(b"new-mp4")
            (p1 / "clean_slides.pdf").write_bytes(b"new-pdf")
            (p1 / "slides.tex").write_text("% tex", encoding="utf-8")
            (p1 / "tts_job" / "script.txt").write_text("script", encoding="utf-8")
            (p1 / "tts_job" / "tts_fidelity_report.md").write_text("# report", encoding="utf-8")
            (p1 / "tts_job" / "tts_fidelity_report.json").write_text("{}", encoding="utf-8")
            (ws / "figures" / "fig_22_1.png").write_bytes(b"png")
            (ws / "series_package" / "student_release_receipt.json").write_text("{}", encoding="utf-8")
            (ws / "series_package" / "lecture_completion.json").write_text("{}", encoding="utf-8")

            res = hybrid_runner._archive_and_publish(
                source_dir=src_dir,
                ws=ws,
                plan={"parts": [{"part_id": "part_01"}]},
                archive_dir_name="storage_2",
            )
            self.assertEqual(res["archived_items"], ["old_slides.mp4"])
            self.assertTrue((src_dir / "storage_2" / "old_slides.mp4").is_file())
            self.assertEqual((src_dir / "source.pdf").read_bytes(), b"%PDF-source-untouched")
            self.assertEqual((src_dir / "storage" / "keep_me.txt").read_text(encoding="utf-8"), "do not touch")
            self.assertEqual((src_dir / "slides.mp4").read_bytes(), b"new-mp4")
            self.assertTrue((src_dir / "figures" / "fig_22_1.png").is_file())


if __name__ == "__main__":
    unittest.main()
