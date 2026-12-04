"""Reserved provider claims may reconcile exact local stages, never replay."""
from __future__ import annotations

import inspect
import hashlib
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
    (stage/"source_figure_chain_v1.json").write_text(json.dumps(ledger))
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
        "used_statement_count":1,
        "used_statement_sha256":[hashlib.sha256(
            b"Reserved source statement.").hexdigest()],
        "slides":18,
        "original_source_figure_chain":"PASS",
        "rendered_original_source_figure_chain":"PASS",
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
    monkeypatch.setattr(recovery,"source_sentences",lambda *_:[
        ("Reserved source statement.",1)])
    monkeypatch.setattr(recovery,"original_equation_regions",lambda *_:[{
        "id":"7.7","page":1,"clip_bbox":[1,1,20,20],
        "filename":"Equation 7.7.png"}])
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


def _claim_bound_stage(tmp_path,monkeypatch):
    section,work,stage,proof,attempt=_reserved_stage(tmp_path,monkeypatch)
    monkeypatch.setattr(recovery,"ARTIFACTS",tmp_path/"campaign")
    reserved=recovery.candidate_stage_path(
        "7.4",proof["source_sha256"],attempt["code_sha"])
    stage.rename(reserved)
    return section,work,reserved,proof,attempt


def _source_only_repaired_renderer(old_stage,*,keep_cross_boundary=False,
                                   drop_equation=False):
    def render(source,work,stage,key,expected_source_sha256,**_):
        stage.mkdir(parents=True)
        names=["source.pdf","source_figure_chain_v1.json"]
        if not drop_equation:
            names.append("Equation 7.7.png")
        for name in names:
            shutil.copy2(old_stage/name,stage/name)
        (stage/"slides.tex").write_bytes(b"corrected scoped source-only latex")
        (stage/"slides.pdf").write_bytes(
            b"%PDF-corrected scoped source-only rendered deck")
        old=json.loads((old_stage/
            "source_excerpt_deck_verification_v1.json").read_text())
        proof={**old,
            "figure_ids":(["7.7","7.13"] if keep_cross_boundary
                          else ["7.7"]),
            "source_figure_count":(2 if keep_cross_boundary else 1),
            "slide_tex_sha256":recovery.sha(stage/"slides.tex"),
            "slide_pdf_sha256":recovery.sha(stage/"slides.pdf"),
        }
        if drop_equation:
            proof["original_equations"]=[]
            proof["source_equation_count"]=0
        return proof
    return render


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


def test_cross_subsection_reserved_stage_rebuilds_locally_without_replay(
        tmp_path,monkeypatch):
    section,work,stage,_,attempt=_claim_bound_stage(tmp_path,monkeypatch)
    path=stage/"source_excerpt_deck_verification_v1.json"
    old=json.loads(path.read_text())
    old["figure_ids"]=["7.7","7.13"]
    old["source_figure_count"]=2
    path.write_text(json.dumps(old))
    old_deck_sha=recovery.sha(stage/"slides.pdf")
    monkeypatch.setattr(recovery,"render_source_deck",
        _source_only_repaired_renderer(stage))
    monkeypatch.setattr(recovery,"_run_worker",lambda *a,**k:
        pytest.fail("source-only stage repair must not start narration"))
    current_code="b"*40

    result=recovery.reconcile_reserved_stage_with_source_rebuild(
        stage,section/"source.pdf","7.4",attempt,current_code,
        required_concepts=("varying force","work"))

    current=recovery.candidate_stage_path(
        "7.4",attempt["source_sha256"],current_code)
    assert result["status"]==(
        "RESERVED_SOURCE_STAGE_REBUILT_AND_RECONCILED_NO_PROVIDER_REPLAY")
    assert result["local_source_stage_rebuilt"] is True
    assert result["provider_outcome"]=="UNKNOWN_PRESERVED"
    assert result["provider_submission_replay_authorized"] is False
    assert result["narration_started_by_reconciliation"] is False
    assert result["completion_authorized"] is False
    assert result["delivery_status"]=="STAGED_ONLY_NOT_COMPLETED"
    assert recovery.sha(stage/"slides.pdf")==old_deck_sha
    assert recovery.sha(work/"slides.pdf")==recovery.sha(current/"slides.pdf")
    assert recovery.sha(section/"slides.pdf")==recovery.sha(current/"slides.pdf")
    assert recovery.sha(section/"slides.pdf")!=old_deck_sha
    assert not (section/"script.txt").exists()
    assert not (section/"gemini_narration_transport_attempts.json").exists()
    assert not (section/".microgen_completion.json").exists()
    assert attempt["status"]=="RECOVERY_RESERVED_NO_REPLAY"
    assert attempt["reserved"] is True

    # A scheduler restart consumes the same current-code stage and receipt;
    # it neither rebuilds again nor turns the preserved claim into a Send.
    assert recovery.reconcile_reserved_stage_with_source_rebuild(
        stage,section/"source.pdf","7.4",attempt,current_code,
        required_concepts=("varying force","work"))==result


