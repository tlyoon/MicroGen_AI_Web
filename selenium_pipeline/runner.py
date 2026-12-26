"""Selenium-first MicroGen pipeline using the validated template_v2 scripts.

The vendored scripts are invoked in isolated working folders. This module does
not import the legacy selenium.py, which would shadow the Selenium distribution.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import signal
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass

# Legacy template_v2 scripts emit Unicode status symbols.  Windows may start
# this parent process on cp1252 even when child processes are explicitly UTF-8.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")
from datetime import datetime, timezone
from pathlib import Path

from .output_paths import publish_stage_outputs, resolve_source_root, verify_source_tree
from .cleanup import cleanup_completed_lecture, completed_lecture

ROOT = Path(__file__).resolve().parent
VENDOR = ROOT / "vendor_template_v2"
REPO = ROOT.parent
DEFAULT_TTS = "gemini-3.8-flash-lite-tts"

# Default model policy: every text-generation stage uses Gemini 3.8 Flash.
# Pro remains available only through an explicit override, primarily for
# controlled A/B benchmarks. Changing MICROGEN_MODEL_PHASE alone never changes
# the selected model.
MODEL_PHASE = os.getenv("MICROGEN_MODEL_PHASE", "development").strip().lower()
if MODEL_PHASE in {"development", "dev", "debug", "testing", "test"}:
    MODEL_PHASE = "development"
elif MODEL_PHASE in {"production", "prod", "release"}:
    MODEL_PHASE = "production"
else:
    raise ValueError("MICROGEN_MODEL_PHASE must be 'development' or 'production'")

DEFAULT_LLM_MODEL = "gemini-3.8-flash"
PRODUCTION_LLM_MODEL = DEFAULT_LLM_MODEL  # Production also defaults to Flash.
ACTIVE_LLM_MODEL = os.getenv("MICROGEN_LLM_MODEL", DEFAULT_LLM_MODEL).strip()
DEFAULT_CAPTION_MODEL = ACTIVE_LLM_MODEL
CAPTION_BENCHMARK_MODEL = DEFAULT_LLM_MODEL
DEFAULT_SLIDE_MODEL = ACTIVE_LLM_MODEL
DEFAULT_NARRATION_MODEL = ACTIVE_LLM_MODEL
DEFAULT_PRO = "gemini-3.1-pro-preview"  # Explicit benchmark only, never default.
DEFAULT_BROWSER_UI_MODE = os.getenv("MICROGEN_GEMINI_UI_MODE", "flash").strip().lower()
if DEFAULT_BROWSER_UI_MODE not in {
    "flash", "pro", "hydrogen", "hydrogen-thinking", "neon", "argon", "carbon"
}:
    raise ValueError(
        "MICROGEN_GEMINI_UI_MODE must be a supported, UI-verified model family: "
        "flash, pro, hydrogen, hydrogen-thinking, neon, argon or carbon"
    )

SELENIUM_STAGE_DEFAULT_UI_MODES = {
    "slides": "neon",
    "narration": "neon",
}


def selenium_stage_browser_ui_mode(
    stage: str | None,
    *,
    requested_mode: str = DEFAULT_BROWSER_UI_MODE,
    communication_mode: str | None = None,
) -> str:
    """Resolve the Selenium browser model family for a pipeline stage.

    When running in Selenium mode without an explicit non-default override,
    both ``slides`` and ``narration`` default to ``neon`` (paired with High
    Thinking in ``gemini_task_profiles.json``).
    """
    mode = (requested_mode or DEFAULT_BROWSER_UI_MODE).strip().lower()
    comm = (
        communication_mode
        if communication_mode is not None
        else os.getenv("MICROGEN_COMMUNICATION_MODE", "selenium")
    ).strip().lower()
    active = (stage or "").strip().lower()
    if comm == "selenium" and mode == "flash" and active in SELENIUM_STAGE_DEFAULT_UI_MODES:
        return SELENIUM_STAGE_DEFAULT_UI_MODES[active]
    return mode

STAGES = ("figures", "slides", "narration", "script_qa", "tts", "tts_qa", "video")
CHROME_STAGES = {"figures", "slides", "narration"}

def _needs_browser(stage: str) -> bool:
    """Every lecture content stage needs Gemini Selenium; never API fallback."""
    from .communication_policy import resolve_mode
    resolve_mode()
    return stage in CHROME_STAGES


def _may_use_browser(stage: str) -> bool:
    """Protect every Selenium content stage with the local Chrome lock."""
    return _needs_browser(stage)


def _needs_api_python_for_stages(planned: list[str]) -> bool:
    """Paid API is forbidden for ALL figure, slide and script stages."""
    from .communication_policy import resolve_mode
    resolve_mode()
    return False


SCRIPTS = {
    "figures": ("crop_figs_v3.py", "map_and_rename_selenium_v8.py", "merge_lettered_figs_v3.py"),
    "slides": ("gen_slides_selenium_v11.py",),
    "narration": ("gen_script_selenium_v15.py",),
    "video": (),  # maintained local-disk slide splitter invoked below
}
RESOURCE_FILES = ("beamerthemeGelugor.sty", "usmlg.jpg", "usmemb.jpg", "logotype.jpg")
OUTPUTS = {
    "slides": ("slides.tex", "slides.pdf"),
    "narration": ("script.txt",),
    "script_qa": ("script_risk_report.json", "script_risk_report.md"),
    "tts_qa": ("tts_fidelity_report.json", "tts_fidelity_report.md"),
    "video": ("slides.mp4",),
}


def load_microvid_env() -> Path | None:
    """Load non-committed Microvid secrets into this process without overriding explicit env vars."""
    candidates: list[Path] = []
    config_dir = os.getenv("MICROVID_CONFIG_DIR", "").strip()
    if config_dir:
        candidates.append(Path(config_dir) / ".env")
    localappdata = os.getenv("LOCALAPPDATA", "").strip()
    if localappdata:
        candidates.append(Path(localappdata) / "Microvid" / ".env")

    seen: set[Path] = set()
    for path in candidates:
        path = path.expanduser()
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        loaded = 0
        key_definitions: dict[str, str] = {}
        for raw in path.read_text(encoding="utf-8-sig").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            name = name.strip()
            value = value.strip()
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                continue
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
                value = value[1:-1]
            # Multiple distinct numbered keys are legitimate failover pools.
            # Repeating the *same* API key variable with different values is
            # unsafe: one of the secrets would otherwise be silently ignored.
            if name.startswith("GEMINI_API_KEY"):
                if name in key_definitions and key_definitions[name] != value:
                    raise ValueError(
                        f"Conflicting duplicate {name} in local Microvid .env; "
                        "use distinct numbered GEMINI_API_KEY_1/_2 names"
                    )
                key_definitions[name] = value
            if name not in os.environ:
                os.environ[name] = value
                loaded += 1
        print(f"[microgen] loaded {loaded} environment setting(s) from {path}")
        return path
    return None


def pipeline_python_executable() -> str:
    """Return a Python executable with the dependencies required by vendored stages."""
    override = os.getenv("MICROGEN_PIPELINE_PYTHON", "").strip()
    candidates = [Path(override)] if override else []
    if os.name == "nt":
        candidates.extend([
            REPO / ".venv" / "Scripts" / "python.exe",
            Path.home() / ".conda" / "envs" / "docling_dell" / "python.exe",
        ])
    else:
        candidates.extend([
            REPO / ".venv" / "bin" / "python",
            Path.home() / ".conda" / "envs" / "docling_dell" / "bin" / "python",
        ])
    candidates.append(Path(sys.executable))

    probe = "import docling, selenium, pypdf"
    for candidate in candidates:
        if not candidate or not candidate.is_file():
            continue
        check = subprocess.run(
            [str(candidate), "-c", probe],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if check.returncode == 0:
            return str(candidate)
    raise RuntimeError(
        "No Python environment with docling, selenium, and pypdf is available "
        "for MicroGen generation stages. Install the pipeline dependencies or "
        "set MICROGEN_PIPELINE_PYTHON."
    )


def tts_python_executable() -> str:
    """Return a Python executable that can import google.genai for Gemini TTS."""
    override = os.getenv("MICROGEN_TTS_PYTHON", "").strip()
    candidates = [Path(override)] if override else []
    if os.name == "nt":
        candidates.append(REPO / ".venv" / "Scripts" / "python.exe")
    else:
        candidates.append(REPO / ".venv" / "bin" / "python")
    candidates.append(Path(sys.executable))

    for candidate in candidates:
        if not candidate or not candidate.is_file():
            continue
        check = subprocess.run(
            [str(candidate), "-c", "import google.genai"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if check.returncode == 0:
            return str(candidate)
    raise RuntimeError(
        "No Python environment with google.genai is available for Gemini TTS. "
        "Install requirements-selenium.txt or set MICROGEN_TTS_PYTHON."
    )


def utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def blocks(script: str) -> list[tuple[int, str]]:
    """Read the exact template_v2 '**Slide N [duration]:' format."""
    matches = list(re.finditer(r"(?m)^\*\*Slide\s+(\d+)\s+\[[^\]\r\n]+\]:", script))
    result = []
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(script)
        text = script[match.end():end].strip().strip("*").strip()
        result.append((int(match.group(1)), text))
    if not result or [n for n, _ in result] != list(range(1, len(result) + 1)):
        raise ValueError("Narration lacks consecutive template_v2 slide headers")
    if any(not text for _, text in result):
        raise ValueError("Empty slide narration block")
    return result


def slide_pages(folder: Path) -> int:
    try:
        from pypdf import PdfReader
    except ImportError:
        from PyPDF2 import PdfReader
    return len(PdfReader(str(folder / "slides.pdf")).pages)


def valid(stage: str, folder: Path) -> bool:
    if stage == "figures":
        # Registered v3 source-SHA/figure-ID figures can replace the old
        # LLM-driven crop mapping only after a durable exact-source receipt.
        # The independent source-page and every-figure checks still run.
        from .source_bound_v3_repair import valid_source_only_figures
        if valid_source_only_figures(folder):
            return True
        # Complete original-source vector/raster figure inventory, even if
        # Docling found zero PictureItem objects.
        from .source_caption_figure_chain_v1 import (
            has_real_pdf_header, printed_source_captions, verify_figure_crops)
        source_pdf=folder / "source.pdf"
        if has_real_pdf_header(source_pdf):
            try:
                if printed_source_captions(source_pdf):
                    verify_figure_crops(folder)
            except (ValueError, OSError, RuntimeError):
                return False
        # A valid source PDF may have no extractable figures. Require the
        # completed page/crop extraction folders; demand published figures
        # only when at least one actual crop exists. Successful subprocess
        # exits are checked separately before this stage is marked complete.
        crops, pages = folder / "crops", folder / "pages"
        if not (crops.is_dir() and pages.is_dir() and any(pages.iterdir())):
            return False
        # The legacy crop extractor always places a full-page page_N.png
        # in crops/page_N/. That file is not an extracted textbook figure.
        # Demand a mapped Figure*.png only for *additional* image crops.
        extracted = any(
            p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg"}
            and not (re.fullmatch(r"page_[0-9]+", p.parent.name, re.I)
                     and p.stem.lower() == p.parent.name.lower())
            for p in crops.rglob("*")
        )
        if not extracted:
            return True
        # Gemini can give descriptive crop filenames (e.g. "graph of y ..."
        # instead of "Figure...").  Require the actual source->target mapping
        # receipts and byte-identical published copies, not a name prefix.
        verified_source_crops = 0
        explicit_exercise_crops = 0
        for page_crop_dir in sorted(crops.glob("page_*")):
            if not page_crop_dir.is_dir():
                continue
            original_crops = {
                p.name: p for p in page_crop_dir.iterdir()
                if p.is_file() and re.fullmatch(r"fig_[0-9]+\.png", p.name, re.I)
            }
            if not original_crops:
                continue
            # Exercise-only unnumbered graphs remain as source crops, never
            # invented Figure identifiers. Explicit experimental disposition
            # checks the source PDF heading and all image hashes. Production
            # users get no implicit exception.
            from .figure_practice_disposition import practice_page_excluded
            if practice_page_excluded(folder, int(page_crop_dir.name.split('_')[1])):
                explicit_exercise_crops += len(original_crops)
                continue
            verified_source_crops += len(original_crops)
            page_map = pages / page_crop_dir.name / (page_crop_dir.name + "_mapping.txt")
            if not page_map.is_file():
                return False
            validated = set()
            for line in page_map.read_text(encoding="utf-8-sig").splitlines():
                if not line.strip():
                    continue
                parts = line.split(" : ", 2)
                if len(parts) != 3:
                    return False
                src, _label, dst = (part.strip() for part in parts)
                if (src not in original_crops or src in validated or
                        not dst.lower().endswith(".png") or
                        not dst or dst != Path(dst).name or
                        dst.startswith(".") or ".." in dst or
                        any(bad in dst for bad in ('<', '>', ':', '|', '?', '*', "\\"))):
                    return False
                # The mapper collapses hyphens/whitespace and punctuation
                # before publication. Validate the mapped *actual* filename,
                # not the unsanitized target suggested by Gemini.
                mapped_name = dst.translate(str.maketrans({
                    "\u201c": '"', "\u201d": '"', "\u2019": "'",
                    "\u2018": "'", "\u2010": "-", "\u2013": "-", "\u2014": "-",
                }))
                mapped_name = re.sub(r'[\\/*?:"<>|]', '-', mapped_name)
                mapped_name = re.sub(r'[\s\-]+', ' ', mapped_name)
                mapped_name = re.sub(r"\s+", " ", mapped_name).strip()
                mapped_name = re.sub(r"\.(png)\b.*$", ".png", mapped_name, flags=re.I)
                if not mapped_name.lower().endswith(".png"):
                    mapped_name += ".png"
                mapped_name = re.sub(r"[^A-Za-z0-9 ._\-\(\)]", "", mapped_name).strip()
                if not mapped_name:
                    return False
                named_in_page = page_crop_dir / mapped_name
                named_in_root = folder / mapped_name
                if not (named_in_page.is_file() and named_in_root.is_file()):
                    return False
                source_crop = original_crops[src]
                source_hash = hashlib.sha256(source_crop.read_bytes()).digest()
                # A PNG encoder may change compression without changing any
                # decoded pixel. The same strict fail-closed figure guard used
                # during mapping and checkpointing must apply here too.
                from .figure_composites import (
                    FigureCompositeReviewRequired, require_non_destructive_destination
                )
                for target_file in (named_in_page, named_in_root):
                    if hashlib.sha256(target_file.read_bytes()).digest() != source_hash:
                        try:
                            require_non_destructive_destination(source_crop, target_file)
                        except FigureCompositeReviewRequired:
                            return False
                validated.add(src)
            if validated != set(original_crops):
                return False
        return (verified_source_crops > 0 or explicit_exercise_crops > 0
                or any(folder.glob("Figure*.png")))
    if stage in OUTPUTS and not all((folder / name).is_file() and
                                    (folder / name).stat().st_size > 0 for name in OUTPUTS[stage]):
        return False
    if stage == "slides":
        if slide_pages(folder) <= 0:
            return False
        from .vendor_template_v2.default_beamer_style_v1 import default_style_errors
        if default_style_errors((folder / "slides.tex").read_text(encoding="utf8")):
            return False
        from .source_caption_figure_chain_v1 import (
            has_real_pdf_header, verify_rendered_pdf_source_figures)
        if has_real_pdf_header(folder / "source.pdf"):
            try:
                verify_rendered_pdf_source_figures(folder)
            except (ValueError, OSError, RuntimeError):
                return False
        return True
    if stage == "narration":
        return len(blocks((folder / "script.txt").read_text(encoding="utf-8"))) == slide_pages(folder)
    if stage == "script_qa":
        report = json.loads((folder / "script_risk_report.json").read_text(encoding="utf-8"))
        from .vendor_template_v2.script_tts_risk import analyze_script_text
        current = analyze_script_text((folder / "script.txt").read_text(encoding="utf8"))
        return (int(report.get("summary", {}).get("blocking", 1)) == 0
                and int(current["summary"]["blocking"]) == 0)
    if stage == "tts":
        count = len(blocks((folder / "script.txt").read_text(encoding="utf-8")))
        return all((folder / f"slide{i}.wav").is_file() and
                   (folder / f"slide{i}.wav").stat().st_size > 44 for i in range(1, count + 1))
    if stage == "tts_qa":
        report = json.loads((folder / "tts_fidelity_report.json").read_text(encoding="utf-8"))
        summary = report.get("summary", {})
        pages = slide_pages(folder)
        return (
            int(summary.get("slides", -1)) == pages
            and int(summary.get("passed", -1)) == pages
            and int(summary.get("review", 1)) == 0
            and int(summary.get("blocking_failures", 1)) == 0
            and float(summary.get("minimum_fidelity_percent", -1))
            >= float(report.get("threshold_percent", 99.0))
        )
    if stage == "video":
        return (folder / "slides.mp4").stat().st_size > 0
    return False


def check_valid(stage: str, folder: Path) -> bool:
    try:
        return valid(stage, folder)
    except (OSError, ValueError, RuntimeError, ImportError):
        return False


def prepare(source: Path, folder: Path, *, refresh_code: bool = True) -> None:
    if not source.is_file() or source.suffix.lower() != ".pdf":
        raise FileNotFoundError(f"Missing source PDF: {source}")
    if folder.resolve() == VENDOR.resolve() or folder.resolve() == source.parent.resolve():
        raise ValueError("Never run the pipeline inside the original source or reference folder")
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "source.pdf"
    if target.exists() and digest(target) != digest(source):
        raise RuntimeError("Existing job contains a different source.pdf; use another workspace")
    if not target.exists():
        shutil.copy2(source, target)
    if refresh_code:
        if not VENDOR.is_dir():
            raise FileNotFoundError(f"Missing vendored template_v2: {VENDOR}")
        for item in VENDOR.iterdir():
            if item.is_file() and item.suffix.lower() in (".py", ".txt", ".sh"):
                shutil.copy2(item, folder / item.name)
        for name in RESOURCE_FILES:
            file = REPO / name
            if file.exists():
                shutil.copy2(file, folder / name)


def hydrate_video_only_inputs(source: Path, workspace: Path) -> None:
    """Copy already published slides/WAVs for an explicit video-only restart.

    Never overwrite the workspace's existing validated intermediate artifacts.
    Only import exact per-slide WAV files and the full slide PDF; do not copy
    original credentials, Python scripts, or unrelated teaching files.
    """
    origin = source.parent
    deck = workspace / "slides.pdf"
    if not deck.is_file():
        original = origin / "slides.pdf"
        if not original.is_file() or original.stat().st_size == 0:
            raise FileNotFoundError("Video-only restart requires slides.pdf in workspace or beside source.pdf")
        shutil.copy2(original, deck)
    wavs = [p for p in origin.iterdir()
            if p.is_file() and re.fullmatch(r"slide[1-9][0-9]*[.]wav", p.name, flags=re.I)]
    for wav in wavs:
        dest = workspace / wav.name
        if not dest.is_file():
            shutil.copy2(wav, dest)
    if not any(workspace.glob("slide*.wav")):
        raise FileNotFoundError("Video-only restart requires published slideN.wav files")


def _terminate_child(proc: subprocess.Popen, *, whole_tree: bool = False) -> None:
    """Never leave an FFmpeg grandchild encoding after the parent times out.

    Only the explicitly launched video-stage process tree is terminated. Other
    Chrome processes, workers and lectures are not targeted.
    """
    if proc.poll() is not None:
        return
    if whole_tree and os.name == "nt":
        # Windows terminate() only kills the immediate Python child. Its FFmpeg
        # process otherwise survives and burns CPU for hours (observed on HP).
        try:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           capture_output=True, check=False, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            pass
    elif whole_tree:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    else:
        proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=10)


def run_cmd(command: list[str], cwd: Path, log_path: Path, env: dict[str, str],
            timeout_s: int = 3600, *, kill_tree_on_timeout: bool = False) -> None:
    """Stream progress with a hard cap and scoped video-stage tree cleanup."""
    from queue import Empty, Queue
    from threading import Thread
    stream: Queue[str] = Queue()
    with log_path.open("a", encoding="utf-8") as logfile:
        logfile.write("\n$ " + " ".join(command) + "\n")
        logfile.flush()
        with subprocess.Popen(command, cwd=str(cwd), env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                              text=True, bufsize=1,
                              start_new_session=kill_tree_on_timeout and os.name != "nt") as proc:
            assert proc.stdout is not None
            def drain() -> None:
                for line in proc.stdout:
                    stream.put(line)
            worker = Thread(target=drain, daemon=True)
            worker.start()
            started = time.monotonic()
            while True:
                try:
                    line = stream.get(timeout=0.5)
                    print(line, end="", flush=True)
                    logfile.write(line)
                    logfile.flush()
                except Empty:
                    pass
                if time.monotonic() - started > timeout_s:
                    _terminate_child(proc, whole_tree=kill_tree_on_timeout)
                    raise TimeoutError(f"Stage timed out after {timeout_s}s; see {log_path}")
                if proc.poll() is not None and not worker.is_alive() and stream.empty():
                    break
            code = proc.wait()
        if code:
            raise RuntimeError(f"Command failed ({code}): {' '.join(command)}")


def archive_existing_outputs(stage: str, folder: Path) -> None:
    """Move old outputs aside when a stage is explicitly being regenerated."""
    names = {
        "slides": ("slides.tex", "slides.pdf"),
        "narration": ("script.txt",),
        "script_qa": ("script_risk_report.json", "script_risk_report.md"),
        "tts_qa": ("tts_fidelity_report.json", "tts_fidelity_report.md"),
        "video": ("slides.mp4",),
    }.get(stage, ())
    existing = [folder / name for name in names if (folder / name).is_file()]
    if not existing:
        return
    dest = folder / ".history" / datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f") / stage
    dest.mkdir(parents=True, exist_ok=True)
    for item in existing:
        item.replace(dest / item.name)
    print(f"[microgen] archived prior {stage} files to {dest}")


def job_source(root: Path, key: str) -> Path:
    if not re.fullmatch(r"[0-9]+\.[0-9]+", key):
        raise ValueError("Use subchapter notation like 22.1")
    chapter = key.split(".")[0]
    return root / chapter / key / "source.pdf"


@dataclass
class Settings:
    source_root: Path
    work_root: Path | None
    subchapter: str
    tts_provider: str = "gemini"
    tts_model: str = DEFAULT_TTS
    tts_voice: str = "Kore"
    tts_qa_model: str = ACTIVE_LLM_MODEL
    tts_qa_threshold: float = 99.0
    confirm_paid_tts_qa: bool = False
    chrome_port: int = 9222
    alternate_gemini_user: str | None = None
    confirm_pro: bool = False
    dry_run: bool = False
    force_from: str | None = None
    from_stage: str = "figures"
    through_stage: str = "video"

    def directory(self) -> Path:
        # Default staging stays inside this source subchapter, never inside
        # the template reference tree. Only validated artifacts are published
        # directly beside source.pdf, not vendor scripts or credentials.
        if self.work_root is None:
            return self.source().parent / ".microgen_work"
        return self.work_root / self.subchapter.split(".")[0] / self.subchapter

    def source(self) -> Path:
        return job_source(self.source_root, self.subchapter)


def save_pipeline_state(stamp: Path, state: dict) -> None:
    """Persist an invalidation before a risky regeneration begins."""
    pending = stamp.with_name(stamp.name + ".pending")
    pending.write_text(json.dumps(state, indent=2), encoding="utf-8")
    pending.replace(stamp)


def invalidate_downstream(state: dict, changed_stage: str) -> list[str]:
    """Invalidate all dependent stage receipts, even outside this partial run.

    A figure/slide-only repair must not leave an old narration/TTS/video
    checkpoint that a later invocation can mistakenly reuse.
    """
    if changed_stage not in STAGES:
        raise ValueError(f"Unknown changed stage: {changed_stage}")
    remaining = STAGES[STAGES.index(changed_stage) + 1:]
    completed = state.setdefault("completed", {})
    affected = [stage for stage in remaining if stage in completed]
    for stage in remaining:
        completed.pop(stage, None)
    if affected:
        state.setdefault("invalidations", []).append({
            "changed_stage": changed_stage,
            "invalidated": affected,
            "at_utc": utc(),
        })
    return affected


def execute(s: Settings) -> Path:
    """Serialize Gemini use across new direct and distributed jobs on one PC.

    The filesystem lock is local to this PC, never a Google Drive ticket.
    It spans the full Gemini stage so two MicroGen invocations cannot type in
    the same authenticated browser simultaneously. OS locks self-release on
    process exit; a crash cannot leave a permanently owned lock.
    """
    first, last = STAGES.index(s.from_stage), STAGES.index(s.through_stage)
    # Source-SHA complete v3 figure extraction is deterministic and does
    # not touch the shared Gemini browser. Holding the same browser lock for
    # Docling-only work would unnecessarily strand unrelated slides jobs.
    from .source_bound_v3_repair import registered_and_complete
    no_browser_figures = registered_and_complete(s.source())
    uses_gemini = any(_may_use_browser(stage)
        and not (stage == "figures" and no_browser_figures)
        for stage in STAGES[first:last+1])
    if s.dry_run or not uses_gemini:
        return _execute_unlocked(s)
    from .three_pc_worker import LocalInstanceLock
    base = Path(os.getenv("LOCALAPPDATA") or (Path.home() / ".cache")) / "Microvid"
    port = 9223 if s.alternate_gemini_user and s.chrome_port == 9222 else s.chrome_port
    with LocalInstanceLock(f"gemini_port_{port}", base / "browser_locks"):
        return _execute_unlocked(s)


def _execute_unlocked(s: Settings) -> Path:
    source, folder = s.source(), s.directory()
    if not source.is_file():
        raise FileNotFoundError(source)
    first, last = STAGES.index(s.from_stage), STAGES.index(s.through_stage)
    if first > last:
        raise ValueError("--from-stage must precede --through-stage")
    planned = STAGES[first:last + 1]
    print(f"[microgen] code root: {REPO} | job: {s.subchapter}")
    print(f"[microgen] input: {source} | work: {folder}")
    print(f"[microgen] model phase: {MODEL_PHASE}")
    print(f"[microgen] browser UI model: {DEFAULT_BROWSER_UI_MODE}")
    print(f"[microgen] caption model: {DEFAULT_CAPTION_MODEL} (benchmark alternative: {CAPTION_BENCHMARK_MODEL})")
    print(f"[microgen] slide model: {DEFAULT_SLIDE_MODEL}")
    print(f"[microgen] narration model: {DEFAULT_NARRATION_MODEL}")
    print(f"[microgen] TTS: {s.tts_provider} / {s.tts_model}")
    if "tts_qa" in planned:
        print(f"[microgen] TTS QA: {s.tts_qa_model} | threshold {s.tts_qa_threshold:.3f}%")
    for stage in planned:
        print(f"[microgen] stage: {stage}")
    if s.dry_run:
        return folder
    # A completed lecture has already had its staging/checkpoints removed.
    # Trust only a source-and-output-matched completion receipt: otherwise
    # missing staging files would trigger an expensive, unnecessary rerun.
    if (s.from_stage == "figures" and s.through_stage == "video"
            and not s.force_from and completed_lecture(source)):
        verify_source_tree(s.source_root, source)
        removed = cleanup_completed_lecture(
            source, workspace=folder if folder.exists() else None, pipeline="selenium"
        )
        print(f"[microgen] completed lecture already published; cleaned {len(removed)} transient item(s)")
        return folder
    # Direct CLI runs need the same preservation guard as the three-PC worker.
    # An old MP4 without a verified receipt may be the only usable lecture;
    # never silently overwrite it when the user runs a new pipeline stage.
    prior_video = source.parent / "slides.mp4"
    if not s.force_from and prior_video.is_file() and prior_video.stat().st_size:
        if completed_lecture(source):
            raise RuntimeError(
                "This lecture is already receipt-verified; an explicit "
                "--force-from is required before any partial regeneration."
            )
        raise RuntimeError(
            "Published MP4 has no valid matching completion receipt; preserve "
            "and reconcile it before regeneration. An explicit --force-from "
            "is required for a reviewed repair."
        )
    # Check the independently configured PDF root and this subchapter before
    # launching Chrome or consuming paid model/API calls.
    verify_source_tree(s.source_root, source)
    # Verify earlier source/media preservation gates first, but still reject
    # unapproved paid audio QA before launching Chrome, making a billed call,
    # archiving artifacts or invalidating downstream checkpoints.
    if "tts_qa" in planned and not s.confirm_paid_tts_qa:
        from .paid_api_policy import require_paid_gemini_api
        require_paid_gemini_api("tts_qa", model=s.tts_qa_model)
    from .source_bound_v3_repair import registered_and_complete
    v3_figures_only = registered_and_complete(source)
    first_browser_stage = next((x for x in planned if _needs_browser(x)
        and not (x == "figures" and v3_figures_only)), None)
    if first_browser_stage is not None:
        from .launch_gemini import launch
        requested_port = s.chrome_port
        # Keep 9222 for the normal persistent account. If alternate mode is
        # requested without an explicit non-default port, isolate it on 9223.
        if s.alternate_gemini_user and requested_port == 9222:
            requested_port = 9223
        actual_port, _ = launch(s.alternate_gemini_user, requested_port)
        s.chrome_port = actual_port
        from .gemini_model import ensure_mode
        os.environ["MICROGEN_ACTIVE_GENERATION_STAGE"] = first_browser_stage
        first_ui_mode = selenium_stage_browser_ui_mode(
            first_browser_stage, requested_mode=DEFAULT_BROWSER_UI_MODE)
        os.environ["MICROGEN_GEMINI_UI_MODE"] = first_ui_mode
        picked = ensure_mode(
            s.chrome_port, first_ui_mode, stage=first_browser_stage)
        print(f"[microgen] verified Gemini mode for {first_browser_stage}: {picked}")
    prepare(source, folder)
    # A complete Selenium narration saved before a later lint/transport failure
    # is recoverable without another expensive model submission. Validate the
    # same source, deck, slide count, exact first title and current script QA.
    if s.from_stage == "script_qa" and not (folder / "script.txt").exists():
        from .narration_saved_selenium_recovery_v1 import recover_saved_selenium_candidate
        recovered = recover_saved_selenium_candidate(folder, source)
        if recovered:
            # Stage-only recovery bypasses the normal narration publication.
            # Persist the same verified script beside source.pdf before
            # downstream structural-sync and source-pinned video checks.
            original_script = source.parent / "script.txt"
            if original_script.exists() and digest(original_script) != recovered["script_sha256"]:
                raise RuntimeError("Conflicting published narration; preserve original and stop")
            published_narration = publish_stage_outputs(folder, source, "narration")
            if original_script not in published_narration:
                raise RuntimeError("Recovered narration was not published to original source")
            print("[microgen] source-verified saved narration recovered and published; zero new Gemini Sends", flush=True)
    if s.from_stage == "video":
        hydrate_video_only_inputs(source, folder)
    stamp = folder / ".selenium_pipeline_state.json"
    state = json.loads(stamp.read_text(encoding="utf-8")) if stamp.exists() else {}
    signature = digest(source)
    if state.get("source_sha256") not in (None, signature):
        raise RuntimeError("Checkpoint/source mismatch")
    state["source_sha256"] = signature
    state["requested_models"] = {
        "phase": MODEL_PHASE,
        "browser_ui_requested": DEFAULT_BROWSER_UI_MODE,
        "browser_ui": os.getenv("MICROGEN_GEMINI_UI_MODE", DEFAULT_BROWSER_UI_MODE),
        "caption": os.getenv("MICROGEN_LLM_MODEL", DEFAULT_CAPTION_MODEL),
        "caption_benchmark": CAPTION_BENCHMARK_MODEL,
        "slides": DEFAULT_SLIDE_MODEL,
        "narration": DEFAULT_NARRATION_MODEL,
        "ui_selection_verified_automatically": first_browser_stage is not None,
        "tts": s.tts_model,
        "tts_provider": s.tts_provider,
        "tts_qa": s.tts_qa_model,
        "tts_qa_threshold": s.tts_qa_threshold,
    }
    state.setdefault("completed", {})
    if s.force_from:
        for key in STAGES[STAGES.index(s.force_from):]:
            state["completed"].pop(key, None)
    env = os.environ.copy()
    env.update({
        "SAFE_CHROME": "1",
        "GEMINI_DEBUG_PORT": str(s.chrome_port),
        "MICROGEN_MODEL_PHASE": MODEL_PHASE,
        "MICROGEN_GEMINI_UI_MODE": os.getenv(
            "MICROGEN_GEMINI_UI_MODE",DEFAULT_BROWSER_UI_MODE),
        "MICROGEN_LLM_MODEL": os.getenv(
            "MICROGEN_LLM_MODEL",ACTIVE_LLM_MODEL),
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
        # Prevent incompatible per-user Python packages from shadowing the
        # validated pipeline environment (notably decorator 5.x breaking
        # MoviePy 1.0.3's fps wrapper on Dell-115).
        "PYTHONNOUSERSITE": "1",
        "MICROGEN_PACKAGE_ROOT": str(REPO),
        "MICROGEN_CHAPTER": s.subchapter.split(".")[0],
        "MICROGEN_SUBSECTION": s.subchapter,
        "MICROGEN_JOB_FOLDER": str(folder),
        "MICROGEN_COMMUNICATION_MODE": os.getenv(
            "MICROGEN_COMMUNICATION_MODE", "selenium").strip().lower(),
        # Legacy adapter setting is deliberately subordinate to the central
        # communication mode in the figure mapper.
        "MICROGEN_FIGURE_MAPPING_BACKEND": "browser",
        # Backward-compatible metadata; the central communication mode
        # takes precedence, including for narration fallback.
        "MICROGEN_NARRATION_BACKEND": "ui",
        # Per-launcher explicit approval only; never inherit old shell state.
        "MICROGEN_PAID_TTS_QA_APPROVAL": (
            "EXPLICIT_APPROVAL_FOR_THIS_RUN" if s.confirm_paid_tts_qa else ""
        ),
    })
    if any(stage in {"figures", "slides", "narration"} for stage in planned):
        # Every model request, not only slides, uses a single claimed Send.
        # The shared owned-tab pre-send boundary now writes a durable
        # per-request cost record BEFORE any possibly accepted browser click.
        env["MICROGEN_SINGLE_PROVIDER_SEND"] = "1"
    if _needs_api_python_for_stages(planned):
        # Both API figure mapping and API narration may run under a Docling
        # pipeline Python without the google-genai SDK. Always pass the
        # independently validated Gemini/TTS Python to either API subprocess,
        # including stage-only resumes that do not contain a figures stage.
        env["MICROGEN_TTS_PYTHON"] = tts_python_executable()
    changed_upstream = False
    from .stage_route_env_v1 import sync_stage_route_env
    for stage in planned:
        env["MICROGEN_ACTIVE_GENERATION_STAGE"] = stage
        # A pending route belongs to exactly one stage. The launcher copies
        # its environment before entering the loop; do not leak a figures
        # or slides route into a narration child when Gemini changes model.
        sync_stage_route_env(stage,env)
        # A successful PDF compile can silently skip missing IfFileExists
        # figures. Never accept that as permission to generate narration.
        if stage == "video":
            from .slide_narration_sync import verify
            verify(folder)
            # Production outputs, not just temporary workspace files, must
            # match the approved slide/script/WAV snapshot before the MP4 is
            # generated or published. Missing copied proof is a blocking bug.
            if state["completed"].get("tts_qa"):
                verify(source.parent)
        if stage in {"narration", "script_qa", "tts", "tts_qa", "video"}:
            from .figure_audit import enforce_graphics
            enforce_graphics(source.parent, repair=True)
        # A changed stage invalidates every downstream stage, including final video.
        browser_model = ("source-sha-verified-v3"
            if stage == "figures" and v3_figures_only else
            os.getenv("MICROGEN_LLM_MODEL",ACTIVE_LLM_MODEL)
            if stage in {"figures","slides","narration"}
            else "deterministic-local")
        if stage == "script_qa":
            model_stamp = "script-risk-v2:standalone-lecture"
        elif stage == "tts":
            model_stamp = f"{s.tts_provider}:{s.tts_model}:{s.tts_voice}"
        elif stage == "tts_qa":
            model_stamp = f"{s.tts_qa_model}:threshold={s.tts_qa_threshold:.3f}:v1"
        else:
            model_stamp = browser_model
        if changed_upstream:
            state["completed"].pop(stage, None)
        if state["completed"].get(stage, {}).get("model") == model_stamp and check_valid(stage, folder):
            published = publish_stage_outputs(folder, source, stage)
            if stage == "slides":
                from .figure_audit import enforce_graphics
                enforce_graphics(source.parent, repair=True)
            print(f"[microgen] reuse validated {stage}; published {len(published)} artifact(s) beside source.pdf")
            continue
        # After a response was captured and Beamer compiled, a later PDF
        # appearance check may have failed without invalidating the model's
        # output. Resume that exact source-bound deck ONLY once the complete
        # current figure/LaTeX/rendered-PDF validation now passes. Preserve
        # valid Gemini work; never spend another Send on this repair.
        if (stage == "slides" and not s.force_from and not changed_upstream
                and state.get("failed_stage") == "slides"
                and state.get("source_sha256") == signature
                and check_valid("slides", folder)):
            state["completed"][stage] = {"at_utc": utc(), "model": model_stamp,
                                         "recovered_from_validated_saved_artifacts": True}
            state.pop("failed_stage", None)
            state.pop("failed_at_utc", None)
            save_pipeline_state(stamp, state)
            published = publish_stage_outputs(folder, source, stage)
            from .figure_audit import enforce_graphics
            enforce_graphics(source.parent, repair=True)
            print(f"[microgen] recovered validated saved slides; published {len(published)} "
                  "artifact(s) with zero new Gemini Sends", flush=True)
            continue
        state["completed"].pop(stage, None)
        invalidated = invalidate_downstream(state, stage)
        if invalidated:
            print(f"[microgen] {stage} changed; invalidated downstream receipts: "
                  + ", ".join(invalidated), flush=True)
        changed_upstream = True
        # Persist invalidation *before* invoking Gemini or FFmpeg. An abrupt
        # exit must never restore obsolete downstream success stamps.
        save_pipeline_state(stamp, state)
        log_file = folder / f"microgen_{stage}.log"
        try:
            if stage == "figures":
                from .source_caption_figure_chain_v1 import (
                    has_real_pdf_header, recover_printed_source_figures)
                if has_real_pdf_header(folder / "source.pdf"):
                    result=recover_printed_source_figures(folder)
                    print("[microgen][source_figures] local pre-crop",
                          result.get("status"),flush=True)
            if _needs_browser(stage) and not (stage == "figures" and v3_figures_only):
                from .gemini_model import ensure_mode
                os.environ["MICROGEN_ACTIVE_GENERATION_STAGE"] = stage
                stage_ui_mode = selenium_stage_browser_ui_mode(
                    stage, requested_mode=DEFAULT_BROWSER_UI_MODE)
                os.environ["MICROGEN_GEMINI_UI_MODE"] = stage_ui_mode
                picked=ensure_mode(s.chrome_port,stage_ui_mode,stage=stage)
                env["MICROGEN_GEMINI_UI_MODE"]=os.getenv(
                    "MICROGEN_GEMINI_UI_MODE",stage_ui_mode)
                env["MICROGEN_LLM_MODEL"]=os.getenv(
                    "MICROGEN_LLM_MODEL",ACTIVE_LLM_MODEL)
                # ensure_mode may select a verified *new* stage-specific
                # Hydrogen/Neon route. Refresh the child's pending stage
                # identity AFTER selection, not from the previous stage's
                # env snapshot. Commit still requires fresh model + Thinking
                # verification in the same owned tab before any Send.
                sync_stage_route_env(stage,env)
                print(f"[microgen] {stage} verified owned Gemini mode: {picked}")
            if stage not in {"tts", "video"}:
                # Video assembly archives the prior MP4 only after its new
                # candidate passes stream and duration validation.
                archive_existing_outputs(stage, folder)
            if stage == "script_qa":
                run_cmd(
                    [
                        sys.executable,
                        "script_tts_risk.py",
                        "--script",
                        "script.txt",
                        "--json",
                        "script_risk_report.json",
                        "--markdown",
                        "script_risk_report.md",
                        "--strict",
                    ],
                    folder,
                    log_file,
                    env,
                )
            elif stage == "tts":
                tts_python = tts_python_executable()
                print(f"[microgen] TTS Python: {tts_python}")
                run_cmd(
                    [
                        tts_python,
                        "-m",
                        "selenium_pipeline.tts",
                        "--folder",
                        str(folder),
                        "--provider",
                        s.tts_provider,
                        "--model",
                        s.tts_model,
                        "--voice",
                        s.tts_voice,
                    ] + (["--confirm-paid-tts-qa"] if s.confirm_paid_tts_qa else []),
                    REPO,
                    log_file,
                    env,
                )
            elif stage == "tts_qa":
                qa_python = tts_python_executable()
                print(f"[microgen] TTS QA Python: {qa_python}")
                run_cmd(
                    [
                        qa_python,
                        "-m",
                        "selenium_pipeline.tts_qa_repair",
                        "--folder",
                        str(folder),
                        "--model",
                        s.tts_qa_model,
                        "--threshold",
                        str(s.tts_qa_threshold),
                        "--provider",
                        s.tts_provider,
                        "--tts-model",
                        s.tts_model,
                        "--voice",
                        s.tts_voice,
                        "--max-repairs",
                        os.environ.get("MICROGEN_TTS_QA_REPAIR_ROUNDS", "2"),
                    ] + (["--confirm-paid-tts-qa"] if s.confirm_paid_tts_qa else []),
                    REPO,
                    log_file,
                    env,
                )
            else:
                stage_python = pipeline_python_executable()
                print(f"[microgen] pipeline Python: {stage_python}")
                v3_source_figures = False
                if stage == "figures":
                    from .source_bound_v3_repair import registered_and_complete
                    v3_source_figures = registered_and_complete(folder / "source.pdf")
                scripts = (("crop_figs_v3.py",) if v3_source_figures
                           else SCRIPTS[stage])
                for script in scripts:
                    if not (folder / script).is_file():
                        raise FileNotFoundError(f"Missing reference entrypoint: {script}")
                    run_cmd([stage_python, script], folder, log_file, env)
                if v3_source_figures:
                    from .source_bound_v3_repair import publish_source_only_receipt
                    proof = publish_source_only_receipt(folder)
                    print("[microgen][v3] original source-only figure coverage",
                          proof["count"],"verified; no Gemini mapping Send",
                          flush=True)
                if stage == "video":
                    # Stage split PDFs locally before publishing; vendor
                    # slice_pdf.py writes directly to cloud drives and can stall.
                    run_cmd([
                        stage_python, str(REPO / "selenium_pipeline" / "slide_pdf_split.py"),
                        "--folder", str(folder),
                    ], folder, log_file, env,
                        timeout_s=int(os.getenv("MICROGEN_SLIDE_SPLIT_TIMEOUT_SECONDS", "900")),
                        kill_tree_on_timeout=True)
                    # Use the maintained FFmpeg assembler, NOT the old MoviePy
                    # gen_video.py (which can pass fps=None through decorator
                    # wrappers and fail after long audio generation).
                    run_cmd([
                        stage_python, str(REPO / "selenium_pipeline" / "video_ffmpeg.py"),
                        "--folder", str(folder),
                    ], folder, log_file, env,
                        timeout_s=int(os.getenv("MICROGEN_VIDEO_STAGE_TIMEOUT_SECONDS", "3600")),
                        kill_tree_on_timeout=True)
            if stage == "figures":
                from .source_caption_figure_chain_v1 import (
                    has_real_pdf_header, recover_printed_source_figures)
                if has_real_pdf_header(folder / "source.pdf"):
                    result=recover_printed_source_figures(folder)
                    print("[microgen][source_figures] post-Docling",
                          result.get("status"),flush=True)
            if not check_valid(stage, folder):
                raise RuntimeError(f"Validation failed at {stage}; see {log_file}")
            if stage == "tts_qa":
                # Selective repair can replace WAVs after the original TTS
                # publication. Republish the verified set before video.
                publish_stage_outputs(folder, source, "tts")
            if stage == "tts_qa":
                from .slide_narration_sync import record_structural_alignment
                record_structural_alignment(folder)
            state["completed"][stage] = {"at_utc": utc(), "model": model_stamp}
            save_pipeline_state(stamp, state)
            published = publish_stage_outputs(folder, source, stage)
            if stage == "slides":
                from .figure_audit import enforce_graphics
                enforce_graphics(source.parent, repair=True)
            print(f"[microgen] {stage} OK; published {len(published)} artifact(s) beside source.pdf")
        except Exception:
            # Save failure diagnostics beside the original PDF without replacing
            # a previously validated deck/audio/video with unverified outputs.
            try:
                publish_stage_outputs(folder, source, stage, diagnostics_only=True)
            except OSError as diagnostic_error:
                print(f"[microgen] could not publish diagnostics: {diagnostic_error}")
            state["failed_stage"] = stage
            state["failed_at_utc"] = utc()
            save_pipeline_state(stamp, state)
            raise
    state.pop("failed_stage", None)
    state.pop("failed_at_utc", None)
    save_pipeline_state(stamp, state)
    # No pruning for an intermediate-stage run or a failed stage. On final
    # success, retain only published lecture deliverables plus the completion
    # receipt. Never delete inputs that may be needed by an unfinished run.
    if s.through_stage == "video":
        # Always enforce the contracted <600-second narrated MP4 part cap.
        # This is source/WAV-grounded local media repair, not highlight approval.
        from .video_length_control_v1 import enforce as enforce_video_length
        split_result = enforce_video_length(source.parent)
        print("[microgen] automatic narrated-video length control:", split_result, flush=True)
        final_names = ("slides.tex", "slides.pdf", "script.txt", "slides.mp4")
        if all((source.parent / name).is_file() and
               (source.parent / name).stat().st_size > 0 for name in final_names):
            try:
                removed = cleanup_completed_lecture(source, workspace=folder, pipeline="selenium")
            except (OSError, ValueError) as cleanup_error:
                # Video is already verified and published. Cleanup is optional
                # housekeeping; preserve staging and report a deferred repair.
                print(f"[microgen] CLEANUP DEFERRED (published video retained): {cleanup_error}")
            else:
                print(f"[microgen] completed lecture; cleaned {len(removed)} transient item(s)")
        else:
            print("[microgen] cleanup deferred: required final lecture files not all published")
    return folder


def doctor(*, hybrid_only: bool = False) -> bool:
    """Validate runtime imports and stage interpreters, not just module names.

    A successful importlib.find_spec() CALL can return None; earlier doctor
    incorrectly reported Selenium available on HP while webdriver was missing.
    Reports Hybrid Default Mode readiness (no docling required) separately from
    legacy Selenium/Docling full-pipeline readiness.
    """
    import importlib
    import importlib.util

    ready = True
    pypdf_ok = True
    required = ("selenium.webdriver", "pypdf")
    optional = ("google.cloud.texttospeech",)
    for name in (*required, *optional):
        try:
            spec = importlib.util.find_spec(name)
            if spec is None:
                raise ModuleNotFoundError(name)
            importlib.import_module(name)
            outcome = "available"
        except (ImportError, ModuleNotFoundError, ValueError, AttributeError):
            outcome = "missing"
            if name in required:
                ready = False
            if name == "pypdf":
                pypdf_ok = False
        print(f"[doctor] {name}: {outcome}")

    hybrid_modules = ("fitz", "PIL", "faster_whisper", "numpy", "jsonschema")
    missing_hybrid: list[str] = []
    for mod in hybrid_modules:
        try:
            if importlib.util.find_spec(mod) is None:
                missing_hybrid.append(mod)
        except (ImportError, ModuleNotFoundError, ValueError, AttributeError):
            missing_hybrid.append(mod)
    hybrid_libs_ok = not missing_hybrid
    print(
        "[doctor] hybrid libraries (fitz, PIL, faster_whisper, numpy, jsonschema): "
        + ("available" if hybrid_libs_ok else f"missing ({', '.join(missing_hybrid)})")
    )

    legacy_docling_ok = True
    tts_ok = True
    for key, resolver in (
        ("pipeline Python (docling + selenium + pypdf)", pipeline_python_executable),
        ("Gemini TTS Python (google.genai)", tts_python_executable),
    ):
        try:
            interpreter = resolver()
            print(f"[doctor] {key}: {interpreter}")
        except (RuntimeError, OSError) as exc:
            ready = False
            if resolver is pipeline_python_executable:
                legacy_docling_ok = False
            else:
                tts_ok = False
            print(f"[doctor] {key}: missing ({exc})")

    pdflatex_exe = shutil.which("pdflatex")
    print(f"[doctor] pdflatex: {pdflatex_exe or 'missing'}")
    if not pdflatex_exe:
        ready = False

    ffmpeg_exe = shutil.which("ffmpeg")
    hybrid_ffmpeg_exe = ffmpeg_exe
    if not ffmpeg_exe:
        ready = False
        try:
            if importlib.util.find_spec("imageio_ffmpeg") is not None:
                imageio_ffmpeg = importlib.import_module("imageio_ffmpeg")
                cand = getattr(imageio_ffmpeg, "get_ffmpeg_exe", lambda: None)()
                if cand:
                    hybrid_ffmpeg_exe = str(cand)
        except (ImportError, ModuleNotFoundError, ValueError, AttributeError, RuntimeError, OSError):
            pass
    if ffmpeg_exe:
        print(f"[doctor] ffmpeg: {ffmpeg_exe}")
    elif hybrid_ffmpeg_exe:
        print(f"[doctor] ffmpeg: missing on PATH (imageio-ffmpeg fallback: {hybrid_ffmpeg_exe})")
    else:
        print("[doctor] ffmpeg: missing")

    has_vendor = VENDOR.exists()
    print(f"[doctor] vendored template: {'available' if has_vendor else 'missing'}")
    ready &= has_vendor

    hybrid_ready = bool(
        pypdf_ok
        and hybrid_libs_ok
        and tts_ok
        and bool(pdflatex_exe)
        and bool(hybrid_ffmpeg_exe)
        and has_vendor
    )
    print(f"[doctor] model phase: {MODEL_PHASE}")
    print(f"[doctor] required Gemini browser mode: {DEFAULT_BROWSER_UI_MODE}")
    print(
        f"[doctor] hybrid default mode readiness (no docling required): "
        f"{'PASS' if hybrid_ready else 'FAIL'}"
    )
    print(
        f"[doctor] legacy selenium/docling readiness (optional): "
        f"{'PASS' if (ready and legacy_docling_ok) else 'FAIL'}"
    )
    print(f"[doctor] full-pipeline readiness: {'PASS' if ready else 'FAIL'}")
    return bool(hybrid_ready if hybrid_only else ready)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="MicroGen Selenium pipeline for Dell-115")
    p.add_argument("--source-root", type=Path,
                   help=r"PDF tree root (e.g. G:\My Drive\Serway\Serway_8_14; "
                   r"illustration only; required unless MICROGEN_SOURCE_ROOT is set)")
    p.add_argument("--work-root", type=Path,
                   help="Optional isolated staging root; by default stage under each source directory/.microgen_work")
    p.add_argument("--subchapter", help="One or comma-separated subchapters, e.g. 22.1,22.2")
    p.add_argument("--chapter", help="Process all subchapters with source.pdf in chapter, sequentially")
    p.add_argument("--tts-provider", choices=("gemini", "chirp3"), default="gemini")
    p.add_argument("--tts-model", default=DEFAULT_TTS)
    p.add_argument("--tts-voice", default="Kore")
    p.add_argument("--tts-qa-model", default=ACTIVE_LLM_MODEL)
    p.add_argument("--tts-qa-threshold", type=float, default=99.0)
    p.add_argument("--communication-mode", choices=("selenium",),
                   help="Selenium-only; paid API/fallback are forbidden for content")
    p.add_argument("--confirm-paid-tts-qa", action="store_true",
                   help="Approve an alternative paid TTS-QA model for this run; gemini-3.8-flash TTS QA is automatically authorized")
    p.add_argument("--chrome-port", type=int, default=9222)
    p.add_argument("--alternate-gemini-user", metavar="PROFILE_LABEL",
                   help="Use a separate persistent Chrome profile; sign-in is interactive only if needed")
    p.add_argument("--from-stage", choices=STAGES, default="figures")
    p.add_argument("--through-stage", choices=STAGES, default="video")
    p.add_argument("--force-from", choices=STAGES)
    p.add_argument("--confirm-pro", action="store_true", help="Deprecated compatibility flag; browser model selection is now automatic")
    p.add_argument("--dry-run", action="store_true", help="Print plan; do not write files or call Gemini")
    p.add_argument("--doctor", action="store_true", help="Inspect local dependencies")
    p.add_argument(
        "--hybrid",
        action="store_true",
        help="With --doctor, exit 0 when Hybrid Default Mode is ready (no docling required)",
    )
    args = p.parse_args(argv)
    from .paid_api_policy import set_tts_qa_approval_for_run
    set_tts_qa_approval_for_run(args.confirm_paid_tts_qa)
    load_microvid_env()
    # A saved .env value never substitutes for this invocation's explicit flag.
    set_tts_qa_approval_for_run(args.confirm_paid_tts_qa)
    from .communication_policy import resolve_mode
    os.environ["MICROGEN_COMMUNICATION_MODE"] = resolve_mode(args.communication_mode).value
    if args.doctor:
        return 0 if doctor(hybrid_only=args.hybrid) else 2
    if not args.subchapter and not args.chapter:
        p.error("--subchapter or --chapter is required unless --doctor")
    try:
        args.source_root = resolve_source_root(args.source_root, code_root=REPO)
    except (ValueError, NotADirectoryError) as exc:
        p.error(str(exc))
    if args.subchapter and args.chapter:
        p.error("Choose --subchapter or --chapter, not both")
    if args.chapter:
        if not re.fullmatch(r"[0-9]+", args.chapter):
            p.error("--chapter must be numeric, for example 22")
        chapter_path = args.source_root / args.chapter
        if not chapter_path.is_dir():
            p.error(f"Missing chapter directory: {chapter_path}")
        jobs = [p.name for p in chapter_path.iterdir()
                if p.is_dir() and re.fullmatch(r"[0-9]+\.[0-9]+", p.name)
                and (p / "source.pdf").is_file()]
        jobs.sort(key=lambda x: (int(x.split(".")[0]), int(x.split(".")[1])))
        if not jobs:
            p.error(f"No source.pdf subchapters under {chapter_path}")
    else:
        jobs = [x.strip() for x in args.subchapter.split(",") if x.strip()]
    for job in jobs:
        execute(Settings(source_root=args.source_root, work_root=args.work_root,
                         subchapter=job, tts_provider=args.tts_provider,
                         tts_model=args.tts_model, tts_voice=args.tts_voice,
                         tts_qa_model=args.tts_qa_model,
                         tts_qa_threshold=args.tts_qa_threshold,
                         confirm_paid_tts_qa=args.confirm_paid_tts_qa,
                         chrome_port=args.chrome_port, alternate_gemini_user=args.alternate_gemini_user,
                         from_stage=args.from_stage,
                         through_stage=args.through_stage, force_from=args.force_from,
                         confirm_pro=args.confirm_pro, dry_run=args.dry_run))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


