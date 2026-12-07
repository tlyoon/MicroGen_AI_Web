"""Restart-safe technical post-Codex promotion; no replay of model requests.

Only reviewed, source-only TEST additions may be submitted automatically.
All protected CI, merge, runtime refresh and historical no-replay rules remain.
This controller does not approve scientific results or student publication.
"""
from __future__ import annotations

import ast
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from .development_five_gates_v1 import ContinuityHold, require
from .development_ci_gated_merge_v1 import inspect as inspect_exact_head
from .development_pending_merge_restart_bridge_v1 import _verified_merged_ci
from .development_session_bootstrap_v2 import GitHubDiscoveryUnavailable, gh_api
from .development_yoga6_automatic_admission_v1 import (
    OWNER as AUTOMATIC_OWNER, audit_reviewed_tree, candidates, has_coverage_gap, restored_candidate,
)
from .development_g3_reviewed_test_ast_v1 import (
    PROFILES as SOURCE_REVIEWED_PROFILES,
    approved_profile as independently_reviewed_source_profile,
    review as review_approved_source_test,
)
from .development_g3_bounded_pytest_ast_v2 import review as review_bounded_pytest_v2

REPO = "tlyoon/MicroGen_AI_Web"
CHECKS = {"offline-regressions", "Full offline suite (Windows, Python 3.12)"}
SOURCE = "selenium_pipeline/g3_pdf_caption_png_inventory_v1.py"
BASELINE = "tests/test_g3_pdf_caption_png_inventory_v1.py"
API_PREFIX = "repos/" + REPO
HEX40 = re.compile(r"[a-f0-9]{40}\Z")
HEX64 = re.compile(r"[a-f0-9]{64}\Z")
TASK_ID = re.compile(r"codex-[a-f0-9]{48}\Z")


def digest(value):
    return hashlib.sha256(value).hexdigest()


def git_blob(value):
    return hashlib.sha1(b"blob " + str(len(value)).encode() + b"\0" + value).hexdigest()


def execute(arguments, *, cwd, timeout=90):
    return subprocess.check_output(arguments, cwd=cwd, stderr=subprocess.PIPE, timeout=timeout)


def g(repo, *arguments):
    return execute(["git", *arguments], cwd=repo).decode().strip()


