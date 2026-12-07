"""Windows fault injection: safe post-worker promotion and protected CI settlement."""
import base64
from copy import deepcopy
import json
from pathlib import Path

import pytest

from selenium_pipeline import development_yoga6_postworker_v1 as w
from selenium_pipeline.development_five_gates_v1 import ContinuityHold

ROOT=Path(__file__).resolve().parents[1]
TASK=json.loads((ROOT/"development_specs/yoga6_codex_candidates_v1.json").read_bytes())["candidates"][0]
MAIN="a"*40
HEAD="b"*40
MERGE="c"*40
TASK_TEST='''"""Technical source-only regression."""
from selenium_pipeline.g3_pdf_caption_png_inventory_v1 import compare_g3_pdf_caption_png_inventory

def test_case_distinct_ids():
    result = compare_g3_pdf_caption_png_inventory(["Fig_12A", "Fig_12a"], ["Fig_12a", "Fig_12A"])
    assert result["invalid_input"] is False
    assert result["technical_caption_coverage_match"] is True
    assert result["independent_scientific_acceptance"] is False
    assert result["student_publication_authorized"] is False

def test_case_mismatch_is_missing_and_orphan():
    result = compare_g3_pdf_caption_png_inventory(["Fig_12A", "Fig_13"], ["Fig_12a", "Fig_13"])
    assert result["invalid_input"] is False
    assert result["technical_caption_coverage_match"] is False
    assert result["missing_png_caption_ids"] == ["Fig_12A"]
    assert result["orphan_png_caption_ids"] == ["Fig_12a"]
    assert result["independent_scientific_acceptance"] is False
    assert result["student_publication_authorized"] is False
'''.encode()


@pytest.fixture
def facts():
    return {"task_id":TASK["id"],"main_sha":MAIN,"exit":0,
            "result_sha256":w.digest(TASK_TEST),"log_sha256":"1"*64}


def test_allowlisted_independent_ast_review_is_not_scientific_acceptance(facts):
    review=w.trusted_test_only(TASK,facts,TASK_TEST)
    assert review["tests"]==2
    assert review["student_publication"] is False
    assert review["scientific_acceptance"] is False
    assert review["result_sha256"]==facts["result_sha256"]


@pytest.mark.parametrize("attack",[
    "import os\n"+TASK_TEST.decode(),
    TASK_TEST.decode().replace("student_publication_authorized\"] is False",
                               "student_publication_authorized\"] is True"),
    TASK_TEST.decode().replace("compare_g3_pdf_caption_png_inventory([",
                               "__import__('os').system('exit')\n    result = compare_g3_pdf_caption_png_inventory([",1),
    TASK_TEST.decode().replace("assert result[\"invalid_input\"] is False",
                               "assert True"),
    TASK_TEST.decode().replace("Fig_12a","Fig_12A"),
])
def test_unreviewed_code_or_scientific_publication_change_fails_closed(facts,attack):
    body=attack.encode()
    facts["result_sha256"]=w.digest(body)
    with pytest.raises(ContinuityHold):
        w.trusted_test_only(TASK,facts,body)


def test_wrong_worker_result_sha_cannot_pass(facts):
    facts["result_sha256"]="0"*64
    with pytest.raises(ContinuityHold,match="OUTPUT_NOT_PINNED_TEST_ONLY"):
        w.trusted_test_only(TASK,facts,TASK_TEST)


class Api:
    def __init__(self,task,facts,*,merged=False,success=True):
        self.task,self.facts=task,facts
        self.merged=merged
        self.success=success
        self.pr={
            "number":736,"state":"closed" if merged else "open","merged":merged,
            "base":{"ref":"main","sha":MAIN},
            "head":{"sha":HEAD,"ref":"feature/yoga6-g3-caption-case-regressions",
                    "repo":{"full_name":w.REPO}},
            "merge_commit_sha":MERGE if merged else None,
            "body":"Codex task "+task["id"],
        }
        self.manifest=("development_specs/change_reviews/test_g3_result.json")
        self.review={
            "schema_version":1,"kind":"new_capability",
            "source_task_id":task["id"],"independent_test":task["target"],
            "why_not_blocker_repair":"Test-only addition, no existing runtime blocker.",
        }
        self.body=TASK_TEST
        self.calls=[]
    def __call__(self,path):
        self.calls.append(path)
        if "/pulls?state=all" in path:
            return [self.pr] if "page=1" in path else []
        if path.endswith("/pulls/736"):
            return self.pr
        if path.endswith("/pulls/736/files?per_page=100"):
            return [{"filename":self.task["target"],"status":"added","sha":w.git_blob(self.body)},
                    {"filename":self.manifest,"status":"added","sha":"0"*40}]
        if "/contents/" in path:
            body=self.body if self.task["target"] in path else json.dumps(self.review).encode()
            return {"encoding":"base64","content":base64.b64encode(body).decode(),"type":"file"}
        if "/actions/runs?" in path:
            return {"workflow_runs":[{"head_sha":HEAD,
                  "name":"MicroGen reliability regressions","event":"pull_request",
                  "status":"completed","conclusion":"success" if self.success else "failure",
                  "id":1337}]}
        if path.endswith("/actions/runs/1337/jobs?per_page=100"):
            return {"jobs":[{"name":name,"status":"completed",
                             "conclusion":"success" if self.success else "failure"} for name in w.CHECKS]}
        raise AssertionError("unknown fake API resource: "+path)


