"""No network, no external model: original-PDF figure-handoff regression."""
import json
from pathlib import Path

import pytest

from selenium_pipeline import hp_source_figure_handoff_repair_v1 as fix
from selenium_pipeline import hp_long_horizon_source_recovery_v1 as controller


def _make(tmp_path,monkeypatch):
    section=tmp_path/"2.1";section.mkdir()
    work=section/".microgen_work";work.mkdir()
    src=b"%PDF-original-source-fixed-bytes"
    (section/"source.pdf").write_bytes(src)
    (work/"source.pdf").write_bytes(src)
    (work/"Figure 2.1.png").write_bytes(b"original-source-exact-pixels-not-watermarked")
    manifest={"schema_version":1,"source_sha256":fix.sha256(section/"source.pdf"),
        "source_caption_count":1,"figure_count":1,
        "figures":[{"id":"2.1","filename":"Figure 2.1.png",
                   "crop_png_sha256":fix.sha256(work/"Figure 2.1.png")}]}
    (work/"source_figure_chain_v1.json").write_text(json.dumps(manifest))
    (work/"slides.pdf").write_bytes(b"%PDF-placeholder-same-hash")
    (work/"slides.tex").write_text(r"\includegraphics{Figure 2.1.png}")
    (section/"slides.pdf").write_bytes((work/"slides.pdf").read_bytes())
    (section/"slides.tex").write_text((work/"slides.tex").read_text())
    provenance={"method":"ORIGINAL_PDF_EXCERPT_DECK_ZERO_GEMINI_SLIDE_SENDS",
                "source_sha256":fix.sha256(section/"source.pdf"),
                "subchapter":"2.1",
                "slides_pdf_sha256":fix.sha256(work/"slides.pdf")}
    (section/"source_excerpt_lecture_provenance_v1.json").write_text(json.dumps(provenance))
    def verify(folder):
        folder=Path(folder)
        if not (folder/"source_figure_chain_v1.json").exists():
            raise ValueError("Missing source_figure_chain_v1.json for printed figures")
        record=json.loads((folder/"source_figure_chain_v1.json").read_text())
        assert record["source_sha256"]==fix.sha256(folder/"source.pdf")
        assert fix.sha256(folder/"Figure 2.1.png")==record["figures"][0]["crop_png_sha256"]
        return {"status":"ALL_PRINTED_SOURCE_FIGURE_CROPS_VERIFIED"}
    def render(folder):
        verify(folder)
        return {"status":"SOURCE_CAPTION_PNG_LATEX_RENDERED_PDF_CHAIN_VERIFIED"}
    monkeypatch.setattr(fix,"verify_figure_crops",verify)
    monkeypatch.setattr(fix,"verify_rendered_pdf_source_figures",render)
    return section,work,provenance


def test_missing_fig_manifest_repaired_from_exact_original(tmp_path,monkeypatch):
    section,work,_=_make(tmp_path,monkeypatch)
    result=fix.reconcile_source_figure_handoff(work,section)
    assert result["status"]=="EXACT_ORIGINAL_SOURCE_FIGURE_HANDOFF_VERIFIED"
    assert result["figure_count"]==1
    assert result["rendered_pdf_verified"]
    assert fix.sha256(section/"source_figure_chain_v1.json")==fix.sha256(work/"source_figure_chain_v1.json")
    assert fix.sha256(section/"Figure 2.1.png")==fix.sha256(work/"Figure 2.1.png")
    # Second run is purely idempotent, not another source creation.
    another=fix.reconcile_source_figure_handoff(work,section)
    assert all(status=="ALREADY_MATCHES" for status in another["published"].values())


def test_existing_different_original_graphic_quarantined(tmp_path,monkeypatch):
    section,work,_=_make(tmp_path,monkeypatch)
    (section/"Figure 2.1.png").write_bytes(b"unauthorized modified figure")
    with pytest.raises(ValueError,match="Refusing to overwrite mismatched"):
        fix.reconcile_source_figure_handoff(work,section,verify_rendered=False)
    assert (section/"Figure 2.1.png").read_bytes()==b"unauthorized modified figure"


def test_corrupt_figure_ledger_fails_closed(tmp_path,monkeypatch):
    section,work,_=_make(tmp_path,monkeypatch)
    record=json.loads((work/"source_figure_chain_v1.json").read_text())
    record["source_sha256"]="0"*64
    (work/"source_figure_chain_v1.json").write_text(json.dumps(record))
    with pytest.raises(AssertionError):
        fix.reconcile_source_figure_handoff(work,section)


def _presend(tmp_path,monkeypatch):
    section,work,prov=_make(tmp_path,monkeypatch)
    log=tmp_path/"old_failure.log"
    log.write_text(
      "stage: narration\nstage: script_qa\nstage: tts\n"
      "Traceback (most recent call last):\n"
      "  File selenium_pipeline.figure_audit.py\n"
      "  in enforce_graphics\n"
      "FigureChainError: Missing source_figure_chain_v1.json for printed figures\n")
    claim=[{"source_sha256":prov["source_sha256"],
      "status":"SEND_MAY_HAVE_OCCURRED","model":"neon"}]
    receipt={"subchapter":"2.1","source_sha256":prov["source_sha256"],
       "status":"RECOVERY_RESERVED_NO_REPLAY"}
    def check(log=log,claim=claim,receipt=receipt,exit_code=1):
        return fix.confirmed_presend_manifest_failure(
          log,work=work,lecture=section,
          source_sha256=prov["source_sha256"],preceding_claims=claim,
          prior_worker_exit=exit_code,
          prior_subchapter="2.1",prior_source_receipt=receipt)
    return section,work,log,claim,receipt,check


def test_exact_missing_manifest_exit_before_send_recovery_eligible(tmp_path,monkeypatch):
    *_,check=_presend(tmp_path,monkeypatch)
    assert check()


def test_provider_send_in_prior_log_refuses_replay(tmp_path,monkeypatch):
    section,work,log,claim,receipt,check=_presend(tmp_path,monkeypatch)
    log.write_text(log.read_text()+"\nGemini submission registered via new-user-turn+composer-cleared")
    assert not check()


def test_valid_previous_narration_blocks_recovery(tmp_path,monkeypatch):
    section,work,log,claim,receipt,check=_presend(tmp_path,monkeypatch)
    (work/"script.txt").write_text("Previously generated real model narration")
    assert not check()


def test_wrong_source_or_extra_claim_refuses(tmp_path,monkeypatch):
    section,work,log,claim,receipt,check=_presend(tmp_path,monkeypatch)
    source_sha=claim[0]["source_sha256"]
    claim.append({"source_sha256":source_sha,"status":"SEND_MAY_HAVE_OCCURRED","model":"flash"})
    assert not check()


def test_prior_provider_worker_succeeded_cannot_trigger_retry(tmp_path,monkeypatch):
    section,work,log,claim,receipt,check=_presend(tmp_path,monkeypatch)
    assert not fix.confirmed_presend_manifest_failure(
        log,work=work,lecture=section,source_sha256=claim[0]["source_sha256"],
        preceding_claims=claim,prior_worker_exit=0,
        prior_subchapter="2.1",prior_source_receipt=receipt)


def test_controller_calls_preflight_and_shared_lock():
    import inspect
    code=inspect.getsource(controller.tick)
    assert "resume_verified_presend_source_figure_handoff" in code
    body=inspect.getsource(controller.promote_candidate)
    assert "reconcile_source_figure_handoff" in body
    assert controller.LOCK.name=="latest_campaign_task.lock"
