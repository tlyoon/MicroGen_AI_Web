"""Windows-only portable bootstrap, environment auto-discovery, and Microvid home.

Policy ID: MICROGEN_PORTABLE_WINDOWS_MULTI_PC_QUOTA_V1

Standard-library-only module so a freshly git-pulled Windows PC can run:
    python -m selenium_pipeline.windows_bootstrap --ensure
or delegate any MAW command directly into the resolved ``microgen_ai`` Python:
    python -m selenium_pipeline.windows_bootstrap --run selenium_pipeline.hybrid_runner ...

Design invariants:
- Windows is the sole supported runtime platform.
- ``%LOCALAPPDATA%\\Microvid`` (overridable via ``MICROVID_CONFIG_DIR``) is both
  the default credential/auth folder (``.env``, Google API keys, Google Drive /
  YouTube OAuth / ADC JSONs) and the default root for runtime working folders
  (``%LOCALAPPDATA%\\Microvid\\work\\...``).
- Searches the local PC for an existing ``microgen_ai`` Python environment
  (explicit config -> active env -> Conda/Miniforge/Mamba/Anaconda -> Microvid
  venv). Uses it if present; otherwise creates ``microgen_ai`` via Conda/Mamba
  (Python 3.11) when available, falling back to ``python -m venv`` under
  ``%LOCALAPPDATA%\\Microvid\\envs\\microgen_ai``.
- On first launch (or whenever ``requirements-worker.txt`` changes or a required
  module is missing), verifies library completeness inside ``microgen_ai`` and
  automatically installs missing libraries via ``pip install -r requirements-worker.txt``.
- Auto-resolves ``ffmpeg``/``ffprobe`` (PATH, ``MICROVID_FFMPEG``, or bundled
  ``imageio-ffmpeg``) and inspects ``pdflatex`` (MiKTeX) with actionable Windows
  install commands (optional ``--install-system-tools`` via ``winget``).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
from typing import Any, Callable

POLICY_ID = "MICROGEN_PORTABLE_WINDOWS_MULTI_PC_QUOTA_V1"
DEFAULT_ENV_NAME = "microgen_ai"
DEFAULT_CONDA_PYTHON_VERSION = "3.11"
DEFAULT_REQUIREMENTS_FILE = "requirements-worker.txt"

# Canonical import-name checks corresponding to requirements-worker.txt.
REQUIRED_IMPORT_MODULES: tuple[tuple[str, str], ...] = (
    ("fitz", "pymupdf"),
    ("google.genai", "google-genai"),
    ("google.cloud.texttospeech", "google-cloud-texttospeech"),
    ("selenium", "selenium"),
    ("pypdf", "pypdf"),
    ("PIL", "Pillow"),
    ("imageio_ffmpeg", "imageio-ffmpeg"),
    ("contractions", "contractions"),
    ("dotenv", "python-dotenv"),
    ("numpy", "numpy"),
    ("faster_whisper", "faster-whisper"),
    ("jsonschema", "jsonschema"),
)

# Known auth / credential filenames stored in %LOCALAPPDATA%\Microvid
KNOWN_AUTH_FILES: dict[str, tuple[str, ...]] = {
    "env_file": (".env",),
    "google_adc": (
        "application_default_credentials.json",
        "google_cloud_credentials.json",
        "google_adc.json",
        "adc.json",
    ),
    "google_oauth_client": (
        "youtube_client_secret.json",
        "client_secrets.json",
        "client_secret.json",
        "credentials.json",
    ),
    "google_drive_token": (
        "drive-oauth-client.json",
        "drive_token.json",
        "gdrive_token.json",
        "token_drive.json",
    ),
    "youtube_token": ("youtube_token.json", "token_youtube.json", "youtube_credentials.json"),
}


class WindowsBootstrapError(RuntimeError):
    """Fail-closed error during Windows environment or tool bootstrap."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _repo_root(explicit: Path | None = None) -> Path:
    if explicit is not None:
        return Path(explicit).expanduser().resolve()
    return Path(__file__).resolve().parent.parent


