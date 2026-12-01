"""V2 native repair admission, continuity holds and isolated dispatch proofs."""

from copy import deepcopy
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace

import pytest

from selenium_pipeline import development_yoga6_dev_discovery_v2 as discovery
from selenium_pipeline import development_yoga6_dev_supervisor_v1 as v1
from selenium_pipeline import development_yoga6_dev_supervisor_v2 as v2
from selenium_pipeline import development_yoga6_dev_upgrade_v2 as upgrade
from selenium_pipeline.development_yoga6_dev_worker_v1 import digest, git, local_file


ROOT = Path(__file__).resolve().parents[1]
YOGA6 = pytest.mark.skipif(os.name != "nt" or socket.gethostname().casefold() != "yoga6"
                           or ROOT.name != "queue-replenishment-dev-v4",
                           reason="Physical Yoga6 V4 checkout required")


@YOGA6
def test_native_two_job_two_cycle_no_provider():
    def invoke(*args):
        child = subprocess.run([sys.executable, "-B", "-E", "-s", "-m", v2.MODULE, *map(str, args)],
                               cwd=ROOT, text=True, capture_output=True, timeout=280)
        assert child.returncode == 0, child.stderr
        return json.loads(child.stdout)

    with tempfile.TemporaryDirectory(prefix="y6v2-t-", dir=ROOT.parent) as temp:
        state = Path(temp).resolve()
        head = git(ROOT, "rev-parse", "HEAD").decode().strip()
        spec = invoke("prepare", state, head, "--proof", "--fixture", v2.BASE)
        manifest, sha = Path(spec["manifest"]), spec["sha256"]
        first = invoke("run", manifest, sha)
        assert first["discovery"]["admitted"] == ["g2_integer_count", "quarantine_integer_count"]
        assert [row["status"] for row in first["dispatches"]] == ["verified", "verified"], first
        second = invoke("run", manifest, sha)
        assert second["dispatches"] == []
        assert second["discovery"]["blocker"]["escalate"] is True
        assert second["stop"] == "NO_SAFE_NEW_CODE_CANDIDATE"
        assert first["academic_acceptance"] == second["academic_acceptance"] == "UNKNOWN"
        assert not second["student_publication_authorized"]
        controller = v2.Supervisor(ROOT, v2.load_manifest(ROOT, manifest, sha))
        wrong_owner = dict(controller.spec, owner_sid="S-1-5-21-9999")
        with pytest.raises(ValueError, match="manifest identity"):
            v2.Supervisor(ROOT, wrong_owner)
        record = upgrade.proof_record(ROOT, manifest, sha, controller)
        assert len(record["jobs"]) == 2
        ledger = v1.read(controller.checkpoint)
        assert ledger["codex_retry_after"] == 0
        assert not list(state.rglob("model_launch.json"))
        for name, item in ledger["tasks"].items():
            claim, = item["attempts"]
            folder = controller.attempt_dir(claim)
            receipt = v1.read(folder / "receipt.json")
            assert receipt["baseline_test"]["exit_code"] == 1
            assert receipt["tests"]["exit_code"] == 0
            assert receipt["before_sha256"] != receipt["after_sha256"]
            assert receipt["review_diff_sha256"] == digest(local_file(folder / "review.diff"))
            # Verify the immutable repaired export, not the mutable v4 development checkout.
            git(folder / "source", "apply", "--reverse", "--check", str(folder / "review.diff"))


@pytest.mark.parametrize(("field", "replacement"), [
    ("provider", {"codex_launches": 1}),
    ("origin", {"kind": "unreviewed_issue", "reference": "body"}),
    ("authorization", "remote_write"),
])
def test_untrusted_sources_and_provider_policy_hold(tmp_path, field, replacement):
    path = tmp_path / discovery.RULES
    path.parent.mkdir(parents=True)
    data = json.loads((ROOT / discovery.RULES).read_bytes())
    data["rules"][0][field] = replacement
    path.write_text(json.dumps(data), "utf8")
    with pytest.raises(ValueError, match="Unsupported discovery"):
        discovery.load_rules(tmp_path)


def test_forward_or_circular_dependencies_hold(tmp_path):
    path = tmp_path / discovery.RULES
    path.parent.mkdir(parents=True)
    data = json.loads((ROOT / discovery.RULES).read_bytes())
    one, two = data["rules"]
    one["task"]["depends_on"] = [two["task"]["id"]]
    two["task"]["depends_on"] = [one["task"]["id"]]
    path.write_text(json.dumps(data), "utf8")
    with pytest.raises(ValueError, match="cyclic"):
        discovery.load_rules(tmp_path)


