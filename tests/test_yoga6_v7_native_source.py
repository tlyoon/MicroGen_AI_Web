"""Exercise the native checkout guard with real Windows Git index flags."""

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys

import pytest

from test_development_academic_handoff_v6 import git

LAUNCHER = Path(__file__).resolve().parents[1] / "scripts" / "Invoke-Yoga6LongHorizonDEVV7.ps1"


def test_successor_manifest_runs_offline_controller_and_holds_wrong_branch(tmp_path):
    from selenium_pipeline import development_continuity_executor_v71 as offline
    from selenium_pipeline import development_yoga6_longhorizon_v7 as v7

    repo = LAUNCHER.parents[1]
    branch = git(repo, "branch", "--show-current")
    if os.name != "nt" or socket.gethostname().upper() != "YOGA6" or not v7.SUCCESSOR_BRANCH.fullmatch(branch):
        pytest.skip("physical Windows YOGA6 continuation checkout required")
    manifest, state = tmp_path / "manifest.json", tmp_path / "s"
    body = v7.build_manifest(repo, state, quota=0)
    assert body["branch"] == branch

    def run(spec):
        offline._atomic_json(manifest, spec)
        result = subprocess.run([sys.executable, "-B", "-s", "-m", v7.__name__,
                                 "--manifest", str(manifest), "--sha256", offline._sha(manifest)],
                                cwd=repo, capture_output=True, text=True, timeout=40)
        return result.returncode, json.loads(result.stdout)

    code, invalid = run({**body, "branch": "main"})
    assert code == 2 and "Unsupported Yoga6 continuation branch" in invalid["reason"]
    other_branch = "work/yoga6-outcome-longhorizon-v999"
    if other_branch == branch:
        other_branch = "work/yoga6-outcome-longhorizon-v998"
    code, wrong = run({**body, "branch": other_branch})
    assert code == 2 and "Unexpected checkout or branch" in wrong["reason"]
    assert not state.exists()
    code, admitted = run(body)
    assert code == 3 and admitted["identity"]["branch"] == branch
    assert admitted["status"] == "EXACT_LANE_HOLDS"
    assert admitted["claims"] == {} and admitted["model"]["launches"] == 0
    assert admitted["academic_acceptance"] == {"G2": "UNKNOWN", "G3": "UNKNOWN"}
    checkpoint = state / v7.CHECKPOINT
    verified = checkpoint.read_bytes()
    code, restarted = run(body)
    assert code == 3 and restarted["claims"] == {} and checkpoint.read_bytes() == verified


@pytest.fixture
def native_checkout(tmp_path):
    if os.name != "nt" or socket.gethostname().upper() != "YOGA6":
        pytest.skip("physical Windows YOGA6 required")
    git(tmp_path, "init")
    module = tmp_path / "module.py"
    module.write_text("# original source\n", encoding="utf8")
    (tmp_path / ".gitignore").write_text("local/\n__pycache__/\n", encoding="utf8")
    git(tmp_path, "add", module.name, ".gitignore")
    git(tmp_path, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "-c", "commit.gpgsign=false", "commit", "-m", "Signed source fixture")

    def preflight():
        # Load only the checkout guard. The launcher itself needs owner signing.
        script = """
$ErrorActionPreference = 'Stop'
$tokens = $null
$errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile(
    $env:YOGA6_TEST_LAUNCHER, [ref]$tokens, [ref]$errors)
if ($errors) { throw 'Invalid launcher syntax' }
$guard = $ast.Find({
    param($node)
    $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
        $node.Name -ceq 'Assert-DevCheckoutIndex'
}, $false)
if (!$guard) { throw 'Missing native checkout index guard' }
. ([ScriptBlock]::Create($guard.Extent.Text))
Assert-DevCheckoutIndex $env:YOGA6_TEST_GIT @('-C', $env:YOGA6_TEST_REPO)
"""
        return subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                              env={**os.environ, "YOGA6_TEST_LAUNCHER": str(LAUNCHER),
                                   "YOGA6_TEST_GIT": shutil.which("git"), "YOGA6_TEST_REPO": str(tmp_path)},
                               # Preserve the safety verdict, but allow bounded Git/PowerShell
                               # startup under the full 300-test Windows workload.
                               text=True, capture_output=True, timeout=120)

    return tmp_path, module, preflight


