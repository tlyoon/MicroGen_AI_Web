"""Regression and fault-injection tests for the Hybrid Default course generation contract."""
from __future__ import annotations

import copy
import json

import pytest

from selenium_pipeline import hybrid_mode_contract as hmc
from selenium_pipeline.domains import load_profile
from selenium_pipeline.planning.lesson_planner import plan_series
from selenium_pipeline.planning.source_scan import scan_pdf
from selenium_pipeline.series_bridge import SeriesBridgeError, prepare_authoring_bundle, stage_tts_job
from selenium_pipeline.storyboard_authoring import build_authoring_brief, draft_storyboard
from selenium_pipeline.storyboard_gate import StoryboardError, canonical_sha256, inspect_storyboard


def _make_sample_pdf(tmp_path, pages: list[str]):
    import pymupdf as fitz

    src_root = tmp_path / "src"
    src_root.mkdir(exist_ok=True)
    pdf_path = src_root / "source.pdf"
    doc = fitz.open()
    for text in pages:
        page = doc.new_page()
        page.insert_text((72, 72), text)
    doc.save(str(pdf_path))
    doc.close()
    return src_root, pdf_path


def _fill_placeholders(storyboard: dict) -> dict:
    board = copy.deepcopy(storyboard)
    for seg in board["narration_segments"]:
        if "REVIEW REQUIRED" in seg["spoken_text"]:
            seg["spoken_text"] = (
                "We analyze how angular velocity changes steadily under constant angular acceleration."
            )
    return board


def test_default_hybrid_policy_loads_and_pins_prompts_length_and_overrides():
    policy = hmc.load_hybrid_mode_policy()
    assert policy["schema_version"] == 1
    assert policy["policy_id"] == hmc.EXPECTED_POLICY_ID
    assert policy["default_generation_mode"] == "hybrid"
    assert policy["video_length_policy"]["max_video_duration_s"] == 600
    assert policy["video_length_policy"]["approx_max_minutes"] == 10
    assert policy["hybrid_only_overrides"] == {
        "item_1_beamer_preamble_and_aspect_ratio": "hybrid_only_16_9_mgelement_preamble",
        "item_2_output_container_format": "hybrid_only_storyboard_json_and_mgelement_beamer_tex",
        "item_5_narration_granularity": "hybrid_only_atomic_mgelement_segments_per_slide",
        "item_6_figure_wrapper_syntax": "hybrid_only_mgelement_includegraphics_no_floating_figure",
    }
    assert policy["highlight_precision_policy"]["max_seek_keyframe_interval_s"] == 2.0
    assert policy["highlight_precision_policy"]["same_slide_inter_segment_pause_ms"] == 0
    assert policy["highlight_precision_policy"]["support_figure_subregion_spotlights"] is True
    resolved = policy["resolved_prompts"]
    assert resolved["slides_prompt_path"].endswith("gen_slides_prompt_v23.txt")
    assert resolved["narration_prompt_path"].endswith("gen_script_prompt_v10.txt")
    assert len(resolved["slides_prompt_sha256"]) == 64
    assert len(resolved["narration_prompt_sha256"]) == 64


