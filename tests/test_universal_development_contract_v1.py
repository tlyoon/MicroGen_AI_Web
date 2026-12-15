"""Windows-only repository/transition regression for all-session MicroGen contract.

All transition facts are synthetic; no GitHub mutation, browser, paid API or PC
deployment occurs. Actual Windows CI and protected branch rules remain separate.
"""
from __future__ import annotations
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from selenium_pipeline import development_universal_integration_contract_v1 as gate

ROOT=Path(__file__).resolve().parents[1]
A="a"*40
B="b"*40
C="c"*40

def scenario(**overrides):
    original={
        "remote_main_sha": A,
        "local_main_sha": A,
        "local_clean": True,
        "candidate_head_sha": B,
        "candidate_base_sha": A,
        "independent_windows_tests_passed": True,
        "source_review_passed": True,
        "pr_state": "OPEN",
        "pr_head_sha": B,
        "pr_base_sha": A,
        "windows_ci": {
            "head_sha": B,"base_sha": A,
            "jobs": {x:"success" for x in gate.REQUIRED_CHECKS},
        },
        "protected_main_rules_attested": True,
    }
    original.update(overrides)
    return original

class UniversalContractTests(unittest.TestCase):
    def test_repo_policy_and_instructions_are_readable_on_all_sessions(self):
        policy=gate.load_contract(ROOT)
        self.assertEqual(policy["contract_id"],gate.CONTRACT_ID)
        self.assertEqual(policy["required_ci_jobs"],list(gate.REQUIRED_CHECKS))
        self.assertEqual(policy["platform"],"Windows")
        self.assertIn("every ChatGPT/Codex",(ROOT/"AGENTS.md").read_text("utf8"))
        self.assertIn("Google", (ROOT/"README.md").read_text("utf8"))
    def test_policy_fails_closed_on_missing_or_edited_authority(self):
        with tempfile.TemporaryDirectory() as d:
            tmp=Path(d)
            from tests.hp_ci_fixture_support_v1 import contract_fixture_paths
            for rel in contract_fixture_paths():
                dest=tmp/rel;dest.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(ROOT/rel,dest)
            gate.load_contract(tmp)
            data=json.loads((tmp/gate.POLICY).read_text("utf8"))
            data["invariants"]["exact_current_pr_head_and_base_ci"]=False
            (tmp/gate.POLICY).write_text(json.dumps(data),encoding="utf8")
            with self.assertRaisesRegex(gate.ContractViolation,"SAFETY_DRIFT"):
                gate.load_contract(tmp)
            shutil.copy2(ROOT/gate.POLICY,tmp/gate.POLICY)
            (tmp/gate.AGENT).unlink()
            with self.assertRaisesRegex(gate.ContractViolation,"MISSING"):
                gate.load_contract(tmp)
    def test_windows_ci_and_shared_development_supervisor_enforce_policy(self):
        wf=(ROOT/".github/workflows/microgen-reliability-tests.yml").read_text("utf8")
        self.assertIn("windows-latest",wf)
        self.assertIn("tests.test_universal_development_contract_v1",wf)
        self.assertNotIn("ubuntu-latest",wf)
        src=(ROOT/"selenium_pipeline/development_autonomous_code_loop_v1.py").read_text("utf8")
        self.assertIn("load_contract",src)
        self.assertIn("load_contract(Path(__file__).resolve().parents[1])",src)
        self.assertIn("source_sync_fn",src)
        self.assertIn("promote_fn",src)
        self.assertIn("deploy_fn",src)
        self.assertIn("select_fn",src)
        yoga=(ROOT/"scripts/Run-Yoga6V12AutonomousController.ps1").read_text("utf8")
        self.assertIn("UNIVERSAL_DEVELOPMENT_CONTRACT_UNVERIFIED",yoga)
        self.assertIn("development_universal_integration_contract_v1 --check --repo",yoga)
    def test_full_ci_is_required_even_if_offline_job_passes(self):
        f=scenario()
        f["windows_ci"]["jobs"][gate.REQUIRED_CHECKS[1]]="in_progress"
        self.assertEqual(gate.next_required_action(f),"WAIT_FOR_EXACT_HEAD_WINDOWS_CI")
        f["windows_ci"]["jobs"][gate.REQUIRED_CHECKS[1]]="failure"
        self.assertEqual(gate.next_required_action(f),"REPAIR_FAILED_WINDOWS_CI_AND_RETEST")
        f["windows_ci"]["jobs"][gate.REQUIRED_CHECKS[1]]="success"
        self.assertEqual(gate.next_required_action(f),"MERGE_PROTECTED_PR_THEN_VERIFY")
    def test_wrong_ci_head_or_base_never_merges(self):
        for wrong in ({"head_sha": C},{"base_sha":C}):
            f=scenario()
            f["windows_ci"].update(wrong)
            self.assertEqual(gate.next_required_action(f),"VERIFY_EXACT_HEAD_WINDOWS_CI")
    def test_new_main_requires_refresh_and_retest(self):
        f=scenario(remote_main_sha=C)
        self.assertEqual(gate.next_required_action(f),"RECONCILE_AND_REFRESH_MAIN_WITHOUT_OVERWRITE")
        f["local_main_sha"]=C
        self.assertEqual(gate.next_required_action(f),"REFRESH_REVIEWED_BRANCH_AND_RETEST")
        f["candidate_base_sha"]=C
        self.assertEqual(gate.next_required_action(f),"REFRESH_REVIEWED_BRANCH_AND_RETEST")
        f["pr_base_sha"]=C
        self.assertEqual(gate.next_required_action(f),"VERIFY_EXACT_HEAD_WINDOWS_CI")
    def test_uncertain_external_write_is_reconciled_without_replay(self):
        f=scenario(uncertain_remote_operation=True)
        self.assertEqual(gate.next_required_action(f),"RECONCILE_UNCERTAIN_REMOTE_ACTION_NO_REPLAY")
        self.assertEqual(gate.next_required_action(scenario(unauthorized_or_unsafe=True)),
                         "HELD_AUTHORIZATION_OR_SAFETY")
    def test_unreviewed_or_untested_source_must_not_publish(self):
        f=scenario(independent_windows_tests_passed=False)
        self.assertEqual(gate.next_required_action(f),"RUN_INDEPENDENT_WINDOWS_TESTS")
        f=scenario(source_review_passed=False)
        self.assertEqual(gate.next_required_action(f),"REVIEW_SOURCE_TESTS_AND_HISTORICAL_FAILURES")
        f=scenario(protected_main_rules_attested=False)
        self.assertEqual(gate.next_required_action(f),"VERIFY_PROTECTED_MAIN_RULES")
    def test_merging_does_not_equal_merged_source_proof(self):
        f=scenario(pr_state="MERGED",merge_sha=C)
        self.assertEqual(gate.next_required_action(f),"VERIFY_PROTECTED_MERGE_AND_MERGED_SOURCE")
        f.update(merge_attested=True,merged_source_attested=True)
        self.assertEqual(gate.next_required_action(f),"RECONCILE_PROTECTED_MAIN_ANCESTRY")
    def test_merge_requires_guarded_refresh_even_after_ci(self):
        f=scenario(pr_state="MERGED",merge_sha=C,merge_attested=True,
                   merged_source_attested=True,merge_ancestor_of_current_main=True)
        self.assertEqual(gate.next_required_action(f),"GUARDED_REFRESH_FROM_VERIFIED_CURRENT_MAIN")
        f.update(guarded_runtime_sha=A,guarded_owner_attested=True,completed_task_id="job_13")
        self.assertEqual(gate.next_required_action(f),"SELECT_DISTINCT_AUTHORIZED_SUCCESSOR")
        f.update(successor_task_id="job_13",successor_authorized=True,
                 successor_start_receipt={"task_id":"job_13","source_main_sha":A,
                   "owner_pc":"yoga6","claim_id":"claim13","worker_acknowledged":True})
        self.assertEqual(gate.next_required_action(f),"SELECT_DISTINCT_AUTHORIZED_SUCCESSOR")
        f.update(successor_task_id="job_14",successor_start_receipt=None)
        self.assertEqual(gate.next_required_action(f),"DISPATCH_AND_VERIFY_SUCCESSOR_START")
        f["successor_start_receipt"]={
            "task_id":"job_14","source_main_sha":A,"owner_pc":"yoga6",
            "claim_id":"claim14","worker_acknowledged":True}
        self.assertEqual(gate.next_required_action(f),"CONTINUE_VERIFIED_NEXT_TASK")
        f["previous_task_ids"]=["job_14"]
        self.assertEqual(gate.next_required_action(f),"SELECT_DISTINCT_AUTHORIZED_SUCCESSOR")
        f["previous_task_ids"]=[]
        f["successor_start_receipt"]["source_main_sha"]=B
        self.assertEqual(gate.next_required_action(f),"DISPATCH_AND_VERIFY_SUCCESSOR_START")
    def test_dirty_main_and_missing_main_identity_refuse_new_job(self):
        f=scenario(pr_state="NONE",candidate_head_sha=None,local_clean=False)
        self.assertEqual(gate.next_required_action(f),"PRESERVE_DIRTY_SOURCE_AND_RECONCILE")
        f["local_clean"]=True
        self.assertEqual(gate.next_required_action(f),"SELECT_DISTINCT_AUTHORIZED_SOURCE_TASK")
        f["remote_main_sha"]="bad"
        with self.assertRaisesRegex(gate.ContractViolation,"MAIN_IDENTITY_UNAVAILABLE"):
            gate.next_required_action(f)
    def test_manifest_cannot_relax_safety_or_allow_non_windows(self):
        policy=gate.load_contract(ROOT)
        self.assertTrue(all(v is True for v in policy["invariants"].values()))
        self.assertFalse(any("ubuntu" in x.lower() for x in policy["required_ci_jobs"]))
        self.assertIn("protected_git_main_merge",policy["invariants"])
        self.assertIn("no_uncertain_model_or_remote_write_replay",policy["invariants"])
        self.assertIn("no_new_paid_provider_permission",policy["invariants"])
        self.assertIn("new_task_id_and_worker_start_evidence",policy["invariants"])
if __name__=="__main__":
    unittest.main()


def test_registered_contract_fixture_inventory_is_complete_and_real_policy_required():
    from tests.hp_ci_fixture_support_v1 import contract_fixture_paths
    from selenium_pipeline.development_hp_protected_integration_v1 import POLICY_PATH
    import shutil
    import tempfile
    from pathlib import Path
    files = contract_fixture_paths()
    assert len(files) == len(set(files)) == 4
    assert POLICY_PATH in files
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        for name in files:
            dest = root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, dest)
        gate.load_contract(root)
        (root / POLICY_PATH).unlink()
        try:
            gate.load_contract(root)
        except (ValueError, OSError):
            pass
        else:
            raise AssertionError("Required L1 policy must never be optional")