@pytest.mark.parametrize("flag", ["assume-unchanged", "skip-worktree"])
def test_native_preflight_rejects_index_flags_that_hide_source_changes(native_checkout, flag):
    repo, module, preflight = native_checkout
    git(repo, "update-index", "--" + flag, module.name)
    module.write_text("# changed source\n", encoding="utf8")
    assert git(repo, "status", "--porcelain=v1") == ""
    held = preflight()
    assert held.returncode == 1 and "DEV Git index can hide checkout changes" in held.stderr, held.stderr

    git(repo, "update-index", "--no-" + flag, module.name)
    assert git(repo, "status", "--porcelain=v1") == "M module.py"
    valid = preflight()
    assert valid.returncode == 0, valid.stderr


def test_native_preflight_checks_enabled_worktree_local_config(native_checkout):
    repo, _, preflight = native_checkout
    git(repo, "config", "--local", "extensions.worktreeConfig", "true")
    git(repo, "config", "--worktree", "core.autocrlf", "true")
    valid = preflight()
    assert valid.returncode == 0, valid.stderr

    git(repo, "config", "--worktree", "core.checkStat", "minimal")
    held = preflight()
    assert held.returncode == 1 and "DEV Git checkout configuration requires review" in held.stderr, held.stderr


def test_native_preflight_holds_git_worktree_redirection(native_checkout):
    repo, module, preflight = native_checkout
    other = repo.with_name(repo.name + "-redirected")
    other.mkdir()
    shutil.copyfile(module, other / module.name)
    shutil.copyfile(repo / ".gitignore", other / ".gitignore")
    git(repo, "config", "--local", "core.worktree", str(other))
    module.write_text("# changed original checkout\n", encoding="utf8")
    assert git(repo, "status", "--porcelain=v1") == ""
    held = preflight()
    assert held.returncode == 1 and "DEV Git checkout configuration requires review" in held.stderr, held.stderr

    git(repo, "config", "--local", "--unset", "core.worktree")
    assert preflight().returncode == 0
    assert git(repo, "status", "--porcelain=v1") == "M module.py"


@pytest.mark.parametrize("filename", ["module.PY", "compiled.pyd", "conftest.py", "pytest.ini"])
def test_native_preflight_rejects_ignored_executable_inputs(native_checkout, filename):
    repo, _, preflight = native_checkout
    extra = repo / "local"
    extra.mkdir()
    (extra / "notes.txt").touch()
    # Diagnostic data remains admissible. Python's ordinary cache is
    # redirected to a fresh path by the native launcher.
    cache = repo / "__pycache__"
    cache.mkdir()
    (cache / "module.cpython-312.pyc").touch()
    assert preflight().returncode == 0

    (extra / filename).touch()
    assert git(repo, "status", "--porcelain=v1", "--untracked-files=all") == ""
    held = preflight()
    assert held.returncode == 1 and "Untracked DEV executable inputs" in held.stderr, held.stderr


@pytest.mark.parametrize("key,value", [
    ("core.fsmonitor", "false"),
    ("filter.fixture.required", "false"),
    ("include.path", "unused-fixture.cfg"),
    ("includeIf.onbranch:unused.path", "unused-fixture.cfg"),
])
def test_native_preflight_holds_local_config_that_can_alter_git_checks(native_checkout, key, value):
    repo, _, preflight = native_checkout
    git(repo, "config", "--local", key, value)
    held = preflight()
    assert held.returncode == 1 and "DEV Git checkout configuration requires review" in held.stderr, held.stderr

    git(repo, "config", "--local", "--unset", key)
    git(repo, "config", "--local", "core.autocrlf", "true")
    valid = preflight()
    assert valid.returncode == 0, valid.stderr