def stub_controller(tmp_path, monkeypatch):
    controller = object.__new__(v2.Supervisor)
    controller.root = ROOT
    controller.spec = {"head": v2.BASE, "source_head": v2.BASE, "branch": v2.BRANCH,
                       "owner_sid": "S-1-5-21-1001"}
    controller.state = tmp_path
    controller.proof = True
    controller.binary = None
    controller.rules = discovery.load_rules(ROOT)
    controller.legacy = {}
    controller.tasks = {}
    controller.admissions = {}
    controller.identity = {"proof": True}
    controller.checkpoint = tmp_path / "checkpoint.json"
    controller.attempts = tmp_path / "a"
    monkeypatch.setattr(controller, "check_source", lambda: None)
    monkeypatch.setattr(discovery, "verify_logs", lambda *_: None)
    monkeypatch.setattr(controller, "observe", lambda _: {
        "status": "DEFECT_REPRODUCED", "red": {"run": "0" * 32, "result": {"exit_code": 1}}})
    return controller


def settle_without_proof(out, controller, reason):
    token = out.name and Path(out.name).parent.name
    ledger = v1.read(controller.checkpoint)
    name, row = next((name, row) for name, row in ledger["tasks"].items()
                     if row["attempts"] and row["attempts"][-1]["token"] == token)
    claim = row["attempts"][-1]
    attempt = controller.attempt_dir(claim)
    v1.save(attempt / "receipt.json", {
        "task": name, "binding": claim, "status": "quarantined", "reason": reason})
    return 2


@pytest.mark.parametrize("started", [False, True])
def test_restart_after_admission_reuses_only_an_undispatched_claim(tmp_path, monkeypatch, started):
    controller = stub_controller(tmp_path, monkeypatch)

    def crash(_cmd, *, stdout, **_):
        if started:
            attempt = Path(stdout.name).parent
            v1.save(attempt / "started.json", {"pid": 1234, "epoch": 1})
        raise KeyboardInterrupt

    monkeypatch.setattr(v1, "run_windows_job", crash)
    with pytest.raises(KeyboardInterrupt):
        controller.run(Path("manifest.json"), "same-sha")
    original = v1.read(controller.checkpoint)
    first = original["tasks"]["g2_integer_count"]["attempts"][0]["token"]
    assert len(original["admissions"]) == 2
    monkeypatch.setattr(v1, "run_windows_job", lambda _cmd, *, stdout, **_:
                        settle_without_proof(stdout, controller, "CANDIDATE_REGRESSION_FAILED"))
    resumed = controller.run(Path("manifest.json"), "same-sha")
    rows = v1.read(controller.checkpoint)["tasks"]
    assert rows["g2_integer_count"]["attempts"][0]["token"] == first
    assert all(len(row["attempts"]) == 1 for row in rows.values())
    assert resumed["dispatches"][-1]["task"] == "quarantine_integer_count"
    if started:
        assert len(resumed["dispatches"]) == 1
        assert resumed["reconciled"][0]["reason"] == "INTERRUPTED_WORKER_UNCERTAIN_NO_REPLAY"
    else:
        assert len(resumed["dispatches"]) == 2
        assert resumed["dispatches"][0]["resumed"] is True


def test_stale_admission_and_tampered_proposal_hold(tmp_path, monkeypatch):
    controller = stub_controller(tmp_path, monkeypatch)
    ledger = controller.load()
    controller.replenish(ledger)
    proposal = deepcopy(ledger["admissions"]["g2_integer_count"])
    controller.spec["source_head"] = "1" * 40
    assert controller.eligibility("g2_integer_count", ledger, 1)[0] == (
        "STALE_ADMISSION_HEAD_REVIEW_REQUIRED")
    stored = tmp_path / "proposals" / (proposal["proposal"] + ".json")
    body = v1.read(stored)
    body["rule"]["provider"]["codex_launches"] = 1
    v1.save(stored, body)
    with pytest.raises(ValueError, match="Proposal changed"):
        controller.load()


