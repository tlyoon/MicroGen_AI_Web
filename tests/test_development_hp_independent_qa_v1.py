"""HP native argv, incident reproductions and isolated, provider-free fault injection.

Fixture owner adapters establish behavior only; they are not independent owner
authorization or acceptance. No public download, global install or ACL mutation.
"""
import copy
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid
import zipfile

import pytest

from selenium_pipeline import development_hp_independent_qa_v1 as qa
from selenium_pipeline import development_hp_qa_dependencies_v1 as deps
from selenium_pipeline import development_hp_qa_process_v1 as proc
from selenium_pipeline.development_five_gates_v1 import ContinuityHold
from tests.hp_ci_fixture_support_v1 import hp_machine


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/hp_independent_qa_20261212"


def test_original_incident_bytes_and_definite_classification():
    for file, digest, code, verdict in (
        ("basetemp", "9fbfe588ad0f1c29f4cbc40bdc181b08e5da8123101a732091c55f63219b3db0", 4, "BASETEMP_REJECTED"),
        ("missing_psutil", "e6dd549be2af320f29ddfd532e25677bb1cb2df90f8fe4ff41634f5cf2af3d4c", 2, "MISSING_MODULE"),
        ("recovered", "843bb0bc51ad00eefbb6bbbdb2c151163693c62bd904c20b121e32e794cab329", 0, "HOLD_INCOMPLETE_TEST_EVIDENCE"),
    ):
        raw = (FIXTURES / (file + ".txt")).read_bytes()
        assert proc.sha(raw) == digest
        assert qa.classify(code, raw, b"") == verdict
    assert b"202 passed, 8 subtests passed" in (FIXTURES / "recovered.txt").read_bytes()


@pytest.mark.parametrize("code,text", [
    (1, b"FAILED test_real.py: assertion failed"),
    (2, b"ModuleNotFoundError: No module named 'unreviewed_package'\n1 error during collection"),
    (2, b"ERROR collecting tests/test_x.py\nModuleNotFoundError: No module named 'psutil'\n1 error during collection\n1 passed"),
    (None, b"argument --basetemp: basetemp must not be empty"),
    (4, b"unknown option or parser failure"),
])
def test_failed_or_ambiguous_process_is_never_recovered(code, text):
    assert qa.classify(code, text, b"").startswith("HOLD_")


def test_pass_needs_all_original_tests_no_skips_xfails_or_deselection():
    report = {"collected": ["a", "b"], "executed": ["a", "b"], "passed": ["a", "b"]}
    # Legacy aggregate-only evidence cannot be retroactively upgraded.
    assert qa.classify(0, b"2 passed", b"", report) == "HOLD_INCOMPLETE_TEST_EVIDENCE"
    for key in ("collection_errors", "deselected", "skipped", "failed", "xfailed"):
        assert qa.classify(0, b"2 passed", b"", {**report, key: ["c"]}).startswith("HOLD_")
    assert qa.classify(0, b"2 passed", b"", {**report, "executed": ["a"]}).startswith("HOLD_")


def test_reviewed_manifest_matches_all_18_original_wheels_and_psutil_native_bytes():
    manifest = deps.load_manifest(ROOT)
    assert len(manifest["packages"]) == 18
    psutil = next(p for p in manifest["packages"] if p["name"] == "psutil")
    assert psutil["members"]["psutil/_psutil_windows.pyd"] == "0035450801bd7d938e9e146c5ec28e619cb5a5f4a18cdc53ac7e9734c7f94f78"
    assert manifest["original_receipt_sha256"] == "b1407568b9e29e70457ceb159d7da11db201232423e001a2fcf7e35e64d46948"
    for verdict in qa.SIGNATURES:
        assert qa.registered_recovery(verdict) == qa.SIGNATURES[verdict][1]


@pytest.mark.parametrize("field,value", [("version", [3, 11, 10]), ("cache_tag", "cp310"), ("bits", 32),
                                        ("platform", "linux"), ("soabi", "wrong"), ("executable_sha256", "0" * 64)])
def test_interpreter_abi_and_pin_mismatches_hold(field, value):
    manifest = deps.load_manifest(ROOT)
    manifest["python"][field] = value
    with pytest.raises(ContinuityHold, match="IDENTITY_OR_ABI_MISMATCH"):
        deps.check_interpreter(manifest)


def fresh_fixture_root(localappdata):
    # Test-only repair: a clean Windows runner need not have MAW installed.
    # Never create or depend on the live application's runs directory.
    assert qa.lookup_mechanism(
        "hp_independent_qa_preflight",
        "HP_CLEAN_WINDOWS_CI_FIXTURE_PARENT_MISSING",
    ) == "SELF_CONTAINED_FRESH_WINDOWS_TEST_FIXTURE_ROOT"
    return Path(tempfile.mkdtemp(prefix="iqt-", dir=localappdata))


def fixture_parent():
    # Restricted child environments may omit LOCALAPPDATA. Never depend on an
    # installed application's directory or create production state here.
    return Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir())


def test_clean_windows_fixture_root_without_installed_application():
    clean = Path(tempfile.mkdtemp(prefix="maw-ci-clean-", dir=fixture_parent()))
    legacy = clean / "BrilliantContentGenerator/runs/iqt-04ef3b73"
    with pytest.raises(FileNotFoundError):
        legacy.mkdir()
    first, second = fresh_fixture_root(clean), fresh_fixture_root(clean)
    assert first.is_dir() and second.is_dir() and first != second
    assert first.parent == second.parent == clean
    assert not (clean / "BrilliantContentGenerator").exists()