def microvid_home(environ: dict[str, str] | None = None) -> Path:
    """Return the per-user Windows Microvid home (%LOCALAPPDATA%\\Microvid)."""
    env = os.environ if environ is None else environ
    custom = env.get("MICROVID_CONFIG_DIR", "").strip()
    if custom:
        return Path(custom).expanduser().resolve()
    local_appdata = env.get("LOCALAPPDATA", "").strip()
    if local_appdata:
        return (Path(local_appdata).expanduser() / "Microvid").resolve()
    return (Path.home() / "AppData" / "Local" / "Microvid").resolve()


def microvid_work_dir(environ: dict[str, str] | None = None, *, create: bool = True) -> Path:
    """Return default working directory root under %LOCALAPPDATA%\\Microvid\\work."""
    env = os.environ if environ is None else environ
    explicit = env.get("MICROGEN_WORK_DIR", "").strip()
    path = Path(explicit).expanduser().resolve() if explicit else (microvid_home(env) / "work")
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def microvid_workspaces_dir(environ: dict[str, str] | None = None, *, create: bool = True) -> Path:
    path = microvid_work_dir(environ, create=create) / "workspaces"
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def microvid_ledgers_dir(environ: dict[str, str] | None = None, *, create: bool = True) -> Path:
    path = microvid_work_dir(environ, create=create) / "ledgers"
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def microvid_finish_queue_dir(environ: dict[str, str] | None = None, *, create: bool = True) -> Path:
    path = microvid_work_dir(environ, create=create) / "finish_queue"
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def microvid_campaigns_dir(environ: dict[str, str] | None = None, *, create: bool = True) -> Path:
    path = microvid_work_dir(environ, create=create) / "campaigns"
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def microvid_venv_dir(
    environ: dict[str, str] | None = None,
    *,
    env_name: str = DEFAULT_ENV_NAME,
) -> Path:
    return microvid_home(environ) / "envs" / env_name


