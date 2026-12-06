"""Historical blocked WAV result + adversarial and future MP4 replay."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from selenium_pipeline import development_yoga6_postworker_v1 as postworker
from selenium_pipeline import development_g3_bounded_pytest_ast_v2 as relaxed
from selenium_pipeline.development_g3_reviewed_test_ast_v1 import approved_profile
from selenium_pipeline.development_five_gates_v1 import ContinuityHold

ROOT = Path(__file__).resolve().parents[1]
CATALOG = json.loads((ROOT / "development_specs/yoga6_codex_candidates_v1.json").read_bytes())["candidates"]
CAPTION, WAV, MP4 = CATALOG[1:4]
WAV_BODY = (ROOT / "tests/fixtures/reviewed_g3_wav_original_v1.py.txt").read_bytes().replace(b"\r\n", b"\n")
WAV_SHA = "d6f72fae4856251094e37c42fd74cfacce326773b1855f43fdd78efefd492760"


def evidence(body):
    return {"exit": 0, "result_sha256": hashlib.sha256(body).hexdigest()}


def review(body, task=WAV):
    return postworker.trusted_test_only(task, evidence(body), body)


def test_windows_checkout_crlf_and_git_lf_reconstruct_identical_original_model_bytes():
    crlf = WAV_BODY.replace(b"\n", b"\r\n")
    assert crlf.replace(b"\r\n", b"\n") == WAV_BODY
    assert hashlib.sha256(crlf.replace(b"\r\n", b"\n")).hexdigest() == WAV_SHA


def test_exact_original_wav_model_output_now_passes_without_model_replay():
    assert hashlib.sha256(WAV_BODY).hexdigest() == WAV_SHA
    result = review(WAV_BODY)
    assert result["review_kind"] == "REVIEWED_BOUNDED_PYTEST_AST_V2"
    assert result["tests"] == 3
    assert result["profile_task"] == WAV["id"]
    assert result["student_publication"] is False
    assert result["scientific_acceptance"] is False


def test_review_rejects_unreviewed_sha_and_task():
    with pytest.raises(ContinuityHold):
        postworker.trusted_test_only(WAV, {"exit": 0, "result_sha256": "0" * 64}, WAV_BODY)
    with pytest.raises(ContinuityHold):
        postworker.trusted_test_only({**WAV, "source_sha256": "0" * 64},
                                     evidence(WAV_BODY), WAV_BODY)


@pytest.mark.parametrize("poison", [
    lambda s: s.replace("import pytest", "import os", 1),
    lambda s: s.replace("import pytest", "from pathlib import Path", 1),
    lambda s: s.replace("    assert type(result) is dict",
                        "    __import__('os').system('whoami')\n    assert type(result) is dict", 1),
    lambda s: s.replace("    assert type(result) is dict",
                        "    open('unsafe', 'w')\n    assert type(result) is dict", 1),
    lambda s: s.replace("    assert type(result) is dict",
                        "    eval('1+1')\n    assert type(result) is dict", 1),
    lambda s: s.replace("    assert type(result) is dict",
                        "    result['student_publication_authorized'] = True\n    assert type(result) is dict", 1),
    lambda s: s.replace('assert result["student_publication_authorized"] is False',
                        'assert result["student_publication_authorized"] is True', 1),
    lambda s: s.replace("pytest.mark.parametrize(", "pytest.mark.skip(", 1),
    lambda s: s.replace("pytest.param(", "pytest.param(open('unsafe','w'),", 1),
    lambda s: s.replace("    reported_positions = result",
                        "    while True:\n        pass\n    reported_positions = result", 1),
    lambda s: s.replace("import pytest", "import subprocess", 1),
])
def test_python_code_injections_and_approval_changes_are_rejected(poison):
    text = WAV_BODY.decode()
    changed = poison(text)
    assert changed != text
    with pytest.raises((ContinuityHold, SyntaxError)):
        review(changed.encode())


def test_mp4_source_only_profile_accepts_bounded_basic_pytest():
    task = MP4
    comparator = approved_profile(task)[3]
    keys = approved_profile(task)[-1]
    source = task["source"][:-3].replace("/", ".")
    schema = "{" + ", ".join(repr(x) for x in sorted(keys)) + "}"
    flags = "\n".join(f"    assert result[{x!r}] is False"
                      for x in sorted(relaxed.FLAGS & keys))
    body = (f"from {source} import {comparator}\n\n"
            "def test_matching():\n"
            f"    result = {comparator}([1, 2], [1, 2])\n"
            f"    assert set(result) == {schema}\n"
            f"{flags}\n"
            "    assert result['invalid_input'] is False\n\n"
            "def test_reorder():\n"
            f"    result = {comparator}([1, 2], [2, 1])\n"
            "    assert result['invalid_input'] is False\n"
            "    assert result['mismatched_positions'] == [1, 2]\n").encode()
    result = review(body, task)
    assert result["tests"] == 2
    assert result["student_publication"] is False


def test_new_relaxation_does_not_apply_to_legacy_caption_profile():
    assert approved_profile(CAPTION) is not None
    assert CAPTION["id"] != WAV["id"] != MP4["id"]
    assert postworker.trusted_test_only.__module__.endswith("development_yoga6_postworker_v1")