@pytest.fixture
def lane():
    # Short fresh scratch, outside all checkouts and original incident directories.
    root = fresh_fixture_root(fixture_parent())
    repo, state, pool = [root / name for name in ("r", "s", "t")]
    for path in (repo, state, pool, repo / "tests", repo / "selenium_pipeline"):
        path.mkdir()
    for name in ("__init__.py", "development_hp_independent_qa_v1.py", "development_hp_qa_process_v1.py",
                 "development_hp_qa_dependencies_v1.py", "development_hp_pytest_evidence_v1.py", "development_five_gates_v1.py", "recovery_registry.py",
                 "recovery_registry_v1.json", "development_universal_integration_contract_v1.py"):
        shutil.copyfile(ROOT / "selenium_pipeline" / name, repo / "selenium_pipeline" / name)
    test = repo / "tests/test_probe.py"
    test.write_text("def test_probe(tmp_path):\n    assert tmp_path.is_absolute()\n", encoding="utf8")
    manifest = deps.load_manifest(ROOT)
    manifest["packages"], manifest["runtime"] = [], []
    manifest["python"] = deps.interpreter_identity()  # Fixture interpreter; never the production manifest.
    def binding(_repo):
        files = {str(p.relative_to(repo)).replace("\\", "/"): proc.sha(p.read_bytes())
                 for p in repo.rglob("*") if p.is_file() and "__pycache__" not in p.parts}
        return {"head": qa.BASE, "tree": "b" * 40, "files": files, "patch_sha256": proc.sha(b"")}, b""
    args = dict(repo=repo, state_root=state, scratch_parent=pool, task="fixture-hp-qa-a", tests=["tests/test_probe.py"],
                expected_source_sha256=proc.sha(proc.encode(binding(repo)[0])), independent=False, target=None,
                wheelhouse=None, allow_public=False, base=qa.BASE, manifest=manifest,
                executable=Path(sys.executable), source_reader=binding)
    yield args, test, root
    # Preserve evidence while developing. No recursive delete or ACL changes.


def execute_fixture(argv, **kwargs):
    # Synthetic reviewer authorization is kept entirely inside this fixture.
    # Native child uses the author's actual token, recorded in raw start evidence.
    return proc.execute(argv, **{**kwargs, "independent": False})


def run(lane, **kwargs):
    args, _, _ = lane
    return qa._run_job(**{**args, **kwargs})


def rebind(lane):
    args, _, _ = lane
    args["expected_source_sha256"] = proc.sha(proc.encode(args["source_reader"](args["repo"])[0]))


def public_request(lane, *, task=None):
    """Complete fixture request; no executable or source-reader capability in JSON."""
    args, _, _ = lane
    value = {key: str(item) if isinstance(item, Path) else item for key, item in args.items()
             if key not in ("repo", "manifest", "executable", "source_reader")}
    if task is not None: value["task"] = task
    return value


def test_real_windows_argv_round_trip_and_basetemp_recovery(lane, monkeypatch):
    args, _, _ = lane
    original = qa.pytest_arguments
    calls = []
    def broken_once(repo, tests, basetemp, config, **kw):
        argv = original(repo, tests, basetemp, config, **kw)
        calls.append(argv)
        if len(calls) == 1:
            argv[argv.index("--basetemp") + 1] = str(repo)
        return argv
    monkeypatch.setattr(qa, "pytest_arguments", broken_once)
    result = run(lane)
    assert result["status"] == "PASSED", result
    assert [item["classification"] for item in result["history"]] == ["BASETEMP_REJECTED", "PASSED"]
    job = args["state_root"] / args["task"]
    first, second = [qa.verify_process(job / ("attempt-" + str(n))) for n in (1, 2)]
    assert first["terminal"]["terminal"]["exit_code"] == 4
    assert second["terminal"]["terminal"]["exit_code"] == 0
    assert first["start"]["pid"] != second["start"]["pid"]
    argv = second["argv"]
    assert argv[argv.index("--basetemp") + 1].endswith("\\p")
    assert not any("Join-Path" in arg for arg in argv)
    assert read_json(job / "attempt-1-plan.json")["scratch"] != read_json(job / "attempt-2-plan.json")["scratch"]


def read_json(path):
    return json.loads(path.read_bytes())


def test_basetemp_retry_is_bounded(lane, monkeypatch):
    original = qa.pytest_arguments
    def broken(repo, tests, basetemp, config, **kw):
        argv = original(repo, tests, basetemp, config, **kw)
        argv[argv.index("--basetemp") + 1] = str(repo)
        return argv
    monkeypatch.setattr(qa, "pytest_arguments", broken)
    result = run(lane)
    assert result["status"] == "HELD" and "ALREADY_USED" in result["reason"]
    assert len(result["history"]) == 2


def test_native_test_failure_is_held_without_install_or_retry(lane, monkeypatch):
    args, test, _ = lane
    test.write_text("def test_probe():\n    assert False\n", encoding="utf8")
    rebind(lane)
    monkeypatch.setattr(deps, "install_isolated", lambda *a, **kw: pytest.fail("no install on test failure"))
    result = run(lane)
    assert result["status"] == "HELD" and "ACTUAL_TEST_FAILURE" in result["reason"]
    assert len(result["history"]) == 1