def trusted_test_only(task, evidence, body, *, automatic=None):
    """Review exact oracle bytes or the legacy deterministic AST profiles."""
    if "automatic_admission" in evidence:
        require(automatic is not None and automatic.task == task
                and evidence.get("exit") == 0 and digest(body) == evidence.get("result_sha256")
                and body == automatic.target_body, "POSTWORKER_AUTOMATIC_ORACLE_BYTES_CHANGED")
        return automatic_test_review(digest(body))
    if task.get("id") in SOURCE_REVIEWED_PROFILES:
        # Preserve the strict legacy review, but accept ordinary static pytest
        # forms for the two approved remaining G3 successor profiles.
        if task["id"] in (
            "codex-53393a3bd6ed5fba6bdb39457ec86fd18c5770df99d4b777",
            "codex-25c28c4dd9949fd41e45c00cc1abe163b726372f8a992444",
        ):
            pinned_profile=independently_reviewed_source_profile(task)
            return review_bounded_pytest_v2(task,evidence,body,pinned_profile)
        return review_approved_source_test(task,evidence,body)
    require(task["source"] == SOURCE and task["test"] == BASELINE
            and task["target"].startswith("tests/test_g3_")
            and task["target"].endswith(".py")
            and evidence.get("exit") == 0
            and re.fullmatch(HEX64, evidence.get("result_sha256", "")) is not None
            and digest(body) == evidence["result_sha256"]
            and len(body) < 16000, "POSTWORKER_OUTPUT_NOT_PINNED_TEST_ONLY")
    try:
        root = ast.parse(body.decode("utf-8"))
    except (UnicodeError, SyntaxError) as exc:
        raise ContinuityHold("POSTWORKER_PYTHON_SOURCE_UNREADABLE") from exc
    nodes = list(root.body)
    if nodes and isinstance(nodes[0], ast.Expr) and isinstance(nodes[0].value, ast.Constant) \
            and isinstance(nodes[0].value.value, str):
        nodes.pop(0)
    require(len(nodes) >= 3, "POSTWORKER_INDEPENDENT_TEST_COVERAGE_INCOMPLETE")
    module = nodes.pop(0)
    require(isinstance(module, ast.ImportFrom) and module.module == SOURCE[:-3].replace("/", ".")
            and module.level == 0 and len(module.names) == 1
            and module.names[0].name == "compare_g3_pdf_caption_png_inventory"
            and module.names[0].asname is None,
            "POSTWORKER_UNTRUSTED_IMPORT")
    seen = set()
    for fn in nodes:
        require(isinstance(fn, ast.FunctionDef) and fn.name.startswith("test_")
                and not fn.decorator_list and not fn.args.args and not fn.args.posonlyargs
                and not fn.args.kwonlyargs and not fn.args.vararg and not fn.args.kwarg
                and fn.returns is None and fn.name not in seen,
                "POSTWORKER_UNTRUSTED_TEST_STRUCTURE")
        seen.add(fn.name)
        assignments = 0
        accepted = set()
        for statement in fn.body:
            if isinstance(statement, ast.Assign):
                require(len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name)
                        and statement.targets[0].id == "result"
                        and assignments == 0 and isinstance(statement.value, ast.Call)
                        and isinstance(statement.value.func, ast.Name)
                        and statement.value.func.id == module.names[0].name
                        and len(statement.value.args) == 2 and not statement.value.keywords,
                        "POSTWORKER_UNTRUSTED_TEST_CALL")
                for array in statement.value.args:
                    require(isinstance(array, ast.List) and len(array.elts) <= 20
                            and all(isinstance(v, ast.Constant) and type(v.value) is str
                                    and re.fullmatch(r"[A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)*", v.value)
                                    for v in array.elts),
                            "POSTWORKER_UNTRUSTED_TEST_INPUT")
                assignments += 1
            elif isinstance(statement, ast.Assert):
                clause = statement.test
                require(statement.msg is None and isinstance(clause, ast.Compare)
                        and len(clause.ops) == 1 and isinstance(clause.ops[0], (ast.Is, ast.Eq))
                        and len(clause.comparators) == 1
                        and isinstance(clause.left, ast.Subscript)
                        and isinstance(clause.left.value, ast.Name)
                        and clause.left.value.id == "result"
                        and isinstance(clause.left.slice, ast.Constant)
                        and type(clause.left.slice.value) is str,
                        "POSTWORKER_UNTRUSTED_TEST_ASSERTION")
                field = clause.left.slice.value
                right = clause.comparators[0]
                require(field in {
                    "invalid_input", "technical_caption_coverage_match",
                    "missing_png_caption_ids", "orphan_png_caption_ids",
                    "independent_scientific_acceptance", "student_publication_authorized",
                } and (
                    (isinstance(right, ast.Constant) and type(right.value) is bool)
                    or (isinstance(right, ast.List) and all(
                        isinstance(v, ast.Constant) and type(v.value) is str for v in right.elts))
                ), "POSTWORKER_UNTRUSTED_TEST_ASSERTION")
                if field in ("independent_scientific_acceptance", "student_publication_authorized"):
                    require(isinstance(right, ast.Constant) and right.value is False,
                            "POSTWORKER_SCIENTIFIC_OR_PUBLICATION_FLAG_CHANGED")
                accepted.add(field)
            else:
                raise ContinuityHold("POSTWORKER_UNTRUSTED_TEST_STATEMENT")
        require(assignments == 1
                and {"invalid_input", "technical_caption_coverage_match",
                     "independent_scientific_acceptance", "student_publication_authorized"} <= accepted,
                "POSTWORKER_INDEPENDENT_TEST_ASSERTIONS_INCOMPLETE")
    require(len(seen) >= 2 and b"Fig_12A" in body and b"Fig_12a" in body
            and b"missing_png_caption_ids" in body and b"orphan_png_caption_ids" in body,
            "POSTWORKER_CASE_DISTINCTION_NOT_REPRODUCED")
    return {"review_kind": "DETERMINISTIC_INDEPENDENT_TECHNICAL_AST_REVIEW",
            "tests": len(seen), "result_sha256": digest(body),
            "scientific_acceptance": False, "student_publication": False}


