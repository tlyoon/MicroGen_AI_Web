"""Post-TTS audio fidelity QA with two-tier local Whisper + Gemini 3.8 Flash.

Default mode ('two_tier', policy MICROGEN_TWO_TIER_TTS_QA_V1):
  - Tier 1 runs local WAV DSP checks + local Whisper ASR (when installed) +
    script pronunciation-risk detection at zero API cost.
  - Tier 2 (gemini-3.8-flash with thinking_level='low') audits every flagged,
    imperfect, or DSP-anomalous clip, PLUS a 5-10% (default 7.5%, min 1)
    random statistical spot-check of Tier-1-clean clips.
  - If any random spot-check clip fails Tier 2, all remaining Tier-1-only
    clips in that batch are automatically escalated to Tier 2.
  - If no local Whisper backend is installed, every clip safely escalates to
    Tier 2 (gemini-3.8-flash).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import difflib
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import unicodedata
import wave
from pathlib import Path
from typing import Any
from functools import lru_cache

from .runner import blocks, load_microvid_env

DEFAULT_MODEL = os.environ.get("MICROGEN_TTS_QA_MODEL", "gemini-3.8-flash")
DEFAULT_THRESHOLD = float(
    os.environ.get("MICROGEN_TTS_FIDELITY_MIN_PERCENT", "99.0")
)

QA_PROMPT = """You are a strict quality-control listener for text-to-speech audio.

Listen to the attached WAV and compare it with the GROUND TRUTH SCRIPT below.

Requirements:
1. Put the words actually spoken in "transcript". Do not silently repair,
   paraphrase, normalize, or improve the audio.
2. Ignore only punctuation, capitalization, harmless pause differences, and
   genuinely inaudible typography. Do not ignore a pronunciation difference.
3. Treat omitted words, added words, repeated words, changed numbers, changed
   scientific terms, changed signs or directions, and changed mathematical
   meaning as fidelity errors.
4. Independently verify pronunciation. A transcript that looks textually correct
   does NOT prove the audio is correct.
5. Pay special attention to scientific notation, units, variable names, single
   letters, letter names, acronyms, abbreviations, signs, exponents, and proper
   names.
6. Historical Google Cloud TTS failure modes are examples of what to
   inspect, not assumptions about the present Gemini Flash Lite TTS engine.
   Listen empirically and report what this WAV actually does. In particular,
   check whether:
   - a token such as "c." is expanded to an unintended word such as "circa";
   - a variable or label such as "Y" is pronounced as an unrelated word or
     sound instead of the intended letter/variable;
   - article "a" is read as the letter name "ay", or a genuine letter A is read
     as the article;
   - abbreviations or initials are expanded unexpectedly;
   - a mathematical sign, unit, exponent, or variable is given the wrong spoken
     value even when the rest of the sentence is correct.
   Do not flag any of these merely because the token appears in the script; flag
   them only when the audio itself is wrong, ambiguous, or defective.
7. For every item in EXTRA PRONUNCIATION RISKS, listen specifically to that
   span and report the actual spoken rendering. If it is ambiguous or wrong,
   add a critical_token_issue even if the ordinary transcript otherwise matches.
8. Do not infer missing speech from the script. Judge what is audibly present.
9. Return JSON only with this shape:
{
  "transcript": "verbatim words actually heard",
  "pronunciation_issues": [
    {"script_text": "...", "heard_as": "...", "severity": "minor|major", "note": "..."}
  ],
  "critical_token_issues": [
    {"script_text": "...", "heard_as": "...", "category": "letter|abbreviation|variable|unit|number|sign|exponent|name|other", "severity": "major", "note": "..."}
  ],
  "audio_defects": ["clipping, truncation, unexpected silence, repetition, or other defect"],
  "notes": "brief optional QA note"
}

EXTRA PRONUNCIATION RISKS:
<<<{risk_checks}>>>

