"""HP no-replay saved-Gemini-narration recovery with durable checkpoints."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from selenium_pipeline import hp_long_horizon_source_recovery_v1 as loop
from selenium_pipeline.hp_saved_narration_guard_v1 import (
    verify_rejected_saved_narration,
)


def setup_controller(tmp_path,monkeypatch,*,valid_claim=True):
    root=tmp_path/"Serway"
    section=root/"2"/"2.1"
    work=section/".microgen_work"
    work.mkdir(parents=True)
    cam=tmp_path/"campaign";(cam/"logs").mkdir(parents=True)
    artifacts=cam/"source_bound_auto_recovery_v1"
    candidate=work/"script.rejected_selenium_attempt_1.txt"
    candidate.write_bytes(b"**Slide 1 [10 sec]:\nOriginal scientific source response**")
    sha=hashlib.sha256(candidate.read_bytes()).hexdigest()
    (section/"source.pdf").write_bytes(b"%PDF-original source")
    prior_log=cam/"logs"/"latest_2_1_autonomous_source_video_v1.log"
    prior_log.write_text("Gemini submission registered; "
                         "Accepted fresh complete narration; "
                         "Preserved rejected narration")
    monkeypatch.setattr(loop,"ROOT",root)
    monkeypatch.setattr(loop,"CAM",cam)
    monkeypatch.setattr(loop,"ARTIFACTS",artifacts)
    monkeypatch.setattr(loop,"STATUS",cam/"controller_status.json")
    monkeypatch.setattr(loop,"_allowed",lambda key,job:True)
    monkeypatch.setattr(loop,"worker_alive",lambda:[])
    monkeypatch.setattr(loop,"cmdgit",lambda *x,**kwargs:"clean-latest-main")
    monkeypatch.setattr(loop,"note",lambda *x,**kwargs:None)
    claim=[{"source_sha256":"f"*64,"model":"neon",
            "status":"SEND_MAY_HAVE_OCCURRED"}]
    if not valid_claim:claim[0]["model"]="flash"
    monkeypatch.setattr(loop,"previous_claims",lambda _:claim)
    def pretend_proof(**kwargs):
        assert kwargs["source"]==section/"source.pdf"
        assert kwargs["prior_status"]=="EXITED_1"
        assert kwargs["prior_worker_exit"]==1
        return {
          "source_sha256":"f"*64,
          "candidate":str(candidate),
          "script_sha256":sha,
          "slide_count":18,
          "full_script_validator":"PASS",
          "new_slide_or_narration_requests":0,
        }
    monkeypatch.setattr(loop,"verify_rejected_saved_narration",
                        pretend_proof)
    calls=[]
    def stock_runner(key,job,entry,*,start_stage="narration"):
        calls.append({"key":key,"stage":start_stage,
                      "script":(work/"script.txt").read_bytes(),
                      "source_candidate":candidate.read_bytes()})
        return "EXITED_0"
    monkeypatch.setattr(loop,"_run_worker",stock_runner)
    old={"status":"EXITED_1","worker_exit_code":1,"subchapter":"2.1"}
    jobs={"2.1":{"source_sha256":"f"*64}}
    return section,work,cam,artifacts,candidate,old,jobs,calls


def test_saved_gemini_resume_once_at_script_qa_with_no_new_send(
        tmp_path,monkeypatch):
    section,work,cam,artifacts,candidate,old,jobs,calls=setup_controller(
        tmp_path,monkeypatch)
    original=candidate.read_bytes()
    assert loop.resume_complete_saved_narration_after_qa_rejection(old,jobs) is True
    assert len(calls)==1
    assert calls[0]["stage"]=="script_qa"
    assert calls[0]["script"]==calls[0]["source_candidate"]==original
    assert candidate.read_bytes()==original
    receipt=json.loads((artifacts/"saved_gemini_narration_no_replay_2_1.json").read_text())
    assert receipt["reserved"] is True
    assert receipt["original_narration_send_replays"]==0
    assert receipt["original_slide_send_replays"]==0
    assert (work/"source_bound_saved_gemini_narration_v1.json").exists()
    assert not loop.resume_complete_saved_narration_after_qa_rejection(old,jobs)
    assert len(calls)==1


def test_existing_script_is_never_overwritten(tmp_path,monkeypatch):
    section,work,cam,artifacts,candidate,old,jobs,calls=setup_controller(
        tmp_path,monkeypatch)
    original=b"Previously approved user manuscript"
    (work/"script.txt").write_bytes(original)
    assert loop.resume_complete_saved_narration_after_qa_rejection(old,jobs) is True
    assert (work/"script.txt").read_bytes()==original
    assert calls==[]


def test_extra_or_unidentified_claim_is_not_replayed(tmp_path,monkeypatch):
    section,work,cam,artifacts,candidate,old,jobs,calls=setup_controller(
        tmp_path,monkeypatch,valid_claim=False)
    assert not loop.resume_complete_saved_narration_after_qa_rejection(old,jobs)
    assert calls==[]
    assert not (work/"script.txt").exists()


@pytest.mark.parametrize("prior",[
    {"status":"RUN_RESERVED_NO_REPEAT","worker_exit_code":None,"subchapter":"2.1"},
    {"status":"EXITED_0","worker_exit_code":0,"subchapter":"2.1"},
    {"status":"EXITED_1","worker_exit_code":None,"subchapter":"2.1"},
])
def test_prior_outcome_must_be_terminal_failed_and_known(
        tmp_path,monkeypatch,prior):
    *_,old,jobs,calls=setup_controller(tmp_path,monkeypatch)
    assert not loop.resume_complete_saved_narration_after_qa_rejection(prior,jobs)
    assert not calls


def test_guard_rejects_missing_immutable_old_log_before_any_script_transfer(
        tmp_path):
    source=tmp_path/"source.pdf"
    source.write_bytes(b"%PDF-original")
    result=verify_rejected_saved_narration(
        source=source,work=tmp_path,section=tmp_path,
        prior_log=tmp_path/"not_present.log",
        prior_status="EXITED_1",prior_worker_exit=1,
        expected_source_sha256=hashlib.sha256(source.read_bytes()).hexdigest())
    assert result is None
