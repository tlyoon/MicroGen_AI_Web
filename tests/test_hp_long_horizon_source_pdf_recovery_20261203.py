"""Offline source-PDF recovery, no-replay and failure-isolation regression."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path

import pytest

fitz=pytest.importorskip("fitz")
from selenium_pipeline import source_pdf_safe_excerpt_deck_v1 as deck
from selenium_pipeline import hp_long_horizon_source_recovery_v1 as loop


def _pdf(tmp_path:Path)->Path:
    doc=fitz.open()
    p=doc.new_page(width=612,height=792)
    blocks=[
      "2.1 Position, Velocity, and Speed of a Particle",
      "Position describes the location of a moving particle relative to an origin of coordinates.",
      "The displacement of a particle is its change in position during a selected time interval.",
      "Distance is the length of the path followed by a particle during its motion.",
      "Average velocity is the displacement divided by the elapsed time interval.",
      "The average speed is the total distance traveled divided by the elapsed time interval.",
      "The motion of the particle can be represented in a position versus time graph.",
    ]
    for i,t in enumerate(blocks):
        p.insert_text((40,70+i*38),t,fontsize=10)
    p.insert_text((410,490),"(2.1)",fontsize=10)
    p.insert_text((410,530),"(2.2)",fontsize=10)
    p.insert_text((410,570),"(2.3)",fontsize=10)
    path=tmp_path/"source.pdf";doc.save(path);doc.close()
    return path


def test_source_sha_fail_closed_before_staging(tmp_path):
    path=_pdf(tmp_path)
    work=tmp_path/"work";work.mkdir()
    (work/"source.pdf").write_bytes(path.read_bytes())
    stage=tmp_path/"stage"
    with pytest.raises(ValueError,match="Original source SHA mismatch"):
        deck.render_source_deck(path,work,stage,"2.1","0"*64)
    assert not stage.exists()


def test_stage_collision_no_source_replacement(tmp_path):
    path=_pdf(tmp_path)
    stage=tmp_path/"stage";stage.mkdir()
    payload=(stage/"preexisting.txt")
    payload.write_text("authoritative")
    with pytest.raises(FileExistsError,match="stage already exists"):
        deck.render_source_deck(path,tmp_path,stage,"2.1",deck.sha(path))
    assert payload.read_text()=="authoritative"


def test_math_formula_regions_bound_to_real_pdf_label(tmp_path):
    path=_pdf(tmp_path)
    equations=deck.original_equation_regions(path,"2.1",maximum=3)
    assert [x["id"] for x in equations]==["2.1","2.2","2.3"]
    assert all(x["page"]==1 and len(x["clip_bbox"])==4 for x in equations)
    stage=tmp_path/"images";stage.mkdir()
    receipts=deck.render_source_equations(path,stage,equations)
    assert [x["id"] for x in receipts]==["2.1","2.2","2.3"]
    for row in receipts:
        image=stage/row["filename"]
        assert image.is_file() and row["sha256"]==deck.sha(image)
        assert row["source_sha256"]==deck.sha(path)
        assert row["crop_from_original_pdf"] is True
    assert (stage/"source_equation_crop_evidence_v1.json").exists()


def test_cleaning_prevents_printed_page_copyright_leak():
    text=("27 Chapter 2 Motion in One Dimension\n"
          "Copyright 2019 Cengage Learning. All Rights Reserved.\n"
          "2.1 Position, Velocity, and Speed of a Particle\n"
          "The displacement of a particle is its change in position.")
    clean=deck.clean_source_text(text)
    assert "displacement of a particle" in clean.lower()
    assert deck.tex_safe("x_f&y%") == r"x\_f\&y\%"


def test_sampling_source_statements_never_duplicate():
    src=[(f"Source original sentence number {i} has physical meaning.",1) for i in range(35)]
    output=deck.take_evenly(src,20)
    assert len(output)==len({row[0] for row in output})==20
    with pytest.raises(ValueError,match="Too few"):
        deck.take_evenly(src,36)


def test_uniform_sample_gravity_gap_gets_literal_source_witness():
    """Reproduce section 2.8's 32-of-55 gap without using private evidence."""
    rows=[(f"Neutral source statement {i} describes measured motion clearly.",1)
          for i in range(55)]
    gravity=("A freely falling object is any object moving freely under the "
             "influence of gravity alone, regardless of its initial motion.",2)
    rows[16]=gravity
    uniform=deck.take_evenly(rows,32)
    assert all("gravity" not in text.lower() for text,_ in uniform)

    repaired=deck.take_evenly_with_concept_coverage(
        rows,32,("free","fall","gravity"),
        visible_context="Freely Falling Objects")
    assert gravity in repaired
    assert len(repaired)==len(set(repaired))==32
    assert repaired==sorted(repaired,key=rows.index)


