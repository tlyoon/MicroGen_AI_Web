"""Historical worker result, three pinned task profiles and adversarial AST tests."""
import hashlib,json
from pathlib import Path
import pytest
from selenium_pipeline import development_yoga6_postworker_v1 as old
from selenium_pipeline import development_g3_reviewed_test_ast_v1 as safe
from selenium_pipeline.development_five_gates_v1 import ContinuityHold

ROOT=Path(__file__).resolve().parents[1]
TASKS=json.loads((ROOT/"development_specs/yoga6_codex_candidates_v1.json").read_bytes())["candidates"]
CAPTION,WAV,MP4=TASKS[1:]
RECORDED=b'import pytest\n\nfrom selenium_pipeline.g3_caption_latex_inventory_v1 import (\n    compare_g3_caption_latex_inventory,\n)\n\n\ndef _assert_technical_result(result):\n    assert type(result) is dict\n    assert set(result) == {\n        "technical_caption_latex_match",\n        "missing_ids",\n        "unexpected_ids",\n        "invalid_input",\n        "independent_scientific_acceptance",\n        "independent_visual_semantic_acceptance",\n        "student_publication_authorized",\n    }\n    assert result["independent_scientific_acceptance"] is False\n    assert result["independent_visual_semantic_acceptance"] is False\n    assert result["student_publication_authorized"] is False\n\n\ndef test_case_distinct_ids_match_when_both_inventories_contain_each_variant():\n    result = compare_g3_caption_latex_inventory(\n        ["8.3a", "8.2", "8.3A"],\n        ["8.3A", "8.3a", "8.2"],\n    )\n\n    _assert_technical_result(result)\n    assert result["invalid_input"] is False\n    assert result["technical_caption_latex_match"] is True\n    assert result["missing_ids"] == []\n    assert result["unexpected_ids"] == []\n\n\ndef test_case_only_drift_reports_sorted_missing_and_unexpected_ids():\n    result = compare_g3_caption_latex_inventory(\n        ["fig_8-4", "8.2", "Fig_8-9"],\n        ["fig_8-9", "Fig_8-4", "8.2"],\n    )\n\n    _assert_technical_result(result)\n    assert result["invalid_input"] is False\n    assert result["technical_caption_latex_match"] is False\n    assert result["missing_ids"] == ["Fig_8-9", "fig_8-4"]\n    assert result["unexpected_ids"] == ["Fig_8-4", "fig_8-9"]\n\n\n@pytest.mark.parametrize(\n    ("source_caption_ids", "latex_figure_ids"),\n    [\n        pytest.param(["8.3A", "8.3a", "8.3A"], ["8.3a", "8.3A"], id="source"),\n        pytest.param(["8.3A", "8.3a"], ["8.3a", "8.3A", "8.3a"], id="latex"),\n    ],\n)\ndef test_case_identical_duplicate_is_invalid(source_caption_ids, latex_figure_ids):\n    result = compare_g3_caption_latex_inventory(source_caption_ids, latex_figure_ids)\n\n    _assert_technical_result(result)\n    assert result["invalid_input"] is True\n    assert result["technical_caption_latex_match"] is False\n    assert result["missing_ids"] == []\n    assert result["unexpected_ids"] == []\n'
def evidence(body):
 return {"exit":0,"result_sha256":hashlib.sha256(body).hexdigest()}

def test_original_successful_codex_output_reconciles_without_new_model_send():
 result=old.trusted_test_only(CAPTION,evidence(RECORDED),RECORDED)
 assert result["review_kind"]=="DETERMINISTIC_G3_REVIEWED_PROFILE_AST_REVIEW"
 assert result["tests"]==3
 assert result["scientific_acceptance"] is False
 assert result["student_publication"] is False

def source_sample(task):
 p=safe.PROFILES[task["id"]]
 module=task["source"][:-3].replace("/",".")
 func=p[3]
 keys="{" + ", ".join(repr(x) for x in sorted(p[-1])) + "}"
 flags="".join("    assert result["+repr(x)+"] is False\n" for x in sorted(safe.PROTECTED_FLAGS & p[-1]))
 return (f"from {module} import {func}\n\n"
         "def test_equal():\n"
         f"    result = {func}([1, 2], [1, 2])\n"
         f"    assert set(result) == {keys}\n"
         +flags+
         "    assert result['invalid_input'] is False\n\n"
         "def test_different():\n"
         f"    result = {func}([1, 2], [2, 1])\n"
         "    assert result['invalid_input'] is False\n"
         "    assert result['mismatched_positions'] == [1, 2]\n").encode()

