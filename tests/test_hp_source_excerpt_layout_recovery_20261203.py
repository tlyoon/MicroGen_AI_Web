"""Regression: source-grounded Beamer content must not overflow the frame."""
from __future__ import annotations

import inspect

from selenium_pipeline.source_pdf_safe_excerpt_deck_v1 import (
    frame,render_source_deck,take_evenly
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


def test_full_source_deck_requires_two_exact_statements_per_text_frame():
    definition=inspect.getsource(render_source_deck)
    assert "nneeded=ntext*2" in definition
    assert "bullets[2*value:2*value+2]" in definition
    assert "used_statement_sha256" in definition
