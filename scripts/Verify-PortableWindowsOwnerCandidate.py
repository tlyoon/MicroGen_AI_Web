"""Run source-bound Windows fixture QA and retain immutable raw evidence.

No owner enrollment, Scheduler access, source commits, provider calls or GitHub
mutations. Independent reviewers run the same command under their own custody;
an author receipt never certifies independent acceptance or a protected release.
"""
import argparse
from datetime import datetime, timezone
import difflib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from selenium_pipeline import development_hp_independent_qa_v1 as hp_qa

TESTS = [
    "tests/test_development_portable_owner_enrollment_v1.py",
    "tests/test_development_zenbook_owner_identity_bridge.py",
    "tests/test_development_zenbook_owner_executor_v1.py",
    "tests/test_development_zenbook_native_supervisor_v1.py",
    "tests/test_development_zenbook_postworker_v1.py",
    "tests/test_development_windows_native_owner_recovery.py",
    "tests/test_development_five_gates_v1.py",
    "tests/test_registry_pin_dependency_graph.py",
    "tests/test_recovery_registry_capacity_v2.py",
    "tests/test_recovery_integrity_baseline_20261201.py",
]


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encoded(value):
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode("utf8")


def git(repo, *args):
    result = subprocess.run(["git", "--no-replace-objects", "-C", str(repo), *args],
                            capture_output=True, check=True, timeout=30)
    return result.stdout


def files(repo):
    names = git(repo, "ls-files", "--cached", "--others", "--exclude-standard", "-z").split(b"\0")
    result = {}
    for raw in names:
        if not raw:
            continue
        name = raw.decode("utf8")
        path = repo / name
        if not path.is_file() or path.is_symlink():
            raise ValueError("Source file missing or redirected: " + name)
        result[name] = sha(path.read_bytes())
    return result


def immutable(root, raw, suffix):
    path = root / (sha(raw) + suffix)
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError("Immutable artifact collision")
    else:
        with path.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
    return {"file": str(path), "sha256": sha(raw), "size": len(raw)}


