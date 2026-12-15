"""Hosted Windows observations and rejection ordering, without live authority."""
from contextlib import contextmanager
import copy
import json
from pathlib import Path
import subprocess
import sys

import pytest

from tests import hp_ci_fixture_support_v1 as fixture
from tests.test_development_hp_independent_qa_v1 import lane, fixture_parent, fresh_fixture_root, run
from tests.test_development_portable_owner_enrollment_v1 import observed
from selenium_pipeline import development_hp_independent_qa_v1 as qa
from selenium_pipeline import development_hp_qa_process_v1 as proc
from selenium_pipeline import development_windows_owner_evidence_v1 as native
from selenium_pipeline import development_universal_integration_contract_v1 as contract
from selenium_pipeline import development_continuity_executor_v71 as executor
from selenium_pipeline.development_five_gates_v1 import ContinuityHold

ROOT = Path(__file__).resolve().parents[1]


def request(lane):
    args, _, _ = lane
    return {key: args[key] for key in ("repo", "state_root", "scratch_parent", "task", "tests", "expected_source_sha256")}


def forbidden(*_args, **_kwargs):
    pytest.fail("Rejection must precede authority, claim, lock, reservation, install and launch")


def no_job(lane):
    args, _, _ = lane
    assert not (args["state_root"] / args["task"]).exists()
    assert list(args["scratch_parent"].iterdir()) == []
    assert all(path.name.endswith(".held.json") for path in args["state_root"].iterdir())


@pytest.mark.parametrize("ambient_machine", ["WINDOWS-HOSTED-FIXTURE", "HP-OTHER", "HP "])
@pytest.mark.parametrize("independent", [False, True])
def test_real_normal_guard_rejects_non_hp_before_source_or_effect(lane, monkeypatch, ambient_machine, independent):
    monkeypatch.setattr(native, "machine_name", lambda: ambient_machine)
    for module, name in ((contract, "load_contract"), (qa, "live_main"), (qa, "git"),
                         (qa.deps, "load_manifest"), (native, "observe_current"),
                         (native, "locked_path"), (qa, "ensure_claim"), (qa, "_run_job"),
                         (executor, "_exclusive"), (proc, "execute")):
        monkeypatch.setattr(module, name, forbidden)
    with pytest.raises(ContinuityHold, match="^QA_HP_WINDOWS_ONLY$"):
        qa._guarded_run_qa(**request(lane), independent=independent)
    no_job(lane)  # Direct guard rejection writes nothing.
    value = qa.run_qa(**request(lane), independent=independent)
    assert value["status"] == "HELD" and value["reason"] == "ContinuityHold: QA_HP_WINDOWS_ONLY"
    assert value["processes"] == [] and not value["independent_native_execution"]
    assert not value["independent_acceptance"] and value["provider_calls"] == 0
    no_job(lane)  # Public API may persist only its explicit HELD diagnostic.


