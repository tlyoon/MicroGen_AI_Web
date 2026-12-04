"""Continue a verified Yoga6 development PR using GitHub's normal protection rules.
Only exact-head CI approved by the existing integration controller permits writes.
No review/CI bypass, extra model call, repository edit or student publication.
"""
from __future__ import annotations
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

EXPECTED = "tlyoon/MicroGen_AI_Web"
PR = re.compile(r"https://github\.com/tlyoon/MicroGen_AI_Web/pull/([1-9][0-9]*)\Z")
SHA = re.compile(r"[0-9a-f]{40}\Z")
BRANCH = re.compile(r"work/yoga6-outcome-longhorizon-v[0-9]{1,3}\Z")

class Held(Exception):
    pass

def need(value, why):
    if not value: raise Held(why)

def command(args, repo):
    p = subprocess.run(args, cwd=str(repo), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=190, check=False)
    if p.returncode:
        # Never persist possible authentication text returned by the CLI.
        raise Held("COMMAND_REFUSED_" + args[0] + "_" + str(p.returncode))
    return p.stdout.strip()

def integrator_state(repo, ledger, script):
    raw = command([sys.executable, "-B", "-I", str(script),
                   "--mode", "continue", "--ci-recovery",
                   "--repo", str(repo), "--state", str(ledger)], repo)
    result = json.loads(raw)
    need(type(result) is dict and type(result.get("status")) is str,
         "INTEGRATION_STATUS_UNVERIFIED")
    return result

def server_pr(repo, number, branch):
    pr = json.loads(command(["gh", "api", "repos/" + EXPECTED + "/pulls/" + str(number)], repo))
    head, base = pr.get("head") or {}, pr.get("base") or {}
    need(pr.get("number") == number and head.get("ref") == branch
         and (head.get("repo") or {}).get("full_name") == EXPECTED
         and base.get("ref") == "main"
         and (base.get("repo") or {}).get("full_name") == EXPECTED,
         "GITHUB_PR_IDENTITY_CHANGED")
    sha = head.get("sha")
    need(isinstance(sha, str) and SHA.fullmatch(sha), "GITHUB_HEAD_UNVERIFIED")
    return pr, sha

def action_for(status, branch, pr, number):
    if status != "AWAITING_PROTECTED_MERGE" or not BRANCH.fullmatch(branch):
        return "NO_GITHUB_WRITE"
    if pr.get("number") != number or pr.get("state") != "open":
        return "NO_GITHUB_WRITE"
    return "MARK_READY" if pr.get("draft") is True else "REQUEST_AUTO_MERGE"


def ci_identity(result):
    identity = tuple(result.get(key) for key in ("branch", "pr", "head"))
    branch, number, head = identity
    need(isinstance(branch, str) and BRANCH.fullmatch(branch)
         and type(number) is int and number > 0
         and isinstance(head, str) and SHA.fullmatch(head), "WINDOWS_CI_IDENTITY_MISSING")
    return identity


def cycle(repo, state, script):
    observed = integrator_state(repo, state, script)
    if observed["status"] != "AWAITING_PROTECTED_MERGE":
        return {"status": observed["status"], "action": "NO_GITHUB_WRITE"}
    ledger = json.loads(state.read_text(encoding="utf-8"))
    records = ledger.get("records")
    need(type(records) is list and records, "MISSING_ORIGINAL_PR_RECORD")
    original = records[-1]
    branch = original.get("branch", "")
    match = PR.fullmatch(original.get("pr", ""))
    need(original.get("phase") == "COMPLETE" and BRANCH.fullmatch(branch)
         and match is not None and observed.get("branch") == branch,
         "UNVERIFIED_ORIGINAL_PR")
    current = command(["git", "branch", "--show-current"], repo)
    need(current == branch, "NOT_ON_RECORDED_BRANCH")
    number = int(match[1])
    certified = ci_identity(observed)
    need(certified[:2] == (branch, number), "WINDOWS_CI_ATTESTATION_CHANGED")
    pr, sha = server_pr(repo, number, branch)
    need(sha == certified[2], "HEAD_CHANGED_SINCE_WINDOWS_CI")
    if pr.get("merged") is True:
        return {"status": integrator_state(repo, state, script)["status"],
                "action": "RECONCILE_ONLY"}
    if action_for(observed["status"], branch, pr, number) == "NO_GITHUB_WRITE":
        return {"status": "PROTECTED_POLICY_HOLD", "action": "NO_GITHUB_WRITE"}
    if pr.get("draft") is True:
        command(["gh", "pr", "ready", str(number), "--repo", EXPECTED], repo)
        pr, sha2 = server_pr(repo, number, branch)
        need(sha2 == sha and pr.get("draft") is False and pr.get("state") == "open",
             "PR_READY_CHANGED_HEAD")
    # Repeat source-pinned exact-head CI verification after changing PR review state.
    second = integrator_state(repo, state, script)
    if second["status"] != "AWAITING_PROTECTED_MERGE":
        return {"status": second["status"], "action": "NO_GITHUB_MERGE"}
    need(ci_identity(second) == certified, "WINDOWS_CI_ATTESTATION_CHANGED")
    pr, sha2 = server_pr(repo, number, branch)
    need(sha2 == sha and pr.get("state") == "open" and pr.get("draft") is False,
         "HEAD_CHANGED_BEFORE_PROTECTED_MERGE")
    try:
        # No --admin and no bypass. GitHub itself enforces review and CI.
        command(["gh", "pr", "merge", str(number), "--repo", EXPECTED,
                 "--auto", "--squash", "--match-head-commit", sha], repo)
    except Held:
        return {"status": "PROTECTED_MERGE_PENDING", "action": "NO_OVERRIDE"}
    pr, final = server_pr(repo, number, branch)
    if pr.get("merged") is not True:
        return {"status": "PROTECTED_MERGE_PENDING", "action": "AUTO_MERGE_REQUESTED"}
    return {"status": integrator_state(repo, state, script)["status"],
            "action": "PROTECTED_MERGE_CONFIRMED", "pr": number, "head": sha}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, type=Path)
    ap.add_argument("--state", required=True, type=Path)
    ap.add_argument("--integrator", required=True, type=Path)
    a = ap.parse_args()
    try:
        need(os.name == "nt", "YOGA6_WINDOWS_REQUIRED")
        repo, state, script = (a.repo.resolve(strict=True),
                               a.state.resolve(strict=True),
                               a.integrator.resolve(strict=True))
        result = cycle(repo, state, script)
    except (Held, ValueError, OSError, KeyError, subprocess.TimeoutExpired) as exc:
        result = {"status": "HELD", "reason": str(exc) if isinstance(exc, Held)
                  else type(exc).__name__, "action": "NO_GITHUB_WRITE"}
    print(json.dumps(result, sort_keys=True))
    return 2 if result["status"] == "HELD" else 0

if __name__ == "__main__":
    raise SystemExit(main())
