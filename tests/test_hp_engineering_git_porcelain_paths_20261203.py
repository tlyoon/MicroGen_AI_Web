"""Guard significant first status column in machine-readable Git paths.

Regression: HP long-horizon supervisor's general .strip() in must()
previously dropped a leading space from ' M selenium_pipeline/...'.
changed_files then reported 'elenium_pipeline/...' outside the allowed
source/test paths and rejected all real Codex repairs before testing.
"""
from __future__ import annotations

from pathlib import Path
import subprocess

import pytest

from selenium_pipeline import hp_unattended_engineering_v1 as engine


def _git(repo:Path,*args)->str:
    done=subprocess.run(["git","-C",str(repo),*args],
                        capture_output=True,text=True,encoding="utf-8",
                        errors="replace",check=False,timeout=25)
    assert done.returncode==0,done.stderr
    return done.stdout


def _real_repository(tmp_path):
    repo=tmp_path/"original_repo"
    repo.mkdir()
    _git(repo,"init")
    _git(repo,"config","user.name","HP Source Repair Test")
    _git(repo,"config","user.email","test@example.invalid")
    (repo/"selenium_pipeline").mkdir()
    (repo/"tests").mkdir()
    original=repo/"selenium_pipeline"/"layout.py"
    original.write_text("MIN_FIGURE_SCALE=1.0\n",encoding="utf8")
    _git(repo,"add","selenium_pipeline/layout.py")
    _git(repo,"commit","-m","original source guard")
    return repo,original


def test_real_git_worktree_changed_files_preserves_leading_space_status(tmp_path):
    repo,original=_real_repository(tmp_path)
    original.write_text("MIN_FIGURE_SCALE=1.1\n",encoding="utf8")
    new_test=repo/"tests"/"test_layout_source.py"
    new_test.write_text("def test_original_layout(): assert True\n",encoding="utf8")
    raw=_git(repo,"status","--porcelain","--untracked-files=all")
    assert raw.startswith(" M selenium_pipeline/layout.py\n")
    assert "?? tests/test_layout_source.py" in raw
    changed=engine.changed_files(repo)
    assert changed==["selenium_pipeline/layout.py","tests/test_layout_source.py"]
    assert _git(repo,"status","--porcelain","--untracked-files=all")==raw


def test_real_git_worktree_staged_modification_still_keeps_status_path(tmp_path):
    repo,original=_real_repository(tmp_path)
    original.write_text("MIN_FIGURE_SCALE=1.1\n",encoding="utf8")
    (repo/"tests"/"test_layout_source.py").write_text(
        "def test_original_layout(): assert True\n",encoding="utf8")
    _git(repo,"add","selenium_pipeline/layout.py")
    assert _git(repo,"status","--porcelain").startswith("M  selenium_pipeline/layout.py")
    changed=engine.changed_files(repo)
    assert changed==["selenium_pipeline/layout.py","tests/test_layout_source.py"]


def test_must_preserves_machine_readable_first_column(monkeypatch):
    captured=" M selenium_pipeline/layout.py\r\n?? tests/test_layout_source.py\r\n"
    class Result:
        returncode=0
        stdout=captured
    monkeypatch.setattr(engine,"process",lambda *a,**k:Result())
    assert engine.must(["git","status","--porcelain"])==captured.rstrip("\r\n")


def test_original_worktree_delete_remains_blocked(tmp_path):
    repo,original=_real_repository(tmp_path)
    original.unlink()
    (repo/"tests"/"test_layout_source.py").write_text("def test_example(): pass\n")
    with pytest.raises(RuntimeError,match="may not remove or rename"):
        engine.changed_files(repo)


def test_original_worktree_unsafe_file_path_still_fails(tmp_path):
    repo,original=_real_repository(tmp_path)
    (repo/"original_textbook.pdf").write_bytes(b"Untrusted new PDF")
    with pytest.raises(RuntimeError,match="outside permitted"):
        engine.changed_files(repo)