def test_read_denied_probe_holds_only_the_affected_source(tmp_path, monkeypatch):
    controller = stub_controller(tmp_path, monkeypatch)
    monkeypatch.undo()
    monkeypatch.setattr(controller, "check_source", lambda: None)

    def verify(_root, _head, rule):
        if rule["task"]["id"] == "g2_integer_count":
            raise PermissionError("fixture ACL")
        return "REPAIR_ALREADY_PRESENT"

    monkeypatch.setattr(discovery, "check_source", verify)
    state = controller.run(Path("manifest.json"), "same-sha")
    assert state["stop"] == "REVIEW_GATE_HELD"
    assert state["discovery"]["observations"] == {
        "g2_integer_count": "SOURCE_OR_PROBE_HELD_REVIEW_REQUIRED",
        "quarantine_integer_count": "REPAIR_ALREADY_PRESENT"}


@pytest.mark.skipif(os.name != "nt", reason="Windows read-only file semantics")
def test_read_only_checkpoint_preserves_the_original_bytes(tmp_path):
    checkpoint = tmp_path / "checkpoint.json"
    v1.save(checkpoint, {"claim": "original"})
    original = checkpoint.read_bytes()
    checkpoint.chmod(stat.S_IREAD)
    try:
        with pytest.raises(PermissionError):
            v1.save(checkpoint, {"claim": "replacement"})
        assert checkpoint.read_bytes() == original
        assert list(tmp_path.iterdir()) == [checkpoint]
    finally:
        checkpoint.chmod(stat.S_IREAD | stat.S_IWRITE)


def test_preserves_legacy_claims_and_quota_in_unpublished_migration(tmp_path):
    old_dir, staged = tmp_path / "old", tmp_path / "stage"
    old_dir.mkdir()
    staged.mkdir()
    controller = object.__new__(v1.Supervisor)
    controller.state = old_dir
    controller.attempts = old_dir / "a"
    controller.checkpoint = old_dir / "checkpoint.json"
    controller.identity = {"proof": False}
    controller.approved_sha = "e" * 64
    controller.spec = {"head": v2.BASE}
    controller.tasks = {f"fixture_{n}": {"lane": "codex" if n == 0 else "offline_patch",
                                        "target": "target.py"} for n in range(4)}
    v1.save(old_dir / "identity.json", controller.identity)
    ledger = {"identity": controller.identity, "tasks": {}, "codex_retry_after": 510000}
    for index, (name, task) in enumerate(controller.tasks.items()):
        claim = {"token": f"{index:032x}", "spec": digest(v1.packed(task)), "epoch": 200000,
                 "head": v2.BASE, "manifest_sha256": controller.approved_sha}
        folder = controller.attempt_dir(claim)
        (folder / "source").mkdir(parents=True)
        (folder / "source" / "target.py").write_bytes(b"fixture")
        (folder / "candidate.diff").write_bytes(b"diff")
        for stem in ("baseline", "tests"):
            for stream in ("stdout", "stderr"):
                (folder / f"{stem}.{stream}").write_bytes(b"fixture logs")
        summary = {"exit_code": 0, "passed": 2, "stdout_sha256": digest(b"fixture logs"),
                   "stderr_sha256": digest(b"fixture logs")}
        receipt = {"task": name, "binding": dict(claim), "status": "verified",
                   "tests": summary, "baseline_test": summary,
                   "diff_sha256": digest(b"diff"), "after_sha256": digest(b"fixture")}
        v1.save(folder / "receipt.json", receipt)
        claim["receipt_sha256"] = digest(local_file(folder / "receipt.json"))
        if index == 0:
            launch = folder / "model_launch.json"
            v1.save(launch, {"epoch": 200010})
            claim.update(launch_epoch=200010, model_launch_sha256=digest(local_file(launch)))
        ledger["tasks"][name] = {"spec": claim["spec"], "status": "verified", "attempts": [claim]}
    v1.save(controller.checkpoint, ledger)
    for name in ("last-completed.json", "previous-completed.json", "last-invocation.json"):
        v1.save(old_dir / name, {"manifest_sha256": controller.approved_sha})
    target = SimpleNamespace(identity={"version": 2}, legacy=controller.tasks)
    record = upgrade.carry_forward(controller, target, staged)
    assert record["legacy_checkpoint_sha256"] == digest(local_file(controller.checkpoint))
    assert v1.read(controller.checkpoint) == ledger
    new = v1.read(staged / "checkpoint.json")
    assert new["tasks"] == ledger["tasks"]
    assert new["codex_retry_after"] == 510000
    assert len(list(staged.rglob("receipt.json"))) == 4
    assert len(list(staged.rglob("model_launch.json"))) == 1
