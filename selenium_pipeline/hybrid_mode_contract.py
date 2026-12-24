"""Executable Hybrid Default Course Generation Mode contract.

Owner-authorized default course generation mode (22 December 2026, prompt
reconciliation updated 24 December 2026):
combines the Blueprint v1/v2 ``series`` orchestrator (``\\MGElement``
synchronized highlight anchors, clean 16:9 student PDFs, ~10-minute max video
duration, and automated ``lecture_release_gate`` verification) with the
reconciled pedagogical, bounded-box figure-layout, LaTeX-safety, and standalone
spoken-lecture rules of ``gen_slides_prompt_v23.txt`` and
``gen_script_prompt_v10.txt``.

Binding conflict-resolution rules (owner-approved):
- Items 1, 2, 5, 6 follow HYBRID MODE ONLY (never Selenium):
  1. 16:9 Beamer preamble with ``hyperref`` + ``\\MGElement`` anchors (not 4:3).
  2. Output containers: joint JSON storyboard -> ASCII Beamer ``.tex`` ->
     deterministic ``script.txt`` via ``make_tts_script()``.
  5. Narration granularity: 1-3 focused ``\\MGElement``-linked segments per
     content slide (not 1 monolithic block per slide).
  6. Figure wrapper: ``\\MGElement{element_id}{\\includegraphics[...]{...}}``
     inside ``\\begin{center}`` or ``\\begin{columns}`` (never floating
     ``\\begin{figure}`` and never ``\\IfFileExists``).
- Items 3, 4, 7 follow the reconciled Hybrid + Selenium contract:
  3. Part 1 of 1 and Part 1 of N: Slide 1 = Title Slide (Selenium v23 title
     page, clean title-only narration per v10) and Slide 2 = Outline Slide
     (Selenium v23 Outline frame, natural instructor roadmap narration).
     Part i of N (i > 1): seamless continuation from Part i-1 following Hybrid
     continuity (no redundant Title + Outline restart).
  4. Natural, instructor-like openings, transitions, and closings with
     fail-closed blocking of mechanical header-parroting templates.
  7. Intermediate parts (i < N) close with a concise Summary & Transition
     slide; final parts (i == N, including 1 of 1) close with Summary followed
     by Review Questions (2 thoughtful questions per v23).
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from typing import Any

DEFAULT_COURSE_GENERATION_MODE = "hybrid"
EXPECTED_POLICY_ID = "MICROGEN_HYBRID_COURSE_GENERATION_DEFAULT_V1"
DEFAULT_MAX_VIDEO_DURATION_S = 600
DEFAULT_TARGET_VIDEO_DURATION_S = 510
REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_HYBRID_POLICY_PATH = (
    REPO_ROOT / "development_specs" / "hybrid_course_generation_mode_policy_v1.json"
)

_EXPECTED_HYBRID_ONLY_OVERRIDES = {
    "item_1_beamer_preamble_and_aspect_ratio": "hybrid_only_16_9_mgelement_preamble",
    "item_2_output_container_format": "hybrid_only_storyboard_json_and_mgelement_beamer_tex",
    "item_5_narration_granularity": "hybrid_only_atomic_mgelement_segments_per_slide",
    "item_6_figure_wrapper_syntax": "hybrid_only_mgelement_includegraphics_no_floating_figure",
}

_FORBIDDEN_SOURCE_VOICE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("textbook_reference", re.compile(r"\b(?:the\s+textbook\s+(?:says|states|shows|explains|points\s+out|gives|notes)|according\s+to\s+the\s+textbook|in\s+the\s+textbook)\b", re.IGNORECASE)),
    ("book_meta_reference", re.compile(r"\b(?:the\s+book\s+(?:states|says|explains|shows)|as\s+described\s+in\s+the\s+book|according\s+to\s+the\s+book)\b", re.IGNORECASE)),
    ("source_pdf_reference", re.compile(r"\b(?:the\s+source\s+pdf|source\.pdf|the\s+attached\s+(?:document|pdf)|the\s+printed\s+figure)\b", re.IGNORECASE)),
    ("author_meta_reference", re.compile(r"\b(?:the\s+author\s+states|serway\s+(?:says|states|shows|explains))\b", re.IGNORECASE)),
    ("page_number_reference", re.compile(r"\bon\s+page\s+\d+\b", re.IGNORECASE)),
)

_FORBIDDEN_MECHANICAL_PARROT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "mechanical_part_concludes_next_parrot",
        re.compile(
            r"\bPart\s+\d+\s+of\s+\d+\s+concludes\s+with\b.{0,180}\bNext,\s*Part\s+\d+\s+of\s+\d+\s*:",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
    (
        "mechanical_previously_today_parrot",
        re.compile(
            r"\bPreviously\s*:.{1,180}\bToday\s*:",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
    (
        "mechanical_part_header_range_parrot",
        re.compile(
            r"\bPart\s+\d+\s+of\s+\d+\s*:\s*[^\n.]{3,140}\s+(?:—|--|through)\s+[^\n.]{3,140}",
            re.IGNORECASE,
        ),
    ),
)


class HybridContractError(ValueError):
    """Fail-closed error when the hybrid generation policy or prompts are invalid."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise HybridContractError(message)


