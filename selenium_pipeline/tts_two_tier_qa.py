"""Two-tier TTS fidelity QA: local Whisper + WAV DSP + random Gemini 3.8 Flash spot-check.

Policy: MICROGEN_TWO_TIER_TTS_QA_V1 (development_specs/two_tier_tts_qa_policy_v1.json).

Tier 1 (zero API cost):
  1. Deterministic local WAV DSP audit (clipping, silence, tail truncation,
     speaking-rate sanity) using Python stdlib only.
  2. Local Whisper ASR transcription (faster-whisper preferred, openai-whisper
     fallback) compared against exact script text via MicroGen's normalized
     word edit distance (must score 100.0% to pass locally).
  3. Script pronunciation-risk scan (risk_hints_for_audio).

Tier 2 (paid gemini-3.8-flash with thinking_level='low' by default):
  - Mandatory escalation for EVERY clip with:
      * local ASR unavailable or error,
      * local word fidelity < 100.0%,
      * any pronunciation-risk hint,
      * any local WAV DSP anomaly.
  - Statistical assurance spot-check:
      * 5-10% (default 7.5%, minimum 1 clip) of otherwise Tier-1-clean clips
        are randomly selected (deterministic per-WAV SHA-256 seed) and audited
        by gemini-3.8-flash.
      * Fail-safe escalation: if ANY random spot-check clip fails Tier 2,
        ALL remaining Tier-1-only clean clips in the batch are escalated to
        gemini-3.8-flash automatically.
"""
from __future__ import annotations

import array
import hashlib
import json
import math
import os
import random
import threading
import wave
from pathlib import Path
from typing import Any, Callable

POLICY_ID = "MICROGEN_TWO_TIER_TTS_QA_V1"
DEFAULT_POLICY_REL = Path("development_specs/two_tier_tts_qa_policy_v1.json")

QA_MODE_TWO_TIER = "two_tier"
QA_MODE_FULL_GEMINI = "full_gemini"
VALID_QA_MODES = frozenset((QA_MODE_TWO_TIER, QA_MODE_FULL_GEMINI))

MIN_SPOT_CHECK_RATE = 0.05
MAX_POLICY_DEFAULT_SPOT_CHECK_RATE = 0.10
DEFAULT_SPOT_CHECK_RATE = 0.075

VALID_TIER2_THINKING_LEVELS = frozenset(("low", "medium", "high"))
DEFAULT_TIER2_THINKING_LEVEL = "low"
DEFAULT_LOCAL_ASR_MODEL = "small.en"

_ASR_LOCK = threading.Lock()
_ASR_CACHE: dict[tuple[str, str, str, str], Any] = {}


class TwoTierTtsQaError(ValueError):
    """Fail-closed configuration or policy violation for two-tier TTS QA."""


def configured_qa_mode(explicit: str | None = None) -> str:
    raw = (
        explicit
        if explicit is not None
        else os.environ.get("MICROGEN_TTS_QA_MODE", QA_MODE_TWO_TIER)
    )
    mode = str(raw or QA_MODE_TWO_TIER).strip().lower()
    if mode not in VALID_QA_MODES:
        raise TwoTierTtsQaError(
            f"Unsupported TTS QA mode {mode!r}; expected one of {sorted(VALID_QA_MODES)}"
        )
    return mode


def configured_spot_check_rate(explicit: float | None = None) -> float:
    raw = (
        explicit
        if explicit is not None
        else os.environ.get("MICROGEN_TTS_QA_SPOT_CHECK_RATE", str(DEFAULT_SPOT_CHECK_RATE))
    )
    try:
        rate = float(raw)
    except (TypeError, ValueError) as exc:
        raise TwoTierTtsQaError(f"Invalid TTS QA spot-check rate: {raw!r}") from exc
    if not math.isfinite(rate) or rate < MIN_SPOT_CHECK_RATE or rate > 1.0:
        raise TwoTierTtsQaError(
            f"TTS QA spot-check rate must be within [{MIN_SPOT_CHECK_RATE}, 1.0], got {rate}"
        )
    return rate


