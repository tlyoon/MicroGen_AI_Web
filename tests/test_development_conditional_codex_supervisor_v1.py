"""Native Windows provider-free fixture tests of conditional supervision."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from selenium_pipeline import development_conditional_codex_supervisor_v1 as s
from selenium_pipeline import development_universal_integration_contract_v1 as c
ROOT=Path(__file__).resolve().parents[1]
A="a"*40
E="e"*64
R="f"*64

def snapshot(**changes):
    v=dict(main_sha=A,local_sha=A,owner_pc="HP",evidence_sha256=E,effect_id_sha256=E,source_attested=True,
           owner_attested=True,owner_acl_attested=True,engineering_authorized=True,
           unsafe_or_unauthorized=False,uncertain_effect=False,worker_state="ABSENT",
           terminal_reconciled=True,task_unclaimed=True,distinct_task_verified=True,
           local_options_exhausted=True,actual_budget_available=True)
    v.update(changes)
    return v

def task(**changes):
    v=dict(task_id="hp-distinct-task",source_main_sha=A,review_sha256=R,prompt_sha256=E,
           objective_sha256=R,purpose="NEXT_SOURCE_TASK",authorized=True,dependencies_verified=True)
    v.update(changes)
    return v

def repair(**changes):
    v=dict(kind=s.KIND,signature=s.SIGNATURE,mechanism=s.MECHANISM,status="READY")
    v.update(changes)
    return v

class ConditionalTests(unittest.TestCase):
    def test_binding_policy(self):
        self.assertEqual(c.load_contract(ROOT)["conditional_codex"],s.POLICY)
        self.assertEqual(s.POLICY["check_interval_seconds"],900)
    def test_policy_drift_rejected_by_universal_preflight(self):
        import json,shutil
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            from tests.hp_ci_fixture_support_v1 import contract_fixture_paths
            for name in contract_fixture_paths():
                dest=root/name
                dest.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(ROOT/name,dest)
            policy=json.loads((root/c.POLICY).read_text("utf8"))
            for key,value in (("check_interval_seconds",60),("no_unconditional_codex_polling",False)):
                altered=json.loads(json.dumps(policy))
                altered["conditional_codex"][key]=value
                (root/c.POLICY).write_text(json.dumps(altered),encoding="utf8")
                with self.assertRaisesRegex(c.ContractViolation,"CONDITIONAL_CODEX_SUPERVISION_POLICY_DRIFT"):
                    c.load_contract(root)
    def test_local_priority(self):
        for v,stage in [
            (snapshot(worker_state="TERMINAL",terminal_reconciled=False),"RECONCILE_TERMINAL"),
            (snapshot(worker_state="ACTIVE",worker_stale=True),"RECONCILE_STALE_WORKER"),
            (snapshot(worker_state="UNKNOWN"),"RECONCILE_UNCERTAIN_OPERATION"),
            (snapshot(uncertain_effect=True),"RECONCILE_UNCERTAIN_OPERATION"),
            (snapshot(local_stage="RUN_INDEPENDENT_WINDOWS_TESTS",creative_task=task()),"RUN_INDEPENDENT_WINDOWS_TESTS")]:
            self.assertEqual(s.decide(v)["stage"],stage)
    def test_registered_repair_first(self):
        self.assertEqual(s.decide(snapshot(registered_repair=repair(),creative_task=task()))["action"],"REPAIR")
        self.assertEqual(s.decide(snapshot(registered_repair=repair(status="EXHAUSTED"),creative_task=task()))["action"],"HOLD")
        exhausted=repair(status="EXHAUSTED",failure_receipt_sha256=E)
        self.assertEqual(s.decide(snapshot(registered_repair=exhausted,creative_task=task()))["action"],"HOLD")
        self.assertEqual(s.decide(snapshot(registered_repair=exhausted,creative_task=task(
            purpose="NOVEL_BLOCKER",blocker_evidence_sha256=E)))["action"],"CODEX")
    def test_refuse_unsafe_or_unreviewed_work(self):
        for changes in ({"actual_budget_available":False},{"owner_attested":False},
                        {"owner_acl_attested":False},{"source_attested":False},
                        {"local_sha":"b"*40},{"task_unclaimed":False},
                        {"distinct_task_verified":False},{"local_options_exhausted":False},
                        {"unsafe_or_unauthorized":True}):
            self.assertEqual(s.decide(snapshot(creative_task=task(),**changes))["action"],"HOLD")
        self.assertEqual(s.decide(snapshot(creative_task=task(authorized=False)))["action"],"HOLD")
        self.assertEqual(s.decide(snapshot(creative_task=task()))["action"],"CODEX")
    def ports(self,facts,folder,proof=None,current=A,reconcile=None):
        local,known,codex=Mock(),Mock(),Mock()
        def verify(d,sha,receipt):
            if proof is not None:return proof(d,sha,receipt)
            return dict(verified=True,intent_sha256=sha,receipt_sha256=R,
                effect_status="SUCCEEDED",codex_invocations=int(d["action"]=="CODEX"),claim_verified=True,
                actual_worker_start_verified=True,task_id=d.get("task",{}).get("task_id"))
        def tick():
            return s.tick(repo=ROOT,state_dir=folder,observe=lambda:facts,
                         current_main=lambda:current,local_step=local,repair_step=known,
                         codex_step=codex,verify=verify,reconcile_pending=reconcile)
        return tick,local,known,codex
    def test_full_day_active_and_idle_no_calls(self):
        with tempfile.TemporaryDirectory() as d:
            facts=snapshot(worker_state="ACTIVE",creative_task=task())
            tick,local,known,codex=self.ports(facts,Path(d))
            for _ in range(96):self.assertEqual(tick()["action"],"WAIT")
            facts["worker_state"]="ABSENT";facts.pop("creative_task")
            for _ in range(96):self.assertEqual(tick()["action"],"WAIT")
            local.assert_not_called();known.assert_not_called();codex.assert_not_called()
            self.assertEqual(list(Path(d).glob("*.intent.json")),[])
    def test_repair_then_distinct_task_and_no_duplicate(self):
        with tempfile.TemporaryDirectory() as d:
            facts=snapshot(registered_repair=repair())
            tick,local,known,codex=self.ports(facts,Path(d))
            self.assertEqual(tick()["codex_invocations"],0)
            known.assert_called_once();codex.assert_not_called()
            self.assertEqual(tick()["reason"],"EXACT_EFFECT_ALREADY_VERIFIED_NO_REPLAY")
            facts["evidence_sha256"]=R
            self.assertEqual(tick()["reason"],"EXACT_EFFECT_ALREADY_VERIFIED_NO_REPLAY")
            known.assert_called_once()
            facts.pop("registered_repair");facts["creative_task"]=task();facts["effect_id_sha256"]=R
            self.assertEqual(tick()["codex_invocations"],1)
            codex.assert_called_once()
            facts["evidence_sha256"]="b"*64
            self.assertEqual(tick()["reason"],"ORIGINAL_CODEX_TASK_ALREADY_CLAIMED_NO_REPLAY")
            codex.assert_called_once()
    def test_uncertain_effect_not_replayed(self):
        with tempfile.TemporaryDirectory() as d:
            facts=snapshot(creative_task=task())
            tick,_,_,codex=self.ports(facts,Path(d),proof=lambda *_:None)
            self.assertEqual(tick()["action"],"HOLD");codex.assert_called_once()
            facts["creative_task"]=task(task_id="another-task")
            self.assertEqual(tick()["reason"],"ORIGINAL_EFFECT_UNCERTAIN_NO_REPLAY")
            codex.assert_called_once()
    def test_main_drift_before_effect(self):
        with tempfile.TemporaryDirectory() as d:
            tick,_,_,codex=self.ports(snapshot(creative_task=task()),Path(d),current="b"*40)
            self.assertEqual(tick()["reason"],"CURRENT_MAIN_CHANGED_BEFORE_EFFECT")
            codex.assert_not_called()
    def test_missing_actual_start_holds(self):
        with tempfile.TemporaryDirectory() as d:
            def proof(d,sha,receipt):
                return dict(verified=True,intent_sha256=sha,receipt_sha256=R,effect_status="SUCCEEDED",codex_invocations=1,
                            task_id=d["task"]["task_id"],claim_verified=True,actual_worker_start_verified=False)
            tick,_,_,codex=self.ports(snapshot(creative_task=task()),Path(d),proof=proof)
            self.assertEqual(tick()["action"],"HOLD")
            self.assertEqual(tick()["reason"],"ORIGINAL_EFFECT_UNCERTAIN_NO_REPLAY")
            codex.assert_called_once()
    def test_automatic_readback_of_interrupted_effect(self):
        with tempfile.TemporaryDirectory() as d:
            facts=snapshot(creative_task=task())
            readback=Mock(return_value={"original_native_receipt":True})
            calls=[]
            def verify(decision,sha,receipt):
                calls.append(receipt)
                if len(calls)==1:return None
                return dict(verified=True,intent_sha256=sha,receipt_sha256=R,
                            effect_status="SUCCEEDED",codex_invocations=1,
                            task_id=task()["task_id"],claim_verified=True,
                            actual_worker_start_verified=True)
            tick,_,_,codex=self.ports(facts,Path(d),proof=verify,reconcile=readback)
            self.assertEqual(tick()["action"],"HOLD")
            self.assertEqual(tick()["action"],"VERIFIED_RECONCILIATION")
            self.assertEqual(tick()["reason"],"ORIGINAL_CODEX_TASK_ALREADY_CLAIMED_NO_REPLAY")
            readback.assert_called_once();codex.assert_called_once()
    def test_definite_local_failure_allows_reviewed_distinct_repair(self):
        with tempfile.TemporaryDirectory() as d:
            facts=snapshot(registered_repair=repair())
            def proof(decision,sha,receipt):
                return dict(verified=True,intent_sha256=sha,receipt_sha256=R,
                            effect_status="DEFINITE_FAILURE",codex_invocations=0,
                            definite_failure_verified=True)
            tick,_,known,codex=self.ports(facts,Path(d),proof=proof)
            self.assertEqual(tick()["action"],"DEFINITE_FAILURE")
            facts["evidence_sha256"]=R
            self.assertEqual(tick()["reason"],"EXACT_EFFECT_ALREADY_VERIFIED_NO_REPLAY")
            known.assert_called_once();codex.assert_not_called()
    def test_effect_identity_required_before_execution(self):
        with tempfile.TemporaryDirectory() as d:
            tick,_,_,codex=self.ports(snapshot(creative_task=task(),effect_id_sha256=None),Path(d))
            self.assertEqual(tick()["reason"],"STABLE_ORIGINAL_EFFECT_ID_REQUIRED")
            codex.assert_not_called()
if __name__=="__main__":unittest.main()