@pytest.mark.parametrize("fault", ["elevated", "restricted", "appcontainer", "interactive", "primary", "session_id", "integrity_sid", None])
def test_real_owner_token_guard_precedes_claim_lock_or_worker(lane, monkeypatch, observed, fault):
    args, _, _ = lane
    value = copy.deepcopy(observed)
    if fault in ("elevated", "restricted", "appcontainer"): value["process"]["token"][fault] = True
    if fault in ("interactive", "primary"): value["process"]["token"][fault] = False
    if fault == "session_id": value["process"]["token"][fault] = 0
    if fault == "integrity_sid": value["process"]["token"][fault] = "S-1-16-12288"
    monkeypatch.setattr(contract, "load_contract", lambda _: {})
    monkeypatch.setattr(qa, "live_main", lambda _: qa.BASE)
    monkeypatch.setattr(qa, "git", lambda *_: b"https://github.com/tlyoon/MicroGen_AI_Web.git\n")
    monkeypatch.setattr(qa.deps, "load_manifest", lambda _: args["manifest"])
    monkeypatch.setattr(qa, "source_binding", args["source_reader"])
    monkeypatch.setattr(native, "observe_current", lambda: copy.deepcopy(value))
    monkeypatch.setattr(executor, "_exclusive", forbidden)
    monkeypatch.setattr(qa, "_run_job", forbidden)
    events = []
    @contextmanager
    def fixture_lock(*_args, **_kwargs):
        events.append("fixture-lock-only")
        yield
    def claim_barrier(*_args):
        events.append("claim-blocked")
        raise ContinuityHold("FIXTURE_HAS_NO_LIVE_CLAIM_AUTHORITY")
    monkeypatch.setattr(native, "locked_path", fixture_lock if fault is None else forbidden)
    monkeypatch.setattr(qa, "ensure_claim", claim_barrier if fault is None else forbidden)
    with fixture.hp_machine(monkeypatch):
        result = qa.run_qa(**request(lane), independent=True)
    assert result["status"] == "HELD" and not result["processes"]
    if fault is None:
        assert result["reason"] == "ContinuityHold: FIXTURE_HAS_NO_LIVE_CLAIM_AUTHORITY"
        assert events[-1] == "claim-blocked"  # Fixture never creates or verifies a remote claim.
    else:
        assert "PORTABLE_" in result["reason"] and events == []
    assert not result["independent_native_execution"] and not result["independent_acceptance"]
    no_job(lane)


def test_fixture_machine_scope_restores_real_native_observer_even_on_error(monkeypatch):
    original = native.machine_name
    actual = original()
    with pytest.raises(RuntimeError, match="fixture interruption"):
        with fixture.hp_machine(monkeypatch):
            assert native.machine_name() == "HP" and original() == actual
            raise RuntimeError("fixture interruption")
    assert native.machine_name is original and native.machine_name() == actual


@pytest.mark.parametrize("machine", ["HP", "WINDOWS-HOSTED-FIXTURE"])
def test_native_author_fixture_runs_on_hp_and_controlled_non_hp_without_authority(lane, monkeypatch, machine):
    args, _, _ = lane
    with monkeypatch.context() as observation:
        observation.setattr(native, "machine_name", lambda: machine)
        value = run(lane)
    assert value["status"] == "PASSED", value
    assert not value["independent_native_execution"] and not value["independent_acceptance"]
    for label in value["processes"]:
        folder = args["state_root"] / args["task"] / label
        intent = proc.read_record(folder / "intent.json")
        assert intent["observer"]["machine"] == machine and intent["independent_requested"] is False
        proof = qa.verify_process(folder)
        assert proof["terminal"]["terminal"]["exit_code"] == 0


def test_scheduler_observation_handler_cannot_adapt_live_com_or_changed_source():
    script = (ROOT / "scripts/Invoke-PortableEngineeringScheduler.ps1").read_text("utf8")
    owner = {"sid": "S-1-5-21-1-2-3-1001", "profile": r"C:\Users\FixtureOwner", "machine": "HP", "session_id": 3}
    with pytest.raises(AssertionError):
        fixture.scheduler_observations(script, owner)
    script = script.replace("$s = New-Object -ComObject 'Schedule.Service'", "$s = $global:service")
    with pytest.raises(AssertionError):
        fixture.scheduler_observations(script.replace("[Environment]::MachineName", "changed"), owner)
    assert fixture.scheduler_observations(script, owner).count("$s = $global:service") == 1


@pytest.mark.parametrize("localappdata", [None, "", "present"])
def test_clean_fixture_parent_with_present_absent_or_empty_environment(tmp_path, monkeypatch, localappdata):
    fallback, local = tmp_path / "temp", tmp_path / "local"
    fallback.mkdir()
    local.mkdir()
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(fallback))
    if localappdata is None: monkeypatch.delenv("LOCALAPPDATA", raising=False)
    else: monkeypatch.setenv("LOCALAPPDATA", str(local) if localappdata else "")
    expected = local if localappdata == "present" else fallback
    assert fixture_parent() == expected
    first, second = fresh_fixture_root(fixture_parent()), fresh_fixture_root(fixture_parent())
    assert first.parent == second.parent == expected and first != second
    assert not (expected / "BrilliantContentGenerator").exists()


