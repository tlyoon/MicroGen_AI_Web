"""HP 2026-12-02 regression: intercepted owned Gemini model picker has a
single pre-Send-only Escape recovery. It never navigates, submits or retries.
"""
from unittest.mock import patch
import pytest
from selenium.common.exceptions import ElementClickInterceptedException
from selenium_pipeline import gemini_model

class Item:
    def __init__(self, displayed=True): self.displayed=displayed
    def is_displayed(self): return self.displayed

class Picker:
    def __init__(self):
        self.expanded="true"
        self.clicks=0
        self.intercept=True
    def get_attribute(self,name):
        if name=="aria-expanded":return self.expanded
        return None
    def click(self):
        self.clicks+=1
        if self.intercept:
            self.intercept=False
            raise ElementClickInterceptedException("One owned compact picker intercepts click")
        self.expanded="false"

class Driver:
    current_window_handle="owned"
    current_url="https://gemini.google.com/app"
    def __init__(self,overlays=1,stops=0):
        self.overlays=[Item() for _ in range(overlays)]
        self.stops=[Item() for _ in range(stops)]
        self.keys=[]
        self.calls=[]
    def find_elements(self,how,selector):
        self.calls.append(selector)
        if selector=="div.compact-picker":return self.overlays
        if selector=='button[aria-label*="Stop"]':return self.stops
        raise AssertionError("Unknown selector "+selector)
    def execute_cdp_cmd(self,method,payload):
        self.keys.append((method,payload["type"],payload["key"]))
        if payload["type"]=="keyUp":
            for el in self.overlays:el.displayed=False

def _mock_reopen(monkeypatch,driver,picker):
    opened=[]
    monkeypatch.setattr(gemini_model,"_owned_picker",lambda *_:picker)
    monkeypatch.setattr(gemini_model,"_visible_model_options",lambda *_: ["Neon"] if opened else [])
    monkeypatch.setattr(gemini_model.time,"sleep",lambda *_:None)
    def open_picker(_driver,handle,_picker,*,allow_model_switch):
        assert _driver is driver and handle=="owned" and _picker is picker
        assert allow_model_switch and picker.expanded=="false"
        opened.append("reopened")
        picker.expanded="true"
    return opened,open_picker

def test_one_intercepted_compact_overlay_recovers_pre_send(monkeypatch):
    driver,picker=Driver(),Picker()
    opened,fn=_mock_reopen(monkeypatch,driver,picker)
    with patch("selenium_pipeline.gemini_thinking._open_owned_mode_picker_with_verified_fallback",side_effect=fn):
        assert gemini_model._reopen_owned_model_menu_if_empty(driver,"owned")
    assert picker.clicks==2
    assert opened==["reopened"]
    assert driver.keys==[
        ("Input.dispatchKeyEvent","keyDown","Escape"),
        ("Input.dispatchKeyEvent","keyUp","Escape")]
    assert all(not x.displayed for x in driver.overlays)

@pytest.mark.parametrize("overlay_count,stops",[(0,0),(2,0),(1,1)])
def test_ambiguous_or_active_overlay_fails_without_keypress(monkeypatch,overlay_count,stops):
    driver,picker=Driver(overlay_count,stops),Picker()
    _,fn=_mock_reopen(monkeypatch,driver,picker)
    with patch("selenium_pipeline.gemini_thinking._open_owned_mode_picker_with_verified_fallback",side_effect=fn):
        with pytest.raises(gemini_model.GeminiModelError,match="UNSAFE_TO_DISMISS_NO_SEND"):
            gemini_model._reopen_owned_model_menu_if_empty(driver,"owned")
    assert driver.keys==[] and picker.clicks==1

def test_wrong_gemini_origin_never_sends_escape(monkeypatch):
    driver,picker=Driver(),Picker()
    driver.current_url="https://example.com"
    _mock_reopen(monkeypatch,driver,picker)
    with pytest.raises(gemini_model.GeminiModelError,match="FOREIGN_TAB_NO_SEND"):
        gemini_model._reopen_owned_model_menu_if_empty(driver,"owned")
    assert driver.keys==[]

def test_unverified_escape_fails_closed(monkeypatch):
    driver,picker=Driver(),Picker()
    _,fn=_mock_reopen(monkeypatch,driver,picker)
    def cdp(method,payload):
        driver.keys.append(payload["type"])
        # Simulates Escape being ignored.
    driver.execute_cdp_cmd=cdp
    with patch("selenium_pipeline.gemini_thinking._open_owned_mode_picker_with_verified_fallback",side_effect=fn):
        with pytest.raises(gemini_model.GeminiModelError,match="ESCAPE_UNVERIFIED_NO_SEND"):
            gemini_model._reopen_owned_model_menu_if_empty(driver,"owned")
    assert picker.clicks==1

def test_existing_menu_options_do_not_toggle_or_escape(monkeypatch):
    driver,picker=Driver(),Picker()
    monkeypatch.setattr(gemini_model,"_owned_picker",lambda *_:picker)
    monkeypatch.setattr(gemini_model,"_visible_model_options",lambda *_:["Neon"])
    assert not gemini_model._reopen_owned_model_menu_if_empty(driver,"owned")
    assert picker.clicks==0 and driver.keys==[]
