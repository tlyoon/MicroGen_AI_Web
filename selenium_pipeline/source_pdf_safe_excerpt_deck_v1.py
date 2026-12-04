"""No-provider-Send original-PDF lecture deck recovery.

Used ONLY when an old Gemini slide Send is already claimed and has not
produced a complete, valid deck. No attempt to reclassify the earlier Send;
no generated scientific claims, no altered source figures. An *excerpt-based*
teaching deck is produced from complete source paragraphs with original
printed figure crops, before the stock content, figure and PDF QA gates.

The storyboard is deliberately source-derived, not claimed to be an
LLM-generated, scientifically reviewed or professionally narrated lecture.
Publishing requires the ordinary complete downstream gates separately.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

import fitz

from .source_caption_figure_chain_v1 import (
    printed_source_captions,
    verify_figure_crops,
    verify_rendered_pdf_source_figures,
)
from .runner import valid, slide_pages
from .vendor_template_v2.default_beamer_style_v1 import default_style_errors

RE_TITLE = re.compile(r"^\s*(\d{1,2})\.(\d{1,2})\s+(.{10,105})$")
SPLIT_SENTENCES = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")
RE_DISALLOWED = re.compile(
    r"(?:Copyright\s+\d{4}|All Rights Reserved|"
    r"May not be copied|Cengage Learning|^Figure\s+\d+\.\d+|"
    r"shutterstock\.com|^Chapter\s+\d+|"
    r"\b\d+\s+Chapter\s+\d+|Pitfall Prevention|"
    r"\bExample\s+\d+\.\d+\b|"
    r"\bQ\s*uick Quiz\s+\d+\.\d+\b)",
    flags=re.I,
)
RE_SECTION_TAG = re.compile(r"\s+")
# A chapter's final numbered subsection is followed by unnumbered end matter,
# not by (for example) 7.10.  Treat only standalone printed headings as
# boundaries so an ordinary sentence containing "summary" or "problems" is
# never mistaken for a structural marker.  The alternatives cover the chapter
# end-matter headings used by the supported source families.
RE_CHAPTER_END_HEADING = re.compile(
    r"(?:Chapter\s+)?Summary|Review\s+Questions|Conceptual\s+Questions|"
    r"Problems|Exercises|Think[\s\-\u2013\u2014]*Pair[\s\-\u2013\u2014]*Share",
    flags=re.I,
)
STOP_WORDS = {"the","and","that","have","with","when","this","which","also",
    "from","into","there","where","their","been","they","about","these",
    "some","such","than","will","your","after","what","each","more",
    "often","because","using","between","first","other","object","objects",
    "motion","particle","example","model","figure","chapter","section",
    "position","velocity","acceleration","forces","force"}
CONCEPTS=("average velocity","average speed","displacement","distance",
    "position","velocity","acceleration","particle","time interval",
    "motion","vector","direction","speed","coordinate","origin",
    "displacement vector","trajectory","component","friction","gravity",
    "mass","tension","equilibrium","inertia","kinetic energy",
    "work","potential energy","spring","resultant","system",
    "centripetal","projectile","free fall","vector addition",
    "angle","Newton","force","rotation","momentum","energy")

# Captioned source figures may have both a two-line frame title and the
# permitted three-line (<=210 character) printed-source caption.  Reserving
# five percent of the text height keeps that caption inside a standard Beamer
# page without clipping or altering the original-PDF crop.  Equation panels,
# which have no visible caption, retain the larger limit.
FIGURE_HEIGHT = r"0.63\textheight"
CAPTIONED_FIGURE_HEIGHT = r"0.58\textheight"
CAPTION_MAX_CHARS = 210
CAPTION_OMISSION_MARKER = "..."


def sha(path: Path) -> str:
    h=hashlib.sha256()
    with path.open("rb") as file:
        for part in iter(lambda: file.read(1024*1024), b""):
            h.update(part)
    return h.hexdigest()


def clean_source_text(text: str) -> str:
    # Preserve the physics author's words, not PDF-extraction artefacts.
    replacements={" ":" "," ":" "," ":" ","\u00a0":" ","\u200b":"",
        "\u2019":"'","\u2018":"'","\u201c":'"',"\u201d":'"',
        "\u2013":"-","\u2014":" - ","\u2212":"-","\u2264":"<=",
        "\u2265":">=","\u0394":"Delta ","\u2206":"Delta ",
        "\u03b8":"theta","\u00d7":" x ","\ufeff":""}
    for a,b in replacements.items():
        text=text.replace(a,b)
    text=re.sub(r"(?<=[A-Za-z])-\s*\n\s*(?=[a-z])","",text)
    text=re.sub(r"[\x00-\x1f\x7f]"," ",text)
    text="".join(ch for ch in unicodedata.normalize("NFKD",text)
        if not unicodedata.combining(ch))
    text=re.sub(r"\s+"," ",text).strip()
    return text


def _is_chapter_end_heading(text: str) -> bool:
    """Recognize an exact unnumbered chapter-end heading, never prose."""
    return RE_CHAPTER_END_HEADING.fullmatch(clean_source_text(text)) is not None


def figure_ids(figures: list[dict]) -> list[str]:
    return [str(x["id"]) for x in figures]


def scoped_page_text(source: Path, key: str) -> list[str]:
    """Reject source text outside the actual printed subsection boundaries.

    Source PDFs frequently begin or end with overlapping material from
    *another* subsection. An enclosing page header may repeat the target
    title while the actual subsection begins much later on that page.
    Geometry is authoritative here: multi-column PDF content streams do not
    necessarily store text in visual order, so cutting an unsorted string at
    the next heading can discard valid material printed *above* that heading.
    """
    return ["\n".join(blocks)
            for blocks in _scoped_page_text_blocks(source,key)]


def scoped_page_vertical_bounds(
        source: Path, key: str) -> list[tuple[float,float]|None]:
    """Return source-PDF y bounds belonging to one printed subsection.

    The immutable excerpt PDFs commonly include a preceding-section tail and
    a next-section head on the same physical pages.  Running headers can also
    repeat either section number.  We therefore locate the last title-matched
    target heading on the first page and the last next-section heading on its
    first page, mirroring :func:`scoped_page_text` while retaining geometry.
    """
    source=Path(source)
    title=_subject_name(source,key)
    normalized_title=re.sub(r"\W+","",clean_source_text(title).casefold())
    nxt=".".join([key.split(".")[0],str(int(key.split(".")[1])+1)])
    started=False
    ended=False
    result=[]
    with fitz.open(source) as doc:
        for page in doc:
            if ended:
                result.append(None)
                continue
            blocks=[]
            for block in page.get_text("blocks",sort=False):
                value=clean_source_text(str(block[4]))
                normalized=re.sub(r"\W+","",value.casefold())
                blocks.append((fitz.Rect(block[:4]),value,normalized))
            lower=float(page.rect.y0)
            if not started:
                targets=[rect for rect,value,normalized in blocks
                    if re.search(rf"(?<!\d){re.escape(key)}(?!\d)",value)
                    and normalized_title in normalized]
                if not targets:
                    result.append(None)
                    continue
                lower=max(targets,key=lambda rect:rect.y0).y0
                started=True
            next_headings=[rect for rect,value,_ in blocks
                if re.match(rf"^\s*{re.escape(nxt)}\s+[A-Z]",value)]
            terminal_headings=[rect for rect,value,_ in blocks
                if rect.y0>lower+0.5 and _is_chapter_end_heading(value)]
            upper=float(page.rect.y1)
            if next_headings:
                # A running header is above the real heading.  The latter is
                # the final matching heading on the first boundary page.
                upper=max(next_headings,key=lambda rect:rect.y0).y0
            if terminal_headings:
                # Exact standalone matching excludes running headers such as
                # "Think-Pair-Share 175".  The earliest real end-matter
                # heading closes the numbered subsection.
                upper=min(upper,min(rect.y0 for rect in terminal_headings))
            if next_headings or terminal_headings:
                ended=True
            if upper<=lower:
                raise ValueError(f"Original subsection {key} geometry invalid")
            result.append((lower,upper))
    if not started:
        raise ValueError(f"Original subsection {key} boundary not identifiable")
    return result


def _scoped_page_text_blocks(source: Path, key: str) -> list[list[str]]:
    """Return independent text blocks inside verified subsection geometry.

    Keeping blocks independent is important for scientific recovery. Joining
    a prose paragraph to a nearby equation, diagram label, or column before
    sentence splitting can manufacture a syntactically complete-looking line
    that was never a source sentence.  The same geometry used by figure and
    equation scoping is applied before any text is admitted.
    """
    source=Path(source)
    bounds=scoped_page_vertical_bounds(source,key)
    pages=[]
    with fitz.open(source) as doc:
        if len(bounds)!=len(doc):
            raise AssertionError("Source text geometry page count changed")
        for page,interval in zip(doc,bounds):
            if interval is None:
                pages.append([])
                continue
            lower,upper=interval
            clip=fitz.Rect(page.rect.x0,lower,page.rect.x1,upper)
            blocks=[]
            for block in page.get_text("blocks",clip=clip,sort=True):
                if len(block)<7 or block[6]!=0:
                    continue
                rect=fitz.Rect(block[:4])
                # MuPDF can return a block touching a clip boundary. Require
                # its printed start to remain inside the verified interval.
                if rect.y0<lower-0.5 or rect.y0>=upper-0.5:
                    continue
                raw=str(block[4]).strip()
                cleaned=clean_source_text(raw)
                if not cleaned:
                    continue
                if re.fullmatch(
                        r"(?:\d{1,3}\s+)?Chapter\s+\d+.{0,110}",
                        cleaned,flags=re.I):
                    continue
                if re.match(r"Copyright\s+\d{4}\s+Cengage",cleaned,flags=re.I):
                    continue
                blocks.append(raw)
            pages.append(blocks)
    return pages


def scoped_source_figure_captions(
        source: Path, key: str, figures: list[dict]|None = None) -> list[dict]:
    """Select only printed captions physically inside the target subsection."""
    rows=printed_source_captions(source) if figures is None else figures
    bounds=scoped_page_vertical_bounds(source,key)
    selected=[]
    for row in rows:
        page=row.get("page")
        heading=row.get("heading_bbox")
        if (not isinstance(page,int) or not 1<=page<=len(bounds)
                or not isinstance(heading,list) or len(heading)!=4):
            raise ValueError("Invalid printed source figure geometry")
        interval=bounds[page-1]
        if interval is None:
            continue
        top=float(heading[1])
        if interval[0]-0.5<=top<interval[1]-0.5:
            selected.append(row)
    return selected


def source_sentences(source: Path, key: str) -> list[tuple[str,int]]:
    items=[]
    seen=set()
    for pageno,blocks in enumerate(
            _scoped_page_text_blocks(source,key),start=1):
        for raw in blocks:
            txt=clean_source_text(raw)
            # Captions remain available through the independently verified
            # figure chain; never treat a later caption sentence as a spare
            # teaching statement merely because the first sentence was
            # filtered after splitting.
            if txt.startswith(("Figure ","Fig. ","Table ")):
                continue
            for chunk in SPLIT_SENTENCES.split(txt):
                s=chunk.strip()
                words=s.split()
                if len(words)<11 or len(words)>65 or len(s)>232:continue
                if RE_DISALLOWED.search(s):continue
                if sum(ch.isalpha() for ch in s)/max(len(s),1)<0.67:continue
                if not re.search(r"[a-z][.!?]$",s,flags=re.I):continue
                # PDF-extracted equation typography often uses 5 for equals:
                # don't narrate damaged technical equations as prose.
                if re.search(r"\b[xyzvt] *5 *\d",s):continue
                if re.search(r"\b(?:mys|mys2|sinus|cosus)\b",s,flags=re.I):continue
                if re.search(r"\b(?:Which of the following choices|quick quiz)\b",s,flags=re.I):
                    continue
                if s.startswith(("Figure ","Fig. ","Table ")):continue
                if re.match(r"^(?:\d+(?:\.\d+)?\s+|\d+\s*Chapter\s+|Pitfall\s+Prevention)",s):continue
                if re.search(r"\b(?:Table\s+\d+\.\d+\s+Position|Example\s+\d+\.\d+\s+Calculating)\b",s,flags=re.I):continue
                # Do not repeat an identical paragraph from repeated headers.
                if s not in seen:
                    items.append((s,pageno))
                    seen.add(s)
    return items


def tex_safe(s: str) -> str:
    s=clean_source_text(s)
    result=[]
    escapes={"\\":r"\textbackslash{}","{":r"\{","}":r"\}",
        "%":r"\%","&":r"\&","$":r"\$","#":r"\#",
        "_":r"\_","^":r"\textasciicircum{}","~":r"\textasciitilde{}",
        "<":r"\textless{}",
        ">":r"\textgreater{}"}
    for ch in s:
        if ch in escapes:result.append(escapes[ch])
        elif ch.isascii() and ord(ch)>=32:result.append(ch)
        else: result.append("?")
    return "".join(result)


def take_evenly(sentences: list[tuple[str,int]], n: int) -> list[tuple[str,int]]:
    """No repeats: deterministically distribute coverage throughout the PDF."""
    if n<1:
        raise ValueError("Source sample size must be positive")
    if n>len(sentences):
        raise ValueError(f"Too few complete source statements: {len(sentences)} < {n}")
    indices=[min(len(sentences)-1,(i*len(sentences)+len(sentences)//(2*n))//n)
             for i in range(n)]
    if len(set(indices))!=n:
        raise ValueError("Source sampling would repeat statements")
    return [sentences[i] for i in indices]


def take_evenly_with_concept_coverage(
        sentences: list[tuple[str,int]], n: int,
        required_concepts: tuple[str,...]|list[str], *,
        visible_context: str="") -> list[tuple[str,int]]:
    """Retain broad source coverage while including literal concept witnesses.

    Uniform sampling can land on both sides of every source sentence that names
    a required concept. Start with the existing deterministic sample, then make
    the minimum number of local substitutions needed to include source-authored
    witnesses. Concepts already visible in the source-derived title or caption
    context do not consume another bullet. Missing source evidence fails closed;
    this function never invents a synonym or rewrites a scientific statement.
    """
    sampled=take_evenly(sentences,n)
    concepts=[]
    seen=set()
    for raw in required_concepts:
        if not isinstance(raw,str) or not clean_source_text(raw):
            raise ValueError("Required curriculum concepts must be nonempty text")
        normalized=clean_source_text(raw).casefold()
        if normalized not in seen:
            concepts.append((raw,normalized))
            seen.add(normalized)
    if not concepts:
        return sampled

    # Reconstruct the exact indices used by take_evenly. Avoid list.index():
    # callers may supply duplicate tuple values even though source_sentences()
    # itself de-duplicates extracted statements.
    selected={min(len(sentences)-1,
                  (i*len(sentences)+len(sentences)//(2*n))//n)
              for i in range(n)}
    normalized_rows=[clean_source_text(text).casefold()
                     for text,_ in sentences]
    context=clean_source_text(visible_context).casefold()

    def covered(indices:set[int], concept:str)->bool:
        return concept in context or any(
            concept in normalized_rows[index] for index in indices)

    missing={concept for _,concept in concepts
             if not covered(selected,concept)}
    witnesses=set()
    while missing:
        candidates=[]
        for index,text in enumerate(normalized_rows):
            matches={concept for concept in missing if concept in text}
            if matches:
                candidates.append((len(matches),-index,index,matches))
        if not candidates:
            labels=[raw for raw,concept in concepts if concept in missing]
            raise ValueError(
                "Required curriculum concepts absent from eligible source "
                "statements: "+",".join(labels))
        _,_,index,matches=max(candidates)
        witnesses.add(index)
        missing-=matches

    added=witnesses-selected
    selected.update(witnesses)
    # Replace nearby uniform samples so the source-wide distribution changes
    # as little as possible. Never remove a statement if doing so would reopen
    # any required concept gap.
    while len(selected)>n:
        removable=[]
        for index in selected-witnesses:
            trial=selected-{index}
            if all(covered(trial,concept) for _,concept in concepts):
                distance=min(abs(index-witness) for witness in added)
                removable.append((distance,index))
        if not removable:
            raise ValueError("Required source concepts exceed lecture capacity")
        _,victim=min(removable)
        selected.remove(victim)
    if len(selected)!=n or not all(
            covered(selected,concept) for _,concept in concepts):
        raise AssertionError("Concept-aware source sampling invariant failed")
    return [sentences[index] for index in sorted(selected)]


def partition_source_statements(
        statements: list[tuple[str,int]], frame_count: int
        ) -> list[list[tuple[str,int]]]:
    """Distribute one or two distinct source statements over each frame.

    A short final subsection can contain enough literal teaching statements
    for all frames without containing two per frame.  Repeating text or
    borrowing chapter-summary prose would be scientifically worse than a
    single complete source statement, so both underflow and overflow fail
    closed while valid one/two-statement layouts remain deterministic.
    """
    if (frame_count<1 or len(statements)<frame_count
            or len(statements)>2*frame_count):
        raise ValueError("Source statements do not fit one or two per frame")
    groups=[]
    for index in range(frame_count):
        start=index*len(statements)//frame_count
        end=(index+1)*len(statements)//frame_count
        group=statements[start:end]
        if not 1<=len(group)<=2:
            raise AssertionError("Source statement distribution invariant failed")
        groups.append(group)
    if [row for group in groups for row in group]!=statements:
        raise AssertionError("Source statement distribution changed source order")
    return groups


def verify_text_within_slide_bounds(pdf_path: Path) -> None:
    """Apply the production HP text-bounds rule before accepting a stage.

    This deliberately matches ``science_and_visual_gate``: it examines real
    rendered PDF text blocks and keeps the small tolerance needed by Beamer's
    headline counter.  It does not remove content, exempt captions, or replace
    the later independent gate.
    """
    pdf_path=Path(pdf_path)
    if not pdf_path.is_file():
        raise ValueError("Rendered slide PDF unavailable for bounds verification")
    with fitz.open(pdf_path) as document:
        for index,page in enumerate(document):
            rect=page.rect
            blocks=[block for block in page.get_text("blocks")
                    if len(block)>=7 and str(block[4]).strip()
                    and block[6]==0]
            for block in blocks:
                x0,y0,x1,y1=block[:4]
                if min(x0,y0)<-0.2 or x1>rect.x1+0.5 or y1>rect.y1+0.5:
                    raise ValueError(f"Text outside slide on page {index+1}")


def source_caption_excerpt(caption: str, maximum: int=CAPTION_MAX_CHARS) -> str:
    """Return a source-only leading caption that fits the frame text limit.

    The omission marker is part of the limit.  Reserving it before choosing a
    source word boundary avoids the historical 210-character prefix plus a
    three-character marker becoming an over-limit caption.  The result is
    either the complete leading sentence or an explicitly marked verbatim
    prefix; this helper never paraphrases or adds a scientific claim.
    """
    if maximum<=len(CAPTION_OMISSION_MARKER):
        raise ValueError("Caption limit cannot contain a safe source excerpt")
    cleaned=clean_source_text(caption)
    lead=SPLIT_SENTENCES.split(cleaned)[0].strip()
    if not lead:
        raise ValueError("Caption won't fit: source caption is empty")
    if len(lead)<=maximum:
        return lead
    available=maximum-len(CAPTION_OMISSION_MARKER)
    boundary=lead.rfind(" ",0,available+1)
    if boundary<=0:
        raise ValueError("Caption won't fit at a source word boundary")
    excerpt=lead[:boundary].rstrip()+CAPTION_OMISSION_MARKER
    if len(excerpt)>maximum:
        raise AssertionError("Caption excerpt exceeded its reserved limit")
    return excerpt


def frame(title: str, statements: list[str], figure: str|None=None,
          caption: str="", source_page: int|None=None) -> str:
    if len(statements)>3:raise ValueError("Too many dense bullets in a single frame")
    out=[r"\begin{frame}",r"\frametitle{"+tex_safe(title)+"}"]
    if statements:
        out.append(r"\begin{itemize}")
        for s in statements:
            if len(s)>240:raise ValueError("Overlong textbook extract")
            out.append(r"\item "+tex_safe(s))
        out.append(r"\end{itemize}")
    if figure:
        figure_height=(CAPTIONED_FIGURE_HEIGHT if caption else FIGURE_HEIGHT)
        out.extend([r"\begin{center}",
            r"\includegraphics[width=0.87\linewidth,height="+figure_height
                +r",keepaspectratio]{"
                +figure+"}", r"\end{center}"])
    if caption:
        if len(caption)>CAPTION_MAX_CHARS:raise ValueError("Long figure caption")
        out.append(r"\vspace{1mm}{\scriptsize "+tex_safe(caption)+r"}")
    if source_page is not None:
        # The source page is retained in the exact TeX and independent
        # source SHA ledger. Do not render a text footer via \vfill: it falls
        # outside the actual Beamer page box in real physics PDFs. No source
        # quotation or cropped original figure is removed from the deck.
        out.append(r"% Original source PDF, page "+str(int(source_page)))
    out.append(r"\end{frame}")
    return "\n".join(out)


def _subject_name(pdf: Path, key: str) -> str:
    with fitz.open(pdf) as d:
        for p in d:
            for line in p.get_text("text").splitlines():
                normalized=clean_source_text(line)
                # Headers can have an extra subsection indicator. Avoid
                # guessing: title identity must be present in the source.
                m=re.search(rf"\b{re.escape(key)}\s+([A-Z][^\n]{{8,92}})",normalized)
                if m:
                    title=re.sub(r"\s+\d{1,4}$","",m.group(1)).strip()
                    title=title.split("  ")[0].strip()
                    if 8<=len(title)<=95:
                        return title
    raise ValueError("Exact section title could not be verified in source PDF")


def _topic(statement: str, default: str) -> str:
    lowered=statement.lower()
    for label in CONCEPTS:
        if label.lower() in lowered:
            return label.capitalize()
    return default


def original_equation_regions(source: Path, key: str,
                              maximum: int=3) -> list[dict]:
    """Anchor original equation panels to actual printed (chapter.number)
    labels at the right edge of the source PDF, never to guessed LaTeX.
    Include sufficient source context to display the whole math expression.
    """
    chapter=key.split(".")[0]
    result=[]
    seen=set()
    scoped=scoped_page_text(source,key)
    # The source PDF may carry several pages' *prior* subsection equations.
    # Match labels ONLY in text proven to be inside the current subsection.
    # Never import a previous section's equation just because the textbook
    # numbers use the same chapter prefix.
    with fitz.open(source) as pdf:
        for page_idx,page in enumerate(pdf):
            raw=scoped[page_idx]
            if not raw.strip():continue
            labels=re.findall(r"\((" + re.escape(chapter) +
                              r"\.\d{1,3})\)",raw)
            for equation_id in labels:
                if equation_id in seen:continue
                candidates=page.search_for("("+equation_id+")")
                candidates=[box for box in candidates
                            if box.x0>=page.rect.width*0.57
                            and box.y1<page.rect.y1-35]
                if not candidates:continue
                box=candidates[-1]
                # Fixed-width left expansion clipped the leading glyphs of
                # long equations (the saved 7.4 stage cut Equations 7.8 and
                # 7.9).  Derive the panel from source words on the printed
                # equation baseline, then retain a white safety margin so a
                # substantive glyph can never touch a crop edge unnoticed.
                band=fitz.Rect(page.rect.x0,box.y0-6,box.x1+1,box.y1+6)
                words=[fitz.Rect(word[:4]) for word in page.get_text("words")
                       if fitz.Rect(word[:4]).intersects(band)
                       and float(word[2])<=box.x1+1]
                if not words:continue
                content=fitz.Rect(words[0])
                for word in words[1:]:content.include_rect(word)
                # Minimal synthetic/reference PDFs can expose a printed label
                # without extractable equation glyphs. Preserve the historic
                # conservative source region in that case; real equations use
                # their measured leftmost word above.
                measured_words=content.x0<box.x0-5
                left=(content.x0-12 if measured_words else box.x0-245)
                # An asymmetric measured margin keeps a useful >=25-point
                # panel while stopping before an adjacent prose baseline
                # (Equation 7.9's paragraph begins only ~5.8 points below its
                # lowest glyph; it has ample whitespace above instead).
                top_pad=7 if measured_words else 16
                bottom_pad=4 if measured_words else 12
                clip=fitz.Rect(
                    max(page.rect.x0+8,left),
                    max(page.rect.y0+8,content.y0-top_pad),
                    min(page.rect.x1-5,max(content.x1,box.x1)+9),
                    min(page.rect.y1-8,
                        max(content.y1,box.y1)+bottom_pad))
                if clip.width<120 or clip.height<25:
                    continue
                seen.add(equation_id)
                result.append({"id":equation_id,"page":page_idx+1,
                               "clip_bbox":[float(round(v,3)) for v in clip],
                               "filename":"Equation "+equation_id+".png"})
                if len(result)>=maximum:
                    return result
    return result


def _equation_crop_edge_counts(pix) -> dict[str,int]:
    """Count dark pixels touching each rendered crop boundary."""
    from PIL import Image
    image=Image.frombytes("RGB",[pix.width,pix.height],pix.samples)
    width,height=image.size
    def count(points):
        return sum(min(image.getpixel(point))<235 for point in points)
    return {
        "left":count((0,y) for y in range(height)),
        "right":count((width-1,y) for y in range(height)),
        "top":count((x,0) for x in range(width)),
        "bottom":count((x,height-1) for x in range(width)),
    }


def verify_source_equation_crops(
        source: Path, folder: Path, rows: list[dict]) -> dict:
    """Recompute equation crops from the original PDF and reject clipping."""
    source,folder=Path(source),Path(folder)
    if (not source.is_file() or source.is_symlink()
            or not isinstance(rows,list)):
        raise ValueError("Invalid original equation crop evidence")
    source_sha=sha(source)
    seen=set()
    with fitz.open(source) as doc:
        for row in rows:
            equation_id=row.get("id")
            filename=row.get("filename")
            page=row.get("page")
            bounds=row.get("clip_bbox")
            if (not isinstance(equation_id,str) or equation_id in seen
                    or filename!="Equation "+equation_id+".png"
                    or not isinstance(page,int) or not 1<=page<=len(doc)
                    or not isinstance(bounds,list) or len(bounds)!=4
                    or not all(type(value) in (int,float)
                               and math.isfinite(value) for value in bounds)
                    or row.get("source_sha256")!=source_sha
                    or row.get("crop_from_original_pdf") is not True):
                raise ValueError("Invalid original equation crop identity")
            seen.add(equation_id)
            clip=fitz.Rect(bounds)
            if not clip.is_valid or not doc[page-1].rect.contains(clip):
                raise ValueError("Original equation crop exceeds source PDF")
            labels=doc[page-1].search_for("("+equation_id+")")
            if not any(clip.contains(label) for label in labels):
                raise ValueError("Original equation label absent from crop")
            pix=doc[page-1].get_pixmap(
                matrix=fitz.Matrix(2.0,2.0),clip=clip,alpha=False)
            edges=_equation_crop_edge_counts(pix)
            if any(count>3 for count in edges.values()):
                raise ValueError(
                    "Original equation touches crop boundary: "+str(edges))
            image=folder/filename
            if (not image.is_file() or image.is_symlink()
                    or sha(image)!=row.get("sha256")):
                raise ValueError("Original equation PNG SHA mismatch")
            witness=hashlib.sha256(pix.samples).hexdigest()
            if witness!=row.get("pdf_pixel_witness_sha256"):
                raise ValueError("Original equation PDF pixel witness mismatch")
    return {
        "status":"ORIGINAL_PDF_EQUATION_CROPS_VERIFIED",
        "source_sha256":source_sha,
        "equation_count":len(rows),
        "crop_boundaries_clear":True,
    }


def render_source_equations(source: Path, stage: Path,
                            rows: list[dict]) -> list[dict]:
    """Source SHA + crop bbox + exact page pixel provenance for equations."""
    ledger=[]
    with fitz.open(source) as doc:
        for row in rows:
            image=stage/row["filename"]
            clip=fitz.Rect(row["clip_bbox"])
            pix=doc[row["page"]-1].get_pixmap(
                matrix=fitz.Matrix(2.0,2.0),clip=clip,alpha=False)
            assert pix.width>200 and pix.height>50
            edges=_equation_crop_edge_counts(pix)
            if any(count>3 for count in edges.values()):
                raise ValueError(
                    "Original equation touches crop boundary: "+str(edges))
            encoded=pix.tobytes("png")
            assert len(encoded)>1000
            image.write_bytes(encoded)
            assert image.read_bytes()==encoded
            # Independently re-render PDF clip to verify that equation pixels
            # are genuinely from the unmodified original and not rewritten.
            witness=doc[row["page"]-1].get_pixmap(
                matrix=fitz.Matrix(2.0,2.0),clip=clip,alpha=False)
            assert pix.samples==witness.samples
            ledger.append({**row,"sha256":sha(image),
                "source_sha256":sha(source),"crop_from_original_pdf":True,
                "pdf_pixel_witness_sha256":
                    hashlib.sha256(pix.samples).hexdigest()})
    (stage/"source_equation_crop_evidence_v1.json").write_text(
        json.dumps({"equations":ledger,"original_pdf_sha256":sha(source)},
            indent=2),encoding="utf8")
    verify_source_equation_crops(source,stage,ledger)
    return ledger


def render_source_deck(source: Path, work: Path, stage: Path,
                       key: str, expected_source_sha256: str,
                       compiler: str="pdflatex",
                       required_concepts: tuple[str,...]|list[str]=()) -> dict:
    """Stage a deterministic candidate without touching live section outputs."""
    if stage.exists():raise FileExistsError(f"Fail closed: stage already exists {stage}")
    if sha(source)!=expected_source_sha256:
        raise ValueError("Original source SHA mismatch")
    if sha(work/"source.pdf")!=expected_source_sha256:
        raise ValueError("Work source SHA mismatch")
    all_figures=printed_source_captions(source)
    figures=scoped_source_figure_captions(source,key,all_figures)
    original=verify_figure_crops(work)
    if original.get("status") not in (
        "ALL_PRINTED_SOURCE_FIGURE_CROPS_VERIFIED","NO_PRINTED_FIGURES"):
        raise ValueError("Unverified original figure extraction")
    if len(figures)>10:
        raise ValueError("Too many printed figures for strict 18-page storyboard")
    section_title=_subject_name(source,key)
    statements=source_sentences(source,key)
    nfig=len(figures)
    equations=original_equation_regions(source,key)
    neqn=len(equations)
    ntext=17-nfig-neqn
    if ntext<6:raise ValueError("Insufficient room for teaching explanation after source images")
    # Use one or two complete, distinct source statements per content slide.
    # Never reach into chapter end matter merely to fill two bullets and never
    # pad or repeat a sparse numbered subsection.
    if len(statements)<ntext:
        raise ValueError(
            f"Too few complete source statements: {len(statements)} < {ntext}")
    nneeded=min(len(statements),ntext*2)
    visible_source_context=" ".join(
        [section_title]+[clean_source_text(f.get("caption_text",""))
                         for f in figures])
    bullets=take_evenly_with_concept_coverage(
        statements,nneeded,required_concepts,
        visible_context=visible_source_context)
    text_frames=partition_source_statements(bullets,ntext)
    # Title + 17 teaching frames, original figures each shown on one.
    figure_names=figure_ids(figures)
    fig_by_id={str(f["id"]):f for f in figures}
    eq_by_id={str(e["id"]):e for e in equations}
    tasks=[("text",i) for i in range(ntext)]
    # Interleave figures rather than displaying them all at the end.
    for j,fid in enumerate(figure_names):
        where=min(len(tasks),max(1,round((j+1)*(len(tasks)+1)/(nfig+1))))
        tasks.insert(where,("figure",fid))
    for j,eq in enumerate(equations):
        where=min(len(tasks),max(1,round((j+1)*(len(tasks)+1)/(neqn+1))))
        tasks.insert(where,("equation",eq["id"]))
    if len(tasks)!=17:
        raise AssertionError("Storyboard must have exactly 17 teaching frames")
    source_page_count=len(scoped_page_text(source,key))
    header=r"""