def test_currently_valid_reserved_stage_is_published_without_rebuild(
        tmp_path,monkeypatch):
    section,_,stage,proof,attempt=_claim_bound_stage(tmp_path,monkeypatch)
    monkeypatch.setattr(recovery,"render_source_deck",lambda *a,**k:
        pytest.fail("a currently valid reserved stage must not be rebuilt"))
    current_code="e"*40

    result=recovery.reconcile_reserved_stage_with_source_rebuild(
        stage,section/"source.pdf","7.4",attempt,current_code,
        required_concepts=("varying force","work"))

    assert result["status"]==(
        "RESERVED_STAGE_PUBLICATION_RECONCILED_NO_PROVIDER_REPLAY")
    assert recovery.sha(section/"slides.pdf")==proof["slide_pdf_sha256"]
    assert not recovery.candidate_stage_path(
        "7.4",attempt["source_sha256"],current_code).exists()
    assert result["completion_authorized"] is False
    assert attempt["status"]=="RECOVERY_RESERVED_NO_REPLAY"


def test_rebuilt_stage_cross_boundary_fault_keeps_old_work_and_gate(
        tmp_path,monkeypatch):
    section,work,stage,_,attempt=_claim_bound_stage(tmp_path,monkeypatch)
    path=stage/"source_excerpt_deck_verification_v1.json"
    old=json.loads(path.read_text())
    old["figure_ids"]=["7.7","7.13"]
    old["source_figure_count"]=2
    path.write_text(json.dumps(old))
    old_work_sha=recovery.sha(work/"slides.pdf")
    monkeypatch.setattr(recovery,"render_source_deck",
        _source_only_repaired_renderer(stage,keep_cross_boundary=True))
    monkeypatch.setattr(recovery,"_run_worker",lambda *a,**k:
        pytest.fail("failed rebuilt stage must not start narration"))

    with pytest.raises(ValueError,match="cross printed subsection boundary"):
        recovery.reconcile_reserved_stage_with_source_rebuild(
            stage,section/"source.pdf","7.4",attempt,"c"*40,
            required_concepts=("varying force","work"))

    assert recovery.sha(work/"slides.pdf")==old_work_sha
    assert not (section/"slides.pdf").exists()
    assert not (section/"source_excerpt_lecture_provenance_v1.json").exists()
    assert not (section/".microgen_completion.json").exists()
    assert attempt["status"]=="RECOVERY_RESERVED_NO_REPLAY"
    assert attempt["reserved"] is True


