"""Fail-closed, restart-safe verification -> local commit -> GitHub draft PR.

Host owner must call only after independent source-specific tests have passed,
under the same mutex used by the native model continuation controller.
No API/provider calls, merges, or force pushes are possible here.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

EXPECTED_BRANCH = "work/yoga6-outcome-longhorizon-v7"
EXPECTED_URL = "https://github.com/tlyoon/MicroGen_AI_Web.git"
EXPECTED_REPO = "tlyoon/MicroGen_AI_Web"
ALLOWED_PREFIXES = ("selenium_pipeline/", "tests/", "scripts/", "development_specs/")
ALLOWED_SUFFIXES = (".py", ".ps1", ".json", ".md", ".yaml", ".yml", ".toml", ".ini", ".cfg")
SHA = re.compile(r"[0-9a-f]{64}\Z")
PASSED = re.compile(r"(?m)^\d+ passed(?:, \d+ skipped)?(?:, \d+ deselected)?(?:, \d+ xfailed)? in ")
PRIVATE = re.compile(
    rb"(?:-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----|"
    rb"gh[pousr]_[A-Za-z0-9]{30,}|"
    rb"sk-[A-Za-z0-9_-]{32,}|"
    rb"AIza[0-9A-Za-z_-]{35})"
)


class Held(Exception):
    pass


def require(value, message):
    if not value:
        raise Held(message)


def run(args, cwd, *, allow_failure=False, timeout=180):
    p = subprocess.run(list(map(str, args)), cwd=str(cwd), capture_output=True,
                       text=True, errors="replace", timeout=timeout,
                       stdin=subprocess.DEVNULL)
    if p.returncode and not allow_failure:
        raise Held(f"Command failed (exit {p.returncode}): {args[0]} {args[1] if len(args)>1 else ''}: {p.stderr.strip()[:220]}")
    return p


def git(repo, *args, allow_failure=False):
    return run(("git", "-C", repo, *args), repo, allow_failure=allow_failure)


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        while b := f.read(1048576):
            h.update(b)
    return h.hexdigest()


def save(state_path, state):
    state_path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(state, indent=2, sort_keys=True) + "\n").encode("utf-8")
    with tempfile.NamedTemporaryFile(dir=state_path.parent, prefix=".integration.",
                                     suffix=".tmp", delete=False) as temp:
        name = temp.name
        temp.write(payload)
        temp.flush()
        os.fsync(temp.fileno())
    os.replace(name, state_path)


def load(path):
    if not path.exists():
        return {"version": 1, "records": []}
    state = json.loads(path.read_text(encoding="utf-8"))
    require(isinstance(state, dict) and state.get("version") == 1
            and isinstance(state.get("records"), list), "Invalid integration journal")
    return state


def now():
    return datetime.now(timezone.utc).isoformat()


def validate(repo):
    require(os.name == "nt" and os.environ.get("COMPUTERNAME", "").upper() == "YOGA6",
            "Verified integration requires physical Windows Yoga6 owner host")
    require(git(repo, "branch", "--show-current").stdout.strip() == EXPECTED_BRANCH,
            "Wrong or detached development branch")
    url = git(repo, "remote", "get-url", "github").stdout.strip()
    require(url == EXPECTED_URL, "Unapproved GitHub remote")
    owner = run(("gh", "api", "user", "--jq", ".login"), repo)
    require(owner.stdout.strip().lower() == "tlyoon", "Unexpected GitHub account identity")
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    require(bool(re.fullmatch(r"[a-f0-9]{40}", head)), "Invalid Git HEAD")
    main = git(repo, "ls-remote", "--heads", "github", "main").stdout.split()
    require(len(main) == 2 and re.fullmatch(r"[a-f0-9]{40}", main[0]),
            "Cannot attest upstream GitHub main")
    base = git(repo, "merge-base", "--is-ancestor", main[0], "HEAD", allow_failure=True)
    require(base.returncode == 0, "Upstream GitHub main is not ancestor of V7; manual reconciliation required")
    index = git(repo, "ls-files", "-v").stdout.splitlines()
    require(not any(line[:1] in {"h", "s", "S"} for line in index),
            "Git index contains assume-unchanged or skip-worktree source flags")
    return head


def inventory(repo, *, allow_staged=False):
    raw = subprocess.run(("git", "-C", str(repo), "status", "--porcelain=v1", "-z",
                          "--untracked-files=all"), capture_output=True, check=True).stdout
    entries = raw.decode("utf-8", "surrogateescape").split("\0")
    if entries and entries[-1] == "":
        entries.pop()
    paths = {}
    for entry in entries:
        require(len(entry) >= 4 and entry[2] == " ", "Malformed Git status entry")
        status, name = entry[:2], entry[3:].replace("\\", "/")
        require("R" not in status and "C" not in status and "U" not in status,
                "Rename, copy, or unresolved merge requires human review")
        require(not name.startswith("/") and ".." not in name.split("/")
                and re.fullmatch(r"[A-Za-z0-9._/-]+", name)
                and name.startswith(ALLOWED_PREFIXES)
                and name.lower().endswith(ALLOWED_SUFFIXES)
                and not any(seg.startswith(".") for seg in name.split("/")),
                f"Unapproved modified path: {name}")
        require(status[:1] in {" ", "?", "M", "A", "D"} and status[1:] in {" ", "?", "M", "D"},
                f"Unsupported staged source change: {status} {name}")
        require(status[:1] in ({" ", "?", "M", "A", "D"} if allow_staged else {" ", "?"}), f"Unexpected pre-staged file: {name}")
        f = Path(repo, name)
        if f.exists():
            require(f.is_file() and not f.is_symlink(), f"Link or non-file source: {name}")
            content = f.read_bytes()
            require(not PRIVATE.search(content), f"Potential secret in modified path: {name}")
            paths[name] = sha(f)
        else:
            require(status[-1] == "D", f"Missing source file: {name}")
            paths[name] = None
    return dict(sorted(paths.items()))


def attest_test(path, expected):
    require(path.is_file() and SHA.fullmatch(expected), "Test evidence missing or invalid")
    require(sha(path) == expected, "Independent test SHA-256 changed")
    content = path.read_bytes()
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        # Native Windows PowerShell redirects stream output as UTF-16 with a BOM.
        # Keep the exact original bytes sealed by the SHA-256 check above.
        raw = content.decode("utf-16", errors="strict")
    else:
        # No heuristic conversion: unknown/broken encoding is an admission hold.
        raw = content.decode("utf-8-sig", errors="strict")
    require("\x00" not in raw, "Independent test log contains undecodable or null source")
    require(PASSED.search(raw) is not None and re.search(r"\d+ failed", raw) is None,
            "Independent regression does not attest passing outcome")


def original_commit_message(record):
    return (f"Integrate independently tested Yoga6 V7 work ({record['fingerprint'][:12]})\n\n"
            f"Microgen-Source-Fingerprint: {record['fingerprint']}\n"
            f"Microgen-Test-SHA256: {record['test_sha']}\n"
            f"Microgen-Predecessor: {record['parent']}\n")


def record_commit(repo, record):
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    if head != record["parent"]:
        parent = git(repo, "rev-parse", "HEAD^", allow_failure=True)
        msg = git(repo, "log", "-1", "--format=%B").stdout
        require(parent.returncode == 0 and parent.stdout.strip() == record["parent"]
                and msg.strip() == original_commit_message(record).strip()
                and not inventory(repo), "Interrupted commit cannot be safely reconciled")
        return head
    require(inventory(repo, allow_staged=True) == record["files"], "Source files changed since test reservation")
    attest_test(Path(record["test_log"]), record["test_sha"])
    require(git(repo, "diff", "--check", allow_failure=True).returncode == 0,
            "Unstaged whitespace errors")
    names = list(record["files"])
    require(names, "Cannot create empty verified code integration commit")
    git(repo, "add", "--", *names)
    staged = set(git(repo, "diff", "--cached", "--name-only", "-z").stdout.split("\0")) - {""}
    require(staged == set(names), "Staged paths differ from verified source inventory")
    require(git(repo, "diff", "--cached", "--check", allow_failure=True).returncode == 0,
            "Staged whitespace errors")
    tree = git(repo, "write-tree").stdout.strip()
    require(bool(re.fullmatch("[a-f0-9]{40}", tree)), "Cannot seal staged Git tree")
    record["tree"] = tree
    # Pass commit message through stdin explicitly; do not interpolate shell commands.
    p = subprocess.run(("git", "-C", str(repo), "-c",
                        "user.name=MicroGen Verified Integration", "-c",
                        "user.email=microgen-integration@users.noreply.github.com",
                        "commit", "-F", "-"), input=original_commit_message(record),
                       capture_output=True, text=True, timeout=180)
    require(p.returncode == 0, f"Git commit failed: {p.stderr.strip()[:220]}")
    new = git(repo, "rev-parse", "HEAD").stdout.strip()
    require(git(repo, "rev-parse", "HEAD^").stdout.strip() == record["parent"]
            and git(repo, "rev-parse", "HEAD^{tree}").stdout.strip() == tree
            and not inventory(repo), "Post-commit source or tree mismatch")
    return new


def gh_branch(repo):
    result = git(repo, "ls-remote", "--heads", "github", EXPECTED_BRANCH).stdout.split()
    if not result:
        return None
    require(len(result) == 2 and re.fullmatch("[0-9a-f]{40}", result[0]),
            "Unexpected remote feature ref")
    return result[0]


def remote_and_pr(repo, record):
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    require(head == record["commit"] and not inventory(repo),
            "Committed source is no longer identical to integration receipt")
    before = gh_branch(repo)
    require(before in {record["remote_before"], record["commit"]},
            "Feature branch advanced outside this verified integration journal")
    if before != record["commit"]:
        git(repo, "push", "--porcelain", "github", f"HEAD:refs/heads/{EXPECTED_BRANCH}")
    require(gh_branch(repo) == record["commit"], "GitHub did not confirm pushed commit SHA")
    record["phase"] = "PUSHED"
    prs = json.loads(run(("gh", "pr", "list", "--repo", EXPECTED_REPO,
                          "--state", "all", "--head", EXPECTED_BRANCH,
                          "--json", "number,url,isDraft,state,baseRefName,headRefName"),
                         repo).stdout)
    require(len(prs) <= 1, "Ambiguous GitHub pull requests")
    if not prs:
        run(("gh", "pr", "create", "--repo", EXPECTED_REPO, "--draft",
             "--head", EXPECTED_BRANCH, "--base", "main",
             "--title", "WIP: Yoga 6 V7 autonomous recovery and verified integration",
             "--body", "Auto-updated with source-pinned verified commits. Review and G2/G3 acceptance required before merge."),
            repo)
        prs = json.loads(run(("gh", "pr", "list", "--repo", EXPECTED_REPO,
                             "--state", "all", "--head", EXPECTED_BRANCH,
                             "--json", "number,url,isDraft,state,baseRefName,headRefName"),
                            repo).stdout)
    require(len(prs) == 1 and prs[0]["isDraft"] is True
            and prs[0]["state"] == "OPEN" and prs[0]["baseRefName"] == "main"
            and prs[0]["headRefName"] == EXPECTED_BRANCH,
            "Pull request is not the expected open draft")
    record["pr"] = prs[0]["url"]
    record["phase"] = "COMPLETE"
    record["completed_utc"] = now()


def resume(repo, state_path, state):
    if not state["records"] or state["records"][-1]["phase"] == "COMPLETE":
        return None
    r = state["records"][-1]
    validate(repo)
    if r["phase"] in {"PREPARED", "INDEXED"}:
        r["commit"] = record_commit(repo, r)
        r["phase"] = "COMMITTED"
        save(state_path, state)
    if r["phase"] in {"COMMITTED", "PUSHED"}:
        remote_and_pr(repo, r)
        save(state_path, state)
    require(r["phase"] == "COMPLETE", "Integration not settled")
    return r


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--repo", type=Path, required=True)
    a.add_argument("--state", type=Path, required=True)
    a.add_argument("--mode", choices=("resume", "admit"), required=True)
    a.add_argument("--test-log", type=Path)
    a.add_argument("--test-sha")
    a.add_argument("--fingerprint")
    x = a.parse_args()
    repo = x.repo.resolve(strict=True)
    state_path = x.state.resolve()
    require(repo.is_dir(), "No trusted repository")
    state = load(state_path)
    prior = resume(repo, state_path, state)
    if x.mode == "resume":
        print(json.dumps({"status": "RESUMED" if prior else "NO_PENDING",
                          "commit": prior.get("commit") if prior else None}))
        return
    require(x.test_log is not None and x.test_sha is not None
            and x.fingerprint is not None and SHA.fullmatch(x.fingerprint),
            "Missing exact independent proof")
    validate(repo)
    attest_test(x.test_log, x.test_sha)
    changes = inventory(repo)
    if not changes:
        print(json.dumps({"status": "NOTHING_TO_COMMIT"}))
        return
    require(not state["records"] or state["records"][-1]["phase"] == "COMPLETE",
            "Previous integration is not complete")
    # Do not publish when a source change was made outside tested controller.
    expected_prev = gh_branch(repo)
    parent = git(repo, "rev-parse", "HEAD").stdout.strip()
    require(expected_prev is None or
            git(repo, "merge-base", "--is-ancestor", expected_prev, "HEAD",
                allow_failure=True).returncode == 0,
            "Remote feature branch is not an ancestor of current work")
    r = {"phase": "PREPARED", "parent": parent, "fingerprint": x.fingerprint,
         "test_log": str(x.test_log.resolve(strict=True)), "test_sha": x.test_sha,
         "files": changes, "remote_before": expected_prev, "reserved_utc": now()}
    state["records"].append(r)
    save(state_path, state)
    result = resume(repo, state_path, state)
    require(result is not None and result["phase"] == "COMPLETE",
            "Failed to finish integration")
    print(json.dumps({"status": "INTEGRATED", "commit": result["commit"],
                      "pr": result["pr"], "files": len(changes)}))


if __name__ == "__main__":
    try:
        main()
    except (Held, OSError, subprocess.TimeoutExpired, ValueError) as exc:
        print(json.dumps({"status": "INTEGRATION_HELD", "reason": str(exc)}))
        sys.exit(2)