def isolated_missing_module_source(root, *, ambient_present):
    # Test-only import isolation: exercise a REAL import failure, not a
    # synthetic controller result or dependence on the host site-packages.
    assert qa.lookup_mechanism(
        "hp_independent_qa_preflight",
        "HP_HOSTED_CI_AMBIENT_PYTHON_MODULE_INVALIDATES_MISSING_IMPORT_FIXTURE",
    ) == "CONTROLLED_CHILD_IMPORT_SEARCH_AND_CACHE_FAULT_INJECTION"
    ambient, missing = root / "ambient", root / "missing"
    ambient.mkdir()
    missing.mkdir()
    if ambient_present:
        (ambient / "psutil.py").write_text("VALUE = 'ambient-fixture'\n", encoding="utf8")
    return (
        "import sys\nfrom importlib.machinery import PathFinder\nfrom unittest.mock import patch\n"
        "with patch.dict(sys.modules), patch.object(sys, 'meta_path', [PathFinder]), "
        "patch.object(sys, 'path', [" + repr(str(ambient)) + "]):\n"
        "    sys.modules.pop('psutil', None)\n"
        + ("    import psutil\n    assert psutil.VALUE == 'ambient-fixture'\n"
           if ambient_present else
           "    assert PathFinder.find_spec('psutil', sys.path) is None\n")
        + "    sys.path[:] = [" + repr(str(missing)) + "]\n"
        "    sys.modules.pop('psutil', None)\n"
        "    assert PathFinder.find_spec('psutil', sys.path) is None\n"
        "    import psutil\n"
        "def test_probe():\n    assert True\n"
    )


@pytest.mark.parametrize("ambient_present", [False, True], ids=["absent", "installed-and-cached"])
def test_native_missing_module_collection_is_definite(lane, ambient_present):
    args, test, root = lane
    test.write_text(isolated_missing_module_source(root, ambient_present=ambient_present), encoding="utf8")
    rebind(lane)
    result = run(lane)
    assert result["history"][0]["classification"] == "MISSING_MODULE"
    assert result["status"] == "HELD" and "AUTHOR_INSTALL_FORBIDDEN" in result["reason"]
    job = args["state_root"] / args["task"]
    terminal = qa.verify_process(job / "attempt-1")
    assert terminal["terminal"]["terminal"]["exit_code"] == 2
    report = read_json(job / "attempt-1-test-report.json")
    assert report["collection_errors"] and not report["executed"]
    assert "pip-install" not in result["processes"]
    assert b"No module named 'psutil'" in (job / "attempt-1/stdout.raw").read_bytes()


def fixture_wheel(root):
    path = root / "psutil-0.0.1-py3-none-any.whl"
    metadata = b"Metadata-Version: 2.1\nName: psutil\nVersion: 0.0.1\n"
    body = b"VALUE = 'isolated-fixture'\n"
    files = {"psutil/__init__.py": body, "psutil-0.0.1.dist-info/METADATA": metadata,
             "psutil-0.0.1.dist-info/WHEEL": b"Wheel-Version: 1.0\nGenerator: fixture\nRoot-Is-Purelib: true\nTag: py3-none-any\n"}
    files["psutil-0.0.1.dist-info/RECORD"] = ("".join(n + ",,\n" for n in files) + "psutil-0.0.1.dist-info/RECORD,,\n").encode()
    with zipfile.ZipFile(path, "w") as z:
        for name, raw in files.items():
            z.writestr(name, raw)
    return {"name": "psutil", "version": "0.0.1", "imports": ["psutil"], "wheel": path.name,
            "wheel_sha256": proc.sha(path.read_bytes()), "metadata_sha256": proc.sha(metadata),
            "members": {"psutil/__init__.py": proc.sha(body)}}


def test_real_fixture_binary_wheel_preflight_repairs_and_runs_same_tests(lane):
    args, test, root = lane
    wheels = root / "wh"
    wheels.mkdir()
    pin = fixture_wheel(wheels)
    args["manifest"]["packages"] = [pin]
    test.write_text("import psutil\ndef test_probe():\n    assert psutil.VALUE == 'isolated-fixture'\n", encoding="utf8")
    rebind(lane)
    result = run(lane, independent=True, runner=execute_fixture, wheelhouse=wheels)
    assert result["status"] == "PASSED", result
    assert result["history"][0]["classification"] == "MISSING_MODULE"
    job = args["state_root"] / args["task"]
    installed = Path(read_json(job / "dependency-recovery/verified.json")["target"])
    assert installed.parent.parent == args["scratch_parent"]
    assert installed != Path(sys.executable).parent
    assert proc.sha((installed / "psutil/__init__.py").read_bytes()) == pin["members"]["psutil/__init__.py"]
    argv = qa.verify_process(job / "pip-install")["argv"]
    assert "--target" in argv and "--no-index" in argv and "--require-hashes" in argv and "--no-deps" in argv
    assert argv[argv.index("--target") + 1] == str(installed)
    assert not result["independent_acceptance"]


def test_wheel_hash_metadata_abi_and_native_byte_mismatches_hold(lane):
    _, _, root = lane
    pin = fixture_wheel(root)
    for field, value in (("wheel_sha256", "0" * 64), ("metadata_sha256", "0" * 64),
                         ("members", {"psutil/__init__.py": "0" * 64})):
        bad = {**pin, field: value}
        with pytest.raises(ContinuityHold):
            deps.verify_wheel(bad, root / pin["wheel"])
    bad_path = root / "psutil-0.0.1-cp311-cp311-win_amd64.whl"
    shutil.copyfile(root / pin["wheel"], bad_path)
    with pytest.raises(ContinuityHold, match="ABI_MISMATCH"):
        deps.verify_wheel({**pin, "wheel": bad_path.name}, bad_path)


