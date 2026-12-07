"""Architectural regression: a finite, exhausted QA catalog cannot strand G2/G3 frontier.

The two new candidates are independently specified by existing reviewed
requirements and negative fault witnesses. This is engineering QA only:
no academic acceptance, model Send, GitHub write, paid provider or publication.
"""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess

import pytest

from selenium_pipeline import development_yoga6_automatic_admission_v1 as adm
from selenium_pipeline import development_yoga6_next_task_v1 as lane
from selenium_pipeline.development_five_gates_v1 import ContinuityHold
from selenium_pipeline.development_yoga6_technical_frontier_v1 import (
    PROBES, compile_case, TEST, MARKER,
)
from tests.test_development_yoga6_automatic_admission_v1 import exhausted, exhausted_set_coverage
from tests.test_development_yoga6_next_task_v1 import forbidden

ROOT = Path(__file__).resolve().parents[1]
HISTORICAL_BASE = "75ecb49f5dda85e6b53996c27ad223c0909fe17d"


def historical_blob(path):
    return subprocess.check_output(
        ["git", "-C", str(ROOT), "cat-file", "blob", HISTORICAL_BASE + ":" + path]
    )


def local_pin(path):
    if path == adm.POLICY:
        return (ROOT / path).read_bytes()
    if path == adm.MANIFEST:
        return historical_blob(path)
    return historical_blob(path)


def frontier():
    result = adm.candidates(local_pin, adm.OWNER)
    return [row for row in result.values()
            if row.task["source"].split("/")[-1][:-3] in {
                "g2_two_pass_source_provenance_v1",
                "g3_highlight_speech_timing_v1",
            }]


def test_replenishment_follows_protected_requirements_not_arbitrary_new_work():
    policy = json.loads(local_pin(adm.POLICY))
    assert policy["schema_version"] == 3
    assert set(policy["frontier"]["profiles"]) == {
        "g2_two_pass_source_provenance_v1", "g3_highlight_speech_timing_v1",
    }
    assert set(PROBES) == {"review_provenance", "highlight_timing"}
    rows = frontier()
    assert len(rows) == 2
    assert {row.task["target"] for row in rows} == {
        "tests/test_g2_two_pass_source_provenance_auto_second_review_evidence_invalid_v1.py",
        "tests/test_g3_highlight_speech_timing_auto_second_segment_negative_start_v1.py",
    }
    assert len({row.task["id"] for row in rows}) == 2
    for row in rows:
        assert row.reviewed_base == HISTORICAL_BASE
        assert row.task["target"] not in {
            "tests/test_g3_caption_latex_inventory_auto_set_unexpected_only_v1.py",
            "tests/test_g2_reviewer_source_coverage_auto_set_unexpected_only_v1.py",
        }
        assert row.permit("a" * 40)["student_publication_authorized"] is False
        assert row.permit("a" * 40)["paid_fallback_authorized"] is False


def test_negative_faults_escape_original_tests_and_trigger_independent_oracle(tmp_path):
    for row in frontier():
        assert row.target_body.count(TEST.encode()) == 1
        assert row.target_body.count(MARKER.encode()) == 1
        assert row.fault.startswith(b"\n\n_original")
        assert adm.has_coverage_gap(row, local_pin, tmp_path) is True


def test_exhausted_old_catalog_stages_next_source_reviewed_frontier(
        exhausted_set_coverage, tmp_path):
    fx = exhausted_set_coverage
    previous = adm.candidates(fx.files.__getitem__, adm.OWNER)
    for row in previous.values():
        task = row.task
        if task["target"] not in fx.files:
            fx.files[task["target"]] = row.target_body
        with closing(sqlite3.connect(fx.db_path)) as db, db:
            db.execute("INSERT OR IGNORE INTO tasks VALUES (?, ?, 'INTEGRATED', ?, ?)",
                       (task["id"], task["target"], fx.day, lane.encode({"old": True})))
    # The prior campaign was completed on a previous day; this isolated test
    # checks replenishment, not an artificial same-day quota exhaustion.
    with closing(sqlite3.connect(fx.db_path)) as db, db:
        db.execute("UPDATE tasks SET local_day=? WHERE phase='INTEGRATED'", ("2026-12-01",))
    fx.files[adm.POLICY] = local_pin(adm.POLICY)
    for row in frontier():
        for path in row.inputs:
            fx.files[path] = local_pin(path)
    fx.discover.audit = lambda candidate, options: {}
    result = fx.cycle(automatic=fx.discover, dry_run=True,
                      claim=forbidden, prepare=forbidden, launch=forbidden)
    assert result["status"] == "DRY_RUN_ELIGIBLE"
    assert result["task_id"] in {row.task["id"] for row in frontier()}
    assert result["automatic_admission"]["qa"]["compiled_test_with_fault"] == (
        "EXPECTED_ASSERTION_FAILED")