def verified_source_review_ancestry(repo, task, reviewed_base, current_main):
    """Admit only an approved completed test across a protected unrelated repair.

    The caller separately verifies the GitHub protected-main identity, exact-head
    CI and clean checkout. Here independently prove Git ancestry and unchanged
    source/test bytes; NEVER permit new model sends, source edits or publication.
    """
    if reviewed_base == current_main:
        return {"status": "EXACT_ORIGINAL_REVIEWED_BASE"}
    require(independently_reviewed_source_profile(task) is not None
            and HEX40.fullmatch(reviewed_base or "")
            and HEX40.fullmatch(current_main or ""),
            "POSTWORKER_UNREVIEWED_SOURCE_MAIN_ADVANCE")
    execute(["git", "merge-base", "--is-ancestor", reviewed_base, current_main],
            cwd=repo, timeout=40)
    for key in ("source", "test"):
        pinned = execute(["git", "cat-file", "blob", current_main + ":" + task[key]],
                         cwd=repo, timeout=40)
        require(digest(pinned) == task[key + "_sha256"],
                "POSTWORKER_REVIEWED_SOURCE_CHANGED_AFTER_MERGE")
    return {"status": "PROTECTED_ANCESTOR_SOURCE_PINS_MATCH",
            "reviewed_base": reviewed_base, "current_main": current_main}


def get_file(api, path, commit):
    row = api(API_PREFIX + "/contents/" + path + "?ref=" + commit)
    require(row.get("encoding") == "base64" and type(row.get("content")) is str
            and row.get("type") == "file", "POSTWORKER_GITHUB_SOURCE_UNAVAILABLE")
    return base64.b64decode(row["content"], validate=False)


def candidate_prs(api, task_id):
    """Read every current PR page, including merged and closed candidates."""
    prs = []
    complete = False
    for page in range(1, 11):
        batch = api(API_PREFIX + f"/pulls?state=all&per_page=100&page={page}")
        require(type(batch) is list and len(batch) <= 100, "POSTWORKER_PR_PAGE_INVALID")
        prs.extend(pr for pr in batch
                   if task_id in (pr.get("body") or "")
                   and (pr.get("head", {}).get("repo") or {}).get("full_name") == REPO
                   and (pr.get("head", {}).get("ref") or "").startswith("feature/yoga6-"))
        if len(batch) < 100:
            complete = True
            break
    require(complete, "POSTWORKER_PR_INVENTORY_INCOMPLETE")
    require(len(prs) <= 1, "POSTWORKER_MULTIPLE_PR_CLAIMS")
    return prs


