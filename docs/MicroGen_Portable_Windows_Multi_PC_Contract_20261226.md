# MicroGen_AI_Web — Portable Windows, Arbitrary N-PC, and Quota-Stretching Contract (26 December 2026)

**Policy ID:** `MICROGEN_PORTABLE_WINDOWS_MULTI_PC_QUOTA_V1`  
**Tracked Spec:** `development_specs/portable_multi_pc_quota_policy_v1.json`  
**Executable Modules:** `selenium_pipeline/windows_bootstrap.py`, `selenium_pipeline/multi_pc_coordinator.py`, `selenium_pipeline/hybrid_runner.py`, `scripts/Launch-MicroGen.ps1`  
**Agent Rules & Skills:** `.agents/rules/maw-portable-quota-and-multipc.md`, `.agents/skills/maw-hybrid-production/SKILL.md`

## 1. Windows-Only PC-Independent Design

- Windows (`win32`) is the sole supported runtime and CI platform; Linux CI compliance is not required.
- Any freshly `git clone` / `git pull` Windows machine becomes ready on first launch via:
  ```powershell
  python -m selenium_pipeline.windows_bootstrap --ensure
  # or:
  .\scripts\Launch-MicroGen.ps1 -EnsureOnly
  ```
- **Environment auto-discovery & creation (`microgen_ai`):**
  1. Checks `MICROGEN_PIPELINE_PYTHON` (env var or `%LOCALAPPDATA%\Microvid\.env`), then active `microgen_ai` interpreter, then standard Windows Conda/Miniforge/Mamba/Anaconda and `%LOCALAPPDATA%\Microvid\envs\microgen_ai` locations, then `conda`/`mamba info --envs --json`.
  2. Uses any existing `microgen_ai` environment automatically.
  3. If absent, creates `microgen_ai` via Conda/Mamba (`python=3.11`) when installed, or falls back cleanly to `python -m venv %LOCALAPPDATA%\Microvid\envs\microgen_ai`.
- **Automatic first-launch library completeness check:**
  - Probes all required MAW libraries (`pymupdf`, `google-genai`, `google-cloud-texttospeech`, `selenium`, `pypdf`, `Pillow`, `imageio-ffmpeg`, `contractions`, `python-dotenv`, `numpy`, `faster-whisper`, `jsonschema`) inside `microgen_ai`.
  - Automatically installs any missing packages from `requirements-worker.txt` and records a SHA-256 stamp in `%LOCALAPPDATA%\Microvid\work\bootstrap_state.json`.
- **System tools (`ffmpeg` / `pdflatex`):**
  - Auto-resolves `ffmpeg` from `MICROVID_FFMPEG`, `PATH`, or bundled `imageio-ffmpeg`.
  - Verifies `pdflatex` (MiKTeX) with clear actionable `winget` commands (and optional `--install-system-tools` flag to avoid surprise Windows UAC dialogs during headless runs).

## 2. `%LOCALAPPDATA%\Microvid` Unified Auth & Working Directory

- **Credentials & Auth Root (`%LOCALAPPDATA%\Microvid`):** Default location for `.env`, Gemini API keys, Google Cloud ADC JSON, Google Drive OAuth tokens, and YouTube credentials.
- **Default Working Directory (`%LOCALAPPDATA%\Microvid\work`):** All runtime artifacts created by MAW (`workspaces/<book>_<ch>_<sub>`, `ledgers/`, `bootstrap_state.json`, local temp files) default to `%LOCALAPPDATA%\Microvid\work` so no scratch folders are scattered across `C:\` or synced onto Google Drive.

## 3. Arbitrary N-PC (`N > 2`) Concurrent Course Generation

`selenium_pipeline.multi_pc_coordinator` supports any number of simultaneous Windows PCs (`N = 1, 2, 3, 5, ...`) in **two interoperable modes**:

1. **Explicit Chapter Assignment (with overlap safety guard):**
   - PC 1 runs `--chapters 22-24`, PC 2 runs `--chapters 25-27`, PC 3 runs `--chapters 28-30`, etc.
   - `hybrid_runner prepare` acquires a per-subchapter claim before starting, aborting cleanly if two operators accidentally assign overlapping chapters.
2. **Dynamic Shared Fleet Queue:**
   - All `N` PCs target the same `--source-root` and `--chapters 22-30` and invoke `hybrid_runner claim-next`.
   - Each claim uses a unique host-stamped JSON file under the shared coordination directory (`<MICROGEN_GEMINI_LANE_DIR>\..\subchapter_claims\active\`) with a two-phase settle window + deterministic `(created_utc, host, pid, token)` tie-break, periodic heartbeat refresh, and automatic stale-lease recovery after `lease_ttl_s` (`1800 s`) if a PC crashes.
   - Verified completed subchapters (`student_release_receipt.json`) are skipped automatically across the entire fleet.

## 4. Automatic Antigravity Quota Stretching

Every future Antigravity session working in MAW follows `.agents/rules/maw-portable-quota-and-multipc.md`:
- Runs `windows_bootstrap --ensure` once per fresh sync.
- Uses the 4-command consolidated `python -m selenium_pipeline.hybrid_runner` (`prepare` -> `plan` -> `preflight` -> `finish`) instead of 15–25 individual CLI turns per subchapter.
- Enforces the `1280`-word Kore pacing guard in `preflight`, uses **Two-Tier TTS QA** (`faster-whisper` + `7.5%` `gemini-3.8-flash` `low` thinking) and automatic speech-window `pause_after_ms` selection in `finish`.
- Uses `MediaResolution: "low"` for compiled slide PDF inspection and caps parallel subagents at `2–3` per Antigravity account.