def test_reserved_narration_evidence_blocks_even_source_only_rebuild(
        tmp_path,monkeypatch):
    section,work,stage,_,attempt=_claim_bound_stage(tmp_path,monkeypatch)
    path=stage/"source_excerpt_deck_verification_v1.json"
    old=json.loads(path.read_text())
    old["figure_ids"]=["7.7","7.13"]
    old["source_figure_count"]=2
    path.write_text(json.dumps(old))
    (work/"gemini_narration_transport_attempts.json").write_text(
        json.dumps({"status":"SEND_MAY_HAVE_OCCURRED"}))
    monkeypatch.setattr(recovery,"render_source_deck",lambda *a,**k:
        pytest.fail("narration evidence must block local deck replacement"))

    with pytest.raises(ValueError,match="narration/provider evidence"):
        recovery.reconcile_reserved_stage_with_source_rebuild(
            stage,section/"source.pdf","7.4",attempt,"d"*40,
            required_concepts=("varying force","work"))

    assert not (section/"slides.pdf").exists()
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
    assert "reconcile_reserved_stage_with_source_rebuild" in body
    assert "reserved_code=attempt.get" in body
    function=inspect.getsource(recovery.reconcile_reserved_stage_publication)
    assert "_run_worker" not in function
    assert '"completion_authorized":False' in function
    rebuild=inspect.getsource(
        recovery.reconcile_reserved_stage_with_source_rebuild)
    assert "_run_worker" not in rebuild
    assert "render_source_deck" in rebuild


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


def test_terminal_section_summary_contamination_keeps_reserved_gate_closed(
        tmp_path):
    """Reproduce 7.9: Summary has no numbered 7.10 boundary."""
    source=tmp_path/"source.pdf"
    document=fitz.open()
    page=document.new_page(width=612,height=792)
    in_scope=("Energy diagrams show how potential energy changes with the "
              "position of a system member. Stable equilibrium returns a "
              "displaced system toward its minimum potential energy "
              "configuration when released.")
    summary=("The scalar product chapter summary describes two vectors and "
             "their distributive mathematical relationship in detail.")
    page.insert_text((72,70),
        "7.9 Energy Diagrams and Equilibrium of a System",fontsize=16)
    page.insert_textbox(fitz.Rect(72,120,540,175),in_scope,fontsize=10)
    page.insert_text((36,300),"Summary",fontsize=18)
    page.insert_textbox(fitz.Rect(72,350,540,405),summary,fontsize=10)
    page.insert_text((300,450),"A dot B = AB cos theta",fontsize=11)
    page.insert_text((500,450),"(7.2)",fontsize=11)
    document.save(source)
    document.close()

    scoped=source_deck.scoped_page_text(source,"7.9")
    assert in_scope in source_deck.clean_source_text(scoped[0])
    assert "Summary" not in scoped[0]
    assert "scalar product" not in scoped[0]
    assert source_deck.original_equation_regions(source,"7.9")==[]
    assert source_deck.scoped_page_vertical_bounds(source,"7.9")[0][1]<301
    eligible=source_deck.source_sentences(source,"7.9")
    # Both genuine 7.9 sentences are eligible; the Summary is not.
    assert len(eligible)==2
    assert all(sentence in in_scope for sentence,_ in eligible)
    assert all("scalar product" not in sentence for sentence,_ in eligible)

    stage=tmp_path/"reserved_stage"
    stage.mkdir()
    shutil.copy2(source,stage/"source.pdf")
    stale_equation={"id":"7.2","page":1,
        "clip_bbox":[275.0,430.0,550.0,475.0],
        "filename":"Equation 7.2.png"}
    proof={"source_sha256":recovery.sha(source),
        "figure_ids":[],"source_figure_count":0,
        "used_statement_count":2,
        "used_statement_sha256":[
            hashlib.sha256(eligible[0][0].encode("utf8")).hexdigest(),
            hashlib.sha256(summary.encode("utf8")).hexdigest()],
        "original_equations":[stale_equation],"source_equation_count":1}
    attempt={"subchapter":"7.9","status":"RECOVERY_RESERVED_NO_REPLAY",
             "reserved":True,"source_sha256":proof["source_sha256"]}

    with pytest.raises(ValueError,
                       match="statements cross printed subsection boundary"):
        recovery.validate_source_bound_stage(stage,source,"7.9",proof)

    # Even if a stale receipt omitted the contaminated Summary statement, its
    # Summary equation crop is independently rejected by current PDF scope.
    proof["used_statement_count"]=1
    proof["used_statement_sha256"]=proof["used_statement_sha256"][:1]
    with pytest.raises(ValueError,
                       match="equations cross printed subsection boundary"):
        recovery.validate_source_bound_stage(stage,source,"7.9",proof)

    assert attempt["status"]=="RECOVERY_RESERVED_NO_REPLAY"
    assert attempt["reserved"] is True