def test_acl_denied_is_held_and_never_changes_permissions(lane, monkeypatch):
    def denied(*a, **kw):
        raise PermissionError("original ordinary-owner evidence access denied")
    monkeypatch.setattr(qa, "_invoke", denied)
    result = run(lane)
    assert result["status"] == "HELD" and "PermissionError" in result["reason"]


def test_source_drift_after_native_run_is_durable_hold(lane):
    args, test, _ = lane
    def drifting(argv, **kw):
        value = proc.execute(argv, **kw)
        test.write_text("def test_drift():\n    assert True\n", encoding="utf8")
        return value
    result = run(lane, runner=drifting)
    assert result["status"] == "HELD" and "SOURCE_DRIFT" in result["reason"]
    assert result["source_unchanged"] is False
    assert (args["state_root"] / args["task"] / "result.json").is_file()


def test_completed_attempt_reconciles_without_duplicate_child(lane):
    first = run(lane)
    assert first["status"] == "PASSED", first
    assert run(lane, runner=lambda *a, **kw: pytest.fail("duplicate launch")) == first


def test_uncertain_start_never_replays_after_restart(lane):
    calls = []
    def uncertain(argv, **kw):
        calls.append(argv)
        proc.write_once(kw["folder"] / "intent.json", proc.encode({"argv": argv}))
        raise OSError("lost controller before terminal evidence")
    result = run(lane, runner=uncertain)
    assert result["status"] == "HELD"
    assert run(lane, runner=lambda *a, **kw: pytest.fail("uncertain retry")) == result
    assert len(calls) == 1


def test_source_pin_and_duplicate_task_operands_rejected(lane):
    args, _, _ = lane
    with pytest.raises(ContinuityHold, match="SOURCE_DRIFT"):
        run(lane, expected_source_sha256="0" * 64)
    assert run(lane)["status"] == "PASSED"
    with pytest.raises(ContinuityHold, match="CHANGED_OPERANDS"):
        run(lane, allow_public=True)


def test_unsafe_relative_reused_and_checkout_scratch_rejected(lane):
    args, _, root = lane
    for path in (Path("relative"), args["repo"], root):
        with pytest.raises(ContinuityHold):
            qa.fresh_scratch(path, args["repo"])
    scratch = qa.fresh_scratch(args["scratch_parent"], args["repo"])
    (scratch / "p").mkdir()
    with pytest.raises(ContinuityHold, match="REUSE"):
        qa.pytest_arguments(args["repo"], args["tests"], scratch / "p", scratch / "empty.ini")
    for test in ("--deselect", "tests/../else.py", "tests/test_probe.py::test_probe"):
        with pytest.raises(ContinuityHold):
            qa.test_paths(args["repo"], [test])


def test_normal_queue_dispatches_distinct_native_successor_same_run_and_restart(lane, monkeypatch):
    args, _, root = lane
    public = {k: str(v) if isinstance(v, Path) else v for k, v in args.items()
              if k not in ("manifest", "executable", "source_reader", "repo")}
    requests = [public, {**public, "task": "fixture-hp-qa-b"}]
    monkeypatch.setattr(qa, "source_binding", args["source_reader"])
    def fixture_run(repo, **request):
        return qa._run_job(**{**args, **request, "repo": repo})
    with hp_machine(monkeypatch):
        summary = qa.supervise(args["repo"], requests, state_root=args["state_root"], run=fixture_run)
    assert summary["next_distinct_task_started"] is True
    assert [r["status"] for r in summary["results"]] == ["PASSED", "PASSED"]
    assert summary["results"][0]["actual_process_starts"][0]["pid"] != summary["results"][1]["actual_process_starts"][0]["pid"]
    with hp_machine(monkeypatch):
        assert qa.supervise(args["repo"], requests, state_root=args["state_root"], run=fixture_run) == summary
    with hp_machine(monkeypatch), pytest.raises(ContinuityHold, match="DISTINCT"):
        qa.supervise(args["repo"], [public, public], state_root=args["state_root"], run=fixture_run)


def test_existing_normal_qa_entrypoint_calls_executable_handler():
    body = (ROOT / "scripts/Verify-PortableWindowsOwnerCandidate.py").read_text("utf8")
    assert "hp_qa.run_qa(" in body
    assert "independent=False" in body
    assert "dependency-preflight" not in body  # No duplicate shell repair implementation.


def test_collection_recovery_uses_registered_repair_once_then_resumes(lane):
    args, test, root = lane
    wh, prior = root / "wh", root / "prior"
    wh.mkdir()
    prior.mkdir()
    pin = fixture_wheel(wh)
    with zipfile.ZipFile(wh / pin["wheel"]) as z:
        z.extractall(prior)  # Test-created, verified fixture entries only.
    args["manifest"]["packages"] = [pin]
    marker = root / "collection-once"
    test.write_text("from pathlib import Path\nmarker=Path(" + repr(str(marker)) + ")\n"
        "if not marker.exists():\n    marker.write_text('original collection failure')\n"
        "    raise ModuleNotFoundError(\"No module named 'psutil'\")\n"
        "import psutil\ndef test_probe():\n    assert psutil.VALUE == 'isolated-fixture'\n", encoding="utf8")
    rebind(lane)
    result = run(lane, independent=True, runner=execute_fixture, wheelhouse=wh, target=prior)
    assert result["status"] == "PASSED", result
    assert [h["classification"] for h in result["history"]] == ["MISSING_MODULE", "PASSED"]
    assert result["history"][0]["exit_code"] == 2
    assert "pip-install" in result["processes"]
    # Source/test identity is unchanged across both native pytest executions.
    job = args["state_root"] / args["task"]
    assert read_json(job / "attempt-1-plan.json")["source"] == read_json(job / "attempt-2-plan.json")["source"]


