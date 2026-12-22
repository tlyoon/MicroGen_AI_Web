# MicroGen_AI_Web — Hybrid Default Course Generation Contract (22 December 2026)

**Policy ID:** `MICROGEN_HYBRID_COURSE_GENERATION_DEFAULT_V1`  
**Tracked Spec:** `development_specs/hybrid_course_generation_mode_policy_v1.json`  
**Executable Module:** `selenium_pipeline/hybrid_mode_contract.py`  
**Owner Authorization Date:** 2026-12-22

## Binding Default Mode

All subsequent course content generation in `MicroGen_AI_Web` defaults to **Hybrid Mode (`default_generation_mode = "hybrid"`)**, combining:

1. **Blueprint v1/v2 `series` architecture & automated release gate**:
   - Deterministic `series plan -> prepare-parts -> inspect-part -> stage-tts -> live Kore TTS -> strict gemini-3.8-flash TTS fidelity (>= 99.0%) + voice consistency (>= 95.0%) QA -> accept-wavs -> compose-part --scale 2.0 -> package-series -> verify-series -> release-series --scale 2.0 -> verify-release`.
   - `\MGElement{stable.element.id}{...}` hyperlink anchors, synchronized golden-box visual highlighting, clean student slide PDFs, and fail-closed `MICROGEN_AUTOMATED_STUDENT_PUBLICATION_NO_HUMAN_REVIEW_V1` release receipts.
2. **Full pedagogical, figure-layout, and LaTeX-safety rules from `selenium_pipeline/vendor_template_v2/gen_slides_prompt_v23.txt`**:
   - At most 1–2 closely connected main concepts per content frame; split long derivations, worked substitutions, and physical checks across consecutive frames rather than compressing essential steps.
   - Include every source-captioned figure with explicit bounded-box `\includegraphics[width=...,height=...,keepaspectratio]{...}` sizing (never `\IfFileExists`), preserving all panel letters `(a), (b), ...` and using two-column layouts where portrait/tall figures or text density warrant it.
   - Preserve complete worked examples (given, sought, model/equations, intermediate steps, numerical substitution with units, limiting/"What If?" checks), all Pitfall Preventions, Quick Quizzes, Summary, and Review Questions.
   - ASCII-only compilable LaTeX with zero citation/provenance markers.
3. **Full standalone lecture-voice and TTS-safe narration rules from `selenium_pipeline/vendor_template_v2/gen_script_prompt_v10.txt`**:
   - Deliver a self-contained lecture directly to students; never refer to "the textbook", "the source PDF", "the attached document", "Serway says", or page numbers.
   - Explain complete cause-and-effect reasoning rather than reading bullets aloud.
   - Verbalize all mathematics cleanly in natural spoken English with zero LaTeX/symbolic shorthand and zero blocking TTS pronunciation risks.

## Enforcement

- `storyboard_authoring.build_authoring_brief()` automatically injects the rendered hybrid prompt contract into every part's `storyboard_authoring_brief.txt` and `part_slides_instruction.txt`.
- `series_bridge.prepare_authoring_bundle()` records `generation_mode: "hybrid"`, `hybrid_policy_id`, and the SHA-256 digests of `gen_slides_prompt_v23.txt` and `gen_script_prompt_v10.txt` in every `part_authoring_manifest.json`.
- `hybrid_mode_contract.audit_standalone_lecture_voice()` deterministically flags forbidden source-referential phrasing in narration scripts.
- `series_bridge.stage_tts_job()` rejects any narration segment that violates standalone lecture voice alongside blocking TTS pronunciation risks.
