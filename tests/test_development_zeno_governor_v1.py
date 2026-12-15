"""Windows end-to-end contract tests: real governor persistence and fault injection."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from selenium_pipeline import development_zeno_governor_v1 as gov

MAIN="a"*40
AUDIT="b"*64

def registry(kind,signature):
    if (kind,signature)==(gov.KIND,gov.SIGNATURE):
        return gov.MECHANISM
    if (kind,signature)==gov.ALLOWED_RECOVERY_ACTIONS[
            "SOURCE_G2G3_REQUIREMENT_TEST_JOBS_EXHAUSTED"]:
        return "TRACK_VERIFIED_ACCEPTANCE_DELTA_AND_STAGE_ONE_SHA_PINNED_RECOVERY"
    return None

def report(reason="CERTIFIED_MAIN_SOURCE_CUTOVER_HELD"):
    if reason=="AUTONOMOUS_CODE_CYCLE_HELD":
        return {"status":reason,"jobs":[]}
    if reason=="SOURCE_G2G3_REQUIREMENT_TEST_JOBS_EXHAUSTED":
        return {"status":"PASS","new_job":{"status":reason}}
    return {"status":"PASS","source_sync":{"status":reason}}

def academic(n=21,gates=0,request=None):
    obj=report("SOURCE_G2G3_REQUIREMENT_TEST_JOBS_EXHAUSTED")
    obj["academic_frontier"]={
        "status":"ACADEMIC_STALL_EXTERNAL_EVIDENCE_REQUIRED",
        "original_campaign_identity":{"id":"immutable_source_campaign_v1"},
        "academic_receipt_sha256":request or AUDIT,
        "g2_acceptance_high_water":{
            "g2_two_pass_agreements":n,
            "independent_academic_gates_accepted":gates,
        },
    }
    return obj

class ZenoRecoveryGovernorTests(unittest.TestCase):
    def test_progress_requires_independent_academic_receipt_and_delta(self):
        with tempfile.TemporaryDirectory() as d:
            a=gov.observe(state_dir=d,summary=academic(21),main_sha=MAIN,
                          known_lookup=registry)
            b=gov.observe(state_dir=d,summary=academic(21),main_sha=MAIN,
                          known_lookup=registry)
            c=gov.observe(state_dir=d,summary=academic(22),main_sha=MAIN,
                          known_lookup=registry)
            self.assertTrue(a["progress_verified"])
            self.assertFalse(b["progress_verified"])
            self.assertTrue(c["progress_verified"])
            self.assertEqual(c["high_water"]["g2_two_pass_agreements"],22)
            self.assertEqual(c["nonprogress_cycles"],0)
            self.assertEqual(c["provider_sends"],0)
    def test_heartbeat_or_test_pass_does_not_increment_science(self):
        with tempfile.TemporaryDirectory() as d:
            row={"status":"PASS","test_passed":True,"commits":50,"heartbeat":400}
            a=gov.observe(state_dir=d,summary=row,main_sha=MAIN,known_lookup=registry)
            b=gov.observe(state_dir=d,summary=row,main_sha=MAIN,known_lookup=registry)
            self.assertFalse(a["progress_verified"])
            self.assertFalse(b["progress_verified"])
            self.assertEqual(b["high_water"],{})
            self.assertEqual(b["nonprogress_cycles"],2)
    def test_known_registry_reuse_is_not_a_fake_success(self):
        with tempfile.TemporaryDirectory() as d:
            obj=report("SOURCE_G2G3_REQUIREMENT_TEST_JOBS_EXHAUSTED")
            gov.observe(state_dir=d,summary=obj,main_sha=MAIN,known_lookup=registry)
            b=gov.observe(state_dir=d,summary=obj,main_sha=MAIN,known_lookup=registry)
            self.assertEqual(b["status"],
                "REGISTERED_REPAIR_FOUND_AWAITING_EXECUTION_PROOF")
            state=json.loads((Path(d)/gov.STATE_NAME).read_text("utf8"))
            self.assertEqual(state["strategies_attempted"],{})
    def test_known_registry_handler_executed_with_verified_proof(self):
        with tempfile.TemporaryDirectory() as d:
            obj=report("SOURCE_G2G3_REQUIREMENT_TEST_JOBS_EXHAUSTED")
            gov.observe(state_dir=d,summary=obj,main_sha=MAIN,known_lookup=registry)
            calls=[]
            def handler(next_action):
                calls.append(next_action)
                return {"status":"EXISTING_REPAIR_INDEPENDENTLY_VERIFIED",
                    "mechanism":next_action["mechanism"],
                    "main_sha":MAIN,
                    "verification_receipt_sha256":"c"*64,
                    "new_model_sends":0,
                    "student_publication_authorized":False}
            r=gov.observe(state_dir=d,summary=obj,main_sha=MAIN,
                known_lookup=registry,verified_known_dispatch=handler)
            self.assertEqual(r["status"],
                "EXISTING_REPAIR_EXECUTED_WITH_VERIFIED_RECEIPT")
            self.assertEqual(len(calls),1)
            after=json.loads((Path(d)/gov.STATE_NAME).read_text("utf8"))
            self.assertIn(obj["new_job"]["status"],after["strategies_attempted"])
    def test_known_handler_cannot_assert_success_without_independent_proof(self):
        with tempfile.TemporaryDirectory() as d:
            obj=report("SOURCE_G2G3_REQUIREMENT_TEST_JOBS_EXHAUSTED")
            gov.observe(state_dir=d,summary=obj,main_sha=MAIN,known_lookup=registry)
            before=(Path(d)/gov.STATE_NAME).read_bytes()
            with self.assertRaisesRegex(gov.RecoveryAuditHold,
                                        "NOT_INDEPENDENTLY_VERIFIED"):
                gov.observe(state_dir=d,summary=obj,main_sha=MAIN,
                    known_lookup=registry,
                    verified_known_dispatch=lambda _:{
                        "status":"EXISTING_REPAIR_INDEPENDENTLY_VERIFIED",
                        "mechanism":"unreviewed","new_model_sends":1})
            self.assertEqual((Path(d)/gov.STATE_NAME).read_bytes(),before)
    def test_unregistered_blocker_stages_distinct_root_cause_once(self):
        with tempfile.TemporaryDirectory() as d:
            obj=report()
            first=gov.observe(state_dir=d,summary=obj,main_sha=MAIN,
                              known_lookup=registry)
            second=gov.observe(state_dir=d,summary=obj,main_sha=MAIN,
                               known_lookup=registry)
            third=gov.observe(state_dir=d,summary=obj,main_sha=MAIN,
                              known_lookup=registry)
            self.assertEqual(first["status"],"CONTINUE_ORIGINAL_VERIFIED_STAGE")
            self.assertEqual(second["status"],"STAGE_DISTINCT_ROOT_CAUSE_REPRODUCER")
            self.assertEqual(second["root_cause_work_item"],
                             third["root_cause_work_item"])
            self.assertTrue(Path(second["root_cause_work_item"]).is_file())
            body=json.loads(Path(second["root_cause_work_item"]).read_text("utf8"))
            self.assertIn("historical_failure_replay",body["required_evidence"])
            self.assertFalse(body["paid_api_authorized"])
    def test_identical_strategy_stagnation_triggers_architecture_not_more_retries(self):
        with tempfile.TemporaryDirectory() as d:
            statuses=[gov.observe(state_dir=d,summary=report(),main_sha=MAIN,
                known_lookup=registry)["status"] for _ in range(8)]
            self.assertIn("ARCHITECTURAL_ROOT_CAUSE_ESCALATION",statuses)
            self.assertEqual(statuses[-1],"ARCHITECTURAL_ROOT_CAUSE_ESCALATION")
            self.assertEqual(len(list((Path(d)/"development_root_cause_work_v1").glob("*.json"))),2)
    def test_certified_native_dispatch_hold_does_not_stage_another_escalation(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            ledger = root / "automatic_continuation_v1.json"
            reason = "Original rollover already charged. No distinct reviewed Yoga6 Codex task is authorized"
            raw = json.dumps({"status": "HELD", "owner": "YOGA6", "reason": reason, "provider_sends": 0,
                             "source_settlement": {"status": "CERTIFIED_RUN13_SOURCE_SETTLEMENT",
                                                   "main_sha": MAIN, "historical_model_exit": 1}}).encode()
            name = "transport_dispatch_hold_" + hashlib.sha256(raw).hexdigest() + ".json"
            hold = root / name
            hold.write_bytes(raw)
            ledger.write_text(json.dumps({"launches": 13, "last": {
                "state": "HELD", "note": reason, "settlement_handoff": name}}), encoding="utf8")

            def git(args, **kwargs):
                output = MAIN if "rev-parse" in args else MAIN + "\trefs/heads/main"
                return subprocess.CompletedProcess(args, 0, output, "")

            repo = Path(__file__).resolve().parents[1]
            with patch("subprocess.run", side_effect=git):
                for _ in range(8):
                    result = gov.owner_observation(state_dir=root, owner_ledger=ledger, repo=repo)
                    self.assertEqual(result["status"], "HELD")
                    self.assertEqual(result["dispatch_handoff"], name)
                    self.assertEqual(result["hold_reason"], reason)
                    self.assertEqual(result["provider_sends"], 0)
                    self.assertFalse(result["progress_verified"])
                    self.assertIsNone(result["root_cause_work_item"])
                newer = "d" * 40

                def advanced_git(args, **kwargs):
                    if "merge-base" in args:
                        self.assertEqual(args[-3:], ["--is-ancestor", MAIN, newer])
                        return subprocess.CompletedProcess(args, 0, "", "")
                    output = newer if "rev-parse" in args else newer + "\trefs/heads/main"
                    return subprocess.CompletedProcess(args, 0, output, "")

                with patch("subprocess.run", side_effect=advanced_git):
                    result = gov.owner_observation(state_dir=root, owner_ledger=ledger, repo=repo)
                    self.assertEqual(result["dispatch_handoff"], name)
                    self.assertIsNone(result["root_cause_work_item"])
                hold.write_bytes(raw + b" ")
                with self.assertRaisesRegex(gov.RecoveryAuditHold, "HANDOFF_CHANGED"):
                    gov.owner_observation(state_dir=root, owner_ledger=ledger, repo=repo)
    def test_distinct_failure_resets_repeat_not_acceptance_high_water(self):
        with tempfile.TemporaryDirectory() as d:
            gov.observe(state_dir=d,summary=academic(21),main_sha=MAIN,
                        known_lookup=registry)
            a=gov.observe(state_dir=d,summary=report(),main_sha=MAIN,
                          known_lookup=registry)
            self.assertEqual(a["repeat_count"],1)
            self.assertEqual(a["high_water"]["g2_two_pass_agreements"],21)
    def test_academic_regression_is_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            gov.observe(state_dir=d,summary=academic(21),main_sha=MAIN,
                        known_lookup=registry)
            with self.assertRaisesRegex(gov.RecoveryAuditHold,
                                        "ACADEMIC_ACCEPTANCE_REGRESSION"):
                gov.observe(state_dir=d,summary=academic(20),main_sha=MAIN,
                            known_lookup=registry)
    def test_missing_academic_receipt_is_never_progress(self):
        with tempfile.TemporaryDirectory() as d:
            value=academic(30);value["academic_frontier"].pop(
                "academic_receipt_sha256")
            with self.assertRaisesRegex(gov.RecoveryAuditHold,
                                        "WITHOUT_INDEPENDENT_RECEIPT"):
                gov.observe(state_dir=d,summary=value,main_sha=MAIN,
                            known_lookup=registry)
    def test_partial_g2_evidence_does_not_fabricate_missing_units(self):
        with tempfile.TemporaryDirectory() as d:
            gov.observe(state_dir=d,summary=academic(21),main_sha=MAIN,
                        known_lookup=registry)
            value=academic(None,gates=1)
            result=gov.observe(state_dir=d,summary=value,main_sha=MAIN,
                               known_lookup=registry)
            self.assertTrue(result["progress_verified"])
            self.assertEqual(result["high_water"]["g2_two_pass_agreements"],21)
    def test_append_only_historical_event_chain_cross_session(self):
        with tempfile.TemporaryDirectory() as d:
            gov.observe(state_dir=d,summary=report(),main_sha=MAIN,
                        known_lookup=registry)
            gov.observe(state_dir=d,summary=report(),main_sha=MAIN,
                        known_lookup=registry)
            state=json.loads((Path(d)/gov.STATE_NAME).read_text("utf8"))
            files=sorted((Path(d)/"development_zeno_events_v1").glob("*.json"))
            self.assertEqual(len(files),2)
            first=json.loads(files[0].read_text("utf8"))
            second=json.loads(files[1].read_text("utf8"))
            self.assertEqual(first["previous_sha256"],gov.ZERO)
            self.assertEqual(second["previous_sha256"],
                hashlib.sha256(files[0].read_bytes()).hexdigest())
            self.assertEqual(state["last_event_hash"],
                hashlib.sha256(files[1].read_bytes()).hexdigest())
    def test_corrupted_checkpoint_halts_before_model_send(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/gov.STATE_NAME
            p.write_text("not-json")
            with self.assertRaises((ValueError,gov.RecoveryAuditHold)):
                gov.observe(state_dir=d,summary=report(),main_sha=MAIN,
                            known_lookup=registry)
    def test_recovery_rules_must_be_registered(self):
        from selenium_pipeline.recovery_registry import lookup_mechanism
        self.assertEqual(lookup_mechanism(gov.KIND,gov.SIGNATURE),
                         gov.MECHANISM)

if __name__=="__main__":unittest.main()

class DistinctRootCauseAndRecoveryDiscoveryTests(unittest.TestCase):
    def test_new_registered_fix_rediscovered_after_fresh_session(self):
        with tempfile.TemporaryDirectory() as d:
            trace="f"*64
            obj={"registered_blocker":{"kind":"global_checkpoint_handoff",
                 "signature":"NEWLY_DISCOVERED_KNOWN_FAILURE",
                 "trace_sha256":trace},"status":"AUTONOMOUS_CODE_CYCLE_HELD"}
            history={}
            def lookup(kind,signature):
                if (kind,signature)==(gov.KIND,gov.SIGNATURE):
                    return gov.MECHANISM
                return history.get((kind,signature))
            gov.observe(state_dir=d,summary=obj,main_sha=MAIN,known_lookup=lookup)
            pre=gov.observe(state_dir=d,summary=obj,main_sha=MAIN,known_lookup=lookup)
            self.assertEqual(pre["status"],
                             "STAGE_DISTINCT_ROOT_CAUSE_REPRODUCER")
            # Simulates a separately verified repair now in source-controlled
            # registry; after new session checkpoint resume, it is discoverable.
            history[("global_checkpoint_handoff",
                     "NEWLY_DISCOVERED_KNOWN_FAILURE")]="VERIFIED_NEW_RECOVERY_V1"
            new_root=Path(d)/"subsequent_clean_session"
            new_root.mkdir()
            gov.observe(state_dir=new_root,summary=obj,main_sha=MAIN,known_lookup=lookup)
            found=gov.observe(state_dir=new_root,summary=obj,main_sha=MAIN,
                             known_lookup=lookup)
            self.assertEqual(found["status"],
                "REGISTERED_REPAIR_FOUND_AWAITING_EXECUTION_PROOF")
            self.assertEqual(found["known_repair"],"VERIFIED_NEW_RECOVERY_V1")
    def test_reappearing_known_failure_after_failed_repair_escalates(self):
        with tempfile.TemporaryDirectory() as d:
            obj=report("SOURCE_G2G3_REQUIREMENT_TEST_JOBS_EXHAUSTED")
            obj["known_repair_exhausted"]=True
            gov.observe(state_dir=d,summary=obj,main_sha=MAIN,known_lookup=registry)
            resumed=gov.observe(state_dir=d,summary=obj,main_sha=MAIN,
                                known_lookup=registry)
            self.assertEqual(resumed["status"],
                "STAGE_DISTINCT_ROOT_CAUSE_REPRODUCER")
    def test_altered_immutable_history_detected_on_restart(self):
        with tempfile.TemporaryDirectory() as d:
            gov.observe(state_dir=d,summary=report(),main_sha=MAIN,
                        known_lookup=registry)
            entries=list((Path(d)/"development_zeno_events_v1").glob("*.json"))
            self.assertEqual(len(entries),1)
            entries[0].write_text("{}")
            with self.assertRaisesRegex(gov.RecoveryAuditHold,
                                        "HASH_MISMATCH"):
                gov.observe(state_dir=d,summary=report(),main_sha=MAIN,
                            known_lookup=registry)

class WindowsEndToEndZenoTests(unittest.TestCase):
    def test_existing_continuous_controller_persists_stall_and_alternative(self):
        from selenium_pipeline import development_autonomous_code_loop_v1 as loop
        import subprocess
        with tempfile.TemporaryDirectory(prefix="mg_zeno_") as d:
            root=Path(d)
            working=root/"clean_source"
            working.mkdir()
            subprocess.run(["git","-C",str(working),"init","-b","main"],
                           check=True,capture_output=True)
            subprocess.run(["git","-C",str(working),"config","user.name","Tester"],
                           check=True,capture_output=True)
            subprocess.run(["git","-C",str(working),"config","user.email",
                            "academic@example.invalid"],check=True,capture_output=True)
            (working/"source.txt").write_text("original source",encoding="utf8")
            subprocess.run(["git","-C",str(working),"add","."],check=True)
            subprocess.run(["git","-C",str(working),"commit","-m","Verified source"],
                           check=True,capture_output=True)
            control=root/"control";control.mkdir()
            cycle=lambda **kw:{"schema_version":1,
                "status":"AUTONOMOUS_CODE_CYCLE_HELD",
                "main_repo":str(working),"new_model_sends":0,
                "student_publication_authorized":False}
            final=loop.serve(backlog_root=root,control_root=control,
                catalog_path=root/"catalog.json",template_root=root,
                cutover_root=root,cycles=2,poll_seconds=5,
                cycle_fn=cycle,governor_fn=gov.observe)
            self.assertIn("development_zeno_governor",final)
            self.assertEqual(final["development_zeno_governor"]["status"],
                "STAGE_DISTINCT_ROOT_CAUSE_REPRODUCER")
            self.assertEqual(final["development_zeno_governor"]["repeat_count"],2)
            state=json.loads((control/gov.STATE_NAME).read_text("utf8"))
            self.assertEqual(state["seq"],2)
            self.assertEqual(len(list((control/"development_zeno_events_v1")
                                .glob("*.json"))),2)
            self.assertEqual(final["new_paid_gemini_API_calls"],0)

    def test_restarting_owner_after_known_transport_hold_stages_distinct_task(self):
        from selenium_pipeline.development_universal_integration_contract_v1 import (
            AGENT,POLICY,DOCUMENT)
        import subprocess,shutil
        def run(*args):
            result=subprocess.run(args,capture_output=True,text=True,timeout=45)
            if result.returncode:
                raise AssertionError((args,result.stderr))
            return result.stdout.strip()
        with tempfile.TemporaryDirectory(prefix="mg_owner_") as d:
            root=Path(d)
            repo=root/"repo";repo.mkdir()
            bare=root/"remote.git"
            run("git","init","--bare",str(bare))
            run("git","-C",str(repo),"init","-b","main")
            run("git","-C",str(repo),"config","user.name","Test")
            run("git","-C",str(repo),"config","user.email","test@example.invalid")
            from tests.hp_ci_fixture_support_v1 import contract_fixture_paths
            for name in contract_fixture_paths():
                path=repo/name;path.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(Path(__file__).resolve().parents[1]/name,path)
            run("git","-C",str(repo),"add",".")
            run("git","-C",str(repo),"commit","-m","Reviewed owner source")
            run("git","-C",str(repo),"remote","add","github",str(bare))
            run("git","-C",str(repo),"push","github","main")
            ledger=root/"owner.json"
            ledger.write_text(json.dumps({"launches":13,
                "last":{"state":"HELD",
                "note":"Transport timeout has no preserved source requiring repair"}}),
                encoding="utf8")
            state=root/"governor";state.mkdir()
            first=gov.owner_observation(
                state_dir=state,owner_ledger=ledger,repo=repo)
            second=gov.owner_observation(
                state_dir=state,owner_ledger=ledger,repo=repo)
            self.assertEqual(first["repeat_count"],1)
            self.assertEqual(second["status"],
                "STAGE_DISTINCT_ROOT_CAUSE_REPRODUCER")
            self.assertEqual(second["actual_owner_launches"],13)
            self.assertEqual(second["provider_sends"],0)
            self.assertEqual(len(list((state/"development_root_cause_work_v1")
                                 .glob("*.json"))),1)