def test_repeated_collection_failure_cannot_reinstall(lane):
    args, test, root = lane
    wh, prior = root / "wh", root / "prior"
    wh.mkdir()
    prior.mkdir()
    pin = fixture_wheel(wh)
    with zipfile.ZipFile(wh / pin["wheel"]) as z:
        z.extractall(prior)
    args["manifest"]["packages"] = [pin]
    test.write_text("raise ModuleNotFoundError(\"No module named 'psutil'\")\n", encoding="utf8")
    rebind(lane)
    result = run(lane, independent=True, runner=execute_fixture, wheelhouse=wh, target=prior)
    assert result["status"] == "HELD" and "ALREADY_USED" in result["reason"]
    assert result["processes"].count("pip-install") == 1


def test_partial_dependency_recovery_never_replays_pip(lane, monkeypatch):
    args, _, root = lane
    args["manifest"]["packages"] = [{"name": "psutil"}]
    attempts = []
    def interrupted(*a, **kw):
        attempts.append(1)
        raise SystemExit(81)
    monkeypatch.setattr(deps, "install_isolated", interrupted)
    with pytest.raises(SystemExit, match="81"):
        run(lane, independent=True, runner=execute_fixture)
    result = run(lane, independent=True, runner=execute_fixture)
    assert result["status"] == "HELD" and "RECOVERY_UNCERTAIN" in result["reason"]
    assert len(attempts) == 1


def test_interruption_after_native_terminal_reconciles_without_relaunch(lane, monkeypatch):
    original = qa.write_once
    def interrupted(path, raw):
        if Path(path).name == "result.json":
            raise SystemExit(82)
        return original(path, raw)
    monkeypatch.setattr(qa, "write_once", interrupted)
    with pytest.raises(SystemExit, match="82"):
        run(lane)
    monkeypatch.setattr(qa, "write_once", original)
    result = run(lane, runner=lambda *a, **kw: pytest.fail("native terminal already exists"))
    assert result["status"] == "PASSED", result