\documentclass[10.5pt]{beamer}
\usetheme{Madrid}
\setbeamertemplate{frametitle}[default]
\definecolor{lightblue}{RGB}{173,216,230}
\setbeamercolor{frametitle}{bg=lightblue, fg=black}
\setbeamertemplate{headline}{%
  \hfill%
  \insertframenumber{} / \inserttotalframenumber%
  \par%
}
\setbeamertemplate{footline}{}
\usepackage{amsmath}
\usepackage{amssymb}
\usepackage{amsfonts}
\usepackage[utf8]{inputenc}
\usepackage{graphicx}
"""
    latex=[header,r"\title{"+tex_safe(f"{key} {section_title}")+"}",
        r"\author{}",r"\date{}",r"\begin{document}",
        r"\begin{frame}",r"\titlepage",r"\end{frame}"]
    source_statement_sha=[]
    used_figures=[]
    for idx,(kind,value) in enumerate(tasks,start=1):
        if kind=="text":
            chunk=text_frames[value]
            topic=_topic(" ".join(x[0] for x in chunk),section_title)
            page=chunk[0][1]
            latex.append(frame(f"{topic} — source discussion {value+1}/{ntext}",
                               [s for s,_ in chunk],source_page=page))
            source_statement_sha.extend(hashlib.sha256(s.encode("utf8")).hexdigest()
                                        for s,_ in chunk)
        elif kind=="equation":
            eq=eq_by_id[value]
            named={"2.1":"Displacement","2.2":"Average velocity","2.3":"Average speed"}
            equation_title=(named[value] if key=="2.1" and value in named
                            else "Mathematical relationship")
            same_page=[s for s,pageno in statements if pageno==int(eq["page"])]
            concept=equation_title.lower()
            nearby=next((s for s in same_page if concept in s.lower() and len(s)<160),None)
            intro=[nearby] if nearby else []
            latex.append(frame(equation_title+" — Equation ("+value+")",intro,
                figure=eq["filename"],source_page=int(eq["page"])))
        else:
            fig=fig_by_id[value]
            fname=fig["filename"]
            if fname in used_figures:
                raise AssertionError("Repeated figure")
            used_figures.append(fname)
            caption=clean_source_text(fig.get("caption_text",""))
            # Source text can exceed the visual footer: preserve a short
            # complete leading sentence when possible, otherwise an explicitly
            # marked source prefix. Never invent a description.
            lead=source_caption_excerpt(caption)
            fig_title=re.sub(r"^Figure\s+\d+\.\d+\s*","",caption).strip()
            fig_title=(fig_title[:67].rsplit(" ",1)[0].rstrip(".")
                if len(fig_title)>67 else fig_title)
            latex.append(frame("Figure "+value+" — "+fig_title,[],
                               figure=fname,caption=lead,
                               source_page=int(fig["page"])))
    latex.append(r"\end{document}")
    full="\n".join(latex)+"\n"
    if full.count(r"\begin{frame}")!=18:
        raise ValueError("Wrong slide count")
    if any(full.count("{"+name+"}")!=1 for name in used_figures):
        raise ValueError("Figure coverage not unique and complete")
    style=default_style_errors(full)
    if style:raise ValueError("Beamer layout contract violations: "+str(style)[:600])
    stage.mkdir(parents=True,exist_ok=False)
    shutil.copy2(work/"source.pdf",stage/"source.pdf")
    shutil.copy2(work/"source_figure_chain_v1.json",
                 stage/"source_figure_chain_v1.json")
    equation_ledger=render_source_equations(source,stage,equations)
    # Keep the complete immutable crop inventory available for independent
    # verification, even though the storyboard renders only the subsection
    # subset established above.
    for fig in all_figures:
        name=fig["filename"]
        src=work/name
        if not src.is_file() or src.stat().st_size<1000:
            raise ValueError("Original source figure absent or trivial "+name)
        shutil.copy2(src,stage/name)
    (stage/"slides.tex").write_text(full,encoding="utf8")
    with (stage/"source_deck_compiler.log").open("w",encoding="utf8") as out:
        comp=subprocess.run([compiler,"-interaction=nonstopmode",
                "-halt-on-error","-file-line-error","slides.tex"],
            cwd=stage,stdout=out,stderr=subprocess.STDOUT,timeout=180)
    if comp.returncode:
        raise RuntimeError("Offline original-PDF LaTeX compilation failed")
    if not valid("slides",stage) or slide_pages(stage)!=18:
        raise RuntimeError("Latest slide validator failed")
    # A compiled PDF is not a verified candidate while any visible text lies
    # outside its physical page.  The later HP science gate repeats this check
    # independently; running it here prevents a misleading staged receipt.
    verify_text_within_slide_bounds(stage/"slides.pdf")
    rendered=verify_rendered_pdf_source_figures(
        stage,required_figures=[figure["filename"] for figure in figures])
    if rendered.get("status") not in (
            "SOURCE_CAPTION_PNG_LATEX_RENDERED_PDF_CHAIN_VERIFIED",
            "NO_REQUIRED_SOURCE_FIGURES"):
        raise RuntimeError("Original figure chain missing in rendered PDF")
    if verify_figure_crops(stage)["status"]!=original["status"]:
        raise RuntimeError("Independent source figure crop verification disagrees")
    return dict(status="ORIGINAL_PDF_EXCERPT_DECK_STAGED_VERIFIED",
        subchapter=key,source_sha256=expected_source_sha256,
        source_pages=source_page_count,source_statement_count=len(statements),
        used_statement_count=len(bullets),used_statement_sha256=source_statement_sha,
        source_figure_count=len(figures),
        figure_ids=figure_names,original_equations=equation_ledger,
        source_equation_count=len(equation_ledger),slides=18,
        slide_tex_sha256=sha(stage/"slides.tex"),
        slide_pdf_sha256=sha(stage/"slides.pdf"),
        original_source_figure_chain="PASS",
        rendered_original_source_figure_chain="PASS",
        required_curriculum_concepts=list(required_concepts),
        source_concept_selection=("PASS" if required_concepts
                                  else "NOT_REQUESTED"),
        new_gemini_slide_requests=0,
        delivery_status="STAGED_ONLY_NOT_COMPLETED")


def main(argv: list[str]|None=None) -> int:
    ap=argparse.ArgumentParser()
    ap.add_argument("--source",type=Path,required=True)
    ap.add_argument("--work",type=Path,required=True)
    ap.add_argument("--stage",type=Path,required=True)
    ap.add_argument("--key",required=True)
    ap.add_argument("--source-sha256",required=True)
    ap.add_argument("--required-concept",action="append",default=[])
    a=ap.parse_args(argv)
    proof=render_source_deck(
        a.source,a.work,a.stage,a.key,a.source_sha256,
        required_concepts=a.required_concept)
    (a.stage/"source_excerpt_deck_verification_v1.json").write_text(
        json.dumps(proof,indent=2),encoding="utf8")
    print(json.dumps(proof,ensure_ascii=False),flush=True)
    return 0

if __name__=="__main__":
    raise SystemExit(main())
