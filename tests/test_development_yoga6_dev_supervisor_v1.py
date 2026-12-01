"""Windows DEV dispatch, exact-source guards and failure recovery."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
import time

import pytest

from development_specs.yoga6_dev.executor_contract import (
    test_dispatch_bound_does_not_label_blocked_dependency_eligible,
)
from development_specs.yoga6_dev.handoff_contract import (
    test_native_lock_contention_preserves_same_plan_for_retry as handoff_contract,
)
from selenium_pipeline import development_yoga6_dev_supervisor_v1 as dev
from selenium_pipeline import development_yoga6_dev_worker_v1 as worker
from tests.test_development_continuity_executor_v71 import ROOT, build, sample, shell, task

WINDOWS = pytest.mark.skipif(os.name != "nt", reason="Windows-only DEV supervisor")
TASK = "repair_scope"


def test_integrated_handoff_continues_the_same_original_plan():
    with tempfile.TemporaryDirectory(prefix="yoga6-handoff-") as tmp:
        handoff_contract(Path(tmp))


def test_legacy_executor_can_report_blocked_with_reviewed_code_work_available(tmp_path):
    witness = sample(tmp_path)
    plan, state = build(tmp_path, [
        task("g2_held", witness, authorized=False),
        task("g3_independent", witness),
    ])
    code_queue = json.loads((ROOT / worker.ASSETS / "catalog.json").read_bytes())
    assert any(job["lane"] == "offline_patch" and worker.asset(ROOT, job["input"])
               for job in code_queue["tasks"])
    result = shell(plan, state)
    report = json.loads(result.stdout)
    assert result.returncode == 2 and report["status"] == "BLOCKED_OR_AWAITING_EVIDENCE"
    assert report["tasks"] == {"g2_held": "awaiting_authorization", "g3_independent": "passed"}
    assert report["dispatched"] == 1
    from selenium_pipeline.development_continuity_executor_v71 import SAFE_ACTIONS
    assert "offline_patch" not in SAFE_ACTIONS


def scope(tmp, *, lanes=("offline_patch", "offline_patch")):
    controller = object.__new__(dev.Supervisor)
    controller.root = ROOT
    controller.spec = {"head": dev.INITIAL_BASE}
    controller.state = tmp
    controller.proof = True
    controller.binary = Path("codex.exe")
    controller.tasks = {
        name: {"id": name, "lane": lane, "depends_on": [], "target": "target.py"}
        for name, lane in zip((TASK, "g3_followup"), lanes)
    }
    controller.identity = {"proof": True}
    controller.checkpoint = tmp / "checkpoint.json"
    controller.attempts = tmp / "a"
    return controller


def child_receipt(path, task_name, claim, *, reason, started=None):
    state = path / "a" / claim["token"]
    started = started or {"pid": os.getpid(), "epoch": int(time.time())}
    dev.save(state / "started.json", started)
    report = dict(binding=claim, task=task_name, started=started, status="quarantined",
                  reason=reason)
    if reason == "CODEX_USAGE_LIMIT":
        report["codex"] = {"provider_retry_after": 200000 + dev.MODEL_PERIOD * 3}
        dev.save(state / "model_launch.json", {"epoch": 200000})
    dev.save(state / "receipt.json", report)


def fault_child(mode, folder):
    lanes = ("codex", "offline_patch") if mode in {"inflight", "resume-inflight"} else ("offline_patch",) * 2
    controller = scope(Path(folder), lanes=lanes)
    dev.checkout = lambda *_: None
    if mode == "crash":
        def interrupt(*args, **kwargs):
            os._exit(86)
        dev.run_windows_job = interrupt
    else:
        original_job = dev.run_windows_job
        def launch(cmd, **kwargs):
            code = ("from tests.test_development_yoga6_dev_supervisor_v1 "
                    "import fault_worker; import sys; fault_worker(*sys.argv[1:])")
            args = [sys.executable, "-B", "-c", code, folder, cmd[-3], cmd[-2], mode]
            return original_job(args, **kwargs)
        dev.run_windows_job = launch
    print(json.dumps(controller.run(Path("manifest.json"), "manifest-sha")))


def fault_worker(folder, name, token, mode):
    state = Path(folder)
    row = dev.read(state / "checkpoint.json")["tasks"][name]
    claim = row["attempts"][-1]
    assert claim["token"] == token
    if mode == "inflight":
        attempt = state / "a" / token
        now = int(time.time())
        dev.save(attempt / "started.json", {"pid": os.getpid(), "epoch": now})
        dev.save(attempt / "model_launch.json", {"epoch": now})
        time.sleep(15)
        (attempt / "unexpected-surviving-worker").touch()
    child_receipt(state, name, claim, reason="INJECTED_LOCALLY_QUARANTINED")


@WINDOWS
def test_real_parent_death_after_claim_reuses_token_and_runs_independent_worker(tmp_path):
    driver = "from tests.test_development_yoga6_dev_supervisor_v1 import fault_child; import sys; fault_child(*sys.argv[1:])"
    def run(mode):
        return subprocess.run([sys.executable, "-B", "-c", driver, mode, str(tmp_path)],
                              cwd=ROOT, capture_output=True, text=True, timeout=35)
    killed = run("crash")
    assert killed.returncode == 86, killed.stderr
    original = dev.read(tmp_path / "checkpoint.json")["tasks"][TASK]["attempts"][0]["token"]
    assert not list(tmp_path.glob("a/*/started.json"))
    restart = run("resume")
    assert restart.returncode == 0, restart.stderr
    children = json.loads(restart.stdout)["dispatches"]
    assert [r["task"] for r in children] == [TASK, "g3_followup"]
    assert children[0]["claim"] == original
    assert [child["resumed"] for child in children] == [True, False]
    assert len({c["started"]["pid"] for c in children}) == 2
    assert len(list(tmp_path.glob("a/*/started.json"))) == 2
    assert json.loads(run("resume").stdout)["dispatches"] == []


@WINDOWS
def test_killed_controller_with_reserved_send_reconciles_and_runs_next_worker(tmp_path):
    driver = ("from tests.test_development_yoga6_dev_supervisor_v1 import fault_child; "
              "import sys; fault_child(*sys.argv[1:])")
    command = [sys.executable, "-B", "-c", driver]
    with subprocess.Popen([*command, "inflight", str(tmp_path)], cwd=ROOT,
                          stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as controller:
        try:
            deadline = time.monotonic() + 10
            launches = []
            while not launches and controller.poll() is None and time.monotonic() < deadline:
                launches = list(tmp_path.glob("a/*/model_launch.json"))
                time.sleep(0.05)
            assert len(launches) == 1
        finally:
            controller.kill()
            controller.wait(timeout=10)
    restart = subprocess.run([*command, "resume-inflight", str(tmp_path)], cwd=ROOT,
                             capture_output=True, text=True, timeout=20)
    assert restart.returncode == 0, restart.stderr
    result = json.loads(restart.stdout)
    assert result["reconciled"] == [{"task": TASK, "claim": launches[0].parent.name,
                                     "reason": "INTERRUPTED_WORKER_UNCERTAIN_NO_REPLAY"}]
    assert [row["task"] for row in result["dispatches"]] == ["g3_followup"]
    assert list(tmp_path.glob("a/*/model_launch.json")) == launches


def test_reconcile_completed_receipt_and_fan_out_without_replay(tmp_path, monkeypatch):
    controller = scope(tmp_path)
    monkeypatch.setattr(dev, "checkout", lambda *_: None)
    ledger = controller.load()
    claim = dict(token="a"*32, epoch=1, head=dev.INITIAL_BASE, manifest_sha256="manifest-sha")
    row = ledger["tasks"][TASK]
    row.update(status="running", attempts=[claim])
    dev.save(controller.checkpoint, ledger)
    child_receipt(tmp_path, TASK, claim, reason="NO_SOURCE_PROGRESS")
    dispatched = []
    def finish(command, **kwargs):
        name, token = command[-3:-1]
        dispatched.append(name)
        claim = dev.read(controller.checkpoint)["tasks"][name]["attempts"][-1]
        assert claim["token"] == token
        child_receipt(tmp_path, name, claim, reason="OTHER_LOCAL_FAILURE")
        return 2
    monkeypatch.setattr(dev, "run_windows_job", finish)
    report = controller.run(Path("manifest"), "manifest-sha")
    assert dispatched == ["g3_followup"]
    assert report["reconciled"] == [{"task": TASK, "claim": claim["token"],
                                    "reason": "NO_SOURCE_PROGRESS"}]
    assert report["tasks"][TASK]["reason"] == "NO_SOURCE_PROGRESS"
    assert controller.run(Path("manifest"), "manifest-sha")["dispatches"] == []


def test_corrupt_or_missing_journal_holds_original_claims(tmp_path, monkeypatch):
    controller = scope(tmp_path)
    monkeypatch.setattr(dev, "checkout", lambda *_: None)
    ledger = controller.load()
    dev.save(controller.checkpoint, ledger)
    controller.checkpoint.write_bytes(b'{"body":{"tasks":{}},"sha256":"corrupt"}')
    original = controller.checkpoint.read_bytes()
    with pytest.raises(ValueError, match="checksum"):
        controller.run(Path("manifest"), "manifest-sha")
    assert controller.checkpoint.read_bytes() == original
    controller.checkpoint.unlink()
    with pytest.raises(ValueError, match="Checkpoint missing"):
        controller.run(Path("manifest"), "manifest-sha")


def test_usage_limit_defers_and_caps_retry_while_independent_offline_job_runs(tmp_path, monkeypatch):
    controller = scope(tmp_path, lanes=("codex", "offline_patch"))
    monkeypatch.setattr(dev, "checkout", lambda *_: None)
    ticks = [200000]
    monkeypatch.setattr(dev.time, "time", lambda: ticks[0])
    history = []
    def dispatch(command, **kwargs):
        name, token = command[-3:-1]
        history.append(name)
        claim = dev.read(controller.checkpoint)["tasks"][name]["attempts"][-1]
        assert claim["token"] == token
        child_receipt(tmp_path, name, claim,
                      reason="CODEX_USAGE_LIMIT" if name == TASK else "NO_SOURCE_PROGRESS")
        return 2
    monkeypatch.setattr(dev, "run_windows_job", dispatch)
    result = controller.run(Path("manifest"), "manifest-sha")
    assert history == [TASK, "g3_followup"]
    assert result["next_task"]["retry_after"] == 200000 + dev.MODEL_PERIOD * 3
    ticks[0] += dev.MODEL_PERIOD
    assert controller.run(Path("manifest"), "manifest-sha")["dispatches"] == []
    ticks[0] = result["next_task"]["retry_after"] + 1
    result = controller.run(Path("manifest"), "manifest-sha")
    assert result["tasks"][TASK]["status"] == "quarantined"
    assert result["tasks"][TASK]["attempts"] == 2
    assert controller.run(Path("manifest"), "manifest-sha")["dispatches"] == []
    assert history == [TASK, "g3_followup", TASK]


def test_permission_denied_launch_quarantines_only_original_task(tmp_path, monkeypatch):
    controller = scope(tmp_path)
    monkeypatch.setattr(dev, "checkout", lambda *_: None)
    def denied(*args, **kwargs):
        raise PermissionError("read-only Git / DEV process unavailable")
    monkeypatch.setattr(dev, "run_windows_job", denied)
    result = controller.run(Path("manifest"), "manifest-sha")
    assert len(result["dispatches"]) == 2
    assert all(r["reason"].endswith("PermissionError") and r["attempts"] == 1
               for r in result["tasks"].values())
    assert result["student_publication_authorized"] is False
    assert result["academic_acceptance"] == "UNKNOWN"
    assert controller.run(Path("manifest"), "manifest-sha")["dispatches"] == []


def test_usage_parser_honors_retries_without_treating_model_text_as_provider_error():
    now = 1795953000
    session = '{"type":"thread.started","thread_id":"abc"}'
    success = '{"type":"turn.completed","usage":{"input_tokens":28,"output_tokens":8}}'
    text = '{"type":"item.completed","item":{"type":"agent_message","text":"rate limit"}}'
    quota = '{"type":"turn.failed","error":{"code":"usage_limit_reached","message":"Try again in 48 hours"}}'
    stats, final = worker.model_result("\n".join([session, success, text, quota]), "", 1, now)
    assert stats["session_id"] == "abc" and final == "rate limit"
    assert stats["reported_token_usage"] == [{"input_tokens": 28, "output_tokens": 8}]
    assert stats["provider_retry_after"] == now + 48 * 3600
    assert stats["cost"] is None and stats["provider_request_count"] is None
    assert "provider_retry_after" not in worker.model_result(text, "", 1, now)[0]
    assert "provider_retry_after" not in worker.model_result(quota, "", None, now)[0]


def test_model_environment_excludes_browser_provider_and_publishing_credentials(monkeypatch):
    for name in ("OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_APPLICATION_CREDENTIALS",
                 "GH_TOKEN", "HTTPS_PROXY", "GIT_CONFIG_COUNT", "PYTHONPATH", "CODEX_HOME"):
        monkeypatch.setenv(name, "fixture")
        assert name not in worker.clean_env()
    assert worker.MODEL == "gpt-6.2-sol"
    assert worker.EFFORT == "xhigh"


def test_codex_uses_token_profile_and_pinned_home(tmp_path, monkeypatch):
    sid = "S-1-5-21-42-1001"
    profile = tmp_path / "profile"
    home = profile / ".codex"
    home.mkdir(parents=True)
    # The sandbox may inject an unrelated USERPROFILE or CODEX_HOME.
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "other-user"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "other-codex"))
    monkeypatch.setattr(worker, "windows_profile", lambda actual: profile)
    monkeypatch.setattr(worker, "windows_user_sid", lambda: sid)
    with pytest.raises(ValueError, match="under the Windows token profile"):
        worker.codex_profile(sid)
    identity = {"owner_sid": sid, "profile": str(profile), "home": str(home)}
    env = worker.codex_env(identity)
    assert env["CODEX_HOME"] == str(home)
    assert env["HOME"] == env["USERPROFILE"] == str(profile)
    monkeypatch.setattr(worker, "windows_user_sid", lambda: "S-1-5-21-42-1002")
    with pytest.raises(ValueError, match="SID differs"):
        worker.codex_env(identity)


def installed_codex():
    if binary := os.environ.get("YOGA6_DEV_TEST_CODEX"):
        path = Path(binary)
        assert path.is_absolute() and path.name.casefold() == "codex.exe" and path.is_file()
        return path
    launcher = shutil.which("codex.cmd")
    if launcher:
        vendor = Path(launcher).parent / "node_modules/@openai/codex/node_modules/@openai"
        variants = list(vendor.glob("codex-win32-*/vendor/*/bin/codex.exe"))
        if len(variants) == 1:
            return variants[0]
    pytest.skip("Native Codex npm installation is unavailable")


def test_installer_revalidates_task_scheduler_normalized_logon_sid():
    installer = (ROOT / "scripts/Install-Yoga6DevSupervisor.ps1").read_text("utf8")
    assert "$logonOwner = $logon.UserId" in installer
    assert "([Security.Principal.NTAccount]::new($logonOwner)).Translate(" in installer
    assert "$logonOwner -ine $sid" in installer
    assert "$logon.UserId -ine $sid" not in installer


def test_installer_runs_native_codex_regression_outside_windows_temp():
    installer = (ROOT / "scripts/Install-Yoga6DevSupervisor.ps1").read_text("utf8")
    assert 'Join-Path $state "installer-pytest"' in installer
    assert '-p no:cacheprovider --basetemp $pytestBase' in installer


@WINDOWS
def test_native_codex_bootstraps_with_explicit_home_and_closed_stdin(tmp_path, monkeypatch):
    binary = installed_codex()
    assert worker.windows_user_sid().startswith("S-1-")
    home = tmp_path / "empty-codex-home"
    home.mkdir()
    env = {**worker.clean_env(), "CODEX_HOME": str(home)}
    original_run = subprocess.run
    calls = []

    def verify(command, **kwargs):
        assert kwargs["stdin"] is subprocess.DEVNULL
        assert kwargs["env"]["CODEX_HOME"] == str(home)
        calls.append(command[-1])
        return original_run(command, **kwargs)

    monkeypatch.setattr(worker.subprocess, "run", verify)
    report = worker.probe_codex(binary, tmp_path, env, "file")
    assert calls == ["--version", "status"]
    assert report["status"] == "Not logged in" and report["exit_code"] == 1
    assert report["version"] == worker.CODEX_VERSION
    assert not (home / "auth.json").exists()


def test_probe_accepts_only_exact_successful_chatgpt_status(tmp_path, monkeypatch):
    def fake_run(command, **kwargs):
        if command[-1] == "--version":
            return subprocess.CompletedProcess(command, 0, worker.CODEX_VERSION.encode(), b"")
        return subprocess.CompletedProcess(command, *response)

    monkeypatch.setattr(worker.subprocess, "run", fake_run)
    response = [0, b"", b"Logged in using ChatGPT\r\n"]
    assert worker.probe_codex(Path("codex.exe"), tmp_path, {}, "file")["status"] == "CHATGPT_AUTHENTICATED"
    for response in ([0, b"", b"API key configured"], [1, b"", b"Logged in using ChatGPT"],
                     [0, b"", b"Example: Logged in using ChatGPT"]):
        assert worker.probe_codex(Path("codex.exe"), tmp_path, {}, "file")["status"] != "CHATGPT_AUTHENTICATED"


@WINDOWS
@pytest.mark.parametrize("fault", ["http_503", "truncated_stream"])
def test_native_codex_sends_once_against_loopback_fault(tmp_path, fault):
    binary = installed_codex()
    home = tmp_path / "no-credentials"
    home.mkdir()
    catalog_path = worker.write_model_catalog(binary, tmp_path)
    schema = tmp_path / "schema.json"
    schema.write_text('{"type":"object","properties":{"source":{"type":"string"}},'
                      '"required":["source"],"additionalProperties":false}', "utf8")
    requests = []

    class FaultServer(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_error(404)

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, payload, self.headers.get("Authorization")))
            if fault == "http_503":
                self.send_response(503)
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(b'data: {"type":"response.created","response":{"id":"local"}}\n\n')

    with ThreadingHTTPServer(("127.0.0.1", 0), FaultServer) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            endpoint = f"http://127.0.0.1:{server.server_port}"
            command = worker.model_command(binary, schema, "file", catalog_path)
            # The test process has an empty auth store and uses only loopback URLs.
            command[command.index(worker.CODEX_PROVIDER)] = worker.CODEX_PROVIDER.replace(
                "https://chatgpt.com/backend-api/codex", endpoint).replace(
                "requires_openai_auth=true", "requires_openai_auth=false")
            command[command.index('chatgpt_base_url="https://chatgpt.com/backend-api/"')] = (
                f'chatgpt_base_url="{endpoint}/"')
            result, stdout, _ = worker.capture(command, tmp_path, tmp_path, fault, timeout=20,
                                               prompt=b"Loopback test prompt only",
                                               env={**worker.clean_env(), "CODEX_HOME": str(home)})
        finally:
            server.shutdown()
            thread.join()
    assert result["exit_code"] == 1 and '"type":"turn.failed"' in stdout, stdout
    assert len(requests) == 1
    path, payload, authorization = requests[0]
    assert path == "/responses" and authorization is None
    assert payload["model"] == worker.MODEL and payload["reasoning"]["effort"] == worker.EFFORT
    assert not payload.get("tools") and payload.get("service_tier") in {None, "default"}
    published_tools = [(tool.get("name", tool.get("type")),
                        [nested.get("name", nested.get("type")) for nested in tool.get("tools", [])])
                       for item in payload["input"] if item.get("type") == "additional_tools"
                       for tool in item["tools"]]
    assert not published_tools, published_tools


def test_coded_response_uses_closed_stdin_and_admits_only_reviewed_source(tmp_path, monkeypatch):
    roadmap = json.loads((ROOT / worker.ASSETS / "catalog.json").read_bytes())
    job = roadmap["tasks"][2]
    target = tmp_path / "timing.py"
    original = (ROOT / job["target"]).read_text("utf8")
    target.write_text(original, "utf8")
    proposed = original.replace("prev_end_ms = end_ms",
                                "prev_end_ms = max(end_ms, prev_end_ms or 0)")
    calls, reservations = [], []

    def fake_transport(command, cwd, output, stem, *, timeout, prompt=None, env=None):
        calls.append((command, prompt))
        assert isinstance(timeout, int) and timeout <= 150
        result = {"exit_code": 0, "oversized_output": False, "timed_out": False}
        events = [{"type": "thread.started", "thread_id": "test-session"},
                  {"type": "item.completed", "item": {"type": "agent_message",
                   "text": json.dumps({"source": proposed})}}]
        return result, "\n".join(json.dumps(e) for e in events), ""

    monkeypatch.setattr(worker, "capture", fake_transport)
    monkeypatch.setattr(worker, "codex_env", lambda identity: {})
    monkeypatch.setattr(worker, "probe_codex", lambda *args: {"status": "CHATGPT_AUTHENTICATED"})
    catalog_path = tmp_path / "model-catalog.json"
    catalog_path.write_text("{}", "utf8")
    monkeypatch.setattr(worker, "write_model_catalog", lambda *args: catalog_path)
    report = {}
    identity = {"path": "codex.exe", "auth_store": "file"}
    assert worker.author(identity, ROOT, job, target, worker.asset(ROOT, job["test"]),
                         tmp_path, report, reservations.append) is None
    assert len(reservations) == len(calls) == 1
    command, prompt = calls[0]
    assert command[-1] == "-" and isinstance(prompt, bytes)
    assert command[command.index("-m") + 1] == "gpt-6.2-sol"
    assert 'model_reasoning_effort="xhigh"' in command and "read-only" in command
    assert "request_max_retries=0, stream_max_retries=0, supports_websockets=false" in worker.CODEX_PROVIDER
    assert report["codex"]["session_id"] == "test-session"
    assert target.read_text("utf8") == proposed


def test_reserved_send_is_never_replayed_and_holds_other_model_tasks(tmp_path, monkeypatch):
    controller = scope(tmp_path, lanes=("codex", "codex"))
    monkeypatch.setattr(dev, "checkout", lambda *_: None)
    ledger = controller.load()
    now = int(time.time())
    claim = dict(token="a" * 32, epoch=now - 180, head=dev.INITIAL_BASE, manifest_sha256="manifest-sha")
    ledger["tasks"][TASK].update(status="running", attempts=[claim])
    dev.save(controller.checkpoint, ledger)
    attempt = controller.attempt_dir(claim)
    dev.save(attempt / "started.json", {"pid": 123, "epoch": now - 175})
    dev.save(attempt / "model_launch.json", {"epoch": now - 30})
    monkeypatch.setattr(dev, "run_windows_job", lambda *a, **kw: pytest.fail("Repeated model launch"))
    report = controller.run(Path("manifest"), "manifest-sha")
    assert report["tasks"][TASK]["reason"] == "INTERRUPTED_WORKER_UNCERTAIN_NO_REPLAY"
    assert report["next_task"]["retry_after"] == now - 30 + dev.MODEL_PERIOD
    assert report["dispatches"] == []
    assert controller.run(Path("manifest"), "manifest-sha")["dispatches"] == []


@WINDOWS
def test_source_guard_rejects_other_branch_and_exact_sha(monkeypatch, tmp_path):
    root = tmp_path / "supervisor-dev"
    root.mkdir()
    monkeypatch.setattr(dev.socket, "gethostname", lambda: "yoga6")
    branch = ["main"]
    def git_output(where, *args):
        responses = {("rev-parse", "HEAD"): dev.INITIAL_BASE,
                     ("symbolic-ref", "--short", "HEAD"): branch[0],
                     ("rev-parse", "--show-toplevel"): str(root),
                     ("rev-parse", "--absolute-git-dir"): str(root / ".git")}
        return responses[args].encode()
    monkeypatch.setattr(dev, "git", git_output)
    with pytest.raises(ValueError, match="branch or commit"):
        dev.checkout(root, dev.INITIAL_BASE)
    branch[0] = dev.BRANCH
    with pytest.raises(ValueError, match="branch or commit"):
        dev.checkout(root, "0" * 40)


@WINDOWS
def test_windows_job_cancels_its_own_descendants_and_refuses_concurrent_owner(tmp_path):
    marker = tmp_path / "late.txt"
    began = tmp_path / "child-alive.txt"
    program = ("import subprocess,sys,time; "
               "subprocess.Popen([sys.executable,'-c',sys.argv[1],sys.argv[2]]); "
               "time.sleep(20)")
    descendant = ("from pathlib import Path; import sys,time; "
                  "Path(sys.argv[1]).with_name('child-alive.txt').touch(); time.sleep(3.0); "
                  "Path(sys.argv[1]).write_text('escaped')")
    with dev._exclusive(tmp_path):
        with pytest.raises(RuntimeError, match="already running"):
            with dev._exclusive(tmp_path):
                pytest.fail("a duplicate owner acquired the same lock")
        with pytest.raises(subprocess.TimeoutExpired):
            dev.run_windows_job([sys.executable, "-c", program, descendant, str(marker)],
                                cwd=tmp_path, env=worker.clean_env(), timeout=1.5,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert began.exists()
    time.sleep(2.0)
    assert not marker.exists()