def test_hybrid_policy_fails_closed_on_tampered_mode_length_overrides_or_missing_prompt(tmp_path):
    base = json.loads(hmc.DEFAULT_HYBRID_POLICY_PATH.read_text(encoding="utf-8"))

    bad_mode = copy.deepcopy(base)
    bad_mode["default_generation_mode"] = "legacy"
    p_mode = tmp_path / "bad_mode.json"
    p_mode.write_text(json.dumps(bad_mode), encoding="utf-8")
    with pytest.raises(hmc.HybridContractError, match="default_generation_mode"):
        hmc.load_hybrid_mode_policy(policy_path=p_mode)

    bad_len = copy.deepcopy(base)
    bad_len["video_length_policy"]["max_video_duration_s"] = 900
    p_len = tmp_path / "bad_len.json"
    p_len.write_text(json.dumps(bad_len), encoding="utf-8")
    with pytest.raises(hmc.HybridContractError, match="max_video_duration_s"):
        hmc.load_hybrid_mode_policy(policy_path=p_len)

    bad_override = copy.deepcopy(base)
    bad_override["hybrid_only_overrides"]["item_1_beamer_preamble_and_aspect_ratio"] = "selenium_4_3"
    p_ov = tmp_path / "bad_ov.json"
    p_ov.write_text(json.dumps(bad_override), encoding="utf-8")
    with pytest.raises(hmc.HybridContractError, match="hybrid_only_overrides"):
        hmc.load_hybrid_mode_policy(policy_path=p_ov)

    missing_prompt = copy.deepcopy(base)
    missing_prompt["prompt_contracts"]["slides_prompt"] = "selenium_pipeline/vendor_template_v2/does_not_exist.txt"
    p_miss = tmp_path / "missing_prompt.json"
    p_miss.write_text(json.dumps(missing_prompt), encoding="utf-8")
    with pytest.raises(hmc.HybridContractError, match="Missing, symlinked, or empty"):
        hmc.load_hybrid_mode_policy(policy_path=p_miss)


def test_rendered_hybrid_guidance_merges_v23_and_v10_while_enforcing_hybrid_only_items_1_2_5_6():
    guidance_p1 = hmc.render_hybrid_prompt_contract_guidance(part_index=1, part_count=2)
    assert "DEFAULT COURSE GENERATION MODE: hybrid" in guidance_p1
    assert guidance_p1.isascii(), "Rendered hybrid brief must remain ASCII-safe on Windows codepages"
    assert hmc.EXPECTED_POLICY_ID in guidance_p1
    assert "gen_slides_prompt_v23.txt" in guidance_p1
    assert "gen_script_prompt_v10.txt" in guidance_p1
    assert "600 seconds" in guidance_p1 or "600s" in guidance_p1

    # Hybrid-only Items 1, 2, 5, 6 MUST be present
    assert r"\documentclass[aspectratio=169,10.5pt]{beamer}" in guidance_p1
    assert r"\MGElement{stable.element.id}" in guidance_p1
    assert r"\MGSubRegion" in guidance_p1
    assert "2-6 focused" in guidance_p1
    assert "NEVER use \\begin{figure}...\\end{figure}" in guidance_p1

    # Reconciled Selenium v23 & v10 pedagogy/figure/speech sections MUST be merged in
    assert "ACADEMIC TEACHING QUALITY CONTRACT (CONTENT, NOT DESIGN)" in guidance_p1
    assert "Mandatory tightened figure sizing heuristics:" in guidance_p1
    assert "Two-column layout rule:" in guidance_p1
    assert "SELF-CONTAINED LECTURE VOICE (MANDATORY)" in guidance_p1
    assert "Plain-text and math verbalization rules" in guidance_p1
    assert "TTS-safe wording rules" in guidance_p1

    # Conflicting Selenium clauses for Items 1, 2, 5, 6 MUST NOT leak into the Hybrid brief
    assert "never add aspectratio=169" not in guidance_p1
    assert "NON-NEGOTIABLE DEFAULT LATEX PRESENTATION CONTRACT" not in guidance_p1
    assert "must contain exactly {slide_count} slide blocks" not in guidance_p1
    assert "**Slide 1 [10 sec]:" not in guidance_p1
    assert "Always use this exact visible-figure structure:\n  \\begin{figure}" not in guidance_p1

    # Part 1 of 2 must specify Title + Outline opening and Summary & Transition closing
    assert "Slide 1 (Title Slide" in guidance_p1
    assert "Slide 2 (Outline Slide" in guidance_p1
    assert "Summary & Transition" in guidance_p1

    # Part 2 of 2 must specify seamless continuation (NO redundant Outline restart) and Review Questions
    guidance_p2 = hmc.render_hybrid_prompt_contract_guidance(part_index=2, part_count=2)
    assert "Seamless Continuation Opening" in guidance_p2
    assert "Do NOT restart with a redundant Title Slide + Outline Slide" in guidance_p2
    assert "Review Questions" in guidance_p2