def test_out_of_scope_equation_is_removed_only_from_authenticated_work(
        tmp_path,monkeypatch):
    section,work,stage,_,attempt=_claim_bound_stage(tmp_path,monkeypatch)
    old_equation_sha=recovery.sha(stage/"Equation 7.7.png")
    # Reproduce 7.9 after Summary scoping: the old reserved receipt contains
    # an end-matter equation, while the rebuilt numbered subsection has none.
    monkeypatch.setattr(recovery,"original_equation_regions",lambda *_:[])
    monkeypatch.setattr(recovery,"render_source_deck",
        _source_only_repaired_renderer(stage,drop_equation=True))
    monkeypatch.setattr(recovery,"_run_worker",lambda *a,**k:
        pytest.fail("equation-scope reconciliation must not start narration"))

    result=recovery.reconcile_reserved_stage_with_source_rebuild(
        stage,section/"source.pdf","7.4",attempt,"f"*40,
        required_concepts=("varying force","work"))

    assert result["status"]==(
        "RESERVED_SOURCE_STAGE_REBUILT_AND_RECONCILED_NO_PROVIDER_REPLAY")
    assert recovery.sha(stage/"Equation 7.7.png")==old_equation_sha
    assert not (work/"Equation 7.7.png").exists()
    assert not (section/"Equation 7.7.png").exists()
    assert result["provider_submission_replay_authorized"] is False
    assert result["completion_authorized"] is False
    assert attempt["status"]=="RECOVERY_RESERVED_NO_REPLAY"
    assert attempt["reserved"] is True


def test_published_out_of_scope_equation_blocks_local_stage_rebuild(
        tmp_path,monkeypatch):
    section,work,stage,_,attempt=_claim_bound_stage(tmp_path,monkeypatch)
    shutil.copy2(stage/"Equation 7.7.png",section/"Equation 7.7.png")
    work_sha=recovery.sha(work/"Equation 7.7.png")
    published_sha=recovery.sha(section/"Equation 7.7.png")
    monkeypatch.setattr(recovery,"original_equation_regions",lambda *_:[])
    monkeypatch.setattr(recovery,"render_source_deck",
        _source_only_repaired_renderer(stage,drop_equation=True))

    with pytest.raises(RuntimeError,
                       match="Never remove published superseded artifact"):
        recovery.reconcile_reserved_stage_with_source_rebuild(
            stage,section/"source.pdf","7.4",attempt,"0"*40,
            required_concepts=("varying force","work"))

    assert recovery.sha(work/"Equation 7.7.png")==work_sha
    assert recovery.sha(section/"Equation 7.7.png")==published_sha
    assert not (section/"slides.pdf").exists()
    assert not (section/".microgen_completion.json").exists()
    assert attempt["status"]=="RECOVERY_RESERVED_NO_REPLAY"
    assert attempt["reserved"] is True
    assert not (tmp_path/".microgen_completion.json").exists()
    assert not (tmp_path/"gemini_narration_transport_attempts.json").exists()


def test_sparse_terminal_section_uses_each_literal_statement_once():
    statements=[(f"Original source statement {index} explains energy clearly.",1)
                for index in range(20)]
    groups=source_deck.partition_source_statements(statements,14)
    flattened=[row for group in groups for row in group]
    assert flattened==statements
    assert all(1<=len(group)<=2 for group in groups)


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
