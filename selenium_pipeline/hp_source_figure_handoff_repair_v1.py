"""Original-PDF figure provenance publication and fail-closed no-Send recovery.

Publishing slides into a lecture folder MUST publish the verified immutable
source_figure_chain_v1.json together with the original source-cropped PNGs.
The scientific/figure validator is deliberately not bypassed.

The optional replay-free resumption is authorized only after proving that
the earlier narration attempt failed BEFORE a provider Send was registered.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil

from .source_caption_figure_chain_v1 import (
    verify_figure_crops,
    verify_rendered_pdf_source_figures,
    FigureChainError,
)


def sha256(path: Path) -> str:
    hasher=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1_048_576),b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _copy_new_or_check_exact(original: Path,target: Path) -> str:
    if original.is_symlink() or not original.is_file():
        raise ValueError("Missing or symlinked source bound asset: "+str(original))
    expected=sha256(original)
    if target.exists() or target.is_symlink():
        if target.is_symlink() or not target.is_file() or sha256(target)!=expected:
            raise ValueError("Refusing to overwrite mismatched existing asset: "+str(target))
        return "ALREADY_MATCHES"
    pending=target.with_name("."+target.name+".source_handoff_pending")
    if pending.exists() or pending.is_symlink():
        raise ValueError("Unreconciled pending copy: "+str(pending))
    shutil.copy2(original,pending)
    if sha256(pending)!=expected:
        raise ValueError("Copied source asset hash mismatch: "+str(pending))
    os.replace(pending,target)
    if sha256(target)!=expected:
        raise ValueError("Source asset published with mismatched bytes: "+str(target))
    return "PUBLISHED_EXACT_SHA"


def reconcile_source_figure_handoff(
        work: Path,section: Path,*,verify_rendered:bool=True,
        required_figures:list[str]|None=None)->dict:
    """No provider calls; reconcile only identical original PDF figure evidence.

    The work manifest and original crop PNGs must already pass the stock
    source-caption check. Every published asset must be exact original-source
    bytes; mismatched files are quarantined, NEVER overwritten.
    """
    work=Path(work)
    section=Path(section)
    source_work=work/"source.pdf"
    source_dest=section/"source.pdf"
    if not source_work.is_file() or not source_dest.is_file():
        raise ValueError("Original source PDF absent")
    if sha256(source_work)!=sha256(source_dest):
        raise ValueError("Original PDF differs between work and lecture directory")
    original=verify_figure_crops(work)
    if original["status"]=="NO_PRINTED_FIGURES":
        return {"status":"NO_PRINTED_SOURCE_FIGURES","figures":0}
    if original["status"]!="ALL_PRINTED_SOURCE_FIGURE_CROPS_VERIFIED":
        raise FigureChainError("Source figure crop ledger was not verified")
    manifest=work/"source_figure_chain_v1.json"
    record=json.loads(manifest.read_text(encoding="utf8"))
    if record.get("source_sha256")!=sha256(source_dest):
        raise ValueError("Source figure ledger SHA mismatch")
    if record.get("source_caption_count")!=len(record.get("figures",[])):
        raise ValueError("Incomplete source figure manifest")
    names=[]
    for row in record["figures"]:
        name=row["filename"]
        if Path(name).name!=name or not name.endswith(".png"):
            raise ValueError("Unsafe source cropped graphic name")
        expected=row.get("crop_png_sha256")
        if not isinstance(expected,str) or len(expected)!=64:
            raise ValueError("Missing source figure SHA evidence")
        original_png=work/name
        if sha256(original_png)!=expected:
            raise ValueError("Crop SHA drift from original PDF: "+name)
        names.append(name)
    if len(set(names))!=len(names):
        raise ValueError("Duplicate original figure crop name")
    published={}
    for name in names:
        published[name]=_copy_new_or_check_exact(work/name,section/name)
    published["source_figure_chain_v1.json"]=_copy_new_or_check_exact(
        manifest,section/manifest.name)
    actual=verify_figure_crops(section)
    if actual["status"]!="ALL_PRINTED_SOURCE_FIGURE_CROPS_VERIFIED":
        raise FigureChainError("Published figure ledger not verified")
    if verify_rendered:
        render=(verify_rendered_pdf_source_figures(section)
                if required_figures is None
                else verify_rendered_pdf_source_figures(
                    section,required_figures=required_figures))
        if render["status"] not in (
                "SOURCE_CAPTION_PNG_LATEX_RENDERED_PDF_CHAIN_VERIFIED",
                "NO_REQUIRED_SOURCE_FIGURES"):
            raise FigureChainError("Published PDF does not show source figures")
    return {
       "status":"EXACT_ORIGINAL_SOURCE_FIGURE_HANDOFF_VERIFIED",
       "source_sha256":sha256(source_dest),
       "ledger_sha256":sha256(manifest),
       "figure_count":len(names),
       "required_rendered_figures":(
           names if required_figures is None else list(required_figures)),
       "published":published,
       "rendered_pdf_verified":verify_rendered,
    }


def confirmed_presend_manifest_failure(
    prior_log: Path,
    *,
    work:Path,
    lecture:Path,
    source_sha256:str,
    preceding_claims:list[dict],
    prior_worker_exit:int,
    prior_subchapter:str,
    prior_source_receipt:dict,
)->bool:
    """A candidate for one (and only one) salvage of the original narration Send.

    Provider outcome is unknown unless the immutable old process log proves
    the process died in graphics verification BEFORE a Send. The exact
    FigureChainError at the preflight is necessary. Any proof of an actual
    model submission or already saved script blocks this path.
    """
    if prior_worker_exit==0 or prior_worker_exit is None:
        return False
    if not prior_log.is_file():return False
    if prior_source_receipt.get("subchapter")!=prior_subchapter:return False
    if prior_source_receipt.get("source_sha256")!=source_sha256:return False
    if prior_source_receipt.get("status") not in (
       "RECOVERY_RESERVED_NO_REPLAY","EXITED_1","EXITED_2"):return False
    if prior_source_receipt.get("new_narration_send_claim"):
        return False
    if len(preceding_claims)!=1:return False
    c=preceding_claims[0]
    if c.get("source_sha256")!=source_sha256:return False
    if c.get("status") not in ("SEND_MAY_HAVE_OCCURRED","RESPONSE_CAPTURED"):
        return False
    if c.get("model") not in ("neon","hydrogen"):return False
    if any((work/n).exists() or (lecture/n).exists()
           for n in ("script.txt","gemini_narration_transport_attempts.json")):
        return False
    if sha256(work/"source.pdf")!=source_sha256:return False
    if sha256(lecture/"source.pdf")!=source_sha256:return False
    prov=lecture/"source_excerpt_lecture_provenance_v1.json"
    if not prov.is_file():return False
    data=json.loads(prov.read_text(encoding="utf8"))
    if data.get("source_sha256")!=source_sha256:return False
    if data.get("method")!="ORIGINAL_PDF_EXCERPT_DECK_ZERO_GEMINI_SLIDE_SENDS":
        return False
    if data.get("subchapter")!=prior_subchapter:return False
    if any(not (dir/"slides.pdf").is_file() or not (dir/"slides.tex").is_file()
           for dir in (work,lecture)):
        return False
    if sha256(work/"slides.pdf")!=data.get("slides_pdf_sha256"):return False
    if sha256(lecture/"slides.pdf")!=data.get("slides_pdf_sha256"):return False
    logfile=prior_log.read_text(encoding="utf8",errors="replace")
    if "Missing source_figure_chain_v1.json for printed figures" not in logfile:
        return False
    if "figure_audit" not in logfile or "enforce_graphics" not in logfile:
        return False
    if "Traceback (most recent call last):" not in logfile:
        return False
    prohibited=(
        "Gemini submission registered",
        "Narration submission registered",
        "narration sent",
        "Prompt submitted",
        "Script generation succeeded",
    )
    if any(text in logfile for text in prohibited):
        return False
    return True
