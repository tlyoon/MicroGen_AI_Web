"""Reserved provider claims may reconcile exact local stages, never replay."""
from __future__ import annotations

import inspect
import json
import shutil

import fitz
import pytest

from selenium_pipeline import hp_long_horizon_source_recovery_v1 as recovery
from selenium_pipeline import source_pdf_safe_excerpt_deck_v1 as source_deck


def _reserved_stage(tmp_path,monkeypatch):
    section=tmp_path/"7"/"7.4"
    work=section/".microgen_work"
    stage=tmp_path/"campaign"/"stage_7_4"
    for folder in (work,stage):
        folder.mkdir(parents=True,exist_ok=True)
    source=b"%PDF-immutable-section-7.4-source-evidence"
    (section/"source.pdf").write_bytes(source)
    (work/"source.pdf").write_bytes(source)
    (stage/"source.pdf").write_bytes(source)
    for name,data in (
        ("slides.tex",b"source-bound exact latex"),
        ("slides.pdf",b"%PDF-source-bound exact rendered deck"),
        ("Equation 7.7.png",b"original equation pixels"),
    ):
        (stage/name).write_bytes(data)
        (work/name).write_bytes(data)
    (work/"Figure 7.7.png").write_bytes(b"original source figure pixels")
    ledger={"source_sha256":recovery.sha(section/"source.pdf"),
            "figures":[{"filename":"Figure 7.7.png"}]}
    (work/"source_figure_chain_v1.json").write_text(json.dumps(ledger))
    proof={
        "status":"ORIGINAL_PDF_EXCERPT_DECK_STAGED_VERIFIED",
        "delivery_status":"STAGED_ONLY_NOT_COMPLETED",
        "subchapter":"7.4",
        "source_sha256":recovery.sha(section/"source.pdf"),
        "slide_pdf_sha256":recovery.sha(stage/"slides.pdf"),
        "slide_tex_sha256":recovery.sha(stage/"slides.tex"),
        "new_gemini_slide_requests":0,
        "source_figure_count":1,
        "figure_ids":["7.7"],
        "source_equation_count":1,
        "original_equations":[{
            "id":"7.7","page":1,"clip_bbox":[1,1,20,20],
            "filename":"Equation 7.7.png",
            "sha256":recovery.sha(stage/"Equation 7.7.png"),
            "source_sha256":recovery.sha(section/"source.pdf"),
        }],
    }
    (stage/"source_excerpt_deck_verification_v1.json").write_text(
        json.dumps(proof))
    attempt={"subchapter":"7.4","status":"RECOVERY_RESERVED_NO_REPLAY",
             "reserved":True,"source_sha256":proof["source_sha256"],
             "code_sha":"1ab553f88d96f507b8ae272217c73ab1d2cb13eb"}
    gate={"pedagogy_source_concepts":"PASS","original_figures":"PASS",
          "rendered_layout":"PASS","full_lecture_production":"NOT_STARTED"}
    monkeypatch.setattr(recovery,"science_and_visual_gate",lambda *_:dict(gate))
    monkeypatch.setattr(recovery,"verify_figure_crops",lambda folder:{
        "status":"ALL_PRINTED_SOURCE_FIGURE_CROPS_VERIFIED"})
    monkeypatch.setattr(recovery,"verify_rendered_pdf_source_figures",lambda folder,**_:{
        "status":"SOURCE_CAPTION_PNG_LATEX_RENDERED_PDF_CHAIN_VERIFIED"})
    monkeypatch.setattr(recovery,"scoped_source_figure_captions",lambda *_:[
        {"id":"7.7","filename":"Figure 7.7.png"}])
    monkeypatch.setattr(recovery,"verify_source_equation_crops",lambda *_:{
        "status":"ORIGINAL_PDF_EQUATION_CROPS_VERIFIED"})

    def handoff(work_folder,section_folder,*,verify_rendered=True,
                required_figures=None):
        published={}
        for name in ("Figure 7.7.png","source_figure_chain_v1.json"):
            original=work_folder/name
            target=section_folder/name
            if target.exists():
                if recovery.sha(target)!=recovery.sha(original):
                    raise ValueError("source figure mismatch")
                published[name]="ALREADY_MATCHES"
            else:
                shutil.copy2(original,target)
                published[name]="PUBLISHED_EXACT_SHA"
        return {"status":"EXACT_ORIGINAL_SOURCE_FIGURE_HANDOFF_VERIFIED",
                "rendered_pdf_verified":verify_rendered,
                "published":published}
    monkeypatch.setattr(recovery,"reconcile_source_figure_handoff",handoff)
    return section,work,stage,proof,attempt


