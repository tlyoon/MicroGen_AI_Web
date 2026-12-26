---
name: maw-hybrid-production
description: Run quota-efficient, Windows-portable, N-PC-coordinated Hybrid Default Mode + Two-Tier TTS QA subchapter production using selenium_pipeline.windows_bootstrap and selenium_pipeline.hybrid_runner.
---

# MAW Hybrid Production Workflow (`MICROGEN_PORTABLE_WINDOWS_MULTI_PC_QUOTA_V1`)

Use this skill whenever generating one or more lecture subchapters with MicroGen_AI_Web on any Windows PC (single-PC or N > 2 concurrent PCs).

## 1. First-Launch Portable Bootstrap (Once Per Fresh Sync / PC)

```powershell
.\scripts\Launch-MicroGen.ps1 -EnsureOnly
# or with any Python on PATH:
python -m selenium_pipeline.windows_bootstrap --ensure
```

This finds or creates `microgen_ai`, auto-installs missing packages from `requirements-worker.txt` (including `faster-whisper` for Two-Tier TTS QA), verifies `ffmpeg`/`pdflatex`, and confirms `%LOCALAPPDATA%\Microvid` auth & working directories.

## 2. Arbitrary N-PC Coordination (`N >= 1`, `N > 2`)

- **Check live fleet progress:**
  ```powershell
  python -m selenium_pipeline.hybrid_runner fleet-status --source-root "<BOOK_ROOT>" --chapters "22-27"
  ```
- **Dynamic N-PC mode** (all PCs pull from the same chapter list without colliding):
  ```powershell
  python -m selenium_pipeline.hybrid_runner claim-next --source-root "<BOOK_ROOT>" --chapters "22-27"
  ```
- **Explicit chapter mode** (e.g., PC 1 owns `22-24`, PC 2 owns `25-27`, PC 3 owns `28-30`): simply pass the assigned `--subchapter` to `prepare` — it automatically acquires a cross-PC overlap-guard claim.

## 3. Quota-Stretching 4-Command Subchapter Loop

1. **Prepare** (workspace defaults to `%LOCALAPPDATA%\Microvid\work\workspaces\<book>_<ch>_<sub>`):
   ```powershell
   python -m selenium_pipeline.hybrid_runner prepare --source-root "<BOOK_ROOT>" --subchapter "<SUB>"
   ```
2. **Inspect source & author**:
   - Visually inspect `source.pdf` (`MediaResolution: "medium"`) and read `<workspace>\source_text.txt`.
   - Crop any missing/dirty section figures or tables at 300 DPI into `<workspace>\figures\` (remove spillover PNGs).
   - Write `<workspace>\outline_reviewed.json`, then run:
     ```powershell
     python -m selenium_pipeline.hybrid_runner plan --source-root "<BOOK_ROOT>" --subchapter "<SUB>"
     ```
   - Write `storyboard_authored.json` + `slides.tex` per part following the Hybrid Default Mode contract (Title+Outline on Part 1, seamless Part 2+, atomic 2–6 `\MGElement` steps per content slide, `\MGFigureWithRegions`/`\MGSubRegion` for multi-panel figures/tables, `<= 1220` spoken words/part, zero textbook references, zero blocking TTS risks).
3. **Preflight & Low-Res Visual PDF Check**:
   ```powershell
   python -m selenium_pipeline.hybrid_runner preflight --source-root "<BOOK_ROOT>" --subchapter "<SUB>"
   ```
   - Visually inspect EVERY page of each part's `slides.pdf` with `read_file` (`MediaResolution: "low"`). Fix any clipping/overlap and re-run `preflight` until `PREFLIGHT_OK`.
4. **Finish (Two-Tier TTS QA + Compose + Seek Audit + Release + Publish + Complete Claim)**:
   - **Recommended for long-horizon / quota-safe runs** (hands off immediately to the detached native Python finish worker so authoring continues and deterministic Python finishes even during Antigravity quota halts):
     ```powershell
     python -m selenium_pipeline.hybrid_runner enqueue-finish --source-root "<BOOK_ROOT>" --subchapter "<SUB>"
     # Inspect queue status:
     python -m selenium_pipeline.hybrid_runner finish-status
     ```
   - Or run synchronously in a single turn:
     ```powershell
     python -m selenium_pipeline.hybrid_runner finish --source-root "<BOOK_ROOT>" --subchapter "<SUB>"
     # Add --archive-dir storage_2 if existing outputs should be archived (never touches storage/ or source.pdf)
     ```

## 4. Unattended Quota Auto-Resume Watchdog (Windows Task Scheduler)

```powershell
# Install periodic finish-worker (5m) and provider-free campaign supervisor (10m) tasks (no Admin required):
.\scripts\Watch-MicroGenCampaign.ps1 -Action InstallTask -CampaignId "serway22" -SourceRoot "<BOOK_ROOT>" -Chapters "22-27"
# Check live campaign & finish queue status:
.\scripts\Watch-MicroGenCampaign.ps1 -Action Status -CampaignId "serway22"
# Remove scheduled tasks when done:
.\scripts\Watch-MicroGenCampaign.ps1 -Action UninstallTask -CampaignId "serway22"
```