def configured_tier2_thinking_level(explicit: str | None = None) -> str:
    raw = (
        explicit
        if explicit is not None
        else os.environ.get("MICROGEN_TTS_QA_THINKING_LEVEL", DEFAULT_TIER2_THINKING_LEVEL)
    )
    level = str(raw or DEFAULT_TIER2_THINKING_LEVEL).strip().lower()
    if level not in VALID_TIER2_THINKING_LEVELS:
        raise TwoTierTtsQaError(
            f"Unsupported Gemini 3.8 Flash TTS QA thinking_level {level!r}; "
            f"supported levels are {sorted(VALID_TIER2_THINKING_LEVELS)}"
        )
    return level


def configured_local_asr_model(explicit: str | None = None) -> str:
    raw = (
        explicit
        if explicit is not None
        else os.environ.get("MICROGEN_LOCAL_ASR_MODEL", DEFAULT_LOCAL_ASR_MODEL)
    )
    name = str(raw or DEFAULT_LOCAL_ASR_MODEL).strip()
    if not name:
        raise TwoTierTtsQaError("Local ASR model name must not be empty")
    return name


def load_two_tier_policy(policy_path: Path | None = None) -> dict[str, Any]:
    path = (
        policy_path.expanduser().resolve()
        if policy_path is not None
        else (Path(__file__).resolve().parent.parent / DEFAULT_POLICY_REL)
    )
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 200_000:
        raise TwoTierTtsQaError(f"Missing or unsafe two-tier TTS QA policy: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise TwoTierTtsQaError(f"Invalid two-tier TTS QA policy JSON: {exc}") from exc
    if (
        not isinstance(data, dict)
        or data.get("schema_version") != 1
        or data.get("policy_id") != POLICY_ID
        or data.get("default_qa_mode") != QA_MODE_TWO_TIER
    ):
        raise TwoTierTtsQaError(f"Unexpected two-tier TTS QA policy schema in {path}")
    rate = data.get("spot_check_rate")
    min_rate = data.get("min_spot_check_rate")
    max_rate = data.get("max_spot_check_rate")
    if (
        type(rate) not in (int, float)
        or type(min_rate) not in (int, float)
        or type(max_rate) not in (int, float)
        or not (MIN_SPOT_CHECK_RATE <= min_rate <= rate <= max_rate <= 1.0)
    ):
        raise TwoTierTtsQaError("Invalid spot-check rate bounds in two-tier TTS QA policy")
    if data.get("tier2_thinking_level") not in VALID_TIER2_THINKING_LEVELS:
        raise TwoTierTtsQaError("Invalid tier2_thinking_level in two-tier TTS QA policy")
    if data.get("require_full_part_escalation_on_spot_check_failure") is not True:
        raise TwoTierTtsQaError(
            "Two-tier TTS QA policy must require full-part escalation on spot-check failure"
        )
    return data


def audit_wav_dsp(wav_path: Path, script: str) -> dict[str, Any]:
    """Deterministic stdlib WAV DSP audit for acoustic defects.

    Never makes network or paid API calls. Any anomaly triggers mandatory
    Tier-2 escalation to gemini-3.8-flash.
    """
    anomalies: list[str] = []
    try:
        with wave.open(str(wav_path), "rb") as wf:
            nchannels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            nframes = wf.getnframes()
            raw = wf.readframes(nframes)
    except (OSError, wave.Error, EOFError) as exc:
        return {
            "passed": False,
            "anomalies": [f"unreadable_wav:{type(exc).__name__}"],
            "metrics": {},
        }

    if framerate <= 0 or nchannels <= 0 or nframes <= 0:
        return {
            "passed": False,
            "anomalies": ["empty_or_too_short_audio"],
            "metrics": {"duration_seconds": 0.0, "sample_rate": framerate, "channels": nchannels},
        }

    duration_s = nframes / float(framerate)
    if duration_s < 0.25:
        anomalies.append("empty_or_too_short_audio")

    if sampwidth != 2:
        return {
            "passed": False,
            "anomalies": anomalies + [f"unsupported_pcm_sampwidth_{sampwidth}"],
            "metrics": {
                "duration_seconds": round(duration_s, 3),
                "sample_rate": framerate,
                "channels": nchannels,
            },
        }

    # Fast vectorized path when numpy is installed; pure-stdlib fallback otherwise.
    try:
        import numpy as np  # type: ignore

        samples_np = np.frombuffer(raw, dtype="<i2")
        if nchannels > 1:
            reshaped = samples_np.reshape((-1, nchannels))
            abs_ch = np.abs(reshaped.astype(np.int32))
            mono_abs = abs_ch.max(axis=1)
        else:
            mono_abs = np.abs(samples_np.astype(np.int32))

        total_frames = int(mono_abs.size)
        overall_rms = float(np.sqrt(np.mean(mono_abs.astype(np.float64) ** 2))) if total_frames else 0.0
        peak_abs = int(mono_abs.max()) if total_frames else 0
        clipped_mask = mono_abs >= 32766
        clipped_samples = int(clipped_mask.sum())
        max_consec_clip = 0
        if clipped_samples > 0:
            padded = np.concatenate(([False], clipped_mask, [False]))
            diff = np.diff(padded.astype(np.int8))
            starts = np.where(diff == 1)[0]
            ends = np.where(diff == -1)[0]
            if starts.size:
                max_consec_clip = int((ends - starts).max())

        win_50ms = max(1, int(framerate * 0.05))
        n_full = total_frames // win_50ms
        window_rms: list[float] = []
        if n_full > 0:
            blocks_np = mono_abs[: n_full * win_50ms].reshape((n_full, win_50ms)).astype(np.float64)
            window_rms = np.sqrt(np.mean(blocks_np ** 2, axis=1)).tolist()
        rem = mono_abs[n_full * win_50ms :]
        if rem.size > 0:
            window_rms.append(float(np.sqrt(np.mean(rem.astype(np.float64) ** 2))))

        tail_30 = mono_abs[max(0, total_frames - max(1, int(framerate * 0.03))) :]
        tail_5 = mono_abs[max(0, total_frames - max(1, int(framerate * 0.005))) :]
        tail_30_rms = float(np.sqrt(np.mean(tail_30.astype(np.float64) ** 2))) if tail_30.size else 0.0
        tail_5_rms = float(np.sqrt(np.mean(tail_5.astype(np.float64) ** 2))) if tail_5.size else 0.0
    except ImportError:
        pcm = array.array("h")
        pcm.frombytes(raw)
        if os.sys.byteorder != "little":
            pcm.byteswap()

        # Collapse to mono peak amplitude per frame if multi-channel.
        if nchannels > 1:
            mono = array.array(
                "h",
                (
                    max(pcm[i : i + nchannels], key=abs)
                    for i in range(0, len(pcm), nchannels)
                ),
            )
        else:
            mono = pcm

        total_frames = len(mono)
        sum_sq = 0
        peak_abs = 0
        clipped_samples = 0
        consec_clip = 0
        max_consec_clip = 0

        for sample in mono:
            a = -sample if sample < 0 else sample
            sum_sq += a * a
            if a > peak_abs:
                peak_abs = a
            if a >= 32766:
                clipped_samples += 1
                consec_clip += 1
                if consec_clip > max_consec_clip:
                    max_consec_clip = consec_clip
            else:
                consec_clip = 0

        overall_rms = math.sqrt(sum_sq / float(total_frames)) if total_frames else 0.0

        # 50 ms windows for active speech RMS, internal dead-silence gaps, and tail truncation.
        win_50ms = max(1, int(framerate * 0.05))
        window_rms = []
        for start in range(0, total_frames, win_50ms):
            chunk = mono[start : start + win_50ms]
            if not chunk:
                continue
            w_sq = sum(s * s for s in chunk)
            window_rms.append(math.sqrt(w_sq / float(len(chunk))))

        tail_30 = mono[max(0, total_frames - max(1, int(framerate * 0.03))) :]
        tail_5 = mono[max(0, total_frames - max(1, int(framerate * 0.005))) :]
        tail_30_rms = math.sqrt(sum(s * s for s in tail_30) / float(len(tail_30))) if tail_30 else 0.0
        tail_5_rms = math.sqrt(sum(s * s for s in tail_5) / float(len(tail_5))) if tail_5 else 0.0

    clip_ratio = clipped_samples / float(total_frames) if total_frames else 0.0

    if overall_rms < 120.0:
        anomalies.append("silent_or_near_silent_audio")
    if max_consec_clip >= 4 or clip_ratio > 0.001:
        anomalies.append("audio_clipping")

    active_indices = [i for i, val in enumerate(window_rms) if val >= 300.0]
    active_rms = 0.0
    max_internal_silence_s = 0.0
    if active_indices:
        active_vals = sorted(window_rms[i] for i in active_indices)
        active_rms = active_vals[len(active_vals) // 2]
        first_act, last_act = active_indices[0], active_indices[-1]
        cur_silent = 0
        max_silent_windows = 0
        for idx in range(first_act, last_act + 1):
            if window_rms[idx] < 150.0:
                cur_silent += 1
                if cur_silent > max_silent_windows:
                    max_silent_windows = cur_silent
            else:
                cur_silent = 0
        max_internal_silence_s = max_silent_windows * 0.05
        if max_internal_silence_s > 2.2:
            anomalies.append("unexpected_internal_silence")

    # Tail truncation: abrupt high-energy cutoff in final 30 ms and final 5 ms.
    tail_rms_ratio = (tail_30_rms / active_rms) if active_rms > 0 else 0.0
    tail_5_ratio = (tail_5_rms / active_rms) if active_rms > 0 else 0.0
    if active_rms >= 500.0 and tail_rms_ratio > 0.55 and tail_5_ratio > 0.35:
        anomalies.append("possible_tail_truncation")

    # Speaking rate sanity bounds (for non-trivial segments >= 6 words).
    words = [w for w in str(script or "").split() if any(ch.isalnum() for ch in w)]
    script_wpm: float | None = None
    if len(words) >= 6 and duration_s > 0:
        script_wpm = len(words) * 60.0 / duration_s
        if script_wpm < 70.0 or script_wpm > 260.0:
            anomalies.append("anomalous_speaking_rate")

    return {
        "passed": len(anomalies) == 0,
        "anomalies": anomalies,
        "metrics": {
            "duration_seconds": round(duration_s, 3),
            "sample_rate": framerate,
            "channels": nchannels,
            "rms": round(overall_rms, 2),
            "peak_abs": peak_abs,
            "clipped_samples": clipped_samples,
            "max_consecutive_clipped": max_consec_clip,
            "max_internal_silence_s": round(max_internal_silence_s, 3),
            "tail_rms_ratio": round(tail_rms_ratio, 3),
            "script_wpm": round(script_wpm, 2) if script_wpm is not None else None,
        },
    }


def local_asr_backend() -> str | None:
    """Return the active local ASR backend name, or None if unavailable."""
    try:
        import faster_whisper  # noqa: F401
        return "faster-whisper"
    except ImportError:
        pass
    try:
        import whisper  # noqa: F401
        return "openai-whisper"
    except ImportError:
        pass
    return None


def _get_faster_whisper_model(model_name: str):
    device = os.environ.get("MICROGEN_LOCAL_ASR_DEVICE", "auto").strip() or "auto"
    compute_type = os.environ.get("MICROGEN_LOCAL_ASR_COMPUTE_TYPE", "").strip()
    if not compute_type:
        compute_type = "int8" if device == "cpu" else "default"
    cache_key = ("faster-whisper", model_name, device, compute_type)
    with _ASR_LOCK:
        cached = _ASR_CACHE.get(cache_key)
        if cached is not None:
            return cached
        from faster_whisper import WhisperModel

        try:
            model = WhisperModel(model_name, device=device, compute_type=compute_type)
        except Exception:
            if device != "cpu":
                model = WhisperModel(model_name, device="cpu", compute_type="int8")
                cache_key = ("faster-whisper", model_name, "cpu", "int8")
            else:
                raise
        _ASR_CACHE[cache_key] = model
        return model


def _get_openai_whisper_model(model_name: str):
    cache_key = ("openai-whisper", model_name, "auto", "default")
    with _ASR_LOCK:
        cached = _ASR_CACHE.get(cache_key)
        if cached is not None:
            return cached
        import whisper

        model = whisper.load_model(model_name)
        _ASR_CACHE[cache_key] = model
        return model


def transcribe_local_asr(
    wav_path: Path,
    *,
    model_name: str | None = None,
) -> dict[str, Any]:
    """Run local Whisper transcription on one WAV file.

    Returns {'available': bool, 'backend': str|None, 'model': str,
             'transcript': str, 'error': str|None}.
    """
    resolved_model = configured_local_asr_model(model_name)
    backend = local_asr_backend()
    if backend is None:
        return {
            "available": False,
            "backend": None,
            "model": resolved_model,
            "transcript": "",
            "error": "No local Whisper backend installed (faster-whisper or whisper)",
        }

    try:
        if backend == "faster-whisper":
            model = _get_faster_whisper_model(resolved_model)
            segments, _info = model.transcribe(
                str(wav_path),
                language="en",
                beam_size=5,
                vad_filter=False,
                condition_on_previous_text=False,
            )
            transcript = " ".join(
                str(seg.text or "").strip() for seg in segments if str(seg.text or "").strip()
            ).strip()
        else:
            model = _get_openai_whisper_model(resolved_model)
            result = model.transcribe(str(wav_path), language="en", fp16=False)
            transcript = str(result.get("text", "")).strip()
    except Exception as exc:
        return {
            "available": True,
            "backend": backend,
            "model": resolved_model,
            "transcript": "",
            "error": f"{type(exc).__name__}: {exc}",
        }

    return {
        "available": True,
        "backend": backend,
        "model": resolved_model,
        "transcript": transcript,
        "error": None,
    }


def tier1_escalation_reasons(
    *,
    local_available: bool,
    local_error: str | None,
    local_transcript: str,
    local_fidelity_percent: float | None,
    risk_findings: list[dict[str, Any]],
    dsp_audit: dict[str, Any],
) -> list[str]:
    """Compute mandatory Tier-2 escalation triggers for one clip."""
    reasons: list[str] = []
    if not local_available:
        reasons.append("local_asr_unavailable")
    elif local_error:
        reasons.append("local_asr_error")
    elif not str(local_transcript or "").strip():
        reasons.append("local_transcript_empty")
    elif local_fidelity_percent is None or float(local_fidelity_percent) < 100.0:
        reasons.append("local_fidelity_below_100")

    if risk_findings:
        reasons.append("pronunciation_risk_flagged")

    if not dsp_audit.get("passed", False):
        anomalies = dsp_audit.get("anomalies") or ["unknown"]
        for anomaly in anomalies:
            reasons.append(f"dsp_anomaly:{anomaly}")

    return reasons


def select_spot_check_slides(
    clean_slide_numbers: list[int],
    *,
    rate: float = DEFAULT_SPOT_CHECK_RATE,
    seed_material: str,
) -> list[int]:
    """Select a reproducible random 5-10%+ sample of Tier-1-clean clips for Tier-2 audit.

    Guarantees at least 1 clean clip whenever clean_slide_numbers is non-empty,
    and at least ceil(len(clean_slide_numbers) * rate) clips.
    """
    validated_rate = configured_spot_check_rate(rate)
    ordered = sorted({int(n) for n in clean_slide_numbers})
    if not ordered:
        return []
    count = min(len(ordered), max(1, math.ceil(len(ordered) * validated_rate)))
    digest = hashlib.sha256(seed_material.encode("utf-8")).digest()
    seed_int = int.from_bytes(digest[:8], "big")
    rng = random.Random(seed_int)
    return sorted(rng.sample(ordered, count))


def build_spot_check_seed(
    items: list[tuple[int, str]],
    wav_digests: dict[int, str],
    *,
    salt: str = "",
) -> str:
    """Derive a content-bound seed from slide order and WAV SHA-256 digests."""
    parts = [POLICY_ID, salt]
    for number, _ in sorted(items, key=lambda pair: int(pair[0])):
        parts.append(f"{number}:{wav_digests.get(int(number), '')}")
    return "|".join(parts)


LocalAsrCallable = Callable[[Path], dict[str, Any]]