def verify_pr(api, task, evidence, pr, expected_main):
    require(pr.get("base", {}).get("ref") == "main"
            and pr.get("head", {}).get("repo", {}).get("full_name") == REPO
            and HEX40.fullmatch(pr.get("head", {}).get("sha", ""))
            and pr.get("state") in {"open", "closed"}
            and (pr.get("state") == "open" or pr.get("merged") is True),
            "POSTWORKER_PR_IDENTITY_INVALID")
    number = pr["number"]
    head = pr["head"]["sha"]
    files = api(API_PREFIX + f"/pulls/{number}/files?per_page=100")
    require(type(files) is list and len(files) == 2, "POSTWORKER_PR_SCOPE_CHANGED")
    paths = {entry["filename"]: entry for entry in files}
    manifest_paths = [p for p in paths if p.startswith("development_specs/change_reviews/")
                      and p.endswith(".json")]
    require(len(manifest_paths) == 1 and set(paths) == {task["target"], manifest_paths[0]}
            and all(v.get("status") == "added" for v in files),
            "POSTWORKER_PR_UNREVIEWED_FILE")
    require(paths[task["target"]].get("sha") == git_blob(
        get_file(api, task["target"], head)), "POSTWORKER_TARGET_BLOB_CHANGED")
    require(digest(get_file(api, task["target"], head)) == evidence["result_sha256"],
            "POSTWORKER_PR_RESULT_SHA_CHANGED")
    review = json.loads(get_file(api, manifest_paths[0], head))
    require(review.get("schema_version") == 1 and review.get("kind") == "new_capability"
            and review.get("source_task_id") == task["id"]
            and review.get("independent_test") == task["target"]
            and type(review.get("why_not_blocker_repair")) is str
            and len(review["why_not_blocker_repair"]) > 16,
            "POSTWORKER_REVIEW_MANIFEST_INVALID")
    automatic = evidence.get("automatic_admission")
    if automatic is not None:
        expected_review = reviewed_manifest(task, evidence, automatic_test_review(evidence["result_sha256"]))
        require(json.dumps(review, sort_keys=True) == json.dumps(expected_review, sort_keys=True),
                "POSTWORKER_AUTOMATIC_REVIEW_LINEAGE_CHANGED")
    if pr["merged"] is not True:
        require(pr["state"] == "open" and pr.get("base", {}).get("sha") == expected_main,
                "POSTWORKER_PR_BASE_DRIFT_REQUIRES_REVIEW")
        return {"status": "WAIT_PROTECTED_POSTWORKER_PR", "pr": number, "head": head,
                "result_sha256": evidence["result_sha256"]}
    merge = pr.get("merge_commit_sha")
    require(HEX40.fullmatch(merge or ""), "POSTWORKER_PROTECTED_MERGE_MISSING")
    if automatic is not None:
        # The protected squash may follow a certified unrelated main advance.
        # Derive its actual parent and match the full PR-head and merge trees.
        merged = api(API_PREFIX + "/git/commits/" + merge)
        parents = merged.get("parents", [])
        require(len(parents) == 1 and HEX40.fullmatch(parents[0].get("sha", "")),
                "POSTWORKER_AUTOMATIC_SQUASH_PARENT_UNVERIFIED")
        run_id = _verified_merged_ci(
            pr_number=number, head_sha=head, base_sha=parents[0]["sha"],
            merged_sha=merge, branch=pr["head"]["ref"], fetch=api,
            observed_main_sha=expected_main,
        )
        return {"status": "PROTECTED_POSTWORKER_MERGE_VERIFIED", "pr": number,
                "head": head, "merge_sha": merge, "ci_run": run_id,
                "result_sha256": evidence["result_sha256"]}
    runs = api(API_PREFIX + f"/actions/runs?head_sha={head}&event=pull_request&per_page=100")
    matches = [r for r in runs.get("workflow_runs", [])
               if r.get("head_sha") == head
               and r.get("name") == "MicroGen reliability regressions"
               and r.get("event") == "pull_request"
               and r.get("status") == "completed" and r.get("conclusion") == "success"]
    require(len(matches) == 1, "POSTWORKER_EXACT_HEAD_WINDOWS_CI_UNVERIFIED")
    ci = matches[0]
    jobs = api(API_PREFIX + f"/actions/runs/{ci['id']}/jobs?per_page=100")["jobs"]
    require(len(jobs) == 2 and {job["name"] for job in jobs} == CHECKS
            and all(job.get("status") == "completed" and job.get("conclusion") == "success"
                    for job in jobs), "POSTWORKER_CI_REQUIRED_JOB_NOT_PASSED")
    return {"status": "PROTECTED_POSTWORKER_MERGE_VERIFIED", "pr": number,
            "head": head, "merge_sha": merge, "ci_run": ci["id"],
            "result_sha256": evidence["result_sha256"]}