def _sha256_file(path: Path) -> str:
    _require(
        path.is_file() and not path.is_symlink() and path.stat().st_size > 0,
        f"Missing, symlinked, or empty contract file: {path}",
    )
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _extract_section(text: str, start_marker: str, end_marker: str | None = None, *, label: str) -> str:
    """Extract a verbatim non-conflicting section from a pinned prompt file."""
    start = text.find(start_marker)
    _require(start != -1, f"Missing expected section start {start_marker!r} in {label}")
    if end_marker is None:
        return text[start:].strip()
    end = text.find(end_marker, start + len(start_marker))
    _require(end != -1, f"Missing expected section end {end_marker!r} in {label}")
    return text[start:end].strip()


def load_hybrid_mode_policy(
    *,
    policy_path: Path | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Load and validate the hybrid default generation policy and pinned prompt sources."""
    root = (repo_root or REPO_ROOT).resolve()
    path = (policy_path or (root / "development_specs" / "hybrid_course_generation_mode_policy_v1.json")).resolve()
    _require(
        path.is_file() and not path.is_symlink() and path.stat().st_size <= 200_000,
        f"Missing, symlinked, or oversized hybrid policy file: {path}",
    )
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise HybridContractError(f"Invalid JSON in hybrid policy {path}: {exc}") from exc

    _require(isinstance(raw, dict), "Hybrid policy must be a JSON object")
    _require(raw.get("schema_version") == 1, "Hybrid policy schema_version must be 1")
    _require(
        raw.get("policy_id") == EXPECTED_POLICY_ID,
        f"Unexpected hybrid policy_id: {raw.get('policy_id')!r}",
    )
    _require(
        raw.get("default_generation_mode") == DEFAULT_COURSE_GENERATION_MODE,
        f"Hybrid policy default_generation_mode must be {DEFAULT_COURSE_GENERATION_MODE!r}",
    )

    length_policy = raw.get("video_length_policy")
    _require(isinstance(length_policy, dict), "Hybrid policy missing video_length_policy")
    max_dur = length_policy.get("max_video_duration_s")
    target_dur = length_policy.get("target_video_duration_s")
    abs_cap = length_policy.get("absolute_final_cap_s")
    _require(
        type(max_dur) in (int, float) and max_dur == DEFAULT_MAX_VIDEO_DURATION_S,
        f"Hybrid policy max_video_duration_s must be {DEFAULT_MAX_VIDEO_DURATION_S} (~10 min)",
    )
    _require(
        type(target_dur) in (int, float) and 0 < target_dur <= max_dur
        and type(abs_cap) in (int, float) and max_dur <= abs_cap <= 630,
        "Hybrid policy video_length_policy bounds are invalid",
    )

    overrides = raw.get("hybrid_only_overrides")
    _require(
        isinstance(overrides, dict) and overrides == _EXPECTED_HYBRID_ONLY_OVERRIDES,
        "Hybrid policy hybrid_only_overrides must enforce Hybrid-only rules for items 1, 2, 5, and 6",
    )

    hp = raw.get("highlight_precision_policy")
    _require(isinstance(hp, dict), "Hybrid policy missing highlight_precision_policy")
    _require(
        type(hp.get("target_segments_per_content_slide_min")) is int
        and type(hp.get("target_segments_per_content_slide_max")) is int
        and 2 <= hp["target_segments_per_content_slide_min"] <= hp["target_segments_per_content_slide_max"] <= 12
        and type(hp.get("max_recommended_segment_duration_s")) in (int, float)
        and 5 <= hp["max_recommended_segment_duration_s"] <= 40
        and type(hp.get("min_vertical_gap_between_stacked_elements_pt")) in (int, float)
        and hp["min_vertical_gap_between_stacked_elements_pt"] >= 4.0
        and type(hp.get("same_slide_inter_segment_pause_ms")) is int
        and 0 <= hp["same_slide_inter_segment_pause_ms"] <= 50
        and type(hp.get("slide_transition_pause_ms")) is int
        and 80 <= hp["slide_transition_pause_ms"] <= 500
        and type(hp.get("max_seek_keyframe_interval_s")) in (int, float)
        and 0.5 <= hp["max_seek_keyframe_interval_s"] <= 5.0
        and hp.get("support_figure_subregion_spotlights") is True,
        "Hybrid policy highlight_precision_policy bounds are invalid",
    )

    prompts = raw.get("prompt_contracts")
    _require(isinstance(prompts, dict), "Hybrid policy missing prompt_contracts")
    slides_rel = prompts.get("slides_prompt")
    narration_rel = prompts.get("narration_prompt")
    _require(
        isinstance(slides_rel, str) and slides_rel.strip()
        and isinstance(narration_rel, str) and narration_rel.strip(),
        "Hybrid policy must declare non-empty slides_prompt and narration_prompt paths",
    )
    slides_path = (root / slides_rel).resolve()
    narration_path = (root / narration_rel).resolve()
    _require(slides_path.is_relative_to(root), "slides_prompt escapes repo root")
    _require(narration_path.is_relative_to(root), "narration_prompt escapes repo root")

    slides_sha = _sha256_file(slides_path)
    narration_sha = _sha256_file(narration_path)

    return {
        **raw,
        "resolved_prompts": {
            "slides_prompt_path": slides_rel,
            "slides_prompt_sha256": slides_sha,
            "narration_prompt_path": narration_rel,
            "narration_prompt_sha256": narration_sha,
        },
    }


def _part_structure_guidance(*, part_index: int, part_count: int) -> str:
    _require(
        isinstance(part_index, int) and isinstance(part_count, int)
        and 1 <= part_index <= part_count,
        f"Invalid part index/count: {part_index} of {part_count}",
    )
    lines = [
        f"PART STRUCTURE & CONTINUITY CONTRACT (Part {part_index} of {part_count}):",
    ]
    if part_index == 1:
        lines.extend([
            "- Slide 1 (Title Slide -- per Selenium v23 + v10): render the Beamer title slide "
            "(\\begin{frame}\\titlepage\\end{frame} with a unique \\MGElement anchor on the title block). "
            "Slide 1 narration MUST be clean title-only speech (e.g., the exact subchapter title"
            + (f", Part 1 of {part_count}" if part_count > 1 else ", Part 1 of 1")
            + "). Do NOT recite concept headers mechanically, and do NOT add invented course codes, "
            "lecturer names, or filler greetings.",
            "- Slide 2 (Outline Slide -- per Selenium v23): render \\begin{frame}{Outline} with "
            "\\textbf{Key Topics Covered:} and a concise itemized roadmap of the concepts taught. "
            "Narrate Slide 2 like a skilled instructor introducing the flow and big picture of the "
            "lecture in natural connected prose -- NEVER parrot raw slide headers as a robotic list.",
        ])
    else:
        lines.extend([
            f"- Slide 1 (Seamless Continuation Opening -- per Hybrid continuity): Part {part_index} of "
            f"{part_count} continues seamlessly from Part {part_index - 1} of {part_count}. "
            "Do NOT restart with a redundant Title Slide + Outline Slide. Open directly with a "
            f"concise Part {part_index} of {part_count} continuation frame and a natural 1-2 sentence "
            f"lecturer recap bridging what was just established in Part {part_index - 1} into the "
            "new physical ideas of this part.",
        ])

    if part_index < part_count:
        lines.append(
            f"- Closing Slide (Intermediate Part {part_index} of {part_count}): end with ONE concise "
            f"Summary & Transition frame (3-5 crisp takeaways for Part {part_index}) and narrate a "
            f"natural, instructor-like handoff motivating what comes next in Part {part_index + 1} of "
            f"{part_count}. NEVER mechanically recite the raw slide headers of Part {part_index + 1} "
            "(forbidden template: 'Part 1 of 2 concludes with <Header>. Next, Part 2 of 2: <Header>.')."
        )
    else:
        lines.append(
            f"- Closing Slides (Final Part {part_index} of {part_count}): end with ONE concise "
            "Summary frame (3-5 bullets synthesizing the full topic) FOLLOWED BY ONE Review Questions "
            "frame with two thoughtful review questions tied directly to the covered source content "
            "(per Selenium v23). Narrate both closing slides with a natural lecture wrap-up."
        )
    return "\n".join(lines)


def render_reconciled_slides_prompt_rules(
    *,
    part_index: int = 1,
    part_count: int = 1,
    policy_path: Path | None = None,
    repo_root: Path | None = None,
) -> str:
    """Render the reconciled Hybrid + Selenium v23 slide generation rules.

    Hybrid-only rules strictly override Selenium v23 on Items 1, 2, 5, and 6
    (16:9 \\MGElement Beamer preamble, Hybrid output container protocol,
    multi-segment highlighting, and \\MGElement{\\includegraphics} wrapper
    without floating \\begin{figure}). All non-conflicting v23 pedagogy,
    figure-sizing, layout, content-isolation, and LaTeX-safety sections are
    preserved in full.
    """
    root = (repo_root or REPO_ROOT).resolve()
    policy = load_hybrid_mode_policy(policy_path=policy_path, repo_root=root)
    slides_path = (root / policy["resolved_prompts"]["slides_prompt_path"]).resolve()
    raw_v23 = slides_path.read_text(encoding="utf-8")

    figure_rules = _extract_section(
        raw_v23,
        "Mandatory source-captioned original figures:",
        "Figure placement rule:",
        label="gen_slides_prompt_v23.txt",
    )
    two_col_rules = _extract_section(
        raw_v23,
        "Two-column layout rule:",
        "======================================================================\nCRITICAL LATEX OUTPUT SAFETY",
        label="gen_slides_prompt_v23.txt",
    )
    two_col_rules = two_col_rules.replace(
        r"\includegraphics[width=\linewidth,height=0.52\textheight,keepaspectratio]{filename.png}",
        r"\MGElement{stable.element.id}{\includegraphics[width=\linewidth,height=0.52\textheight,keepaspectratio]{figures/filename.png}}",
    )
    reserved_and_math = _extract_section(
        raw_v23,
        "Reserved character rules for normal text:",
        "======================================================================\n\nPhase 0",
        label="gen_slides_prompt_v23.txt",
    )
    phase_0_to_1b = _extract_section(
        raw_v23,
        "Phase 0 - Preflight and Safety Rails",
        "======================================================================\n\nPhase 2 - LaTeX Beamer",
        label="gen_slides_prompt_v23.txt",
    )
    density_and_quality = _extract_section(
        raw_v23,
        "Content Density Rules",
        "======================================================================\nNON-NEGOTIABLE DEFAULT LATEX PRESENTATION CONTRACT",
        label="gen_slides_prompt_v23.txt",
    )
    equations_and_audit = _extract_section(
        raw_v23,
        "Equations\n- Default to unnumbered equations",
        "======================================================================\n\nOUTPUT PROTOCOL",
        label="gen_slides_prompt_v23.txt",
    )
    if part_index < part_count:
        equations_and_audit = re.sub(
            r"Concluding Slides\n- Add one concise Summary frame.*?(?=\n\nAcademic Quality)",
            (
                f"Concluding Slide (Intermediate Part {part_index} of {part_count})\n"
                f"- Add one concise Summary & Transition frame with 3-5 bullets synthesizing Part {part_index}\n"
                f"  and naturally setting up Part {part_index + 1} of {part_count} "
                "(reserve the two Review Questions frame for the final part)."
            ),
            equations_and_audit,
            flags=re.DOTALL,
        )

    hybrid_item_1 = "\n".join([
        "HYBRID-ONLY ITEM 1 -- BEAMER PREAMBLE, 16:9 ASPECT RATIO, AND \\MGElement ANCHORS:",
        "- Follow Hybrid Mode ONLY (do NOT use the legacy Selenium 4:3/no-hyperref preamble).",
        "- Required Beamer preamble:",
        "  \\documentclass[aspectratio=169,10.5pt]{beamer}",
        "  \\usetheme{Madrid}",
        "  \\setbeamertemplate{frametitle}[default]",
        "  \\definecolor{lightblue}{RGB}{173,216,230}",
        "  \\setbeamercolor{frametitle}{bg=lightblue, fg=black}",
        "  \\setbeamertemplate{footline}{}",
        "  \\setbeamertemplate{navigation symbols}{}",
        "  \\usepackage{amsmath}",
        "  \\usepackage{amssymb}",
        "  \\usepackage{amsfonts}",
        "  \\usepackage[utf8]{inputenc}",
        "  \\usepackage{graphicx}",
        "  \\usepackage{hyperref}",
        "  \\hypersetup{pdfborder={0 0 0}, hidelinks}",
        "  \\newcommand{\\MGElement}[2]{\\href{microgen-element:#1}{#2}}",
        "  \\newsavebox{\\MGFigBox}",
        "  \\makeatletter",
        "  \\newcommand{\\MGFigureWithRegions}[2]{\\savebox{\\MGFigBox}{#1}\\setlength{\\unitlength}{1pt}%"
        "\\begin{picture}(\\strip@pt\\wd\\MGFigBox,\\strip@pt\\ht\\MGFigBox)\\put(0,0){\\usebox{\\MGFigBox}}#2\\end{picture}}",
        "  \\newcommand{\\MGSubRegion}[5]{\\put(\\strip@pt\\dimexpr#2\\wd\\MGFigBox\\relax,\\strip@pt\\dimexpr#3\\ht\\MGFigBox\\relax)%"
        "{\\href{microgen-element:#1}{\\rule{0pt}{\\dimexpr#5\\ht\\MGFigBox\\relax}\\hspace*{\\dimexpr#4\\wd\\MGFigBox\\relax}}}}",
        "  \\makeatother",
        "- Every visible semantic element in the approved storyboard MUST be wrapped in its exact",
        "  unique \\MGElement{stable.element.id}{...} (or \\MGSubRegion{stable.element.id}{x}{y}{w}{h}",
        "  inside \\MGFigureWithRegions for multi-panel figures and tables) so downstream highlight",
        "  geometry and student PDF scrubbing work deterministically.",
        "- Leave at least 0.6em (~6 pt) vertical spacing (e.g. \\vspace{0.6em}) between stacked",
        "  \\MGElement minipages so amber highlight outlines never collide with adjacent headings.",
    ])

    hybrid_item_6 = "\n".join([
        "HYBRID-ONLY ITEM 6 -- FIGURE WRAPPER SYNTAX (NO FLOATING figure ENVIRONMENT):",
        "- Follow Hybrid Mode ONLY for figure LaTeX wrapper syntax.",
        "- NEVER use \\begin{figure}...\\end{figure} (floating floats break \\MGElement anchor boxes)",
        "  and NEVER use \\IfFileExists or comments to hide a missing figure.",
        "- Always wrap every included figure with its exact storyboard element ID inside",
        "  \\begin{center}...\\end{center} or a \\column{...} block of \\begin{columns}...\\end{columns}:",
        "  \\begin{center}",
        "  \\MGElement{stable.element.id}{\\includegraphics[CHOSEN_OPTION,keepaspectratio]{figures/filename.png}}",
        "  \\end{center}",
        "- For composite figures or multi-geometry tables (such as Table 10.2) where the narrator",
        "  walks through distinct panels or rows in sequence, use \\MGFigureWithRegions{...}{\\MGSubRegion{...}...}",
        "  so each panel/sub-diagram receives its own spotlight box as it is explained.",
        "- Choose CHOSEN_OPTION from the v23 bounded-box sizing heuristics below; never omit",
        "  keepaspectratio, never use raw scale=..., and never use unconstrained width-only or",
        "  height-only sizing.",
    ])

    ascii_and_no_citations = "\n".join([
        "ASCII & SOURCE-GROUNDING SAFETY (FROM SELENIUM v23):",
        "- Output ASCII only. Never emit Unicode minus, plus-minus, or Unicode arrows; use '-',",
        "  \\pm, and $\\rightarrow$ / $\\leftarrow$ inside math mode.",
        "- Use source grounding internally, but NEVER expose citation markers, provenance tags,",
        "  source IDs, or grounding annotations (no [cite: ...], [source: ...], [1], \\cite{...}).",
        "- Never emit Markdown fences, backticks, HTML, or explanatory commentary inside .tex files.",
    ])

    return "\n\n".join([
        "=== MERGED HYBRID + SELENIUM v23 SLIDE GENERATION CONTRACT ===",
        hybrid_item_1,
        _part_structure_guidance(part_index=part_index, part_count=part_count),
        hybrid_item_6,
        figure_rules,
        two_col_rules,
        ascii_and_no_citations,
        reserved_and_math,
        phase_0_to_1b,
        density_and_quality,
        equations_and_audit,
    ])


def render_reconciled_narration_prompt_rules(
    *,
    part_index: int = 1,
    part_count: int = 1,
    policy_path: Path | None = None,
    repo_root: Path | None = None,
) -> str:
    """Render the reconciled Hybrid + Selenium v10 narration script rules.

    Hybrid-only rules strictly override Selenium v10 on Items 2 and 5
    (JSON storyboard narration_segments[] -> deterministic make_tts_script(),
    and 1-3 focused \\MGElement-linked segments per content slide). All
    non-conflicting v10 standalone lecture voice, math verbalization, TTS-safe
    wording, anti-artefact, and pacing rules are preserved in full, plus the
    explicit anti-parrot natural transition contract and ~10-minute cap.
    """
    root = (repo_root or REPO_ROOT).resolve()
    policy = load_hybrid_mode_policy(policy_path=policy_path, repo_root=root)
    narration_path = (root / policy["resolved_prompts"]["narration_prompt_path"]).resolve()
    raw_v10 = narration_path.read_text(encoding="utf-8")
    max_dur = int(policy["video_length_policy"]["max_video_duration_s"])
    target_dur = int(policy["video_length_policy"]["target_video_duration_s"])

    artefacts_rule = _extract_section(
        raw_v10,
        "Ignore Beamer/PDF viewer artefacts such as page counters.",
        "Output format",
        label="gen_script_prompt_v10.txt",
    )
    citation_and_tts = _extract_section(
        raw_v10,
        "Citation and grounding artefact rules",
        "Length guidance",
        label="gen_script_prompt_v10.txt",
    )
    # Remove the single legacy reference to "timing bracket in the slide header"
    # so Item 2 remains 100% Hybrid-only without Selenium container bleed-through,
    # and keep rendered prompt text ASCII-safe on default Windows codepages.
    citation_and_tts = re.sub(
        r"- Do not include any square-bracketed metadata anywhere in the narration.*?\*\*Slide 3 \[45 sec\]:\s*",
        "- Do not include any square-bracketed metadata anywhere in spoken_text.\n",
        citation_and_tts,
        flags=re.DOTALL,
    )
    citation_and_tts = (
        citation_and_tts
        .replace("x\u2081, x\u00b2, ", "Unicode subscript/superscript notation, ")
        .replace("\u2014", "--")
    )
    if part_index > 1:
        citation_and_tts = citation_and_tts.replace(
            "- This rule applies to EVERY spoken slide after Slide 1. Keep the established exact-title-only Slide 1 rule unless the pipeline's first-slide contract is changed explicitly.",
            f"- This rule applies to EVERY spoken slide of this continuation part (Part {part_index} of {part_count}), including its seamless continuation opening slide.",
        )
        citation_and_tts = citation_and_tts.replace(
            "- Slide 1 remains exempt from rewriting because its title must match the slide exactly.",
            f"- For continuation Part {part_index} of {part_count}, Slide 1 is a natural spoken bridge from Part {part_index - 1} of {part_count} and must follow all TTS-safe wording rules.",
        )

    hybrid_items_2_5_and_length = "\n".join([
        "HYBRID-ONLY ITEMS 2 & 5 + ATOMIC HIGHLIGHT GRANULARITY + VIDEO LENGTH BUDGET (~10 MINUTES MAX):",
        "- Follow Hybrid Mode ONLY for output container format and narration granularity",
        "  (do NOT use Selenium v10's raw '**Slide N [.. sec]:' text format or 1-block-per-slide lock).",
        "- Author narration inside storyboard JSON narration_segments[], where each segment maps",
        "  to one slide_id and one or more visible \\MGElement or \\MGSubRegion element_ids on that slide.",
        "- ATOMIC STEP-LEVEL HIGHLIGHTING (PRECISE READER GUIDANCE): use 2-6 focused \\MGElement-linked",
        "  narration segments per content/outline/summary/review slide (typically 8-25 seconds and 1-2",
        "  spoken sentences per segment; use 1 segment only on the Part 1 Title Slide).",
        "- Wrap each individual bullet, each numbered derivation equation, each review question, and",
        "  each distinct panel/row of a multi-part figure or table (via \\MGSubRegion) as its own",
        "  anchored element so the amber highlight steps precisely down the slide with the voice.",
        "- Do NOT wrap a full 4-bullet list or multi-equation derivation in one static 40-60 second",
        "  block when it can be stepped cleanly element by element.",
        "- Downstream stage-tts deterministically converts storyboard narration_segments[] into",
        "  script.txt for TTS synthesis; never write raw '**Slide N:' headers inside spoken_text.",
        f"- Maximum video duration per part is approximately 10 minutes ({max_dur} seconds hard",
        f"  planning cap; target ~{target_dur} seconds). Pace explanations thoroughly yet cleanly",
        "  so every part finishes well within the 10-minute budget without speeding up speech.",
    ])

    natural_transitions = "\n".join([
        "NATURAL LECTURER OPENINGS, TRANSITIONS, AND CLOSINGS (ANTI-PARROT CONTRACT):",
        "- Speak like an experienced university lecturer delivering a cohesive, engaging live lecture.",
        "- NEVER mechanically read out slide or concept headers as a list on opening or closing slides.",
        "- FORBIDDEN mechanical templates (will fail closed in storyboard_gate and stage-tts):",
        "  * 'Part 1 of 2 concludes with <Raw Header>. Next, Part 2 of 2: <Raw Header>.'",
        "  * 'Previously: <Header A -- Header B>. Today: <Header C -- Header D>.'",
        "  * '<Subchapter>, Part 1 of 2: <Header A> -- <Header B>.'",
        "- Part 1 Slide 1 (Title Slide): speak ONLY the clean lecture title (with Part 1 of N",
        "  continuity) -- no robotic list of topic headings.",
        "- Part 1 Slide 2 (Outline Slide): introduce the roadmap naturally in conversational lecture",
        "  prose explaining how the topics connect, rather than parroting bullet titles verbatim.",
        "- Part i closing when i < N: synthesize the key physical insight just established and",
        "  smoothly motivate why Part i+1 builds on it in natural spoken English.",
        "- Part i opening when i > 1: welcome students back naturally, briefly anchor what was",
        "  established in Part i-1 in one or two conversational sentences, and flow directly into",
        "  the new material without restarting Title + Outline.",
        "- Final Part closing (i == N): wrap up the core takeaways clearly on the Summary slide",
        "  and pose the two Review Questions naturally on the final slide.",
    ])

    return "\n\n".join([
        "=== MERGED HYBRID + SELENIUM v10 NARRATION SCRIPT CONTRACT ===",
        hybrid_items_2_5_and_length,
        _part_structure_guidance(part_index=part_index, part_count=part_count),
        natural_transitions,
        artefacts_rule,
        citation_and_tts,
    ])


def render_hybrid_prompt_contract_guidance(
    *,
    part_index: int = 1,
    part_count: int = 1,
    policy_path: Path | None = None,
    repo_root: Path | None = None,
) -> str:
    """Render the full reconciled Hybrid Default Mode contract for authoring briefs."""
    policy = load_hybrid_mode_policy(policy_path=policy_path, repo_root=repo_root)
    resolved = policy["resolved_prompts"]
    max_dur = int(policy["video_length_policy"]["max_video_duration_s"])
    target_dur = int(policy["video_length_policy"]["target_video_duration_s"])
    header = "\n".join([
        f"DEFAULT COURSE GENERATION MODE: {policy['default_generation_mode']} "
        f"(policy {policy['policy_id']}).",
        "All subsequent course content MUST follow the Hybrid Default Contract, "
        "combining Blueprint v1/v2 series synchronized \\MGElement highlighting "
        "with the reconciled pedagogical, figure-layout, LaTeX-safety, and standalone "
        "lecture-voice standards of the built-in prompt contracts:",
        f"- Slide pedagogical & figure contract: {resolved['slides_prompt_path']} "
        f"(sha256={resolved['slides_prompt_sha256'][:16]}...)",
        f"- Narration & TTS-safe lecture contract: {resolved['narration_prompt_path']} "
        f"(sha256={resolved['narration_prompt_sha256'][:16]}...)",
        f"- Video length budget: target ~{target_dur}s, maximum ~10 minutes ({max_dur}s per part).",
        "- Binding Hybrid-only overrides (do NOT apply conflicting Selenium rules for these 4 items):",
        "  * Item 1: 16:9 Beamer preamble with hyperref + \\MGElement{stable.element.id}{...}.",
        "  * Item 2: Hybrid container pipeline (JSON storyboard -> ASCII .tex -> deterministic script.txt).",
        "  * Item 5: atomic step-level \\MGElement / \\MGSubRegion narration segments (2-6 per content slide, ~8-25s each).",
        "  * Item 6: \\MGElement{element_id}{\\includegraphics[width=...,height=...,keepaspectratio]{figures/...}} "
        "(never floating \\begin{figure} and never \\IfFileExists).",
        "- Standalone physics lecture voice is mandatory: NEVER refer to 'the textbook', "
        "'the source PDF', 'the attached document', 'Serway says', or page numbers, and "
        "NEVER use mechanical header-parroting transitions.",
    ])
    return "\n\n".join([
        header,
        render_reconciled_slides_prompt_rules(
            part_index=part_index,
            part_count=part_count,
            policy_path=policy_path,
            repo_root=repo_root,
        ),
        render_reconciled_narration_prompt_rules(
            part_index=part_index,
            part_count=part_count,
            policy_path=policy_path,
            repo_root=repo_root,
        ),
    ])


def audit_standalone_lecture_voice(text: str) -> list[dict[str, str]]:
    """Return blocking standalone-lecture-voice violations in narration text."""
    if not isinstance(text, str):
        raise HybridContractError("Narration text must be a string")
    findings: list[dict[str, str]] = []
    for kind, pattern in _FORBIDDEN_SOURCE_VOICE_PATTERNS:
        for match in pattern.finditer(text):
            findings.append({
                "kind": kind,
                "matched": match.group(0),
            })
    return findings


def audit_natural_lecture_transitions(text: str) -> list[dict[str, str]]:
    """Return blocking mechanical header-parroting violations in narration text."""
    if not isinstance(text, str):
        raise HybridContractError("Narration text must be a string")
    findings: list[dict[str, str]] = []
    for kind, pattern in _FORBIDDEN_MECHANICAL_PARROT_PATTERNS:
        for match in pattern.finditer(text):
            findings.append({
                "kind": kind,
                "matched": match.group(0),
            })
    return findings


def audit_highlight_granularity(
    storyboard: dict[str, Any],
    geometry: dict[str, Any] | None = None,
    *,
    max_segment_duration_s: float = 30.0,
    max_box_area_fraction: float = 0.40,
) -> dict[str, Any]:
    """Measure highlight visual-guidance precision across slides and segments.

    Flags coarse segments that keep a large static highlight box frozen for too
    long (e.g. an entire multi-bullet slide wrapped as one 45-second element).
    """
    slides = storyboard.get("slides") or []
    segments = storyboard.get("narration_segments") or []
    _require(isinstance(slides, list) and bool(slides), "Storyboard missing slides")
    _require(isinstance(segments, list) and bool(segments), "Storyboard missing narration_segments")

    by_slide: dict[str, list[dict[str, Any]]] = {}
    for seg in segments:
        by_slide.setdefault(seg["slide_id"], []).append(seg)

    geo_by_id: dict[str, dict[str, Any]] = {}
    if isinstance(geometry, dict):
        for el in geometry.get("elements") or []:
            if isinstance(el, dict) and "element_id" in el:
                geo_by_id[el["element_id"]] = el

    single_element_content_slides: list[str] = []
    coarse_segments: list[dict[str, Any]] = []
    content_seg_counts: list[int] = []

    for idx, slide in enumerate(slides):
        sid = slide["slide_id"]
        slide_segs = by_slide.get(sid, [])
        is_title_slide = idx == 0 and "continuation" not in str(slide.get("title", "")).lower()
        if not is_title_slide:
            content_seg_counts.append(len(slide_segs))
            if len(slide_segs) == 1:
                dur = float(slide_segs[0].get("estimated_duration_s", 0.0))
                if dur > max_segment_duration_s:
                    single_element_content_slides.append(sid)

        for seg in slide_segs:
            dur = float(seg.get("estimated_duration_s", 0.0))
            area_frac = 0.0
            for eid in seg.get("element_ids") or []:
                info = geo_by_id.get(eid)
                if info and isinstance(info.get("rect_norm"), list) and len(info["rect_norm"]) == 4:
                    x0, y0, x1, y1 = info["rect_norm"]
                    area_frac += max(0.0, (x1 - x0) * (y1 - y0))
            if dur > max_segment_duration_s or (geo_by_id and area_frac > max_box_area_fraction and dur > 20.0):
                coarse_segments.append({
                    "segment_id": seg["segment_id"],
                    "slide_id": sid,
                    "estimated_duration_s": round(dur, 2),
                    "area_fraction": round(area_frac, 4),
                })

    avg_content_segs = (
        round(sum(content_seg_counts) / len(content_seg_counts), 2)
        if content_seg_counts else 0.0
    )
    return {
        "status": "PRECISE_ATOMIC_HIGHLIGHTING" if not coarse_segments and not single_element_content_slides else "COARSE_HIGHLIGHT_ADVISORY",
        "avg_segments_per_content_slide": avg_content_segs,
        "single_element_content_slides": single_element_content_slides,
        "coarse_segments": coarse_segments,
    }