def test_real_junction_is_rejected_without_following_or_acl_change(lane):
    _, _, root = lane
    destination, junction = root / "destination", root / "junction"
    destination.mkdir()
    result = subprocess.run(["cmd", "/c", "mklink", "/J", str(junction), str(destination)],
                            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    assert result.returncode == 0, result.stderr
    with pytest.raises(ContinuityHold, match="REPARSE"):
        proc.regular(junction, directory=True)
    (destination / "file.txt").write_text("original")
    with pytest.raises(ContinuityHold, match="REPARSE"):
        proc.regular(junction / "file.txt")
    assert (destination / "file.txt").read_text() == "original"


def test_real_native_timeout_preserves_streams_and_uncertain_terminal(lane):
    args, _, root = lane
    folder = root / "timeout"
    folder.mkdir()
    result = proc.execute([sys.executable, "-I", "-B", "-c", "import time;print('started',flush=True);time.sleep(20)"],
                          cwd=args["repo"], folder=folder, timeout=1)
    assert result["status"] == "UNCERTAIN" and result["error"]["type"] == "TimeoutExpired"
    assert result["timeout_seconds"] == proc.read_record(folder / "intent.json")["timeout_seconds"] == 1
    assert (folder / "stdout.raw").read_bytes().strip() == b"started"
    with pytest.raises(ContinuityHold, match="UNCERTAIN"):
        qa.verify_process(folder)


def test_claim_before_dispatch_is_atomic_and_uncertain_creation_never_replayed(lane):
    args, _, root = lane
    calls, remote = [], []
    def reserve(**request):
        calls.append(request)
        remote.append({"ref": "refs/heads/microgen-task-claims/fixture-next-qa", "object": {"sha": qa.BASE}})
        return {"status": "REMOTE_TASK_CLAIM_VERIFIED"}
    read = lambda: remote[0] if remote else None
    assert qa.ensure_claim("fixture-next-qa", qa.BASE, args["state_root"], "HP", read=read, reserve=reserve)["status"] == "REMOTE_TASK_CLAIM_VERIFIED"
    qa.ensure_claim("fixture-next-qa", qa.BASE, args["state_root"], "HP", read=read, reserve=lambda **kw: pytest.fail("claim replay"))
    assert len(calls) == 1
    def lost(**kw):
        raise OSError("remote response lost")
    with pytest.raises(OSError):
        qa.ensure_claim("fixture-uncertain-qa", qa.BASE, args["state_root"], "HP", read=lambda: None, reserve=lost)
    with pytest.raises(ContinuityHold, match="UNCERTAIN"):
        qa.ensure_claim("fixture-uncertain-qa", qa.BASE, args["state_root"], "HP", read=lambda: None,
                        reserve=lambda **kw: pytest.fail("uncertain claim replay"))


def test_skip_is_held_by_actual_native_report(lane):
    _, test, _ = lane
    test.write_text("import pytest\n@pytest.mark.skip(reason='must not pass')\ndef test_probe():\n    pass\n", encoding="utf8")
    rebind(lane)
    result = run(lane)
    assert result["status"] == "HELD" and "INCOMPLETE_TEST_EVIDENCE" in result["reason"]


def test_changed_original_raw_report_or_missing_terminal_cannot_reuse_pass(lane):
    args, _, _ = lane
    assert run(lane)["status"] == "PASSED"
    job = args["state_root"] / args["task"]
    report = job / "attempt-1-test-report.json"
    raw = report.read_bytes()
    report.write_bytes(proc.encode({"passed": ["forged"]}))
    with pytest.raises(ContinuityHold, match="REPORT_CHANGED"):
        run(lane)
    report.write_bytes(raw)
    (job / "attempt-1/stdout.raw").write_bytes(b"forged 1 passed")
    with pytest.raises(ContinuityHold, match="RAW_STREAM_CHANGED"):
        run(lane)


def test_missing_original_terminal_cannot_replay(lane):
    args, _, root = lane
    assert run(lane)["status"] == "PASSED"
    terminal = args["state_root"] / args["task"] / "attempt-1/terminal.json"
    # Preserve original bytes in a separate fixture evidence file.
    (root / "original-terminal.json").write_bytes(terminal.read_bytes())
    terminal.unlink()
    with pytest.raises(FileNotFoundError):
        run(lane, runner=lambda *a, **kw: pytest.fail("missing evidence is not replay authority"))


def test_public_entrypoint_records_permission_gate_without_claim_or_install(lane, monkeypatch):
    args, _, _ = lane
    def denied(**kw):
        raise PermissionError("ordinary-owner profile access unavailable")
    monkeypatch.setattr(qa, "_guarded_run_qa", denied)
    result = qa.run_qa(repo=args["repo"], state_root=args["state_root"], task=args["task"])
    assert result["status"] == "HELD" and result["processes"] == []
    assert list(args["state_root"].glob("*.held.json"))


def test_metadata_access_denied_stays_permission_error(lane, monkeypatch):
    _, _, root = lane
    target = root / "deps"
    target.mkdir()
    pin = fixture_wheel(root)
    with zipfile.ZipFile(root / pin["wheel"]) as z:
        z.extractall(target)
    original = Path.read_bytes
    def denied(path):
        if path.name == "METADATA" and target in path.parents:
            raise PermissionError("fixture ordinary-owner ACL denied")
        return original(path)
    monkeypatch.setattr(Path, "read_bytes", denied)
    with pytest.raises(PermissionError, match="ACL denied"):
        deps.check_target({"packages": [pin]}, target, import_modules=False)


def test_real_main_entrypoint_dispatches_queue_and_reconciles_restart(lane, monkeypatch, capsys):
    args, _, root = lane
    requests = []
    for task in ("fixture-main-qa-a", "fixture-main-qa-b"):
        requests.append(public_request(lane, task=task))
    raw = proc.encode({"state_root": str(args["state_root"]), "requests": requests})
    path = root / "reviewed-fixture-request.json"
    path.write_bytes(raw)
    # Replace only source/owner admission with the isolated fixture binding.
    # main, supervise, run_qa, child dispatch and native exit evidence are real.
    def fixture_admission(repo, **request):
        return qa._run_job(**{**args, **request, "repo": repo, "independent": False, "runner": execute_fixture})
    monkeypatch.setattr(qa, "_guarded_run_qa", fixture_admission)
    monkeypatch.setattr(qa, "source_binding", args["source_reader"])
    argv = ["--repo", str(args["repo"]), "--request", str(path), "--request-sha256", proc.sha(raw)]
    with hp_machine(monkeypatch):
        assert qa.main(argv) == 2  # Honest exhausted-queue hold after both tasks.
    first = json.loads(capsys.readouterr().out)
    assert first["next_distinct_task_started"]
    assert [item["status"] for item in first["results"]] == ["PASSED", "PASSED"]
    monkeypatch.setattr(proc, "execute", lambda *a, **kw: pytest.fail("restart must not relaunch"))
    with hp_machine(monkeypatch):
        assert qa.main(argv) == 2
    second = json.loads(capsys.readouterr().out)
    assert second == first


def test_single_worker_main_preserves_durable_next_boundary_hold(lane, monkeypatch, capsys):
    args, _, root = lane
    raw = proc.encode(public_request(lane, task="fixture-single-qa"))
    request = root / "single-request.json"
    request.write_bytes(raw)
    def fixture_admission(repo, **request):
        return qa._run_job(**{**args, **request, "repo": repo, "independent": False, "runner": execute_fixture})
    monkeypatch.setattr(qa, "_guarded_run_qa", fixture_admission)
    monkeypatch.setattr(qa, "source_binding", args["source_reader"])
    with hp_machine(monkeypatch):
        assert qa.main(["--repo", str(args["repo"]), "--request", str(request), "--request-sha256", proc.sha(raw)]) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["results"][0]["status"] == "PASSED"
    assert result["status"] == "HELD" and result["next_distinct_task_started"] is False
    assert list(args["state_root"].glob("queue-*/*.handoff.json"))


def test_controller_preserves_original_permission_hold_reason(lane, monkeypatch, capsys):
    args, _, root = lane
    raw = proc.encode(public_request(lane, task="fixture-denied-owner"))
    request = root / "denied-request.json"
    request.write_bytes(raw)
    def denied(**kw):
        raise PermissionError("original native profile denied")
    monkeypatch.setattr(qa, "_guarded_run_qa", denied)
    monkeypatch.setattr(qa, "source_binding", args["source_reader"])
    with hp_machine(monkeypatch):
        assert qa.main(["--repo", str(args["repo"]), "--request", str(request), "--request-sha256", proc.sha(raw)]) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "HELD" and "original native profile denied" in result["results"][0]["reason"]


def test_parser_like_text_after_session_start_is_not_preexecution_recovery():
    text = b"usage: python -m pytest\nerror: argument --basetemp: basetemp must not be empty"
    assert qa.classify(4, text, b"") == "BASETEMP_REJECTED"
    assert qa.classify(4, text, b"", {"session_started": True}).startswith("HOLD_")
    missing = (FIXTURES / "missing_psutil.txt").read_bytes()
    assert qa.classify(2, missing, b"", {"session_started": True}).startswith("HOLD_")


def test_real_abrupt_test_exit_with_parser_message_is_never_retried(lane):
    args, test, _ = lane
    test.write_text("import os\ndef test_probe():\n"
        "    print('usage: python -m pytest', flush=True)\n"
        "    print('error: argument --basetemp: basetemp must not be empty', flush=True)\n"
        "    os._exit(4)\n", encoding="utf8")
    rebind(lane)
    result = run(lane)
    assert result["status"] == "HELD"
    assert len(result["history"]) == 1 and result["history"][0]["classification"].startswith("HOLD_")
    assert "attempt-2" not in result["processes"]
    job = args["state_root"] / args["task"]
    assert read_json(job / "attempt-1-test-report.json")["session_started"] is True


@pytest.mark.parametrize("marker", ["intent.json", "result.json", "reservation.json"])
@pytest.mark.parametrize("ambient_machine", ["HP", "WINDOWS-HOSTED-FIXTURE"])
def test_nested_controller_run_scratch_is_rejected_before_claim_or_child(lane, monkeypatch, marker, ambient_machine):
    from selenium_pipeline import development_windows_owner_evidence_v1 as native
    from selenium_pipeline import development_universal_integration_contract_v1 as contract
    args, _, root = lane
    proc.write_once(root / marker, b'{"original_controller_evidence":true}\n')
    monkeypatch.setattr(native, "machine_name", lambda: ambient_machine)
    monkeypatch.setattr(qa, "live_main", lambda _: qa.BASE)
    monkeypatch.setattr(qa, "git", lambda *_: b"https://github.com/tlyoon/MicroGen_AI_Web.git\n")
    monkeypatch.setattr(qa.deps, "load_manifest", lambda _: args["manifest"])
    monkeypatch.setattr(contract, "load_contract", lambda _: {})
    monkeypatch.setattr(native, "ordinary_owner", lambda *_: pytest.fail("layout preflight must precede owner/claim"))
    monkeypatch.setattr(native, "observe_current", lambda: pytest.fail("layout preflight must precede native owner observation"))
    monkeypatch.setattr(qa, "ensure_claim", lambda *_: pytest.fail("must not claim an invalid scratch layout"))
    monkeypatch.setattr(qa, "_run_job", lambda **_: pytest.fail("must not launch or reserve invalid scratch"))
    with hp_machine(monkeypatch):
        result = qa.run_qa(**{key: args[key] for key in (
            "repo", "state_root", "scratch_parent", "task", "tests", "expected_source_sha256")}, independent=True)
    assert native.machine_name() == ambient_machine
    assert result["status"] == "HELD" and "QA_SCRATCH_INSIDE_EXISTING_RUN" in result["reason"]
    assert not result["processes"] and not (args["state_root"] / args["task"]).exists()
    assert list(args["scratch_parent"].iterdir()) == []
    assert (root / marker).read_bytes() == b'{"original_controller_evidence":true}\n'


def test_state_and_scratch_must_be_separate_before_normal_launch(lane):
    args, _, _ = lane
    nested = args["state_root"] / "pool"
    nested.mkdir()
    with pytest.raises(ContinuityHold, match="SCRATCH_OVERLAPS_STATE"):
        run(lane, scratch_parent=nested)
    assert not (args["state_root"] / args["task"]).exists()


def test_real_normal_qa_preserves_raw_continuity_and_rejects_tamper(lane):
    args, _, _ = lane
    result = run(lane)
    assert result["status"] == "PASSED", result
    job = args["state_root"] / args["task"]
    folder = job / "attempt-1"
    terminal = qa.verify_process(folder)
    evidence = read_json(folder / "start-continuity.json")
    assert terminal["terminal"]["continuity"]["start"] == evidence
    assert evidence["controller"]["pid"] == os.getpid()
    qa.verify_result(job, result)
    original = (folder / "start-continuity.json").read_bytes()
    evidence["sample"]["boot"]["boot_time_100ns"] += 33405
    (folder / "start-continuity.json").write_bytes(proc.encode(evidence))
    with pytest.raises(ContinuityHold, match="CONTINUITY_EVIDENCE_CHANGED"):
        qa.verify_process(folder)
    (folder / "start-continuity.json").write_bytes(original)  # This fixture's bytes only.
    assert qa.verify_process(folder) == terminal


def test_old_uncertain_terminal_is_never_recertified_or_replayed(lane, monkeypatch):
    args, _, _ = lane
    folder = args["state_root"] / "old-uncertain"
    folder.mkdir()
    proc.write_once(folder / "intent.json", proc.encode({"argv": [sys.executable], "interpreter_sha256": "f" * 64}))
    raw = proc.encode({"argv": [sys.executable], "interpreter_sha256": "f" * 64,
                      "status": "UNCERTAIN", "terminal": None, "error": {"detail": "PORTABLE_PROCESS_BOOT_CHANGED"}})
    proc.write_once(folder / "terminal.json", raw)
    with pytest.raises(ContinuityHold, match="QA_PROCESS_UNCERTAIN_NO_REPLAY"):
        qa.verify_process(folder)
    assert (folder / "terminal.json").read_bytes() == raw


def test_actual_normal_qa_boundary_accepts_bias_only_with_live_object_proof(lane, monkeypatch):
    from selenium_pipeline import development_retained_process_continuity_v1 as continuity
    from tests.test_development_portable_owner_enrollment_v1 import shifted_sample
    from selenium_pipeline import development_windows_owner_evidence_v1 as native
    real_sample, real_verify = continuity.sample, continuity.RetainedBinding.verify
    def verify(self, process, start):
        with monkeypatch.context() as injection:
            injection.setattr(continuity, "sample", lambda: shifted_sample(real_sample(), 33405))
            return real_verify(self, process, start)
    monkeypatch.setattr(continuity.RetainedBinding, "verify", verify)
    args, _, _ = lane
    with hp_machine(monkeypatch):
        result = run(lane)
    assert result["status"] == "PASSED", result
    job = args["state_root"] / args["task"]
    for label in result["processes"]:
        proof = qa.verify_process(job / label)["terminal"]["continuity"]
        assert proof["same_child_object"] and proof["same_live_controller_object"]
        assert proof["end"]["boot"] != proof["start"]["sample"]["boot"]
    qa.verify_result(job, result)


def test_scratch_git_access_error_is_not_proof_of_safe_layout(lane, monkeypatch):
    from types import SimpleNamespace
    args, _, _ = lane
    monkeypatch.setattr(qa.subprocess, "run", lambda *_a, **_kw:
        SimpleNamespace(returncode=128, stdout=b"", stderr=b"fatal: access denied"))
    with pytest.raises(ContinuityHold, match="GIT_DISCOVERY_UNCERTAIN"):
        run(lane)
    assert not (args["state_root"] / args["task"]).exists()
    assert list(args["scratch_parent"].iterdir()) == []


@pytest.mark.parametrize("mode,expected", [("pytest",2400),("probe",600),("pip",600)])
def test_native_qa_reuses_historical_bounded_deadline_before_dispatch(tmp_path, monkeypatch, mode, expected):
    calls = []
    def runner(argv, **kw):
        calls.append(kw["timeout"])
        proc.write_once(kw["folder"]/"intent.json", proc.encode({"argv":argv}))
    sentinel = {"status":"fixture"}
    monkeypatch.setattr(qa, "verify_process", lambda folder: sentinel)
    spec = {"fixture":True}
    assert qa._invoke(ROOT, tmp_path, mode, spec, [], False, sys.executable, mode, runner=runner) is sentinel
    assert qa._invoke(ROOT, tmp_path, mode, spec, [], False, sys.executable, mode,
                      runner=lambda *a, **kw: pytest.fail("existing effect replay")) is sentinel
    assert calls == [expected]


@pytest.mark.parametrize("signature", ["V71_LONG_OFFLINE_QUEUE_PREMATURE_TIMEOUT","HP_EXPANDED_QA_PREMATURE_600_SECOND_TIMEOUT"])
def test_missing_deadline_recovery_registration_prevents_new_pytest_effect(tmp_path, monkeypatch, signature):
    original = qa.lookup_mechanism
    monkeypatch.setattr(qa,"lookup_mechanism",lambda kind,sig: None if sig == signature else original(kind,sig))
    with pytest.raises(ContinuityHold,match="TIMEOUT_RECOVERY"):
        qa._invoke(ROOT,tmp_path,"attempt-1",{},[],False,sys.executable,"pytest",
                   runner=lambda *a,**kw: pytest.fail("unregistered launch"))
    assert not (tmp_path/"attempt-1").exists()


def test_deadline_bound_is_finite_before_native_effect(tmp_path):
    with pytest.raises(ContinuityHold,match="QA_TIMEOUT_BOUND"):
        proc.execute([sys.executable,"-I","-B","-c","raise SystemExit(99)"],
                     cwd=ROOT,folder=tmp_path,timeout=2401)
    assert not (tmp_path/"intent.json").exists()
    with pytest.raises(ContinuityHold,match="QA_NATIVE_MODE_UNKNOWN"):
        qa.native_wait_budget("unreviewed")


def test_original_timeout_stays_uncertain_even_with_new_budget(tmp_path):
    record = {"argv":["fixture"],"interpreter_sha256":"a"*64}
    proc.write_once(tmp_path/"intent.json",proc.encode(record))
    proc.write_once(tmp_path/"terminal.json",proc.encode({**record,"status":"UNCERTAIN","terminal":None,
        "error":{"type":"TimeoutExpired","detail":"timed out after 600 seconds"}}))
    with pytest.raises(ContinuityHold,match="QA_PROCESS_TIMEOUT_UNCERTAIN_NO_REPLAY"):
        qa.verify_process(tmp_path)
    assert qa.native_wait_budget("pytest")==2400
