"""Failure injection for codex sandbox source-PDF snapshots on HP/CI."""
from __future__ import annotations

from pathlib import Path
import hashlib
import json

import pytest

from selenium_pipeline import hp_engineering_source_evidence_v1 as evidence
from selenium_pipeline import hp_unattended_engineering_v1 as supervisor


def fixture(tmp_path):
    root=tmp_path/"source"
    section=root/"5"/"5.7"
    work=section/".microgen_work"
    work.mkdir(parents=True)
    src=section/"source.pdf"
    src.write_bytes(b"%PDF-1.7 author supplied original PDF source for 5.7")
    (work/"slides.tex").write_text("Existing rejected scientific layout")
    (work/"slides.pdf").write_bytes(b"%PDF-1.7 candidate source deck")
    campaign=tmp_path/"campaign"
    stage=campaign/"source_bound_auto_recovery_v1"
    stage.mkdir(parents=True)
    (stage/"attempt_5_7.json").write_text(json.dumps({
      "status":"BLOCKED_PEDAGOGIC_QA",
      "reason":"ValueError: Text outside slide on page 18",
      "source_sha256":evidence.sha(src),
      "code_sha":"abc",
      "secret_access_token":"DO_NOT_COPY_SENSITIVE_VALUE"}))
    staged=stage/("stage_5_7_"+evidence.sha(src)[:12]+"_abc")
    staged.mkdir()
    (staged/"source.pdf").write_bytes(src.read_bytes())
    (staged/"slides.tex").write_text("UNVERIFIED caption PDF candidate")
    (staged/"slides.pdf").write_bytes(b"%PDF invalid source deck debug only")
    manifest=root/"jobs.json"
    manifest.write_text(json.dumps({"jobs":{
      "5.7":{"source_sha256":evidence.sha(src),
             "status":"BLOCKED_SOURCE"}}}))
    wt=tmp_path/"isolated"
    wt.mkdir()
    task={"key":"5.7","source_path":str(src),
        "kind":"LAYOUT_BOUNDS_REPAIR",
        "last_failure":"Text outside slide on page 18"}
    return wt,task,manifest,campaign,src


def test_exact_original_pdf_and_failed_layout_copied_into_isolated_worktree(tmp_path):
    wt,task,manifest,campaign,src=fixture(tmp_path)
    dst=evidence.stage_source_evidence(wt,task,manifest,campaign)
    assert dst==wt/evidence.DIRECTORY
    assert (dst/"source.pdf").read_bytes()==src.read_bytes()
    assert (dst/"work_diagnostic"/"slides.tex").is_file()
    assert (dst/"staged_candidate_diagnostic"/"slides.pdf").is_file()
    record=json.loads((dst/"provenance.json").read_text("utf8"))
    assert record["original_source_sha256"]==evidence.sha(src)
    assert len(record["files"])>=5
    excerpt=json.loads((dst/"previous_safe_error_excerpt.json").read_text("utf8"))
    assert "secret_access_token" not in excerpt
    assert excerpt["reason"]=="ValueError: Text outside slide on page 18"
    result=evidence.verify_and_clear_source_evidence(wt,task)
    assert result["status"]=="EXACT_PRIVATE_SOURCE_EVIDENCE_VERIFIED_AND_CLEANED"
    assert not dst.exists()
    assert src.read_bytes().startswith(b"%PDF")


def test_untrusted_agent_cannot_change_source_evidence_and_pass(tmp_path):
    wt,task,manifest,campaign,src=fixture(tmp_path)
    d=evidence.stage_source_evidence(wt,task,manifest,campaign)
    (d/"source.pdf").write_bytes(b"%PDF-altered by coding agent")
    with pytest.raises(ValueError,match="Agent modified immutable source evidence"):
        evidence.verify_and_clear_source_evidence(wt,task)
    assert src.read_bytes().startswith(b"%PDF-1.7")
    assert d.exists()


def test_untracked_source_evidence_file_cannot_be_hidden(tmp_path):
    wt,task,manifest,campaign,src=fixture(tmp_path)
    d=evidence.stage_source_evidence(wt,task,manifest,campaign)
    (d/"unexpected.txt").write_text("Untrusted prompt injection")
    with pytest.raises(ValueError,match="list of immutable"):
        evidence.verify_and_clear_source_evidence(wt,task)
    assert (d/"unexpected.txt").is_file()


def test_wrong_authoritative_pdf_sha_fails_before_copy(tmp_path):
    wt,task,manifest,campaign,src=fixture(tmp_path)
    jobs=json.loads(manifest.read_text())
    jobs["jobs"]["5.7"]["source_sha256"]="0"*64
    manifest.write_text(json.dumps(jobs))
    with pytest.raises(ValueError,match="not equal to authoritative"):
        evidence.stage_source_evidence(wt,task,manifest,campaign)
    assert not (wt/evidence.DIRECTORY).exists()


def test_no_replay_of_unknown_evidence_sandbox(tmp_path):
    wt,task,manifest,campaign,src=fixture(tmp_path)
    evidence.stage_source_evidence(wt,task,manifest,campaign)
    with pytest.raises(FileExistsError,match="must be independently reconciled"):
        evidence.stage_source_evidence(wt,task,manifest,campaign)
    assert src.is_file()


def test_original_source_is_never_modified_during_copy_cleanup(tmp_path):
    wt,task,manifest,campaign,src=fixture(tmp_path)
    h=hashlib.sha256(src.read_bytes()).hexdigest()
    evidence.stage_source_evidence(wt,task,manifest,campaign)
    evidence.verify_and_clear_source_evidence(wt,task)
    assert hashlib.sha256(src.read_bytes()).hexdigest()==h


def test_codex_prompt_references_private_snapshot_not_drive_access():
    task={"key":"5.7","kind":"LAYOUT_BOUNDS_REPAIR",
      "campaign_reason":"PRIOR_GEMINI_CLAIM_EXISTS",
      "last_attempt_status":"BLOCKED",
      "last_failure":"Text outside slide",
      "source_path":"G:\\My Drive\\Serway\\5\\5.7\\source.pdf",
      "old_receipt_path":None}
    prompt=supervisor.task_prompt(task,Path("C:/isolated"),"a"*40)
    assert evidence.DIRECTORY in prompt
    assert "Google Drive G: is inaccessible" in prompt
    assert "Any agent modification" in prompt
    assert "Do NOT" in prompt
    assert "sandbox" in prompt.lower() and "worktree" in prompt.lower()


def test_supervisor_refuses_to_approve_changes_without_source_copy():
    import inspect
    assert "verify_and_clear_source_evidence" in inspect.getsource(supervisor.run_local_tests)
    assert "stage_source_evidence" in inspect.getsource(supervisor.execute_tick)
    assert "stage_source_evidence" in inspect.getsource(supervisor.monitor_pr)
    assert "PRIVATE_SOURCE_EVIDENCE_DIR" in inspect.getsource(supervisor.codex_once)
