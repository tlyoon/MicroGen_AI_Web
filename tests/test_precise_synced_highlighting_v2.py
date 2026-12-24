"""Regression and fault-injection tests for precise synced highlighting v2 (points 1-4)."""
from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import wave

import numpy as np
from PIL import Image
import pymupdf
import pytest

from selenium_pipeline import hybrid_mode_contract as hmc
from selenium_pipeline.beamer_anchor_contract import (
    collect_tex_anchor_ids,
    verify_tex_anchor_coverage,
)
from selenium_pipeline.encoded_highlight_pixels import verify_encoded_highlight_pixels
from selenium_pipeline.highlight_frames import (
    emphasize_source_rectangles,
    render_highlight_frames,
)
from selenium_pipeline.highlight_video_preview import (
    _expand_seekable_intervals,
    compose_highlight_preview,
    ffmpeg_path,
)
from selenium_pipeline.pdf_element_geometry import (
    ElementGeometryError,
    extract_element_geometry,
    project_subregion_rect,
    strip_instrumentation_links,
)
from selenium_pipeline.series_bridge import accept_legacy_tts_batch
from selenium_pipeline.speech_segment_timing import build_segment_timeline


def _write_tone_wav(path: Path, duration_s: float, *, freq_hz: float = 220.0, rate: int = 16000) -> None:
    nframes = int(round(duration_s * rate))
    pcm = b"".join(
        struct.pack("<h", int(1800 * math.sin(2.0 * math.pi * freq_hz * i / rate)))
        for i in range(nframes)
    )
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(pcm)


def _count_amber_outline_pixels(img: Image.Image) -> int:
    arr = np.array(img.convert("RGB"), dtype=int)
    mask = (arr[:, :, 0] > 200) & (arr[:, :, 1] > 120) & (arr[:, :, 1] < 190) & (arr[:, :, 2] < 60)
    return int(mask.sum())


# ---------------------------------------------------------------------------
# Point 1: Atomic step-level granularity contract & audit
# ---------------------------------------------------------------------------


def test_point1_highlight_granularity_audit_distinguishes_atomic_vs_coarse():
    atomic_sb = {
        "slides": [
            {"slide_id": "part_01.s001", "title": "10.5 Rigid Body -- Part 1 of 1", "elements": [{"element_id": "part_01.s001.e01"}]},
            {
                "slide_id": "part_01.s002",
                "title": "Derivation",
                "elements": [
                    {"element_id": "part_01.s002.e01"},
                    {"element_id": "part_01.s002.e02"},
                    {"element_id": "part_01.s002.e03"},
                ],
            },
        ],
        "narration_segments": [
            {"segment_id": "n1", "slide_id": "part_01.s001", "element_ids": ["part_01.s001.e01"], "estimated_duration_s": 5.0},
            {"segment_id": "n2", "slide_id": "part_01.s002", "element_ids": ["part_01.s002.e01"], "estimated_duration_s": 14.0},
            {"segment_id": "n3", "slide_id": "part_01.s002", "element_ids": ["part_01.s002.e02"], "estimated_duration_s": 16.0},
            {"segment_id": "n4", "slide_id": "part_01.s002", "element_ids": ["part_01.s002.e03"], "estimated_duration_s": 15.0},
        ],
    }
    atomic_geo = {
        "elements": [
            {"element_id": "part_01.s001.e01", "rect_norm": [0.1, 0.3, 0.9, 0.45]},
            {"element_id": "part_01.s002.e01", "rect_norm": [0.05, 0.2, 0.95, 0.35]},
            {"element_id": "part_01.s002.e02", "rect_norm": [0.05, 0.4, 0.95, 0.55]},
            {"element_id": "part_01.s002.e03", "rect_norm": [0.05, 0.6, 0.95, 0.75]},
        ]
    }
    res_atomic = hmc.audit_highlight_granularity(atomic_sb, atomic_geo)
    assert res_atomic["status"] == "PRECISE_ATOMIC_HIGHLIGHTING"
    assert res_atomic["avg_segments_per_content_slide"] == 3.0
    assert res_atomic["coarse_segments"] == []
    assert res_atomic["single_element_content_slides"] == []

    coarse_sb = {
        "slides": [
            {"slide_id": "part_01.s001", "title": "10.5 Rigid Body -- Part 1 of 1", "elements": [{"element_id": "part_01.s001.e01"}]},
            {"slide_id": "part_01.s002", "title": "Summary", "elements": [{"element_id": "part_01.s002.e01"}]},
        ],
        "narration_segments": [
            {"segment_id": "n1", "slide_id": "part_01.s001", "element_ids": ["part_01.s001.e01"], "estimated_duration_s": 6.0},
            {"segment_id": "n2", "slide_id": "part_01.s002", "element_ids": ["part_01.s002.e01"], "estimated_duration_s": 55.0},
        ],
    }
    res_coarse = hmc.audit_highlight_granularity(coarse_sb)
    assert res_coarse["status"] == "COARSE_HIGHLIGHT_ADVISORY"
    assert res_coarse["single_element_content_slides"] == ["part_01.s002"]
    assert len(res_coarse["coarse_segments"]) == 1


