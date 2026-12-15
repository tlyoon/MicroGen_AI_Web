"""Freeze/test the exact HP source patch; never activates or publishes it."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from selenium_pipeline import development_hp_independent_qa_v1 as qa
from selenium_pipeline.development_hp_qa_process_v1 import encode, sha, regular, write_once, execute

TESTS = [
    "tests/test_development_hp_native_workflow_v1.py",
    "tests/test_development_hp_independent_qa_v1.py",
    "tests/test_development_portable_scheduler_v1.py",
    "tests/test_development_conditional_codex_supervisor_v1.py",
    "tests/test_development_portable_owner_enrollment_v1.py",
    "tests/test_development_zenbook_owner_identity_bridge.py",
    "tests/test_development_zenbook_owner_executor_v1.py",
    "tests/test_development_zenbook_native_supervisor_v1.py",
    "tests/test_development_zenbook_postworker_v1.py",
    "tests/test_development_windows_native_owner_recovery.py",
    "tests/test_development_five_gates_v1.py",
    "tests/test_development_zeno_governor_v1.py",
    "tests/test_development_zeno_live_code_v1.py",
    "tests/test_registry_pin_dependency_graph.py",
    "tests/test_recovery_registry_capacity_v2.py",
    "tests/test_recovery_integrity_baseline_20261201.py",
    "tests/test_universal_development_contract_v1.py",
    "tests/test_windows_only_ci_contract_v1.py",
    "tests/test_development_hp_bootstrap_continuation_v1.py",
    "tests/test_development_hp_ci_isolation_v1.py",
    "tests/test_development_autonomous_code_loop_v1.py",
    "tests/test_yoga6_v7_verified_git_integration.py",
    "tests/test_yoga6_v7_ci_followup.py",
    "tests/test_development_codex_quota_recovery_v1.py",
    "tests/test_development_hp_protected_integration_v1.py",
    "tests/test_development_ci_gated_merge_v1.py",
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--run-author", action="store_true")
    parser.add_argument("--scratch-parent", type=Path, help="Separate existing safe pool for author fixtures")
    parser.add_argument("--independent-request-template", type=Path,
                        help="Read-only prior ordinary-owner operands; creates a new unlaunched request")
    parser.add_argument("--independent-task", default="hp-bootstrap-cycle-closure-independent-20261212a",
                        help="Distinct reviewed independent task; staging never dispatches it")
    args = parser.parse_args()
    qa.require(type(args.independent_task) is str and qa.TASK.fullmatch(args.independent_task), "HP_INDEPENDENT_TASK_INVALID")
    repo, root = regular(args.repo.absolute(), directory=True), regular(args.evidence_root.absolute(), directory=True)
    qa.require(root != repo and repo not in root.parents and root not in repo.parents, "HP_EVIDENCE_OUTSIDE_SOURCE_REQUIRED")
    fixture_scratch = None
    if args.run_author:
        qa.require(args.scratch_parent is not None, "HP_SEPARATE_AUTHOR_SCRATCH_REQUIRED")
        qa.validate_scratch_parent(args.scratch_parent.absolute(), repo, root)
        fixture_scratch = qa.fresh_scratch(args.scratch_parent.absolute(), repo)
    before, patch = qa.source_binding(repo)
    qa.require(before["head"] == qa.BASE, "HP_REVIEWED_BASE_CHANGED_REVIEW_AND_RETEST")
    source_sha = sha(encode(before))
    for name, raw in ((source_sha + ".source.json", encode(before)), (sha(patch) + ".candidate.patch", patch)):
        path = root / name
        if not path.exists():
            write_once(path, raw)
        qa.require(regular(path).read_bytes() == raw, "HP_FROZEN_SOURCE_DRIFT")
    # This review packet grants no runtime custody, remote claim or dispatch.
    request = {"schema_version": 1, "base": before["head"], "source_sha256": source_sha,
               "patch_sha256": sha(patch), "tests": TESTS,
               "task": args.independent_task,
               "required_owner_custody": "Private ordinary-owner state and scratch outside shared runs; native ACL preflight required",
               "dispatch_started": False, "provider_calls": 0}
    write_once(root / (sha(encode(request)) + ".independent-review-request.json"), encode(request))
    qa_request = None
    if args.independent_request_template is not None:
        from selenium_pipeline.development_hp_qa_process_v1 import read_record
        template = read_record(args.independent_request_template.absolute())
        qa.require(set(template) == {"allow_public", "base", "expected_source_sha256", "independent", "scratch_parent",
            "state_root", "target", "task", "tests", "wheelhouse"}
            and template["independent"] is True and template["allow_public"] is False and template["target"] is None,
            "HP_REVIEW_TEMPLATE_SCOPE_CHANGED")
        qa.validate_scratch_parent(Path(template["scratch_parent"]), repo, Path(template["state_root"]))
        candidate = {**template, "base": before["head"], "expected_source_sha256": source_sha,
                     "task": request["task"], "tests": TESTS}
        qa.require(candidate["task"] != template["task"], "HP_NEW_INDEPENDENT_TASK_REQUIRED")
        raw = encode(candidate)
        output = root / (sha(raw) + ".qa-request.json")
        write_once(output, raw)
        qa_request = {"file": str(output), "sha256": sha(raw), "task": candidate["task"], "started": False,
            "argv": [sys.executable, "-I", "-B", str(repo / "scripts/Run-HPIndependentQA.py"), "--repo", str(repo),
                     "--request", str(output), "--request-sha256", sha(raw)]}
        bootstrap_root = str(Path(candidate["state_root"]) / ("bootstrap-" + candidate["task"]))
        qa_request["bootstrap"] = {"journal_directory_to_create_by_controller": bootstrap_root,
            "argv": [sys.executable, "-I", "-B", str(repo / "scripts/Continue-HPBootstrap.py"),
                     "--repo", str(repo), "--request", str(output), "--request-sha256", sha(raw),
                     "--source", str(root / (source_sha + ".source.json")), "--source-sha256", source_sha,
                     "--state-root", bootstrap_root, "--execute-qa"],
            "started": False, "requires_supervisor_installation": False,
            "controller_next_after_qa": "Independent source review/publish PR; resume same argv with --pr NUMBER. Protected merge and installation remain controller-owned effects."}
    checks = []
    if args.run_author:
        config = root / "empty.ini"
        write_once(config, b"[pytest]\n")
        commands = [
            [sys.executable, "-I", "-B", "-c",
             "import sys;from pathlib import Path;sys.path.insert(0,sys.argv.pop(1));report=Path(sys.argv.pop(1));"
             "from selenium_pipeline.development_hp_pytest_evidence_v1 import Reports;import pytest;"
             "raise SystemExit(pytest.main(sys.argv[1:],plugins=[Reports(report)]))", str(repo), str(root / "author-pytest-report.json"),
             "-q", "-s", "-p", "no:cacheprovider", "-c", str(config), "--rootdir", str(repo), "--confcutdir", str(repo),
             "--basetemp", str(fixture_scratch / "p"), *TESTS],
            [sys.executable, "-B", "-m", "unittest", "-v", "tests.test_universal_development_contract_v1"],
            [sys.executable, "-B", "scripts/Refresh-MicroGenRegistryIntegrityPins.py", "--repo", str(repo), "--check"],
            [sys.executable, "-B", "-m", "selenium_pipeline.development_universal_integration_contract_v1", "--check", "--repo", str(repo)],
        ]
        for index, argv in enumerate(commands):
            folder = root / ("author-check-" + str(index))
            folder.mkdir()
            result = execute(argv, cwd=repo, folder=folder, timeout=900, independent=False)
            checks.append({"folder": str(folder), "status": result["status"],
                           "exit_code": result["terminal"]["terminal"]["exit_code"] if result["terminal"] else None,
                           "terminal_sha256": sha(regular(folder / "terminal.json").read_bytes())})
            print(json.dumps(checks[-1]), flush=True)
    unchanged = qa.source_binding(repo)[0] == before
    record = {"status": "AUTHOR_TESTS_PASSED_EXTERNAL_INTEGRATION_HELD" if checks and unchanged and
              all(c["status"] == "TERMINAL" and c["exit_code"] == 0 for c in checks) else "HELD",
              "source_sha256": source_sha, "patch_sha256": sha(patch), "source_unchanged": unchanged,
              "author_checks": checks, "independent_qa_started": False,
              "unlaunched_independent_qa_request": qa_request,
              "prior_independent_handover": {"status": "HELD_PORTABLE_PATH_SHARED_WRITE_BEFORE_QA_START",
                 "log_sha256": "09b123bd4820b7f1483c27ca0cb9cc298070ff7238775c6c556fea243a0e2254"},
              "original_boot_incident": json.loads((repo / "tests/fixtures/hp_independent_qa_20261212/retained_boot_incident.json").read_bytes()),
              "original_subtest_incident": json.loads((repo / "tests/fixtures/hp_independent_qa_20261212/subtest_incident.json").read_bytes()),
              "source_milestone": "New exact-source independent QA and protected integration have no live-supervisor-installation prerequisite",
              "protected_pr_merged": False, "owner_pc_refreshed": False, "production_successor_dispatched": False,
              "provider_calls": 0, "live_activation_performed": False,
              "next": "CONTROLLER_INDEPENDENT_PRIVATE_CUSTODY_QA_EXACT_HEAD_CI_REVIEW_MERGE_AND_GUARDED_NATIVE_WITNESS"}
    raw = encode(record)
    output = root / (sha(raw) + ".handover.json")
    write_once(output, raw)
    print(json.dumps({**record, "receipt": str(output)}, sort_keys=True))
    return 0 if record["status"] == "AUTHOR_TESTS_PASSED_EXTERNAL_INTEGRATION_HELD" else 2


if __name__ == "__main__":
    raise SystemExit(main())
