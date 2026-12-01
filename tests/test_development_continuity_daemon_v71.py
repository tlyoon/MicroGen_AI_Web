"""Live on-demand persistence, heartbeat, and process ownership tests."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from selenium_pipeline.development_continuity_daemon_v71 import _read_heartbeat

ROOT=Path(__file__).resolve().parents[1]
MODULE="selenium_pipeline.development_continuity_daemon_v71"


def _source(tmp):
    f=tmp/"known.pdf"
    f.write_bytes(b"immutable offline source witness")
    return f


def _plan(tmp,*,authorized=True):
    f=_source(tmp)
    obj={
      "schema_version":1,"project":"MicroGen_AI_Web",
      "tasks":[{
          "id":"first","workstream":"figures",
          "action":"verify_file_sha256",
          "params":{"path":str(f),"sha256":hashlib.sha256(f.read_bytes()).hexdigest()},
          "depends_on":[],"max_attempts":1,"authorized":authorized,
      }]
    }
    plan=tmp/"plan.json"
    plan.write_text(json.dumps(obj),encoding="utf8")
    return plan,tmp/"state"


def _command(plan,state,*,cycles=2,poll=1):
    return [sys.executable,"-m",MODULE,
        "--plan",str(plan),"--state-dir",str(state),
        "--repo-root",str(ROOT),"--poll-seconds",str(poll),
        "--heartbeat-seconds","0.5","--max-cycles",str(cycles)]


def _state(path):
    return json.loads((path/"state.json").read_text(encoding="utf8"))


def _heartbeat(path):
    return _read_heartbeat(path / "daemon_heartbeat.json")


def _wait_for_heartbeat(path):
    for _ in range(100):
        if (path/"daemon_heartbeat.json").is_file():
            return _heartbeat(path)
        time.sleep(.05)
    raise AssertionError("Real daemon did not start or persist heartbeat")


def test_daemon_runs_multiple_real_cycles_without_duplicate_child(tmp_path):
    plan,state=_plan(tmp_path)
    r=subprocess.run(_command(plan,state,cycles=2),cwd=ROOT,
                     capture_output=True,text=True,timeout=60)
    assert r.returncode==0,r.stderr
    h=_heartbeat(state)
    s=_state(state)
    assert h["status"]=="STOPPED"
    assert h["running"] is False
    assert h["cycles"]==2
    assert h["provider_sends"]==0
    assert h["student_publication_authorized"] is False
    assert s["project_complete"]
    starts=[x for x in s["events"] if x["event"]=="worker_started"]
    assert len(starts)==1


@pytest.mark.skipif(os.name != "nt", reason="Windows heartbeat sharing semantics")
def test_windows_reader_does_not_stop_live_heartbeat(tmp_path):
    plan, state = _plan(tmp_path)
    process = subprocess.Popen(_command(plan, state, cycles=0), cwd=ROOT,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        original = _wait_for_heartbeat(state)
        with (state / "daemon_heartbeat.json").open("rb") as reader:
            assert json.load(reader)["owner_pid"] == process.pid
            time.sleep(0.8)
        if process.poll() is not None:
            _, stderr = process.communicate(timeout=5)
            pytest.fail(stderr.decode(errors="replace"))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            resumed = _heartbeat(state)
            if resumed["cycles"] >= 2:
                break
            time.sleep(0.1)
        assert resumed["cycles"] >= 2 and resumed["run_id"] == original["run_id"]
        assert process.poll() is None and resumed["running"] is True
        assert sum(e["event"] == "worker_started" for e in _state(state)["events"]) == 1
    finally:
        process.kill()
        process.communicate(timeout=10)


@pytest.mark.skipif(os.name != "nt", reason="Windows heartbeat sharing semantics")
def test_sustained_windows_heartbeat_failure_keeps_original_bytes(tmp_path, monkeypatch):
    from selenium_pipeline import development_continuity_daemon_v71 as daemon

    path = tmp_path / "daemon_heartbeat.json"
    path.write_bytes(b"original heartbeat")
    writes = []

    def block(target, payload):
        writes.append((target, payload))
        raise PermissionError(13, "Access denied", str(target), 5)

    delays = []
    monkeypatch.setattr(daemon, "_atomic_json", block)
    monkeypatch.setattr(daemon.time, "sleep", delays.append)
    snapshot = {"status": "RUNNING"}
    with pytest.raises(PermissionError):
        daemon._write_heartbeat(path, snapshot)
    assert writes == [(path, snapshot)] * 6 and sum(delays) == pytest.approx(1.25)
    assert path.read_bytes() == b"original heartbeat"


@pytest.mark.skipif(os.name != "nt", reason="Windows heartbeat sharing semantics")
def test_windows_attestation_recovers_heartbeat_read_contention(tmp_path, monkeypatch):
    import ctypes
    from ctypes import wintypes
    from selenium_pipeline import development_continuity_daemon_v71 as daemon

    _, state = _plan(tmp_path)
    state.mkdir()
    heartbeat = state / "daemon_heartbeat.json"
    heartbeat.write_text(json.dumps({
        "schema_version": 1, "owner_pid": os.getpid(), "run_id": "original-owner",
        "heartbeat_utc": daemon._now(), "running": True, "provider_sends": 0,
        "student_publication_authorized": False,
    }), encoding="utf8")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                   wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD,
                                   wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.CreateFileW(str(heartbeat), 0x80000000, 0, None, 3, 0, None)
    assert handle != ctypes.c_void_p(-1).value

    def release_after_denial(delay):
        nonlocal handle
        assert delay > 0 and handle is not None
        assert kernel.CloseHandle(handle)
        handle = None

    queries = []

    def observe_process(command, **kwargs):
        queries.append(command)
        return subprocess.CompletedProcess(command, 0, MODULE, "")

    monkeypatch.setattr(daemon.time, "sleep", release_after_denial)
    monkeypatch.setattr(daemon.subprocess, "run", observe_process)
    try:
        with pytest.raises(PermissionError):
            heartbeat.read_bytes()
        observed = daemon.attest_live_daemon(state_dir=state)
        assert observed["running_verified"] and observed["run_id"] == "original-owner"
        assert len(queries) == 1
    finally:
        if handle is not None:
            kernel.CloseHandle(handle)


@pytest.mark.skipif(os.name != "nt", reason="Windows heartbeat sharing semantics")
def test_sustained_heartbeat_read_denial_never_attests_owner(tmp_path, monkeypatch):
    from selenium_pipeline import development_continuity_daemon_v71 as daemon

    _, state = _plan(tmp_path)
    state.mkdir()
    heartbeat = state / "daemon_heartbeat.json"
    heartbeat.write_bytes(b"original heartbeat")

    def deny_read(path):
        raise PermissionError(13, "Sharing violation", str(path), 32)

    def reject_process_query(*args, **kwargs):
        pytest.fail("Unverifiable heartbeat must not reach process attestation")

    delays = []
    monkeypatch.setattr(daemon, "_read_json", deny_read)
    monkeypatch.setattr(daemon.time, "sleep", delays.append)
    monkeypatch.setattr(daemon.subprocess, "run", reject_process_query)
    assert daemon.attest_live_daemon(state_dir=state)["running_verified"] is False
    assert len(delays) == 4 and sum(delays) == pytest.approx(0.375)
    assert heartbeat.read_bytes() == b"original heartbeat"


def test_killed_daemon_restart_uses_previous_receipt_and_new_owner(tmp_path):
    plan,state=_plan(tmp_path)
    first=subprocess.Popen(_command(plan,state,cycles=0),cwd=ROOT,
                            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        old=_wait_for_heartbeat(state)
        assert old["owner_pid"]==first.pid
        assert old["running"]
        from selenium_pipeline.development_continuity_daemon_v71 import attest_live_daemon
        # On a newly started Windows process, the heartbeat file may be
        # committed before Win32_Process CIM enumerates its command line.
        # Do not loosen production attestation; observe the exact same
        # process for a bounded time until the OS verifies the owner.
        observed={"status":"OFFLINE_OR_UNVERIFIED","running_verified":False}
        for _ in range(30):
            observed=attest_live_daemon(state_dir=state)
            if observed["running_verified"]:
                break
            assert first.poll() is None,"Original daemon exited before ownership attestation"
            time.sleep(.2)
        assert observed["running_verified"],observed
        assert observed["owner_pid"]==first.pid
        assert observed["code_authoring_executor"] is False
        for _ in range(100):
            if (state/"state.json").is_file() and _state(state)["project_complete"]:
                break
            time.sleep(.05)
        assert _state(state)["project_complete"]
    finally:
        first.kill()
        first.wait(timeout=10)
    assert not attest_live_daemon(state_dir=state)["running_verified"]
    resumed=subprocess.run(_command(plan,state,cycles=2),cwd=ROOT,
                          capture_output=True,text=True,timeout=60)
    assert resumed.returncode==0,resumed.stderr
    new=_heartbeat(state)
    assert new["owner_pid"]!=old["owner_pid"]
    assert new["run_id"]!=old["run_id"]
    assert new["running"] is False
    assert new["status"]=="STOPPED"
    starts=[x for x in _state(state)["events"] if x["event"]=="worker_started"]
    assert len(starts)==1,"Orphaned original task was started again"


def test_second_concurrent_daemon_denied_by_os_lock(tmp_path):
    plan,state=_plan(tmp_path)
    first=subprocess.Popen(_command(plan,state,cycles=0),cwd=ROOT,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        _wait_for_heartbeat(state)
        other=subprocess.run(_command(plan,state,cycles=1),cwd=ROOT,
                             capture_output=True,text=True,timeout=30)
        assert other.returncode!=0
        assert "already owns this roadmap" in other.stderr
    finally:
        first.kill()
        first.wait(timeout=10)


def test_persistent_cycles_never_execute_unauthorized_release(tmp_path):
    plan,state=_plan(tmp_path,authorized=False)
    r=subprocess.run(_command(plan,state,cycles=2),cwd=ROOT,
                     capture_output=True,text=True,timeout=60)
    assert r.returncode==0,r.stderr
    s=_state(state)
    assert not s["project_complete"]
    assert s["tasks"]["first"]["status"]=="awaiting_authorization"
    assert not [x for x in s["events"] if x["event"]=="worker_started"]
    assert _heartbeat(state)["status"]=="STOPPED"


def test_forged_or_missing_heartbeat_does_not_look_like_running_daemon(tmp_path):
    from selenium_pipeline.development_continuity_daemon_v71 import attest_live_daemon
    _,state=_plan(tmp_path)
    assert not attest_live_daemon(state_dir=state)["running_verified"]
    state.mkdir()
    file=state/"daemon_heartbeat.json"
    file.write_text('{"running":true,"owner_pid":999999,"heartbeat_utc":"2099-01-01"}')
    assert not attest_live_daemon(state_dir=state)["running_verified"]
    file.write_text('{"malformed":',encoding="utf8")
    assert not attest_live_daemon(state_dir=state)["running_verified"]