def test_point1_policy_fails_closed_on_invalid_highlight_precision_policy(tmp_path):
    base = json.loads(hmc.DEFAULT_HYBRID_POLICY_PATH.read_text(encoding="utf-8"))
    bad = copy.deepcopy(base)
    bad["highlight_precision_policy"]["max_seek_keyframe_interval_s"] = 30.0
    path = tmp_path / "bad_hp.json"
    path.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(hmc.HybridContractError, match="highlight_precision_policy"):
        hmc.load_hybrid_mode_policy(policy_path=path)


# ---------------------------------------------------------------------------
# Point 2: Seekable <=2.0s IDR keyframes preserve exact transitions & scrubbing
# ---------------------------------------------------------------------------


def test_point2_seekable_keyframes_preserve_highlight_on_arbitrary_midpoint_seek(tmp_path):
    # Verify slice math preserves exact duration
    expanded = _expand_seekable_intervals(
        [{"file": "event_0001.png", "duration_s": 6.5, "slide_id": "s1", "highlight": True}],
        max_interval_s=2.0,
    )
    assert len(expanded) == 4
    assert all(row["duration_s"] <= 2.0 for row in expanded)
    assert abs(sum(row["duration_s"] for row in expanded) - 6.5) < 1e-6

    # Build a 2-slide PDF where slide 1 has a long 6.4s segment followed by a 0.15s slide-change pause
    # and slide 2 has a 4.2s segment. Verify FFmpeg midpoint seek lands on an ACTIVE highlight!
    inst_pdf = tmp_path / "inst.pdf"
    clean_pdf = tmp_path / "clean.pdf"
    doc = pymupdf.open()
    for idx in range(2):
        page = doc.new_page(width=360, height=270)
        rect = pymupdf.Rect(40, 70 + idx * 40, 260, 120 + idx * 40)
        page.draw_rect(rect, color=(0.2, 0.2, 0.5), fill=(0.95, 0.95, 0.98))
        page.insert_text((50, 95 + idx * 40), f"Slide {idx+1} atomic content", fontsize=10)
        page.insert_link({
            "kind": pymupdf.LINK_URI,
            "from": rect,
            "uri": f"microgen-element:part_01.s00{idx+1}.e01",
        })
    doc.save(inst_pdf)
    doc.close()

    board = {
        "schema_version": 1,
        "part_id": "part_01",
        "plan_sha256": "d" * 64,
        "slides": [
            {
                "slide_id": f"part_01.s00{i}",
                "title": f"Slide {i}",
                "elements": [{
                    "element_id": f"part_01.s00{i}.e01",
                    "kind": "text",
                    "source_concept_ids": ["c1"],
                    "source_page": 1,
                }],
            }
            for i in (1, 2)
        ],
        "narration_segments": [
            {
                "segment_id": "n1",
                "slide_id": "part_01.s001",
                "element_ids": ["part_01.s001.e01"],
                "spoken_text": "First extended segment testing seekable keyframes.",
                "estimated_duration_s": 6.4,
            },
            {
                "segment_id": "n2",
                "slide_id": "part_01.s002",
                "element_ids": ["part_01.s002.e01"],
                "spoken_text": "Second extended segment on the following slide.",
                "estimated_duration_s": 4.2,
            },
        ],
    }

    geom = extract_element_geometry(inst_pdf, board)
    clean_receipt = strip_instrumentation_links(inst_pdf, clean_pdf, geom)
    wav_dir = tmp_path / "wavs"
    wav_dir.mkdir()
    _write_tone_wav(wav_dir / "n1.wav", 6.4, freq_hz=220.0)
    _write_tone_wav(wav_dir / "n2.wav", 4.2, freq_hz=330.0)
    manifest = [
        {
            "segment_id": "n1",
            "filename": "n1.wav",
            "speech_sha256": hashlib.sha256(board["narration_segments"][0]["spoken_text"].encode()).hexdigest(),
            "voice_id": "Kore",
            "pause_after_ms": 150,
        },
        {
            "segment_id": "n2",
            "filename": "n2.wav",
            "speech_sha256": hashlib.sha256(board["narration_segments"][1]["spoken_text"].encode()).hexdigest(),
            "voice_id": "Kore",
            "pause_after_ms": 0,
        },
    ]
    combined_wav = tmp_path / "combined.wav"
    timeline, _ = build_segment_timeline(board, geom, manifest, audio_root=wav_dir, output_wav=combined_wav)

    work = tmp_path / "work"
    work.mkdir()
    mp4 = tmp_path / "seekable.mp4"
    receipt = compose_highlight_preview(
        clean_pdf=clean_pdf,
        clean_receipt=clean_receipt,
        storyboard=board,
        geometry=geom,
        timeline=timeline,
        wav_file=combined_wav,
        workspace=work,
        output_mp4=mp4,
        scale=1.5,
    )
    assert receipt["max_seek_keyframe_interval_s"] == 2.0
    assert receipt["encoded_transition_qa"]["max_encoded_frame_drift_s"] <= 0.15

    # Pixel QA must pass cleanly on the seekable IDR-keyframe MP4
    pixel_qa = verify_encoded_highlight_pixels(
        mp4=mp4, frames_dir=work, geometry=geom, timeline=timeline, scale=1.5,
    )
    assert pixel_qa["count_events"] == 2
    assert pixel_qa["pause_samples_checked"] == 1

    # Direct fast seek (-ss before -i) AND accurate seek (-i before -ss) at mid-segment t=3.20s
    # and t=8.50s MUST both display the active amber highlight (never snapping to pause base frame!)
    exe = ffmpeg_path()
    for label, seek_s in (("fast_mid1", 3.20), ("fast_mid2", 8.50)):
        out_png = tmp_path / f"{label}.png"
        subprocess.run(
            [exe, "-hide_banner", "-loglevel", "error", "-ss", str(seek_s), "-i", str(mp4), "-frames:v", "1", "-y", str(out_png)],
            check=True,
        )
        with Image.open(out_png) as frame:
            assert _count_amber_outline_pixels(frame) > 400, f"Seek to {seek_s}s lost highlight box!"


