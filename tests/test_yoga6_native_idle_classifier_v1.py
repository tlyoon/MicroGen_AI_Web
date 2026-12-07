"""Independently exercise the exact Windows idle gate, not a duplicated predicate.

Both persistent Codex app-server daemons and enabled legacy PR725 cutover task
were observed on Yoga6 during the 2026-12-07 predeployment audit. The stable
native bootstrap must not confuse infrastructure with a real code-writing
worker, and must detect the obsolete active watcher.
"""
from __future__ import annotations

import os
import subprocess

import pytest

from scripts import yoga6_native_reconcile_v1 as native


FIXTURE = r"""
$ErrorActionPreference='Stop'
function Get-ScheduledTask {
    param([string]$TaskPath,[string]$TaskName)
    if ($TaskName) {
        return [pscustomobject]@{
          TaskName=$TaskName;Settings=[pscustomobject]@{Enabled=$false};Actions=@()
        }
    }
    if ($env:FIXTURE_WATCHER -eq 'yes') {
        return [pscustomobject]@{
          TaskName='MicroGen_AI_Web_Yoga6_PR725_PostMerge_AutoCutover'
          Settings=[pscustomobject]@{Enabled=$true}
          Actions=@([pscustomobject]@{Arguments='-File Run-PR725-PostMerge-Guard.ps1'})
        }
    }
    return @()
}
function Get-CimInstance {
    param([string]$ClassName)
    $rows=@([pscustomobject]@{
      ProcessId=201;Name='codex.exe'
      CommandLine='C:\.codex\packages\app-server-daemon\codex.exe app-server --daemon'
    })
    if ($env:FIXTURE_WORKER -eq 'yes') {
        $rows += [pscustomobject]@{
          ProcessId=202;Name='codex.exe';CommandLine='C:\npm\codex.exe exec -m gpt-6.2-sol'
        }
    }
    return $rows
}
"""


@pytest.mark.parametrize(("worker", "watcher", "expected"), [
    ("no", "no", "IDLE"),
    ("yes", "no", "ACTIVE"),
    ("no", "yes", "LEGACY_WATCHER_ENABLED"),
])
def test_windows_idle_gate_recognizes_actual_worker_and_obsolete_task(
        monkeypatch, worker, watcher, expected):
    captured = []
    monkeypatch.setattr(native, "run_ps", lambda script: captured.append(script) or "IDLE")
    native.require_idle()
    assert len(captured) == 1
    env = os.environ.copy()
    env.update(FIXTURE_WORKER=worker, FIXTURE_WATCHER=watcher)
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
         FIXTURE + "\n" + captured[0]],
        capture_output=True, text=True, timeout=35, env=env, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == expected