def automatic_test_review(result_sha):
    return {"review_kind": "INDEPENDENT_PROTECTED_POLICY_ORACLE_BYTE_MATCH",
            "result_sha256": result_sha, "scientific_acceptance": False,
            "student_publication": False}


def reviewed_manifest(task, evidence, review):
    gate = task["objective"][:2].upper()
    manifest = {
        "schema_version": 1, "kind": "new_capability",
        "summary": f"Independently reviewed, source-only {gate} technical regression: " + task["objective"],
        "independent_test": task["target"], "source_task_id": task["id"],
        "why_not_blocker_repair": (
            "Only a new synthetic test is added; no runtime handler or existing "
            "source failure mechanism is modified."),
        "technical_review": review,
        "reviewer_kind": review["review_kind"],
        "codex_model_exit": evidence["exit"],
        "student_publication_authorized": False,
        "independent_scientific_acceptance": False,
    }
    if "automatic_admission" in evidence:
        manifest["automatic_admission"] = evidence["automatic_admission"]
    return manifest


def reserve_write(state, task, evidence, operation, proof):
    intent = state / f"{task['id']}.{operation}.intent.json"
    try:
        with intent.open("xb") as stream:
            stream.write(json.dumps({"original_worker_sha256": digest(json.dumps(evidence, sort_keys=True).encode()),
                                     "operation": operation, "proof": proof}, sort_keys=True).encode())
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError as exc:
        raise ContinuityHold("POSTWORKER_WRITE_UNCERTAIN_NO_REPLAY") from exc


