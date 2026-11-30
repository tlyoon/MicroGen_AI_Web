"""Attest proof and carry forward the frozen v1 journal into a new v2 state."""

import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile

from . import development_yoga6_dev_supervisor_v1 as v1
from . import development_yoga6_dev_supervisor_v2 as v2
from .development_yoga6_dev_worker_v1 import digest, git, local_file, require


def proof_record(root, path, sha, target, *, require_scout=False):
    proof = v2.Supervisor(root, v2.load_manifest(root, path, sha), historical=require_scout)
    require(proof.proof and (require_scout or proof.spec["head"] == target.spec["head"])
            and proof.spec["runtime"] == target.spec["runtime"],
            "No provider-free proof for the reviewed runtime bytes")
    if require_scout:
        head = proof.spec["head"]
        require(head == proof.spec["source_head"], "Native upgrade needs discovery on the actual source head")
        git(root, "merge-base", "--is-ancestor", head, target.spec["head"])
        for name in proof.spec["runtime"]:
            committed = git(root, "show", f"{head}:{name}")
            require(committed.replace(b"\r\n", b"\n") == local_file(root / name).replace(b"\r\n", b"\n"),
                    "Scout proof runtime came from an uncommitted checkout")
    with v1._exclusive(proof.state):
        ledger = proof.load()
        path = proof.state / "invocations.json"
        invocations = v1.read(path)
        first, second = invocations["previous"], invocations["current"]
        jobs = first["result"]["dispatches"]
        require(all(run["manifest_sha256"] == sha and run["owner_sid"] == target.spec["owner_sid"]
                    and not run["result"]["student_publication_authorized"]
                    and run["result"]["academic_acceptance"] == "UNKNOWN"
                    for run in (first, second))
                and len(jobs) == 2 and len({row["claim"] for row in jobs}) == 2
                and (not require_scout or all(row["task"] in proof.generated for row in jobs))
                and all(row["status"] == "verified" and row["worker_exit"] == 0
                        and row["started"]["pid"] > 0 for row in jobs)
                and not second["result"]["dispatches"]
                and all(ledger["tasks"][row["task"]]["status"] == "verified"
                        and len(ledger["tasks"][row["task"]]["attempts"]) == 1
                        and ledger["tasks"][row["task"]]["attempts"][0]["token"] == row["claim"]
                        for row in jobs), "Native two-job/two-cycle proof is incomplete")
        return {"proof_manifest_sha256": sha,
                "invocations_sha256": digest(local_file(path)),
                "jobs": [row["task"] for row in jobs]}


def carry_forward(old, target, stage):
    """Copy attested claims to an unpublished journal, holding the old OS lease."""
    with v1._exclusive(old.state):
        require(old.checkpoint.is_file(), "Original live checkpoint is missing")
        ledger = old.load()
        require(old.tasks == target.legacy
                and len(old.tasks) == 4
                and all(row["status"] == "verified" and 1 <= len(row["attempts"]) <= v1.MAX_ATTEMPTS
                        for row in ledger["tasks"].values()),
                "Only the four verified legacy repairs may cross this migration")
        evidence = {"legacy_checkpoint_sha256": digest(local_file(old.checkpoint)),
                    "legacy_identity": ledger["identity"], "source_head": old.spec["head"],
                    "legacy_receipts": {}, "codex_retry_after": ledger["codex_retry_after"],
                    "legacy_invocations": {}}
        shutil.copyfile(old.checkpoint, stage / "v1-checkpoint.json")
        for fname in ("last-completed.json", "previous-completed.json", "last-invocation.json"):
            source = old.state / fname
            data = v1.read(source)
            require(data["manifest_sha256"] == old.approved_sha,
                    "Original invocation belongs to another manifest")
            shutil.copyfile(source, stage / ("v1-" + fname))
            evidence["legacy_invocations"][fname] = digest(local_file(source))
        for name, row in ledger["tasks"].items():
            for claim in row["attempts"]:
                require(claim["manifest_sha256"] == old.approved_sha
                        and claim["head"] == old.spec["head"]
                        and claim.get("receipt_sha256"), "Unresolved legacy claim or manifest")
                report = old.receipt(name, claim)
                source = old.attempt_dir(claim)
                destination = stage / "a" / claim["token"]
                destination.mkdir(parents=True)
                files = {"receipt.json", "started.json", "model_launch.json", "candidate.diff",
                         "baseline.stdout", "baseline.stderr", "tests.stdout", "tests.stderr",
                         "codex.stdout", "codex.stderr",
                         "source/" + old.tasks[name]["target"], "source/tests/test_yoga6_dev_contract.py"}
                for file in sorted(files):
                    item = source / file
                    if item.exists():
                        require(item.resolve() == item and item.is_file()
                                and item.stat().st_size <= 2_000_000, "Unsafe original journal artifact")
                        output = destination / file
                        output.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(item, output)
                evidence["legacy_receipts"][name] = claim["receipt_sha256"]
            require(report["status"] == "verified", "Original verified task receipt is missing")
        # Keep every attempt and its original launch time and preserve all
        # other original files in the frozen live journal.
        ledger.update(identity=target.identity, discovery_version=2, observations={}, admissions={})
        v1.save(stage / "identity.json", target.identity)
        v1.save(stage / "checkpoint.json", ledger)
        return evidence


def migrate(root, new_path, new_sha, proof_path, proof_sha, old_path, old_sha, *, apply, require_scout=False):
    target = v2.Supervisor(root, v2.load_manifest(root, new_path, new_sha))
    require(not target.proof and not target.state.exists(), "V2 journal already exists or is proof-only")
    proof = proof_record(root, proof_path, proof_sha, target, require_scout=require_scout or apply)
    previous = root.parent / "supervisor-dev"
    legacy_state = v1.state_root(previous)
    require(old_path.parent == legacy_state / "manifests"
            and digest(local_file(old_path)) == old_sha, "Original native manifest SHA changed")
    old_spec = v1.read(old_path)
    old = v1.Supervisor(previous, old_spec, legacy_state / "live")
    old.approved_sha = old_sha
    require(old_spec["owner_sid"] == target.spec["owner_sid"], "Native task owner SID changed")
    result = {"old_manifest_sha256": old_sha, "new_manifest_sha256": new_sha,
              "owner_sid": target.spec["owner_sid"], "source_head": target.spec["head"],
              "proof": proof, "applied": apply}
    if apply:
        # The native switch holds task ownership disabled and idle throughout.
        # A failed copy leaves no new active journal and preserves the old one.
        with tempfile.TemporaryDirectory(prefix="migration-", dir=target.state.parent) as room:
            stage = Path(room) / "journal"
            stage.mkdir()
            result.update(carry_forward(old, target, stage))
            v1.save(stage / "migration.json", result)
            stage.rename(target.state)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("new", "proof", "old"):
        parser.add_argument(field, type=Path)
        parser.add_argument(field + "_sha")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--require-scout", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    try:
        record = migrate(root, args.new, args.new_sha, args.proof, args.proof_sha,
                         args.old, args.old_sha, apply=args.apply, require_scout=args.require_scout)
        print(json.dumps(record, indent=2))
        return 0
    except v2.ERRORS as exc:
        print(json.dumps({"status": "NATIVE_V2_UPGRADE_HELD", "error": type(exc).__name__,
                          "detail": str(exc)[:300]}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
