"""Regression: source-grounded Beamer content must not overflow the frame."""
from __future__ import annotations

import inspect
import shutil
import subprocess

import pymupdf
import pytest
from PIL import Image

from selenium_pipeline.source_pdf_safe_excerpt_deck_v1 import (
    CAPTIONED_FIGURE_HEIGHT,CAPTION_MAX_CHARS,FIGURE_HEIGHT,frame,
    render_source_deck,source_caption_excerpt,take_evenly,
    verify_text_within_slide_bounds,
)


def test_source_page_provenance_kept_in_tex_without_invalid_footer():
    tex=frame(
        "Displacement in one dimension",
        ["Displacement measures the change between an initial and final position.",
         "The sign of displacement indicates its direction along the axis."],
        source_page=2)
    assert r"% Original source PDF, page 2" in tex
    assert r"\vfill" not in tex
    assert tex.count(r"\item")==2
    assert tex.index("Original source PDF, page 2")<tex.index(r"\end{frame}")


def test_source_page_annotation_cannot_create_a_visible_bounding_box():
    tex=frame("Source figure 7.3",[],figure="Figure 7.3.png",
              caption="The original figure shows the illustrated motion.",
              source_page=12)
    assert r"\includegraphics" in tex
    assert r"% Original source PDF, page 12" in tex
    assert r"\vfill" not in tex


def test_section_7_4_long_caption_reserves_ellipsis_inside_original_gate():
    # Figure 7.9's cleaned original-PDF caption reproduces the failed recovery:
    # the former word-boundary truncation selected 208 source characters and
    # appended three more, then the unchanged 210-character frame gate halted.
    caption=("Figure 7.9 The force exerted by a spring on a block varies with "
             "the block's position x relative to the equilibrium position "
             "x 5 0. (a) x is positive. (b) x is zero. (c) x is negative. "
             "(d) Graph of Fs versus x for the block-spring system.")
    legacy=caption[:CAPTION_MAX_CHARS].rsplit(" ",1)[0]+"..."
    assert len(caption)==237
    assert len(legacy)==211
    with pytest.raises(ValueError,match="Long figure caption"):
        frame("Figure 7.9 - Work done by a spring",[],
              figure="Figure 7.9.png",caption=legacy,source_page=3)

    repaired=source_caption_excerpt(caption)
    assert len(repaired)<=CAPTION_MAX_CHARS
    assert repaired.endswith("...")
    assert caption.startswith(repaired[:-3])
    tex=frame("Figure 7.9 - Work done by a spring",[],
              figure="Figure 7.9.png",caption=repaired,source_page=3)
    assert repaired in tex
    assert "height="+CAPTIONED_FIGURE_HEIGHT in tex


def test_complete_short_source_caption_is_not_rewritten():
    caption="Figure 7.12 (Example 7.5) Determining the force constant k of a spring."
    assert source_caption_excerpt(caption)==caption


def _compile_caption_fault(tmp_path, body: str, name: str):
    compiler=shutil.which("pdflatex")
    if compiler is None:
        pytest.skip("pdflatex is required for rendered Beamer bounds regression")
    folder=tmp_path/name
    folder.mkdir()
    # Figure 5.16's original-PDF crop is tall (181 x 207 source points).  A
    # neutral test raster with the same aspect ratio isolates layout from the
    # protected publisher pixels while exercising identical TeX geometry.
    Image.new("RGB",(181,207),"white").save(folder/"Figure 5.16.png")
    tex=r"""
\documentclass[10.5pt]{beamer}
\usetheme{Madrid}
\setbeamertemplate{frametitle}[default]
\definecolor{lightblue}{RGB}{173,216,230}
\setbeamercolor{frametitle}{bg=lightblue, fg=black}
\setbeamertemplate{headline}{\hfill\insertframenumber{} / \inserttotalframenumber\par}
\setbeamertemplate{footline}{}
\usepackage[utf8]{inputenc}
\usepackage{graphicx}
\begin{document}
"""+body+"\n"+r"\end{document}"+"\n"
    (folder/"slides.tex").write_text(tex,encoding="utf8")
    result=subprocess.run(
        [compiler,"-interaction=nonstopmode","-halt-on-error",
         "-file-line-error","slides.tex"],
        cwd=folder,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
        text=True,timeout=90)
    assert result.returncode==0,result.stdout[-2000:]
    return folder/"slides.pdf"


def test_page18_tall_figure_caption_fault_is_repaired_without_weakening_gate(tmp_path):
    title=("Figure 5.16 - (Example 5.10) (a) Two objects connected by a "
           "lightweight cord")
    caption=("Figure 5.16 (Example 5.10) (a) Two objects connected by a "
             "lightweight cord strung over a frictionless pulley. (b) The "
             "free-body diagram for the ball. (c) The free-body diagram for "
             "the block. (The incline is...")
    repaired=frame(title,[],figure="Figure 5.16.png",caption=caption,
                   source_page=9)
    assert "height="+CAPTIONED_FIGURE_HEIGHT in repaired
    assert "height="+FIGURE_HEIGHT not in repaired

    # Fault injection recreates the failed candidate's former 0.63-height
    # layout.  The original production bounds rule must still reject it.
    legacy=repaired.replace("height="+CAPTIONED_FIGURE_HEIGHT,
                            "height="+FIGURE_HEIGHT,1)
    legacy_pdf=_compile_caption_fault(tmp_path,legacy,"legacy")
    with pytest.raises(ValueError,match=r"Text outside slide on page 1"):
        verify_text_within_slide_bounds(legacy_pdf)

    repaired_pdf=_compile_caption_fault(tmp_path,repaired,"repaired")
    verify_text_within_slide_bounds(repaired_pdf)
    with pymupdf.open(repaired_pdf) as document:
        image_rects=[rect for item in document[0].get_images(full=True)
                     for rect in document[0].get_image_rects(item[0])]
        assert len(image_rects)==1
        assert document[0].rect.contains(image_rects[0])


def test_two_complete_statements_per_frame_without_duplicates():
    source=[(f"The original physics textbook statement {i} describes motion.",1)
            for i in range(31)]
    chosen=take_evenly(source,24)
    assert len(chosen)==24
    assert len({x[0] for x in chosen})==24
    assert chosen[0][0]!=chosen[-1][0]


def test_sparse_source_must_not_be_padded_or_invented():
    source=[("One distinct source statement with meaningful context.",1)]
    import pytest
    with pytest.raises(ValueError,match="Too few"):
        take_evenly(source,12)


def test_full_source_deck_requires_one_or_two_exact_statements_per_text_frame():
    definition=inspect.getsource(render_source_deck)
    assert "nneeded=min(len(statements),ntext*2)" in definition
    assert "partition_source_statements(bullets,ntext)" in definition
    assert "chunk=text_frames[value]" in definition
    assert "used_statement_sha256" in definition