def verify_or_prepare_pr(repo, state, main, task, evidence, *, api=gh_api):
    """Existing PRs are reconciled read-only; test-only source may be staged once."""
    require(evidence.get("task_id") == task["id"]
            and HEX40.fullmatch(evidence.get("main_sha", "")) is not None
            and HEX64.fullmatch(evidence.get("log_sha256", "")) is not None,
            "POSTWORKER_EXECUTION_PROVENANCE_INVALID")
    worktree = Path(evidence["worktree"])
    require(worktree.is_dir() and worktree.resolve() == worktree
            and (state / (task["id"] + ".log")).is_file()
            and digest((state / (task["id"] + ".log")).read_bytes()) == evidence["log_sha256"],
            "POSTWORKER_ORIGINAL_LOG_CHANGED")
    target = worktree / task["target"]
    require(target.is_file() and not target.is_symlink()
            and digest(target.read_bytes()) == evidence["result_sha256"],
            "POSTWORKER_RESULT_FILE_CHANGED")
    automatic = None
    prior = None
    if "automatic_admission" in evidence:
        def pin(name):
            return execute(["git", "cat-file", "blob", f"{main}:{name}"], cwd=repo)

        execute(["git", "merge-base", "--is-ancestor", evidence["main_sha"], main], cwd=repo)
        automatic = restored_candidate(pin, AUTOMATIC_OWNER, task["id"], evidence)
        if automatic.reviewed_base is not None:
            prior = audit_reviewed_tree(repo, main, automatic, candidates(pin, AUTOMATIC_OWNER).values())
    review = trusted_test_only(task, evidence, target.read_bytes(), automatic=automatic)
    gate = task["objective"][:2].upper()
    prs = candidate_prs(api, task["id"])
    if prs:
        detail = api(API_PREFIX + f"/pulls/{prs[0]['number']}")
        result = verify_pr(api, task, evidence, detail, main)
        if result["status"] != "PROTECTED_POSTWORKER_MERGE_VERIFIED":
            # Protected GitHub branch rules, not a caller-supplied CI assertion,
            # decide whether auto-merge may settle the exact reviewed head.
            if detail.get("auto_merge") is None and detail.get("state") == "open":
                try:
                    ci = inspect_exact_head(pr_number=detail["number"], fetch=api)
                except GitHubDiscoveryUnavailable:
                    raise
                except ValueError:
                    return {**result, "status": "WAIT_EXACT_HEAD_WINDOWS_CI"}
                protected = api(API_PREFIX + "/branches/main")
                require(ci["head_sha"] == result["head"] and ci["base_sha"] == main
                        and protected.get("protected") is True
                        and protected.get("commit", {}).get("sha") == main,
                        "POSTWORKER_PROTECTED_CI_SOURCE_CHANGED")
                reserve_write(state, task, evidence, "merge", ci)
                execute(["gh", "pr", "merge", str(detail["number"]), "--repo", REPO,
                         "--auto", "--squash", "--match-head-commit", result["head"]],
                        cwd=repo, timeout=90)
            return result
        protected = api(API_PREFIX + "/branches/main")
        require(protected.get("protected") is True and protected["commit"]["sha"] == main
                and g(repo, "rev-parse", "HEAD") == main
                and not g(repo, "status", "--porcelain=v1", "--untracked-files=all"),
                "POSTWORKER_GUARDED_MAIN_REFRESH_PENDING")
        # For a test-only PR, exact clean main checkout is the guarded source cutover;
        # no native executable, model, or student publication is updated.
        require(digest(execute(["git", "cat-file", "blob", f"{main}:{task['target']}"],
                              cwd=repo)) == evidence["result_sha256"],
                "POSTWORKER_MERGED_TEST_BYTES_DIFFER")
        execute(["git", "merge-base", "--is-ancestor", result["merge_sha"], main], cwd=repo)
        return {**result, "status": "PROTECTED_POSTWORKER_INTEGRATED",
                "owner_refresh": "CLEAN_EXACT_MAIN_SOURCE_ONLY_NO_NATIVE_DELTA",
                "scientific_acceptance": False, "student_publication": False}
    if automatic is not None:
        require(not g(repo, "ls-tree", main, "--", task["target"]),
                "POSTWORKER_AUTOMATIC_TARGET_PRESENT_WITHOUT_REVIEWED_PR")
    branch = "feature/yoga6-postworker-" + task["id"][-16:]
    local_head = g(worktree, "rev-parse", "HEAD")
    original_branch = "work/yoga6-reviewed-" + task["id"]
    require(g(worktree, "branch", "--show-current") == original_branch,
            "POSTWORKER_SOURCE_WORKTREE_BRANCH_DRIFT")
    if local_head != evidence["main_sha"]:
        # A previous cycle may have committed/pushed successfully before its
        # PR response was lost. Inspect the exact remote ref; never re-Send.
        require(not g(worktree, "status", "--porcelain=v1", "--untracked-files=all")
                and digest(execute(["git", "cat-file", "blob",
                                    "HEAD:" + task["target"]], cwd=worktree)) == evidence["result_sha256"],
                "POSTWORKER_SUBMITTED_WORKTREE_CHANGED")
        remote = g(worktree, "ls-remote", "--heads", "github", branch)
        require(remote and remote.split()[0] == local_head,
                "POSTWORKER_REMOTE_HEAD_NOT_RECONCILED")
        # A unique remote branch is immutable for this task identity; before
        # any new PR write, refresh the complete PR inventory above.
        body = (f"Protected source-only {gate} regression from Codex task " + task["id"] +
                ". Independent deterministic review, Windows tests, exact-head "
                "CI, protected squash merge and guarded owner refresh required. "
                "Scientific acceptance and student publication remain false.")
        reserve_write(state, task, evidence, "pr", {"branch": branch, "head": local_head})
        execute(["gh", "pr", "create", "--repo", REPO, "--base", "main",
                 "--head", branch, "--title",
                 f"Add reviewed Yoga6 {gate} source-only tests for " + task["objective"],
                 "--body", body], cwd=repo, timeout=90)
        return {"status": "POSTWORKER_PR_CREATE_SUBMITTED_RECHECK_REMOTE",
                "branch": branch, "head": local_head}
    if automatic is None:
        verified_source_review_ancestry(repo, task, evidence["main_sha"], main)
    dirty = set(g(worktree, "status", "--porcelain=v1", "--untracked-files=all").splitlines())
    require(dirty == {"?? " + task["target"]}, "POSTWORKER_UNREVIEWED_WORKTREE_DELTA")
    # Only this reviewed synthetic test is safe for automatic independent execution.
    env = os.environ.copy()
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    for key in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTHONPATH"):
        env.pop(key, None)
    receipt_path = state / (task["id"] + ".independent-review.json")
    if automatic is not None:
        # Reproduce the witness from pinned main in fresh scratch. The worker
        # checkout can contain ignored files, so do not import tests from it.
        require(has_coverage_gap(automatic, pin, state, prior=prior),
                "POSTWORKER_AUTOMATIC_INDEPENDENT_QA_CHANGED")
    elif receipt_path.is_file():
        receipt = json.loads(receipt_path.read_bytes())
        require(receipt["sha256"] == evidence["result_sha256"] and receipt["tests_passed"] is True,
                "POSTWORKER_INDEPENDENT_REVIEW_RECEIPT_CHANGED")
    else:
        test_root = state / ("pytest_postworker_" + task["id"][-12:])
        result = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q",
                                "--basetemp", str(test_root), task["target"], task["test"]],
                                cwd=worktree, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=240)
        require(result.returncode == 0 and b"passed" in result.stdout
                and b"failed" not in result.stdout.lower(),
                "POSTWORKER_INDEPENDENT_WINDOWS_QA_FAILED")
        receipt_path.write_bytes(json.dumps({
            "sha256": evidence["result_sha256"], "tests_passed": True,
            "log_sha256": digest(result.stdout), "review": review,
        }, sort_keys=True).encode())
    manifest = "development_specs/change_reviews/yoga6_postworker_" + task["id"][-16:] + ".json"
    review_file = worktree / manifest
    require(not review_file.exists(), "POSTWORKER_REVIEW_MANIFEST_ALREADY_EXISTS")
    review_file.write_bytes(json.dumps(reviewed_manifest(task, evidence, review),
                                       sort_keys=True, indent=2).encode() + b"\n")
    execute(["git", "add", "--", task["target"], manifest], cwd=worktree)
    require(set(g(worktree, "diff", "--cached", "--name-only").splitlines())
            == {task["target"], manifest}, "POSTWORKER_STAGED_SOURCE_CHANGED")
    execute(["git", "diff", "--cached", "--check"], cwd=worktree)
    execute(["git", "commit", "-m", f"Add independently reviewed {gate} source-only test " + task["objective"]],
            cwd=worktree)
    require(digest(execute(["git", "cat-file", "blob", f"HEAD:{task['target']}"],
                           cwd=worktree)) == evidence["result_sha256"]
            and not g(worktree, "status", "--porcelain=v1", "--untracked-files=all"),
            "POSTWORKER_COMMITTED_RESULT_MISMATCH")
    remote_ref = g(worktree, "ls-remote", "--heads", "github", branch)
    current = g(worktree, "rev-parse", "HEAD")
    if remote_ref:
        require(remote_ref.split()[0] == current, "POSTWORKER_REMOTE_BRANCH_COLLISION")
    else:
        reserve_write(state, task, evidence, "push", {"branch": branch, "head": current})
        execute(["git", "push", "github", "HEAD:refs/heads/" + branch],
                cwd=worktree, timeout=120)
    return {"status": "POSTWORKER_BRANCH_SUBMITTED", "branch": branch,
            "head": current, "result_sha256": evidence["result_sha256"]}



