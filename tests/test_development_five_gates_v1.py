"""Fault-injection tests for five cross-session MicroGen development mechanisms."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from selenium_pipeline import development_five_gates_v1 as gate
from selenium_pipeline import development_session_bootstrap_v2 as bootstrap
from selenium_pipeline import development_repair_pr_gate_v2 as reviewer

ROOT=Path(__file__).resolve().parents[1]
A="a"*40
B="b"*40
C="c"*40
def pr(n=725,head=B,base=A,state="open",mergeable_state="clean",draft=False):
    return {"number":n,"state":state,"draft":draft,
            "head":{"sha":head,"ref":"fix/test"},"base":{"sha":base,"ref":"main"},
            "mergeable_state":mergeable_state,"title":"fix a blocker",
            "labels":[{"name":"blocker-repair"}]}
def ci(head=B,base=A,full="success"):
    return {"head_sha":head,"base_sha":base,"jobs":{
        gate.REQUIRED_CI[0]:"success",gate.REQUIRED_CI[1]:full}}
def entry(i="SAFE_FIX"):
    return {"id":i,"enabled":True,"signature":"KNOWN_FAILURE_SIGNATURE",
            "mechanism":"CODE_REVIEWED_RECOVERY_MECHANISM",
            "handler":"NORMAL_V71_PROJECT_WIDE_OBSERVABLE_SUPERVISOR",
            "preconditions":"Original failure witnessed","verification_test":
            "tests/test_development_five_gates_v1.py::test_repair_registry_gate"}
class FiveGatesTests(unittest.TestCase):
    def test_repo_includes_five_entrypoints_and_ci_guard(self):
        for name in ("development_five_gates_v1.py","development_session_bootstrap_v2.py",
                     "development_repair_pr_gate_v2.py"):
            self.assertTrue((ROOT/"selenium_pipeline"/name).is_file())
        s=(ROOT/"AGENTS.md").read_text("utf8")
        self.assertIn("chrome/codex bootstrap",s.lower())
        self.assertIn("reusable blocker",s.lower())
        workflow=(ROOT/".github/workflows/microgen-reliability-tests.yml").read_text("utf8")
        self.assertIn("development_repair_pr_gate_v2 --ci",workflow)
        self.assertIn("tests.test_development_five_gates_v1",workflow)
        controller=(ROOT/"selenium_pipeline/development_autonomous_code_loop_v1.py").read_text("utf8")
        self.assertIn("development_five_gates_v1",controller)
        self.assertIn("GLOBAL_CONTRACT_MAIN_STALE",controller)
    def test_latest_contract_rejects_older_cached_bytes(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for name in gate.CONTRACT_PATHS:
                p=root/name;p.parent.mkdir(parents=True,exist_ok=True)
                p.write_bytes(b"new verified universal contract bytes 1234567890"+name.encode())
            with patch.object(gate,"load_contract"):
                upstream={name:(root/name).read_bytes() for name in gate.CONTRACT_PATHS}
                blob=lambda name:upstream[name]
                self.assertEqual(gate.compare_contract(root,A,read_blob=blob)["status"],
                                 "LATEST_CONTRACT_VERIFIED")
                (root/gate.CONTRACT_PATHS[1]).write_text("old")
                with self.assertRaisesRegex(gate.ContinuityHold,"STALE_CONTRACT"):
                    gate.compare_contract(root,A,read_blob=blob)
    def test_main_identity_live_not_stale_cache(self):
        with patch.object(gate,"load_contract"),patch.object(gate,"git") as cmd:
            cmd.side_effect=["github\norigin",
                             "https://github.com/tlyoon/MicroGen_AI_Web.git",
                             A+"\trefs/heads/main"]
            self.assertEqual(gate.live_main(ROOT),A)
            self.assertEqual(cmd.call_args_list[-1].args[1:],
                             ("ls-remote","github","refs/heads/main"))
    def test_bootstrap_recovers_open_prs_and_can_render_new_chat_handoff(self):
        with patch.object(bootstrap,"live_main",return_value=A),patch.object(
            bootstrap,"compare_contract",return_value={"hashes":{"AGENTS.md":"c"*64}}):
            rec=bootstrap.snapshot(repo=ROOT,remote_head=lambda:A,list_prs=lambda:[
                pr(725),pr(729,head=C,mergeable_state="behind")])
        self.assertEqual(rec["unresolved_pr_count"],2)
        self.assertEqual(rec["open_prs"][1]["status"],"HEAD_PINNED_REFRESH_AND_RETEST")
        text=bootstrap.format_handoff(rec)
        self.assertIn("PR #725",text)
        self.assertIn("PR #729",text)
        self.assertIn("protected",text.lower())
        self.assertEqual(rec["model_sends"],0)
    def test_refresh_pr_never_writes_without_explicit_apply(self):
        calls=[]
        pr0=pr(725,mergeable_state="behind")
        self.assertEqual(bootstrap.refresh_behind(pr=pr0,main_sha=A,
            writer=lambda *args:calls.append(args))["status"],
            "HEAD_PINNED_REFRESH_AND_RETEST")
        self.assertFalse(calls)
        got=bootstrap.refresh_behind(pr=pr0,main_sha=A,apply=True,
            writer=lambda *args:(calls.append(args) or {"message":"scheduled"}))
        self.assertEqual(got["status"],"UPDATE_SUBMITTED_VERIFY_HEAD_AND_RERUN_CI")
        self.assertEqual(calls[0][1],B)
        with self.assertRaisesRegex(gate.ContinuityHold,"BRANCH_UPDATE_NOT_AUTHORIZED"):
            bootstrap.refresh_behind(pr=pr(725,mergeable_state="clean",base=C),
                main_sha=A,apply=True,writer=lambda *x:None)
    def test_pr_statuses_not_dropped(self):
        rows=[pr(1,draft=True),pr(2,mergeable_state="dirty"),
              pr(3,mergeable_state="behind"),pr(4)]
        record=gate.reconcile(rows,A,ci_lookup=lambda _:ci())
        self.assertEqual(len(record["items"]),4)
        self.assertEqual(record["items"][0]["status"],"DRAFT_NOT_READY")
        self.assertEqual(record["items"][1]["status"],"MERGE_CONFLICT_REQUIRES_REPAIR")
        self.assertEqual(record["items"][2]["status"],"HEAD_PINNED_REFRESH_AND_RETEST")
        self.assertEqual(record["items"][3]["status"],"PROTECTED_AUTOMERGE_ELIGIBLE")
    def test_only_current_exact_head_base_and_both_ci_checks_can_merge(self):
        self.assertEqual(gate.pr_disposition(pr(),A,ci(head=C))["status"],
                         "WAIT_EXACT_HEAD_BASE_CI")
        self.assertEqual(gate.pr_disposition(pr(),A,ci(base=C))["status"],
                         "WAIT_EXACT_HEAD_BASE_CI")
        self.assertEqual(gate.pr_disposition(pr(),A,ci(full="failure"))["status"],
                         "FIX_FAILED_CI")
        self.assertEqual(gate.pr_disposition(pr(),A,ci(full="in_progress"))["status"],
                         "WAIT_EXACT_HEAD_BASE_CI")
    def test_repair_rule_must_be_append_only_and_tested(self):
        old={"entries":[entry("OLD")]}
        new={"entries":[entry("OLD"),entry("NEW")]}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/"tests").mkdir()
            (root/"tests/test_development_five_gates_v1.py").write_text("def test_a():pass")
            files=["selenium_pipeline/recovery_registry_v1.json",
                   "selenium_pipeline/development_five_gates_v1.py",
                   "tests/test_development_five_gates_v1.py"]
            self.assertEqual(gate.validate_repair(old,new,files,True,root)["added"],1)
            with self.assertRaisesRegex(gate.ContinuityHold,"HISTORICAL"):
                gate.validate_repair(old,{"entries":[entry("CHANGED")]},files,True,root)
            with self.assertRaisesRegex(gate.ContinuityHold,"NOT_REGISTERED"):
                gate.validate_repair(old,old,files,True,root)
            with self.assertRaisesRegex(gate.ContinuityHold,"REPRODUCTION"):
                gate.validate_repair(old,new,files[:-1],True,root)
    def test_new_code_pr_must_have_review_manifest(self):
        event={"pull_request":{**pr(),"created_at":"2026-12-04T05:00:00Z"}}
        with self.assertRaisesRegex(gate.ContinuityHold,"REVIEW_MANIFEST"):
            reviewer.verify_pr(event=event,changed=["scripts/repair.py"],
                previous_registry={"entries":[]},current_registry={"entries":[]},
                read_review=lambda _:None,repo=ROOT)
    def test_old_open_pr_not_retroactively_stranded(self):
        event={"pull_request":{**pr(),"created_at":"2026-12-03T05:00:00Z"}}
        x=reviewer.verify_pr(event=event,changed=["scripts/repair.py"],
            previous_registry={},current_registry={},read_review=lambda _:None,repo=ROOT)
        self.assertEqual(x["status"],"HISTORICAL_PR_EXISTING_CI_GRANDFATHERED")
    def test_repair_review_exposes_missing_registry(self):
        event={"pull_request":{**pr(),"created_at":"2026-12-04T05:00:00Z"}}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/"tests").mkdir()
            (root/"tests/test_repair.py").write_text("def test_repro():pass")
            files=["scripts/repair.py","tests/test_repair.py",
                   "development_specs/change_reviews/myrepair.json"]
            review={"schema_version":1,"kind":"blocker_repair",
                    "summary":"Repaired reproducible problem","independent_test":"tests/test_repair.py"}
            with self.assertRaisesRegex(gate.ContinuityHold,"NOT_REGISTERED"):
                reviewer.verify_pr(event=event,changed=files,
                    previous_registry={"entries":[]},current_registry={"entries":[]},
                    read_review=lambda _:review,repo=root)
    def test_nonrepair_requires_explanation_not_a_silent_escape(self):
        event={"pull_request":{**pr(),"created_at":"2026-12-04T05:00:00Z",
                               "title":"Add new capability","labels":[]}}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/"tests").mkdir()
            (root/"tests/test_new.py").write_text("def test_a():pass")
            manifest={"schema_version":1,"kind":"new_capability","summary":"New feature",
                "independent_test":"tests/test_new.py",
                "why_not_blocker_repair":"This is a new feature rather than a blocker correction"}
            result=reviewer.verify_pr(event=event,changed=[
                "scripts/new.py","tests/test_new.py",
                "development_specs/change_reviews/new.json"],
                previous_registry={"entries":[]},current_registry={"entries":[]},
                read_review=lambda _:manifest,repo=root)
            self.assertEqual(result["status"],"CI_CHANGE_REVIEW_AND_REPAIR_GATES_PASSED")
    def test_handoff_write_idempotent_tamper_detected(self):
        with tempfile.TemporaryDirectory() as d:
            src={"main_sha":A,"open_prs":[],"contract_sha256":"a"*64}
            first=gate.handoff_write(d,src)
            self.assertEqual(first,gate.handoff_write(d,src))
            first.write_text("forged",encoding="utf8")
            with self.assertRaisesRegex(gate.ContinuityHold,"ALTERED"):
                gate.handoff_write(d,src)
    def test_cross_pc_claim_must_have_remote_git_identity(self):
        claim=gate.global_claim_ref("microgen_task_15")
        self.assertTrue(claim.startswith("refs/heads/"))
        self.assertEqual(gate.verify_global_claim("microgen_task_15",
            "YOGA6",claim,A,A)["status"],"REMOTE_TASK_CLAIM_VERIFIED")
        with self.assertRaisesRegex(gate.ContinuityHold,"NO_ATOMIC"):
            gate.verify_global_claim("microgen_task_15","HP",claim,A,B)
    def test_repair_registry_gate_is_present(self):
        text=(ROOT/"selenium_pipeline/recovery_registry_v1.json").read_text("utf8")
        self.assertIn("UNIVERSAL_FIVE_GATES_RECOVERY_20261204",text)

if __name__=="__main__":unittest.main()

class AtomicClaimTests(unittest.TestCase):
    def test_github_create_ref_must_be_new_then_read_back(self):
        from selenium_pipeline.development_global_task_claim_v1 import reserve_task
        ref=gate.global_claim_ref("microgen_task_27")
        writes=[]
        created={"ref":ref,"object":{"sha":A}}
        def write(path,branch,sha):
            writes.append((path,branch,sha))
            return created
        claim=reserve_task(task_id="microgen_task_27",
            owner_pc="YOGA6",verified_main_sha=A,creator=write,
            reader=lambda _:created,main_reader=lambda:A)
        self.assertEqual(claim["status"],"REMOTE_TASK_CLAIM_VERIFIED")
        self.assertEqual(len(writes),1)
        self.assertEqual(writes[0][1],ref)
    def test_no_second_owner_or_uncertain_post_replay(self):
        from selenium_pipeline.development_global_task_claim_v1 import reserve_task
        def rejected(*_):
            raise gate.ContinuityHold("GLOBAL_CLAIM_EXISTS_NO_REPLAY")
        with self.assertRaisesRegex(gate.ContinuityHold,"NO_REPLAY"):
            reserve_task(task_id="microgen_task_27",
                owner_pc="HP",verified_main_sha=A,creator=rejected)
    def test_changed_main_after_ref_created_stays_held(self):
        from selenium_pipeline.development_global_task_claim_v1 import reserve_task
        ref=gate.global_claim_ref("microgen_task_27")
        done={"ref":ref,"object":{"sha":A}}
        with self.assertRaisesRegex(gate.ContinuityHold,"MAIN_CHANGED"):
            reserve_task(task_id="microgen_task_27",owner_pc="DELL-115",
                verified_main_sha=A,creator=lambda *_:done,
                reader=lambda _:done,main_reader=lambda:B)

class ActualSourceMainFreshnessTests(unittest.TestCase):
    def test_real_startup_cannot_use_an_old_pc_checkout(self):
        with patch.object(bootstrap,"live_main",return_value=A),patch.object(
            bootstrap,"git",return_value=B):
            with self.assertRaisesRegex(gate.ContinuityHold,"CODE_SOURCE_MAIN_STALE"):
                bootstrap.snapshot(repo=ROOT,list_prs=lambda:[])
class PaginatedBacklogTests(unittest.TestCase):
    def test_one_hundred_plus_open_prs_are_not_silently_lost(self):
        entries=[pr(i+1,draft=True) for i in range(100)]
        entries.append(pr(101,draft=False))
        def get_page(path):
            if path.endswith("&page=1"):return entries[:100]
            if path.endswith("&page=2"):return entries[100:]
            if "/pulls/101" in path:return entries[100]
            raise AssertionError("Unexpected GitHub page "+path)
        with patch.object(bootstrap,"gh_api",side_effect=get_page):
            out=bootstrap.fresh_open_prs()
        self.assertEqual(len(out),101)
        result=gate.reconcile(out,main_sha=A)
        self.assertEqual(result["unresolved_count"],101)
        self.assertEqual(result["items"][100]["number"],101)
    def test_1000_pr_limit_holds_instead_of_truncating(self):
        rows=[pr(i+1,draft=True) for i in range(1000)]
        with patch.object(bootstrap,"gh_api",return_value=rows[:100]):
            with self.assertRaisesRegex(gate.ContinuityHold,"PR_PAGINATION"):
                bootstrap.fresh_open_prs()

class UnicodeGitHubBootstrapTests(unittest.TestCase):
    def test_utf8_github_pr_metadata_not_decoded_as_windows1252(self):
        from unittest.mock import Mock
        payload='{"title":"Repair 🚀 Python–Windows bridge","state":"open"}'
        simulated=Mock(returncode=0,stdout=payload.encode("utf8"))
        with patch.object(bootstrap.subprocess,"run",return_value=simulated):
            result=bootstrap.gh_api("repos/tlyoon/MicroGen_AI_Web/pulls?state=open")
        self.assertEqual(result["title"],"Repair 🚀 Python–Windows bridge")

class DriveVirtualFilesystemTests(unittest.TestCase):
    def test_google_drive_no_hardlink_uses_exclusive_mirror_creation(self):
        with tempfile.TemporaryDirectory() as d:
            evidence={"main_sha":A,"open_prs":[],"contract_sha256":"a"*64}
            with patch.object(gate.os,"link",side_effect=OSError(1,"Invalid function")):
                path=gate.handoff_write(d,evidence)
            self.assertTrue(path.is_file())
            self.assertEqual(path,gate.handoff_write(d,evidence))
            self.assertEqual(json.loads(path.read_text("utf8"))["record"],evidence)

class SafeLegacyPrAndCompactHandoffTests(unittest.TestCase):
    def test_old_pr_not_automatically_refreshed_or_force_merged(self):
        old=pr(51,mergeable_state="behind")
        old["created_at"]="2021-07-01T00:00:00Z"
        old["head"]["repo"]={"full_name":gate.REPO}
        self.assertFalse(bootstrap.managed_for_auto_integration(old))
        modern=pr(728,mergeable_state="behind")
        modern["created_at"]="2026-12-04T06:00:00Z"
        modern["head"]["repo"]={"full_name":gate.REPO}
        self.assertTrue(bootstrap.managed_for_auto_integration(modern))
    def test_handoff_keeps_full_json_but_shortens_new_chat_prompt(self):
        entries=[{"number":i+1,"head_sha":A,"status":"DRAFT_NOT_READY"}
                 for i in range(473)]
        entries.append({"number":725,"head_sha":B,"status":"FIX_FAILED_CI"})
        data={"main_sha":A,"contract_sha256":"a"*64,
              "unresolved_pr_count":474,"open_prs":entries,"owner_state":None}
        text=bootstrap.format_handoff(data)
        self.assertLess(len(text),3500)
        self.assertIn("473",text)
        self.assertIn("PR #725",text)
        self.assertNotIn("PR #1:",text)

class RegisteredRecoveryIntegrityTests(unittest.TestCase):
    def test_source_pinned_integrator_reflects_registered_repairs(self):
        import hashlib
        import re
        raw=(ROOT/"selenium_pipeline/recovery_registry_v1.json").read_bytes()
        registry_sha=hashlib.sha256(raw.replace(b"\r\n",b"\n")).hexdigest()
        integrator=(ROOT/"scripts/verified_git_integration_v1.py").read_text("utf8")
        self.assertIn('CI_REGISTRY_SHA = "'+registry_sha+'"', integrator)
        self.assertEqual(len(re.findall(r"(?m)^CI_REGISTRY_SHA = ",integrator)),1)

class LocalRemoteSelectionTests(unittest.TestCase):
    CANONICAL="https://github.com/tlyoon/MicroGen_AI_Web.git"

    def git(self,root,*args):
        return subprocess.run(["git","-C",str(root),*args],
                              capture_output=True,text=True,check=True).stdout.strip()

    def init(self,root,remotes=()):
        self.git(root,"init","--quiet")
        for name,url in remotes:
            self.git(root,"remote","add",name,url)

    def test_origin_only_clone_uses_exact_trusted_url_and_main_ref(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            self.init(root,[("origin",self.CANONICAL)])
            with patch.object(gate,"load_contract"),patch.object(
                    gate,"git",wraps=gate.git) as command:
                self.assertEqual(gate.live_main(root,main_provider=lambda:A),A)
            calls=[call.args[1:] for call in command.call_args_list]
            self.assertIn(("remote","get-url","origin"),calls)
            self.assertNotIn(("remote","get-url","github"),calls)
        with patch.object(gate,"load_contract"),patch.object(gate,"git") as command:
            command.side_effect=["origin",self.CANONICAL,A+"\trefs/heads/main"]
            self.assertEqual(gate.live_main(ROOT),A)
            self.assertEqual(command.call_args_list[-1].args[1:],
                             ("ls-remote","origin","refs/heads/main"))

    def test_wrong_origin_and_malformed_url_forms_fail_closed(self):
        bad=("https://github.com/other/MicroGen_AI_Web.git",
             "http://github.com/tlyoon/MicroGen_AI_Web.git",
             "https://github.com/tlyoon/MicroGen_AI_Web.git/",
             "https://github.com/tlyoon/MicroGen_AI_Web.git ",
             "https://github.com/tlyoon/MicroGen_AI_Web.git?x=1",
             "git@github.com:tlyoon/MicroGen_AI_Web.git")
        for url in bad:
            with self.subTest(url=url),tempfile.TemporaryDirectory() as d:
                root=Path(d)
                self.init(root,[("origin",url)])
                with patch.object(gate,"load_contract"):
                    with self.assertRaisesRegex(gate.ContinuityHold,"WRONG_REMOTE"):
                        gate.live_main(root,main_provider=lambda:A)

    def test_origin_exact_url_without_dot_git_is_allowed(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            self.init(root,[("origin","https://github.com/tlyoon/MicroGen_AI_Web")])
            with patch.object(gate,"load_contract"):
                self.assertEqual(gate.live_main(root,main_provider=lambda:A),A)

    def test_existing_wrong_github_blocks_good_origin(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            self.init(root,[("origin",self.CANONICAL),
                            ("github","https://github.com/attacker/repo.git")])
            with patch.object(gate,"load_contract"),patch.object(
                    gate,"git",wraps=gate.git) as command:
                with self.assertRaisesRegex(gate.ContinuityHold,"WRONG_REMOTE"):
                    gate.live_main(root,main_provider=lambda:A)
            calls=[call.args[1:] for call in command.call_args_list]
            self.assertIn(("remote","get-url","github"),calls)
            self.assertNotIn(("remote","get-url","origin"),calls)

    def test_exact_github_is_preferred_over_origin(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            self.init(root,[("origin","https://github.com/attacker/repo.git"),
                            ("github",self.CANONICAL)])
            with patch.object(gate,"load_contract"),patch.object(
                    gate,"git",wraps=gate.git) as command:
                self.assertEqual(gate.live_main(root,main_provider=lambda:A),A)
            calls=[call.args[1:] for call in command.call_args_list]
            self.assertIn(("remote","get-url","github"),calls)
            self.assertNotIn(("remote","get-url","origin"),calls)

    def test_missing_and_unreadable_remotes_and_git_failure_hold(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            self.init(root)
            with patch.object(gate,"load_contract"):
                with self.assertRaisesRegex(gate.ContinuityHold,"GIT_READ_UNAVAILABLE"):
                    gate.live_main(root,main_provider=lambda:A)
                self.git(root,"remote","add","origin",self.CANONICAL)
                self.git(root,"config","--unset","remote.origin.url")
                with self.assertRaisesRegex(gate.ContinuityHold,"WRONG_REMOTE"):
                    gate.live_main(root,main_provider=lambda:A)
        with tempfile.TemporaryDirectory() as d,patch.object(gate,"load_contract"):
            with self.assertRaisesRegex(gate.ContinuityHold,"GIT_READ_UNAVAILABLE"):
                gate.live_main(d,main_provider=lambda:A)

    def test_origin_fallback_keeps_strict_protected_main_sha_validation(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            self.init(root,[("origin",self.CANONICAL)])
            with patch.object(gate,"load_contract"):
                with self.assertRaisesRegex(gate.ContinuityHold,"MAIN_SHA_NOT_VERIFIED"):
                    gate.live_main(root,main_provider=lambda:"not-a-sha")


class WindowsContractCrlfCompatibilityTests(unittest.TestCase):
    @staticmethod
    def _git(repo, *args):
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def _init_contract_repo(self, root):
        self._git(root, "init")
        self._git(root, "config", "user.name", "MicroGen Test")
        self._git(root, "config", "user.email", "test@example.invalid")
        self._git(root, "config", "core.autocrlf", "false")
        blobs = {}
        for name in gate.CONTRACT_PATHS:
            p = root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            data = (
                f"# Universal contract {name}\n"
                f"line two verified bytes for {name} 1234567890\n"
            ).encode("utf-8")
            p.write_bytes(data)
            blobs[name] = data
        self._git(root, "add", ".")
        self._git(root, "commit", "-m", "Add canonical LF contract files")
        head = self._git(root, "rev-parse", "HEAD")
        return head, blobs

    def test_clean_exact_head_crlf_checkout_verifies_canonical_blob_and_rejects_tamper(self):
        attrs = (ROOT / ".gitattributes").read_text(encoding="utf-8")
        self.assertIn("AGENTS.md -text", attrs)
        self.assertIn(
            "docs/MicroGen_Universal_Verified_Code_Integration_and_Continuation_Contract_20261204.md -text",
            attrs,
        )

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            head, blobs = self._init_contract_repo(root)
            # Simulate a genuine core.autocrlf=true Windows checkout (LF blob in Git, CRLF on disk, clean index)
            self._git(root, "config", "core.autocrlf", "true")
            self._git(root, "config", "core.eol", "crlf")
            agents_path = root / "AGENTS.md"
            doc_rel = "docs/MicroGen_Universal_Verified_Code_Integration_and_Continuation_Contract_20261204.md"
            doc_path = root / doc_rel
            crlf_agents = blobs["AGENTS.md"].replace(b"\n", b"\r\n")
            crlf_doc = blobs[doc_rel].replace(b"\n", b"\r\n")
            agents_path.unlink()
            doc_path.unlink()
            self._git(root, "checkout", "--", "AGENTS.md", doc_rel)
            self.assertEqual(agents_path.read_bytes(), crlf_agents)
            self.assertEqual(doc_path.read_bytes(), crlf_doc)
            self.assertEqual(self._git(root, "status", "--porcelain=v1", "--untracked-files=all"), "")

            with patch.object(gate, "load_contract"):
                proof = gate.compare_contract(root, head)
                self.assertEqual(proof["status"], "LATEST_CONTRACT_VERIFIED")
                # Must preserve canonical LF Git blob digest and never rewrite the worktree file
                import hashlib
                self.assertEqual(proof["hashes"]["AGENTS.md"], hashlib.sha256(blobs["AGENTS.md"]).hexdigest())
                self.assertEqual(agents_path.read_bytes(), crlf_agents)

                # Negative 1: wrong HEAD must fail closed
                with self.assertRaisesRegex(gate.ContinuityHold, "STALE_CONTRACT_AGENTS.md"):
                    gate.compare_contract(root, A, read_blob=lambda n: blobs[n])

                # Negative 2: untracked file (dirty worktree) must fail closed
                stray = root / "untracked.tmp"
                stray.write_text("dirty", encoding="utf-8")
                try:
                    with self.assertRaisesRegex(gate.ContinuityHold, "STALE_CONTRACT_AGENTS.md"):
                        gate.compare_contract(root, head)
                finally:
                    stray.unlink()

                # Negative 3: UTF-8 BOM must fail closed
                agents_path.write_bytes(b"\xef\xbb\xbf" + crlf_agents)
                with self.assertRaisesRegex(gate.ContinuityHold, "STALE_CONTRACT_AGENTS.md"):
                    gate.compare_contract(root, head)

                # Negative 4: stray lone CR must fail closed
                agents_path.write_bytes(crlf_agents.replace(b"line two", b"line\rtwo"))
                with self.assertRaisesRegex(gate.ContinuityHold, "STALE_CONTRACT_AGENTS.md"):
                    gate.compare_contract(root, head)

                # Negative 5: modified text must fail closed
                agents_path.write_bytes(crlf_agents + b"tampered\r\n")
                with self.assertRaisesRegex(gate.ContinuityHold, "STALE_CONTRACT_AGENTS.md"):
                    gate.compare_contract(root, head)
