"""YOGA6 proof using the real frontier writer and original job schemas."""

from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from types import SimpleNamespace

import pytest

from selenium_pipeline import acceptance_completion_scheduler_v1 as scheduler
from selenium_pipeline import development_academic_handoff_v6 as handoff
from selenium_pipeline import development_acceptance_frontier_v1 as frontier_writer
from selenium_pipeline import development_source_pinned_next_job_v1 as approved
from test_development_acceptance_frontier_v1 import receipt, write, write_receipt

ROOT = Path(__file__).resolve().parents[1]
PNG = "g3_png_asset_coverage_v1"
NARRATION = "g3_narration_page_index_v1"


def git(directory, *args):
    return subprocess.run(["git", "-C", str(directory), *args], check=True,
                          capture_output=True, text=True, timeout=20).stdout.strip()


@pytest.fixture(scope="module")
def checkout():
    if os.name != "nt" or socket.gethostname().upper() != "YOGA6":
        pytest.skip("isolated Windows YOGA6 integration")
    if git(ROOT, "branch", "--show-current") != handoff.BRANCH:
        pytest.skip("isolated V6 feature checkout required")
    return handoff.Checkout(ROOT, git(ROOT, "rev-parse", "HEAD"), handoff.windows_sid())


def scheduler_receipt(root, *, forged=False):
    body = receipt()
    actions = body["actions"]
    actions["G3_MEDIA"] = {"source_video_pages_pixel_witnessed": 8}
    body["acceptance_gates"] = scheduler._gate_matrix(actions)
    if forged:
        # Content-addressed and structurally valid, but not the owner's gate status.
        body["acceptance_gates"][3]["status"] = "FORGED_ACOUSTIC_ACCEPTANCE"
    return write_receipt(root, body)


@pytest.fixture
def staged(tmp_path, checkout):
    if tmp_path.resolve().is_relative_to(ROOT):
        pytest.fail("use a fresh --basetemp outside the source checkout")
    parts = [tmp_path / name for name in ("control", "backlog", "acceptance", "originals")]
    for path in parts:
        path.mkdir()
    frontier = handoff.Frontier(*parts)
    receipt_path = scheduler_receipt(frontier.acceptance)
    return SimpleNamespace(frontier=frontier, state=tmp_path / "state", checkout=checkout,
                           receipt=receipt_path)


def add_job(case, job_id=PNG):
    frontier, checkout = case.frontier, case.checkout
    catalog = ROOT / "development_specs" / "approved_source_jobs_v1.json"
    entries = approved._catalog(catalog, reviewed_main=True)["jobs"]
    [row] = [entry for entry in entries if entry["job_id"] == job_id]
    source = frontier.originals / job_id
    source.mkdir()
    branch = "feature/approved_" + job_id
    git(source, "init", "--initial-branch", branch)
    test = "tests/test_v6_" + job_id + ".py"
    independent = source / test
    independent.parent.mkdir()
    independent.write_bytes((catalog.parent / row["spec_path"]).read_bytes())
    assert approved.sha(independent) == row["spec_sha256"]
    target = source / row["target"]
    target.parent.mkdir()
    (target.parent / "__init__.py").touch()
    committed = (ROOT / row["target"]).read_bytes()
    if job_id == PNG:
        assert b" or expected != actual" in committed
        target.write_bytes(committed.replace(b" or expected != actual", b"", 1))
    else:
        target.write_bytes(committed)
    git(source, "add", "--", ".")
    git(source, "-c", "user.name=V6 fixture", "-c", "user.email=v6@example.invalid",
        "-c", "commit.gpgsign=false", "commit", "-m", "Pin fixture base and approved test bytes")
    job = {
        "schema_version": 1, "project": "MicroGen_AI_Web", "job_id": job_id, "authorized": True,
        "repo": str(source), "base_sha": git(source, "rev-parse", "HEAD"), "branch": branch,
        "target": row["target"], "target_original_sha256": approved.sha(target),
        "test": test, "test_sha256": row["spec_sha256"], "context_path": test,
        "context_sha256": row["spec_sha256"], "instruction": row["instruction"],
        "selenium_mode": row["selenium_mode"], "max_wait_seconds": 150, "browser_model_claims": 1,
        "paid_api": False, "student_publication": False,
    }
    manifest = frontier.backlog / "inbox" / f"{job_id}.json"
    write(manifest, job)
    directory = frontier.backlog / "state" / job_id
    directory.mkdir(parents=True)
    reply = directory / "original_model_reply.txt"
    reply.write_bytes(b"V6 isolated test fixture. This text is not an executable model reply.\n")
    ledger = directory / "coding_state.json"
    write(ledger, {"schema_version": 1, "status": "UNSAFE_MODEL_REPLY_QUARANTINED",
                   "job_id": job_id, "job_sha256": approved.sha(manifest), "base_sha": job["base_sha"],
                   "model_claims": 1, "model_sends": 1, "paid_api_requests": 0,
                   "model_reply_sha256": approved.sha(reply), "candidate_merged": False,
                   "student_publication_authorized": False})
    cursor = frontier_writer.assess(acceptance_root=frontier.acceptance, backlog_root=frontier.backlog,
                                    control_root=frontier.control, repo_root=checkout.repo,
                                    current_main_sha=checkout.head)
    work = frontier.control / handoff.WORK_DIRECTORY / f"{job_id}.json"
    assert cursor["next_work"]["job_id"] == job_id and work.is_file()
    return SimpleNamespace(work=work, job=job, ledger=ledger, reply=reply, independent=independent,
                           target=target, green=committed, manifest=manifest)