def guarded_owner_refresh_for_test_only(repo, state, main, task, evidence, *, api=gh_api):
    """Reconcile only an exact, CI-accepted test-only PR before owner fast-forward.

    This does not install native executables or grant science/publication acceptance.
    Code PRs, dirty source, altered tests, ambiguous CI and unrelated new main
    revisions require verified ancestry and unmodified SHA-pinned reviewed source.
    """
    current = g(repo, "rev-parse", "HEAD")
    require(g(repo, "branch", "--show-current") == "work/yoga6-outcome-longhorizon-v12"
            and not g(repo, "status", "--porcelain=v1", "--untracked-files=all"),
            "POSTWORKER_GUARDED_OWNER_DIRTY_OR_WRONG_BRANCH")
    if current == main:
        return {"status": "ALREADY_ON_PROTECTED_MAIN", "main_sha": main}
    require(((task["source"] == SOURCE and task["test"] == BASELINE
               and task["target"].startswith("tests/test_g3_"))
             or independently_reviewed_source_profile(task) is not None),
            "POSTWORKER_UNREVIEWED_MAIN_ADVANCE")
    verified_source_review_ancestry(repo, task, evidence.get("main_sha"), current)
    prs = candidate_prs(api, task["id"])
    require(len(prs) == 1, "POSTWORKER_MERGED_PR_NOT_IDENTIFIED")
    pr = api(API_PREFIX + f"/pulls/{prs[0]['number']}")
    require(pr.get("merged") is True, "POSTWORKER_PR_NOT_MERGED")
    proof = verify_pr(api, task, evidence, pr, main)
    require(proof["status"] == "PROTECTED_POSTWORKER_MERGE_VERIFIED"
            and proof["merge_sha"] == main,
            "POSTWORKER_MAIN_CONTAINS_UNREVIEWED_COMMITS")
    protected = api(API_PREFIX + "/branches/main")
    require(protected.get("protected") is True
            and protected.get("commit", {}).get("sha") == main,
            "POSTWORKER_CURRENT_MAIN_UNPROTECTED_OR_MOVED")
    changed = api(API_PREFIX + f"/pulls/{pr['number']}/files?per_page=100")
    review_path = next((item["filename"] for item in changed
                        if item["filename"].startswith("development_specs/change_reviews/")), None)
    require(review_path and len(changed) == 2, "POSTWORKER_REFRESH_REVIEW_SOURCE_MISSING")
    # Only a validated source-only code review and exactly two added files
    # may use this automatic owner refresh path.
    execute(["git", "fetch", "--no-tags", "github", "main"], cwd=repo, timeout=120)
    require(g(repo, "rev-parse", "FETCH_HEAD") == main,
            "POSTWORKER_FETCHED_MAIN_CHANGED")
    execute(["git", "merge-base", "--is-ancestor", current, main], cwd=repo)
    delta = execute(["git", "diff", "--name-status", current, main], cwd=repo).decode().strip()
    names = {tuple(line.split("\t", 1)) for line in delta.splitlines()}
    require(names == {("A", task["target"]), ("A", review_path)},
            "POSTWORKER_MAIN_REFRESH_SCOPE_NOT_TEST_ONLY")
    execute(["git", "merge", "--ff-only", main], cwd=repo, timeout=120)
    require(g(repo, "rev-parse", "HEAD") == main
            and not g(repo, "status", "--porcelain=v1", "--untracked-files=all")
            and digest(execute(["git", "cat-file", "blob", f"{main}:{task['target']}"],
                               cwd=repo)) == evidence["result_sha256"],
            "POSTWORKER_OWNER_REFRESH_NOT_VERIFIED")
    receipt = {
        "status": "GUARDED_TEST_ONLY_OWNER_SOURCE_REFRESH_VERIFIED",
        "task_id": task["id"], "pr": pr["number"], "old_main": current,
        "new_main": main, "head": proof["head"], "ci_run": proof["ci_run"],
        "result_sha256": evidence["result_sha256"],
        "student_publication_authorized": False,
        "independent_scientific_acceptance": False,
    }
    receipt_path = state / ("guarded_refresh_" + task["id"][-16:] + ".json")
    body = json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode()
    try:
        with receipt_path.open("xb") as stream:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError:
        require(receipt_path.read_bytes() == body,
                "POSTWORKER_SOURCE_REFRESH_RECEIPT_TAMPERED")
    return receipt