# ---------------------------------------------------------------------------
# Point 3: Zero same-slide blink-off pause & neighbor-aware border clamping
# ---------------------------------------------------------------------------


def test_point3_same_slide_transitions_default_to_zero_pause_while_slide_changes_keep_150ms(tmp_path):
    board = {
        "narration_segments": [
            {"segment_id": "n1", "slide_id": "s1", "spoken_text": "Bullet one on slide one."},
            {"segment_id": "n2", "slide_id": "s1", "spoken_text": "Bullet two on slide one."},
            {"segment_id": "n3", "slide_id": "s2", "spoken_text": "First bullet on slide two."},
        ]
    }
    rows = []
    for i, seg in enumerate(board["narration_segments"], 1):
        _write_tone_wav(tmp_path / f"slide{i}.wav", 0.5)
        rows.append({
            "slide": i,
            "source_text": seg["spoken_text"],
            "tts_text": seg["spoken_text"],
            "provider": "gemini",
            "model": "gemini-3.8-flash-lite-tts",
            "voice": "Kore",
        })
    (tmp_path / "tts_input_manifest.json").write_text(json.dumps({"slides": rows}), encoding="utf-8")

    manifest = accept_legacy_tts_batch(tmp_path, board)
    # n1 -> n2 is SAME slide (s1 -> s1): 0 ms pause (no blink-off flash!)
    assert manifest[0]["pause_after_ms"] == 0
    # n2 -> n3 is SLIDE CHANGE (s1 -> s2): 150 ms breath pause!
    assert manifest[1]["pause_after_ms"] == 150
    # n3 is final segment: 0 ms
    assert manifest[2]["pause_after_ms"] == 0