def safe_slug(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", value.strip()).strip("_")
    return cleaned or "work"


def subchapter_workspace_dir(
    source_root: Path,
    subchapter: str,
    *,
    environ: dict[str, str] | None = None,
    create: bool = True,
) -> Path:
    """Return an isolated per-subchapter workspace inside %LOCALAPPDATA%\\Microvid\\work."""
    book = safe_slug(Path(source_root).name)
    sub_slug = safe_slug(subchapter)
    ws = microvid_workspaces_dir(environ, create=create) / f"{book}_{sub_slug}"
    if create:
        ws.mkdir(parents=True, exist_ok=True)
    return ws


def read_microvid_env_settings(environ: dict[str, str] | None = None) -> dict[str, str]:
    """Read key=value settings from %LOCALAPPDATA%\\Microvid\\.env without leaking values."""
    env_file = microvid_home(environ) / ".env"
    parsed: dict[str, str] = {}
    if not env_file.is_file():
        return parsed
    for raw_line in env_file.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key:
            parsed[key] = val
    return parsed


def discover_microvid_auth_files(environ: dict[str, str] | None = None) -> dict[str, Any]:
    """Inspect %LOCALAPPDATA%\\Microvid for auth files without printing any secret values."""
    home = microvid_home(environ)
    env_settings = read_microvid_env_settings(environ)
    env = os.environ if environ is None else environ

    found: dict[str, str | None] = {}
    for category, filenames in KNOWN_AUTH_FILES.items():
        match = None
        for name in filenames:
            candidate = home / name
            if candidate.is_file():
                match = str(candidate)
                break
        found[category] = match

    # Also detect any additional *client_secret*.json / *token*.json / *service_account*.json
    extra_json: list[str] = []
    if home.is_dir():
        known_flat = {n.lower() for names in KNOWN_AUTH_FILES.values() for n in names}
        for p in sorted(home.glob("*.json")):
            if p.name.lower() in known_flat:
                continue
            lname = p.name.lower()
            if any(tok in lname for tok in ("secret", "token", "cred", "oauth", "youtube", "drive", "google")):
                extra_json.append(p.name)

    gemini_key_names = sorted(
        {
            k
            for k in list(env.keys()) + list(env_settings.keys())
            if (k == "GEMINI_API_KEY" or k == "GEMINI_API_KEYS" or k.startswith("GEMINI_API_KEY_"))
            and (env.get(k, "").strip() or env_settings.get(k, "").strip())
        }
    )

    lane_dir = (
        env.get("MICROGEN_GEMINI_LANE_DIR", "").strip()
        or env_settings.get("MICROGEN_GEMINI_LANE_DIR", "").strip()
        or None
    )

    return {
        "microvid_home": str(home),
        "microvid_home_exists": home.is_dir(),
        "default_work_dir": str(microvid_work_dir(environ, create=False)),
        "auth_files": found,
        "additional_auth_json_files": extra_json,
        "gemini_api_key_vars_configured": len(gemini_key_names),
        "gemini_lane_dir": lane_dir,
    }


def _is_env_named(python_exe: Path, env_name: str) -> bool:
    parts = [p.lower() for p in python_exe.resolve().parts]
    target = env_name.lower()
    # Conda: ...\envs\microgen_ai\python.exe ; Venv: ...\microgen_ai\Scripts\python.exe
    if len(parts) >= 2 and parts[-2] == target:
        return True
    if len(parts) >= 3 and parts[-2] == "scripts" and parts[-3] == target:
        return True
    return False


def _candidate_conda_executables(environ: dict[str, str]) -> list[Path]:
    found: list[Path] = []
    seen: set[str] = set()
    for cmd in ("mamba", "conda"):
        w = shutil.which(cmd)
        if w:
            p = Path(w).resolve()
            key = os.path.normcase(str(p))
            if key not in seen:
                seen.add(key)
                found.append(p)

    user_profile = Path(environ.get("USERPROFILE", str(Path.home()))).expanduser()
    local_app = Path(environ.get("LOCALAPPDATA", str(user_profile / "AppData" / "Local"))).expanduser()
    program_data = Path(environ.get("ProgramData", r"C:\ProgramData"))

    for base in (user_profile, local_app, program_data):
        for distro in ("miniforge3", "mambaforge", "miniconda3", "anaconda3"):
            for rel in (
                Path("condabin") / "mamba.bat",
                Path("condabin") / "conda.bat",
                Path("Scripts") / "conda.exe",
            ):
                cand = base / distro / rel
                if cand.is_file():
                    key = os.path.normcase(str(cand.resolve()))
                    if key not in seen:
                        seen.add(key)
                        found.append(cand.resolve())
    return found


def _query_conda_envs(
    conda_exe: Path,
    run_fn: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> list[Path]:
    try:
        proc = run_fn(
            [str(conda_exe), "info", "--envs", "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
        if proc.returncode != 0:
            return []
        payload = json.loads(proc.stdout)
        return [Path(e) for e in payload.get("envs", []) if isinstance(e, str) and e.strip()]
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def _python_in_env_dir(env_dir: Path) -> Path | None:
    for rel in (Path("python.exe"), Path("Scripts") / "python.exe"):
        cand = env_dir / rel
        if cand.is_file():
            return cand.resolve()
    return None


def find_microgen_ai_python(
    *,
    environ: dict[str, str] | None = None,
    current_python: str | Path | None = None,
    env_name: str = DEFAULT_ENV_NAME,
    extra_search_roots: list[Path] | None = None,
    run_fn: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> tuple[Path | None, str]:
    """Search the local Windows PC for an existing ``microgen_ai`` Python interpreter.

    Returns ``(python_path, source_label)`` or ``(None, "not_found")``.
    """
    env = dict(os.environ if environ is None else environ)

    # 1) Explicit MICROGEN_PIPELINE_PYTHON in environment or %LOCALAPPDATA%\Microvid\.env
    env_settings = read_microvid_env_settings(env)
    explicit = env.get("MICROGEN_PIPELINE_PYTHON", "").strip() or env_settings.get(
        "MICROGEN_PIPELINE_PYTHON", ""
    ).strip()
    if explicit:
        p = Path(explicit).expanduser()
        if p.is_file():
            return p.resolve(), "configured_microgen_pipeline_python"

    # 2) Currently active interpreter if already inside an env named microgen_ai
    cur = Path(sys.executable if current_python is None else current_python)
    if cur.is_file() and _is_env_named(cur, env_name):
        return cur.resolve(), "active_microgen_ai_env"

    # 3) Explicit caller search roots (used in isolated tests or custom installs)
    if extra_search_roots:
        for root in extra_search_roots:
            for env_dir in (root / env_name, root / "envs" / env_name):
                py = _python_in_env_dir(env_dir)
                if py is not None:
                    return py, "extra_search_root"

    # 4) Standard Windows Conda / Miniforge / Mamba / Anaconda locations
    user_profile = Path(env.get("USERPROFILE", str(Path.home()))).expanduser()
    local_app = Path(env.get("LOCALAPPDATA", str(user_profile / "AppData" / "Local"))).expanduser()
    program_data = Path(env.get("ProgramData", r"C:\ProgramData"))

    static_env_dirs: list[Path] = [
        microvid_venv_dir(env, env_name=env_name),
        user_profile / ".conda" / "envs" / env_name,
        user_profile / ".venvs" / env_name,
    ]
    for base in (user_profile, local_app, program_data):
        for distro in ("miniforge3", "mambaforge", "miniconda3", "anaconda3"):
            static_env_dirs.append(base / distro / "envs" / env_name)

    for env_dir in static_env_dirs:
        py = _python_in_env_dir(env_dir)
        if py is not None:
            return py, "standard_windows_env_scan"

    # 5) Query conda/mamba registry for non-standard env prefixes
    for conda_exe in _candidate_conda_executables(env):
        for env_dir in _query_conda_envs(conda_exe, run_fn=run_fn):
            if env_dir.name.lower() == env_name.lower():
                py = _python_in_env_dir(env_dir)
                if py is not None:
                    return py, f"conda_env_registry:{conda_exe.name}"

    return None, "not_found"


def ensure_microgen_ai_env(
    *,
    environ: dict[str, str] | None = None,
    current_python: str | Path | None = None,
    env_name: str = DEFAULT_ENV_NAME,
    allow_create: bool = True,
    extra_search_roots: list[Path] | None = None,
    run_fn: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> dict[str, Any]:
    """Find ``microgen_ai`` on the local PC, or create it if missing."""
    env = dict(os.environ if environ is None else environ)
    found, source = find_microgen_ai_python(
        environ=env,
        current_python=current_python,
        env_name=env_name,
        extra_search_roots=extra_search_roots,
        run_fn=run_fn,
    )
    if found is not None:
        return {
            "status": "FOUND_EXISTING",
            "env_name": env_name,
            "python_exe": str(found),
            "source": source,
            "created": False,
        }

    if not allow_create:
        raise WindowsBootstrapError(
            f"Python environment '{env_name}' not found on this Windows PC and creation was disabled."
        )

    # Prefer Conda/Mamba when available; otherwise fall back cleanly to %LOCALAPPDATA%\Microvid\envs\microgen_ai venv
    condas = _candidate_conda_executables(env)
    if condas:
        conda_exe = condas[0]
        proc = run_fn(
            [
                str(conda_exe),
                "create",
                "-y",
                "-n",
                env_name,
                f"python={DEFAULT_CONDA_PYTHON_VERSION}",
                "pip",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=900,
            check=False,
        )
        if proc.returncode == 0:
            created_py, created_src = find_microgen_ai_python(
                environ=env,
                current_python=current_python,
                env_name=env_name,
                extra_search_roots=extra_search_roots,
                run_fn=run_fn,
            )
            if created_py is not None:
                return {
                    "status": "CREATED_CONDA_ENV",
                    "env_name": env_name,
                    "python_exe": str(created_py),
                    "source": f"created_via:{conda_exe.name}:{created_src}",
                    "created": True,
                }

    # Fallback: standard venv inside %LOCALAPPDATA%\Microvid\envs\microgen_ai
    venv_dir = microvid_venv_dir(env, env_name=env_name)
    venv_dir.parent.mkdir(parents=True, exist_ok=True)
    base_py = str(sys.executable if current_python is None else current_python)
    proc = run_fn(
        [base_py, "-m", "venv", str(venv_dir)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
        check=False,
    )
    if proc.returncode != 0:
        raise WindowsBootstrapError(
            f"Failed to create fallback venv at {venv_dir}: {(proc.stderr or proc.stdout)[-1000:]}"
        )
    venv_py = _python_in_env_dir(venv_dir)
    if venv_py is None:
        raise WindowsBootstrapError(f"Fallback venv created at {venv_dir} but python.exe is missing.")
    return {
        "status": "CREATED_MICROVID_VENV",
        "env_name": env_name,
        "python_exe": str(venv_py),
        "source": "created_via:venv",
        "created": True,
    }


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def check_missing_libraries(
    python_exe: Path,
    *,
    required_modules: tuple[tuple[str, str], ...] = REQUIRED_IMPORT_MODULES,
    run_fn: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> list[str]:
    """Return pip package names whose import modules are missing in ``python_exe``."""
    probe_code = (
        "import importlib.util, json, sys\n"
        "def _present(mod):\n"
        "    try:\n"
        "        return importlib.util.find_spec(mod) is not None\n"
        "    except (ModuleNotFoundError, ValueError):\n"
        "        return False\n"
        "mods = json.loads(sys.argv[1])\n"
        "missing = [pkg for mod, pkg in mods if not _present(mod)]\n"
        "print(json.dumps(missing))\n"
    )
    proc = run_fn(
        [str(python_exe), "-c", probe_code, json.dumps(list(required_modules))],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    if proc.returncode != 0:
        raise WindowsBootstrapError(
            f"Failed probing libraries in {python_exe}: {(proc.stderr or proc.stdout)[-800:]}"
        )
    lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    if not lines:
        raise WindowsBootstrapError(f"Empty library probe output from {python_exe}")
    return list(json.loads(lines[-1]))


def ensure_required_libraries(
    python_exe: Path,
    *,
    repo_root: Path | None = None,
    environ: dict[str, str] | None = None,
    auto_install: bool = True,
    requirements_file: str = DEFAULT_REQUIREMENTS_FILE,
    required_modules: tuple[tuple[str, str], ...] = REQUIRED_IMPORT_MODULES,
    run_fn: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> dict[str, Any]:
    """Check library completeness in ``microgen_ai`` and install missing packages on first launch."""
    repo = _repo_root(repo_root)
    req_path = repo / requirements_file
    if not req_path.is_file():
        raise WindowsBootstrapError(f"Missing requirements file: {req_path}")
    req_sha = _file_sha256(req_path)

    missing_before = check_missing_libraries(
        python_exe, required_modules=required_modules, run_fn=run_fn
    )
    installed_now = False
    if missing_before:
        if not auto_install:
            raise WindowsBootstrapError(
                f"Missing required libraries in {python_exe}: {', '.join(missing_before)}. "
                f"Install with: \"{python_exe}\" -m pip install -r \"{req_path}\""
            )
        print(
            f"[windows-bootstrap] Installing missing libraries into {python_exe}: "
            f"{', '.join(missing_before)} (via {req_path.name})...",
            file=sys.stderr,
            flush=True,
        )
        proc = run_fn(
            [str(python_exe), "-m", "pip", "install", "--no-input", "-r", str(req_path)],
            cwd=str(repo),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=1200,
            check=False,
        )
        if proc.returncode != 0:
            raise WindowsBootstrapError(
                f"pip install -r {req_path} failed in {python_exe}:\n"
                f"{(proc.stderr or proc.stdout)[-2000:]}"
            )
        installed_now = True
        missing_after = check_missing_libraries(
            python_exe, required_modules=required_modules, run_fn=run_fn
        )
        if missing_after:
            raise WindowsBootstrapError(
                f"Libraries still missing after pip install in {python_exe}: {', '.join(missing_after)}"
            )
    else:
        missing_after = []

    state_file = microvid_work_dir(environ, create=True) / "bootstrap_state.json"
    state_payload = {
        "policy_id": POLICY_ID,
        "host": socket.gethostname(),
        "updated_utc": _utc_now(),
        "repo_root": str(repo),
        "python_exe": str(python_exe),
        "requirements_file": str(req_path),
        "requirements_sha256": req_sha,
        "installed_now": installed_now,
        "missing_before": missing_before,
        "missing_after": missing_after,
    }
    state_file.write_text(json.dumps(state_payload, indent=2), encoding="utf-8")
    return {
        "status": "LIBRARIES_INSTALLED" if installed_now else "LIBRARIES_COMPLETE",
        "requirements_file": str(req_path),
        "requirements_sha256": req_sha,
        "missing_before": missing_before,
        "missing_after": missing_after,
        "installed_now": installed_now,
        "state_file": str(state_file),
    }


def _find_pdflatex(environ: dict[str, str]) -> str | None:
    on_path = shutil.which("pdflatex")
    if on_path:
        return str(Path(on_path).resolve())
    local_app = Path(environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))).expanduser()
    candidates = [
        local_app / "Programs" / "MiKTeX" / "miktex" / "bin" / "x64" / "pdflatex.exe",
        Path(r"C:\Program Files\MiKTeX\miktex\bin\x64\pdflatex.exe"),
        Path(r"C:\Program Files\MiKTeX 2.9\miktex\bin\x64\pdflatex.exe"),
    ]
    for cand in candidates:
        if cand.is_file():
            return str(cand.resolve())
    return None


def _resolve_ffmpeg(
    python_exe: Path | None,
    environ: dict[str, str],
    run_fn: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> tuple[str | None, str]:
    override = environ.get("MICROVID_FFMPEG", "").strip()
    if override and Path(override).is_file():
        return str(Path(override).resolve()), "env:MICROVID_FFMPEG"
    on_path = shutil.which("ffmpeg")
    if on_path:
        return str(Path(on_path).resolve()), "PATH"
    if python_exe is not None and python_exe.is_file():
        try:
            proc = run_fn(
                [str(python_exe), "-c", "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
            if proc.returncode == 0:
                cand = proc.stdout.strip().splitlines()[-1].strip()
                if cand and Path(cand).is_file():
                    return str(Path(cand).resolve()), "imageio_ffmpeg"
        except (OSError, IndexError, subprocess.SubprocessError):
            pass
    return None, "missing"


def check_windows_system_tools(
    *,
    python_exe: Path | None = None,
    environ: dict[str, str] | None = None,
    install_system_tools: bool = False,
    run_fn: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> dict[str, Any]:
    """Resolve FFmpeg/ffprobe (including imageio-ffmpeg) and MiKTeX pdflatex on Windows."""
    env = dict(os.environ if environ is None else environ)
    ffmpeg_path, ffmpeg_src = _resolve_ffmpeg(python_exe, env, run_fn=run_fn)
    ffprobe_path = shutil.which("ffprobe")
    pdflatex_path = _find_pdflatex(env)

    winget_actions: list[dict[str, Any]] = []
    if install_system_tools and (ffmpeg_path is None or pdflatex_path is None):
        winget = shutil.which("winget")
        if not winget:
            raise WindowsBootstrapError(
                "Requested --install-system-tools, but 'winget' is not available on this Windows PC."
            )
        if ffmpeg_path is None:
            proc = run_fn(
                [winget, "install", "--id", "Gyan.FFmpeg", "-e", "--accept-package-agreements", "--accept-source-agreements"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600, check=False,
            )
            winget_actions.append({"package": "Gyan.FFmpeg", "returncode": proc.returncode})
            ffmpeg_path, ffmpeg_src = _resolve_ffmpeg(python_exe, env, run_fn=run_fn)
        if pdflatex_path is None:
            proc = run_fn(
                [winget, "install", "--id", "MiKTeX.MiKTeX", "-e", "--accept-package-agreements", "--accept-source-agreements"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900, check=False,
            )
            winget_actions.append({"package": "MiKTeX.MiKTeX", "returncode": proc.returncode})
            pdflatex_path = _find_pdflatex(env)

    missing_tools: list[dict[str, str]] = []
    if ffmpeg_path is None:
        missing_tools.append({
            "tool": "ffmpeg",
            "install_hint": "winget install --id Gyan.FFmpeg -e  (or install imageio-ffmpeg in microgen_ai)",
        })
    if pdflatex_path is None:
        missing_tools.append({
            "tool": "pdflatex",
            "install_hint": "winget install --id MiKTeX.MiKTeX -e  (then restart shell)",
        })

    return {
        "status": "SYSTEM_TOOLS_READY" if not missing_tools else "SYSTEM_TOOLS_MISSING",
        "ffmpeg": ffmpeg_path,
        "ffmpeg_source": ffmpeg_src,
        "ffprobe": ffprobe_path,
        "pdflatex": pdflatex_path,
        "missing_tools": missing_tools,
        "winget_actions": winget_actions,
    }


def ensure_ready(
    *,
    repo_root: Path | None = None,
    environ: dict[str, str] | None = None,
    current_python: str | Path | None = None,
    auto_create_env: bool = True,
    auto_install_libs: bool = True,
    install_system_tools: bool = False,
    require_system_tools: bool = False,
    extra_search_roots: list[Path] | None = None,
    run_fn: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> dict[str, Any]:
    """Full first-launch portable Windows readiness check + auto-bootstrap."""
    repo = _repo_root(repo_root)
    env = dict(os.environ if environ is None else environ)
    microvid_home(env).mkdir(parents=True, exist_ok=True)
    microvid_work_dir(env, create=True)
    microvid_workspaces_dir(env, create=True)
    microvid_ledgers_dir(env, create=True)
    microvid_finish_queue_dir(env, create=True)
    microvid_campaigns_dir(env, create=True)

    env_info = ensure_microgen_ai_env(
        environ=env,
        current_python=current_python,
        allow_create=auto_create_env,
        extra_search_roots=extra_search_roots,
        run_fn=run_fn,
    )
    py_exe = Path(env_info["python_exe"])
    lib_info = ensure_required_libraries(
        py_exe,
        repo_root=repo,
        environ=env,
        auto_install=auto_install_libs,
        run_fn=run_fn,
    )
    tools_info = check_windows_system_tools(
        python_exe=py_exe,
        environ=env,
        install_system_tools=install_system_tools,
        run_fn=run_fn,
    )
    if require_system_tools and tools_info["missing_tools"]:
        hints = "; ".join(f"{m['tool']}: {m['install_hint']}" for m in tools_info["missing_tools"])
        raise WindowsBootstrapError(f"Required Windows system tools missing: {hints}")

    auth_info = discover_microvid_auth_files(env)
    return {
        "status": "WINDOWS_BOOTSTRAP_READY" if not tools_info["missing_tools"] else "WINDOWS_BOOTSTRAP_READY_TOOLS_WARNING",
        "policy_id": POLICY_ID,
        "platform": sys.platform,
        "host": socket.gethostname(),
        "repo_root": str(repo),
        "environment": env_info,
        "libraries": lib_info,
        "system_tools": tools_info,
        "microvid": auth_info,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Windows-only portable MAW bootstrapper (microgen_ai + %LOCALAPPDATA%\\Microvid)"
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true", help="Read-only readiness check (no env creation or pip install)")
    group.add_argument("--ensure", action="store_true", help="Find/create microgen_ai, install missing libraries, verify tools & Microvid")
    group.add_argument("--run", metavar="MODULE", help="Bootstrap microgen_ai then run `python -m MODULE [args...]` inside it")
    parser.add_argument("--repo", type=Path, default=None, help="Path to MicroGen_AI_Web repo root")
    parser.add_argument("--install-system-tools", action="store_true", help="Attempt winget install for missing FFmpeg/MiKTeX")
    parser.add_argument("--require-system-tools", action="store_true", help="Exit non-zero if FFmpeg or pdflatex is missing")
    parser.add_argument("module_args", nargs=argparse.REMAINDER, help="Arguments passed through to --run MODULE")
    args = parser.parse_args(argv)

    try:
        if args.check:
            res = ensure_ready(
                repo_root=args.repo,
                auto_create_env=False,
                auto_install_libs=False,
                install_system_tools=False,
                require_system_tools=args.require_system_tools,
            )
            print(json.dumps(res, indent=2))
            return 0

        res = ensure_ready(
            repo_root=args.repo,
            auto_create_env=True,
            auto_install_libs=True,
            install_system_tools=args.install_system_tools,
            require_system_tools=args.require_system_tools,
        )
        if args.ensure:
            print(json.dumps(res, indent=2))
            return 0

        # --run MODULE [args...]
        py_exe = res["environment"]["python_exe"]
        repo = Path(res["repo_root"])
        child_env = dict(os.environ)
        cur_pp = child_env.get("PYTHONPATH", "")
        if str(repo) not in cur_pp.split(os.pathsep):
            child_env["PYTHONPATH"] = f"{repo}{os.pathsep}{cur_pp}" if cur_pp else str(repo)
        child_env.setdefault("MICROGEN_PIPELINE_PYTHON", py_exe)
        child_env.setdefault("MICROGEN_WORK_DIR", str(microvid_work_dir(child_env, create=True)))
        forwarded = list(args.module_args)
        if forwarded and forwarded[0] == "--":
            forwarded = forwarded[1:]
        proc = subprocess.run([py_exe, "-m", args.run, *forwarded], cwd=str(repo), env=child_env)
        return int(proc.returncode)
    except WindowsBootstrapError as exc:
        print(f"[windows-bootstrap] BLOCKED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
