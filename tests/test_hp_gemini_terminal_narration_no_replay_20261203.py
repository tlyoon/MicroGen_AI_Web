"""Regression for HP Gemini explicit narration failure: stop *without* re-Send.
No Chrome/browser/network/provider calls in these tests.
"""
from __future__ import annotations
import pytest
from selenium_pipeline.slide_transport_guard import IndeterminateSend
from selenium_pipeline.vendor_template_v2.gen_script_selenium_v15 import (
    is_explicit_gemini_narration_terminal_error,
    wait_for_fresh_complete_narration_dom,
)
ERROR=("Gemini said I encountered an error doing what you asked. "
       "Could you try again?")

class _VisibleResponse:
    def __init__(self,text):self.text=text
    def is_displayed(self):return True
    def get_attribute(self,name):
        return self.text if name=="innerText" else None

class _ReadOnlyFakeDriver:
    current_url="https://gemini.google.com/app/new_lecture"
    def __init__(self,text,active=False,interrupted=False):
        self.text=text
        self.active=active
        self.interrupted=interrupted
        self.count=0
    def find_elements(self,by,selector):
        assert (by,selector)==("css selector","model-response")
        self.count+=1
        return [_VisibleResponse(self.text)]
    def execute_script(self,script):
        assert "document.querySelectorAll" in script
        if "const generating=" in script:
            return [self.active,self.interrupted]
        return False

def test_actual_hp_gemini_error_exact_signature_only():
    assert is_explicit_gemini_narration_terminal_error(ERROR)
    assert is_explicit_gemini_narration_terminal_error(
        "  I encountered an error doing what you asked.\nCould you try again?  ")
    for text in (
        "", "Connection interrupted", "Waiting for the complete answer",
        "Gemini said I encountered an error doing what you asked.",
        "Gemini said I encountered an error doing what you asked. Could you try again? Slide 1 [30 sec]:",
        "I encountered an error that I cannot resolve in a physics equation.",
    ):
        assert not is_explicit_gemini_narration_terminal_error(text)

def test_fresh_settled_error_fails_fast_no_replay_or_copy():
    fake=_ReadOnlyFakeDriver(ERROR,active=False)
    with pytest.raises(IndeterminateSend,match="EXPLICIT_GEMINI_NARRATION_TERMINAL_ERROR_NO_REPLAY"):
        wait_for_fresh_complete_narration_dom(
            fake,baseline_text="",expected_slide_count=18,
            baseline_url="https://gemini.google.com/app",
            timeout=1,poll=0.0001)
    assert 2<=fake.count<=6

def test_stale_prior_error_same_baseline_not_falsely_attributed():
    fake=_ReadOnlyFakeDriver(ERROR)
    assert wait_for_fresh_complete_narration_dom(
        fake,baseline_text=ERROR,expected_slide_count=18,
        baseline_url="https://gemini.google.com/app",
        timeout=0.005,poll=0.0001)==""


def test_active_gemini_stop_does_not_trigger_terminal_error():
    fake=_ReadOnlyFakeDriver(ERROR,active=True)
    assert wait_for_fresh_complete_narration_dom(
        fake,baseline_text="",expected_slide_count=18,
        timeout=0.005,poll=0.0001)==""


def test_interrupted_connection_does_not_trigger_terminal_error():
    fake=_ReadOnlyFakeDriver(ERROR,interrupted=True)
    assert wait_for_fresh_complete_narration_dom(
        fake,baseline_text="",expected_slide_count=18,
        timeout=0.005,poll=0.0001)==""


def test_fresh_but_nonerror_partial_narration_still_waits():
    fake=_ReadOnlyFakeDriver("**Slide 1 [10 sec]:\nThe Concept of Force**")
    assert wait_for_fresh_complete_narration_dom(
        fake,baseline_text="",expected_slide_count=18,
        timeout=0.005,poll=0.0001)==""