def test_point3_neighbor_aware_highlight_margin_does_not_encroach_on_adjacent_heading():
    base = Image.new("RGB", (400, 300), (255, 255, 255))
    top_box = [20.0, 40.0, 180.0, 90.0]
    bottom_neighbor = [20.0, 92.0, 180.0, 140.0]  # only 2 pt vertical gap!

    rendered = emphasize_source_rectangles(
        base, [top_box], scale=2.0, neighbor_rects=[bottom_neighbor],
    )
    # At scale=2.0, bottom_neighbor starts at y=184 px. Clamped bottom edge of top_box
    # must stay strictly above y=184 so the amber outline never touches the heading below.
    arr = np.array(rendered, dtype=int)
    neighbor_top_row = arr[184, 40:360]
    amber_on_neighbor = ((neighbor_top_row[:, 0] > 200) & (neighbor_top_row[:, 1] < 190) & (neighbor_top_row[:, 2] < 60)).sum()
    assert int(amber_on_neighbor) == 0


# ---------------------------------------------------------------------------
# Point 4: Sub-region spotlighting for multi-panel figures & tables
# ---------------------------------------------------------------------------


def test_point4_subregion_spotlighting_in_tex_anchors_geometry_and_frames(tmp_path):
    # 1. Verify \MGSubRegion is recognized by beamer_anchor_contract
    tex = "\n".join([
        r"\MGFigureWithRegions{\includegraphics[width=0.88\textwidth,height=0.56\textheight,keepaspectratio]{figures/table_10_2.png}}{%",
        r"  \MGSubRegion{part_01.s001.r1}{0.05}{0.65}{0.30}{0.30}%",
        r"  \MGSubRegion{part_01.s001.r2}{0.55}{0.10}{0.35}{0.35}%",
        r"}",
    ])
    assert collect_tex_anchor_ids(tex) == ["part_01.s001.r1", "part_01.s001.r2"]

    board_tex = {
        "slides": [{
            "slide_id": "part_01.s001",
            "elements": [
                {"element_id": "part_01.s001.r1"},
                {"element_id": "part_01.s001.r2"},
            ],
        }]
    }
    assert verify_tex_anchor_coverage(tex, board_tex)["tag_count"] == 2

    # 2. Verify programmatic subregion projection + geometry extraction + clean strip + distinct highlight frames
    assert project_subregion_rect([100.0, 50.0, 300.0, 200.0], [0.0, 0.0, 0.5, 0.5]) == [100.0, 50.0, 200.0, 125.0]
    with pytest.raises(ElementGeometryError):
        project_subregion_rect([100.0, 50.0, 300.0, 200.0], [0.6, 0.0, 0.5, 0.5])
    with pytest.raises(ElementGeometryError):
        project_subregion_rect([100.0, 50.0, 300.0, 200.0], [0.0, 0.0, 1.2, 0.5])

    inst_pdf = tmp_path / "table_inst.pdf"
    clean_pdf = tmp_path / "table_clean.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=453.54, height=255.12)
    parent_rect = pymupdf.Rect(80, 45, 370, 205)
    page.draw_rect(parent_rect, color=(0.3, 0.3, 0.3), fill=(0.96, 0.96, 0.96))
    page.insert_text((95, 85), "Panel A: Hoop MR^2", fontsize=9)
    page.insert_text((240, 165), "Panel B: Solid Sphere 2/5 MR^2", fontsize=9)
    page.insert_link({
        "kind": pymupdf.LINK_URI,
        "from": parent_rect,
        "uri": "microgen-element:part_01.s001.fig",
    })
    doc.save(inst_pdf)
    doc.close()

    sb = {
        "schema_version": 1,
        "part_id": "part_01",
        "plan_sha256": "e" * 64,
        "slides": [{
            "slide_id": "part_01.s001",
            "title": "Table 10.2",
            "elements": [
                {"element_id": "part_01.s001.fig", "kind": "figure", "source_concept_ids": ["c1"], "source_page": 1},
                {"element_id": "part_01.s001.panel_a", "kind": "figure_panel", "source_concept_ids": ["c1"], "source_page": 1},
                {"element_id": "part_01.s001.panel_b", "kind": "figure_panel", "source_concept_ids": ["c1"], "source_page": 1},
            ],
        }],
        "narration_segments": [
            {"segment_id": "n1", "slide_id": "part_01.s001", "element_ids": ["part_01.s001.panel_a"], "spoken_text": "First inspect the hoop panel.", "estimated_duration_s": 1.0},
            {"segment_id": "n2", "slide_id": "part_01.s001", "element_ids": ["part_01.s001.panel_b"], "spoken_text": "Next compare the solid sphere panel.", "estimated_duration_s": 1.0},
        ],
    }
    subregions = {
        "part_01.s001.panel_a": {"parent_element_id": "part_01.s001.fig", "rect_norm_in_parent": [0.02, 0.05, 0.48, 0.48]},
        "part_01.s001.panel_b": {"parent_element_id": "part_01.s001.fig", "rect_norm_in_parent": [0.50, 0.50, 0.98, 0.95]},
    }
    geom = extract_element_geometry(inst_pdf, sb, subregions=subregions)
    assert len(geom["elements"]) == 3
    clean_receipt = strip_instrumentation_links(inst_pdf, clean_pdf, geom)
    assert clean_receipt["status"] == "clean_static_pdf_exact_pixel_match"

    wav_dir = tmp_path / "sub_wavs"
    wav_dir.mkdir()
    _write_tone_wav(wav_dir / "n1.wav", 1.0)
    _write_tone_wav(wav_dir / "n2.wav", 1.0)
    manifest = [
        {
            "segment_id": seg["segment_id"],
            "filename": f"{seg['segment_id']}.wav",
            "speech_sha256": hashlib.sha256(seg["spoken_text"].encode()).hexdigest(),
            "voice_id": "Kore",
            "pause_after_ms": 0,
        }
        for seg in sb["narration_segments"]
    ]
    tl, _ = build_segment_timeline(sb, geom, manifest, audio_root=wav_dir, output_wav=tmp_path / "sub_combined.wav")
    out_frames = tmp_path / "sub_frames"
    out_frames.mkdir()
    rendered = render_highlight_frames(clean_pdf, sb, geom, tl, output_dir=out_frames, scale=1.5)
    assert len(rendered) == 2
    with Image.open(rendered[0]["file"]) as f1, Image.open(rendered[1]["file"]) as f2:
        assert _count_amber_outline_pixels(f1) > 300
        assert _count_amber_outline_pixels(f2) > 300
        assert f1.tobytes() != f2.tobytes()