def test_standalone_lecture_voice_audit_flags_source_meta_references():
    clean = (
        "The angular acceleration equals the net external torque divided by the "
        "moment of inertia. Notice that a physical book sliding on a table experiences friction."
    )
    assert hmc.audit_standalone_lecture_voice(clean) == []

    bad_samples = [
        "As the textbook says, torque depends on the moment arm.",
        "According to the textbook, angular acceleration is constant.",
        "In the source PDF we see Figure 10.7 on page 257.",
        "Serway says the rod accelerates faster than free fall.",
        "The attached document explains the right-hand rule.",
    ]
    for sample in bad_samples:
        findings = hmc.audit_standalone_lecture_voice(sample)
        assert findings, f"Expected violation for: {sample!r}"


def test_natural_lecture_transition_audit_blocks_mechanical_header_parroting():
    natural_samples = [
        "10.5 Torque, Part 1 of 2.",
        "That wraps up Part 1 of 2; in Part 2 of 2, we apply torque to rigid-body dynamics.",
        "Welcome back to 10.5 Torque, Part 2 of 2. Building on how torque is defined, we now connect net torque to angular acceleration.",
        "This completes 10.5 Torque, Part 2 of 2.",
    ]
    for sample in natural_samples:
        assert hmc.audit_natural_lecture_transitions(sample) == [], f"False positive on: {sample!r}"

    parrot_samples = [
        "10.5 Torque, Part 1 of 2: Torque Definition — Rigid Object Under Net Torque.",
        "10.2 Kinematics, Part 1 of 1: Definition through Review Questions.",
        "Part 1 of 2 concludes with Rigid Object Under Net Torque. Next, Part 2 of 2: Energy Considerations.",
        "Welcome. Previously: Torque Definition — Net Torque. Today: Rotational Work — Summary.",
    ]
    for sample in parrot_samples:
        findings = hmc.audit_natural_lecture_transitions(sample)
        assert findings, f"Expected mechanical parrot violation for: {sample!r}"


