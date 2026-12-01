"""Independent Yoga6 scout source identity, red/green and provider safety tests."""
from copy import deepcopy
import ast
import os
from pathlib import Path
import socket
import subprocess
import pytest

from selenium_pipeline import development_yoga6_dev_scout_v1 as scout
from selenium_pipeline.development_yoga6_dev_worker_v1 import digest, git, local_file
from selenium_pipeline.recovery_registry import load_registry, lookup_mechanism

ROOT = Path(__file__).resolve().parents[1]
HOST = pytest.mark.skipif(os.name != "nt" or socket.gethostname().casefold() != "yoga6"
    or ROOT.name != "queue-replenishment-dev-v4", reason="Exact Yoga6 checkout required")
TARGETS = {"selenium_pipeline/original_figure_raster_preflight.py",
           "selenium_pipeline/quote_spatial_continuity.py"}

FIXTURE_HEAD = "92f0da39bee0712d99f75d961d62786d5cbff52d"

def fixture_rules():
    head = FIXTURE_HEAD
    return head, scout.find_rules(ROOT, head)

def test_registry_trusted_handler_and_recovery_label():
    matches = [e for e in load_registry()["entries"]
               if e["id"] == "YOGA6_DEV_EXACT_HEAD_SCOUT_20261130"]
    assert len(matches) == 1
    assert matches[0]["handler"] == "NORMAL_YOGA6_BOUNDED_SOURCE_CODE_DISPATCH"
    assert lookup_mechanism("yoga6_dev_code_supervisor",
                            "YOGA6_DEV_CATALOG_EXHAUSTED_AT_CURRENT_HEAD") == (
        "SCOUT_CURRENT_SOURCE_PROVE_RED_AND_ADVANCE_ONE_LEASED_QUEUE")

@HOST
def test_exact_head_scout_discovers_two_distinct_real_defects():
    head, rules = fixture_rules()
    assert len(rules) == 2
    assert {r["task"]["target"] for r in rules} == TARGETS
    assert len({r["task"]["id"] for r in rules}) == 2
    for rule in rules:
        source, blob = scout.source(ROOT, head, rule["task"]["target"])
        assert rule["source"]["blob"] == blob
        assert rule["source"]["sha256"] == digest(source)
        fixed = scout.replacement(source, rule["site"])
        assert rule["source"]["fixed_sha256"] == digest(fixed)
        ast.parse(fixed)
        assert fixed != source
        assert rule["provider"] == {
            "codex_launches": 0, "gemini_browser_sends": 0,
            "paid_gemini_api_calls": 0}

@HOST
@pytest.mark.parametrize("target", sorted(TARGETS))
def test_independent_red_and_green_from_pinned_source(tmp_path, target):
    head, rules = fixture_rules()
    [rule] = [r for r in rules if r["task"]["target"] == target]
    red = tmp_path / "red"
    red.mkdir()
    summary, reproduced = scout.red_probe(ROOT, head, rule, red)
    assert reproduced, summary
    assert summary["exit_code"] == 1 and summary["passed"] == 1
    attempt = tmp_path / "repair"
    attempt.mkdir()
    task = scout.task_for(rule, {"head": head, "proposal": "f" * 64,
                                 "model_pin": None})
    receipt = {}
    assert scout.evaluate(ROOT, task, rule, attempt, receipt) is None
    assert receipt["baseline_test"]["exit_code"] != 0
    assert receipt["tests"]["exit_code"] == 0
    assert receipt["tests"]["passed"] == 2
    assert receipt["before_sha256"] != receipt["after_sha256"]
    assert receipt["review_diff_sha256"] == digest(local_file(attempt / "review.diff"))
    assert not list(attempt.rglob("model_launch.json"))

@HOST
def test_changed_source_pin_is_rejected(tmp_path):
    head, rules = fixture_rules()
    bad = deepcopy(rules[0])
    bad["source"]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="does not match"):
        scout.materialize(ROOT, head, bad, tmp_path)

@HOST
def test_repair_is_not_rediscovered_at_same_site():
    head, rules = fixture_rules()
    for rule in rules:
        original, blob = scout.source(ROOT, head, rule["task"]["target"])
        fixed = scout.replacement(original, rule["site"])
        assert list(scout.make_rules(rule["task"]["target"], fixed, blob)) == []

@HOST
def test_invalid_path_and_unknown_commit_fail_closed():
    head, rules = fixture_rules()
    with pytest.raises(ValueError, match="Invalid scout source pin"):
        scout.source(ROOT, head, "../bad.py")
    with pytest.raises(subprocess.CalledProcessError):
        scout.source(ROOT, "0" * 40, rules[0]["task"]["target"])
