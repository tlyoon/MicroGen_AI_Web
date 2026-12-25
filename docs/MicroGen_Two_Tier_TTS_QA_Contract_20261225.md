# MicroGen_AI_Web — Two-Tier TTS Fidelity QA Contract (25 December 2026)

**Policy ID:** `MICROGEN_TWO_TIER_TTS_QA_V1`  
**Tracked Spec:** `development_specs/two_tier_tts_qa_policy_v1.json`  
**Executable Modules:** `selenium_pipeline/tts_two_tier_qa.py`, `selenium_pipeline/tts_fidelity.py`, `selenium_pipeline/lecture_release_gate.py`  
**Owner Authorization Date:** 2026-12-25

## Overview

To reduce paid Gemini TTS-QA spend while preserving automated student-publication safety (`MICROGEN_AUTOMATED_STUDENT_PUBLICATION_NO_HUMAN_REVIEW_V1`), `tts_fidelity` defaults to **Two-Tier TTS QA (`qa_mode = "two_tier"`)**:

1. **Tier 1 — Local Zero-API Screening (every `.wav` segment):**
   - **Deterministic WAV DSP audit** (`audit_wav_dsp`): checks for empty/short audio, silent audio, digital clipping, unexpected internal silence gaps (`> 2.2 s`), abrupt tail truncation, and anomalous speaking rates (`< 70` or `> 260` WPM).
   - **Local Whisper ASR** (`faster-whisper` preferred, `openai-whisper` fallback, default `small.en`): transcribes the WAV locally and compares against the exact ground-truth script via MicroGen's normalized word-edit distance. Must achieve **100.0% word fidelity** to be considered Tier-1-clean.
   - **Pronunciation-risk scan** (`risk_hints_for_audio`): flags single-letter variables, dotted abbreviations, raw math symbols, and historical TTS failure patterns.

2. **Tier 2 — `gemini-3.8-flash` (`thinking_level = "low"` default):**
   - **Mandatory escalation** for every clip with:
     - `local_asr_unavailable` (graceful fail-safe when Whisper is not installed),
     - `local_asr_error` or `local_transcript_empty`,
     - `local_fidelity_below_100` (`< 100.0%` local word match),
     - `pronunciation_risk_flagged` (any `risk_hints_for_audio` finding),
     - `dsp_anomaly:*` (any local WAV DSP defect).
   - **5–10% Random Statistical Spot-Check (default `7.5%`, minimum `1` clean clip per part):**
     - Randomly samples `max(1, ceil(N_clean * spot_check_rate))` clips from Tier-1-clean candidates using a SHA-256 seed bound to the batch WAV digests (unbiased across slide position, cache-stable for identical WAVs).
   - **Fail-Safe Full-Part Escalation:**
     - If **any** random spot-check clip fails Tier 2 (`status != "pass"`), **all remaining Tier-1-only clean clips** in that part are automatically escalated to `gemini-3.8-flash` (`spot_check_failure_full_escalation`).

3. **Unchanged Guards:**
   - Paid Gemini API egress remains strictly gated by `paid_api_policy.require_paid_gemini_api("tts_qa", ...)` and `gemini-3.8-flash` standing approval.
   - Voice-consistency QA (`tts_voice_consistency.py`) continues on `gemini-3.8-flash` (`>= 95.0%`).
   - `lecture_release_gate._verify_tts_fidelity()` fail-closed verifies Tier-1-local slides (`fidelity_percent == 100.0`, `dsp_audit.passed == True`, zero unescalated triggers), the `>= 5%` (`>= 1`) spot-check floor, and zero Tier-1-only passes whenever a spot-check fails.

## Configuration Overrides

- `MICROGEN_TTS_QA_MODE`: `two_tier` (default) or `full_gemini`
- `MICROGEN_TTS_QA_SPOT_CHECK_RATE`: float in `[0.05, 1.0]` (default `0.075`)
- `MICROGEN_TTS_QA_THINKING_LEVEL`: `low` (default), `medium`, or `high`
- `MICROGEN_LOCAL_ASR_MODEL`: Whisper model name (default `small.en`)