def test_verified_existing_pr_never_creates_duplicate_or_starts_codex(facts):
    api=Api(TASK,facts)
    assert w.candidate_prs(api,TASK["id"])==[api.pr]
    result=w.verify_pr(api,TASK,facts,api.pr,MAIN)
    assert result["status"]=="WAIT_PROTECTED_POSTWORKER_PR"
    assert result["result_sha256"]==facts["result_sha256"]


def test_manually_reviewed_task_cannot_write_when_windows_ci_is_withheld(tmp_path, monkeypatch, facts):
    api = Api(TASK, facts)
    target = tmp_path / TASK["target"]
    target.parent.mkdir(parents=True)
    target.write_bytes(TASK_TEST)
    log = tmp_path / (TASK["id"] + ".log")
    log.write_bytes(b"original worker log")
    facts.update(worktree=str(tmp_path), log_sha256=w.digest(log.read_bytes()))

    def withheld(**_):
        raise ValueError("Full offline suite (Windows, Python 3.12) pending")

    def reject_write(*_args, **_kwargs):
        pytest.fail("GitHub write before both Windows jobs passed")

    monkeypatch.setattr(w, "inspect_exact_head", withheld)
    monkeypatch.setattr(w, "execute", reject_write)
    report = w.verify_or_prepare_pr(tmp_path, tmp_path, MAIN, TASK, facts, api=api)
    assert report["status"] == "WAIT_EXACT_HEAD_WINDOWS_CI"
    assert not list(tmp_path.glob("*.intent.json"))


@pytest.mark.parametrize("tamper",["wrong_head","wrong_file","unreviewed_file","wrong_base","unreviewed_manifest"])
def test_existing_pr_identity_or_review_cannot_be_bypassed(facts,tamper):
    api=Api(TASK,facts)
    if tamper=="wrong_head":api.body=TASK_TEST+b"\n# unauthorized"
    elif tamper=="wrong_file":api.task={**TASK,"target":"tests/test_unapproved.py"}
    elif tamper=="unreviewed_file":api.manifest="arbitrary_source/without_review.json"
    elif tamper=="wrong_base":api.pr["base"]["sha"]="d"*40
    else:api.review["kind"]="blocker_repair"
    with pytest.raises(ContinuityHold):
        w.verify_pr(api,TASK,facts,api.pr,MAIN)


def test_protected_merged_result_requires_exact_head_two_windows_jobs(facts):
    api=Api(TASK,facts,merged=True,success=True)
    proof=w.verify_pr(api,TASK,facts,api.pr,MERGE)
    assert proof["status"]=="PROTECTED_POSTWORKER_MERGE_VERIFIED"
    assert proof["merge_sha"]==MERGE and proof["ci_run"]==1337
    api.success=False
    with pytest.raises(ContinuityHold,match="EXACT_HEAD_WINDOWS_CI_UNVERIFIED"):
        w.verify_pr(api,TASK,facts,api.pr,MERGE)


def test_ambiguous_duplicate_pr_claims_hold(facts):
    api=Api(TASK,facts)
    first=deepcopy(api.pr)
    second=deepcopy(api.pr);second["number"]=737
    api.__call__=None
    def fake(path):
        if "page=1" in path:return [first,second]
        return []
    with pytest.raises(ContinuityHold,match="MULTIPLE_PR_CLAIMS"):
        w.candidate_prs(fake,TASK["id"])


def test_pr_inventory_requires_all_pages(facts):
    api=Api(TASK,facts)
    def fake(path):
        return [api.pr]*100
    with pytest.raises(ContinuityHold,match="INVENTORY_INCOMPLETE"):
        w.candidate_prs(fake,TASK["id"])