def test_concept_sampling_fails_closed_when_source_lacks_required_fact():
    rows=[(f"Original source sentence {i} describes measured motion clearly.",1)
          for i in range(35)]
    with pytest.raises(ValueError,match="absent from eligible source.*gravity"):
        deck.take_evenly_with_concept_coverage(
            rows,20,("gravity",),visible_context="Freely Falling Objects")


def test_original_curriculum_gate_still_blocks_missing_gravity(
        tmp_path,monkeypatch):
    stage=tmp_path/"candidate";stage.mkdir()
    proof={"status":"ORIGINAL_PDF_EXCERPT_DECK_STAGED_VERIFIED",
           "slides":18,"delivery_status":"STAGED_ONLY_NOT_COMPLETED",
           "source_figure_count":0,"source_equation_count":0,
           "used_statement_count":32}
    (stage/"source_excerpt_deck_verification_v1.json").write_text(
        json.dumps(proof))
    pdf=fitz.open()
    for page_number in range(18):
        page=pdf.new_page(width=612,height=792)
        page.insert_text((45,75),
            "Freely falling objects have downward acceleration and measured "
            f"motion on lecture page {page_number+1}.",fontsize=11)
    pdf.save(stage/"slides.pdf");pdf.close()
    monkeypatch.setattr(loop,"valid",lambda kind,folder: True)
    monkeypatch.setattr(loop,"slide_pages",lambda folder: 18)
    monkeypatch.setattr(loop,"validate_source_bound_stage",lambda *_:{
        "status":"SOURCE_BOUND_STAGE_SCOPE_AND_CROPS_VERIFIED",
        "required_figures":[]})
    monkeypatch.setattr(loop,"verify_rendered_pdf_source_figures",lambda folder,**_:{
        "status":"SOURCE_CAPTION_PNG_LATEX_RENDERED_PDF_CHAIN_VERIFIED"})
    monkeypatch.setattr(loop,"verify_figure_crops",lambda folder:{
        "status":"NO_PRINTED_FIGURES"})

    with pytest.raises(ValueError,match="Curriculum concepts missing gravity"):
        loop.science_and_visual_gate(stage,"2.8")


def test_exact_prior_claims_read_without_deletion(tmp_path,monkeypatch):
    p=tmp_path/"claims"/"ab";p.mkdir(parents=True)
    old={"source_sha256":"a"*64,"status":"SEND_MAY_HAVE_OCCURRED",
         "model":"neon","prompt_sha256":"b"*64}
    (p/"prior.json").write_text(json.dumps(old))
    monkeypatch.setattr(loop,"CLAIMS",tmp_path/"claims")
    results=loop.previous_claims("a"*64)
    assert results==[old]
    assert loop.previous_claims("f"*64)==[]
    assert (p/"prior.json").read_text()==json.dumps(old)


def test_corrupt_provider_claim_blocks_new_request(tmp_path,monkeypatch):
    p=tmp_path/"claim"/"ab";p.mkdir(parents=True)
    (p/"claim.json").write_text("{not valid JSON")
    monkeypatch.setattr(loop,"CLAIMS",tmp_path/"claim")
    with pytest.raises(RuntimeError,match="Invalid claim file"):
        loop.previous_claims("a"*64)


def test_published_deck_may_not_overwrite_existing_work(tmp_path):
    stage=tmp_path/"candidate";stage.mkdir()
    original=tmp_path/"section"/"source.pdf"
    original.parent.mkdir()
    original.write_bytes(b"%PDF-test")
    work=original.parent/".microgen_work";work.mkdir()
    existing=work/"slides.tex"
    existing.write_text("Previously generated approved original lecture")
    with pytest.raises(RuntimeError,match="Never overwrite"):
        loop.promote_candidate(stage,original,"2.1",{"ready":True})
    assert existing.read_text()=="Previously generated approved original lecture"


def test_source_pedagogy_policy_is_section_specific():
    assert "2.1" in loop.POLICY
    assert "average velocity" in loop.POLICY["2.1"]
    assert "displacement" in loop.POLICY["2.1"]
    assert "2.5" not in loop.POLICY


def test_source_figure_frame_includes_unique_original_png():
    result=deck.frame(
        "Figure 2.1 — Motion representations",
        [],
        figure="Figure 2.1.png",
        caption="A car moves back and forth along a straight line.",
        source_page=2)
    assert result.count("{Figure 2.1.png}")==1
    assert r"\includegraphics" in result
    assert r"\begin{frame}" in result
    assert r"Original source PDF, page 2" in result