GROUND TRUTH SCRIPT:
<<<{script}>>>
"""


def _integer_words(value: int) -> str:
    small = (
        "zero", "one", "two", "three", "four", "five", "six", "seven", "eight",
        "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen",
        "sixteen", "seventeen", "eighteen", "nineteen",
    )
    tens = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
    if value < 20:
        return small[value]
    if value < 100:
        return tens[value // 10] + ((" " + small[value % 10]) if value % 10 else "")
    if value < 1000:
        return small[value // 100] + " hundred" + (
            (" " + _integer_words(value % 100)) if value % 100 else ""
        )
    if value < 1_000_000:
        return _integer_words(value // 1000) + " thousand" + (
            (" " + _integer_words(value % 1000)) if value % 1000 else ""
        )
    return str(value)


def _ordinal_words(value: int) -> str:
    irregular = {
        1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth",
        6: "sixth", 7: "seventh", 8: "eighth", 9: "ninth", 10: "tenth",
        11: "eleventh", 12: "twelfth", 13: "thirteenth", 14: "fourteenth",
        15: "fifteenth", 16: "sixteenth", 17: "seventeenth", 18: "eighteenth",
        19: "nineteenth",
    }
    if value in irregular:
        return irregular[value]
    if value < 100:
        tens_value = (value // 10) * 10
        if value % 10 == 0:
            base = _integer_words(tens_value)
            return base[:-1] + "ieth" if base.endswith("y") else base + "th"
        return _integer_words(tens_value) + " " + _ordinal_words(value % 10)
    base = _integer_words(value)
    return base + "th" if base != str(value) else str(value)


def normalize_for_comparison(text: str) -> str:
    text = unicodedata.normalize("NFKC", str(text)).lower()
    text = (
        text.replace("?", "'")
        .replace("?", "'")
        .replace("?", "-")
        .replace("?", "-")
    )
    # Unicode typography is not audible. Normalize all common curved apostrophes
    # before removing them; otherwise Newton’s is tokenized as "newton s" while
    # the listener correctly hears "Newtons", triggering false paid TTS repairs.
    # Never normalize mathematical minus signs or alter scientific quantities.
    text = text.translate(str.maketrans({"\u2018": "'", "\u2019": "'", "\u02bc": "'", "\uff07": "'"}))
    # Apostrophes and quotation marks are not audible. Treat possessives as one token.
    text = text.replace("'", "")
    text = re.sub(r"(?<=\d),(?=\d)", "", text)

    digit_words = {
        "0": "zero", "1": "one", "2": "two", "3": "three", "4": "four",
        "5": "five", "6": "six", "7": "seven", "8": "eight", "9": "nine",
    }

    def decimal_repl(match: re.Match[str]) -> str:
        whole = _integer_words(int(match.group(1)))
        fraction = " ".join(digit_words[d] for d in match.group(2))
        return f"{whole} point {fraction}"

    text = re.sub(r"\b(\d+)\.(\d+)\b", decimal_repl, text)

    def number_repl(match: re.Match[str]) -> str:
        value = int(match.group(1))
        suffix = match.group(2)
        return _ordinal_words(value) if suffix else _integer_words(value)

    text = re.sub(r"\b(\d+)(st|nd|rd|th)?\b", number_repl, text)
    text = re.sub(r"[-_/]", " ", text)
    text = re.sub(r"[^\w\s]", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def _tokens(text: str) -> list[str]:
    normalized = normalize_for_comparison(text)
    return normalized.split() if normalized else []


def word_error_stats(reference: str, hypothesis: str) -> dict[str, Any]:
    ref = _tokens(reference)
    hyp = _tokens(hypothesis)
    n, m = len(ref), len(hyp)
    dp: list[list[tuple[int, int, int, int]]] = [
        [(0, 0, 0, 0) for _ in range(m + 1)] for _ in range(n + 1)
    ]
    for i in range(1, n + 1):
        dp[i][0] = (i, 0, i, 0)
    for j in range(1, m + 1):
        dp[0][j] = (j, 0, 0, j)

    for i in range(1, n + 1):
        for j in range(1, m + 1):
            if ref[i - 1] == hyp[j - 1]:
                dp[i][j] = dp[i - 1][j - 1]
                continue
            c, s, d, ins = dp[i - 1][j - 1]
            sub = (c + 1, s + 1, d, ins)
            c, s, d, ins = dp[i - 1][j]
            delete = (c + 1, s, d + 1, ins)
            c, s, d, ins = dp[i][j - 1]
            insert = (c + 1, s, d, ins + 1)
            dp[i][j] = min(
                (sub, delete, insert),
                key=lambda x: (x[0], x[1] + x[2] + x[3], x[2], x[3]),
            )

    edits, substitutions, deletions, insertions = dp[n][m]
    wer = edits / n if n else (0.0 if not hyp else 1.0)
    fidelity = max(0.0, 100.0 * (1.0 - wer))
    return {
        "reference_words": n,
        "heard_words": m,
        "substitutions": substitutions,
        "deletions": deletions,
        "insertions": insertions,
        "word_errors": edits,
        "word_error_rate": round(wer, 6),
        "fidelity_percent": round(fidelity, 3),
    }


def diff_spans(reference: str, hypothesis: str, limit: int = 12) -> list[dict[str, str]]:
    ref = _tokens(reference)
    hyp = _tokens(hypothesis)
    matcher = difflib.SequenceMatcher(a=ref, b=hyp, autojunk=False)
    findings: list[dict[str, str]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        findings.append(
            {
                "type": tag,
                "expected": " ".join(ref[i1:i2]),
                "heard": " ".join(hyp[j1:j2]),
            }
        )
        if len(findings) >= limit:
            break
    return findings


def wav_duration_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as wav_file:
        rate = wav_file.getframerate()
        return wav_file.getnframes() / rate if rate else 0.0


def _response_text(response: object) -> str:
    value = getattr(response, "text", None)
    if value:
        return str(value).strip()
    pieces: list[str] = []
    for candidate in getattr(response, "candidates", None) or []:
        content = getattr(candidate, "content", None)
        for part in getattr(content, "parts", None) or []:
            value = getattr(part, "text", None)
            if value:
                pieces.append(str(value))
    if pieces:
        return "\n".join(pieces).strip()
    raise RuntimeError("Gemini TTS QA returned no text")


def _parse_json_payload(text: str) -> dict[str, Any]:
    stripped = text.strip()
    fence = chr(96) * 3
    if stripped.startswith(fence):
        stripped = re.sub(
            r"^" + re.escape(fence) + r"(?:json)?\s*",
            "",
            stripped,
            flags=re.IGNORECASE,
        )
        stripped = re.sub(r"\s*" + re.escape(fence) + r"$", "", stripped)
    try:
        value = json.loads(stripped)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", stripped, flags=re.DOTALL)
        if not match:
            raise RuntimeError(f"TTS QA did not return JSON: {text[:300]}")
        value = json.loads(match.group(0))
    if not isinstance(value, dict):
        raise RuntimeError("TTS QA JSON must be an object")
    return value


def _risk_checks_text(script: str) -> str:
    from .vendor_template_v2.script_tts_risk import risk_hints_for_audio

    findings = risk_hints_for_audio(script)
    if not findings:
        return "No pre-identified ambiguous tokens. Still perform the full pronunciation checks."
    return "\n".join(
        f"- {item['kind']}: {item['text']!r} — {item['message']}"
        for item in findings
    )


def _build_gemini_qa_config(types_module: Any, *, model: str, thinking_level: str) -> Any:
    """Build GenerateContentConfig with low thinking on Gemini 3.8 Flash."""
    base_cfg: dict[str, Any] = {
        "temperature": 0,
        "response_mime_type": "application/json",
    }
    if "3.8-flash" not in str(model or "").lower():
        return base_cfg
    gen_cfg_cls = getattr(types_module, "GenerateContentConfig", None)
    thinking_cfg_cls = getattr(types_module, "ThinkingConfig", None)
    if gen_cfg_cls is None or thinking_cfg_cls is None:
        return base_cfg
    try:
        return gen_cfg_cls(
            temperature=0,
            response_mime_type="application/json",
            thinking_config=thinking_cfg_cls(thinking_level=thinking_level),
        )
    except (TypeError, ValueError):
        return base_cfg


def _inspect_audio_direct(
    wav_path: Path,
    script: str,
    *,
    model: str = DEFAULT_MODEL,
    thinking_level: str | None = None,
) -> dict[str, Any]:
    from .paid_api_policy import require_paid_gemini_api, tts_qa_explicitly_approved
    require_paid_gemini_api("tts_qa", qa_approved=tts_qa_explicitly_approved(), model=model)
    from .tts_two_tier_qa import configured_tier2_thinking_level
    resolved_thinking = configured_tier2_thinking_level(thinking_level)
    from google import genai
    from google.genai import types
    from gemini_keys import call_with_client_failover

    audio = wav_path.read_bytes()
    prompt = QA_PROMPT.replace("{script}", script).replace("{risk_checks}", _risk_checks_text(script))
    timeout_ms = max(
        120_000,
        int(os.environ.get("MICROGEN_TTS_QA_REQUEST_TIMEOUT_MS", "360000")),
    )

    def qa_client(api_key: str):
        return genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=timeout_ms,
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )

    def request(client):
        return client.models.generate_content(
            model=model,
            contents=[
                prompt,
                types.Part.from_bytes(data=audio, mime_type="audio/wav"),
            ],
            config=_build_gemini_qa_config(types, model=model, thinking_level=resolved_thinking),
        )

    response = call_with_client_failover(
        qa_client,
        request,
        label=f"TTS fidelity {wav_path.name}",
        max_retries=2, purpose="tts_qa", model=model,
    )
    return _parse_json_payload(_response_text(response))


def _qa_hard_timeout_seconds(wav_path: Path) -> int:
    explicit = os.environ.get("MICROGEN_TTS_QA_HARD_TIMEOUT_SECONDS", "").strip()
    if explicit:
        return max(30, int(float(explicit)))
    duration = wav_duration_seconds(wav_path)
    base = float(os.environ.get("MICROGEN_TTS_QA_TIMEOUT_BASE_SECONDS", "120"))
    per_audio_second = float(os.environ.get("MICROGEN_TTS_QA_TIMEOUT_PER_AUDIO_SECOND", "2"))
    maximum = float(os.environ.get("MICROGEN_TTS_QA_TIMEOUT_MAX_SECONDS", "420"))
    return max(30, int(min(maximum, base + duration * per_audio_second)))


def _terminate_process_tree(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        try:
            process.kill()
        except ProcessLookupError:
            pass


@lru_cache(maxsize=1)
def _verified_fidelity_worker_python() -> str:
    """Offline SDK preflight; reuse installed compatible interpreter without paid retries."""
    try:
        from google.genai import types
        if hasattr(types, "HttpRetryOptions"):
            return sys.executable
    except ImportError:
        pass
    local = os.environ.get("LOCALAPPDATA", "")
    candidate = Path(local) / "MicroGenGeminiSDK" / "venv" / "Scripts" / "python.exe"
    if os.name != "nt" or not local or not candidate.is_file() or candidate.is_symlink():
        raise RuntimeError("TTS_QA_WORKER_SDK_INCOMPATIBLE_NO_SEND")
    probe = (
        "from google.genai import types;"
        "import selenium_pipeline.tts_fidelity_worker;"
        "assert hasattr(types, 'HttpRetryOptions')"
    )
    tested = subprocess.run([str(candidate), "-c", probe], capture_output=True,
                            text=True, timeout=20,
                            cwd=str(Path(__file__).resolve().parents[1]))
    if tested.returncode:
        raise RuntimeError("TTS_QA_WORKER_SDK_OFFLINE_PREFLIGHT_FAILED_NO_SEND")
    return str(candidate)


def inspect_audio(
    wav_path: Path,
    script: str,
    *,
    model: str = DEFAULT_MODEL,
    thinking_level: str | None = None,
) -> dict[str, Any]:
    from .paid_api_policy import require_paid_gemini_api, tts_qa_explicitly_approved
    require_paid_gemini_api("tts_qa", qa_approved=tts_qa_explicitly_approved(), model=model)
    from .tts_two_tier_qa import configured_tier2_thinking_level
    resolved_thinking = configured_tier2_thinking_level(thinking_level)
    attempts = max(1, int(os.environ.get("MICROGEN_TTS_QA_HARD_ATTEMPTS", "2")))
    timeout_seconds = _qa_hard_timeout_seconds(wav_path)
    last_error: Exception | None = None

    for attempt in range(1, attempts + 1):
        with tempfile.TemporaryDirectory(prefix="microgen_tts_qa_") as td:
            output_path = Path(td) / "result.json"
            request_path = Path(td) / "request.json"
            request_path.write_text(
                json.dumps(
                    {
                        "wav_path": str(wav_path),
                        "script": script,
                        "model": model,
                        "thinking_level": resolved_thinking,
                        "output_path": str(output_path),
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            command = [
                _verified_fidelity_worker_python(),
                "-m",
                "selenium_pipeline.tts_fidelity_worker",
                "--request",
                str(request_path),
            ]
            creationflags = (
                subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
            )
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                cwd=str(Path(__file__).resolve().parents[1]),
                env=os.environ.copy(),
                start_new_session=(os.name != "nt"),
                creationflags=creationflags,
            )
            try:
                output, _ = process.communicate(timeout=timeout_seconds)
            except subprocess.TimeoutExpired:
                _terminate_process_tree(process)
                try:
                    output, _ = process.communicate(timeout=5)
                except Exception:
                    output = ""
                last_error = TimeoutError(
                    f"TTS QA {wav_path.name} exceeded hard timeout of "
                    f"{timeout_seconds}s on attempt {attempt}/{attempts}"
                )
                print(
                    f"[tts-qa] {last_error}; retrying"
                    if attempt < attempts
                    else f"[tts-qa] {last_error}",
                    flush=True,
                )
                continue

            if process.returncode != 0:
                message = (output or "").strip()
                last_error = RuntimeError(
                    f"TTS QA worker failed for {wav_path.name} on attempt "
                    f"{attempt}/{attempts}: {message[-1200:]}"
                )
                print(f"[tts-qa] {last_error}; retrying" if attempt < attempts else f"[tts-qa] {last_error}", flush=True)
                continue

            if not output_path.is_file():
                last_error = RuntimeError(
                    f"TTS QA worker produced no result for {wav_path.name}"
                )
                continue

            try:
                payload = json.loads(output_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                last_error = RuntimeError(
                    f"TTS QA worker returned invalid JSON for {wav_path.name}: {exc}"
                )
                continue

            if isinstance(payload, dict):
                return payload
            last_error = RuntimeError(
                f"TTS QA worker returned a non-object result for {wav_path.name}"
            )

    if last_error is not None:
        raise last_error
    raise RuntimeError(f"TTS QA failed for {wav_path.name} without a result")


def _reviewed_numerical_equivalences(
    script: str, transcript: str, issues: list,
) -> tuple[str, str, list, list]:
    """Adjudicate ONLY exact reviewed, mathematically identical spoken numbers.

    Preserve the original reviewer record separately; other changes to digits,
    signs, values, or terminology remain fully blocking. The two pairs arose
    from actual source-bound Chapter 12 Gemini audio QA on 24-Nov-2026.
    """
    allowed = {
        ("twelve hundred", "one thousand two hundred"): "one thousand two hundred",
        ("zero point eight zero", "zero point eight"): "zero point eight",
    }
    remaining, reviewed = [], []
    comparable_script, comparable_heard = script, transcript
    for issue in issues:
        pair = (str(issue.get("script_text", "")).casefold().strip(),
                str(issue.get("heard_as", "")).casefold().strip()) if isinstance(issue, dict) else ("", "")
        replacement = allowed.get(pair)
        expected = re.search(r"(?<!\\w)" + re.escape(pair[0]) + r"(?!\\w)",
                             comparable_script, re.I) if replacement else None
        spoken = re.search(r"(?<!\\w)" + re.escape(pair[1]) + r"(?!\\w)",
                           comparable_heard, re.I) if replacement else None
        if (replacement and isinstance(issue, dict)
                and issue.get("category") == "number"
                and expected and spoken):
            comparable_script = comparable_script[:expected.start()] + replacement + comparable_script[expected.end():]
            comparable_heard = comparable_heard[:spoken.start()] + replacement + comparable_heard[spoken.end():]
            reviewed.append({**issue, "adjudication": "exact_equal_numeric_value_nonblocking"})
        else:
            remaining.append(issue)
    return comparable_script, comparable_heard, remaining, reviewed


def evaluate_slide(
    number: int,
    script: str,
    wav_path: Path,
    *,
    model: str = DEFAULT_MODEL,
    threshold: float = DEFAULT_THRESHOLD,
    thinking_level: str | None = None,
) -> dict[str, Any]:
    if thinking_level is not None:
        payload = inspect_audio(wav_path, script, model=model, thinking_level=thinking_level)
    else:
        payload = inspect_audio(wav_path, script, model=model)
    transcript = str(payload.get("transcript", "")).strip()
    if not transcript:
        raise RuntimeError(f"slide{number}: TTS QA returned an empty transcript")

    comparable_script, comparable_heard, critical, equivalences = (
        _reviewed_numerical_equivalences(
            script, transcript, payload.get("critical_token_issues") or []))
    stats = word_error_stats(comparable_script, comparable_heard)
    pronunciation = payload.get("pronunciation_issues") or []
    defects = payload.get("audio_defects") or []
    major_pronunciation = any(
        isinstance(item, dict)
        and str(item.get("severity", "")).lower() == "major"
        for item in pronunciation
    )
    status = "pass"
    if stats["fidelity_percent"] < threshold or major_pronunciation or critical or defects:
        status = "review"

    duration = wav_duration_seconds(wav_path)
    return {
        "slide": number,
        "audio_file": wav_path.name,
        "duration_seconds": round(duration, 3),
        "heard_words_per_minute": (
            round(max(1, stats["heard_words"]) * 60.0 / duration, 2)
            if duration
            else None
        ),
        "ground_truth": script,
        "transcript": transcript,
        **stats,
        "status": status,
        "differences": diff_spans(comparable_script, comparable_heard),
        "pronunciation_issues": pronunciation,
        "critical_token_issues": critical,
        "reviewer_numeric_equivalences": equivalences,
        "audio_defects": defects,
        "notes": payload.get("notes", ""),
    }


def _rescore_result(result: dict[str, Any], threshold: float) -> dict[str, Any]:
    result = dict(result)
    script = str(result.get("ground_truth", ""))
    transcript = str(result.get("transcript", ""))
    reviewer_issues = list(result.get("critical_token_issues") or [])
    reviewer_issues.extend(
        {k: v for k, v in item.items() if k != "adjudication"}
        for item in result.get("reviewer_numeric_equivalences", [])
        if isinstance(item, dict))
    comparable_script, comparable_heard, critical, equivalences = (
        _reviewed_numerical_equivalences(script, transcript, reviewer_issues))
    stats = word_error_stats(comparable_script, comparable_heard)
    pronunciation = result.get("pronunciation_issues") or []
    defects = result.get("audio_defects") or []
    major_pronunciation = any(
        isinstance(item, dict)
        and str(item.get("severity", "")).lower() == "major"
        for item in pronunciation
    )
    result.update(stats)
    result["differences"] = diff_spans(comparable_script, comparable_heard)
    result["critical_token_issues"] = critical
    result["reviewer_numeric_equivalences"] = equivalences
    result["status"] = (
        "review"
        if stats["fidelity_percent"] < threshold or major_pronunciation or critical or defects
        else "pass"
    )
    return result


def _wav_sha256(wav_path: Path) -> str:
    digest = hashlib.sha256()
    with wav_path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _cache_key(
    wav_path: Path,
    script: str,
    model: str,
    threshold: float,
    *,
    thinking_level: str | None = None,
) -> str:
    digest = hashlib.sha256()
    digest.update(b"microgen-tts-qa-v1\0")
    digest.update(model.encode("utf-8"))
    if thinking_level:
        digest.update(f"\0thinking={thinking_level}".encode("utf-8"))
    digest.update(f"{threshold:.6f}".encode("ascii"))
    digest.update(QA_PROMPT.encode("utf-8"))
    digest.update(script.encode("utf-8"))
    with wav_path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _evaluate_cached(
    folder: Path,
    number: int,
    script: str,
    *,
    model: str,
    threshold: float,
    thinking_level: str | None = None,
) -> dict[str, Any]:
    wav_path = folder / f"slide{number}.wav"
    if not wav_path.is_file():
        raise FileNotFoundError(wav_path)
    cache_dir = folder / ".tts_qa_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / f"slide{number}.json"
    key = _cache_key(wav_path, script, model, threshold, thinking_level=thinking_level)
    legacy_key = _cache_key(wav_path, script, model, threshold)
    if cache_path.is_file():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cached = {}
        if cached.get("_cache_key") in (key, legacy_key) and isinstance(cached.get("result"), dict):
            result = _rescore_result(cached["result"], threshold)
            print(f"[tts-qa] reusing cached slide{number} result", flush=True)
            return result

    print(f"[tts-qa] checking slide{number}.wav against script", flush=True)
    result = evaluate_slide(
        number,
        script,
        wav_path,
        model=model,
        threshold=threshold,
        thinking_level=thinking_level,
    )
    temporary = cache_path.with_suffix(".json.partial")
    temporary.write_text(
        json.dumps({"_cache_key": key, "result": result}, ensure_ascii=False),
        encoding="utf-8",
    )
    temporary.replace(cache_path)
    return result


def _tier1_cache_key(wav_sha: str, script: str, asr_model: str) -> str:
    digest = hashlib.sha256()
    digest.update(b"microgen-tts-tier1-v1\0")
    digest.update(asr_model.encode("utf-8"))
    digest.update(b"\0")
    digest.update(wav_sha.encode("ascii"))
    digest.update(b"\0")
    digest.update(script.encode("utf-8"))
    return digest.hexdigest()


def _run_tier1_local_check(
    folder: Path,
    number: int,
    script: str,
    *,
    wav_sha: str,
    local_asr_model: str,
    local_asr_fn=None,
) -> dict[str, Any]:
    from .tts_two_tier_qa import audit_wav_dsp, tier1_escalation_reasons, transcribe_local_asr
    from .vendor_template_v2.script_tts_risk import risk_hints_for_audio

    wav_path = folder / f"slide{number}.wav"
    dsp_audit = audit_wav_dsp(wav_path, script)
    risk_findings = risk_hints_for_audio(script)

    asr_result: dict[str, Any] | None = None
    cache_dir = folder / ".tts_qa_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / f"slide{number}.tier1.json"
    t1_key = _tier1_cache_key(wav_sha, script, local_asr_model)
    if local_asr_fn is None and cache_path.is_file():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cached = {}
        if cached.get("_cache_key") == t1_key and isinstance(cached.get("asr"), dict):
            asr_result = cached["asr"]

    if asr_result is None:
        if local_asr_fn is not None:
            asr_result = local_asr_fn(wav_path)
        else:
            asr_result = transcribe_local_asr(wav_path, model_name=local_asr_model)
            if asr_result.get("available") and not asr_result.get("error"):
                tmp = cache_path.with_suffix(".json.partial")
                tmp.write_text(
                    json.dumps({"_cache_key": t1_key, "asr": asr_result}, ensure_ascii=False),
                    encoding="utf-8",
                )
                tmp.replace(cache_path)

    local_transcript = str(asr_result.get("transcript") or "").strip()
    local_stats = word_error_stats(script, local_transcript) if local_transcript else None
    reasons = tier1_escalation_reasons(
        local_available=bool(asr_result.get("available")),
        local_error=asr_result.get("error"),
        local_transcript=local_transcript,
        local_fidelity_percent=(
            float(local_stats["fidelity_percent"]) if local_stats is not None else None
        ),
        risk_findings=risk_findings,
        dsp_audit=dsp_audit,
    )
    return {
        "slide": number,
        "wav_path": wav_path,
        "script": script,
        "dsp_audit": dsp_audit,
        "risk_findings": risk_findings,
        "asr": asr_result,
        "local_transcript": local_transcript,
        "local_stats": local_stats,
        "escalation_reasons": reasons,
    }


def _build_tier1_pass_slide(entry: dict[str, Any]) -> dict[str, Any]:
    wav_path: Path = entry["wav_path"]
    script: str = entry["script"]
    transcript: str = entry["local_transcript"]
    stats: dict[str, Any] = entry["local_stats"]
    dsp_audit: dict[str, Any] = entry["dsp_audit"]
    asr: dict[str, Any] = entry["asr"]
    duration = wav_duration_seconds(wav_path)
    backend = str(asr.get("backend") or "local-asr")
    asr_model = str(asr.get("model") or "whisper")
    return {
        "slide": int(entry["slide"]),
        "audio_file": wav_path.name,
        "duration_seconds": round(duration, 3),
        "heard_words_per_minute": (
            round(max(1, stats["heard_words"]) * 60.0 / duration, 2)
            if duration
            else None
        ),
        "ground_truth": script,
        "transcript": transcript,
        **stats,
        "status": "pass",
        "differences": diff_spans(script, transcript),
        "pronunciation_issues": [],
        "critical_token_issues": [],
        "reviewer_numeric_equivalences": [],
        "audio_defects": [],
        "notes": f"Tier-1 local QA passed ({backend}:{asr_model} 100.0% + WAV DSP clean).",
        "qa_tier": "tier1_local",
        "qa_verifier": f"{backend}:{asr_model}+dsp",
        "escalation_reasons": [],
        "spot_checked": False,
        "dsp_audit": dsp_audit,
    }


def _ground_truth_items(folder: Path) -> list[tuple[int, str]]:
    script_items = blocks((folder / "script.txt").read_text(encoding="utf-8"))
    manifest_path = folder / "tts_input_manifest.json"
    if not manifest_path.is_file():
        return script_items
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest_items = [
            (int(item["slide"]), str(item["tts_text"]).strip())
            for item in manifest.get("slides", [])
        ]
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return script_items
    if [n for n, _ in manifest_items] != [n for n, _ in script_items]:
        return script_items
    if any(not text for _, text in manifest_items):
        return script_items
    # TTS input manifests are historical records of the words SENT to the
    # synthesizer, not an authority to override a corrected current script.
    # Compare recorded source_text with the source-bound current script before
    # reusing transformed tts_text. A stale record must not conceal a corrected
    # wrapped-title word from an independent acoustic reviewer.
    try:
        manifest_source = [
            str(item.get("source_text", "")).strip()
            for item in manifest.get("slides", [])
        ]
    except (TypeError, AttributeError):
        return script_items
    if any(not source or source != text for source, (_, text)
           in zip(manifest_source, script_items)):
        print("[tts-qa] stale TTS input manifest: current script differs; "
              "review against current script, preserving original manifest",
              flush=True)
        return script_items
    return manifest_items


def build_report(
    folder: Path,
    *,
    model: str = DEFAULT_MODEL,
    threshold: float = DEFAULT_THRESHOLD,
    workers: int | None = None,
    qa_mode: str | None = None,
    spot_check_rate: float | None = None,
    thinking_level: str | None = None,
    local_asr_model: str | None = None,
    local_asr_fn=None,
    spot_check_salt: str = "",
) -> dict[str, Any]:
    from .tts_two_tier_qa import (
        POLICY_ID as TWO_TIER_POLICY_ID,
        QA_MODE_FULL_GEMINI,
        build_spot_check_seed,
        configured_local_asr_model,
        configured_qa_mode,
        configured_spot_check_rate,
        configured_tier2_thinking_level,
        select_spot_check_slides,
    )

    items = _ground_truth_items(folder)
    if workers is None:
        workers = max(1, int(os.environ.get("MICROGEN_TTS_QA_WORKERS", "1")))
    workers = max(1, min(int(workers), len(items) or 1))

    resolved_mode = configured_qa_mode(qa_mode)
    resolved_thinking = configured_tier2_thinking_level(thinking_level)
    resolved_rate = configured_spot_check_rate(spot_check_rate)
    resolved_asr_model = configured_local_asr_model(local_asr_model)

    def _run_tier2_batch(
        slide_entries: list[tuple[int, str, list[str], bool, dict[str, Any] | None]],
    ) -> dict[int, dict[str, Any]]:
        out: dict[int, dict[str, Any]] = {}
        if not slide_entries:
            return out
        batch_workers = max(1, min(workers, len(slide_entries)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=batch_workers) as pool:
            futures = {
                pool.submit(
                    _evaluate_cached,
                    folder,
                    number,
                    script,
                    model=model,
                    threshold=threshold,
                    thinking_level=resolved_thinking,
                ): (number, reasons, is_spot, dsp_audit)
                for number, script, reasons, is_spot, dsp_audit in slide_entries
            }
            for future in concurrent.futures.as_completed(futures):
                number, reasons, is_spot, dsp_audit = futures[future]
                result = dict(future.result())
                result["qa_tier"] = "tier2_gemini"
                result["qa_verifier"] = model
                result["tier2_thinking_level"] = resolved_thinking
                result["escalation_reasons"] = list(reasons)
                result["spot_checked"] = bool(is_spot)
                if dsp_audit is not None:
                    result["dsp_audit"] = dsp_audit
                out[int(number)] = result
                print(
                    f"[tts-qa] slide{result['slide']} [tier2:{','.join(reasons)}]: "
                    f"{result['fidelity_percent']:.3f}% "
                    f"({result['word_errors']} word errors) -> {result['status']}",
                    flush=True,
                )
        return out

    if resolved_mode == QA_MODE_FULL_GEMINI:
        tier2_map = _run_tier2_batch(
            [(number, script, ["full_gemini_mode"], False, None) for number, script in items]
        )
        results = [tier2_map[int(n)] for n, _ in items]
        results.sort(key=lambda item: int(item["slide"]))
        fidelities = [float(item["fidelity_percent"]) for item in results]
        review = [item for item in results if item["status"] != "pass"]
        return {
            "version": 1,
            "method": (
                "Gemini native audio inspection + local normalized word edit "
                "distance; full_gemini mode"
            ),
            "model": model,
            "threshold_percent": threshold,
            "summary": {
                "slides": len(results),
                "passed": len(results) - len(review),
                "review": len(review),
                "mean_fidelity_percent": (
                    round(sum(fidelities) / len(fidelities), 3) if fidelities else 0.0
                ),
                "minimum_fidelity_percent": (
                    round(min(fidelities), 3) if fidelities else 0.0
                ),
                "blocking_failures": len(review),
                "two_tier_audit": {
                    "policy_id": TWO_TIER_POLICY_ID,
                    "qa_mode": QA_MODE_FULL_GEMINI,
                    "tier2_model": model,
                    "tier2_thinking_level": resolved_thinking,
                    "local_asr_model": None,
                    "spot_check_rate": resolved_rate,
                    "total_slides": len(results),
                    "tier1_clean_candidates": 0,
                    "tier1_local_passed": 0,
                    "tier2_gemini_checked": len(results),
                    "spot_checked_clean_clips": 0,
                    "spot_checked_slides": [],
                    "spot_check_failures": [],
                    "spot_check_full_escalation_triggered": False,
                    "escalation_reason_counts": {"full_gemini_mode": len(results)},
                    "estimated_api_calls_saved": 0,
                },
            },
            "slides": results,
        }

    # Two-tier mode: Pass 1 (local WAV DSP + local Whisper + pronunciation risk scan)
    wav_digests: dict[int, str] = {}
    for number, _ in items:
        wav_path = folder / f"slide{number}.wav"
        if not wav_path.is_file():
            raise FileNotFoundError(wav_path)
        wav_digests[int(number)] = _wav_sha256(wav_path)

    tier1_entries: dict[int, dict[str, Any]] = {}
    for number, script in items:
        tier1_entries[int(number)] = _run_tier1_local_check(
            folder,
            int(number),
            script,
            wav_sha=wav_digests[int(number)],
            local_asr_model=resolved_asr_model,
            local_asr_fn=local_asr_fn,
        )

    clean_candidates = sorted(
        n for n, entry in tier1_entries.items() if not entry["escalation_reasons"]
    )
    seed = build_spot_check_seed(items, wav_digests, salt=spot_check_salt)
    spot_checked_slides = select_spot_check_slides(
        clean_candidates,
        rate=resolved_rate,
        seed_material=seed,
    )
    spot_checked_set = set(spot_checked_slides)

    # Pass 2: Tier 2 Gemini 3.8 Flash for mandatory escalations + random spot-checks
    tier2_queue: list[tuple[int, str, list[str], bool, dict[str, Any] | None]] = []
    for number, script in items:
        n = int(number)
        entry = tier1_entries[n]
        reasons = list(entry["escalation_reasons"])
        is_spot = n in spot_checked_set
        if is_spot:
            reasons.append("random_spot_check")
        if reasons:
            tier2_queue.append((n, script, reasons, is_spot, entry["dsp_audit"]))

    final_by_slide: dict[int, dict[str, Any]] = _run_tier2_batch(tier2_queue)

    # Pass 3: Statistical assurance fail-safe — if ANY random spot-check clip fails Tier 2,
    # escalate ALL remaining Tier-1-only clean clips in this batch to Tier 2.
    spot_check_failures = sorted(
        n for n in spot_checked_slides
        if n in final_by_slide and final_by_slide[n]["status"] != "pass"
    )
    remaining_clean = [n for n in clean_candidates if n not in final_by_slide]
    full_escalation_triggered = False
    if spot_check_failures and remaining_clean:
        full_escalation_triggered = True
        print(
            f"[tts-qa] spot-check failure on slides {spot_check_failures}; "
            f"escalating all {len(remaining_clean)} remaining Tier-1-clean slides to Tier 2",
            flush=True,
        )
        escalated_queue = [
            (
                n,
                tier1_entries[n]["script"],
                ["spot_check_failure_full_escalation"],
                False,
                tier1_entries[n]["dsp_audit"],
            )
            for n in remaining_clean
        ]
        final_by_slide.update(_run_tier2_batch(escalated_queue))
    else:
        for n in remaining_clean:
            res = _build_tier1_pass_slide(tier1_entries[n])
            final_by_slide[n] = res
            print(
                f"[tts-qa] slide{res['slide']} [tier1_local]: "
                f"{res['fidelity_percent']:.3f}% (0 word errors) -> pass",
                flush=True,
            )

    results = [final_by_slide[int(n)] for n, _ in items]
    results.sort(key=lambda item: int(item["slide"]))
    fidelities = [float(item["fidelity_percent"]) for item in results]
    review = [item for item in results if item["status"] != "pass"]

    reason_counts: dict[str, int] = {}
    for item in results:
        for reason in item.get("escalation_reasons") or []:
            reason_counts[reason] = reason_counts.get(reason, 0) + 1

    tier1_local_passed = sum(1 for item in results if item.get("qa_tier") == "tier1_local")
    tier2_gemini_checked = sum(1 for item in results if item.get("qa_tier") == "tier2_gemini")

    return {
        "version": 1,
        "method": (
            "Two-tier TTS QA: local Whisper + WAV DSP + mandatory risk/defect "
            "escalation + random Gemini 3.8 Flash spot-check"
        ),
        "model": model,
        "threshold_percent": threshold,
        "summary": {
            "slides": len(results),
            "passed": len(results) - len(review),
            "review": len(review),
            "mean_fidelity_percent": (
                round(sum(fidelities) / len(fidelities), 3) if fidelities else 0.0
            ),
            "minimum_fidelity_percent": (
                round(min(fidelities), 3) if fidelities else 0.0
            ),
            "blocking_failures": len(review),
            "two_tier_audit": {
                "policy_id": TWO_TIER_POLICY_ID,
                "qa_mode": resolved_mode,
                "tier2_model": model,
                "tier2_thinking_level": resolved_thinking,
                "local_asr_model": resolved_asr_model,
                "spot_check_rate": resolved_rate,
                "total_slides": len(results),
                "tier1_clean_candidates": len(clean_candidates),
                "tier1_local_passed": tier1_local_passed,
                "tier2_gemini_checked": tier2_gemini_checked,
                "spot_checked_clean_clips": len(spot_checked_slides),
                "spot_checked_slides": spot_checked_slides,
                "spot_check_failures": spot_check_failures,
                "spot_check_full_escalation_triggered": full_escalation_triggered,
                "escalation_reason_counts": reason_counts,
                "estimated_api_calls_saved": tier1_local_passed,
            },
        },
        "slides": results,
    }


def write_report(folder: Path, report: dict[str, Any]) -> tuple[Path, Path]:
    json_path = folder / "tts_fidelity_report.json"
    json_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    summary = report["summary"]
    two_tier = summary.get("two_tier_audit")
    lines = [
        "# TTS Fidelity Report",
        "",
        f"- Method: {report['method']}",
        f"- Model: {report['model']}",
        f"- Pass threshold: {report['threshold_percent']}%",
        f"- Mean fidelity: {summary['mean_fidelity_percent']}%",
        f"- Minimum fidelity: {summary['minimum_fidelity_percent']}%",
        f"- Slides passed: {summary['passed']}/{summary['slides']}",
    ]
    if isinstance(two_tier, dict):
        lines.extend([
            f"- QA mode: {two_tier.get('qa_mode')} (Tier-2 thinking: {two_tier.get('tier2_thinking_level')})",
            f"- Tier-1 local passed: {two_tier.get('tier1_local_passed')} | "
            f"Tier-2 Gemini checked: {two_tier.get('tier2_gemini_checked')} | "
            f"Random spot-checks: {two_tier.get('spot_checked_clean_clips')} "
            f"({float(two_tier.get('spot_check_rate', 0.0)) * 100:.1f}%)",
        ])
    lines.extend([
        "",
        "| Slide | Fidelity | Word errors | Status | Tier | Main differences |",
        "|---:|---:|---:|---|---|---|",
    ])
    for item in report["slides"]:
        differences = "; ".join(
            f"{d['type']}: '{d['expected']}' -> '{d['heard']}'"
            for d in item["differences"][:3]
        )
        tier_label = item.get("qa_tier", "tier2_gemini")
        lines.append(
            f"| {item['slide']} | {item['fidelity_percent']:.3f}% | "
            f"{item['word_errors']} | {item['status']} | {tier_label} | {differences} |"
        )
    md_path = folder / "tts_fidelity_report.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_path, md_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate MicroGen TTS WAV fidelity against script.txt"
    )
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    parser.add_argument("--confirm-paid-tts-qa", action="store_true",
                        help="Explicitly approve paid Gemini audio QA for this invocation")
    parser.add_argument(
        "--workers",
        type=int,
        default=max(1, int(os.environ.get("MICROGEN_TTS_QA_WORKERS", "1"))),
    )
    parser.add_argument(
        "--qa-mode",
        choices=("two_tier", "full_gemini"),
        default=None,
        help="TTS QA mode (default: two_tier via MICROGEN_TTS_QA_MODE).",
    )
    parser.add_argument(
        "--spot-check-rate",
        type=float,
        default=None,
        help="Random Tier-2 spot-check fraction on Tier-1-clean clips (min 0.05; default 0.075).",
    )
    parser.add_argument(
        "--thinking-level",
        choices=("low", "medium", "high"),
        default=None,
        help="Gemini 3.8 Flash thinking level for Tier-2 checks (default: low).",
    )
    parser.add_argument(
        "--local-asr-model",
        default=None,
        help="Local Whisper model for Tier-1 screening (default: small.en).",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help=(
            "Return non-zero if any slide is below threshold or has a major "
            "audio or pronunciation issue."
        ),
    )
    args = parser.parse_args(argv)
    from .paid_api_policy import set_tts_qa_approval_for_run
    set_tts_qa_approval_for_run(args.confirm_paid_tts_qa)
    load_microvid_env()
    set_tts_qa_approval_for_run(args.confirm_paid_tts_qa)
    from .gemini_request_cost import set_job_context
    set_job_context(args.folder)
    os.environ["MICROGEN_ACTIVE_GENERATION_STAGE"] = "tts_qa"
    report = build_report(
        args.folder,
        model=args.model,
        threshold=args.threshold,
        workers=args.workers,
        qa_mode=args.qa_mode,
        spot_check_rate=args.spot_check_rate,
        thinking_level=args.thinking_level,
        local_asr_model=args.local_asr_model,
    )
    json_path, md_path = write_report(args.folder, report)
    print(
        f"[tts-qa] wrote {json_path.name} and {md_path.name}",
        flush=True,
    )
    summary = report["summary"]
    print(
        f"[tts-qa] mean={summary['mean_fidelity_percent']:.3f}% "
        f"minimum={summary['minimum_fidelity_percent']:.3f}% "
        f"review={summary['review']}",
        flush=True,
    )
    return 2 if args.strict and summary["blocking_failures"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