def test_guarded_main_refresh_rejects_dirty_owner_before_any_remote_write(
        facts, monkeypatch, tmp_path):
    monkeypatch.setattr(w, "g", lambda repo,*args:
                        MAIN if args[-2:] == ("rev-parse","HEAD")
                        else ("work/yoga6-outcome-longhorizon-v12"
                              if args[-2:] == ("branch","--show-current")
                              else " M unrelated_source.py"))
    monkeypatch.setattr(w, "execute", lambda *args,**kwargs:
                        pytest.fail("No GitHub or Git mutation permitted for dirty owner"))
    with pytest.raises(ContinuityHold, match="GUARDED_OWNER_DIRTY"):
        w.guarded_owner_refresh_for_test_only(tmp_path,tmp_path,MERGE,TASK,facts,
                                              api=Api(TASK,facts,merged=True))


@pytest.mark.parametrize("unreviewed",["unrelated_source","wrong_ci","wrong_main"])
def test_guarded_refresh_blocks_unrelated_source_or_unverified_ci(
        facts, monkeypatch, tmp_path, unreviewed):
    api=Api(TASK,facts,merged=True,success=unreviewed!="wrong_ci")
    if unreviewed=="wrong_main":
        api.pr["merge_commit_sha"]="0"*40
    monkeypatch.setattr(w, "g", lambda repo,*args:
                        MAIN if args[:2] == ("rev-parse","HEAD")
                        else ("work/yoga6-outcome-longhorizon-v12"
                              if args[:2] == ("branch","--show-current") else ""))
    actions=[]
    def fake_execute(argv,**kwargs):
        actions.append(argv)
        if argv[:3]==["git","fetch","--no-tags"]:return b""
        if argv[:3]==["git","diff","--name-status"]:
            return (b"A\tscripts/unrelated_source.py\n" if unreviewed=="unrelated_source"
                    else (b"A\t"+TASK["target"].encode()+b"\nA\t"+
                          api.manifest.encode()+b"\n"))
        return b""
    monkeypatch.setattr(w,"execute",fake_execute)
    def inspect(path):
        if path.endswith("/branches/main"):
            return {"protected":True,"commit":{"sha":MERGE}}
        return api(path)
    with pytest.raises(ContinuityHold):
        w.guarded_owner_refresh_for_test_only(tmp_path,tmp_path,MERGE,TASK,facts,api=inspect)
    assert not any(argv[:2]==["git","merge"] for argv in actions)


def test_guarded_refresh_only_after_merge_exact_ci_and_only_two_additions(
        facts, monkeypatch, tmp_path):
    api=Api(TASK,facts,merged=True)
    current={"head":MAIN}
    diff=(b"A\t"+TASK["target"].encode()+b"\nA\t"+
          api.manifest.encode()+b"\n")
    calls=[]
    def fake_g(repo,*args):
        if args==("rev-parse","HEAD"):return current["head"]
        if args==("branch","--show-current"):
            return "work/yoga6-outcome-longhorizon-v12"
        if args==("status","--porcelain=v1","--untracked-files=all"):return ""
        if args==("rev-parse","FETCH_HEAD"):return MERGE
        raise AssertionError(args)
    def fake_execute(argv,**kwargs):
        calls.append(tuple(argv))
        if argv[:3]==["git","diff","--name-status"]:return diff
        if argv[:2]==["git","merge"]:
            current["head"]=MERGE
            return b"Fast-forward"
        if argv[:3]==["git","cat-file","blob"]:return TASK_TEST
        return b""
    def fake_api(path):
        if path.endswith("/branches/main"):
            return {"protected":True,"commit":{"sha":MERGE}}
        return api(path)
    monkeypatch.setattr(w,"g",fake_g)
    monkeypatch.setattr(w,"execute",fake_execute)
    row=w.guarded_owner_refresh_for_test_only(tmp_path,tmp_path,MERGE,TASK,facts,
                                              api=fake_api)
    assert row["status"]=="GUARDED_TEST_ONLY_OWNER_SOURCE_REFRESH_VERIFIED"
    assert row["new_main"]==MERGE and row["old_main"]==MAIN
    assert row["student_publication_authorized"] is False
    assert current["head"]==MERGE
    assert any(call[:2]==("git","fetch") for call in calls)
    assert any(call[:2]==("git","merge") for call in calls)
    receipt=tmp_path/("guarded_refresh_"+TASK["id"][-16:]+".json")
    assert json.loads(receipt.read_text())==row
    assert w.guarded_owner_refresh_for_test_only(
        tmp_path,tmp_path,MERGE,TASK,facts,api=fake_api)["status"]=="ALREADY_ON_PROTECTED_MAIN"
