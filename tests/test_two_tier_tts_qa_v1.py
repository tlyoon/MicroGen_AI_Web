"""Independent offline tests for two-tier TTS fidelity QA (MICROGEN_TWO_TIER_TTS_QA_V1)."""
from __future__ import annotations

import math
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from selenium_pipeline.lecture_release_gate import ReleaseGateError, _verify_tts_fidelity
from selenium_pipeline.tts_fidelity import _build_gemini_qa_config, build_report, write_report
from selenium_pipeline.tts_two_tier_qa import (
    DEFAULT_SPOT_CHECK_RATE,
    MIN_SPOT_CHECK_RATE,
    POLICY_ID,
    QA_MODE_FULL_GEMINI,
    QA_MODE_TWO_TIER,
    TwoTierTtsQaError,
    audit_wav_dsp,
    configured_qa_mode,
    configured_spot_check_rate,
    configured_tier2_thinking_level,
    load_two_tier_policy,
    select_spot_check_slides,
)


def _write_clean_wav(path: Path, duration_s: float = 3.0, amp: int = 8000, freq_hz: float = 260.0) -> None:
    """Write a realistic clean WAV with gentle fade-in/fade-out and non-clipped amplitude."""
    rate = 24000
    nframes = int(duration_s * rate)
    fade = int(0.08 * rate)
    samples = []
    for i in range(nframes):
        env = 1.0
        if i < fade:
            env = i / float(max(1, fade))
        elif i >= nframes - fade:
            env = max(0.0, (nframes - 1 - i) / float(max(1, fade)))
        val = int(amp * env * math.sin(2.0 * math.pi * freq_hz * i / rate))
        samples.append(val)
    pcm = struct.pack(f"<{nframes}h", *samples)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm)


def _write_clipped_wav(path: Path, duration_s: float = 2.0) -> None:
    rate = 24000
    nframes = int(duration_s * rate)
    samples = [0] * nframes
    for i in range(int(0.2 * rate), int(1.6 * rate)):
        samples[i] = 32767 if (i % 20) < 10 else -32767
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(struct.pack(f"<{nframes}h", *samples))


def _write_silent_wav(path: Path, duration_s: float = 2.0) -> None:
    rate = 24000
    nframes = int(duration_s * rate)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\x00\x00" * nframes)


def _write_internal_silence_wav(path: Path) -> None:
    rate = 24000
    part_tone = [int(7000 * math.sin(2.0 * math.pi * 240.0 * i / rate)) for i in range(int(0.6 * rate))]
    gap = [0] * int(2.6 * rate)
    tail = [0] * int(0.1 * rate)
    samples = part_tone + gap + part_tone + tail
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def _write_truncated_tail_wav(path: Path, duration_s: float = 2.0) -> None:
    rate = 24000
    nframes = int(duration_s * rate)
    # Full constant energy all the way to the final sample (no fade/silence tail).
    samples = [int(9000 * math.sin(2.0 * math.pi * 280.0 * i / rate)) for i in range(nframes)]
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(struct.pack(f"<{nframes}h", *samples))


