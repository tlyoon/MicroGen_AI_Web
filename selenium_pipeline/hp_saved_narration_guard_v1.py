"""Fail-closed, original-source checked Gemini narration reuse.

When Selenium has already submitted a Gemini narration request and saved a
COMPLETE 18-slide reply, a script-pronunciation QA failure must NOT cause a
second model Send. Test the saved response with the current *verified main*
QA and preserve the original narration byte-for-byte if it passes.

This module does no network I/O, no source modification, and no media work.
The HP long-horizon controller reserves exactly one subsequent stock
script-QA/TTS/MP4 execution after this evidence check.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

from .runner import valid,slide_pages
from .source_caption_figure_chain_v1 import (
    verify_figure_crops,
    verify_rendered_pdf_source_figures,
)


def _sha(path:Path)->str:
    h=hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda:source.read(1048576),b""):
            h.update(block)
    return h.hexdigest()


def verify_rejected_saved_narration(*,source:Path,work:Path,
      section:Path,prior_log:Path,prior_status:str,
      prior_worker_exit:int|None,expected_source_sha256:str)->dict|None:
    """Return exact SHA-grounded source-response receipt or None.

    Do not infer that the prior request completed merely because text exists.
    Require its own distinctive success/QA-failure log and the original
    rejected response. The old explicit Send is never replayed.
    """
    source=Path(source);work=Path(work);section=Path(section)
    if prior_status!="EXITED_1" or prior_worker_exit!=1:
        return None
    if not prior_log.is_file() or prior_log.is_symlink():
        return None
    logfile=prior_log.read_text(encoding="utf8",errors="replace")
    required=(
        "Gemini submission registered",
        "Accepted fresh complete narration",
        "Wrote script.txt",
        "Preserved rejected narration",
        "ambiguous_capital_a",
    )
    if not all(needle in logfile for needle in required):
        return None
    if "Final failure:" not in logfile and "Traceback (most recent call last)" not in logfile:
        return None
    for path in (source,work/"source.pdf",section/"source.pdf",
                 work/"slides.pdf",section/"slides.pdf"):
        if not path.is_file() or path.is_symlink():return None
    if (_sha(source)!=expected_source_sha256 or
            _sha(work/"source.pdf")!=expected_source_sha256 or
            _sha(section/"source.pdf")!=expected_source_sha256):
        return None
    if _sha(work/"slides.pdf")!=_sha(section/"slides.pdf"):
        return None
    if any((folder/"script.txt").exists() for folder in (work,section)):
        # Never clobber a valid or unknown previously generated script.
        return None
    if (section/".microgen_completion.json").exists():
        return None
    prov=section/"source_excerpt_lecture_provenance_v1.json"
    if not prov.is_file():return None
    meta=json.loads(prov.read_text(encoding="utf8"))
    if (meta.get("source_sha256")!=expected_source_sha256 or
        meta.get("slides_pdf_sha256")!=_sha(work/"slides.pdf")):
        return None
    if meta.get("method")!="ORIGINAL_PDF_EXCERPT_DECK_ZERO_GEMINI_SLIDE_SENDS":
        return None
    if not valid("slides",work) or not valid("slides",section):
        return None
    if slide_pages(work)!=slide_pages(section) or slide_pages(work)!=18:
        return None
    for folder in (work,section):
        if verify_figure_crops(folder)["status"]!="ALL_PRINTED_SOURCE_FIGURE_CROPS_VERIFIED":
            return None
        if verify_rendered_pdf_source_figures(folder)["status"]!="SOURCE_CAPTION_PNG_LATEX_RENDERED_PDF_CHAIN_VERIFIED":
            return None
    candidate_files=list(work.glob("script.rejected_selenium_attempt_*.txt"))
    if len(candidate_files)!=1:return None
    candidate=candidate_files[0]
    if not candidate.is_file() or candidate.is_symlink():return None
    if candidate.stat().st_mtime_ns<=(work/"slides.pdf").stat().st_mtime_ns:
        return None
    if candidate.stat().st_size<2000:return None
    backup=work/"script_pre_tts_backup.txt"
    if backup.is_file() and _sha(backup)!=_sha(candidate):
        return None
    # This script was captured under the matching physical source PDF, but
    # the *current* science and pronunciation validator must approve it.
    from .vendor_template_v2.script_tts_risk import analyze_script_text,parse_blocks
    sys.path.insert(0,str(Path(__file__).parent/"vendor_template_v2"))
    from .vendor_template_v2.gen_script_selenium_v15 import (
       extract_exact_slide_titles,collect_all_warnings,
    )
    content=candidate.read_text(encoding="utf8")
    titles=extract_exact_slide_titles(work/"slides.pdf")
    blocks=parse_blocks(content)
    if len(titles)!=len(blocks) or len(blocks)!=18:
        return None
    if [b[0] for b in blocks]!=list(range(1,19)):
        return None
    if blocks[0][1].strip()!=titles[0].strip():
        return None
    analysis=analyze_script_text(content)
    if analysis["summary"]["blocking"] or analysis["summary"]["slides"]!=18:
        return None
    if collect_all_warnings(candidate,work/"slides.pdf",titles):
        return None
    return {
        "candidate":str(candidate),
        "source_sha256":expected_source_sha256,
        "slide_pdf_sha256":_sha(work/"slides.pdf"),
        "script_sha256":_sha(candidate),
        "slide_count":18,
        "full_script_validator":"PASS",
        "tts_risk_blocking":0,
        "tts_risk_warnings_for_acoustic_verification":
            analysis["summary"]["warnings"],
        "old_Gemini_request":"ALREADY_SUBMITTED_CAPTURED_AND_REJECTED_BY_OLD_QA",
        "new_slide_or_narration_requests":0,
    }