def test_reserved_7_4_stage_is_published_without_replay_or_completion(
        tmp_path,monkeypatch):
    section,work,stage,proof,attempt=_reserved_stage(tmp_path,monkeypatch)
    monkeypatch.setattr(recovery,"_run_worker",lambda *a,**k:
        pytest.fail("reserved reconciliation must not start narration"))

    result=recovery.reconcile_reserved_stage_publication(
        stage,section/"source.pdf","7.4",attempt)

    assert result["status"]==(
        "RESERVED_STAGE_PUBLICATION_RECONCILED_NO_PROVIDER_REPLAY")
    assert result["provider_outcome"]=="UNKNOWN_PRESERVED"
    assert result["provider_submission_replay_authorized"] is False
    assert result["narration_started_by_reconciliation"] is False
    assert result["completion_authorized"] is False
    assert result["delivery_status"]=="STAGED_ONLY_NOT_COMPLETED"
    # The durable reconciliation receipt must contain the final rendered
    # figure proof, not the preliminary handoff that intentionally runs
    # before the section slide PDF exists.
    assert result["source_figure_handoff"]["rendered_pdf_verified"] is True
    assert set(result["source_figure_handoff"]["published"].values())=={
        "ALREADY_MATCHES"}
    for name in ("slides.tex","slides.pdf","Equation 7.7.png"):
        assert recovery.sha(section/name)==recovery.sha(stage/name)
    assert recovery.sha(section/"Figure 7.7.png")==recovery.sha(work/"Figure 7.7.png")
    provenance=json.loads(
        (section/"source_excerpt_lecture_provenance_v1.json").read_text())
    assert provenance["slides_pdf_sha256"]==proof["slide_pdf_sha256"]
    assert provenance["new_slide_requests"]==0
    assert not (section/"script.txt").exists()
    assert not (section/"gemini_narration_transport_attempts.json").exists()
    assert not (section/".microgen_completion.json").exists()

    # Reconciliation is deterministic and idempotent; the reservation is not
    # cleared and a scheduler restart cannot turn it into another Send.
    assert recovery.reconcile_reserved_stage_publication(
        stage,section/"source.pdf","7.4",attempt)==result
    assert attempt["status"]=="RECOVERY_RESERVED_NO_REPLAY"
    assert attempt["reserved"] is True


def test_next_subsection_figure_fault_preserves_reservation_and_gate(
        tmp_path,monkeypatch):
    section,_,stage,_,attempt=_reserved_stage(tmp_path,monkeypatch)
    proof_path=stage/"source_excerpt_deck_verification_v1.json"
    proof=json.loads(proof_path.read_text())
    # Reproduce the saved 7.4 candidate: its global source-PDF inventory
    # admitted Figure 7.13 even though that caption is below the printed 7.5
    # heading.  Hash consistency alone must never authorize publication.
    proof["figure_ids"]=["7.7","7.13"]
    proof["source_figure_count"]=2
    proof_path.write_text(json.dumps(proof))

    with pytest.raises(ValueError,match="cross printed subsection boundary"):
        recovery.reconcile_reserved_stage_publication(
            stage,section/"source.pdf","7.4",attempt)

    assert not (section/"slides.pdf").exists()
    assert not (section/"source_excerpt_lecture_provenance_v1.json").exists()
    assert not (section/".microgen_completion.json").exists()
    assert attempt["status"]=="RECOVERY_RESERVED_NO_REPLAY"
    assert attempt["reserved"] is True


def test_changed_work_deck_fault_injection_preserves_original_gate(
        tmp_path,monkeypatch):
    section,_,stage,_,attempt=_reserved_stage(tmp_path,monkeypatch)
    work=section/".microgen_work"
    (work/"slides.pdf").write_bytes(b"changed unverified deck")

    with pytest.raises(ValueError,match="differs from verified stage"):
        recovery.reconcile_reserved_stage_publication(
            stage,section/"source.pdf","7.4",attempt)

    assert not (section/"slides.pdf").exists()
    assert not (section/"source_excerpt_lecture_provenance_v1.json").exists()
    assert not (section/".microgen_completion.json").exists()
    assert attempt["reserved"] is True