@pytest.mark.parametrize("ambient_present", [False, True])
def test_native_fixture_cwd_and_environment_do_not_select_host_runtime(lane, monkeypatch, ambient_present):
    args, _, root = lane
    monkeypatch.chdir(root)
    if ambient_present:
        monkeypatch.setenv("GIT_DIR", str(args["repo"] / "unrelated.git"))
        monkeypatch.setenv("PYTHONPATH", str(root / "ambient"))
        monkeypatch.setenv("PYTEST_ADDOPTS", "--definitely-not-a-real-option")
        monkeypatch.setenv("PIP_INDEX_URL", "https://fixture.invalid/no-network")
    else:
        for key in ("GIT_DIR", "PYTHONPATH", "PYTEST_ADDOPTS", "PIP_INDEX_URL"):
            monkeypatch.delenv(key, raising=False)
    value = run(lane)
    assert value["status"] == "PASSED", value
    assert not value["independent_acceptance"] and not value["independent_native_execution"]
    folder = root / "environment-probe"
    folder.mkdir()
    code = "import json,os; print(json.dumps({k:os.environ.get(k) for k in ('PYTHONPATH','PYTEST_ADDOPTS','PIP_INDEX_URL')}))"
    terminal = proc.execute([sys.executable, "-I", "-B", "-c", code], cwd=args["repo"], folder=folder)
    assert terminal["status"] == "TERMINAL" and terminal["terminal"]["terminal"]["exit_code"] == 0
    assert json.loads((folder / "stdout.raw").read_bytes()) == {"PYTHONPATH": None, "PYTEST_ADDOPTS": None, "PIP_INDEX_URL": None}


def test_fixture_recovery_has_no_production_import_or_effect_entrypoint():
    fixture.registered()
    for directory in (ROOT / "selenium_pipeline", ROOT / "scripts"):
        for path in directory.glob("*.py"):
            assert "tests.hp_ci_fixture_support_v1" not in path.read_text("utf8")