def admit(case, item):
    return handoff.admit(frontier=case.frontier, work_file=item.work, checkout=case.checkout)


def test_actual_frontier_item_yields_only_registered_v71_actions(staged):
    item = add_job(staged)
    admission = admit(staged, item)
    assert set(json.loads(item.work.read_bytes())) == handoff.WORK_FIELDS
    assert admission["work_sha256"] == approved.sha(item.work)
    assert admission["reservation_sha256"] == approved.sha(item.ledger)
    assert admission["original_possible_sends"] == 1
    assert admission["original_g3_send_budget"] == {"cap": 4, "reserved": 4}
    assert [row["id"] for row in admission["plan"]["tasks"]] == [
        "independent_test_pin", "quarantined_reply_pin"]
    assert all(row["action"] == "verify_file_sha256" for row in admission["plan"]["tasks"])
    assert admission["plan"]["tasks"][1]["depends_on"] == ["independent_test_pin"]


@pytest.mark.parametrize(("fault", "message"), [
    ("head", "frontier HEAD"), ("test", "test bytes changed"),
    ("reply", "reply bytes changed"), ("target", "source target differs"),
    ("manifest", "manifest changed"), ("unknown_send", "possible original Selenium Send"),
    ("handler", "handler is unregistered"), ("forged_gate", "scheduler's independent"),
])
def test_original_source_pins_fail_closed(staged, fault, message, monkeypatch):
    item = add_job(staged)
    work = json.loads(item.work.read_bytes())
    if fault == "head":
        work["protected_main_sha"] = "f" * 40
        write(item.work, work)
    if fault in {"test", "reply", "target", "manifest"}:
        getattr(item, {"test": "independent"}.get(fault, fault)).write_bytes(b"mutated\n")
        if fault == "manifest":
            write(item.manifest, {**item.job, "authorized": False})
    if fault == "unknown_send":
        ledger = json.loads(item.ledger.read_bytes())
        write(item.ledger, {**ledger, "status": "PROVIDER_SEND_UNCERTAIN_NO_REPLAY"})
    if fault == "handler":
        monkeypatch.setattr(handoff, "ACTION", "unsupported_worker")
    if fault == "forged_gate":
        forged = scheduler_receipt(staged.frontier.acceptance, forged=True)
        write(item.work, {**work, "academic_receipt_sha256": approved.sha(forged)})
    with pytest.raises(ValueError, match=message):
        admit(staged, item)


def test_runtime_exact_head_and_owner_are_observed(staged):
    for identity, reason in ((replace(staged.checkout, head="0" * 40), "checkout HEAD"),
                             (replace(staged.checkout, owner_sid="S-1-5-21-1-2-3-4"), "owner SID")):
        with pytest.raises(ValueError, match=reason):
            identity.observe()


def test_independent_reviewed_oracle_red_control_green(staged, tmp_path):
    item = add_job(staged)
    green = tmp_path / "green_candidate"
    green_test, green_target = green / item.job["test"], green / item.job["target"]
    for path, data in ((green_test, item.independent.read_bytes()), (green_target, item.green)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (green_target.parent / "__init__.py").touch()
    assert approved.sha(green_test) == approved.sha(item.independent)
    base = Path(item.job["repo"])
    evidence = []
    for name, cwd, args, expected in (
        ("red", base, ["-k", "wrong_caption_on_second_slide"], 1),
        ("control", base, ["-k", "exact_source_figure_list"], 0),
        ("green", green, [], 0),
    ):
        env = os.environ.copy()
        env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
        env.pop("PYTHONPATH", None)
        proc = subprocess.Popen(
            [sys.executable, "-m", "pytest", "-q", "--basetemp", str(tmp_path / f"pytest-{name}"),
             item.job["test"], *args], cwd=cwd, env=env, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True,
        )
        output, _ = proc.communicate(timeout=30)
        assert proc.returncode == expected, output
        if name == "red":
            assert "assert [] == [2]" in output and "1 failed" in output
        evidence.append({"phase": name, "pid": proc.pid, "exit": proc.returncode, "output": output,
                         "test_sha256": item.job["test_sha256"],
                         "target_sha256": approved.sha(cwd / item.job["target"])})
    write(tmp_path / "fixture_red_green_receipts.json", {"results": evidence})
