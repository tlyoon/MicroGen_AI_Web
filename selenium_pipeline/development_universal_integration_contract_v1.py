"""Repository-wide MicroGen development contract, independent of chat session/PC.

This is a *read-only* admission and continuation gate. It NEVER makes a model
request, GitHub mutation, merges, paid API call, PC cutover or student release.
All transition facts must be independently attested by the existing owner
controllers. A plan returned here is NOT evidence that work was performed.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re

CONTRACT_ID = "MICROGEN_UNIVERSAL_VERIFIED_INTEGRATION_AND_CONTINUATION_V1"
POLICY = "development_specs/universal_verified_code_continuation_contract_v1.json"
AGENT = "AGENTS.md"
DOCUMENT = "docs/MicroGen_Universal_Verified_Code_Integration_and_Continuation_Contract_20261204.md"
REQUIRED_STAGES = (
    "DEVELOP", "TEST", "REVIEW", "EXACT_HEAD_WINDOWS_CI",
    "PROTECTED_MERGE", "VERIFY_MERGED_SOURCE", "GUARDED_MAIN_REFRESH",
    "SELECT_DISTINCT_NEXT_TASK", "DISPATCH_AND_VERIFY_START",
)
REQUIRED_CHECKS = ("offline-regressions", "Full offline suite (Windows, Python 3.12)")
SHA = re.compile(r"[0-9a-f]{40}\Z")
EXPECTED_INVARIANTS = (
    "source_from_current_main", "isolated_worktree", "independent_windows_tests",
    "historical_recovery_review", "review_before_pr",
    "exact_current_pr_head_and_base_ci", "protected_git_main_merge",
    "no_force_push_or_ci_bypass", "verify_merged_commit_and_files",
    "guarded_owner_pc_refresh", "stale_main_requires_branch_refresh_and_retest",
    "new_task_id_and_worker_start_evidence", "durable_restart_safe_journal",
    "no_uncertain_model_or_remote_write_replay",
    "preserve_scientific_acoustic_video_publication_gates",
    "no_new_paid_provider_permission", "preserve_authorized_pc_roles",
    "no_manual_nudge_for_authorized_steps",
)

class ContractViolation(ValueError):
    """A required current-main contract or source/transition proof is missing."""

def require(condition: bool, reason: str) -> None:
    if not condition:
        raise ContractViolation(reason)

def load_contract(repo: Path) -> dict:
    """Fail closed when a fresh PC/session lacks any authoritative repository item."""
    repo = Path(repo).resolve()
    require(repo.is_dir(), "REPOSITORY_UNAVAILABLE")
    files = (repo / POLICY, repo / AGENT, repo / DOCUMENT)
    for f in files:
        require(f.is_file() and not f.is_symlink() and f.resolve().is_relative_to(repo),
                "UNTRACKED_OR_MISSING_UNIVERSAL_CONTRACT")
    path, agents, doc = files
    require(0 < path.stat().st_size < 16000 and agents.stat().st_size < 13000
            and doc.stat().st_size < 24000, "UNIVERSAL_CONTRACT_SIZE_INVALID")
    try:
        policy = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeError) as exc:
        raise ContractViolation("UNIVERSAL_CONTRACT_UNREADABLE") from exc
    require(isinstance(policy, dict) and policy.get("schema_version") == 1
            and policy.get("contract_id") == CONTRACT_ID
            and policy.get("repository") == "tlyoon/MicroGen_AI_Web"
            and policy.get("source_of_truth") == "protected_GitHub_main"
            and policy.get("platform") == "Windows"
            and policy.get("scope") == "all_sessions_and_authorized_windows_pcs",
            "UNIVERSAL_CONTRACT_IDENTITY_DRIFT")
    require(policy.get("stages") == list(REQUIRED_STAGES)
            and policy.get("required_ci_jobs") == list(REQUIRED_CHECKS)
            and isinstance(policy.get("invariants"), dict)
            and set(policy["invariants"]) == set(EXPECTED_INVARIANTS)
            and all(policy["invariants"][key] is True for key in EXPECTED_INVARIANTS),
            "UNIVERSAL_MANDATORY_STAGE_OR_SAFETY_DRIFT")
    from .development_conditional_codex_supervisor_v1 import POLICY as conditional_policy
    require(policy.get("conditional_codex") == conditional_policy,
            "CONDITIONAL_CODEX_SUPERVISION_POLICY_DRIFT")
    from .development_hp_protected_integration_v1 import load_policy as load_l1_policy
    load_l1_policy(repo)
    require(policy.get("blocked_status") == "HELD_WITH_GROUNDED_REASON_AND_PERSISTED_SAFE_NEXT_ACTION",
            "UNIVERSAL_HOLD_CONTRACT_DRIFT")
    agent_text = agents.read_text(encoding="utf-8")
    doc_text = doc.read_text(encoding="utf-8")
    require("every ChatGPT/Codex" in agent_text
            and POLICY in agent_text
            and "Protected merge" in agent_text + doc_text
            and "guarded source refresh" in (agent_text + doc_text).lower()
            and "distinct" in doc_text.lower(),
            "AGENT_OR_UNIVERSAL_DOCUMENT_MISSING_HANDOFF")
    return policy

def _sha(value) -> bool:
    return isinstance(value, str) and bool(SHA.fullmatch(value))

def next_required_action(facts: dict) -> str:
    """Find the mandatory stage from independently verified *facts*, not guesses.

    The caller MUST verify GitHub/main/check-run/owner runtime evidence itself
    before supplying facts. This pure function cannot grant permissions or mark
    GitHub actions successful. It refuses to call a work item complete before
    the merge, live source refresh, and distinct next-task dispatch receipts.
    """
    require(type(facts) is dict, "UNTRUSTED_CYCLE_FACTS")
    remote = facts.get("remote_main_sha")
    local = facts.get("local_main_sha")
    require(_sha(remote) and _sha(local), "MAIN_IDENTITY_UNAVAILABLE")
    if facts.get("uncertain_remote_operation") is True:
        return "RECONCILE_UNCERTAIN_REMOTE_ACTION_NO_REPLAY"
    if facts.get("unauthorized_or_unsafe") is True:
        return "HELD_AUTHORIZATION_OR_SAFETY"
    state = facts.get("pr_state", "NONE")
    require(state in ("NONE", "OPEN", "MERGED"), "PR_STATE_UNTRUSTED")
    if state == "MERGED":
        # A merged PR is only evidence of a code merge, NOT source deployment.
        require(_sha(facts.get("merge_sha")), "PROTECTED_MERGE_IDENTITY_MISSING")
        if facts.get("merge_attested") is not True or facts.get("merged_source_attested") is not True:
            return "VERIFY_PROTECTED_MERGE_AND_MERGED_SOURCE"
        if facts.get("merge_ancestor_of_current_main") is not True:
            return "RECONCILE_PROTECTED_MAIN_ANCESTRY"
        if local != remote or facts.get("guarded_runtime_sha") != remote \
                or facts.get("guarded_owner_attested") is not True:
            return "GUARDED_REFRESH_FROM_VERIFIED_CURRENT_MAIN"
        task = facts.get("successor_task_id")
        old_task = facts.get("completed_task_id")
        consumed = facts.get("previous_task_ids", [])
        require(type(consumed) is list and len(consumed) <= 10000
                and all(isinstance(item, str) and item.strip() for item in consumed),
                "INVALID_CROSS_PC_TASK_HISTORY")
        if not isinstance(task, str) or not task.strip() or task == old_task \
                or task in consumed or facts.get("successor_authorized") is not True:
            return "SELECT_DISTINCT_AUTHORIZED_SUCCESSOR"
        started = facts.get("successor_start_receipt")
        if not isinstance(started, dict) or started.get("task_id") != task \
                or started.get("source_main_sha") != remote \
                or not isinstance(started.get("owner_pc"), str) \
                or not started["owner_pc"].strip() \
                or not isinstance(started.get("claim_id"), str) \
                or not started["claim_id"].strip() \
                or started.get("worker_acknowledged") is not True:
            return "DISPATCH_AND_VERIFY_SUCCESSOR_START"
        return "CONTINUE_VERIFIED_NEXT_TASK"
    # Do not begin another candidate on a stale/dirty main.
    if local != remote:
        return "RECONCILE_AND_REFRESH_MAIN_WITHOUT_OVERWRITE"
    if facts.get("local_clean") is not True and state == "NONE":
        return "PRESERVE_DIRTY_SOURCE_AND_RECONCILE"
    if state == "NONE" and not facts.get("candidate_head_sha"):
        return "SELECT_DISTINCT_AUTHORIZED_SOURCE_TASK"
    if not _sha(facts.get("candidate_head_sha")) or not _sha(facts.get("candidate_base_sha")):
        return "VERIFY_ISOLATED_CANDIDATE_SOURCE"
    if facts["candidate_base_sha"] != remote:
        return "REFRESH_REVIEWED_BRANCH_AND_RETEST"
    if facts.get("independent_windows_tests_passed") is not True:
        return "RUN_INDEPENDENT_WINDOWS_TESTS"
    if facts.get("source_review_passed") is not True:
        return "REVIEW_SOURCE_TESTS_AND_HISTORICAL_FAILURES"
    if state == "NONE":
        return "CREATE_REVIEWED_PR_WITH_DURABLE_JOURNAL"
    if facts.get("pr_head_sha") != facts["candidate_head_sha"] \
            or facts.get("pr_base_sha") != remote:
        return "REFRESH_REVIEWED_BRANCH_AND_RETEST"
    checks = facts.get("windows_ci")
    if not isinstance(checks, dict) or checks.get("head_sha") != facts["pr_head_sha"] \
            or checks.get("base_sha") != remote:
        return "VERIFY_EXACT_HEAD_WINDOWS_CI"
    statuses = checks.get("jobs")
    if not isinstance(statuses, dict) or set(statuses) != set(REQUIRED_CHECKS):
        return "VERIFY_EXACT_HEAD_WINDOWS_CI"
    if any(statuses.get(job) == "failure" for job in REQUIRED_CHECKS):
        return "REPAIR_FAILED_WINDOWS_CI_AND_RETEST"
    if any(statuses.get(job) != "success" for job in REQUIRED_CHECKS):
        return "WAIT_FOR_EXACT_HEAD_WINDOWS_CI"
    if facts.get("protected_main_rules_attested") is not True:
        return "VERIFY_PROTECTED_MAIN_RULES"
    return "MERGE_PROTECTED_PR_THEN_VERIFY"

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    require(args.check, "EXPLICIT_CHECK_REQUIRED")
    result = load_contract(args.repo)
    print(json.dumps({"status":"UNIVERSAL_CONTRACT_VERIFIED",
                      "id":result["contract_id"],"platform":result["platform"],
                      "mandatory_stages":len(result["stages"])}))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
