"""Regression and fault-injection tests for the Hybrid Default course generation contract."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from selenium_pipeline import hybrid_mode_contract as hmc
from selenium_pipeline.domains import load_profile
from selenium_pipeline.series_bridge import SeriesBridgeError, prepare_authoring_bundle, stage_tts_job
from selenium_pipeline.storyboard_authoring import build_authoring_brief


def test_default_hybrid_policy_loads_and_pins_both_prompts():
    policy = hmc.load_hybrid_mode_policy()
    assert policy["schema_version"] == 1
    assert policy["policy_id"] == hmc.EXPECTED_POLICY_ID
    assert policy["default_generation_mode"] == "hybrid"
    resolved = policy["resolved_prompts"]
    assert resolved["slides_prompt_path"].endswith("gen_slides_prompt_v23.txt")
    assert resolved["narration_prompt_path"].endswith("gen_script_prompt_v10.txt")
    assert len(resolved["slides_prompt_sha256"]) == 64
    assert len(resolved["narration_prompt_sha256"]) == 64


def test_hybrid_policy_fails_closed_on_tampered_mode_or_missing_prompt(tmp_path):
    bad_policy = tmp_path / "bad_policy.json"
    bad_policy.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "policy_id": hmc.EXPECTED_POLICY_ID,
                "default_generation_mode": "legacy",
                "prompt_contracts": {
                    "slides_prompt": "selenium_pipeline/vendor_template_v2/gen_slides_prompt_v23.txt",
                    "narration_prompt": "selenium_pipeline/vendor_template_v2/gen_script_prompt_v10.txt",
                },
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(hmc.HybridContractError, match="default_generation_mode"):
        hmc.load_hybrid_mode_policy(policy_path=bad_policy)

    missing_prompt_policy = tmp_path / "missing_prompt.json"
    missing_prompt_policy.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "policy_id": hmc.EXPECTED_POLICY_ID,
                "default_generation_mode": "hybrid",
                "prompt_contracts": {
                    "slides_prompt": "selenium_pipeline/vendor_template_v2/does_not_exist.txt",
                    "narration_prompt": "selenium_pipeline/vendor_template_v2/gen_script_prompt_v10.txt",
                },
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(hmc.HybridContractError, match="Missing, symlinked, or empty"):
        hmc.load_hybrid_mode_policy(policy_path=missing_prompt_policy)


def test_rendered_hybrid_guidance_contains_required_rules():
    guidance = hmc.render_hybrid_prompt_contract_guidance()
    assert "DEFAULT COURSE GENERATION MODE: hybrid" in guidance
    assert hmc.EXPECTED_POLICY_ID in guidance
    assert "gen_slides_prompt_v23.txt" in guidance
    assert "gen_script_prompt_v10.txt" in guidance
    assert "\\MGElement{stable.element.id}" in guidance
    assert "standalone physics lecture voice" in guidance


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
                "planned_slide_count": 4,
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


def test_stage_tts_job_blocks_forbidden_textbook_meta_voice(tmp_path):
    import pymupdf as fitz

    src_root = tmp_path / "src"
    src_root.mkdir()
    pdf_path = src_root / "source.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Rotational motion with constant angular acceleration alpha.")
    doc.save(str(pdf_path))
    doc.close()

    from selenium_pipeline.planning.lesson_planner import plan_series
    from selenium_pipeline.planning.source_scan import scan_pdf
    from selenium_pipeline.storyboard_gate import canonical_sha256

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
    assert manifest["slide_prompt_source"].endswith("gen_slides_prompt_v23.txt")
    assert manifest["narration_prompt_source"].endswith("gen_script_prompt_v10.txt")

    part = plan["parts"][0]
    sb = {
        "schema_version": 1,
        "part_id": "part_01",
        "plan_sha256": canonical_sha256(plan),
        "slides": [
            {"slide_id": "part_01.s001", "title": "10.2 — Part 1 of 1 (Opening)", "elements": [{"element_id": "part_01.s001.e01", "kind": "text", "source_concept_ids": ["c1"], "source_page": 1}]},
            {"slide_id": "part_01.s002", "title": "Kinematics", "elements": [{"element_id": "part_01.s002.e01", "kind": "text", "source_concept_ids": ["c1"], "source_page": 1}]},
            {"slide_id": "part_01.s003", "title": "10.2 — Part 1 of 1 (Summary)", "elements": [{"element_id": "part_01.s003.e01", "kind": "text", "source_concept_ids": ["c1"], "source_page": 1}]},
        ],
        "narration_segments": [
            {"segment_id": "part_01.n001", "slide_id": "part_01.s001", "element_ids": ["part_01.s001.e01"], "spoken_text": part["continuity_intro"], "estimated_duration_s": 10.0},
            {"segment_id": "part_01.n002", "slide_id": "part_01.s002", "element_ids": ["part_01.s002.e01"], "spoken_text": "According to the textbook, angular acceleration stays constant here.", "estimated_duration_s": 10.0},
            {"segment_id": "part_01.n003", "slide_id": "part_01.s003", "element_ids": ["part_01.s003.e01"], "spoken_text": part["continuity_outro"], "estimated_duration_s": 10.0},
        ],
    }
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