@pytest.mark.parametrize("task",[WAV,MP4])
def test_following_two_pinned_g3_tasks_admit_only_valid_synthetic_tests(task):
 result=safe.review(task,evidence(source_sample(task)),source_sample(task))
 assert result["tests"]==2
 assert result["student_publication"] is False

@pytest.mark.parametrize("change",[
 lambda b:b"import os\n"+b,
 lambda b:b.replace(b"student_publication_authorized\"] is False",
                   b"student_publication_authorized\"] is True",1),
 lambda b:b.replace(b"pytest.mark.parametrize(",b"pytest.mark.skip(",1),
 lambda b:b.replace(b"assert type(result) is dict",b"assert True",1),
 lambda b:b.replace(b"assert set(result)",b"assert eval('result')",1),
 lambda b:b.replace(b"pytest.param(",b"pytest.param(eval('whoami'),",1),
 lambda b:b.replace(b"_assert_technical_result(result)",
                   b"__import__('os').system('whoami')",1),
])
def test_adversarial_changes_to_historical_worker_result_fail_closed(change):
 body=change(RECORDED)
 assert body!=RECORDED
 with pytest.raises(ContinuityHold):
  safe.review(CAPTION,evidence(body),body)

def test_wrong_source_sha_and_unknown_task_id_refused():
 with pytest.raises(ContinuityHold,match="PROFILE_PIN_MISMATCH"):
  safe.review({**CAPTION,"source_sha256":"0"*64},evidence(RECORDED),RECORDED)
 with pytest.raises(ContinuityHold,match="UNREVIEWED_TASK"):
  safe.review({**CAPTION,"id":"codex-"+"0"*48},evidence(RECORDED),RECORDED)
 with pytest.raises(ContinuityHold,match="OUTPUT_NOT_PINNED"):
  safe.review(CAPTION,{"exit":0,"result_sha256":"0"*64},RECORDED)

def test_original_legacy_task_remains_excluded_from_new_reviewer():
 assert safe.approved_profile(TASKS[0]) is None

def test_source_only_successor_survives_unrelated_verified_protected_merge(tmp_path):
 import subprocess
 def run(*args):
  return subprocess.check_output(["git",*args],cwd=tmp_path,stderr=subprocess.STDOUT).decode().strip()
 run("init")
 run("config","user.email","reviewer@example.test")
 run("config","user.name","Review Test")
 run("config","core.autocrlf","input")
 for field in ("source","test"):
  name=CAPTION[field]
  target=tmp_path/name
  target.parent.mkdir(parents=True,exist_ok=True)
  original=subprocess.check_output(["git","cat-file","blob","HEAD:"+name],cwd=ROOT)
  target.write_bytes(original)
 run("add",".")
 run("commit","-m","reviewed source")
 old_sha=run("rev-parse","HEAD")
 note=tmp_path/"unrelated_repair.txt"
 note.write_text("guarded unrelated repair",encoding="utf8")
 run("add",".")
 run("commit","-m","unrelated merged code repair")
 new_sha=run("rev-parse","HEAD")
 verified=old.verified_source_review_ancestry(tmp_path,CAPTION,old_sha,new_sha)
 assert verified["status"]=="PROTECTED_ANCESTOR_SOURCE_PINS_MATCH"
 assert old.verified_source_review_ancestry(tmp_path,CAPTION,old_sha,old_sha)["status"]=="EXACT_ORIGINAL_REVIEWED_BASE"
 for field in ("source","test"):
  p=tmp_path/CAPTION[field]
  p.write_bytes(p.read_bytes()+b"\n# tampered\n")
  run("add",".")
  run("commit","-m","changed approved source")
  tampered_sha=run("rev-parse","HEAD")
  with pytest.raises(ContinuityHold,match="REVIEWED_SOURCE_CHANGED_AFTER_MERGE"):
   old.verified_source_review_ancestry(tmp_path,CAPTION,old_sha,tampered_sha)
  run("reset","--hard",new_sha)
 with pytest.raises(ContinuityHold,match="UNREVIEWED_SOURCE_MAIN_ADVANCE"):
  old.verified_source_review_ancestry(tmp_path,{**CAPTION,"id":"codex-"+"0"*48},old_sha,new_sha)
