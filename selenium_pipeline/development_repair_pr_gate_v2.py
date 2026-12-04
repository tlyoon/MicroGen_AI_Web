"""Windows CI gate: a blocker-resolution PR must include reusable registry + tests.

No GitHub mutations. For every new code PR require a review manifest and for
blocker repairs an appended recovery rule with executable test identity.
Historical PRs created before the universal contract took effect are evaluated
by the existing required CI, not retroactively blocked by this new manifest.
"""
from __future__ import annotations
from datetime import datetime, timezone
import argparse, json, os, re, subprocess
from pathlib import Path
from .development_five_gates_v1 import is_repair_pr, validate_repair, require

BASELINE="2026-12-04T04:25:44Z"
CODE_PREFIXES=("selenium_pipeline/","scripts/")
REVIEW_DIR="development_specs/change_reviews/"
ALLOWED_KINDS=("blocker_repair","new_capability","refactor")
def command(*args):
    p=subprocess.run(["git",*args],capture_output=True,text=True,timeout=70)
    require(p.returncode==0,"PR_DIFF_SOURCE_UNAVAILABLE")
    return p.stdout.strip()
def git_json(commit,path):
    p=subprocess.run(["git","show",commit+":"+path],capture_output=True,
                     timeout=45)
    require(p.returncode==0,"PR_REGISTRY_SOURCE_UNAVAILABLE")
    return json.loads(p.stdout.decode("utf8"))
def verify_pr(*,event:dict,changed:list[str],previous_registry:dict,
              current_registry:dict,read_review,repo:Path):
    pr=event.get("pull_request")
    if pr is None:
        return {"status":"NON_PR_EVENT_NO_REPAIR_CLAIM"}
    require(type(pr) is dict,"INVALID_CI_PR_EVENT")
    created=pr.get("created_at")
    require(type(created) is str,"PR_CREATION_TIMESTAMP_MISSING")
    # A historical PR was submitted before this binding contract existed.
    if created < BASELINE:
        return {"status":"HISTORICAL_PR_EXISTING_CI_GRANDFATHERED"}
    changed_code=[x for x in changed if x.startswith(CODE_PREFIXES)
                  and x.endswith((".py",".ps1"))]
    if not changed_code:
        return {"status":"DOCS_ONLY_NO_EXECUTABLE_REPAIR_REQUIRED"}
    reviews=[x for x in changed if x.startswith(REVIEW_DIR) and x.endswith(".json")]
    require(len(reviews)==1,"CODE_CHANGE_REVIEW_MANIFEST_MISSING_OR_AMBIGUOUS")
    review=read_review(reviews[0])
    require(type(review) is dict and review.get("schema_version")==1
            and review.get("kind") in ALLOWED_KINDS
            and type(review.get("summary")) is str and review["summary"].strip()
            and type(review.get("independent_test")) is str
            and review["independent_test"] in changed
            and review["independent_test"].startswith("tests/")
            and (Path(repo)/review["independent_test"]).is_file(),
            "CODE_REVIEW_OR_TEST_PROVENANCE_INCOMPLETE")
    kind=review["kind"]
    if is_repair_pr(pr):
        require(kind=="blocker_repair",
                "PR_DECLARED_REPAIR_BUT_REVIEW_MISCLASSIFIED")
    if kind=="blocker_repair":
        proof=validate_repair(previous_registry,current_registry,changed,
                              is_blocker_fix=True,repo=repo)
    else:
        require(type(review.get("why_not_blocker_repair")) is str and
                len(review["why_not_blocker_repair"].strip())>=16,
                "NON_REPAIR_CLAIM_REQUIRES_EXPLICIT_JUSTIFICATION")
        proof=validate_repair(previous_registry,current_registry,changed,
                              is_blocker_fix=False,repo=repo)
    return {"status":"CI_CHANGE_REVIEW_AND_REPAIR_GATES_PASSED",
            "review":reviews[0],"change_kind":kind,
            "reusable_recovery":proof}

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ci",action="store_true")
    opts=parser.parse_args(argv)
    require(opts.ci,"EXPLICIT_CI_GATE_REQUIRED")
    path=os.environ.get("GITHUB_EVENT_PATH")
    require(path and Path(path).is_file(),"GITHUB_PR_EVENT_NOT_AVAILABLE")
    event=json.loads(Path(path).read_text("utf8"))
    if not event.get("pull_request"):
        print(json.dumps({"status":"NON_PR_EVENT_NO_REPAIR_CLAIM"}))
        return 0
    pr=event["pull_request"]
    base=pr["base"]["sha"]
    head=pr["head"]["sha"]
    require(re.fullmatch("[0-9a-f]{40}",base) and
            re.fullmatch("[0-9a-f]{40}",head),"PR_HEAD_BASE_INVALID")
    changed=command("diff","--name-only",base,head).splitlines()
    previous=git_json(base,"selenium_pipeline/recovery_registry_v1.json")
    current=git_json(head,"selenium_pipeline/recovery_registry_v1.json")
    def review(name):return git_json(head,name)
    result=verify_pr(event=event,changed=changed,
        previous_registry=previous,current_registry=current,
        read_review=review,repo=Path.cwd())
    print(json.dumps(result,sort_keys=True))
    return 0

if __name__=="__main__":raise SystemExit(main())