def test_multipart_structure_part1_has_title_outline_and_part2_continues_seamlessly(tmp_path):
    page_texts = [
        "Page 1 defines torque and moment arm with clear rotational mechanics.",
        "Page 2 derives rotational form of Newton second law and worked examples.",
        "Page 3 covers rotational work, power, and kinetic energy applications.",
        "Page 4 covers rolling motion and conservation of mechanical energy.",
    ]
    src_root, pdf_path = _make_sample_pdf(tmp_path, page_texts)
    profile = load_profile("physics")
    scan = scan_pdf(pdf_path, source_root=src_root)
    outline = {
        "schema_version": 1,
        "source_sha256": scan["source_sha256"],
        "profile": {"id": profile.id, "version": profile.profile_version},
        "title": "10.6 Torque and Rotational Dynamics",
        "scope": {"included_pages": [1, 2, 3, 4], "excluded_pages": []},
        "approval": {"status": "approved", "reviewed_by": "Physics reviewer", "coverage_note": "All four pages covered."},
        "concepts": [
            {
                "concept_id": f"c{i}",
                "title": f"Rotational Concept {i}",
                "source_pages": [i],
                "evidence": [{"kind": "text", "page": i, "excerpt": page_texts[i - 1][:36]}],
                "estimated_teaching_s": 220,
                "prerequisites": [f"c{i-1}"] if i > 1 else [],
                "boundary_after": "preferred",
                "planned_slides": 2,
            }
            for i in range(1, 5)
        ],
    }
    plan = plan_series(outline, scan, profile, source_pdf=pdf_path)
    assert len(plan["parts"]) == 2
    assert all(p["estimated_duration_s"]["max"] <= 600.0 for p in plan["parts"])

    # Planner continuity strings must never contain mechanical header parroting
    for p in plan["parts"]:
        assert hmc.audit_natural_lecture_transitions(p["continuity_intro"]) == []
        assert hmc.audit_natural_lecture_transitions(p["continuity_outro"]) == []

    # Part 1 of 2: Title + Outline + 4 concept slides + Summary & Transition = 7 slides
    p1_draft = draft_storyboard(plan, outline, "part_01", profile)
    assert len(p1_draft["slides"]) == 7
    assert "Part 1 of 2" in p1_draft["slides"][0]["title"]
    assert p1_draft["slides"][1]["title"] == "Outline"
    assert "Summary & Transition" in p1_draft["slides"][-1]["title"]
    assert p1_draft["narration_segments"][0]["spoken_text"] == "10.6 Torque and Rotational Dynamics, Part 1 of 2."

    # Part 2 of 2: Seamless Continuation + 4 concept slides + Summary + Review Questions = 7 slides
    p2_draft = draft_storyboard(plan, outline, "part_02", profile)
    assert len(p2_draft["slides"]) == 7
    assert "Part 2 of 2" in p2_draft["slides"][0]["title"]
    assert p2_draft["slides"][1]["title"] != "Outline"
    assert "Summary" in p2_draft["slides"][-2]["title"]
    assert "Review Questions" in p2_draft["slides"][-1]["title"]

    # Both parts pass inspect_storyboard once placeholders are authored
    p1_authored = _fill_placeholders(p1_draft)
    p2_authored = _fill_placeholders(p2_draft)
    # Also verify a custom natural instructor outro passes without needing exact planner boilerplate
    p1_authored["narration_segments"][-1]["spoken_text"] = (
        "With torque and rotational dynamics firmly in place, we are ready in Part 2 of 2 "
        "to examine how torque transfers energy into rotational motion."
    )
    assert inspect_storyboard(p1_authored, plan, outline, profile, source_pdf=pdf_path, scan=scan)["slide_count"] == 7
    assert inspect_storyboard(p2_authored, plan, outline, profile, source_pdf=pdf_path, scan=scan)["slide_count"] == 7

    # Mechanical parrot transition must fail closed in inspect_storyboard
    p1_parrot = copy.deepcopy(p1_authored)
    p1_parrot["narration_segments"][-1]["spoken_text"] = (
        "Part 1 of 2 concludes with Rotational Concept 2. Next, Part 2 of 2: Rotational Concept 3."
    )
    with pytest.raises(StoryboardError, match="mechanical header-parroting"):
        inspect_storyboard(p1_parrot, plan, outline, profile, source_pdf=pdf_path, scan=scan)


def test_build_authoring_brief_embeds_hybrid_default_contract():
    profile = load_profile("physics")
    outline = {
        "schema_version": 1,
        "source_sha256": "a" * 64,
        "profile": {"id": profile.id, "version": profile.profile_version},
        "title": "10.2 Constant Angular Acceleration",
        "scope": {"included_pages": [1], "excluded_pages": []},
        "approval": {"status": "approved", "reviewed_by": "test", "coverage_note": "Test coverage."},
        "concepts": [
            {
                "concept_id": "c1",
                "title": "Rotational kinematics",
                "source_pages": [1],
                "evidence": [{"kind": "text", "page": 1, "excerpt": "alpha"}],
                "estimated_teaching_s": 90,
                "prerequisites": [],
                "boundary_after": "preferred",
                "planned_slides": 2,
            }
        ],
    }
    plan = {
        "schema_version": 1,
        "source_sha256": "a" * 64,
        "profile": {"id": profile.id, "version": profile.profile_version},
        "title": outline["title"],
        "parts": [
            {
                "part_id": "part_01",
                "index": 1,
                "part_count": 1,
                "concept_ids": ["c1"],
                "planned_slide_count": 6,
                "estimated_duration_s": {"min": 120.0, "max": 180.0},
                "speech_budget_s": 150.0,
                "continuity_intro": "10.2 Constant Angular Acceleration, Part 1 of 1.",
                "continuity_outro": "This completes 10.2 Constant Angular Acceleration, Part 1 of 1.",
            }
        ],
    }
    brief = build_authoring_brief(plan, outline, "part_01", profile)
    assert "DEFAULT COURSE GENERATION MODE: hybrid" in brief
    assert hmc.EXPECTED_POLICY_ID in brief
    assert "gen_slides_prompt_v23.txt" in brief
    assert "gen_script_prompt_v10.txt" in brief
    assert "600 seconds" in brief
    assert "Slide 2 is the Outline Slide" in brief