@pytest.mark.parametrize("tamper", ["source", "test", "kind", "flags", "base"])
def test_frontier_never_approves_unreviewed_change(tmp_path, tamper):
    mapping = {adm.POLICY: local_pin(adm.POLICY),
               adm.MANIFEST: local_pin(adm.MANIFEST)}
    rows = frontier()
    for row in rows:
        for path in row.inputs:
            mapping[path] = local_pin(path)
    policy = json.loads(mapping[adm.POLICY])
    if tamper in {"source", "test"}:
        row = rows[0]
        path = row.task["source" if tamper == "source" else "test"]
        mapping[path] += b"\n# unreviewed change"
    elif tamper == "kind":
        spec = json.loads(mapping[adm.MANIFEST])
        rule = next(x for x in spec["requirements"]
                    if x["id"] == "g2_two_pass_source_provenance_v1")
        rule["kind"] = "unreviewed_code_execution"
        mapping[adm.MANIFEST] = adm.encoded(spec)
        policy["requirements_sha256"] = adm.digest(mapping[adm.MANIFEST])
    elif tamper == "flags":
        spec = json.loads(mapping[adm.MANIFEST])
        rule = next(x for x in spec["requirements"]
                    if x["id"] == "g3_highlight_speech_timing_v1")
        rule["false_flags"][-1] = "student_publication_enabled"
        mapping[adm.MANIFEST] = adm.encoded(spec)
        policy["requirements_sha256"] = adm.digest(mapping[adm.MANIFEST])
    else:
        policy["frontier"]["reviewed_base"] = "0" * 40
    mapping[adm.POLICY] = adm.encoded(policy)
    with pytest.raises(ContinuityHold, match="YOGA6_AUTOMATIC_"):
        if tamper in {"source", "test"}:
            rows[0].read_inputs(mapping.__getitem__)
        else:
            proposals = adm.candidates(mapping.__getitem__, adm.OWNER)
            if tamper == "base":
                adm.audit_reviewed_tree(ROOT, "3a3b03e0edaf2b2498368c4398ba3c4abc6a9c82",
                                        next(row for row in proposals.values()
                                             if row.task["objective"].endswith(
                                                 "second_review_evidence_invalid_v1")),
                                        proposals.values())


def test_only_reviewed_frontier_types_can_compile():
    rule = dict(id="g3_highlight_speech_timing_v1",
                function="compare_g3_highlight_speech_timing",
                output="technical_highlight_segment_timing_match",
                kind="arbitrary_python",
                false_flags=["student_publication_authorized"])
    with pytest.raises(ValueError, match="FRONTIER_KIND_NOT_REVIEWED"):
        compile_case(rule, "second_segment_negative_start")


def test_real_git_inventory_ignores_review_metadata_but_not_runtime_imports(tmp_path):
    head = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"]).decode().strip()
    def protected(path):
        return subprocess.check_output(
            ["git", "-C", str(ROOT), "cat-file", "blob", head + ":" + path])
    options = list(adm.candidates(protected, adm.OWNER).values())
    selected = [row for row in options
                if row.task["source"] in {
                    "selenium_pipeline/g2_two_pass_source_provenance_v1.py",
                    "selenium_pipeline/g3_highlight_speech_timing_v1.py"}]
    assert len(selected) == 2
    for candidate in selected:
        # The new engineering regression file names the reviewed function in
        # a *data* literal but does not import it for runtime coverage.
        # Direct imported tests remain protected by an earlier regression.
        prior = adm.audit_reviewed_tree(ROOT, head, candidate, options)
        assert prior == {}
        assert adm.has_coverage_gap(candidate, protected, tmp_path, prior=prior)