class TwoTierTtsQaTests(unittest.TestCase):
    def test_policy_manifest_validates(self):
        policy = load_two_tier_policy()
        self.assertEqual(policy["policy_id"], POLICY_ID)
        self.assertEqual(policy["default_qa_mode"], QA_MODE_TWO_TIER)
        self.assertEqual(policy["tier2_thinking_level"], "low")
        self.assertGreaterEqual(policy["spot_check_rate"], MIN_SPOT_CHECK_RATE)
        self.assertLessEqual(policy["spot_check_rate"], 0.10)
        self.assertTrue(policy["require_full_part_escalation_on_spot_check_failure"])

    def test_config_validation_rejects_invalid_values(self):
        self.assertEqual(configured_qa_mode(None), QA_MODE_TWO_TIER)
        self.assertEqual(configured_qa_mode("full_gemini"), QA_MODE_FULL_GEMINI)
        with self.assertRaises(TwoTierTtsQaError):
            configured_qa_mode("whisper_only")

        self.assertAlmostEqual(configured_spot_check_rate(None), DEFAULT_SPOT_CHECK_RATE)
        with self.assertRaises(TwoTierTtsQaError):
            configured_spot_check_rate(0.02)  # below 5% floor
        with self.assertRaises(TwoTierTtsQaError):
            configured_spot_check_rate(1.5)

        self.assertEqual(configured_tier2_thinking_level(None), "low")
        with self.assertRaises(TwoTierTtsQaError):
            configured_tier2_thinking_level("minimal")  # unsupported on 3.8 Flash

    def test_dsp_audit_catches_defects_and_passes_clean_audio(self):
        script = "The angular momentum of the rotating rigid body stays conserved."
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)

            clean = root / "clean.wav"
            _write_clean_wav(clean, duration_s=3.5)
            d_clean = audit_wav_dsp(clean, script)
            self.assertTrue(d_clean["passed"], d_clean)
            self.assertEqual(d_clean["anomalies"], [])

            clipped = root / "clipped.wav"
            _write_clipped_wav(clipped, duration_s=3.5)
            d_clip = audit_wav_dsp(clipped, script)
            self.assertFalse(d_clip["passed"])
            self.assertIn("audio_clipping", d_clip["anomalies"])

            silent = root / "silent.wav"
            _write_silent_wav(silent, duration_s=3.5)
            d_sil = audit_wav_dsp(silent, script)
            self.assertFalse(d_sil["passed"])
            self.assertIn("silent_or_near_silent_audio", d_sil["anomalies"])

            gapped = root / "gapped.wav"
            _write_internal_silence_wav(gapped)
            d_gap = audit_wav_dsp(gapped, script)
            self.assertFalse(d_gap["passed"])
            self.assertIn("unexpected_internal_silence", d_gap["anomalies"])

            trunc = root / "trunc.wav"
            _write_truncated_tail_wav(trunc, duration_s=3.5)
            d_trunc = audit_wav_dsp(trunc, script)
            self.assertFalse(d_trunc["passed"])
            self.assertIn("possible_tail_truncation", d_trunc["anomalies"])

            fast = root / "fast.wav"
            _write_clean_wav(fast, duration_s=1.0)
            d_fast = audit_wav_dsp(fast, script)
            self.assertFalse(d_fast["passed"])
            self.assertIn("anomalous_speaking_rate", d_fast["anomalies"])

    def test_spot_check_sampling_enforces_floor_and_determinism(self):
        clean_20 = list(range(1, 21))
        s1 = select_spot_check_slides(clean_20, rate=0.075, seed_material="seed-alpha")
        s2 = select_spot_check_slides(clean_20, rate=0.075, seed_material="seed-alpha")
        self.assertEqual(s1, s2)
        self.assertEqual(len(s1), 2)  # ceil(20 * 0.075) == 2

        s_single = select_spot_check_slides([7], rate=0.05, seed_material="seed-one")
        self.assertEqual(s_single, [7])

        self.assertEqual(select_spot_check_slides([], rate=0.075, seed_material="empty"), [])

    def test_build_gemini_qa_config_sets_low_thinking_for_flash_38(self):
        fake_types = SimpleNamespace(
            ThinkingConfig=lambda **kw: ("ThinkingConfig", kw),
            GenerateContentConfig=lambda **kw: ("GenerateContentConfig", kw),
        )
        cfg = _build_gemini_qa_config(fake_types, model="gemini-3.8-flash", thinking_level="low")
        self.assertEqual(cfg[0], "GenerateContentConfig")
        self.assertEqual(cfg[1]["thinking_config"], ("ThinkingConfig", {"thinking_level": "low"}))

        other = _build_gemini_qa_config(fake_types, model="gemini-3.1-pro", thinking_level="low")
        self.assertIsInstance(other, dict)
        self.assertNotIn("thinking_config", other)

    def test_two_tier_build_report_escalates_risks_dsp_wer_and_random_spot_checks(self):
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            # 20 clean clips + 2 risk-flagged + 1 local-WER mismatch + 1 DSP-clipped = 24 clips
            scripts: dict[int, str] = {}
            for i in range(1, 21):
                scripts[i] = f"Torque produces rotational acceleration around the fixed axis number {i}."
            scripts[21] = "The radial distance r equals the lever arm for mass m."  # risk_hints_for_audio
            scripts[22] = "See value c. beside point Y on the horizontal beam."      # risk_hints_for_audio
            scripts[23] = "Conservation of angular momentum governs the spinning figure skater."
            scripts[24] = "Kinetic energy increases when the rotational inertia becomes smaller."

            lines = []
            for n, text in scripts.items():
                lines.append(f"**Slide {n} [0.1 min]:\n{text}")
                wav = folder / f"slide{n}.wav"
                if n == 24:
                    _write_clipped_wav(wav, duration_s=3.5)
                else:
                    _write_clean_wav(wav, duration_s=3.5)
            (folder / "script.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

            def fake_local_asr(wav_path: Path) -> dict:
                num = int(wav_path.stem.replace("slide", ""))
                if num == 23:
                    # Drop one word so Tier-1 fidelity < 100% triggers Tier-2 escalation
                    return {
                        "available": True,
                        "backend": "faster-whisper",
                        "model": "small.en",
                        "transcript": "Conservation of angular momentum governs the figure skater.",
                        "error": None,
                    }
                return {
                    "available": True,
                    "backend": "faster-whisper",
                    "model": "small.en",
                    "transcript": scripts[num],
                    "error": None,
                }

            gemini_calls: list[tuple[str, str | None]] = []

            def fake_inspect(wav_path: Path, script: str, *, model: str = "gemini-3.8-flash", thinking_level=None):
                gemini_calls.append((wav_path.name, thinking_level))
                return {
                    "transcript": script,
                    "pronunciation_issues": [],
                    "critical_token_issues": [],
                    "audio_defects": [],
                    "notes": "Verified by Gemini Tier 2.",
                }

            with patch("selenium_pipeline.tts_fidelity.inspect_audio", side_effect=fake_inspect):
                report = build_report(
                    folder,
                    model="gemini-3.8-flash",
                    threshold=99.0,
                    qa_mode="two_tier",
                    spot_check_rate=0.075,
                    thinking_level="low",
                    local_asr_fn=fake_local_asr,
                )

            audit = report["summary"]["two_tier_audit"]
            self.assertEqual(audit["qa_mode"], "two_tier")
            self.assertEqual(audit["tier2_thinking_level"], "low")
            self.assertEqual(audit["tier1_clean_candidates"], 20)
            self.assertEqual(audit["spot_checked_clean_clips"], 2)  # ceil(20 * 0.075) == 2
            self.assertEqual(audit["tier1_local_passed"], 18)
            self.assertEqual(audit["tier2_gemini_checked"], 6)      # 4 mandatory + 2 spot-checks
            self.assertEqual(audit["estimated_api_calls_saved"], 18)
            self.assertFalse(audit["spot_check_full_escalation_triggered"])
            self.assertEqual(len(gemini_calls), 6)
            self.assertTrue(all(lvl == "low" for _, lvl in gemini_calls))

            by_slide = {row["slide"]: row for row in report["slides"]}
            self.assertIn("pronunciation_risk_flagged", by_slide[21]["escalation_reasons"])
            self.assertIn("pronunciation_risk_flagged", by_slide[22]["escalation_reasons"])
            self.assertIn("local_fidelity_below_100", by_slide[23]["escalation_reasons"])
            self.assertIn("dsp_anomaly:audio_clipping", by_slide[24]["escalation_reasons"])

            # Verify markdown output and release-gate acceptance
            json_path, md_path = write_report(folder, report)
            self.assertTrue(json_path.is_file() and md_path.is_file())
            self.assertIn("Tier-1 local passed: 18", md_path.read_text(encoding="utf-8"))

            storyboard = {
                "narration_segments": [{"spoken_text": scripts[n]} for n in range(1, 25)]
            }
            _verify_tts_fidelity(report, storyboard=storyboard, min_fidelity=99.0, part_id="part_01")

    def test_spot_check_failure_triggers_full_part_tier2_escalation(self):
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            scripts = {
                i: f"Rotational equilibrium requires net external torque equal zero case {i}."
                for i in range(1, 13)
            }
            lines = []
            for n, text in scripts.items():
                lines.append(f"**Slide {n} [0.1 min]:\n{text}")
                _write_clean_wav(folder / f"slide{n}.wav", duration_s=3.5)
            (folder / "script.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

            def fake_local_asr(wav_path: Path) -> dict:
                num = int(wav_path.stem.replace("slide", ""))
                return {
                    "available": True,
                    "backend": "faster-whisper",
                    "model": "small.en",
                    "transcript": scripts[num],
                    "error": None,
                }

            called_slides: list[int] = []

            def fake_inspect(wav_path: Path, script: str, *, model: str = "gemini-3.8-flash", thinking_level=None):
                num = int(wav_path.stem.replace("slide", ""))
                called_slides.append(num)
                if len(called_slides) == 1:
                    # First spot-checked clip fails Tier 2 with a hidden pronunciation defect
                    return {
                        "transcript": script,
                        "pronunciation_issues": [{
                            "script_text": "torque",
                            "heard_as": "torkey",
                            "severity": "major",
                            "note": "Hidden mispronunciation missed by local Whisper.",
                        }],
                        "critical_token_issues": [],
                        "audio_defects": [],
                        "notes": "Spot-check caught hidden defect.",
                    }
                return {
                    "transcript": script,
                    "pronunciation_issues": [],
                    "critical_token_issues": [],
                    "audio_defects": [],
                    "notes": "Clean on full escalation.",
                }

            with patch("selenium_pipeline.tts_fidelity.inspect_audio", side_effect=fake_inspect):
                report = build_report(
                    folder,
                    model="gemini-3.8-flash",
                    threshold=99.0,
                    qa_mode="two_tier",
                    spot_check_rate=0.075,
                    local_asr_fn=fake_local_asr,
                )

            audit = report["summary"]["two_tier_audit"]
            self.assertTrue(audit["spot_check_full_escalation_triggered"])
            self.assertEqual(len(audit["spot_check_failures"]), 1)
            self.assertEqual(audit["tier1_local_passed"], 0)
            self.assertEqual(audit["tier2_gemini_checked"], 12)
            self.assertEqual(len(called_slides), 12)
            self.assertEqual(report["summary"]["review"], 1)

    def test_unavailable_local_asr_safely_falls_back_to_tier2_gemini(self):
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            scripts = {
                1: "Rolling without slipping links linear and angular speeds directly.",
                2: "Static friction provides the necessary torque for rolling motion.",
            }
            lines = [f"**Slide {n} [0.1 min]:\n{t}" for n, t in scripts.items()]
            for n in scripts:
                _write_clean_wav(folder / f"slide{n}.wav", duration_s=3.0)
            (folder / "script.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

            unavailable_asr = lambda _p: {
                "available": False,
                "backend": None,
                "model": "small.en",
                "transcript": "",
                "error": "faster-whisper not installed",
            }

            with patch(
                "selenium_pipeline.tts_fidelity.inspect_audio",
                side_effect=lambda wav, script, **kw: {
                    "transcript": script,
                    "pronunciation_issues": [],
                    "critical_token_issues": [],
                    "audio_defects": [],
                },
            ) as mock_inspect:
                report = build_report(
                    folder,
                    model="gemini-3.8-flash",
                    threshold=99.0,
                    qa_mode="two_tier",
                    local_asr_fn=unavailable_asr,
                )

            self.assertEqual(mock_inspect.call_count, 2)
            audit = report["summary"]["two_tier_audit"]
            self.assertEqual(audit["tier1_local_passed"], 0)
            self.assertEqual(audit["tier2_gemini_checked"], 2)
            self.assertEqual(audit["escalation_reason_counts"]["local_asr_unavailable"], 2)

    def test_release_gate_rejects_forged_two_tier_reports(self):
        def make_valid_report(n_clean: int = 20, spot_indices: set[int] | None = None):
            spot_indices = spot_indices if spot_indices is not None else {3, 14}
            slides = []
            segments = []
            for i in range(1, n_clean + 1):
                txt = f"Clean physics sentence number {i} without ambiguous tokens."
                segments.append({"spoken_text": txt})
                is_spot = i in spot_indices
                slides.append({
                    "slide": i,
                    "status": "pass",
                    "fidelity_percent": 100.0,
                    "ground_truth": txt,
                    "audio_defects": [],
                    "critical_token_issues": [],
                    "pronunciation_issues": [],
                    "qa_tier": "tier2_gemini" if is_spot else "tier1_local",
                    "escalation_reasons": ["random_spot_check"] if is_spot else [],
                    "spot_checked": is_spot,
                    "dsp_audit": {"passed": True, "anomalies": []},
                })
            report = {
                "summary": {
                    "slides": n_clean,
                    "passed": n_clean,
                    "review": 0,
                    "blocking_failures": 0,
                    "minimum_fidelity_percent": 100.0,
                    "mean_fidelity_percent": 100.0,
                    "two_tier_audit": {
                        "policy_id": POLICY_ID,
                        "qa_mode": "two_tier",
                        "spot_check_rate": 0.075,
                        "tier1_clean_candidates": n_clean,
                        "tier1_local_passed": n_clean - len(spot_indices),
                        "tier2_gemini_checked": len(spot_indices),
                        "spot_checked_clean_clips": len(spot_indices),
                        "spot_check_failures": [],
                        "spot_check_full_escalation_triggered": False,
                    },
                },
                "slides": slides,
            }
            return report, {"narration_segments": segments}

        # Valid passes
        rep, sb = make_valid_report(20, {3, 14})
        _verify_tts_fidelity(rep, storyboard=sb, min_fidelity=99.0, part_id="part_01")

        # 1) Zero spot-checks rejected
        rep_zero, sb = make_valid_report(20, set())
        with self.assertRaises(ReleaseGateError):
            _verify_tts_fidelity(rep_zero, storyboard=sb, min_fidelity=99.0, part_id="part_01")

        # 2) Below 5% spot-check floor (1 out of 30 < ceil(30*0.05)=2) rejected
        rep_low, sb_30 = make_valid_report(30, {5})
        with self.assertRaises(ReleaseGateError):
            _verify_tts_fidelity(rep_low, storyboard=sb_30, min_fidelity=99.0, part_id="part_01")

        # 3) Tier-1 pass with <100% fidelity rejected
        rep_995, sb = make_valid_report(20, {3, 14})
        rep_995["slides"][0]["fidelity_percent"] = 99.5
        rep_995["summary"]["minimum_fidelity_percent"] = 99.5
        with self.assertRaises(ReleaseGateError):
            _verify_tts_fidelity(rep_995, storyboard=sb, min_fidelity=99.0, part_id="part_01")

        # 4) Tier-1 pass with failed DSP audit rejected
        rep_dsp, sb = make_valid_report(20, {3, 14})
        rep_dsp["slides"][0]["dsp_audit"] = {"passed": False, "anomalies": ["audio_clipping"]}
        with self.assertRaises(ReleaseGateError):
            _verify_tts_fidelity(rep_dsp, storyboard=sb, min_fidelity=99.0, part_id="part_01")

        # 5) Spot-check failure without full Tier-2 escalation rejected
        rep_fail, sb = make_valid_report(20, {3, 14})
        rep_fail["summary"]["two_tier_audit"]["spot_check_failures"] = [3]
        with self.assertRaises(ReleaseGateError):
            _verify_tts_fidelity(rep_fail, storyboard=sb, min_fidelity=99.0, part_id="part_01")


if __name__ == "__main__":
    unittest.main()
