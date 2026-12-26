# MicroGen_AI_Web — Portable Windows, Multi-PC, and Quota-Stretching Rule

Apply automatically in every session working inside `MicroGen_AI_Web` (policy `MICROGEN_PORTABLE_WINDOWS_MULTI_PC_QUOTA_V1`):

1. **Windows-First Bootstrap on First Launch:**
   - Always start a fresh PC or newly synced clone with:
     `python -m selenium_pipeline.windows_bootstrap --ensure` (or `.\scripts\Launch-MicroGen.ps1 -EnsureOnly`).
   - Use the resolved `microgen_ai` Python interpreter for all pipeline commands. Never assume a hard-coded username path like `C:\Users\<name>\...`.
   - Assume all auth/credentials (`.env`, API keys, Google Drive / YouTube / ADC JSONs) live in `%LOCALAPPDATA%\Microvid`, and store all working directories/workspaces/ledgers under `%LOCALAPPDATA%\Microvid\work`.
   - Windows is the sole supported runtime and CI platform; do not add Linux-only workarounds.

2. **Stretch Antigravity Quota Automatically:**
   - NEVER burn 15–25 separate shell turns calling `series status`, `plan`, `prepare-parts`, `pdflatex`, `inspect-part`, `stage-tts`, `tts`, `tts_fidelity`, `accept-wavs`, `compose-part`, `package-series`, `release-series`, and publish one by one.
   - ALWAYS use the consolidated 4-command runner `python -m selenium_pipeline.hybrid_runner` (`prepare` -> `plan` -> `preflight` -> `finish`), which enforces:
     - `PRECISE_ATOMIC_HIGHLIGHTING`, standalone voice, natural transitions, `0` blocking TTS risks, and the `<= 1280` spoken-word Kore pacing guard during `preflight`,
     - **Two-Tier TTS Fidelity QA** (`--qa-mode two_tier`, `faster-whisper` `small.en` + `7.5%` `gemini-3.8-flash` `thinking_level=low`), automatic speech-window `pause_after_ms` selection, `100%` midpoint MP4 seek audit, `release-series`, and SHA-256 Drive publishing during `finish`.
   - When visually inspecting compiled `slides.pdf` decks via `read_file`, use `MediaResolution: "low"` (use `"medium"` only for `source.pdf` pages or detailed figure crops).
   - Cap parallel subagents at **2–3 concurrent subchapters per Antigravity account** to avoid wasting partial in-flight work on 5-hour quota pauses.
   - Remind the user to run `/compact` if a long multi-chapter coordinator conversation grows large.

3. **Arbitrary N-PC (`N > 2`) Safe Coordination:**
   - Keep each PC's git clone local (e.g. `C:\Projects\MicroGen_AI_Web`) and workspaces inside `%LOCALAPPDATA%\Microvid\work\workspaces\`.
   - For multi-PC runs, use `hybrid_runner fleet-status`, `hybrid_runner claim-next --chapters ...`, or explicit `--chapters` with default claim acquisition (`prepare` / `finish`) so `N` concurrent PCs never collide on the same subchapter.
   - Never modify `source.pdf` or touch any pre-existing `storage/` folder.

4. **Decoupled Finish Worker & Quota Auto-Resume:**
   - For multi-subchapter or long-horizon runs, prefer `hybrid_runner enqueue-finish` after visual PDF inspection so TTS, Two-Tier QA, FFmpeg, release verification, and Drive publishing run in the detached Python worker (`%LOCALAPPDATA%\Microvid\work\finish_queue\`) uninterrupted by 5-hour, daily, or weekly Antigravity quota halts.
   - Use `scripts/Watch-MicroGenCampaign.ps1 -Action InstallTask` on Windows to keep both the detached finish worker and the provider-free `antigravity_campaign_supervisor` scheduled cleanly with zero LLM quota consumed while waiting for quota resets.
