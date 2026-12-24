# MicroGen_AI_Web — Hybrid Default Course Generation Contract

**Policy ID:** `MICROGEN_HYBRID_COURSE_GENERATION_DEFAULT_V1`  
**Tracked Spec:** `development_specs/hybrid_course_generation_mode_policy_v1.json`  
**Executable Module:** `selenium_pipeline/hybrid_mode_contract.py`  
**Owner Authorization Date:** 2026-12-22 (Reconciled Merged Prompt Contract: 2026-12-24)

## Binding Default Mode

All subsequent course content generation in `MicroGen_AI_Web` defaults to **Hybrid Mode (`default_generation_mode = "hybrid"`)**, combining the Blueprint v1/v2 `series` architecture with the reconciled pedagogical, figure-layout, LaTeX-safety, and standalone spoken-lecture rules of `gen_slides_prompt_v23.txt` and `gen_script_prompt_v10.txt`.

### Video Length Budget

- **Maximum video duration per part:** approximately **10 minutes** (`max_video_duration_s = 600`, `target_video_duration_s = 510`, `absolute_final_cap_s = 630`).
- Long subchapters are planned top-down into coherent parts (`lesson_planner.py`) so every part fits cleanly inside the 10-minute cap without accelerating speech or splitting an MP4 post-hoc.

### Conflict Resolution — Binding Hybrid-Only Overrides (Items 1, 2, 5, 6)

For the following four areas where legacy Selenium prompts (`v23`/`v10`) conflict with the Hybrid synchronized highlight architecture, **Hybrid Mode rules apply exclusively** (conflicting Selenium clauses are stripped and never injected into Hybrid briefs):

1. **Item 1 — Beamer Preamble, Aspect Ratio & `\MGElement` Anchors (Hybrid Only):**
   - Use 16:9 widescreen Beamer (`\documentclass[aspectratio=169,10.5pt]{beamer}`), `\usetheme{Madrid}`, `lightblue` `RGB(173,216,230)` frametitle with black text, empty footline, `\usepackage{hyperref}`, `\hypersetup{pdfborder={0 0 0}, hidelinks}`, and `\newcommand{\MGElement}[2]{\href{microgen-element:#1}{#2}}`.
   - Do **not** use the legacy Selenium 4:3 / no-`hyperref` preamble lock.
2. **Item 2 — Output Container Format (Hybrid Only):**
   - Storyboard authoring outputs one raw JSON object conforming to `schemas/storyboard.schema.json` (`slides[]` + `narration_segments[]`).
   - Slide authoring outputs raw ASCII Beamer `.tex` with unique `\MGElement{stable.element.id}{...}` anchors.
   - `script.txt` (`**Slide N [.. sec]:`) is generated deterministically from `storyboard.json` at `stage-tts` via `make_tts_script()`.
3. **Item 5 — Atomic Step-Level Narration Granularity (Hybrid Only):**
   - Author atomic step-level `\MGElement` / `\MGSubRegion` narration segments (`2–6` focused segments per multi-step content/outline/summary/review slide, typically `8–25 s` and `1–2` sentences each; `1` segment only on Title Slide) so synchronized amber boxes step precisely bullet-by-bullet and equation-by-equation rather than holding static for 40–60 s.
4. **Item 6 — Figure Wrapper & Sub-Region Spotlight Syntax (Hybrid Only):**
   - Wrap every included figure as `\MGElement{stable.element.id}{\includegraphics[width=...,height=...,keepaspectratio]{figures/...}}` inside `\begin{center}...\end{center}` or a `\column{...}` block of `\begin{columns}...\end{columns}`.
   - For multi-panel figures or multi-geometry tables (e.g., Table 10.2), use `\MGFigureWithRegions{...}{\MGSubRegion{id}{x}{y}{w}{h}...}` (or `pdf_element_geometry.extract_element_geometry(..., subregions=...)`) to spotlight each sub-diagram/row individually as it is narrated.
   - Never use floating `\begin{figure}...\end{figure}` and never hide missing figures with `\IfFileExists`.

### Precise Synchronized Highlighting & Seekable Video Playback

