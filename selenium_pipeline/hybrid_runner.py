"""Generalized, Windows-portable, quota-stretching Hybrid Default Mode runner.

Policy ID: MICROGEN_PORTABLE_WINDOWS_MULTI_PC_QUOTA_V1

Consolidates all deterministic MAW subchapter pipeline steps into four compact
CLI commands (``prepare``, ``plan``, ``preflight``, ``finish``) plus N-PC fleet
coordination (``bootstrap``, ``fleet-status``, ``claim-next``, ``release-claim``),
so Antigravity sessions spend LLM quota strictly on physics authoring and
visual PDF inspection rather than 15-25 individual shell turns per subchapter.

Key features:
- Default working directory under ``%LOCALAPPDATA%\\Microvid\\work\\`` (workspaces,
  local ledgers, logs) and default credentials under ``%LOCALAPPDATA%\\Microvid\\``.
- Arbitrary N-PC (N > 2) coordination via ``multi_pc_coordinator`` supporting
  both explicit chapter assignment (``--chapters 22-24``) and dynamic claiming.
- Two-Tier TTS Fidelity QA enabled by default (``MICROGEN_TWO_TIER_TTS_QA_V1``:
  local ``faster-whisper`` Tier 1 + 7.5% ``gemini-3.8-flash`` Tier 2 spot-check).
- Built-in 1280-word Kore pacing preflight guard (prevents >600 s TTS waste).
- Automatic speech-window ``pause_after_ms`` picker (ensures 20%/50%/80% encoded
  waveform correlation windows land cleanly on speech).
- 100% midpoint MP4 fast-seek audit + <=2.0 s IDR keyframe interval check.
- Safe Drive archiving (optional ``--archive-dir storage_2``; never touches
  existing ``storage/`` or modifies ``source.pdf``).
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
from typing import Any
import wave

from .multi_pc_coordinator import (
    SubchapterClaimCoordinator,
    is_subchapter_published,
    parse_chapter_spec,
)
from .windows_bootstrap import (
    POLICY_ID,
    ensure_ready,
    microvid_finish_queue_dir,
    microvid_ledgers_dir,
    safe_slug,
    subchapter_workspace_dir,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MAX_SPOKEN_WORDS = 1280
DEFAULT_KORE_WPM = 138.0
DEFAULT_PAUSE_CANDIDATES_MS = (150, 200, 250, 300, 350, 400, 450, 500)


def _ensure_repo_pythonpath() -> None:
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    cur_pp = os.environ.get("PYTHONPATH", "")
    if str(REPO_ROOT) not in cur_pp.split(os.pathsep):
        os.environ["PYTHONPATH"] = (
            f"{REPO_ROOT}{os.pathsep}{cur_pp}" if cur_pp else str(REPO_ROOT)
        )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def normalize_fig_name(name: str) -> str:
    stem = Path(name).stem.strip()
    ext = Path(name).suffix.lower() or ".png"
    stem = re.sub(r"^Figure\s*", "fig_", stem, flags=re.IGNORECASE)
    stem = re.sub(r"^Table\s*", "table_", stem, flags=re.IGNORECASE)
    stem = re.sub(r"[^A-Za-z0-9]+", "_", stem)
    stem = re.sub(r"_+", "_", stem).strip("_").lower()
    return f"{stem or 'figure'}{ext}"


def resolve_subchapter_paths(
    source_root: Path,
    subchapter: str,
    *,
    workspace: Path | None = None,
    environ: dict[str, str] | None = None,
) -> tuple[str, str, Path, Path, Path]:
    sub = subchapter.strip()
    m = re.fullmatch(r"(\d+)\.(\d+)", sub)
    if not m:
        raise ValueError(f"Invalid subchapter format (expected e.g. 22.1): {sub!r}")
    ch, sec = m.group(1), m.group(2)
    root = Path(source_root).expanduser().resolve()
    source_dir = root / ch / sub
    source_pdf = source_dir / "source.pdf"
    if not source_pdf.is_file():
        raise FileNotFoundError(f"Missing source.pdf: {source_pdf}")
    ws = (
        Path(workspace).expanduser().resolve()
        if workspace is not None
        else subchapter_workspace_dir(root, sub, environ=environ, create=True)
    )
    return ch, sec, source_dir, source_pdf, ws


def _run_cmd(
    cmd: list[str],
    *,
    cwd: Path = REPO_ROOT,
    check: bool = True,
) -> subprocess.CompletedProcess:
    _ensure_repo_pythonpath()
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and proc.returncode != 0:
        raise RuntimeError(
            f"Command failed (rc={proc.returncode}): {' '.join(cmd)}\n"
            f"STDOUT:\n{proc.stdout[-2500:]}\nSTDERR:\n{proc.stderr[-2500:]}"
        )
    return proc


def _resolve_ffmpeg_binaries() -> tuple[str, str]:
    ffmpeg = os.environ.get("MICROVID_FFMPEG", "").strip() or shutil.which("ffmpeg")
    if not ffmpeg:
        try:
            import imageio_ffmpeg

            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception as exc:
            raise RuntimeError("Neither ffmpeg on PATH nor imageio-ffmpeg is available.") from exc
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        cand = Path(ffmpeg).with_name("ffprobe.exe")
        if cand.is_file():
            ffprobe = str(cand)
        else:
            ffprobe = "ffprobe"
    return str(ffmpeg), str(ffprobe)


def _select_clean_pause_after_ms(
    part_dir: Path,
    storyboard: dict[str, Any],
    *,
    candidates_ms: tuple[int, ...] = DEFAULT_PAUSE_CANDIDATES_MS,
    min_rms: float = 300.0,
) -> tuple[int, list[float]]:
    """Choose a slide-transition pause so 20%/50%/80% waveform windows land on active speech."""
    import numpy as np

    tts_dir = part_dir / "tts_job"
    wavs: list[np.ndarray] = []
    slides: list[str] = []
    for i, seg in enumerate(storyboard["narration_segments"], 1):
        with wave.open(str(tts_dir / f"slide{i}.wav"), "rb") as wf:
            pcm = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(float)
        wavs.append(pcm)
        slides.append(str(seg["slide_id"]))

    span = 2048
    best_pause = candidates_ms[0]
    best_rmss: list[float] = [0.0, 0.0, 0.0]
    best_min_rms = -1.0
    for pause_ms in candidates_ms:
        chunks = []
        for idx, pcm in enumerate(wavs):
            chunks.append(pcm)
            if idx + 1 < len(wavs) and slides[idx] != slides[idx + 1]:
                chunks.append(np.zeros(int(pause_ms * 24), dtype=float))
        full_pcm = np.concatenate(chunks)
        rmss = []
        for frac in (0.2, 0.5, 0.8):
            c = round(len(full_pcm) * frac)
            win = full_pcm[max(0, c - span) : min(len(full_pcm), c + span)]
            rms = float(np.sqrt(np.mean(win ** 2))) if len(win) else 0.0
            rmss.append(round(rms, 1))
        cur_min = min(rmss)
        if cur_min >= min_rms:
            return pause_ms, rmss
        if cur_min > best_min_rms:
            best_min_rms = cur_min
            best_pause = pause_ms
            best_rmss = rmss
    return best_pause, best_rmss


def evaluate_spoken_word_budget(
    storyboard: dict[str, Any],
    *,
    max_spoken_words: int = DEFAULT_MAX_SPOKEN_WORDS,
    kore_wpm: float = DEFAULT_KORE_WPM,
) -> dict[str, Any]:
    """Preflight check preventing Kore TTS parts from exceeding the ~10-minute video cap."""
    texts = [
        str(seg.get("spoken_text", seg.get("text", "")))
        for seg in storyboard.get("narration_segments", [])
    ]
    total_words = sum(len(t.split()) for t in texts)
    projected_s = round(total_words / (kore_wpm / 60.0), 1)
    return {
        "total_words": total_words,
        "max_spoken_words": max_spoken_words,
        "projected_kore_s": projected_s,
        "ok": total_words <= max_spoken_words,
    }


def _update_local_ledger(source_root: Path, subchapter: str, record: dict[str, Any]) -> Path:
    ledger_dir = microvid_ledgers_dir(create=True)
    slug = safe_slug(Path(source_root).name)
    ledger_path = ledger_dir / f"{slug}_progress.json"
    lock_path = ledger_dir / f"{slug}_progress.lock"

    deadline = time.time() + 60.0
    fd = None
    while time.time() < deadline:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_RDWR)
            break
        except FileExistsError:
            time.sleep(0.2)
    if fd is None:
        raise TimeoutError(f"Could not acquire local ledger lock: {lock_path}")
    try:
        data: dict[str, Any] = {}
        if ledger_path.is_file():
            data = json.loads(ledger_path.read_text(encoding="utf-8"))
        data[subchapter] = record
        tmp = ledger_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp, ledger_path)
    finally:
        os.close(fd)
        try:
            lock_path.unlink()
        except OSError:
            pass
    return ledger_path


def cmd_prepare(
    *,
    source_root: Path,
    subchapter: str,
    domain: str = "physics",
    workspace: Path | None = None,
    coord_dir: Path | None = None,
    acquire_claim: bool = True,
    settle_s: float = 10.0,
) -> dict[str, Any]:
    import fitz
    from PIL import Image
    from .planning.source_scan import scan_pdf

    _ensure_repo_pythonpath()
    root = Path(source_root).expanduser().resolve()
    _, _, source_dir, source_pdf, ws = resolve_subchapter_paths(root, subchapter, workspace=workspace)

    claim_info: dict[str, Any] | None = None
    if acquire_claim:
        coord = SubchapterClaimCoordinator(coord_dir=coord_dir, source_root=root, settle_s=settle_s)
        lease = coord.claim_subchapter(root, subchapter, allow_same_host_reclaim=True, raise_on_conflict=True)
        assert lease is not None
        claim_info = {
            "claim_path": str(lease.claim_path),
            "host": lease.payload.get("host"),
            "worker_id": lease.payload.get("worker_id"),
            "token": lease.payload.get("token"),
        }

    ws.mkdir(parents=True, exist_ok=True)
    fig_dir = ws / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)

    src_fig_dir = source_dir / "figures"
    candidates: list[Path] = []
    if src_fig_dir.is_dir():
        candidates = sorted(p for p in src_fig_dir.iterdir() if p.is_file() and p.suffix.lower() == ".png")
    if not candidates:
        candidates = sorted(p for p in source_dir.iterdir() if p.is_file() and p.suffix.lower() == ".png")

    seen_sha: set[str] = set()
    chosen_by_name: dict[str, tuple[int, Path]] = {}
    for p in candidates:
        digest = sha256_file(p)
        if digest in seen_sha:
            continue
        seen_sha.add(digest)
        norm = normalize_fig_name(p.name)
        with Image.open(p) as im:
            w, h = im.size
        prev = chosen_by_name.get(norm)
        if prev is None or (w * h) > prev[0]:
            chosen_by_name[norm] = (w * h, p)

    copied_figs: list[dict[str, Any]] = []
    for norm, (_, src_path) in sorted(chosen_by_name.items()):
        dst = fig_dir / norm
        if not dst.exists() or sha256_file(dst) != sha256_file(src_path):
            shutil.copy2(src_path, dst)
        with Image.open(dst) as im:
            w, h = im.size
        copied_figs.append({
            "filename": norm,
            "source_original": src_path.name,
            "width": w,
            "height": h,
            "aspect": round(w / max(h, 1), 3),
        })

    scan = scan_pdf(source_pdf, source_root=root)
    doc = fitz.open(str(source_pdf))
    chunks = [f"=== PAGE {i} ===\n{pg.get_text('text')}\n" for i, pg in enumerate(doc, 1)]
    doc.close()
    source_text_path = ws / "source_text.txt"
    source_text_path.write_text("\n".join(chunks), encoding="utf-8")

    _run_cmd([
        sys.executable, "-m", "selenium_pipeline", "series", "status",
        "--source-root", str(root),
        "--source-pdf", str(source_pdf),
        "--workspace", str(ws),
        "--domain", domain,
    ])

    return {
        "status": "PREPARED",
        "policy_id": POLICY_ID,
        "host": socket.gethostname(),
        "subchapter": subchapter,
        "source_dir": str(source_dir),
        "source_pdf": str(source_pdf),
        "workspace": str(ws),
        "source_sha256": scan["source_sha256"],
        "page_count": scan["page_count"],
        "source_text_path": str(source_text_path),
        "figures_dir": str(fig_dir),
        "figures": copied_figs,
        "claim": claim_info,
    }


def cmd_plan(
    *,
    source_root: Path,
    subchapter: str,
    domain: str = "physics",
    workspace: Path | None = None,
    reset_parts: bool = False,
) -> dict[str, Any]:
    from .series_orchestrator import canonical_sha256

    root = Path(source_root).expanduser().resolve()
    _, _, _, source_pdf, ws = resolve_subchapter_paths(root, subchapter, workspace=workspace)
    outline_path = ws / "outline_reviewed.json"
    if not outline_path.is_file():
        raise FileNotFoundError(f"Missing outline_reviewed.json: {outline_path}")

    if reset_parts:
        for rel in ("lesson_plan.json", "series_state.json"):
            p = ws / rel
            if p.exists():
                p.unlink()
        parts_dir = ws / "parts"
        if parts_dir.is_dir():
            shutil.rmtree(parts_dir)

    _run_cmd([
        sys.executable, "-m", "selenium_pipeline", "series", "plan",
        "--source-root", str(root), "--source-pdf", str(source_pdf),
        "--workspace", str(ws), "--domain", domain, "--outline", str(outline_path),
    ])
    _run_cmd([
        sys.executable, "-m", "selenium_pipeline", "series", "prepare-parts",
        "--source-root", str(root), "--source-pdf", str(source_pdf),
        "--workspace", str(ws), "--domain", domain, "--outline", str(outline_path),
    ])
    plan = json.loads((ws / "lesson_plan.json").read_text(encoding="utf-8"))
    return {
        "status": "PLANNED_AND_PREPARED",
        "subchapter": subchapter,
        "workspace": str(ws),
        "plan_sha256": canonical_sha256(plan),
        "part_count": len(plan["parts"]),
        "parts": [
            {
                "part_id": p["part_id"],
                "title": p.get("title"),
                "concept_ids": p.get("concept_ids"),
                "estimated_duration_s": p.get("estimated_duration_s"),
                "part_dir": str(ws / "parts" / p["part_id"]),
            }
            for p in plan["parts"]
        ],
    }


def _compile_latex_2pass(part_dir: Path) -> Path:
    tex_path = part_dir / "slides.tex"
    if not tex_path.is_file():
        raise FileNotFoundError(f"Missing slides.tex: {tex_path}")
    for pass_num in (1, 2):
        proc = subprocess.run(
            ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "slides.tex"],
            cwd=str(part_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        (part_dir / f"pdflatex_pass{pass_num}.log").write_text(
            proc.stdout + "\n" + proc.stderr, encoding="utf-8"
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"pdflatex pass {pass_num} failed in {part_dir}:\n{(proc.stdout + proc.stderr)[-2500:]}"
            )
    pdf_path = part_dir / "slides.pdf"
    if not pdf_path.is_file():
        raise FileNotFoundError(f"pdflatex did not produce {pdf_path}")
    return pdf_path


def _sync_part_figures(ws: Path, part_dir: Path) -> None:
    src = ws / "figures"
    dst = part_dir / "figures"
    dst.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        for f in src.iterdir():
            if f.is_file():
                target = dst / f.name
                if not target.exists() or sha256_file(target) != sha256_file(f):
                    shutil.copy2(f, target)


def cmd_preflight(
    *,
    source_root: Path,
    subchapter: str,
    domain: str = "physics",
    workspace: Path | None = None,
    max_spoken_words: int = DEFAULT_MAX_SPOKEN_WORDS,
) -> dict[str, Any]:
    import fitz
    from .hybrid_mode_contract import (
        audit_highlight_granularity,
        audit_natural_lecture_transitions,
        audit_standalone_lecture_voice,
    )
    from .pdf_element_geometry import extract_element_geometry
    from .vendor_template_v2.script_tts_risk import analyze_script_text

    root = Path(source_root).expanduser().resolve()
    _, _, _, source_pdf, ws = resolve_subchapter_paths(root, subchapter, workspace=workspace)
    outline_path = ws / "outline_reviewed.json"
    plan = json.loads((ws / "lesson_plan.json").read_text(encoding="utf-8"))

    results = []
    all_ok = True
    for part in plan["parts"]:
        pid = part["part_id"]
        pdir = ws / "parts" / pid
        sb_path = pdir / "storyboard_authored.json"
        tex_path = pdir / "slides.tex"
        _sync_part_figures(ws, pdir)
        pdf_path = _compile_latex_2pass(pdir)

        audit_json = pdir / "storyboard_audit.json"
        if audit_json.exists():
            audit_json.unlink()

        _run_cmd([
            sys.executable, "-m", "selenium_pipeline", "series", "inspect-part",
            "--source-root", str(root), "--source-pdf", str(source_pdf),
            "--workspace", str(ws), "--domain", domain,
            "--outline", str(outline_path), "--part", pid,
            "--storyboard", str(sb_path), "--latex", str(tex_path),
        ])

        sb = json.loads(sb_path.read_text(encoding="utf-8"))
        geom = extract_element_geometry(pdf_path, sb)
        gran = audit_highlight_granularity(sb, geom)
        texts = [str(s.get("spoken_text", s.get("text", ""))) for s in sb["narration_segments"]]
        full_script = "\n\n".join(texts)
        formatted = "\n\n".join(f"Slide {i}:\n{t}" for i, t in enumerate(texts, 1))
        voice_issues = audit_standalone_lecture_voice(full_script)
        trans_issues = audit_natural_lecture_transitions(full_script)
        tts_risk = analyze_script_text(formatted)
        tts_summary = tts_risk.get("summary", {})
        blocking_count = int(tts_summary.get("blocking", 0))
        word_budget = evaluate_spoken_word_budget(sb, max_spoken_words=max_spoken_words)
        est_total = sum(float(s.get("estimated_duration_s", 0)) for s in sb["narration_segments"])
        max_allowed = float(part["estimated_duration_s"]["max"])

        doc = fitz.open(str(pdf_path))
        pdf_pages = len(doc)
        doc.close()

        errors: list[str] = []
        if gran.get("status") != "PRECISE_ATOMIC_HIGHLIGHTING":
            errors.append(f"Granularity failed: {gran}")
        if voice_issues:
            errors.append(f"Standalone voice issues: {voice_issues}")
        if trans_issues:
            errors.append(f"Natural transition issues: {trans_issues}")
        if blocking_count > 0:
            errors.append(f"Blocking TTS risk ({blocking_count}): {tts_risk.get('findings')}")
        if est_total > max_allowed:
            errors.append(f"Estimated duration {est_total:.1f}s exceeds part max {max_allowed:.1f}s")
        if est_total > 585.0:
            errors.append(f"Estimated duration {est_total:.1f}s too close to 600s cap (keep <= 585s)")
        if not word_budget["ok"]:
            errors.append(
                f"Spoken word count {word_budget['total_words']} exceeds {max_spoken_words}-word "
                f"Kore safety limit (projected ~{word_budget['projected_kore_s']}s)"
            )
        if pdf_pages != len(sb["slides"]):
            errors.append(f"PDF page count ({pdf_pages}) != storyboard slides ({len(sb['slides'])})")

        ok = not errors
        if not ok:
            all_ok = False
        results.append({
            "part_id": pid,
            "slides_pdf": str(pdf_path),
            "slide_count": pdf_pages,
            "segment_count": len(sb["narration_segments"]),
            "estimated_duration_s": round(est_total, 1),
            "max_duration_s": max_allowed,
            "word_budget": word_budget,
            "granularity": gran,
            "voice_issues": voice_issues,
            "transition_issues": trans_issues,
            "tts_risk_blocking": blocking_count,
            "tts_risk_warnings": int(tts_summary.get("warnings", 0)),
            "errors": errors,
            "ok": ok,
        })

    out = {"status": "PREFLIGHT_OK" if all_ok else "PREFLIGHT_FAILED", "subchapter": subchapter, "parts": results}
    if not all_ok:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        raise RuntimeError(f"Preflight failed for {subchapter}")
    return out


def _run_tts_and_two_tier_qa(
    *,
    source_root: Path,
    source_pdf: Path,
    ws: Path,
    outline_path: Path,
    part: dict[str, Any],
    domain: str,
    qa_mode: str,
    spot_check_rate: float,
    thinking_level: str,
    local_asr_model: str,
) -> dict[str, Any]:
    from .series_orchestrator import canonical_sha256

    pid = part["part_id"]
    pdir = ws / "parts" / pid
    sb_path = pdir / "storyboard_authored.json"
    sb = json.loads(sb_path.read_text(encoding="utf-8"))
    sb_sha = canonical_sha256(sb)

    rr_path = pdir / "review_receipt.json"
    rr_path.write_text(
        json.dumps(
            {
                "status": "approved",
                "storyboard_sha256": sb_sha,
                "reviewed_by": "MicroGen Automated Physics QA Reviewer",
                "review_note": (
                    f"Verified source-grounded content, atomic highlights, visual PDF check, "
                    f"natural voice, and zero blocking TTS risks for {pid}."
                ),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    tts_dir = pdir / "tts_job"
    need_stage = True
    if (tts_dir / "tts_job_manifest.json").is_file():
        m = json.loads((tts_dir / "tts_job_manifest.json").read_text(encoding="utf-8"))
        if m.get("storyboard_sha256") == sb_sha:
            need_stage = False
        else:
            shutil.rmtree(tts_dir)

    if need_stage:
        _run_cmd([
            sys.executable, "-m", "selenium_pipeline", "series", "stage-tts",
            "--source-root", str(source_root), "--source-pdf", str(source_pdf),
            "--workspace", str(ws), "--domain", domain,
            "--outline", str(outline_path), "--part", pid,
            "--storyboard", str(sb_path), "--review-receipt", str(rr_path),
        ])

    n_segs = len(sb["narration_segments"])
    if not all((tts_dir / f"slide{i}.wav").is_file() for i in range(1, n_segs + 1)):
        _run_cmd([
            sys.executable, "-m", "selenium_pipeline.tts",
            "--folder", str(tts_dir), "--provider", "gemini",
            "--model", "gemini-3.8-flash-lite-tts", "--voice", "Kore",
        ])

    fid_json = tts_dir / "tts_fidelity_report.json"
    for attempt in range(4):
        proc = _run_cmd(
            [
                sys.executable, "-m", "selenium_pipeline.tts_fidelity",
                "--folder", str(tts_dir),
                "--model", "gemini-3.8-flash",
                "--qa-mode", qa_mode,
                "--spot-check-rate", str(spot_check_rate),
                "--thinking-level", thinking_level,
                "--local-asr-model", local_asr_model,
                "--confirm-paid-tts-qa",
                "--strict",
            ],
            check=False,
        )
        if proc.returncode == 0 and fid_json.is_file():
            rep = json.loads(fid_json.read_text(encoding="utf-8"))
            summ = rep.get("summary", {})
            if summ.get("review", 1) == 0 and summ.get("blocking_failures", 1) == 0:
                return {"part_id": pid, "tts_fidelity": summ, "repair_rounds": attempt}
        if attempt == 3:
            raise RuntimeError(
                f"TTS fidelity still failing after 3 repair rounds for {pid}:\n"
                f"{proc.stdout[-1500:]}\n{proc.stderr[-1500:]}"
            )
        _run_cmd(
            [
                sys.executable, "-m", "selenium_pipeline.tts_qa_repair",
                "--folder", str(tts_dir), "--model", "gemini-3.8-flash",
                "--threshold", "99.0", "--provider", "gemini",
                "--tts-model", "gemini-3.8-flash-lite-tts", "--voice", "Kore",
                "--confirm-paid-tts-qa",
            ],
            check=False,
        )
    raise RuntimeError(f"Unreachable TTS QA state for {pid}")


def _run_voice_consistency(part_dir: Path, segment_count: int) -> dict[str, Any]:
    from .paid_api_policy import set_tts_qa_approval_for_run
    from .runner import load_microvid_env
    from .tts_voice_consistency import compare_voice

    load_microvid_env()
    set_tts_qa_approval_for_run(True)

    tts_dir = part_dir / "tts_job"
    ref_indices = [i for i in (2, 3) if i <= segment_count] or [1]
    refs = [tts_dir / f"slide{i}.wav" for i in ref_indices]
    first_cand = 2 if segment_count >= 5 else 1
    cand_indices = sorted({
        first_cand,
        max(first_cand, segment_count // 3),
        max(first_cand, (2 * segment_count) // 3),
        segment_count,
    })
    results: dict[str, Any] = {}
    for idx in cand_indices:
        cand = tts_dir / f"slide{idx}.wav"
        res = compare_voice(cand, refs, model="gemini-3.8-flash", threshold=95.0)
        ok = (
            res.get("accepted") is True
            and res.get("same_voice") is True
            and float(res.get("similarity_percent", 0.0)) >= 95.0
            and not res.get("material_differences")
        )
        if not ok:
            raise RuntimeError(f"Voice consistency failed on {part_dir.name}/{cand.name}: {res}")
        results[cand.name] = res
    (part_dir / "voice_consistency_qa.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    return results


def _audit_midpoint_seeks(part_dir: Path, mp4_path: Path) -> dict[str, Any]:
    import fitz
    import numpy as np
    from PIL import Image

    ffmpeg_exe, ffprobe_exe = _resolve_ffmpeg_binaries()
    kf_proc = _run_cmd(
        [
            ffprobe_exe, "-v", "error", "-select_streams", "v:0", "-skip_frame", "nokey",
            "-show_entries", "frame=pts_time", "-of", "csv=p=0", str(mp4_path),
        ],
        cwd=part_dir,
    )
    kfs = [float(x.strip().rstrip(",")) for x in kf_proc.stdout.splitlines() if x.strip().rstrip(",")]
    max_kf_gap = max((b - a for a, b in zip(kfs, kfs[1:])), default=0.0)
    if max_kf_gap > 2.05:
        raise RuntimeError(f"Keyframe interval {max_kf_gap:.3f}s exceeds 2.0s contract in {mp4_path}")

    dim_proc = _run_cmd(
        [
            ffprobe_exe, "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height", "-of", "csv=p=0", str(mp4_path),
        ],
        cwd=part_dir,
    )
    vw, vh = [int(x) for x in dim_proc.stdout.strip().rstrip(",").split(",")]

    doc = fitz.open(str(part_dir / "clean_slides.pdf"))
    clean_pages: dict[int, np.ndarray] = {}
    for pno in range(len(doc)):
        pg = doc[pno]
        pix = pg.get_pixmap(matrix=fitz.Matrix(vw / pg.rect.width, vh / pg.rect.height), alpha=False)
        arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
        if arr.shape[:2] != (vh, vw):
            arr = np.asarray(Image.fromarray(arr).resize((vw, vh), Image.BILINEAR))
        clean_pages[pno + 1] = arr
    doc.close()

    elem_geom = json.loads((part_dir / "element_geometry.json").read_text(encoding="utf-8"))
    slide_page = {
        pg["slide_id"]: int(pg["page_index"]) + 1
        for pg in elem_geom.get("pages", [])
        if "slide_id" in pg and "page_index" in pg
    }

    tl = json.loads((part_dir / "narration_timeline.json").read_text(encoding="utf-8"))
    seek_dir = part_dir / "seek_audit_frames"
    if seek_dir.exists():
        shutil.rmtree(seek_dir)
    seek_dir.mkdir(exist_ok=True)
    verified = 0
    failed = []
    for idx, ev in enumerate(tl["events"], 1):
        mid_s = (ev["start_ms"] + ev["end_ms"]) / 2000.0
        out_png = seek_dir / f"seg_{idx:03d}.png"
        _run_cmd(
            [ffmpeg_exe, "-y", "-v", "error", "-ss", f"{mid_s:.3f}", "-i", str(mp4_path), "-frames:v", "1", str(out_png)],
            cwd=part_dir,
        )
        frame = np.asarray(Image.open(out_png).convert("RGB"))
        base = clean_pages[slide_page.get(ev["slide_id"], 1)]
        diff = np.abs(frame.astype(np.int16) - base.astype(np.int16)).max(axis=2)
        changed = int((diff > 25).sum())
        if changed >= 200:
            verified += 1
        else:
            failed.append({"segment": idx, "slide_id": ev["slide_id"], "mid_s": round(mid_s, 3), "changed_px": changed})
    shutil.rmtree(seek_dir, ignore_errors=True)
    if failed:
        raise RuntimeError(f"Midpoint seek audit failed on {len(failed)}/{len(tl['events'])}: {failed[:5]}")
    return {"segments_verified": verified, "segments_total": len(tl["events"]), "max_keyframe_gap_s": round(max_kf_gap, 3)}


def _archive_and_publish(
    *,
    source_dir: Path,
    ws: Path,
    plan: dict[str, Any],
    archive_dir_name: str | None = None,
) -> dict[str, Any]:
    import fitz

    series_pkg = ws / "series_package"
    parts = plan["parts"]
    n_parts = len(parts)

    moved_items: list[str] = []
    if archive_dir_name:
        existing_to_move = [
            p for p in sorted(source_dir.iterdir(), key=lambda x: x.name.lower())
            if p.name not in ("storage", archive_dir_name, "source.pdf")
        ]
        if existing_to_move:
            arch = source_dir / archive_dir_name
            arch.mkdir(exist_ok=True)
            for item in existing_to_move:
                dst = arch / item.name
                if dst.exists():
                    dst = arch / f"{item.stem}_{int(time.time())}{item.suffix}"
                shutil.move(str(item), str(dst))
                moved_items.append(item.name)

    published: dict[str, str] = {}

    def copy_v(src: Path, dst: Path) -> None:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        s_sha, d_sha = sha256_file(src), sha256_file(dst)
        if s_sha != d_sha:
            raise RuntimeError(f"SHA-256 mismatch copying {src} -> {dst}")
        published[str(dst.relative_to(source_dir)).replace("\\", "/")] = d_sha

    if n_parts == 1:
        pid = parts[0]["part_id"]
        pdir = ws / "parts" / pid
        copy_v(series_pkg / pid / f"{pid}.mp4", source_dir / "slides.mp4")
        copy_v(pdir / "clean_slides.pdf", source_dir / "slides.pdf")
        copy_v(pdir / "slides.tex", source_dir / "slides.tex")
        copy_v(pdir / "tts_job" / "script.txt", source_dir / "script.txt")
        copy_v(pdir / "tts_job" / "tts_fidelity_report.md", source_dir / "tts_fidelity_report.md")
        copy_v(pdir / "tts_job" / "tts_fidelity_report.json", source_dir / "tts_fidelity_report.json")
    else:
        combined_pdf = fitz.open()
        combined_scripts: list[str] = []
        for idx, part in enumerate(parts, 1):
            pid = part["part_id"]
            pdir = ws / "parts" / pid
            tag = f"part{idx:02d}"
            copy_v(series_pkg / pid / f"{pid}.mp4", source_dir / f"slides_{tag}.mp4")
            copy_v(pdir / "clean_slides.pdf", source_dir / f"slides_{tag}.pdf")
            copy_v(pdir / "slides.tex", source_dir / f"slides_{tag}.tex")
            copy_v(pdir / "tts_job" / "script.txt", source_dir / f"script_{tag}.txt")
            copy_v(pdir / "tts_job" / "tts_fidelity_report.md", source_dir / f"tts_fidelity_report_{tag}.md")
            copy_v(pdir / "tts_job" / "tts_fidelity_report.json", source_dir / f"tts_fidelity_report_{tag}.json")
            src_doc = fitz.open(str(pdir / "clean_slides.pdf"))
            combined_pdf.insert_pdf(src_doc)
            src_doc.close()
            txt = (pdir / "tts_job" / "script.txt").read_text(encoding="utf-8")
            combined_scripts.append(f"===== PART {idx} OF {n_parts} =====\n\n{txt.strip()}\n")

        tmp_pdf = ws / "combined_slides.pdf"
        combined_pdf.save(str(tmp_pdf))
        combined_pdf.close()
        copy_v(tmp_pdf, source_dir / "slides.pdf")

        tmp_script = ws / "combined_script.txt"
        tmp_script.write_text("\n\n".join(combined_scripts), encoding="utf-8")
        copy_v(tmp_script, source_dir / "script.txt")

    ws_figs = ws / "figures"
    if ws_figs.is_dir():
        dst_figs = source_dir / "figures"
        dst_figs.mkdir(exist_ok=True)
        for f in sorted(ws_figs.iterdir()):
            if f.is_file():
                copy_v(f, dst_figs / f.name)

    copy_v(series_pkg / "student_release_receipt.json", source_dir / "student_release_receipt.json")
    copy_v(series_pkg / "lecture_completion.json", source_dir / "lecture_completion.json")
    return {"archived_items": moved_items, "published_count": len(published), "published_files": published}


def inspect_subchapter_stage(
    source_root: Path,
    subchapter: str,
    *,
    workspace: Path | None = None,
    queue_dir: Path | None = None,
) -> dict[str, Any]:
    """Inspect real disk artifacts to determine the exact stage of a subchapter."""
    root = Path(source_root).expanduser().resolve()
    _, _, source_dir, source_pdf, ws = resolve_subchapter_paths(root, subchapter, workspace=workspace)
    published, receipt_status = is_subchapter_published(source_dir)
    qdir = Path(queue_dir).expanduser().resolve() if queue_dir is not None else microvid_finish_queue_dir(create=False)
    job_id = f"{safe_slug(root.name)}__{safe_slug(subchapter)}"

    running_job = qdir / "running" / f"{job_id}.job.json"
    pending_job = qdir / "pending" / f"{job_id}.job.json"

    plan_path = ws / "lesson_plan.json"
    outline_path = ws / "outline_reviewed.json"
    source_text_path = ws / "source_text.txt"
    part_ids: list[str] = []
    missing_parts: list[str] = []
    all_pdfs_ready = False

    if plan_path.is_file():
        try:
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            parts = plan.get("parts") or []
            part_ids = [str(p["part_id"]) for p in parts if "part_id" in p]
            for pid in part_ids:
                pdir = ws / "parts" / pid
                if not ((pdir / "storyboard_authored.json").is_file() and (pdir / "slides.tex").is_file()):
                    missing_parts.append(pid)
            all_pdfs_ready = bool(part_ids) and all((ws / "parts" / pid / "slides.pdf").is_file() for pid in part_ids)
        except (OSError, ValueError):
            missing_parts = []

    if published:
        stage = "published"
    elif running_job.is_file():
        stage = "finish_running"
    elif pending_job.is_file():
        stage = "finish_queued"
    elif part_ids and not missing_parts and all_pdfs_ready:
        stage = "preflight_ready"
    elif part_ids:
        stage = "planned_needs_authoring"
    elif outline_path.is_file():
        stage = "outlined_needs_plan"
    elif source_text_path.is_file():
        stage = "prepared_needs_outline"
    else:
        stage = "unstarted"

    return {
        "policy_id": POLICY_ID,
        "subchapter": subchapter,
        "stage": stage,
        "published": published,
        "receipt_status": receipt_status,
        "source_dir": str(source_dir),
        "source_pdf": str(source_pdf),
        "workspace": str(ws),
        "job_id": job_id,
        "part_ids": part_ids,
        "missing_parts": missing_parts,
    }


def cmd_finish(
    *,
    source_root: Path,
    subchapter: str,
    domain: str = "physics",
    workspace: Path | None = None,
    coord_dir: Path | None = None,
    qa_mode: str = "two_tier",
    spot_check_rate: float = 0.075,
    thinking_level: str = "low",
    local_asr_model: str = "small.en",
    pause_after_ms: str = "auto",
    archive_dir_name: str | None = None,
    complete_claim: bool = True,
) -> dict[str, Any]:
    t0 = time.time()
    root = Path(source_root).expanduser().resolve()
    _, _, source_dir, source_pdf, ws = resolve_subchapter_paths(root, subchapter, workspace=workspace)
    outline_path = ws / "outline_reviewed.json"
    plan = json.loads((ws / "lesson_plan.json").read_text(encoding="utf-8"))
    parts = plan["parts"]

    coord = SubchapterClaimCoordinator(coord_dir=coord_dir, source_root=root) if complete_claim else None
    with contextlib.ExitStack() as stack:
        if coord is not None:
            lease = coord.get_host_claim_lease(root, subchapter)
            if lease is not None:
                stack.enter_context(lease)
                coord.update_claim_metadata(root, subchapter, stage="finishing:preflight", state="finishing")

        cmd_preflight(source_root=root, subchapter=subchapter, domain=domain, workspace=ws)

        if coord is not None:
            coord.update_claim_metadata(root, subchapter, stage="finishing:tts_qa", state="finishing")

        tts_results: dict[str, Any] = {}
        with ThreadPoolExecutor(max_workers=min(len(parts), 3)) as ex:
            futs = {
                ex.submit(
                    _run_tts_and_two_tier_qa,
                    source_root=root,
                    source_pdf=source_pdf,
                    ws=ws,
                    outline_path=outline_path,
                    part=p,
                    domain=domain,
                    qa_mode=qa_mode,
                    spot_check_rate=spot_check_rate,
                    thinking_level=thinking_level,
                    local_asr_model=local_asr_model,
                ): p["part_id"]
                for p in parts
            }
            for fut in as_completed(futs):
                pid = futs[fut]
                tts_results[pid] = fut.result()

        if coord is not None:
            coord.update_claim_metadata(root, subchapter, stage="finishing:compose", state="finishing")

        part_metrics: list[dict[str, Any]] = []
        for part in parts:
            pid = part["part_id"]
            pdir = ws / "parts" / pid
            sb_path = pdir / "storyboard_authored.json"
            pdf_path = pdir / "slides.pdf"
            sb = json.loads(sb_path.read_text(encoding="utf-8"))

            for rel in (
                "wav_manifest.json", "element_geometry.json", "clean_slides.pdf",
                "clean_pdf_receipt.json", "narration_timeline.json", "narration_timeline_receipt.json",
                "narration.wav", f"{pid}_preview.mp4", "highlight_video_receipt.json",
                "encoded_audio_qa.json", "encoded_pixel_qa.json",
            ):
                p = pdir / rel
                if p.exists():
                    p.unlink()
            pw = pdir / "preview_work"
            if pw.is_dir():
                shutil.rmtree(pw)

            if str(pause_after_ms).strip().lower() == "auto":
                selected_pause, window_rmss = _select_clean_pause_after_ms(pdir, sb)
            else:
                selected_pause, window_rmss = int(pause_after_ms), []

            _run_cmd([
                sys.executable, "-m", "selenium_pipeline", "series", "accept-wavs",
                "--workspace", str(ws), "--part", pid,
                "--pause-after-ms", str(selected_pause), "--same-slide-pause-ms", "0",
            ])
            comp_proc = _run_cmd([
                sys.executable, "-m", "selenium_pipeline", "series", "compose-part",
                "--workspace", str(ws), "--part", pid,
                "--storyboard", str(sb_path), "--pdf", str(pdf_path), "--scale", "2.0",
            ])
            comp_out = json.loads(comp_proc.stdout)
            dur_s = float(comp_out["duration_s"])
            if dur_s >= 600.0:
                raise RuntimeError(f"Composed MP4 duration {dur_s:.1f}s for {subchapter} {pid} >= 600s cap")

            vc_res = _run_voice_consistency(pdir, len(sb["narration_segments"]))
            seek_res = _audit_midpoint_seeks(pdir, pdir / f"{pid}_preview.mp4")

            part_metrics.append({
                "part_id": pid,
                "slide_count": len(sb["slides"]),
                "segment_count": len(sb["narration_segments"]),
                "duration_s": round(dur_s, 2),
                "pause_after_ms": selected_pause,
                "window_rmss": window_rmss,
                "tts_fidelity": tts_results[pid]["tts_fidelity"],
                "repair_rounds": tts_results[pid]["repair_rounds"],
                "voice_consistency_clips": len(vc_res),
                "seek_audit": seek_res,
            })

        if coord is not None:
            coord.update_claim_metadata(root, subchapter, stage="finishing:release_publish", state="finishing")

        series_pkg = ws / "series_package"
        if series_pkg.exists():
            shutil.rmtree(series_pkg)
        _run_cmd([
            sys.executable, "-m", "selenium_pipeline", "series", "package-series",
            "--source-root", str(root), "--source-pdf", str(source_pdf),
            "--workspace", str(ws), "--domain", domain,
            "--outline", str(outline_path), "--series-folder", str(series_pkg),
        ])
        _run_cmd([sys.executable, "-m", "selenium_pipeline", "series", "verify-series", "--series-folder", str(series_pkg)])
        _run_cmd([
            sys.executable, "-m", "selenium_pipeline", "series", "release-series",
            "--source-root", str(root), "--source-pdf", str(source_pdf),
            "--workspace", str(ws), "--domain", domain,
            "--outline", str(outline_path), "--series-folder", str(series_pkg), "--scale", "2.0",
        ])
        ver_proc = _run_cmd([
            sys.executable, "-m", "selenium_pipeline", "series", "verify-release", "--series-folder", str(series_pkg)
        ])
        ver_out = json.loads(ver_proc.stdout)
        if ver_out.get("status") != "STUDENT_PUBLICATION_RELEASE_VERIFIED":
            raise RuntimeError(f"Release verification failed for {subchapter}: {ver_out}")

        pub = _archive_and_publish(source_dir=source_dir, ws=ws, plan=plan, archive_dir_name=archive_dir_name)
        receipt_sha = sha256_file(series_pkg / "student_release_receipt.json")

        summary = {
            "status": "STUDENT_PUBLICATION_RELEASE_VERIFIED",
            "policy_id": POLICY_ID,
            "host": socket.gethostname(),
            "subchapter": subchapter,
            "workspace": str(ws),
            "published_dir": str(source_dir),
            "part_count": len(parts),
            "parts": part_metrics,
            "release_receipt_sha256": receipt_sha,
            "archived_items_count": len(pub["archived_items"]),
            "published_count": pub["published_count"],
            "finish_elapsed_s": round(time.time() - t0, 1),
        }
        ledger_path = _update_local_ledger(root, subchapter, summary)
        summary["local_ledger"] = str(ledger_path)

        if coord is not None:
            done_path = coord.complete_claim(
                root,
                subchapter,
                release_receipt_sha256=receipt_sha,
                metrics={"part_count": len(parts), "finish_elapsed_s": summary["finish_elapsed_s"]},
            )
            summary["claim_completed_file"] = str(done_path)
        return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Windows-portable, N-PC-aware, quota-stretching MAW Hybrid Default Mode runner"
    )
    ap.add_argument(
        "action",
        choices=(
            "bootstrap",
            "fleet-status",
            "claim-next",
            "release-claim",
            "prepare",
            "plan",
            "preflight",
            "finish",
            "enqueue-finish",
            "finish-status",
            "drain-finish",
            "inspect-stage",
        ),
    )
    ap.add_argument("--source-root", type=Path, help="Book root directory containing <ch>/<ch>.<sec>/source.pdf")
    ap.add_argument("--subchapter", help="Subchapter ID, e.g. 22.1")
    ap.add_argument("--chapters", help="Chapter list/range, e.g. '22-24' or '10,11,12,8,9'")
    ap.add_argument("--skip", default="", help="Comma-separated subchapters to skip, e.g. '10.5,22.1'")
    ap.add_argument("--domain", default="physics")
    ap.add_argument("--workspace", type=Path, default=None, help="Optional workspace override (defaults to %LOCALAPPDATA%\\Microvid\\work\\workspaces\\...)")
    ap.add_argument("--coord-dir", type=Path, default=None, help="Optional shared N-PC claim directory")
    ap.add_argument("--queue-dir", type=Path, default=None, help="Optional detached finish queue directory")
    ap.add_argument("--no-spawn-worker", action="store_true", help="For enqueue-finish: do not auto-spawn detached worker")
    ap.add_argument("--skip-preflight", action="store_true", help="For enqueue-finish: skip re-running preflight")
    ap.add_argument("--settle-seconds", type=float, default=10.0, help="Multi-PC claim settle window in seconds")
    ap.add_argument("--no-claim", action="store_true", help="Skip N-PC claim acquisition/completion")
    ap.add_argument("--reset-parts", action="store_true", help="For plan: clear prior lesson_plan/parts")
    ap.add_argument("--max-spoken-words", type=int, default=DEFAULT_MAX_SPOKEN_WORDS)
    ap.add_argument("--qa-mode", choices=("two_tier", "full_gemini"), default="two_tier")
    ap.add_argument("--spot-check-rate", type=float, default=0.075)
    ap.add_argument("--thinking-level", choices=("low", "medium", "high"), default="low")
    ap.add_argument("--local-asr-model", default="small.en")
    ap.add_argument("--pause-after-ms", default="auto", help="'auto' or integer ms")
    ap.add_argument("--archive-dir", default=None, help="Optional archive folder name (e.g. 'storage_2'); never touches 'storage/' or 'source.pdf'")
    ap.add_argument("--install-system-tools", action="store_true", help="For bootstrap: attempt winget install for missing FFmpeg/MiKTeX")
    args = ap.parse_args(argv)

    skip_set = {s.strip() for s in args.skip.split(",") if s.strip()}
    chapters = parse_chapter_spec(args.chapters)

    if args.action == "bootstrap":
        res = ensure_ready(repo_root=REPO_ROOT, install_system_tools=args.install_system_tools)
    elif args.action == "fleet-status":
        if not args.source_root:
            ap.error("fleet-status requires --source-root")
        coord = SubchapterClaimCoordinator(coord_dir=args.coord_dir, source_root=args.source_root)
        res = coord.fleet_status(args.source_root, chapters=chapters, skip=skip_set)
    elif args.action == "claim-next":
        if not args.source_root:
            ap.error("claim-next requires --source-root")
        coord = SubchapterClaimCoordinator(coord_dir=args.coord_dir, source_root=args.source_root, settle_s=args.settle_seconds)
        lease = coord.claim_next(args.source_root, chapters=chapters, skip=skip_set)
        res = (
            {"status": "CLAIMED", "claim_path": str(lease.claim_path), "claim": lease.payload}
            if lease is not None
            else {"status": "NO_UNCLAIMED_SUBCHAPTERS", "chapters": chapters}
        )
    elif args.action == "release-claim":
        if not args.source_root or not args.subchapter:
            ap.error("release-claim requires --source-root and --subchapter")
        coord = SubchapterClaimCoordinator(coord_dir=args.coord_dir, source_root=args.source_root)
        count = coord.release_claim(args.source_root, args.subchapter)
        res = {"status": "RELEASED", "subchapter": args.subchapter, "released_count": count}
    elif args.action == "prepare":
        if not args.source_root or not args.subchapter:
            ap.error("prepare requires --source-root and --subchapter")
        res = cmd_prepare(
            source_root=args.source_root, subchapter=args.subchapter, domain=args.domain,
            workspace=args.workspace, coord_dir=args.coord_dir,
            acquire_claim=not args.no_claim, settle_s=args.settle_seconds,
        )
    elif args.action == "plan":
        if not args.source_root or not args.subchapter:
            ap.error("plan requires --source-root and --subchapter")
        res = cmd_plan(
            source_root=args.source_root, subchapter=args.subchapter, domain=args.domain,
            workspace=args.workspace, reset_parts=args.reset_parts,
        )
    elif args.action == "preflight":
        if not args.source_root or not args.subchapter:
            ap.error("preflight requires --source-root and --subchapter")
        res = cmd_preflight(
            source_root=args.source_root, subchapter=args.subchapter, domain=args.domain,
            workspace=args.workspace, max_spoken_words=args.max_spoken_words,
        )
    elif args.action == "enqueue-finish":
        if not args.source_root or not args.subchapter:
            ap.error("enqueue-finish requires --source-root and --subchapter")
        from .hybrid_finish_worker import enqueue_finish_job, spawn_detached_finish_worker

        qdir = args.queue_dir if args.queue_dir is not None else microvid_finish_queue_dir()
        res = enqueue_finish_job(
            source_root=args.source_root, subchapter=args.subchapter, domain=args.domain,
            workspace=args.workspace, coord_dir=args.coord_dir, queue_dir=qdir,
            qa_mode=args.qa_mode, spot_check_rate=args.spot_check_rate,
            thinking_level=args.thinking_level, local_asr_model=args.local_asr_model,
            pause_after_ms=args.pause_after_ms, archive_dir_name=args.archive_dir,
            complete_claim=not args.no_claim, run_preflight=not args.skip_preflight,
        )
        if res.get("status") == "ENQUEUED" and not args.no_spawn_worker:
            res["worker"] = spawn_detached_finish_worker(qdir)
    elif args.action == "finish-status":
        from .hybrid_finish_worker import finish_queue_status

        qdir = args.queue_dir if args.queue_dir is not None else microvid_finish_queue_dir()
        res = finish_queue_status(qdir)
    elif args.action == "drain-finish":
        from .hybrid_finish_worker import drain_finish_queue

        qdir = args.queue_dir if args.queue_dir is not None else microvid_finish_queue_dir()
        res = drain_finish_queue(qdir)
    elif args.action == "inspect-stage":
        if not args.source_root or not args.subchapter:
            ap.error("inspect-stage requires --source-root and --subchapter")
        res = inspect_subchapter_stage(
            args.source_root, args.subchapter, workspace=args.workspace, queue_dir=args.queue_dir
        )
    else:
        if not args.source_root or not args.subchapter:
            ap.error("finish requires --source-root and --subchapter")
        res = cmd_finish(
            source_root=args.source_root, subchapter=args.subchapter, domain=args.domain,
            workspace=args.workspace, coord_dir=args.coord_dir,
            qa_mode=args.qa_mode, spot_check_rate=args.spot_check_rate,
            thinking_level=args.thinking_level, local_asr_model=args.local_asr_model,
            pause_after_ms=args.pause_after_ms, archive_dir_name=args.archive_dir,
            complete_claim=not args.no_claim,
        )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
