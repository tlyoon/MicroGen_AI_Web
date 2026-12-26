"""Offline & fault-injection tests for decoupled finish worker, quota-aware claim
leases, and provider-free Antigravity campaign auto-resume supervisor.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from selenium_pipeline import antigravity_campaign_supervisor as sup
from selenium_pipeline import hybrid_finish_worker as hfw
from selenium_pipeline import hybrid_runner
from selenium_pipeline import multi_pc_coordinator as mpc
from selenium_pipeline import windows_bootstrap

REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_source_root(tmp: Path, book_name: str, subchapters: list[str]) -> Path:
    root = tmp / book_name
    for sub in subchapters:
        ch = sub.split(".", 1)[0]
        sdir = root / ch / sub
        sdir.mkdir(parents=True, exist_ok=True)
        (sdir / "source.pdf").write_bytes(b"%PDF-1.4\n%test\n")
    return root


def _mark_published(source_root: Path, sub: str) -> None:
    ch = sub.split(".", 1)[0]
    sdir = source_root / ch / sub
    (sdir / "student_release_receipt.json").write_text(
        json.dumps({"status": "APPROVED_FOR_STUDENT_PUBLICATION_AUTOMATED_QA"}),
        encoding="utf-8",
    )


def _seed_authored_workspace(ws: Path, *, part_ids: list[str] | None = None, include_pdf: bool = True) -> Path:
    pids = part_ids or ["part_01"]
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "source_text.txt").write_text("source", encoding="utf-8")
    (ws / "outline_reviewed.json").write_text(json.dumps({"title": "Test"}), encoding="utf-8")
    (ws / "lesson_plan.json").write_text(
        json.dumps({"parts": [{"part_id": pid} for pid in pids]}),
        encoding="utf-8",
    )
    for pid in pids:
        pdir = ws / "parts" / pid
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "storyboard_authored.json").write_text(
            json.dumps({"part_id": pid, "slides": [], "narration_segments": []}),
            encoding="utf-8",
        )
        (pdir / "slides.tex").write_text(f"% {pid}\n", encoding="utf-8")
        if include_pdf:
            (pdir / "slides.pdf").write_bytes(b"%PDF-1.4\n")
    return ws


class TestPolicyAndDocs(unittest.TestCase):
    def test_policy_docs_rules_skill_and_watcher_script_present(self):
        policy_path = REPO_ROOT / "development_specs" / "portable_multi_pc_quota_policy_v1.json"
        policy = json.loads(policy_path.read_text(encoding="utf-8"))
        self.assertEqual(policy["policy_id"], windows_bootstrap.POLICY_ID)
        qr = policy["quota_resilience_and_auto_resume"]
        self.assertEqual(qr["detached_finish_worker_module"], "selenium_pipeline.hybrid_finish_worker")
        self.assertEqual(qr["campaign_supervisor_module"], "selenium_pipeline.antigravity_campaign_supervisor")
        self.assertEqual(qr["task_scheduler_script"], "scripts/Watch-MicroGenCampaign.ps1")
        self.assertTrue(qr["claim_heartbeat_during_finish"])
        self.assertEqual(qr["quota_wait_llm_calls"], 0)
        self.assertEqual(qr["read_only_quota_probe"], "agy usage")

        self.assertTrue((REPO_ROOT / "scripts" / "Watch-MicroGenCampaign.ps1").is_file())
        ps_text = (REPO_ROOT / "scripts" / "Watch-MicroGenCampaign.ps1").read_text(encoding="utf-8")
        self.assertIn("InstallTask", ps_text)
        self.assertIn("UninstallTask", ps_text)
        self.assertIn("Launch-MicroGen.ps1", ps_text)

        doc_text = (
            REPO_ROOT / "docs" / "MicroGen_Portable_Windows_Multi_PC_Contract_20261226.md"
        ).read_text(encoding="utf-8")
        self.assertIn("enqueue-finish", doc_text)
        self.assertIn("antigravity_campaign_supervisor", doc_text)

        rule_text = (REPO_ROOT / ".agents" / "rules" / "maw-portable-quota-and-multipc.md").read_text(encoding="utf-8")
        self.assertIn("enqueue-finish", rule_text)
        self.assertIn("Watch-MicroGenCampaign.ps1", rule_text)

        skill_text = (REPO_ROOT / ".agents" / "skills" / "maw-hybrid-production" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("enqueue-finish", skill_text)
        self.assertIn("Watch-MicroGenCampaign.ps1", skill_text)

    def test_windows_bootstrap_creates_queue_and_campaign_dirs(self):
        with tempfile.TemporaryDirectory() as td:
            env = {"LOCALAPPDATA": td, "MICROVID_CONFIG_DIR": str(Path(td) / "Microvid")}
            qdir = windows_bootstrap.microvid_finish_queue_dir(env, create=True)
            cdir = windows_bootstrap.microvid_campaigns_dir(env, create=True)
            self.assertTrue(qdir.is_dir())
            self.assertTrue(cdir.is_dir())
            self.assertEqual(qdir.name, "finish_queue")
            self.assertEqual(cdir.name, "campaigns")


class TestQuotaAwareClaimLifecycle(unittest.TestCase):
    def test_pause_claim_hold_extends_ttl_and_release_frees_for_other_pcs(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root = _make_source_root(tmp, "Serway_22_27", ["22.1", "22.2"])
            coord_dir = tmp / "claims"
            pc1 = mpc.SubchapterClaimCoordinator(coord_dir=coord_dir, host="pc-1", lease_ttl_s=1800, settle_s=0)
            pc2 = mpc.SubchapterClaimCoordinator(coord_dir=coord_dir, host="pc-2", lease_ttl_s=1800, settle_s=0)

            pc1.claim_subchapter(root, "22.1")
            now = datetime(2026, 12, 26, 5, 0, 0, tzinfo=timezone.utc)
            resume_utc = (now + timedelta(days=5)).isoformat()
            held = pc1.pause_claim_for_quota(
                root,
                "22.1",
                quota_scope="weekly",
                resume_after_utc=resume_utc,
                last_completed_stage="planned_needs_authoring",
                workspace=tmp / "ws_22_1",
                release_for_other_pcs=False,
                now_epoch=now.timestamp(),
            )
            self.assertEqual(held["action"], "held_paused_quota")
            self.assertTrue(held["updated"])
            self.assertGreater(held["lease_ttl_s"], 5 * 86400)

            status = pc2.fleet_status(root, chapters=[22])
            self.assertEqual(status["active_count"], 1)
            self.assertEqual(status["active_claims"][0]["state"], "paused_quota")
            self.assertEqual(status["active_claims"][0]["stage"], "planned_needs_authoring")
            self.assertEqual(status["active_claims"][0]["resume_after_utc"], resume_utc)

            # Release mode frees the subchapter immediately for another PC.
            released = pc1.pause_claim_for_quota(
                root,
                "22.1",
                quota_scope="daily",
                release_for_other_pcs=True,
                now_epoch=now.timestamp(),
            )
            self.assertEqual(released["action"], "released_for_fleet")
            self.assertEqual(released["released_count"], 1)
            lease_pc2 = pc2.claim_subchapter(root, "22.1", raise_on_conflict=False)
            self.assertIsNotNone(lease_pc2)
            assert lease_pc2 is not None
            self.assertEqual(lease_pc2.payload["host"], "pc-2")

    def test_get_host_claim_lease_heartbeats_during_long_finish(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root = _make_source_root(tmp, "Serway_22_27", ["22.1"])
            coord_dir = tmp / "claims"
            coord = mpc.SubchapterClaimCoordinator(coord_dir=coord_dir, host="hp", lease_ttl_s=30, settle_s=0)
            lease = coord.claim_subchapter(root, "22.1")
            assert lease is not None
            hb_before = json.loads(lease.claim_path.read_text(encoding="utf-8"))["heartbeat_epoch"]

            host_lease = coord.get_host_claim_lease(root, "22.1", heartbeat_s=1.0)
            self.assertIsNotNone(host_lease)
            assert host_lease is not None
            with host_lease:
                self.assertTrue(
                    coord.update_claim_metadata(root, "22.1", stage="finishing:tts_qa", state="finishing")
                )
            data = json.loads(lease.claim_path.read_text(encoding="utf-8"))
            self.assertGreaterEqual(data["heartbeat_epoch"], hb_before)
            self.assertEqual(data["stage"], "finishing:tts_qa")
            self.assertEqual(data["state"], "finishing")


class TestHybridFinishWorker(unittest.TestCase):
    def test_enqueue_idempotency_and_already_published_skip(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root = _make_source_root(tmp, "Serway_22_27", ["22.1", "22.2"])
            qdir = tmp / "finish_queue"
            coord_dir = tmp / "claims"
            ws1 = _seed_authored_workspace(tmp / "ws_22_1")
            ws2 = _seed_authored_workspace(tmp / "ws_22_2")
            _mark_published(root, "22.2")

            coord = mpc.SubchapterClaimCoordinator(coord_dir=coord_dir, settle_s=0)
            coord.claim_subchapter(root, "22.1")

            r1 = hfw.enqueue_finish_job(
                source_root=root,
                subchapter="22.1",
                workspace=ws1,
                coord_dir=coord_dir,
                queue_dir=qdir,
                run_preflight=False,
            )
            self.assertEqual(r1["status"], "ENQUEUED")

            # Identical content fingerprint returns ALREADY_QUEUED.
            r2 = hfw.enqueue_finish_job(
                source_root=root,
                subchapter="22.1",
                workspace=ws1,
                coord_dir=coord_dir,
                queue_dir=qdir,
                run_preflight=False,
            )
            self.assertEqual(r2["status"], "ALREADY_QUEUED")

            # Published subchapter is skipped cleanly.
            r3 = hfw.enqueue_finish_job(
                source_root=root,
                subchapter="22.2",
                workspace=ws2,
                coord_dir=coord_dir,
                queue_dir=qdir,
                run_preflight=False,
            )
            self.assertEqual(r3["status"], "ALREADY_PUBLISHED")

            # Active claim updated to finish_queued.
            fleet = coord.fleet_status(root, chapters=[22])
            self.assertEqual(fleet["active_claims"][0]["state"], "finish_queued")

    def test_drain_completes_job_and_crash_recovery_requeues_and_fails_on_max_attempts(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root = _make_source_root(tmp, "Serway_22_27", ["22.1", "22.2"])
            qdir = tmp / "finish_queue"
            ws1 = _seed_authored_workspace(tmp / "ws_22_1")
            ws2 = _seed_authored_workspace(tmp / "ws_22_2")

            hfw.enqueue_finish_job(
                source_root=root,
                subchapter="22.1",
                workspace=ws1,
                queue_dir=qdir,
                run_preflight=False,
                complete_claim=False,
                max_attempts=2,
            )
            hfw.enqueue_finish_job(
                source_root=root,
                subchapter="22.2",
                workspace=ws2,
                queue_dir=qdir,
                run_preflight=False,
                complete_claim=False,
                max_attempts=2,
            )

            # Simulate a crashed worker leaving 22.1 in running/ with a dead PID.
            p1 = qdir / "pending" / "Serway_22_27__22_1.job.json"
            r1 = qdir / "running" / "Serway_22_27__22_1.job.json"
            job1 = json.loads(p1.read_text(encoding="utf-8"))
            job1["host"] = os.uname().nodename if hasattr(os, "uname") else __import__("socket").gethostname()
            job1["worker_pid"] = 999999
            job1["attempts"] = 1
            job1["heartbeat_epoch"] = 1.0
            r1.write_text(json.dumps(job1), encoding="utf-8")
            p1.unlink()

            # Simulate 22.2 exhausting attempts in running/.
            p2 = qdir / "pending" / "Serway_22_27__22_2.job.json"
            r2 = qdir / "running" / "Serway_22_27__22_2.job.json"
            job2 = json.loads(p2.read_text(encoding="utf-8"))
            job2["host"] = job1["host"]
            job2["worker_pid"] = 999998
            job2["attempts"] = 2
            job2["heartbeat_epoch"] = 1.0
            r2.write_text(json.dumps(job2), encoding="utf-8")
            p2.unlink()

            called: list[str] = []

            def fake_runner(job: dict) -> dict:
                called.append(job["subchapter"])
                return {"status": "STUDENT_PUBLICATION_RELEASE_VERIFIED", "subchapter": job["subchapter"]}

            out = hfw.drain_finish_queue(
                qdir,
                runner_fn=fake_runner,
                pid_alive_fn=lambda pid: False,
            )
            self.assertEqual(out["status"], "DRAIN_COMPLETE")
            self.assertEqual(called, ["22.1"])
            st = hfw.finish_queue_status(qdir, pid_alive_fn=lambda pid: False)
            self.assertEqual(st["completed_count"], 1)
            self.assertEqual(st["failed_count"], 1)
            self.assertEqual(st["pending_count"], 0)
            self.assertEqual(st["running_count"], 0)

    def test_single_instance_lock_blocks_second_worker(self):
        with tempfile.TemporaryDirectory() as td:
            qdir = Path(td) / "finish_queue"
            qdir.mkdir(parents=True)
            lock_file = qdir / "worker.lock.json"
            lock_file.write_text(
                json.dumps(
                    {
                        "host": __import__("socket").gethostname(),
                        "pid": os.getpid() + 1000,
                        "token": "other",
                    }
                ),
                encoding="utf-8",
            )
            out = hfw.drain_finish_queue(qdir, pid_alive_fn=lambda pid: True)
            self.assertEqual(out["status"], "WORKER_ALREADY_RUNNING")

    def test_inspect_subchapter_stage_classifications(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root = _make_source_root(tmp, "Serway_22_27", ["22.1"])
            ws = tmp / "ws"
            qdir = tmp / "fq"

            self.assertEqual(
                hybrid_runner.inspect_subchapter_stage(root, "22.1", workspace=ws, queue_dir=qdir)["stage"],
                "unstarted",
            )
            ws.mkdir(parents=True)
            (ws / "source_text.txt").write_text("x", encoding="utf-8")
            self.assertEqual(
                hybrid_runner.inspect_subchapter_stage(root, "22.1", workspace=ws, queue_dir=qdir)["stage"],
                "prepared_needs_outline",
            )
            (ws / "outline_reviewed.json").write_text("{}", encoding="utf-8")
            self.assertEqual(
                hybrid_runner.inspect_subchapter_stage(root, "22.1", workspace=ws, queue_dir=qdir)["stage"],
                "outlined_needs_plan",
            )
            (ws / "lesson_plan.json").write_text(json.dumps({"parts": [{"part_id": "part_01"}]}), encoding="utf-8")
            self.assertEqual(
                hybrid_runner.inspect_subchapter_stage(root, "22.1", workspace=ws, queue_dir=qdir)["stage"],
                "planned_needs_authoring",
            )
            _seed_authored_workspace(ws, include_pdf=True)
            self.assertEqual(
                hybrid_runner.inspect_subchapter_stage(root, "22.1", workspace=ws, queue_dir=qdir)["stage"],
                "preflight_ready",
            )
            hfw.enqueue_finish_job(
                source_root=root, subchapter="22.1", workspace=ws, queue_dir=qdir,
                run_preflight=False, complete_claim=False,
            )
            self.assertEqual(
                hybrid_runner.inspect_subchapter_stage(root, "22.1", workspace=ws, queue_dir=qdir)["stage"],
                "finish_queued",
            )
            _mark_published(root, "22.1")
            self.assertEqual(
                hybrid_runner.inspect_subchapter_stage(root, "22.1", workspace=ws, queue_dir=qdir)["stage"],
                "published",
            )


class TestAntigravityCampaignSupervisor(unittest.TestCase):
    def test_parse_quota_halt_info_variants(self):
        now = datetime(2026, 12, 26, 5, 0, 0, tzinfo=timezone.utc)

        q5 = sup.parse_quota_halt_info("5-hour quota exceeded. Resets in 4h 30m.", now=now)
        self.assertTrue(q5["is_quota_halt"])
        self.assertEqual(q5["quota_scope"], "5h")
        self.assertEqual(q5["reset_source"], "relative_duration")
        self.assertEqual(
            q5["resume_after_utc"],
            (now + timedelta(hours=4, minutes=30, seconds=120)).isoformat(),
        )

        qw = sup.parse_quota_halt_info("Weekly limit reached. Try again in 6d 2h.", now=now)
        self.assertTrue(qw["is_quota_halt"])
        self.assertEqual(qw["quota_scope"], "weekly")
        self.assertEqual(
            qw["resume_after_utc"],
            (now + timedelta(days=6, hours=2, seconds=120)).isoformat(),
        )

        qd = sup.parse_quota_halt_info("Daily quota exhausted until 2026-12-27T04:00:00Z", now=now)
        self.assertTrue(qd["is_quota_halt"])
        self.assertEqual(qd["quota_scope"], "daily")
        self.assertEqual(qd["reset_source"], "iso_timestamp")
        self.assertEqual(qd["resume_after_utc"], "2026-12-27T04:02:00+00:00")

        qk = sup.parse_quota_halt_info("Weekly quota exceeded", now=now)
        self.assertTrue(qk["is_quota_halt"])
        self.assertEqual(qk["reset_source"], "fallback_cooldown_weekly")

        qnone = sup.parse_quota_halt_info("Everything succeeded cleanly", now=now)
        self.assertFalse(qnone["is_quota_halt"])

    def test_probe_agy_quota_states(self):
        def mk_proc(rc: int, out: str = "", err: str = ""):
            return lambda *a, **kw: subprocess.CompletedProcess(a[0], rc, out, err)

        self.assertEqual(sup.probe_agy_quota("agy", runner=mk_proc(0, "Gemini quota: 75% remaining"))["status"], "AVAILABLE")
        self.assertEqual(sup.probe_agy_quota("agy", runner=mk_proc(0, "Weekly limit: 0% remaining"))["status"], "EXHAUSTED")
        self.assertEqual(sup.probe_agy_quota("agy", runner=mk_proc(1, "", "Authentication required"))["status"], "AUTH_REQUIRED")
        self.assertEqual(sup.probe_agy_quota("agy", runner=mk_proc(2, "", "network timeout"))["status"], "PROBE_UNAVAILABLE")

    def test_probe_agy_usage_table_and_shared_drive_coord_and_short_schtasks(self):
        def mk_proc(rc: int, out: str = "", err: str = ""):
            return lambda *a, **kw: subprocess.CompletedProcess(a[0], rc, out, err)

        now = datetime(2026, 12, 26, 10, 54, 0, tzinfo=timezone.utc)
        # Exact real `agy usage` output from zenbook (23% weekly, 97% 5h remaining) MUST be AVAILABLE!
        real_avail = (
            "Gemini Models\tWeekly Limit Remaining\t23%\t2026-12-28T13:24:10Z\n"
            "Gemini Models\tFive Hour Limit Remaining\t97%\t2026-12-26T14:55:09Z\n"
            "Claude and GPT models\tWeekly Limit Remaining\t100%\t\n"
            "Claude and GPT models\tFive Hour Limit Remaining\t100%\n"
        )
        res_avail = sup.probe_agy_quota("agy", runner=mk_proc(0, real_avail), now=now)
        self.assertEqual(res_avail["status"], "AVAILABLE")
        self.assertFalse(sup.parse_quota_halt_info(real_avail, now=now)["is_quota_halt"])

        # Claude/GPT at 0% must NOT block Gemini when Gemini still has remaining quota.
        claude_zero = (
            "Gemini Models\tWeekly Limit Remaining\t23%\t2026-12-28T13:24:10Z\n"
            "Gemini Models\tFive Hour Limit Remaining\t97%\t2026-12-26T14:55:09Z\n"
            "Claude and GPT models\tWeekly Limit Remaining\t0%\t2026-12-28T13:24:10Z\n"
        )
        self.assertEqual(sup.probe_agy_quota("agy", runner=mk_proc(0, claude_zero), now=now)["status"], "AVAILABLE")

        # Gemini 5h at 0% while weekly at 23% MUST halt with scope='5h' and the 5h reset time (+120s buffer).
        five_h_zero = (
            "Gemini Models\tWeekly Limit Remaining\t23%\t2026-12-28T13:24:10Z\n"
            "Gemini Models\tFive Hour Limit Remaining\t0%\t2026-12-26T14:55:09Z\n"
        )
        res_5h = sup.probe_agy_quota("agy", runner=mk_proc(0, five_h_zero), now=now)
        self.assertEqual(res_5h["status"], "EXHAUSTED")
        self.assertEqual(res_5h["quota_scope"], "5h")
        self.assertEqual(res_5h["resume_after_utc"], "2026-12-26T14:57:09+00:00")

        # Both 5h and weekly at 0% MUST wait for the later (weekly) reset timestamp.
        both_zero = (
            "Gemini Models\tWeekly Limit Remaining\t0%\t2026-12-28T13:24:10Z\n"
            "Gemini Models\tFive Hour Limit Remaining\t0%\t2026-12-26T14:55:09Z\n"
        )
        res_both = sup.probe_agy_quota("agy", runner=mk_proc(0, both_zero), now=now)
        self.assertEqual(res_both["status"], "EXHAUSTED")
        self.assertEqual(res_both["quota_scope"], "weekly")
        self.assertEqual(res_both["resume_after_utc"], "2026-12-28T13:26:10+00:00")

        # Shared Google Drive My Drive auto-detection for multi-PC coordination without .env overrides.
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            my_drive_book = tmp / "My Drive" / "Serway" / "Serway_22_27"
            my_drive_book.mkdir(parents=True)
            empty_env = {"LOCALAPPDATA": str(tmp / "local"), "MICROVID_CONFIG_DIR": str(tmp / "mv")}
            resolved = mpc.default_coordination_dir(empty_env, source_root=my_drive_book)
            self.assertEqual(resolved, (tmp / "My Drive" / "MicroGen_Coordination" / "subchapter_claims").resolve())

            local_book = tmp / "LocalBooks" / "Serway"
            local_book.mkdir(parents=True)
            resolved_local = mpc.default_coordination_dir(empty_env, source_root=local_book)
            self.assertEqual(resolved_local, (tmp / "mv" / "work" / "claims").resolve())

        # Watch-MicroGenCampaign.ps1 uses short wrapper scripts so schtasks /TR stays well under 261 chars.
        ps_text = (REPO_ROOT / "scripts" / "Watch-MicroGenCampaign.ps1").read_text(encoding="utf-8")
        self.assertIn("sup_$Slug.ps1", ps_text)
        self.assertIn("fw_$Slug.ps1", ps_text)
        self.assertNotIn('-CampaignFile `"$CampaignFile`""', ps_text)

    def test_watch_script_uses_windowless_wscript_vbs_shims_and_cleans_up(self):
        ps_text = (REPO_ROOT / "scripts" / "Watch-MicroGenCampaign.ps1").read_text(encoding="utf-8")
        self.assertIn("sup_$Slug.ps1", ps_text)
        self.assertIn("fw_$Slug.ps1", ps_text)
        self.assertIn("fw_$Slug.vbs", ps_text)
        self.assertIn("sup_$Slug.vbs", ps_text)
        self.assertIn("WScript.Shell", ps_text)
        self.assertIn(", 0, True", ps_text)
        self.assertIn("-Encoding Unicode", ps_text)
        self.assertIn("-NonInteractive", ps_text)
        self.assertIn("wscript.exe //B //NoLogo", ps_text)
        self.assertNotIn('-CampaignFile `"$CampaignFile`""', ps_text)
        uninstall_block = ps_text.split('"UninstallTask"', 1)[1]
        for fname in ("fw_$Slug.ps1", "sup_$Slug.ps1", "fw_$Slug.vbs", "sup_$Slug.vbs"):
            self.assertIn(fname, uninstall_block)

    def test_supervisor_drains_finish_queue_during_quota_wait_and_auto_resumes_after_reset(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root = _make_source_root(tmp, "Serway_22_27", ["22.1", "22.2"])
            coord_dir = tmp / "claims"
            qdir = tmp / "finish_queue"
            cpath = tmp / "camp.campaign.json"
            ws1 = _seed_authored_workspace(tmp / "ws_22_1")

            # Enqueue 22.1 to finish_queue before quota halt.
            hfw.enqueue_finish_job(
                source_root=root,
                subchapter="22.1",
                workspace=ws1,
                queue_dir=qdir,
                run_preflight=False,
                complete_claim=False,
            )

            sup.init_campaign(
                campaign_id="serway22",
                source_root=root,
                chapters="22",
                coord_dir=coord_dir,
                queue_dir=qdir,
                campaign_file=cpath,
                settle_s=0.0,
            )
            t0 = datetime(2026, 12, 26, 5, 0, 0, tzinfo=timezone.utc)
            sup.record_manual_quota_halt(cpath, message="Daily quota exhausted. Resets in 2h.", now=t0)

            probe_calls = 0
            spawn_calls: list[dict] = []

            def fake_probe():
                nonlocal probe_calls
                probe_calls += 1
                return {"status": "AVAILABLE"}

            def fake_spawn_agy(cp: Path, intent: dict) -> int:
                spawn_calls.append(intent)
                return 4242

            def fake_drain(qd: Path) -> dict:
                def finish_exec(job: dict) -> dict:
                    _mark_published(Path(job["source_root"]), job["subchapter"])
                    return {"status": "STUDENT_PUBLICATION_RELEASE_VERIFIED"}
                return hfw.drain_finish_queue(qd, runner_fn=finish_exec, pid_alive_fn=lambda pid: False)

            # During quota wait: finish queue MUST still drain, and agy probe/spawn MUST NOT run.
            tick1 = sup.run_supervisor_tick(
                cpath,
                now=t0 + timedelta(minutes=30),
                inline_drain_finish=True,
                probe_fn=fake_probe,
                spawn_agy_fn=fake_spawn_agy,
                drain_worker_fn=fake_drain,
                pid_alive_fn=lambda pid: False,
            )
            self.assertEqual(tick1["decision"], "HELD_QUOTA_WAIT")
            self.assertEqual(probe_calls, 0)
            self.assertEqual(len(spawn_calls), 0)
            self.assertTrue(mpc.is_subchapter_published(root / "22" / "22.1")[0])
            self.assertEqual(tick1["finish_queue"]["completed_count"], 1)

            # After quota reset: supervisor probes once and auto-dispatches 22.2!
            tick2 = sup.run_supervisor_tick(
                cpath,
                now=t0 + timedelta(hours=3),
                probe_fn=fake_probe,
                spawn_agy_fn=fake_spawn_agy,
                pid_alive_fn=lambda pid: False,
            )
            self.assertEqual(tick2["decision"], "DISPATCHED_AGY_SESSION")
            self.assertEqual(tick2["subchapter"], "22.2")
            self.assertEqual(probe_calls, 1)
            self.assertEqual(len(spawn_calls), 1)
            prompt_text = Path(spawn_calls[0]["prompt_path"]).read_text(encoding="utf-8")
            self.assertIn("enqueue-finish", prompt_text)

            # While PID 4242 is alive, next tick must NOT spawn a duplicate session.
            tick3 = sup.run_supervisor_tick(
                cpath,
                now=t0 + timedelta(hours=3, minutes=10),
                probe_fn=fake_probe,
                spawn_agy_fn=fake_spawn_agy,
                pid_alive_fn=lambda pid: pid == 4242,
            )
            self.assertEqual(tick3["decision"], "SESSION_ALREADY_RUNNING")
            self.assertEqual(len(spawn_calls), 1)

            # Simulate PID 4242 exiting with weekly quota exhaustion -> records HELD_QUOTA_WAIT & pauses claim.
            camp = json.loads(cpath.read_text(encoding="utf-8"))
            res_path = Path(camp["active_session"]["result_path"])
            res_path.write_text(
                json.dumps(
                    {
                        "intent_id": camp["active_session"]["intent_id"],
                        "subchapter": "22.2",
                        "exit_code": 1,
                        "stderr_tail": "Weekly quota exhausted. Resets in 5d 1h.",
                    }
                ),
                encoding="utf-8",
            )
            tick4 = sup.run_supervisor_tick(
                cpath,
                now=t0 + timedelta(hours=3, minutes=20),
                probe_fn=fake_probe,
                spawn_agy_fn=fake_spawn_agy,
                pid_alive_fn=lambda pid: False,
            )
            self.assertEqual(tick4["decision"], "RECORDED_QUOTA_HALT")
            self.assertEqual(tick4["quota_scope"], "weekly")
            self.assertEqual(tick4["claim_action"]["action"], "held_paused_quota")

    def test_supervisor_failure_circuit_breaker_and_completion(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root = _make_source_root(tmp, "Serway_22_27", ["22.1"])
            cpath = tmp / "camp.campaign.json"
            sup.init_campaign(
                campaign_id="cb",
                source_root=root,
                chapters="22",
                coord_dir=tmp / "claims",
                queue_dir=tmp / "fq",
                campaign_file=cpath,
                max_consecutive_failures=2,
                settle_s=0.0,
            )
            now = datetime(2026, 12, 26, 5, 0, 0, tzinfo=timezone.utc)

            for expected_decision in ("SESSION_FAILED_RETRYABLE", "HELD_FAILURE"):
                t = sup.run_supervisor_tick(
                    cpath,
                    now=now,
                    probe_fn=lambda: {"status": "AVAILABLE"},
                    spawn_agy_fn=lambda cp, intent: 5555,
                    pid_alive_fn=lambda pid: False,
                )
                self.assertEqual(t["decision"], "DISPATCHED_AGY_SESSION")
                camp = json.loads(cpath.read_text(encoding="utf-8"))
                Path(camp["active_session"]["result_path"]).write_text(
                    json.dumps({"exit_code": 1, "stderr_tail": "unexpected boom"}),
                    encoding="utf-8",
                )
                r = sup.run_supervisor_tick(
                    cpath,
                    now=now + timedelta(minutes=5),
                    probe_fn=lambda: {"status": "AVAILABLE"},
                    spawn_agy_fn=lambda cp, intent: 5555,
                    pid_alive_fn=lambda pid: False,
                )
                self.assertEqual(r["decision"], expected_decision)

            # Once published, supervisor marks campaign COMPLETED.
            _mark_published(root, "22.1")
            done = sup.run_supervisor_tick(
                cpath,
                now=now + timedelta(minutes=15),
                probe_fn=lambda: {"status": "AVAILABLE"},
                pid_alive_fn=lambda pid: False,
            )
            self.assertEqual(done["decision"], "CAMPAIGN_COMPLETED")


if __name__ == "__main__":
    unittest.main()
