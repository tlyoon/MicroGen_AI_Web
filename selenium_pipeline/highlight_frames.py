"""Render static visual-emphasis frames from verified PDF rectangles and timing.

This preview renderer does NOT claim full audiovisual synchronization:
a future composer must encode frames at the exact WAV sample-derived times.
"""
from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw
import pymupdf

from .pdf_element_geometry import ElementGeometryError
from .storyboard_gate import canonical_sha256


def _clamped_edge_margins(
    box: tuple[float, float, float, float],
    *,
    width: int,
    height: int,
    scale: float,
    neighbor_rects: list[tuple[float, float, float, float]] | None = None,
) -> tuple[float, float, float, float]:
    """Compute (m_left, m_top, m_right, m_bottom) clamped against page bounds and neighbors."""
    x0, y0, x1, y1 = box
    base = 3.0 * scale
    m_left = min(base, x0)
    m_top = min(base, y0)
    m_right = min(base, width - x1)
    m_bottom = min(base, height - y1)
    if not neighbor_rects:
        m = min(m_left, m_top, m_right, m_bottom)
        return (m, m, m, m)
    min_pad = 1.0 * scale
    for nx0, ny0, nx1, ny1 in neighbor_rects:
        # Ignore overlapping/containing boxes (e.g. parent figure + subregion).
        if not (nx1 <= x0 or nx0 >= x1 or ny1 <= y0 or ny0 >= y1):
            continue
        horiz_overlap = min(x1, nx1) - max(x0, nx0) > 2.0 * scale
        vert_overlap = min(y1, ny1) - max(y0, ny0) > 2.0 * scale
        if horiz_overlap:
            if ny0 >= y1:
                gap = ny0 - y1
                m_bottom = min(m_bottom, max(min_pad, gap * 0.45))
            elif ny1 <= y0:
                gap = y0 - ny1
                m_top = min(m_top, max(min_pad, gap * 0.45))
        if vert_overlap:
            if nx0 >= x1:
                gap = nx0 - x1
                m_right = min(m_right, max(min_pad, gap * 0.45))
            elif nx1 <= x0:
                gap = x0 - nx1
                m_left = min(m_left, max(min_pad, gap * 0.45))
    return (
        min(m_left, x0),
        min(m_top, y0),
        min(m_right, width - x1),
        min(m_bottom, height - y1),
    )


def emphasize_source_rectangles(
    image: Image.Image,
    rectangles: list,
    *,
    scale: float,
    neighbor_rects: list | None = None,
) -> Image.Image:
    """Historical source-rectangle compositor; preview only, not acceptance.

    Restored from the independently archived original 25-Oct-2026
    `20261025_pr307_untimed_original_visual_pixels` renderer. Reuse the
    same path in old-preview verification and current storyboard rendering,
    so that a source-bound PNG is checked against its actual producer pixels.
    """
    if not (0.5 <= scale <= 4.0) or not rectangles:
        raise ElementGeometryError("Invalid visual emphasis scale or empty regions")
    rgba = image.convert("RGBA")
    overlay = Image.new("RGBA", rgba.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay, "RGBA")
    scaled_neighbors = None
    if neighbor_rects:
        scaled_neighbors = [
            tuple(float(v) * scale for v in r)
            for r in neighbor_rects
            if type(r) in (tuple, list) and len(r) == 4
        ]
    for rect in rectangles:
        if not (type(rect) in (tuple, list) and len(rect) == 4):
            raise ElementGeometryError("Expected four PDF point coordinates")
        x0, y0, x1, y1 = (v * scale for v in rect)
        if x0 >= x1 or y0 >= y1:
            raise ElementGeometryError("Highlight box invalid or clips page boundary")
        ml, mt, mr, mb = _clamped_edge_margins(
            (x0, y0, x1, y1),
            width=rgba.width,
            height=rgba.height,
            scale=scale,
            neighbor_rects=scaled_neighbors,
        )
        if min(ml, mt, mr, mb) <= 0:
            raise ElementGeometryError("Highlight box invalid or clips page boundary")
        draw.rounded_rectangle(
            (x0 - ml, y0 - mt, x1 + mr, y1 + mb), radius=3*scale,
            fill=(245, 197, 42, 25),
            outline=(235, 151, 7, 240), width=max(2, round(2*scale)))
    return Image.alpha_composite(rgba, overlay).convert("RGB")


def render_highlight_frames(
    clean_pdf: str | Path, storyboard: dict, geometry: dict,
    alignment: dict, *, output_dir: str | Path, scale: float = 2.0,
) -> list[dict]:
    """Render one PNG per semantic speech event; no existing output overwritten."""
    if not (0.5 <= scale <= 4.0):
        raise ElementGeometryError("Rendering scale must be 0.5..4.0")
    if (geometry["storyboard_sha256"] != canonical_sha256(storyboard)
            or alignment["storyboard_sha256"] != geometry["storyboard_sha256"]):
        raise ElementGeometryError("Highlight metadata no longer matches storyboard")
    targets = {e["element_id"]: e for e in geometry["elements"]}
    out = Path(output_dir)
    if not out.is_dir():
        raise ElementGeometryError("Preview output directory does not exist")
    plans = []
    with pymupdf.open(clean_pdf) as pdf:
        if len(pdf) != len(storyboard["slides"]):
            raise ElementGeometryError("PDF page count differs from storyboard")
        for idx, event in enumerate(alignment["events"], 1):
            sid = event["slide_id"]
            eids = event["element_ids"]
            if not eids or len(set(eids)) != len(eids):
                raise ElementGeometryError("Empty/duplicate highlight targets")
            boxes = []
            for eid in eids:
                item = targets.get(eid)
                if item is None or item["slide_id"] != sid:
                    raise ElementGeometryError("Speech references wrong slide/geometry")
                boxes.append(item["rect_pt"])
            page_index = targets[eids[0]]["page_index"]
            if any(targets[eid]["page_index"] != page_index for eid in eids):
                raise ElementGeometryError("One event cannot highlight multiple slides")
            neighbors = [
                el["rect_pt"]
                for eid_other, el in targets.items()
                if el["page_index"] == page_index and eid_other not in eids
            ]
            output = out/f"event_{idx:04d}.png"
            if output.exists():
                raise ElementGeometryError("Refusing to overwrite an existing highlight frame")
            plans.append((event, page_index, boxes, neighbors, output))

        result = []
        for event, page_index, boxes, neighbors, output in plans:
            pix = pdf[page_index].get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
            base = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            image = emphasize_source_rectangles(
                base, boxes, scale=scale, neighbor_rects=neighbors,
            )
            with output.open("xb") as stream:
                image.save(stream, format="PNG")
            result.append({
                "file": str(output), "slide_id": event["slide_id"],
                "segment_id": event["segment_id"],
                "start_ms": event["start_ms"], "end_ms": event["end_ms"],
                "element_ids": event["element_ids"],
            })
        return result