def test_non_staged_delivery_claim_cannot_use_reconciliation(
        tmp_path,monkeypatch):
    section,_,stage,_,attempt=_reserved_stage(tmp_path,monkeypatch)
    path=stage/"source_excerpt_deck_verification_v1.json"
    proof=json.loads(path.read_text())
    proof["delivery_status"]="COMPLETED"
    path.write_text(json.dumps(proof))

    with pytest.raises(ValueError,match="verified stage-only"):
        recovery.reconcile_reserved_stage_publication(
            stage,section/"source.pdf","7.4",attempt)
    assert not (section/".microgen_completion.json").exists()


def test_controller_routes_reserved_work_only_to_stage_reconciliation():
    body=inspect.getsource(recovery.tick)
    assert "reconcile_reserved_stage_publication" in body
    assert "reserved_code=attempt.get" in body
    function=inspect.getsource(recovery.reconcile_reserved_stage_publication)
    assert "_run_worker" not in function
    assert '"completion_authorized":False' in function


def test_reserved_stage_uses_creating_commit_after_main_advances(
        tmp_path,monkeypatch):
    monkeypatch.setattr(recovery,"ARTIFACTS",tmp_path/"artifacts")
    source_sha="a"*64
    reserved_sha="1ab553f88d96f507b8ae272217c73ab1d2cb13eb"
    repaired_main_sha="b"*40
    reserved=recovery.candidate_stage_path("7.4",source_sha,reserved_sha)
    current=recovery.candidate_stage_path("7.4",source_sha,repaired_main_sha)
    assert reserved.name=="stage_7_4_aaaaaaaaaaaa_1ab553f88d96"
    assert current.name=="stage_7_4_aaaaaaaaaaaa_bbbbbbbbbbbb"
    assert reserved!=current


def test_source_figure_scope_stops_at_next_printed_subsection(tmp_path):
    source=tmp_path/"source.pdf"
    document=fitz.open()
    page=document.new_page(width=612,height=792)
    page.insert_text((72,90),"7.4 Work Done by a Varying Force",
                     fontname="hebo",fontsize=16)
    page.insert_text((72,210),"Figure 7.12 In-section spring figure.",
                     fontname="hebo",fontsize=10)
    page.insert_text((72,360),
                     "7.5 Kinetic Energy and the Work-Kinetic Energy Theorem",
                     fontname="hebo",fontsize=16)
    page.insert_text((72,470),"Figure 7.13 Next-section motion figure.",
                     fontname="hebo",fontsize=10)
    document.save(source)
    document.close()

    all_rows=source_deck.printed_source_captions(source)
    scoped=source_deck.scoped_source_figure_captions(
        source,"7.4",all_rows)

    assert [row["id"] for row in all_rows]==["7.12","7.13"]
    assert [row["id"] for row in scoped]==["7.12"]


def test_equation_crop_uses_source_glyph_extent_and_rejects_edge_cut(
        tmp_path):
    source=tmp_path/"source.pdf"
    document=fitz.open()
    page=document.new_page(width=612,height=792)
    page.insert_text((72,90),"7.4 Work Done by a Varying Force",
                     fontname="hebo",fontsize=16)
    page.insert_text((72,210),
                     "W = integral of the varying force over displacement",
                     fontsize=12)
    page.insert_text((480,210),"(7.7)",fontsize=12)
    document.save(source)
    document.close()

    rows=source_deck.original_equation_regions(source,"7.4")
    assert len(rows)==1
    assert rows[0]["clip_bbox"][0]<72
    stage=tmp_path/"stage"
    stage.mkdir()
    evidence=source_deck.render_source_equations(source,stage,rows)
    assert source_deck.verify_source_equation_crops(
        source,stage,evidence)["crop_boundaries_clear"] is True

    clipped=dict(rows[0])
    clipped["clip_bbox"]=list(clipped["clip_bbox"])
    clipped["clip_bbox"][0]=80
    clipped_stage=tmp_path/"clipped"
    clipped_stage.mkdir()
    with pytest.raises(ValueError,match="touches crop boundary"):
        source_deck.render_source_equations(
            source,clipped_stage,[clipped])