def candidate_patch(repo):
    raw = git(repo, "diff", "--no-ext-diff", "--no-textconv", "--binary", "HEAD")
    for name in git(repo, "ls-files", "--others", "--exclude-standard", "-z").split(b"\0"):
        if not name:
            continue
        path = name.decode("utf8")
        text = (repo / path).read_bytes().decode("utf8")
        if not text.endswith("\n"):
            raise ValueError("New source needs final newline: " + path)
        diff = difflib.unified_diff([], text.splitlines(keepends=True), fromfile="/dev/null", tofile="b/" + path)
        raw += ("diff --git a/" + path + " b/" + path + "\nnew file mode 100644\n" + "".join(diff)).encode("utf8")
    return raw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--fixture-root", type=Path, required=True)
    parser.add_argument("--dependency-target", type=Path, help="Existing reviewed dependencies; byte/import checks still apply")
    args = parser.parse_args()
    if os.name != "nt" or sys.version_info[:2] != (3, 12):
        raise SystemExit("Windows Python 3.12 is required")
    repo, root = args.repo.resolve(strict=True), args.output_root.resolve(strict=True)
    if root == repo or repo in root.parents or root.is_symlink():
        raise SystemExit("Evidence must be outside the source checkout")
    # Keep Git fixtures outside any Git checkout, using a short path to avoid
    # MAX_PATH failures in pack files. Never change global Git/OS policy.
    scratch = args.fixture_root.resolve(strict=True)
    if scratch == repo or repo in scratch.parents or scratch.is_symlink():
        raise SystemExit("Fixture root must be outside the source checkout")
    discovery = subprocess.run(["git", "-C", str(scratch), "rev-parse", "--show-toplevel"],
                               capture_output=True, timeout=15)
    if discovery.returncode == 0:
        raise SystemExit("Fixture root must be outside every Git checkout")
    run = scratch / ("pq-" + uuid.uuid4().hex[:12])
    run.mkdir()
    temp = run / "temp"
    temp.mkdir()
    env = dict(os.environ, TMP=str(temp), TEMP=str(temp), PYTHONDONTWRITEBYTECODE="1")
    before = files(repo)
    source = immutable(root, encoded(before), ".source-manifest.json")
    patch = immutable(root, candidate_patch(repo), ".candidate.patch")
    commands = [
        [sys.executable, "-B", "-m", "selenium_pipeline.development_universal_integration_contract_v1", "--check", "--repo", str(repo)],
        [sys.executable, "-B", "scripts/Refresh-MicroGenRegistryIntegrityPins.py", "--repo", str(repo), "--check"],
        [sys.executable, "-B", "-m", "unittest", "-v", "tests.test_universal_development_contract_v1"],
        [sys.executable, "-B", "-m", "pytest", "-q", "-s", "-r", "s", "--tb=short", "-p", "no:cacheprovider",
         "--basetemp", str(run / "pytest"), *TESTS],
        [sys.executable, "-B", "-m", "selenium_pipeline.development_windows_owner_evidence_v1"],
    ]
    checks = []
    for command in commands:
        if command[2:4] == ["-m", "pytest"]:
            # The normal HP QA boundary uses the executable recovery handler.
            # Keep this author entrypoint honest; independent reviewers use the
            # same handler with their own pinned request and ordinary token.
            binding, _ = hp_qa.source_binding(repo)
            result = hp_qa.run_qa(repo=repo, state_root=root, scratch_parent=scratch,
                task="hp-portable-owner-qa-" + uuid.uuid4().hex[:12], tests=TESTS,
                expected_source_sha256=hp_qa.sha(hp_qa.encode(binding)), independent=False, target=args.dependency_target)
            checks.append({"requested_command": command, "exit_code": 0 if result["status"] == "PASSED" else 2,
                           "handler": "development_hp_independent_qa_v1.run_qa", "result": result})
            print(json.dumps({"handler": "hp_independent_qa", "status": result["status"]}), flush=True)
            continue
        try:
            result = subprocess.run(command, cwd=repo, env=env, capture_output=True, timeout=600)
            code, stdout, stderr = result.returncode, result.stdout, result.stderr
        except subprocess.TimeoutExpired as exc:
            code, stdout, stderr = None, exc.stdout or b"", exc.stderr or b""
        check = {"command": command, "exit_code": code,
                 "stdout": immutable(root, stdout, ".stdout"), "stderr": immutable(root, stderr, ".stderr")}
        checks.append(check)
        print(json.dumps({"command": command[2:5], "exit_code": code, "stdout": check["stdout"]["file"]}), flush=True)
    unchanged = files(repo) == before
    receipt = {"schema_version": 1, "task": "hp-portable-owner-enrollment-20261212a", "pc": "HP",
               "generated_utc": datetime.now(timezone.utc).isoformat(),
               "base": git(repo, "rev-parse", "HEAD").decode("ascii").strip(),
               "base_tree": git(repo, "rev-parse", "HEAD^{tree}").decode("ascii").strip(),
               "source": source, "candidate_patch": patch, "source_unchanged_during_qa": unchanged,
               "checks": checks, "author_tests_only": True, "independent_acceptance": False,
               "protected_merge": False, "owner_refreshed": False, "enrollment_performed": False,
               "successor_started": False, "activation_authorized": False,
               "holds": ["Independent ordinary-owner DPAPI/profile/ACL and console-approval fixtures required.",
                         "Independent source review, exact-head Windows CI and protected controller integration pending.",
                         "Portable Scheduler activation adapter and separate exact owner approvals pending.",
                         "Old Zenbook M3 source unavailable; its task and claim must remain unchanged."]}
    passed = unchanged and all(check["exit_code"] == 0 for check in checks)
    receipt["status"] = "AUTHOR_QA_RETURNED_ZERO_WITH_NATIVE_AUTHORITY_HOLDS" if passed else "HELD_AUTHOR_QA_FAILURE"
    saved = immutable(root, encoded(receipt), ".qa-receipt.json")
    print(json.dumps({"receipt": saved, "status": receipt["status"]}), flush=True)
    return 0 if passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
