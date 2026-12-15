"""Exercise complete native Yoga6 SHA dependency graph and append-only updates."""
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/"scripts/Refresh-MicroGenRegistryIntegrityPins.py"
spec=importlib.util.spec_from_file_location("microgen_pin_graph",SCRIPT)
pin=importlib.util.module_from_spec(spec)
spec.loader.exec_module(pin)

def git(repo,*args):
    p=subprocess.run(["git","-C",str(repo),*args],
        capture_output=True,text=True,timeout=60)
    if p.returncode:
        raise AssertionError((args,p.stderr[-500:]))
    return p.stdout.strip()

def registry_with_room_for_one_fixture_rule(path):
    raw=path.read_bytes().replace(b"\r\n",b"\n")
    if len(json.loads(raw)["entries"]) == 200:
        prefix,marker,_=raw.rpartition(b",\n    {")
        assert marker
        raw=prefix+b"\n  ]\n}\n"
    pin.verify_historical_registry_bytes(raw)
    return raw

class NativePinGraphTests(unittest.TestCase):
    def test_all_source_integrity_dependencies_are_current(self):
        state=pin.check(ROOT)
        self.assertEqual(state["status"],"ALL_NATIVE_SHA_DEPENDENCIES_VERIFIED")
        self.assertEqual(state["dependency_edges"],12)

    def test_append_only_verified_repair_updates_all_native_pins(self):
        with tempfile.TemporaryDirectory(prefix="microgen_pin_") as temp:
            repo=Path(temp)
            all_files=(pin.REGISTRY,*pin.PROOF_SOURCES,pin.TEST,pin.INTEGRATOR,pin.RUNNER,
                       pin.GUARD,pin.V10,pin.V12,pin.HELPER)
            for name in all_files:
                source=ROOT/name;target=repo/name
                target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(source,target)
            (repo/pin.REGISTRY).write_bytes(registry_with_room_for_one_fixture_rule(ROOT/pin.REGISTRY))
            (repo/"tests").mkdir(exist_ok=True)
            test_path=repo/"tests/test_new_recovery.py"
            test_path.write_text("def test_new_recovery(): assert True\n",encoding="utf8")
            git(repo,"init","-b","main")
            git(repo,"config","user.name","MicroGen fixture")
            git(repo,"config","user.email","pin-check@example.invalid")
            git(repo,"add",".")
            git(repo,"commit","-m","Original reviewed fixture")
            original_bytes=(repo/pin.REGISTRY).read_bytes()
            new_rule={
                "id":"TEST_DISTINCT_NEW_RECOVERY",
                "signature":"TEST_BLOCKER_EXACT",
                "mechanism":"TEST_BOUNDED_REUSE",
                "handler":"NORMAL_V71_PROJECT_WIDE_OBSERVABLE_SUPERVISOR",
                "match_type":"global_checkpoint_handoff",
                "classification":"TEST_ONLY_FIXTURE",
                "last_verified_date":"2026-12-14",
                "environment":"Isolated Windows fixture",
                "retry_policy":"Preserve original evidence",
                "preconditions":"Test-only independent evidence",
                "verification_test":"tests/test_new_recovery.py::test_new_recovery",
                "enabled":True,
            }
            appended=pin.append_reviewed_rule(repo,new_rule)
            self.assertEqual(appended["status"],"HISTORICAL_REGISTRY_BYTES_PRESERVED")
            ending=(b"\r\n  ]\r\n}\r\n" if original_bytes.endswith(
                    b"\r\n  ]\r\n}\r\n") else b"\n  ]\n}\n")
            self.assertTrue(original_bytes.endswith(ending))
            self.assertTrue((repo/pin.REGISTRY).read_bytes().startswith(
                original_bytes[:-len(ending)]))
            # Old graph must fail before synchronization, then pass.
            with self.assertRaisesRegex(pin.IntegrityHold,"SHA_MISMATCH"):
                pin.check(repo)
            resolved=pin.sync(repo)
            self.assertEqual(resolved["new_reviewed_registry_rules"],1)
            self.assertEqual(pin.check(repo)["dependency_edges"],12)
            # A future unrelated mutation must fail without an append-only rule.
            git(repo,"add",".")
            git(repo,"commit","-m","Reviewed appended recovery")
            with self.assertRaisesRegex(pin.IntegrityHold,
                                        "NO_NEW_REGISTRY_RULE"):
                pin.sync(repo)
            # Only explicit recovery of historically broken pins is allowed.
            self.assertEqual(pin.sync(repo,allow_existing=True)
                             ["new_reviewed_registry_rules"],0)

    def test_append_preserves_windows_crlf_registry_checkout(self):
        with tempfile.TemporaryDirectory(prefix="microgen_crlf_") as temp:
            repo=Path(temp)
            target=repo/pin.REGISTRY
            target.parent.mkdir(parents=True,exist_ok=True)
            raw=registry_with_room_for_one_fixture_rule(ROOT/pin.REGISTRY)
            original=raw.replace(b"\n",b"\r\n")
            target.write_bytes(original)
            rule={
                "id":"TEST_CRLF_APPEND_ONLY_REPAIR",
                "signature":"TEST_CRLF_APPEND_ONLY",
                "mechanism":"TEST_BYTE_PRESERVING_REGISTRY_APPEND",
                "handler":"NORMAL_V71_PROJECT_WIDE_OBSERVABLE_SUPERVISOR",
                "match_type":"global_checkpoint_handoff",
                "classification":"TEST_ONLY_FIXTURE",
                "last_verified_date":"2026-12-14",
                "environment":"Isolated Windows fixture",
                "retry_policy":"Preserve original evidence",
                "preconditions":"Isolated Windows CRLF registry fixture",
                "verification_test":"tests/test_new_recovery.py::test_new_recovery",
                "enabled":True,
            }
            result=pin.append_reviewed_rule(repo,rule)
            self.assertEqual(result["status"],"HISTORICAL_REGISTRY_BYTES_PRESERVED")
            updated=target.read_bytes()
            ending=b"\r\n  ]\r\n}\r\n"
            self.assertTrue(updated.startswith(original[:-len(ending)]))
            self.assertEqual(updated.count(b"\r\n"),updated.count(b"\n"))
            self.assertEqual(len(json.loads(updated)["entries"]),
                             len(json.loads(original)["entries"])+1)

    def test_tampered_review_test_pin_is_detected(self):
        with tempfile.TemporaryDirectory(prefix="microgen_testpin_") as temp:
            repo=Path(temp)
            for name in (pin.REGISTRY,*pin.PROOF_SOURCES,pin.TEST,pin.INTEGRATOR,pin.RUNNER,
                         pin.GUARD,pin.V10,pin.V12,pin.HELPER):
                target=repo/name;target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(ROOT/name,target)
            target=repo/pin.RUNNER
            text=target.read_text("utf8")
            import re
            old=re.search(pin.LOCATORS[(pin.TEST,pin.RUNNER)],text)
            self.assertIsNotNone(old)
            target.write_bytes(text.replace(old.group(1),"A"*64).encode("utf8"))
            with self.assertRaisesRegex(pin.IntegrityHold,"DEPENDENCY_OUTDATED"):
                pin.check(repo)

    def test_tampered_consumer_pin_is_detected(self):
        with tempfile.TemporaryDirectory(prefix="microgen_pin_") as temp:
            repo=Path(temp)
            for name in (pin.REGISTRY,*pin.PROOF_SOURCES,pin.TEST,pin.INTEGRATOR,pin.RUNNER,
                         pin.GUARD,pin.V10,pin.V12,pin.HELPER):
                target=repo/name;target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(ROOT/name,target)
            target=repo/pin.RUNNER
            text=target.read_text("utf8")
            import re
            old=re.search(pin.LOCATORS[(pin.INTEGRATOR,pin.RUNNER)],text)
            self.assertIsNotNone(old)
            target.write_bytes(text.replace(old.group(1),"A"*64).encode("utf8"))
            with self.assertRaisesRegex(pin.IntegrityHold,"DEPENDENCY_OUTDATED"):
                pin.check(repo)



    def test_all_trusted_proof_module_sources_are_pinned_by_sanctioned_sync(self):
        with tempfile.TemporaryDirectory(prefix="microgen_modulepins_") as temp:
            repo = Path(temp)
            files = (pin.REGISTRY, *pin.PROOF_SOURCES, pin.TEST, pin.INTEGRATOR,
                     pin.RUNNER, pin.GUARD, pin.V10, pin.V12, pin.HELPER)
            for name in files:
                target = repo / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, target)
            git(repo, "init", "-b", "main")
            git(repo, "config", "user.name", "MicroGen fixture")
            git(repo, "config", "user.email", "module-pin@example.invalid")
            git(repo, "add", ".")
            git(repo, "commit", "-m", "reviewed module pins")
            self.assertEqual(pin.check(repo)["dependency_edges"], 12)
            for module in pin.PROOF_SOURCES:
                path = repo / module
                clean = path.read_bytes()
                path.write_bytes(clean + b"\n# source mutation requires a new reviewed pin\n")
                with self.assertRaisesRegex(pin.IntegrityHold, "DEPENDENCY_OUTDATED"):
                    pin.check(repo)
                verified = pin.sync(repo, allow_existing=True)
                self.assertEqual(verified["dependency_edges"], 12)
                self.assertEqual(pin.check(repo)["status"], "ALL_NATIVE_SHA_DEPENDENCIES_VERIFIED")
                git(repo, "add", ".")
                git(repo, "commit", "-m", "refreshed exact trusted module pin")
if __name__=="__main__":
    unittest.main()