- **Seekable IDR keyframes (`<= 2.0 s`):** `highlight_video_preview.compose_highlight_preview()` subdivides static intervals longer than `2.0 s` into `<= 2.0 s` IDR keyframes (`-g 1`) while keeping exact WAV-derived highlight transition boundaries, ensuring accurate instant scrubbing in Google Drive, browsers, VLC, and FFmpeg without snapping to unhighlighted pause frames.
- **Smooth same-slide transitions & neighbor-aware border clearance:** `accept_legacy_tts_batch()` defaults to `same_slide_pause_ms = 0` between consecutive elements on the same slide (eliminating the `150 ms` blink-off flash) while keeping `pause_after_ms = 150` on slide-to-slide transitions; `highlight_frames.emphasize_source_rectangles()` clamps outer highlight borders against adjacent stacked elements so amber outlines never collide with neighboring headings.

### Reconciled Merged Rules (Selenium `v23` + `v10` Merged into Hybrid)

1. **Part 1 Opening Structure (`Part 1 of 1` and `Part 1 of N`) — per Selenium `v23` + `v10`:**
   - **Slide 1 (Title Slide):** `\begin{frame}\titlepage\end{frame}` with `\MGElement` anchor and clean title-only narration (no mechanical recitation of concept headers, no invented course codes or greetings).
   - **Slide 2 (Outline Slide):** `\begin{frame}{Outline}` with `\textbf{Key Topics Covered:}` and itemized topics, narrated naturally like an instructor introducing the roadmap of ideas.
2. **Subsequent Part Openings (`Part i of N`, `i > 1`) — per Hybrid Continuity:**
   - Continue seamlessly from `Part i-1 of N` without restarting a redundant Title + Outline sequence. Open Slide 1 with a concise, natural 1–2 sentence instructor recap bridging into Part `i`.
3. **Closing Slide Structure:**
   - **Intermediate parts (`i < N`):** end with ONE concise `Summary & Transition` slide (3–5 bullets) narrated with a natural instructor bridge motivating `Part i+1`.
   - **Final part (`i == N`, including `Part 1 of 1`):** end with ONE concise `Summary` slide followed by ONE `Review Questions` slide containing two thoughtful review questions tied directly to the covered source content (per `v23`).
4. **Natural Lecturer Voice & Anti-Parrot Contract:**
   - Deliver a fully self-contained standalone lecture; never refer to "the textbook", "the source PDF", "the attached document", "Serway says", or page numbers.
   - **Mechanical header-parroting is forbidden fail-closed** (e.g., `"Part 1 of 2 concludes with <Header>. Next, Part 2 of 2: <Header>."`, `"Previously: <Header>. Today: <Header>."`, or `"Part 1 of 2: <Header A> — <Header B>."`).
5. **Full `v23` Slide Pedagogy, Bounded-Box Figure Sizing & LaTeX Safety:**
   - Preserve PNG dimension heuristics, bounded-box `width=...,height=...,keepaspectratio` sizing, aspect-ratio two-column rules, all panel letters `(a), (b), ...`, `1–2` main concepts per content frame, complete worked examples with units and physical checks, Pitfall Preventions, Quick Quizzes, ASCII-only math/environment safety, and zero citation/provenance markers.
6. **Full `v10` Math Verbalization & TTS-Safe Narration:**
   - Verbalize every equation in plain spoken English with zero LaTeX/symbolic shorthand, zero ambiguous dotted abbreviations or unexplained single-letter variables, complete cause-and-effect explanations, and zero blocking TTS pronunciation risks.

## Enforcement

- `hybrid_mode_contract.render_reconciled_slides_prompt_rules()` and `render_reconciled_narration_prompt_rules()` programmatically extract and merge the non-conflicting sections of `gen_slides_prompt_v23.txt` and `gen_script_prompt_v10.txt` while enforcing Hybrid-only overrides for Items 1, 2, 5, and 6.
- `storyboard_authoring.build_authoring_brief()` and `series_bridge.prepare_authoring_bundle()` inject the reconciled contract into every part's `storyboard_authoring_brief.txt` and `part_slides_instruction.txt`, and record `generation_mode: "hybrid"`, `hybrid_policy_id`, `max_video_duration_s: 600`, and both prompt SHA-256 digests in `part_authoring_manifest.json`.
- `storyboard_gate.inspect_storyboard()` enforces Part 1 Slide 2 `Outline` structure, natural non-parrot openings/transitions/closings, and the 600-second (~10-minute) duration cap.
- `hybrid_mode_contract.audit_standalone_lecture_voice()` and `audit_natural_lecture_transitions()` run fail-closed in `series_bridge.stage_tts_job()` alongside `script_tts_risk.analyze_script_text()`.