def test_stage_tts_job_blocks_forbidden_textbook_meta_voice_and_parrot_transitions(tmp_path):
    src_root, pdf_path = _make_sample_pdf(
        tmp_path,
        ["Rotational motion with constant angular acceleration alpha."],
    )
    profile = load_profile("physics")
    scan = scan_pdf(pdf_path, source_root=src_root)
    outline = {
        "schema_version": 1,
        "source_sha256": scan["source_sha256"],
        "profile": {"id": profile.id, "version": profile.profile_version},
        "title": "10.2 Constant Angular Acceleration",
        "scope": {"included_pages": [1], "excluded_pages": []},
        "approval": {"status": "approved", "reviewed_by": "test", "coverage_note": "Full page 1 coverage."},
        "concepts": [
            {
                "concept_id": "c1",
                "title": "Constant angular acceleration",
                "source_pages": [1],
                "evidence": [{"kind": "text", "page": 1, "excerpt": "constant angular acceleration"}],
                "estimated_teaching_s": 90,
                "prerequisites": [],
                "boundary_after": "preferred",
                "planned_slides": 1,
            }
        ],
    }
    plan = plan_series(outline, scan, profile, source_pdf=pdf_path)

    bundle_dir = tmp_path / "bundle"
    manifest = prepare_authoring_bundle(
        source_root=src_root,
        source_pdf=pdf_path,
        outline=outline,
        plan=plan,
        domain="physics",
        part_id="part_01",
        output_dir=bundle_dir,
    )
    assert manifest["generation_mode"] == "hybrid"
    assert manifest["hybrid_policy_id"] == hmc.EXPECTED_POLICY_ID
    assert manifest["max_video_duration_s"] == 600
    assert manifest["slide_prompt_source"].endswith("gen_slides_prompt_v23.txt")
    assert manifest["narration_prompt_source"].endswith("gen_script_prompt_v10.txt")
    slides_instr = (bundle_dir / "part_slides_instruction.txt").read_text(encoding="utf-8")
    assert "HYBRID-ONLY ITEMS 1, 2, 5, 6 ARE BINDING" in slides_instr
    assert "ACADEMIC TEACHING QUALITY CONTRACT" in slides_instr
    assert "SELF-CONTAINED LECTURE VOICE (MANDATORY)" in slides_instr

    # Build a valid Part 1 of 1 storyboard (5 slides: Title, Outline, Concept, Summary, Review Questions)
    sb = _fill_placeholders(draft_storyboard(plan, outline, "part_01", profile))
    sb["narration_segments"][2]["spoken_text"] = (
        "According to the textbook, angular acceleration stays constant here."
    )
    receipt = {
        "status": "approved",
        "storyboard_sha256": canonical_sha256(sb),
        "reviewed_by": "Automated Test Reviewer",
        "review_note": "Unit test receipt verifying standalone lecture voice enforcement.",
    }
    with pytest.raises(SeriesBridgeError, match="standalone lecture voice"):
        stage_tts_job(
            source_root=src_root,
            source_pdf=pdf_path,
            outline=outline,
            plan=plan,
            storyboard=sb,
            review_receipt=receipt,
            domain="physics",
            part_id="part_01",
            destination=tmp_path / "tts_job",
        )