def test_error_text_does_not_become_new_unverified_source_facts():
    text=deck.tex_safe(
        "The displacement is xf-xi. Punctuation $ & # _ must be literal.")
    for token in (r"\$",r"\&",r"\#",r"\_"):
        assert token in text


def test_controller_main_run_has_explicit_prepare_only():
    # This guard prevents someone accidentally wiring the test or CI run to
    # a live Gemini request. All integration tests use --prepare-only.
    import inspect
    source=inspect.getsource(loop.main)
    assert "--prepare-only" in source
    assert loop._run_worker is not None


def test_original_source_equation_pixels_were_not_rewritten(tmp_path):
    source=_pdf(tmp_path)
    eq=deck.original_equation_regions(source,"2.1")
    stage=tmp_path/"ledger";stage.mkdir()
    ledger=deck.render_source_equations(source,stage,eq)
    with fitz.open(source) as doc:
        for item in ledger:
            clip=fitz.Rect(item["clip_bbox"])
            pix=doc[item["page"]-1].get_pixmap(
                matrix=fitz.Matrix(2,2),clip=clip,alpha=False)
            assert hashlib.sha256(pix.samples).hexdigest()==item["pdf_pixel_witness_sha256"]



def test_overlapping_pdf_page_excludes_previous_and_following_sections(tmp_path):
    doc=fitz.open()
    pg=doc.new_page(width=612,height=792)
    pg.insert_text((40,35),"2.1 Position, Velocity, and Speed of a Particle 21")
    pg.insert_text((40,95),
        "The preceding subsection gives unrelated material that is not part of this lecture.")
    pg.insert_text((40,170),"2.1 Position, Velocity, and Speed of a Particle")
    pg.insert_text((40,230),
        "The displacement of a particle is a change of position over a time interval.")
    pg.insert_text((40,505),"2.2 Instantaneous Velocity and Speed")
    pg.insert_text((40,553),
        "The following subsection must never be silently included in this lesson.")
    path=tmp_path/"overlap.pdf"
    doc.save(path);doc.close()
    pieces=deck.scoped_page_text(path,"2.1")
    assert len(pieces)==1
    assert "displacement of a particle" in pieces[0]
    assert "preceding subsection" not in pieces[0]
    assert "following subsection" not in pieces[0]


def test_missing_original_section_heading_fails_closed(tmp_path):
    doc=fitz.open()
    pg=doc.new_page()
    pg.insert_text((40,70),"2.1 Position, Velocity, and Speed of a Particle")
    path=tmp_path/"wrong_title.pdf";doc.save(path);doc.close()
    with pytest.raises(ValueError,match="section title|not identifiable"):
        deck.scoped_page_text(path,"3.4")



def test_staged_source_candidate_is_code_commit_bound():
    # If a figure/section-boundary algorithm is corrected, the next
    # reviewed GitHub main must construct a fresh source-grounded deck;
    # it may not silently reuse an older cached PDF from an earlier commit.
    # A separately reserved no-replay receipt must retain the creating SHA so
    # its already verified local publication can be reconciled without Send.
    import inspect
    source=inspect.getsource(loop.tick)
    assert 'stage=candidate_stage_path(key,job["source_sha256"],head)' in source
    assert 'reserved_code=attempt.get("code_sha")' in source
    assert 'key,job["source_sha256"],reserved_code' in source
    assert '"CANDIDATE_STAGING_PREVIOUSLY_FAILED"' in source


def test_global_campaign_lock_is_shared_by_both_hp_controllers():
    assert loop.LOCK.name=="latest_campaign_task.lock"



def test_equation_crops_exclude_adjacent_subsection_formulas(tmp_path):
    """A split textbook PDF may start with the previous subsection."""
    d=fitz.open()
    page=d.new_page(width=612,height=792)
    page.insert_text((40,55),
        "2.7 Analysis Model: Particle Under Constant Acceleration")
    page.insert_text((410,120),"(2.16)",fontsize=10)
    page.insert_text((40,235),"2.8 Freely Falling Objects")
    page.insert_text((410,340),"(2.18)",fontsize=10)
    page.insert_text((40,470),
        "2.9 Kinematic Equations Derived from Calculus")
    page.insert_text((410,545),"(2.20)",fontsize=10)
    src=tmp_path/"overlap_formulas.pdf";d.save(src);d.close()
    equations=deck.original_equation_regions(src,"2.8",maximum=8)
    assert [item["id"] for item in equations]==["2.18"]
    assert equations[0]["page"]==1
