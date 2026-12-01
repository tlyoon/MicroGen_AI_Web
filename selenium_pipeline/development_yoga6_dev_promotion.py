"""Read-only GitHub review and exact-head Windows CI gate for Yoga6 DEV."""

import json
import re
import subprocess

from . import development_ci_gated_merge_v1 as ci
from .development_yoga6_dev_worker_v1 import clean_env, require


OWNER = "tlyoon"


def gh(*args):
    output = subprocess.run(["gh", *args], env=clean_env(), stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=45, check=False)
    require(output.returncode == 0 and len(output.stdout) <= 4_000_000,
            "Authenticated native GitHub read unavailable")
    return json.loads(output.stdout)


def fetch(endpoint):
    require(endpoint == "user" or re.fullmatch(r"repos/tlyoon/MicroGen_AI_Web/[a-zA-Z0-9_/.?=&-]+",
                                                endpoint), "Unexpected DEV GitHub read endpoint")
    return gh("api", "--hostname", "github.com", "--method", "GET", endpoint)


def pr_summary(number):
    return gh("pr", "view", str(number), "--repo", f"github.com/{ci.REPO}",
              "--json", "headRefOid,reviewDecision,latestReviews")


def verify(spec, number, *, read=fetch, summary=pr_summary):
    require(not spec["proof"] and type(number) is int and 1 <= number <= 1_000_000,
            "Promotion needs a pinned native feature branch and PR number")
    require(read("user").get("login") == OWNER, "GitHub login differs from the authorized account")
    repo = f"repos/{ci.REPO}"
    pr_path = f"{repo}/pulls/{number}"
    pr = read(pr_path)
    require(pr["head"]["sha"] == spec["head"] and pr["head"]["ref"] == spec["branch"]
            and spec["branch"] != ci.BRANCH, "PR is outside the exact reviewed feature branch")
    protection = read(f"{repo}/branches/main/protection")
    rules = protection["required_pull_request_reviews"]
    count = rules["required_approving_review_count"]
    require(type(count) is int and count > 0, "Protected main requires approving reviewers")
    overall = summary(number)
    require(overall["headRefOid"] == spec["head"] and overall["reviewDecision"] == "APPROVED",
            "Protected PR review is held at this head")

    reviews = read(f"{pr_path}/reviews?per_page=100")
    require(type(reviews) is list and len(reviews) < 100, "Incomplete latest exact-head review history")
    latest = {}
    for item in sorted(reviews, key=lambda item: item["id"]):
        if item["state"] in {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}:
            latest[item["user"]["login"].casefold()] = item
    approves = {login: item["id"] for login, item in latest.items()
                if item["state"] == "APPROVED" and item["commit_id"] == spec["head"]
                and login != pr["user"]["login"].casefold()}
    require(len(approves) >= count, "Protected review has too few exact-head approvals")

    def bound_read(endpoint):
        return pr if endpoint == pr_path else read(endpoint)

    ci_proof = ci.inspect(pr_number=number, fetch=bound_read)
    workflow = f"{repo}/contents/{ci.WORKFLOW_PATH}"
    protected_workflow = read(f"{workflow}?ref={ci_proof['base_sha']}")["sha"]
    candidate_workflow = read(f"{workflow}?ref={spec['head']}")["sha"]
    require(ci.SHA.fullmatch(protected_workflow) and protected_workflow == candidate_workflow,
            "Windows reliability workflow diverges from protected main")
    required = protection["required_status_checks"]
    contexts = set(required.get("contexts", [])) | {item["context"] for item in required.get("checks", [])}
    names = {job["job"] for job in ci_proof["verified_jobs"]}
    require(ci.REQUIRED_WINDOWS_JOBS <= contexts <= names, "Required protected checks lack current CI proof")
    require(read(pr_path) == pr and summary(number) == overall,
            "PR or review changed during exact-head verification")
    return ci_proof | {"approved_review_ids": sorted(approves.values()), "owner_sid": spec["owner_sid"],
                       "authenticated_account": OWNER, "operation": "READ_ONLY"}
