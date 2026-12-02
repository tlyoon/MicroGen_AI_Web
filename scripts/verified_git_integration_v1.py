"""Fail-closed, restart-safe verification -> local commit -> GitHub draft PR.

The host owner runs this under the native continuation lease. GitHub operations
are limited to attestation, fast-forward feature pushes and draft PR creation.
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
from types import ModuleType

EXPECTED_BRANCH = "work/yoga6-outcome-longhorizon-v8"
EXPECTED_URL = "https://github.com/tlyoon/MicroGen_AI_Web.git"
EXPECTED_REPO = "tlyoon/MicroGen_AI_Web"
BRANCH_PREFIX = "work/yoga6-outcome-longhorizon-v"
OID = re.compile(r"[a-f0-9]{40}\Z")
PR_URL = re.compile(r"https://github\.com/tlyoon/MicroGen_AI_Web/pull/([1-9][0-9]{0,6})\Z")
REGISTRY = "selenium_pipeline/recovery_registry_v1.json"
RECOVERY_KIND = "yoga6_dev_code_supervisor"
ADVANCED_RESERVATION = "YOGA6_V9_RESERVED_ROLLOVER_MAIN_ADVANCED"
REVIEW_BOUNDARY = "YOGA6_V10_DRAFT_AWAITING_PROTECTED_MERGE"
DRAFT_RECONCILIATION = "YOGA6_V10_RESERVED_DRAFT_OPERATOR_TRANSITION"
UNUSED_SUCCESSOR_ADVANCED = "YOGA6_V11_UNUSED_SUCCESSOR_MAIN_ADVANCED"
TESTED_SOURCE_DRIFT = "YOGA6_V11_TESTED_SOURCE_INVENTORY_DRIFT"
PROOF_SOURCES = {
    "recovery_registry": "e93464e64154d43f9cd0bc072674bcb8fe87385a015d4f687f873aebe9678b2e",
    "development_ci_gated_merge_v1": "48b1d0d3541295acc0ae7bf6817a63fababd94b5b5f869bb339ef30ef0426bdb",
    "development_pending_merge_restart_bridge_v1": "638a57e662880fc526015331612451cb48bfba13ddafd02a377bff623f16513d",
}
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
                       text=True, encoding="utf-8", errors="replace", timeout=timeout,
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


def upstream(repo, branch):
    ref = "refs/heads/" + branch
    rows = git(repo, "ls-remote", "--refs", "github", ref).stdout.split()
    if not rows:
        return None
    require(len(rows) == 2 and OID.fullmatch(rows[0]) and rows[1] == ref,
            "Unexpected GitHub ref identity")
    return rows[0]


def ancestor(repo, old, new):
    return git(repo, "merge-base", "--is-ancestor", old, new, allow_failure=True).returncode == 0


def validate(repo, branch=EXPECTED_BRANCH, *, allow_merged=False):
    require(os.name == "nt" and os.environ.get("COMPUTERNAME", "").upper() == "YOGA6",
            "Verified integration requires physical Windows Yoga6 owner host")
    require(git(repo, "branch", "--show-current").stdout.strip() == branch,
            "Wrong or detached development branch")
    url = git(repo, "remote", "get-url", "github").stdout.strip()
    require(url == EXPECTED_URL, "Unapproved GitHub remote")
    owner = run(("gh", "api", "user", "--jq", ".login"), repo)
    require(owner.stdout.strip().lower() == "tlyoon", "Unexpected GitHub account identity")
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    require(bool(re.fullmatch(r"[a-f0-9]{40}", head)), "Invalid Git HEAD")
    main = upstream(repo, "main")
    require(main and (allow_merged or ancestor(repo, main, head)),
            "Current protected main is unavailable or diverged from the development branch")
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


def source_fingerprint(parent, files):
    payload = json.dumps({"parent": parent, "files": files}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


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


def record_commit(repo, record, persist):
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    attest_test(Path(record["test_log"]), record["test_sha"])
    if head != record["parent"]:
        parent = git(repo, "rev-parse", "HEAD^", allow_failure=True)
        msg = git(repo, "log", "-1", "--format=%B").stdout
        require(parent.returncode == 0 and parent.stdout.strip() == record["parent"]
                and msg.strip() == original_commit_message(record).strip()
                and not inventory(repo), "Interrupted commit cannot be safely reconciled")
        tree = git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        if record["phase"] == "INDEXED":
            require(tree == record["tree"], "Interrupted commit differs from the original tested Git tree")
        else:
            # Older PREPARED journals have no sealed index tree. Recheck every
            # original path and raw file pin before adopting the existing commit.
            changes = git(repo, "diff", "--name-only", "-z", record["parent"], head).stdout.split("\0")
            require(set(changes) - {""} == set(record["files"]),
                    "Legacy interrupted commit differs from the original tested Git tree paths")
            for name, digest in record["files"].items():
                file = repo / name
                require((sha(file) if file.is_file() else None) == digest,
                        "Legacy interrupted commit differs from the original tested Git tree bytes")
            record["tree"] = tree
        return head
    require(inventory(repo, allow_staged=True) == record["files"], "Source files changed since test reservation")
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
    require(OID.fullmatch(tree), "Cannot seal staged Git tree")
    if record["phase"] == "INDEXED":
        require(tree == record["tree"], "Index no longer matches the original tested Git tree")
    else:
        record.update(phase="INDEXED", tree=tree)
        persist()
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


def drafts(repo, branch):
    return json.loads(run(("gh", "pr", "list", "--repo", EXPECTED_REPO, "--limit", "2",
                           "--state", "all", "--head", branch,
                           "--json", "number,url,isDraft,state,baseRefName,headRefName,headRefOid,isCrossRepository"),
                          repo).stdout)


def remote_and_pr(repo, record, persist):
    branch = record.get("branch", EXPECTED_BRANCH)
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    require(head == record["commit"] and not inventory(repo),
            "Committed source is no longer identical to integration receipt")
    before = upstream(repo, branch)
    reserved = record["phase"] == "PR_CREATE_RESERVED"
    if reserved:
        registry, _ = _trusted_package_import(repo)
        require(registry.lookup_mechanism(RECOVERY_KIND, DRAFT_RECONCILIATION)
                == "RECONCILE_RESERVED_DRAFT_BEFORE_FEATURE_PUSH",
                "Draft reconciliation is absent from the trusted registry")
        prs = drafts(repo, branch)
        require(prs,
                "Original draft creation has an uncertain outcome; reconcile on GitHub")
    else:
        require(before in {record["remote_before"], head},
                "Feature branch advanced outside this verified integration journal")
        if before != head:
            require(record["phase"] == "COMMITTED", "Previously pushed feature ref no longer matches the receipt")
            git(repo, "push", "--porcelain", "github", f"{head}:refs/heads/{branch}")
        before = upstream(repo, branch)
        require(before == head, "GitHub did not confirm pushed commit SHA")
        if record["phase"] == "COMMITTED":
            record["phase"] = "PUSHED"
            persist()
        prs = drafts(repo, branch)
        if not prs:
            record["phase"] = "PR_CREATE_RESERVED"
            persist()
            run(("gh", "pr", "create", "--repo", EXPECTED_REPO, "--draft",
                 "--head", branch, "--base", "main",
                 "--title", f"WIP: Yoga 6 V{branch.removeprefix(BRANCH_PREFIX)} verified integration",
                 "--body", "Source-pinned Windows-tested feature changes for protected review."), repo)
            prs = drafts(repo, branch)
            reserved = True
            before = upstream(repo, branch)
    require(len(prs) == 1, "Missing or ambiguous GitHub pull request")
    pr = prs[0]
    require(pr["baseRefName"] == "main" and pr["headRefName"] == branch and pr["headRefOid"] == head
            and pr["isCrossRepository"] is False and (number := PR_URL.fullmatch(pr["url"])) is not None
            and pr["number"] == int(number[1]), "Pull request identity differs from verified source")
    if reserved:
        require(pr["state"] != "CLOSED", "Original reserved pull request closed without merge")
    require((pr["state"] == "OPEN" and before == head and (reserved or pr["isDraft"] is True))
            or (reserved and pr["state"] == "MERGED" and pr["isDraft"] is False and before in {None, head}),
            "Pull request cannot be reconciled with the original reservation")
    record["pr"] = pr["url"]
    record["phase"] = "COMPLETE"
    record["completed_utc"] = now()


def resume(repo, state_path, state):
    if not state["records"] or state["records"][-1]["phase"] == "COMPLETE":
        return None
    r = state["records"][-1]
    validate(repo, r.get("branch", EXPECTED_BRANCH), allow_merged=(r["phase"] == "PR_CREATE_RESERVED"))
    if r["phase"] in {"PREPARED", "INDEXED"}:
        r["commit"] = record_commit(repo, r, lambda: save(state_path, state))
        r["phase"] = "COMMITTED"
        save(state_path, state)
    if r["phase"] in {"COMMITTED", "PUSHED", "PR_CREATE_RESERVED"}:
        remote_and_pr(repo, r, lambda: save(state_path, state))
        save(state_path, state)
    require(r["phase"] == "COMPLETE", "Integration not settled")
    return r


def active_branch(state):
    branch = EXPECTED_BRANCH
    for number, row in enumerate(state.get("rollovers", []), 9):
        target = BRANCH_PREFIX + str(number)
        require(row["from"] == branch and row["to"] == target and number <= 999
                and row["phase"] in {"RESERVED", "COMPLETE"},
                "Invalid successor branch history")
        if row["phase"] == "RESERVED":
            require(row is state["rollovers"][-1], "Unsettled successor before later rollovers")
        else:
            branch = target
    return branch


def github_read(repo, endpoint):
    return json.loads(run(("gh", "api", "--hostname", "github.com", "--method", "GET",
                           f"repos/{EXPECTED_REPO}/{endpoint}"), repo).stdout)


def merged_proof(repo, branch, record, verify_ci):
    url = PR_URL.fullmatch(record["pr"])
    require(url is not None, "Original verified draft PR URL is unavailable")
    number = int(url[1])
    head = record["commit"]
    pull = github_read(repo, f"pulls/{number}")
    require(pull["number"] == number and pull["head"]["ref"] == branch
            and pull["head"]["sha"] == head and pull["head"]["repo"]["full_name"] == EXPECTED_REPO
            and pull["base"]["ref"] == "main" and pull["base"]["repo"]["full_name"] == EXPECTED_REPO,
            "Original PR branch, head or repository changed")
    if pull["state"] == "open":
        return None
    merged = pull.get("merge_commit_sha")
    require(pull["state"] == "closed" and pull.get("merged") is True and pull.get("merged_at")
            and pull.get("draft") is False and isinstance(merged, str) and OID.fullmatch(merged),
            "Original PR closed without a verifiable protected merge")
    main = github_read(repo, "branches/main")
    base = upstream(repo, "main")
    require(base and main["name"] == "main" and main["protected"] is True
            and main["commit"]["sha"] == base, "Protected main identity changed during observation")
    if git(repo, "cat-file", "-e", base + "^{commit}", allow_failure=True).returncode:
        git(repo, "fetch", "--no-tags", "--no-write-fetch-head", "github", "refs/heads/main")
    require(ancestor(repo, merged, base), "Original PR merge is outside protected main")

    def certify(pr_number, sha, feature, commit):
        parent, *others = git(repo, "rev-list", "--parents", "-n", "1", commit).stdout.split()[1:]
        require(not others and ancestor(repo, parent, sha)
                and git(repo, "rev-parse", sha + "^{tree}").stdout
                == git(repo, "rev-parse", commit + "^{tree}").stdout,
                "Protected squash merge differs from the exact verified feature tree")

        def fetch(endpoint):
            prefix = f"repos/{EXPECTED_REPO}/"
            require(endpoint.startswith(prefix), "CI attestation outside the registered repository")
            return github_read(repo, endpoint.removeprefix(prefix))

        return verify_ci(pr_number=pr_number, head_sha=sha, base_sha=parent,
                         merged_sha=commit, branch=feature, fetch=fetch, observed_main_sha=base)

    run_id = certify(number, head, branch, merged)
    proof = {"number": number, "head": head, "merge": merged, "base": base, "windows_run": run_id}
    if base != merged:
        pulls = github_read(repo, f"commits/{base}/pulls?per_page=100")
        require(isinstance(pulls, list) and len(pulls) < 100, "Incomplete protected main PR inventory")
        matches = [p for p in pulls if p.get("merge_commit_sha") == base and p.get("merged_at")]
        require(len(matches) == 1, "New protected main tip needs an attributable CI-certified merge")
        latest = matches[0]
        sha = latest["head"]["sha"]
        require(OID.fullmatch(sha), "New protected main PR head is invalid")
        if git(repo, "cat-file", "-e", sha + "^{commit}", allow_failure=True).returncode:
            require(type(latest["number"]) is int and latest["number"] > 0, "Invalid latest PR number")
            git(repo, "fetch", "--no-tags", "--no-write-fetch-head", "github", f"refs/pull/{latest['number']}/head")
        proof["base_windows_run"] = certify(latest["number"], sha, latest["head"]["ref"], base)
    require(upstream(repo, "main") == base, "Protected main moved during exact Windows CI attestation")
    return proof


def registry_successor(repo, original, target, load_registry):
    """Run the first successor check on the committed source, including original rule identities."""
    def snapshot(revision):
        rows = json.loads(git(repo, "show", f"{revision}:{REGISTRY}").stdout)["entries"]
        require(type(rows) is list and len(rows) == len({rule["id"] for rule in rows}),
                "Invalid recovery registry identity in committed source")
        return {rule["id"]: rule for rule in rows}

    before, current = snapshot(original), snapshot(target)
    require(before.items() <= current.items(), "Successor lost or changed an integrated recovery rule")
    working = repo / REGISTRY
    require({row["id"]: row for row in load_registry(working)["entries"]} == current,
            "Successor checkout registry differs from protected source")
    return {"task": "VERIFY_SUCCESSOR_RECOVERY_REGISTRY", "head": target,
            "original_rules": len(before), "verified_rules": len(current),
            "registry_sha256": sha(working), "controller_pid": os.getpid()}


def _trusted_package_import(repo):
    """Load the owner-pinned proof sources without a worktree import path or bytecode cache."""
    approved = {}
    for name, expected in PROOF_SOURCES.items():
        path = repo / "selenium_pipeline" / f"{name}.py"
        source = path.read_bytes().replace(b"\r\n", b"\n")
        require(hashlib.sha256(source).hexdigest() == expected, f"Proof module source pin changed: {name}")
        approved[name] = (path, source)

    namespace = "_yoga6_owner_pinned_proof"
    modules = {}
    try:
        for name, (path, source) in approved.items():
            module = ModuleType(f"{namespace}.{name}")
            module.__file__ = str(path)
            module.__package__ = namespace
            require(module.__name__ not in sys.modules, "Owner proof module namespace already occupied")
            modules[name] = sys.modules[module.__name__] = module
            exec(compile(source, str(path), "exec"), module.__dict__)
    finally:
        for module in modules.values():
            del sys.modules[module.__name__]
    return modules["recovery_registry"], modules["development_pending_merge_restart_bridge_v1"]


def unused_branch_base(repo, state, branch):
    main = upstream(repo, "main")
    rolls = state.get("rollovers", [])
    base = main
    if rolls:
        roll = rolls[-1]
        refreshes = roll.get("base_refreshes", [])
        settled = refreshes[-1] if refreshes else roll
        require(settled["phase"] == "COMPLETE", "Resume the reserved successor base refresh")
        base = settled["verified_task"]["head"]
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    require(main and head == base == main,
            "Exact protected main at the original branch base is required")
    require(upstream(repo, branch) is None and not drafts(repo, branch),
            "Unused successor already has a remote branch or pull request")
    return head


def refresh_unused_successor(repo, state_path, state, roll):
    refreshes = roll.get("base_refreshes", [])
    pending = refreshes[-1] if refreshes and refreshes[-1]["phase"] == "RESERVED" else None
    completed = refreshes[:-1] if pending else refreshes
    previous = (completed[-1] if completed else roll)["verified_task"]["head"]
    main = upstream(repo, "main")
    if pending is None and main == previous:
        return None

    branch = roll["to"]
    original = state["records"][-1]
    require(original["phase"] == "COMPLETE" and original.get("branch", EXPECTED_BRANCH) == roll["from"],
            "Unused successor lost its original integration receipt")
    require(not inventory(repo) and upstream(repo, branch) is None and not drafts(repo, branch),
            "Protected main refresh requires a clean unused successor")
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    prior_proofs = [pending["proof"], *pending.get("advances", [])] if pending else []
    admitted = [previous, *(item["base"] for item in prior_proofs)]
    require(head in admitted and git(repo, "rev-parse", f"refs/heads/{roll['from']}").stdout.strip()
            == original["commit"], "Unused successor or its original branch left the journaled source")

    registry, bridge = _trusted_package_import(repo)
    require(registry.lookup_mechanism(RECOVERY_KIND, UNUSED_SUCCESSOR_ADVANCED)
            == "REFRESH_CLEAN_UNUSED_SUCCESSOR_FROM_CERTIFIED_MAIN",
            "Unused successor refresh is absent from the trusted registry")
    proof = merged_proof(repo, roll["from"], original, bridge._verified_merged_ci)
    require(proof and all(proof[key] == roll["proof"][key] for key in ("number", "head", "merge"))
            and proof["base"] == upstream(repo, "main") and ancestor(repo, admitted[-1], proof["base"]),
            "Unused successor requires a verified protected main refresh")

    if pending is None:
        pending = {"phase": "RESERVED", "proof": proof, "reserved_utc": now()}
        roll.setdefault("base_refreshes", []).append(pending)
        save(state_path, state)
    elif proof["base"] != admitted[-1]:
        pending.setdefault("advances", []).append(proof)
        save(state_path, state)
    target = proof["base"]
    if head != target:
        git(repo, "merge", "--ff-only", "--no-edit", "--no-overwrite-ignore", target)
    require(git(repo, "branch", "--show-current").stdout.strip() == branch
            and git(repo, "rev-parse", "HEAD").stdout.strip() == target
            and upstream(repo, "main") == target and not inventory(repo),
            "Refreshed successor no longer matches the protected checkout")
    result = registry_successor(repo, previous, target, registry.load_registry)
    pending.update(phase="COMPLETE", verified_task=result, completed_utc=now())
    save(state_path, state)
    return {"status": "SUCCESSOR_BASE_REFRESHED", "branch": branch, "base": target,
            "dispatched_task": result}


def continue_branch(repo, state_path, state):
    branch = active_branch(state)
    rolls = state.get("rollovers", [])
    pending = rolls[-1] if rolls and rolls[-1]["phase"] == "RESERVED" else None
    current = git(repo, "branch", "--show-current").stdout.strip()
    require(current == branch or (pending and current == pending["to"]),
            "Checkout is outside the journaled successor branches")
    validate(repo, current, allow_merged=True)
    if not state["records"] or state["records"][-1].get("branch", EXPECTED_BRANCH) != branch:
        if rolls and (result := refresh_unused_successor(repo, state_path, state, rolls[-1])):
            return result
        parent = unused_branch_base(repo, state, branch)
        files = inventory(repo)
        if files:
            return {"status": "PENDING_SOURCE_TEST", "branch": branch,
                    "source_fingerprint": source_fingerprint(parent, files)}
        return {"status": "AWAITING_DISTINCT_TESTED_SOURCE", "branch": branch}
    record = state["records"][-1]
    require(record["phase"] == "COMPLETE", "Original integration is unsettled")
    registry, bridge = _trusted_package_import(repo)
    require(registry.lookup_mechanism(RECOVERY_KIND, "YOGA6_V8_MERGED_DRAFT_BLOCKS_CONTINUATION")
            == "ATTEST_PROTECTED_MERGE_AND_RESUME_SUCCESSOR_BRANCH",
            "Protected branch rollover is absent from the trusted registry")
    proof = merged_proof(repo, branch, record, bridge._verified_merged_ci)
    if proof is None:
        require(pending is None, "Reserved successor lost its original merge proof")
        require(git(repo, "diff", "--quiet", record["commit"], "--", REGISTRY,
                    allow_failure=True).returncode == 0, "Protected review registry changed")
        require(registry.lookup_mechanism(RECOVERY_KIND, REVIEW_BOUNDARY,
                                          path=repo / REGISTRY)
                == "WAIT_FOR_PROTECTED_MERGE_BEFORE_AUTHORING",
                "Protected review hold is absent from the trusted registry")
        return {"status": "AWAITING_PROTECTED_MERGE", "branch": branch}
    require(not inventory(repo), "Successor branch requires an unchanged clean checkout")
    target = BRANCH_PREFIX + str(9 + len(rolls) - int(pending is not None))
    require(target != current or pending is not None, "Successor already active without its original reservation")
    require(int(target.removeprefix(BRANCH_PREFIX)) <= 999 and not upstream(repo, target),
            "Successor branch is exhausted or already exists on GitHub")
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    require(upstream(repo, "main") == proof["base"], "Protected main changed before successor switch")
    if pending is None:
        require(head == record["commit"] and git(repo, "show-ref", "--verify", "--quiet",
                    f"refs/heads/{target}", allow_failure=True).returncode == 1 and not drafts(repo, target),
                "Source HEAD changed or successor branch identity already exists")
        pending = {"from": branch, "to": target, "proof": proof, "phase": "RESERVED",
                   "reserved_utc": now()}
        state.setdefault("rollovers", []).append(pending)
        save(state_path, state)
    original = pending["proof"]
    require(pending["to"] == target and all(original[key] == proof[key]
                for key in ("number", "head", "merge")),
            "Reserved successor lost the original PR, head or merge identity")
    bases = [row["base"] for row in (original, *pending.get("advances", []))]
    require(head in ([record["commit"]] if current == branch else bases),
            "Checkout left the original branch or the reserved successor bases")
    if proof["base"] != bases[-1]:
        # Main may move while the original reservation is on disk. The newly
        # attested tip must descend from the reserved base, even after a switch.
        require(registry.lookup_mechanism(RECOVERY_KIND, ADVANCED_RESERVATION)
                == "JOURNAL_CERTIFIED_FORWARD_SUCCESSOR_BASE",
                "Forward successor recovery is absent from the trusted registry")
        require(ancestor(repo, bases[-1], proof["base"]),
                "Protected main no longer descends from the reserved successor base")
        pending.setdefault("advances", []).append(proof)
        save(state_path, state)
    if current == branch:
        git(repo, "switch", "--no-guess", "--no-overwrite-ignore", "-c", target, proof["base"])
    elif head != proof["base"]:
        git(repo, "merge", "--ff-only", "--no-edit", "--no-overwrite-ignore", proof["base"])
    require(git(repo, "branch", "--show-current").stdout.strip() == target
            and git(repo, "rev-parse", "HEAD").stdout.strip() == proof["base"]
            and git(repo, "rev-parse", f"refs/heads/{branch}").stdout.strip() == record["commit"]
            and not inventory(repo), "Unverified successor checkout or changed original branch")
    # This check is read-only and can safely be re-observed if its receipt was interrupted.
    result = registry_successor(repo, record["commit"], proof["base"], registry.load_registry)
    pending.update(phase="COMPLETE", verified_task=result, completed_utc=now())
    save(state_path, state)
    return {"status": "ROLLED_OVER", "branch": target, "base": proof["base"],
            "dispatched_task": result}


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--repo", type=Path, required=True)
    a.add_argument("--state", type=Path, required=True)
    a.add_argument("--mode", choices=("resume", "admit", "continue"), required=True)
    a.add_argument("--test-log", type=Path)
    a.add_argument("--test-sha")
    a.add_argument("--fingerprint")
    x = a.parse_args()
    repo = x.repo.resolve(strict=True)
    state_path = x.state.resolve()
    require(repo.is_dir(), "No trusted repository")
    state = load(state_path)
    prior = resume(repo, state_path, state)
    if x.mode == "continue":
        print(json.dumps(continue_branch(repo, state_path, state)))
        return
    if x.mode == "resume":
        print(json.dumps({"status": "RESUMED" if prior else "NO_PENDING",
                          "commit": prior.get("commit") if prior else None}))
        return
    require(x.test_log is not None and x.test_sha is not None
            and x.fingerprint is not None and SHA.fullmatch(x.fingerprint),
            "Missing exact independent proof")
    branch = active_branch(state)
    require(not state.get("rollovers") or state["rollovers"][-1]["phase"] == "COMPLETE",
            "Resume the reserved successor before admitting source")
    validate(repo, branch)
    attest_test(x.test_log, x.test_sha)
    changes = inventory(repo)
    if not changes:
        print(json.dumps({"status": "NOTHING_TO_COMMIT"}))
        return
    previous = state["records"][-1] if state["records"] else None
    require(previous is None or previous.get("branch", EXPECTED_BRANCH) != branch,
            "Original verified draft is awaiting protected merge")
    parent = unused_branch_base(repo, state, branch)
    if source_fingerprint(parent, changes) != x.fingerprint:
        registry, _ = _trusted_package_import(repo)
        require(registry.lookup_mechanism(RECOVERY_KIND, TESTED_SOURCE_DRIFT)
                == "HOLD_INTEGRATION_WHEN_TESTED_SOURCE_INVENTORY_DIFFERS",
                "Tested source inventory hold is absent from the trusted registry")
        raise Held("Independently tested source fingerprint changed before integration")
    r = {"phase": "PREPARED", "branch": branch, "parent": parent, "fingerprint": x.fingerprint,
         "test_log": str(x.test_log.resolve(strict=True)), "test_sha": x.test_sha,
         "files": changes, "remote_before": None, "reserved_utc": now()}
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
    except (Held, OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"status": "INTEGRATION_HELD", "reason": str(exc)}))
        sys.exit(2)
