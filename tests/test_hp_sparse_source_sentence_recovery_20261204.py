"""Regression for physical-order source text above a later subsection."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

fitz=pytest.importorskip("fitz")

from selenium_pipeline import source_pdf_safe_excerpt_deck_v1 as deck


WORDS=("one","two","three","four","five","six","seven",
       "eight","nine","ten","eleven","twelve","thirteen")


def _statement(index:int)->str:
    return (f"Original coordinate statement {WORDS[index]} describes the "
            "measured position of a point clearly.")


def _two_page_out_of_order_pdf(
        tmp_path:Path, *, upper_page_two_count:int,
        incomplete_fragment:bool=False)->Path:
    """Put the lower next-section stream before visually higher source text."""
    document=fitz.open()
    first=document.new_page(width=612,height=792)
    first.insert_text((60,70),"3.1 Coordinate Systems",fontsize=16)
    for index in range(7):
        first.insert_text((60,120+index*38),_statement(index),fontsize=10)

    second=document.new_page(width=612,height=792)
    # Fault injection: PDF content-stream order is the reverse of physical
    # reading order, as in the original two-column section 3.1 source page.
    second.insert_text((250,500),"3.2 Vector and Scalar Quantities",fontsize=16)
    second.insert_text((250,550),
        "Following subsection material must never become a source statement.",
        fontsize=10)
    second.insert_text((60,65),"Example 3.1 Polar Coordinates",fontsize=14)
    for offset in range(upper_page_two_count):
        second.insert_text((60,110+offset*42),_statement(7+offset),fontsize=10)
    if incomplete_fragment:
        second.insert_text((60,390),
            "Injected source fragment has many words but deliberately lacks "
            "its required terminal punctuation",fontsize=10)
    path=tmp_path/"source.pdf"
    document.save(path)
    document.close()
    return path


def _legacy_unsorted_sentences(source:Path)->list[str]:
    """Model the failed string cut closely enough to reproduce 6 < 13."""
    pages=[]
    started=False
    ended=False
    with fitz.open(source) as document:
        for page in document:
            raw=page.get_text("text",sort=False)
            if ended:
                pages.append("")
                continue
            if not started:
                heading=re.search(r"(?m)^\s*3\.1\s+Coordinate Systems$",raw)
                assert heading is not None
                raw=raw[heading.start():]
                started=True
            following=re.search(
                r"(?m)^\s*3\.2\s+Vector and Scalar Quantities$",raw)
            if following:
                raw=raw[:following.start()]
                ended=True
            pages.append(raw)
    eligible=[]
    for raw in pages:
        for chunk in deck.SPLIT_SENTENCES.split(deck.clean_source_text(raw)):
            statement=chunk.strip()
            words=statement.split()
            if not 11<=len(words)<=65 or len(statement)>232:
                continue
            if not re.search(r"[a-z][.!?]$",statement,flags=re.I):
                continue
            if re.match(r"^\d+(?:\.\d+)?\s+",statement):
                continue
            eligible.append(statement)
    return eligible


def test_out_of_order_page_recovers_exact_sparse_13_without_rewriting_source(
        tmp_path):
    source=_two_page_out_of_order_pdf(
        tmp_path,upper_page_two_count=6)
    with fitz.open(source) as document:
        unsorted=document[1].get_text("text",sort=False)
    assert unsorted.index("3.2 Vector")<unsorted.index("Example 3.1")
    legacy=_legacy_unsorted_sentences(source)
    assert len(legacy)==6
    with pytest.raises(ValueError,
                       match=r"Too few complete source statements: 6 < 13"):
        deck.take_evenly([(text,1) for text in legacy],13)

    scoped=deck.scoped_page_text(source,"3.1")
    recovered=deck.source_sentences(source,"3.1")
    assert len(recovered)==13
    assert [text for text,_ in deck.take_evenly(recovered,13)]==[
        _statement(i) for i in range(13)]
    assert "Example 3.1 Polar Coordinates" in scoped[1]
    assert "3.2 Vector and Scalar Quantities" not in scoped[1]
    assert all("Following subsection" not in text for text,_ in recovered)


def test_incomplete_or_out_of_scope_text_cannot_bypass_original_gate(tmp_path):
    source=_two_page_out_of_order_pdf(
        tmp_path,upper_page_two_count=5,incomplete_fragment=True)
    recovered=deck.source_sentences(source,"3.1")
    assert len(recovered)==12
    assert all("Injected source fragment" not in text for text,_ in recovered)
    assert all("Following subsection" not in text for text,_ in recovered)
    with pytest.raises(ValueError,
                       match=r"Too few complete source statements: 12 < 13"):
        deck.take_evenly(recovered,13)
