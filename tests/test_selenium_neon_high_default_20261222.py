"""Regression tests for Selenium slides/narration default Neon High policy."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from selenium_pipeline import gemini_dynamic_task_router as router
from selenium_pipeline import gemini_model, gemini_thinking, runner


@pytest.mark.parametrize("stage", ("slides", "narration"))
def test_slides_and_narration_task_profiles_default_to_neon_high(stage):
    policy = router.task_policy(stage)
    assert policy["preferred"][0] == "neon"
    assert policy["preferred_thinking"] == "high"
    assert policy["minimum_thinking"] == "high"
    assert policy["thinking_required"] is True


@pytest.mark.parametrize("stage", ("slides", "narration"))
def test_configured_thinking_level_is_high_and_rejects_downgrade(stage, monkeypatch):
    monkeypatch.setenv("MICROGEN_ACTIVE_GENERATION_STAGE", stage)
    monkeypatch.delenv("MICROGEN_GEMINI_THINKING_LEVEL", raising=False)
    assert gemini_thinking.configured_thinking_level() == "high"

    monkeypatch.setenv("MICROGEN_GEMINI_THINKING_LEVEL", "medium")
    with pytest.raises(
        gemini_thinking.GeminiThinkingError,
        match="PRE_SEND_TASK_THINKING_BELOW_REGISTERED_MINIMUM_NO_SEND",
    ):
        gemini_thinking.configured_thinking_level()


@pytest.mark.parametrize("stage", ("slides", "narration"))
def test_select_task_thinking_requires_high_for_slides_and_narration(stage):
    assert router.select_task_thinking(stage, ["low", "medium", "high"]) == "high"
    with pytest.raises(
        router.DynamicGeminiRouteError,
        match="NO_VERIFIABLE_NON_DOWNGRADING_THINKING_LEVEL_NO_SEND",
    ):
        router.select_task_thinking(stage, ["low", "medium"])


def test_read_task_default_invalidates_stale_medium_cache(tmp_path):
    cache = tmp_path / "gemini_task_defaults_v1.json"
    cache.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "task_defaults": {
                    "slides@primary": {
                        "schema_version": 1,
                        "status": "EXACT_UI_MODEL_AND_TASK_THINKING_VERIFIED",
                        "family": "neon",
                        "visible_model_label": "4 Neon",
                        "thinking_level": "medium",
                        "catalog_sha256": "a" * 64,
                        "provider_send": False,
                        "source_approval": False,
                    },
                    "narration@primary": {
                        "schema_version": 1,
                        "status": "EXACT_UI_MODEL_AND_TASK_THINKING_VERIFIED",
                        "family": "hydrogen",
                        "visible_model_label": "4 Hydrogen",
                        "thinking_level": "medium",
                        "catalog_sha256": "a" * 64,
                        "provider_send": False,
                        "source_approval": False,
                    },
                    "figures@primary": {
                        "schema_version": 1,
                        "status": "EXACT_UI_MODEL_AND_TASK_THINKING_VERIFIED",
                        "family": "hydrogen",
                        "visible_model_label": "4 Hydrogen",
                        "thinking_level": "low",
                        "catalog_sha256": "a" * 64,
                        "provider_send": False,
                        "source_approval": False,
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    assert router.read_task_default("slides", path=cache) is None
    assert router.read_task_default("narration", path=cache) is None
    assert router.read_task_default("figures", path=cache)["family"] == "hydrogen"

    saved = router.save_verified_task_default(
        stage="narration",
        family="neon",
        visible_label="4 Neon",
        thinking_level="high",
        path=cache,
        ui_model_verified=True,
        thinking_verified=True,
        catalog_sha="b" * 64,
        reason="VERIFIED_NEON_HIGH",
    )
    assert saved["family"] == "neon"
    assert saved["thinking_level"] == "high"
    reloaded = router.read_task_default("narration", path=cache)
    assert reloaded["family"] == "neon"
    assert reloaded["thinking_level"] == "high"


def test_runner_selenium_stage_browser_ui_mode_defaults_to_neon():
    assert runner.selenium_stage_browser_ui_mode("slides", requested_mode="flash", communication_mode="selenium") == "neon"
    assert runner.selenium_stage_browser_ui_mode("narration", requested_mode="flash", communication_mode="selenium") == "neon"
    assert runner.selenium_stage_browser_ui_mode("figures", requested_mode="flash", communication_mode="selenium") == "flash"
    # Explicit overrides and non-Selenium modes remain untouched.
    assert runner.selenium_stage_browser_ui_mode("slides", requested_mode="pro", communication_mode="selenium") == "pro"
    assert runner.selenium_stage_browser_ui_mode("narration", requested_mode="carbon", communication_mode="selenium") == "carbon"
    assert runner.selenium_stage_browser_ui_mode("slides", requested_mode="flash", communication_mode="api") == "flash"
    assert runner.selenium_stage_browser_ui_mode("narration", requested_mode="flash", communication_mode="api") == "flash"


def test_runner_accepts_neon_ui_mode_in_env():
    env = dict(os.environ)
    env["MICROGEN_GEMINI_UI_MODE"] = "neon"
    proc = subprocess.run(
        [sys.executable, "-c", "from selenium_pipeline import runner; assert runner.DEFAULT_BROWSER_UI_MODE == 'neon'"],
        env=env,
        capture_output=True,
        text=True,
        timeout=25,
    )
    assert proc.returncode == 0, proc.stderr


def test_select_owned_gemini_with_recovery_falls_back_cleanly_when_neon_absent():
    class FakeDriver:
        current_window_handle = "owned"
        current_url = "https://gemini.google.com/app"

    opts = [("flash", SimpleNamespace(label="Gemini 3.8 Flash", disabled=False))]
    decision = router.Decision(
        "narration",
        "flash",
        "Gemini 3.8 Flash",
        "neon",
        "PREFERRED_MODEL_MISSING_OFFICIAL_AND_LIVE_UI_FALLBACK",
        "high",
        ("flash",),
        "FRESH_VERIFIED_CACHE",
        "c" * 64,
    )

    def fake_select(_driver, _handle, *, mode, timeout):
        if mode == "neon":
            raise gemini_model.GeminiModelError(
                "PRE_SEND_REQUESTED_GEMINI_MODEL_NOT_AVAILABLE_NO_SEND; current=Flash"
            )
        assert mode == "flash"
        return "Open mode picker, currently Flash High"

    with patch("selenium_pipeline.gemini_model.select_owned_gemini_mode", side_effect=fake_select), \
         patch("selenium_pipeline.gemini_model.visible_offered_gemini_families", return_value=["flash"]), \
         patch("selenium_pipeline.gemini_model._visible_model_options", return_value=opts), \
         patch("selenium_pipeline.gemini_dynamic_task_router.find_dynamic_replacement", return_value=decision), \
         patch("selenium_pipeline.gemini_model.update_dynamic_selected_family") as update:
        label = gemini_model.select_owned_gemini_with_recovery(
            FakeDriver(), "owned", mode="neon", stage="narration"
        )
        assert "Flash High" in label
        update.assert_called_once()