@pytest.mark.parametrize("placement", ["same", "descendant", "ancestor"])
@pytest.mark.parametrize("independent", [False, True])
def test_state_root_rejected_before_guard_claim_or_owner(lane, monkeypatch, placement, independent):
    args, _, _ = lane
    source = args["repo"]
    root = {"same": source, "descendant": source / "unsafe-state", "ancestor": source.parent}[placement]
    if placement == "descendant": root.mkdir()
    before = {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
    monkeypatch.setattr(contract, "load_contract", lambda _: {})
    monkeypatch.setattr(qa, "live_main", lambda _: qa.BASE)
    monkeypatch.setattr(qa, "git", lambda *_: b"https://github.com/tlyoon/MicroGen_AI_Web.git\n")
    monkeypatch.setattr(qa.deps, "load_manifest", lambda _: args["manifest"])
    for module, name in ((native, "observe_current"), (native, "locked_path"),
                         (qa, "ensure_claim"), (qa, "_run_job"), (executor, "_exclusive")):
        monkeypatch.setattr(module, name, forbidden)
    value = dict(request(lane), state_root=root)
    with fixture.hp_machine(monkeypatch), pytest.raises(ContinuityHold, match="^QA_STATE_OVERLAPS_SOURCE$"):
        qa._guarded_run_qa(**value, independent=independent)
    assert {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()} == before


@pytest.mark.parametrize("operand", ["queue", "nested-request"])
def test_queue_rejects_state_overlap_before_any_journal_or_dispatch(lane, monkeypatch, operand):
    args, _, _ = lane
    source, state = args["repo"], args["state_root"]
    before = {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
    value = dict(state_root=str(source), task="fixture-overlap")
    with fixture.hp_machine(monkeypatch), pytest.raises(ContinuityHold, match="^QA_STATE_OVERLAPS_SOURCE$"):
        qa.supervise(source, [value], state_root=source if operand == "queue" else state, run=forbidden)
    assert list(state.iterdir()) == []
    assert {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()} == before


@pytest.mark.parametrize("fault", ["source", "existing-run"])
def test_queue_rejects_nested_scratch_before_any_journal_or_dispatch(lane, monkeypatch, fault):
    args, _, root = lane
    value = {k: str(v) if isinstance(v, Path) else v for k, v in request(lane).items() if k != "repo"}
    if fault == "source":
        value["scratch_parent"] = str(args["repo"])
        reason = "QA_SCRATCH_OVERLAPS_CHECKOUT_OR_ANCESTOR"
    else:
        (root / "intent.json").write_bytes(b"original controller intent")
        reason = "QA_SCRATCH_INSIDE_EXISTING_RUN"
    with fixture.hp_machine(monkeypatch), pytest.raises(ContinuityHold, match="^" + reason + "$"):
        qa.supervise(args["repo"], [value], state_root=args["state_root"], run=forbidden)
    assert list(args["state_root"].iterdir()) == []


def test_independent_process_non_hp_rejects_before_intent_job_or_child(tmp_path, monkeypatch, observed):
    monkeypatch.setattr(native, "machine_name", lambda: "WINDOWS-HOSTED-FIXTURE")
    monkeypatch.setattr(native, "observe_current", lambda: copy.deepcopy(observed))
    monkeypatch.setattr(native, "dll", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    with pytest.raises(ContinuityHold, match="^QA_HP_ONLY$"):
        proc.execute([sys.executable, "-I", "-B", "-c", "pass"], cwd=tmp_path, folder=tmp_path, independent=True)
    assert list(tmp_path.iterdir()) == []


def test_native_owner_qa_requires_retained_context_before_api(monkeypatch):
    from selenium_pipeline import development_hp_native_adapter_v1 as adapter
    owner = object.__new__(adapter.NativeOwner)
    owner.context = None
    monkeypatch.setattr(qa, "run_qa", forbidden)
    with pytest.raises(ContinuityHold, match="^HP_NATIVE_RETAINED_CONTEXT_REQUIRED$"):
        owner.run_qa({})


@pytest.mark.parametrize("fault,reason", [
    ("task", "QA_TASK_ID_INVALID"), ("expected-source", "QA_SOURCE_DRIFT"),
    ("changed-source", "QA_SOURCE_DRIFT"), ("test", "QA_TEST_SELECTOR_NOT_ALLOWED"),
    ("interpreter", "QA_PYTHON312_IDENTITY_OR_ABI_MISMATCH"),
    ("runtime", "QA_EXISTING_RUNTIME_PIN_MISMATCH"),
])
def test_reviewed_request_and_runtime_reject_before_owner_claim_or_launch(lane, monkeypatch, fault, reason):
    args, test, _ = lane
    value = request(lane)
    if fault == "task": value["task"] = "../invalid"
    if fault == "expected-source": value["expected_source_sha256"] = "0" * 64
    if fault == "changed-source": test.write_bytes(b"def test_drift(): pass\n")
    if fault == "test": value["tests"] = ["tests/../escape.py"]
    if fault == "interpreter": args["manifest"]["python"]["executable_sha256"] = "0" * 64
    if fault == "runtime":
        args["manifest"]["runtime"] = [copy.deepcopy(qa.deps.load_manifest(ROOT)["runtime"][0])]
        args["manifest"]["runtime"][0]["metadata_sha256"] = "0" * 64
    monkeypatch.setattr(contract, "load_contract", lambda _: {})
    monkeypatch.setattr(qa, "live_main", lambda _: qa.BASE)
    monkeypatch.setattr(qa, "git", lambda *_: b"https://github.com/tlyoon/MicroGen_AI_Web.git\n")
    monkeypatch.setattr(qa, "source_binding", args["source_reader"])
    monkeypatch.setattr(qa.deps, "load_manifest", lambda _: args["manifest"])
    for module, name in ((native, "observe_current"), (native, "locked_path"),
                         (qa, "ensure_claim"), (qa, "_run_job"), (proc, "execute")):
        monkeypatch.setattr(module, name, forbidden)
    with fixture.hp_machine(monkeypatch), pytest.raises(ContinuityHold, match="^" + reason + "$"):
        qa._guarded_run_qa(**value, independent=True)
    assert list(args["state_root"].iterdir()) == []
    no_job(lane)


def test_queue_machine_rejects_before_any_intent(lane, monkeypatch):
    args, _, _ = lane
    monkeypatch.setattr(native, "machine_name", lambda: "WINDOWS-HOSTED-FIXTURE")
    with pytest.raises(ContinuityHold, match="^QA_HP_WINDOWS_ONLY$"):
        qa.supervise(args["repo"], [dict(request(lane), repo=None)], state_root=args["state_root"], run=forbidden)
    assert list(args["state_root"].iterdir()) == []


@pytest.mark.parametrize("shell", ["powershell", "encoded", "file", "python"])
def test_author_nested_shell_rejection_precedes_native_creation(tmp_path, monkeypatch, shell):
    import base64
    payload = "& 'C:\\fixture\\codex.exe' --version"
    if shell == "powershell": command = ["powershell.exe", "-Command", payload]
    if shell == "encoded": command = ["powershell.exe", "-EncodedCommand", base64.b64encode(payload.encode("utf-16-le")).decode()]
    if shell == "file":
        path = tmp_path / "nested.ps1"
        path.write_text(payload, encoding="utf8")
        command = ["powershell.exe", "-File", str(path)]
    if shell == "python": command = [sys.executable, "-c", "import subprocess; subprocess.run(['pdflatex.exe', 'fixture.tex'])"]
    test_author_scope_blocks_before_any_native_createprocess(monkeypatch, command, {})


def test_powershell_operand_screen_ignores_quoted_regex_pipes_and_keeps_real_invocation():
    body = "$x='(403|codex.exe|gemini)'; # & pdflatex.exe\n& 'fixture name' -x $x | ConvertTo-Json"
    assert list(fixture.powershell_invoked_operands(body)) == ['fixture name', 'ConvertTo-Json']
    with pytest.raises(PermissionError, match="AUTHOR_SCOPE_FORBIDS_EXECUTABLE"):
        fixture.author_command(['powershell.exe', '-Command', body + "; & 'codex.exe' --version"])


@pytest.mark.parametrize("fault", ["bytes", "loader", "nested"])
def test_retained_fixture_loader_drift_or_nested_command_is_rejected_before_native(tmp_path, monkeypatch, fault):
    driver = tmp_path / "fixture.ps1"
    driver.write_text("Write-Output 'harmless fixture'", encoding="utf8")
    command = fixture.powershell_fixture_command(driver)
    if fault == "bytes": driver.write_text("Write-Output 'changed'", encoding="utf8")
    if fault == "loader": command[-1] += "; & 'codex.exe' --version"
    if fault == "nested":
        driver.write_text("& 'codex.exe' --version", encoding="utf8")
        command[-1] = fixture.fixture_loader(driver, driver.read_bytes())
    test_author_scope_blocks_before_any_native_createprocess(monkeypatch, command, {})


@pytest.mark.parametrize("missing_hash_cmdlet", [False, True])
def test_native_powershell_fixture_command_preserves_bytes_paths_and_denials(tmp_path, missing_hash_cmdlet):
    import base64
    driver = tmp_path / ("fixture ' space \u00e9.ps1" if missing_hash_cmdlet else "fixture ' space.ps1")
    prefix = "$ErrorActionPreference='Stop'; "
    if missing_hash_cmdlet:
        # Inject the same typed failure deterministically, even when the
        # host has already imported the utility module. The shadow function
        # exists only inside this disposable native fixture process.
        prefix += ("$PSModuleAutoLoadingPreference='None'; "
                   "function Get-FileHash {throw "
                   "([System.Management.Automation.CommandNotFoundException]::new('MAW injected missing hash cmdlet'))}; ")
        driver.write_text(prefix + "try {(Get-FileHash -LiteralPath $PSCommandPath).Hash} "
                          "catch [System.Management.Automation.CommandNotFoundException] "
                          "{throw 'MAW_TYPED_HASH_CMDLET_UNAVAILABLE'}",
                          encoding="utf8", newline="\n")
        missing = subprocess.run(fixture.powershell_fixture_command(driver),
                                 capture_output=True, text=True, timeout=30,
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        assert missing.returncode == 1 and "MAW_TYPED_HASH_CMDLET_UNAVAILABLE" in missing.stderr, missing.stderr
    body = prefix + fixture.native_fixture_sha256_observation()
    driver.write_text(body, encoding="utf8", newline="\n")
    raw = driver.read_bytes()
    command = fixture.powershell_fixture_command(driver)
    assert "-File" not in command and "-ExecutionPolicy" not in command
    value = subprocess.run(command, capture_output=True, text=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
    assert value.returncode == 0, value.stderr
    root, path, digest = value.stdout.splitlines()
    assert base64.b64decode(root, validate=True).decode("utf8") == str(tmp_path)
    assert base64.b64decode(path, validate=True).decode("utf8") == str(driver)
    assert digest == proc.sha(raw).upper()
    assert driver.read_bytes() == raw
    driver.write_text("$ErrorActionPreference='Stop'; throw 'fixture native denial'", encoding="utf8")
    denied = subprocess.run(fixture.powershell_fixture_command(driver), capture_output=True, text=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
    assert denied.returncode == 1 and "fixture native denial" in denied.stderr


@pytest.mark.parametrize("interrupt", [False, True])
def test_legacy_catalog_fixture_restores_original_module_pin(tmp_path, monkeypatch, interrupt):
    from tests import test_development_autonomous_code_loop_v1 as legacy
    original = legacy.selector.CATALOG_SHA256
    try:
        with monkeypatch.context() as scope:
            value = legacy.env.__wrapped__(tmp_path, scope)
            assert legacy.selector.CATALOG_SHA256 == legacy.sha(value["catalog"])
            assert legacy.selector.CATALOG_SHA256 != original
            if interrupt: raise RuntimeError("fixture interruption")
    except RuntimeError as exc:
        assert interrupt and str(exc) == "fixture interruption"
    assert legacy.selector.CATALOG_SHA256 == original


@pytest.mark.parametrize("command,options", [
    ([r"C:\fixture\codex.exe", "--version"], {}),
    ('"C:\\fixture dir\\codex.exe" --version', {}),
    (["pdflatex.exe", "fixture.tex"], {"executable": None}),
    (["harmless-label", "--version"], {"executable": r"C:\fixture\codex.exe"}),
    (["node.exe", r"C:\fixture\codex.js", "exec"], {}),
    (["cmd.exe", "/c", '"C:\\fixture dir\\codex.cmd" --version'], {}),
    (["cmd.exe", "/c", r"C:\fixture dir\pdflatex.exe", "fixture.tex"], {}),
    (["gemini.exe", "--help"], {}),
    (["gh.exe", "api", "/user"], {}),
])
def test_author_scope_blocks_before_any_native_createprocess(monkeypatch, command, options):
    import _winapi
    calls = []
    def native_barrier(*_args, **_kwargs):
        calls.append("unexpected-native-create")
        raise AssertionError("Native creation must be unreachable")
    monkeypatch.setattr(_winapi, "CreateProcess", native_barrier)
    original = subprocess.Popen.__init__
    with fixture.author_process_scope(monkeypatch, source_root=ROOT):
        with pytest.raises(PermissionError, match="^AUTHOR_SCOPE_FORBIDS_EXECUTABLE"):
            subprocess.Popen(args=command, **options)
    assert calls == [] and subprocess.Popen.__init__ is original


def test_author_scope_permits_only_harmless_native_probe_with_hidden_flag(monkeypatch):
    import _winapi
    create = _winapi.CreateProcess
    calls = []
    def witness(*args, **kwargs):
        calls.append(args[5])
        assert args[5] & subprocess.CREATE_NO_WINDOW
        return create(*args, **kwargs)
    monkeypatch.setattr(_winapi, "CreateProcess", witness)
    with fixture.author_process_scope(monkeypatch, source_root=ROOT):
        value = subprocess.run([sys.executable, "-I", "-B", "-c", "print('author-scope-fixture')"],
                               check=True, capture_output=True, text=True)
    assert value.stdout.strip() == "author-scope-fixture" and len(calls) == 1


def test_author_scope_rejects_source_git_mutation_but_allows_readonly_and_fixture_git(tmp_path):
    with pytest.raises(PermissionError, match="^AUTHOR_SOURCE_GIT_MUTATION_FORBIDDEN$"):
        fixture.author_command(["git", "-C", str(ROOT), "commit", "-m", "forbidden"], source_root=ROOT)
    assert fixture.author_command(["git", "status", "--short"], cwd=ROOT, source_root=ROOT)
    assert fixture.author_command(["git", "commit", "-m", "fixture"], cwd=tmp_path, source_root=ROOT)


def test_hosted_qa_basetemp_reproduces_source_overlap_and_preserves_guard(tmp_path):
    source = tmp_path / "checkout"
    source.mkdir()
    bad = source / ".pytest-stage3-isolated"
    bad.mkdir()
    outside = tmp_path / "runner temp"
    outside.mkdir()
    for invalid in (source, bad, tmp_path, bad / ".."):
        with pytest.raises(ValueError, match="^HOSTED_QA_SCRATCH_SOURCE_OVERLAP$"):
            fixture.hosted_qa_basetemp(source, invalid)
    command = ["git", "commit", "-m", "fixture"]
    with pytest.raises(PermissionError, match="^AUTHOR_SOURCE_GIT_MUTATION_FORBIDDEN$"):
        fixture.author_command(command, cwd=bad, source_root=source)
    first = fixture.hosted_qa_basetemp(source, outside)
    second = fixture.hosted_qa_basetemp(source, outside)
    assert first != second and first.parent.parent == outside.resolve()
    assert not first.exists() and not second.exists()
    first.mkdir()
    assert fixture.author_command(command, cwd=first, source_root=source)
    with pytest.raises(PermissionError, match="^AUTHOR_SOURCE_GIT_MUTATION_FORBIDDEN$"):
        fixture.author_command(["git", "-C", str(bad), "commit", "-m", "forbidden"], cwd=first, source_root=source)
    with pytest.raises(FileNotFoundError):
        fixture.hosted_qa_basetemp(source, outside / "missing")


@pytest.mark.parametrize("autocrlf", ["false", "true", None])
def test_git_fixture_lf_and_real_whitespace_rejection_ignore_ambient_autocrlf(tmp_path, monkeypatch, autocrlf):
    from tests import test_yoga6_v7_verified_git_integration as legacy
    for key in list(__import__("os").environ):
        if key.startswith("GIT_CONFIG_"): monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", __import__("os").devnull)
    if autocrlf is not None:
        monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
        monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.autocrlf")
        monkeypatch.setenv("GIT_CONFIG_VALUE_0", autocrlf)
    with monkeypatch.context() as scope:
        _, repo, _, source, _ = legacy.sandbox.__wrapped__(tmp_path, scope)
        assert source.read_bytes() == b"print('original')\n"
        source.write_text("print('fixed')\n", encoding="utf8", newline="\n")
        assert legacy.m.git(repo, "diff", "--check", allow_failure=True).returncode == 0
        source.write_text("print('fixed') \n", encoding="utf8", newline="\n")
        rejected = legacy.m.git(repo, "diff", "--check", allow_failure=True)
        assert rejected.returncode != 0 and "trailing whitespace" in rejected.stdout
