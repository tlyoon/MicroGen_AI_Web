"""Regression: accepted saved narration is published when resuming at script_qa.

No browser, no TTS and no media calls. Preserve strict fail-closed behavior:
a rejected script is never published by diagnostic-only publication.
"""
from __future__ import annotations

from pathlib import Path
from selenium_pipeline.output_paths import OUTPUT_NAMES, publish_stage_outputs


def files(tmp_path: Path):
    src=tmp_path/"Serway"/"2"/"2.1"
    src.mkdir(parents=True)
    work=src/".microgen_work";work.mkdir()
    source=src/"source.pdf";source.write_bytes(b"%PDF-original-content")
    approved=b"**Slide 1 [10 sec]:\nOriginal approved Gemini response.**"
    (work/"script.txt").write_bytes(approved)
    (work/"script_risk_report.json").write_text('{"summary":{"blocking":0,"slides":1}}')
    (work/"script_risk_report.md").write_text("All QA passed.")
    (work/"microgen_script_qa.log").write_text("script QA passed")
    return source,work,approved


def test_stock_script_qa_publication_includes_approved_narration(tmp_path):
    source,work,original=files(tmp_path)
    published=publish_stage_outputs(work,source,"script_qa")
    assert source.parent.joinpath("script.txt").read_bytes()==original
    assert source.parent.joinpath("script_risk_report.json").is_file()
    assert source.parent.joinpath("microgen_script_qa.log").is_file()
    assert set(p.name for p in published)>={"script.txt","script_risk_report.json"}
    assert "script.txt" in OUTPUT_NAMES["script_qa"]


def test_failed_qa_diagnostics_never_publish_rejected_script(tmp_path):
    source,work,original=files(tmp_path)
    published=publish_stage_outputs(work,source,"script_qa",
                                   diagnostics_only=True)
    assert not source.parent.joinpath("script.txt").exists()
    assert source.parent.joinpath("script_risk_report.json").is_file()
    assert all(p.name!="script.txt" for p in published)
    assert (work/"script.txt").read_bytes()==original


def test_duplicate_successful_publication_is_byte_exact(tmp_path):
    source,work,original=files(tmp_path)
    publish_stage_outputs(work,source,"script_qa")
    result=publish_stage_outputs(work,source,"script_qa")
    assert source.parent.joinpath("script.txt").read_bytes()==original
    assert "script.txt" in (p.name for p in result)


def test_other_stage_outputs_unchanged():
    assert "script.txt" in OUTPUT_NAMES["narration"]
    assert "script.txt" not in OUTPUT_NAMES["tts_qa"]
    assert "script.txt" not in OUTPUT_NAMES["video"]
