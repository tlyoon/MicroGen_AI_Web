"""Windows author fixtures, never genuine owner consent, independent QA or CI.

Real production bootstrap/core/native ports are exercised. Only external owner
and GitHub effects are fixtures. Real native process tests retain author tokens.
"""
from contextlib import nullcontext
import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from selenium_pipeline import development_maw_authorization_lifecycle_v1 as m
from selenium_pipeline import development_maw_lifecycle_controller_v1 as native
from selenium_pipeline import development_hp_bootstrap_continuation_v1 as bootstrap
from selenium_pipeline import development_hp_native_long_stage_v1 as longstage
from selenium_pipeline import development_hp_protected_integration_v1 as l1
from selenium_pipeline.development_hp_qa_process_v1 import encode, sha, read_record
from tests.test_development_hp_protected_integration_v1 import specimen, Ports, A, B, C

ROOT = Path(__file__).resolve().parents[1]
NOW = 1797465600
ISSUED = datetime.fromtimestamp(NOW, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
EXPIRES = datetime.fromtimestamp(NOW+7200, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
OWNER = dict(id=42529757, login="tlyoon", type="User")
ANCHOR = dict(number=774, node_id="fixture-original-issue", url="https://api.github.com/repos/tlyoon/MicroGen_AI_Web/issues/774")


def original_decision(**changed):
    value = dict(decision="ACCEPT", operation="SOURCE_ACCEPT_AND_PUBLISH", repository=l1.REPO,
                 policy_sha256=m.POLICY, base=A, operand_sha256="a"*64, nonce="b"*64,
                 owner_session_sha256="c"*64, expires=EXPIRES,
                 reason="Synthetic offline author fixture; this grants no live authority.")
    value.update(changed)
    return dict(id=1234, user=copy.deepcopy(OWNER), created_at=ISSUED, updated_at=ISSUED,
                issue_url=ANCHOR["url"], html_url="https://github.com/tlyoon/MicroGen_AI_Web/pull/774#issuecomment-1234",
                body=m.MARKER + "\n" + json.dumps(value, sort_keys=True))


def verify(comments=None, **kwargs):
    comments = [original_decision()] if comments is None else comments
    args = dict(comments=comments, direct=lambda cid: next(c for c in comments if c["id"] == cid),
                repository=dict(full_name=l1.REPO, owner=copy.deepcopy(OWNER)), actor=copy.deepcopy(OWNER),
                anchor=ANCHOR, operand="a"*64, nonce="b"*64, session_sha256="c"*64,
                operation="SOURCE_ACCEPT_AND_PUBLISH", base=A, now=NOW)
    args.update(kwargs)
    return m.verify_decision(**args)


class EvidenceTests(unittest.TestCase):
    def test_headless_original_exact_decision_is_reusable_evidence_only(self):
        first = verify()
        self.assertEqual(first["state"], "VERIFIED")
        self.assertFalse(first["independent_peer_review"])
        for _ in range(96): self.assertEqual(verify(), first)
        self.assertNotIn("merge_authorized", first)

    def test_missing_old_chat_wrong_actor_session_hash_base_and_operation(self):
        for change in ({"comments":[]}, {"comments":[dict(body="Old exact chat authorization", id=3)]},
                {"actor":dict(OWNER, id=3)}, {"actor":dict(OWNER, login="other")},
                {"actor":dict(OWNER, id=float(OWNER["id"]))},
                {"session_sha256":"d"*64}, {"operand":"d"*64}, {"base":B},
                {"operation":"PROTECTED_MERGE"}):
            with self.subTest(change=change), self.assertRaises((ValueError, KeyError)):
                verify(**change)

    def test_edited_stale_future_revoked_duplicate_and_wrong_link(self):
        cases = [dict(updated_at=EXPIRES), dict(created_at=EXPIRES), dict(user=dict(OWNER, id=9)),
                 dict(issue_url=ANCHOR["url"]+"0"), dict(html_url="https://example.invalid/1234")]
        for changed in cases:
            with self.subTest(changed=changed), self.assertRaises(ValueError): verify([dict(original_decision(), **changed)])
        for comment in (original_decision(expires=ISSUED), original_decision(issued=EXPIRES),
                        original_decision(decision="REVOKE"), original_decision(policy_sha256="0"*64)):
            with self.assertRaises(ValueError): verify([comment])
        with self.assertRaises(ValueError): verify(now=NOW+7200)
        with self.assertRaises(ValueError): verify(now=NOW-1)
        with self.assertRaises(ValueError): verify([original_decision(), original_decision()])
        second = dict(original_decision(), id=1235, html_url="https://github.com/tlyoon/MicroGen_AI_Web/pull/774#issuecomment-1235")
        with self.assertRaises(ValueError): verify([original_decision(), second])
        with self.assertRaises(ValueError): verify(direct=lambda _: dict(original_decision(), body="edited during read"))

    def test_same_nonce_revocation_is_terminal_not_latest_approval(self):
        revoked = dict(original_decision(decision="REVOKE"), id=1235,
                       html_url="https://github.com/tlyoon/MicroGen_AI_Web/pull/774#issuecomment-1235")
        with self.assertRaisesRegex(ValueError, "REVOKED"): verify([original_decision(), revoked])

    def test_owner_never_predicts_the_exact_server_creation_second(self):
        comment=original_decision()
        created=datetime.fromtimestamp(NOW+37,timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        comment.update(created_at=created,updated_at=created)
        self.assertEqual(verify([comment],now=NOW+38)['state'],'VERIFIED')

    def test_expired_history_allows_explicit_fresh_exact_renewal_only(self):
        renewed=original_decision(expires=datetime.fromtimestamp(NOW+10000,timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))
        renewed.update(id=1235,created_at=EXPIRES,updated_at=EXPIRES,
                       html_url='https://github.com/tlyoon/MicroGen_AI_Web/pull/774#issuecomment-1235')
        out=verify([original_decision(),renewed],now=NOW+7201)
        self.assertEqual(out['owner_comment_id'],1235)
        with self.assertRaises(ValueError): verify([original_decision()],now=NOW+7201)
        revoked=dict(original_decision(decision='REVOKE'),id=1236,
                     html_url='https://github.com/tlyoon/MicroGen_AI_Web/pull/774#issuecomment-1236')
        with self.assertRaisesRegex(ValueError,'REVOKED'):
            verify([original_decision(),renewed,revoked],now=NOW+7201)


class LifecyclePorts(Ports):
    def __init__(self, candidate):
        super().__init__(candidate)
        self.branch_exists = self.pr_exists = False
        self.accepted = True
        self.cached_operand = None
        self.manifest = self.release_proof = None
    def operand(self, c, p):
        l1.require(self.live["main"] == c["base"], "MAW_FRESH_PROTECTED_BASE_REQUIRED")
        l1.require(self.protected, "HP_L1_REQUIRED_SERVER_PROTECTION_NOT_VERIFIED")
        self.cached_operand = m.source_operand(c, p,
            protection=dict(state="VERIFIED", original_sha256="5"*64), anchor=ANCHOR,
            session=dict(machine="HP", session="fixture"), nonce="b"*64,
            executors={n:"1"*64 for n in m.EXECUTORS}, trusted={n:"2"*64 for n in m.TRUSTED}, changed_paths=["source.py"])
        return self.cached_operand
    def source_authority(self, operand, *, apply):
        if not self.accepted: return m.held("MAW_EXACT_OWNER_DECISION_MISSING_OR_DUPLICATE", "One exact external owner decision for this new source operand.")
        c = original_decision(operand_sha256=sha(encode(operand)), owner_session_sha256=operand["owner_session_sha256"])
        return verify([c], operand=sha(encode(operand)), session_sha256=operand["owner_session_sha256"])
    def publication(self, c, p):
        return dict(branch_verified=self.branch_exists, pr_verified=self.pr_exists,
                    pr=881 if self.pr_exists else None, head=p["head"] if self.branch_exists else None)
    def create_branch(self, c, p, operand, journal):
        self.effects.append("atomic-branch-claim")
        assert journal.intent("CREATE_BRANCH")
        if self.fault == "branch-before": raise TimeoutError("uncertain create before ack")
        self.branch_exists = True
        self.live["head"] = p["head"]
        if self.fault == "branch-after": raise TimeoutError("lost ack after atomic publication")
    def create_pr(self, c, p, operand, journal):
        self.effects.append("create-pr")
        assert self.branch_exists and journal.intent("CREATE_PR")
        if self.fault == "pr-before": raise TimeoutError("uncertain PR before ack")
        self.pr_exists = True
        self.live["pr"] = 881
        if self.fault == "pr-after": raise TimeoutError("lost PR acknowledgement")
    def reconciled_merge(self): return self.live["merged"]


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.c = specimen()
        self.c.update(pr=None, prior_head=A, branch="fix/maw-fixture-new-pr")
        self.ports = LifecyclePorts(self.c)
    def run_lifecycle(self, **kwargs): return m.Lifecycle(self.root, self.c, self.ports).run(**kwargs)

    def test_no_pr_operand_and_real_l1_handoff_stable_commit_after_publication(self):
        expected = l1.promotion_plan(self.c)
        out = self.run_lifecycle()
        self.assertTrue(out["protected_integrated"])
        self.assertFalse(out["owner_refreshed"] or out["cycle_closed"])
        self.assertEqual(self.ports.effects, ["atomic-branch-claim", "create-pr", "merge"])
        self.assertEqual(l1.promotion_plan(self.c), expected)
        self.assertIsNone(self.ports.cached_operand["existing_pr"])
        self.assertFalse(self.ports.cached_operand["merge_authorized"])
        self.assertLess(self.ports.calls.index("exact-ci"), self.ports.calls.index("peer-merge-review"))
        self.run_lifecycle()
        self.assertEqual(len(self.ports.effects), 3)

    def test_missing_new_authority_old_candidate_qa_fresh_base_and_protection(self):
        for fault in ("authority", "qa", "base", "protection"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as directory:
                ports = LifecyclePorts(self.c)
                if fault == "authority": ports.accepted = False
                if fault == "qa": ports.qa = False
                if fault == "base": ports.live["main"] = C
                if fault == "protection": ports.protected = False
                out = m.Lifecycle(Path(directory), self.c, ports).run()
                self.assertNotEqual(out["state"], "VERIFIED")
                self.assertEqual(ports.effects, [])

    def test_valid_publication_survives_no_peer_or_stale_ci_without_shadowing(self):
        for ci, peer, stage in (("stale",True,"EXACT_CI"), ("pending",True,"EXACT_CI"), ("success",False,"PR_REVIEW")):
            with self.subTest(ci=ci,peer=peer), tempfile.TemporaryDirectory() as directory:
                ports = LifecyclePorts(self.c); ports.ci, ports.peer = ci, peer
                out = m.Lifecycle(Path(directory), self.c, ports).run()
                self.assertEqual(out["stage"], stage)
                self.assertEqual(ports.effects, ["atomic-branch-claim", "create-pr"])

    def test_uncertain_each_mutation_crash_restart_and_no_replay(self):
        for fault in ("branch-before", "branch-after", "pr-before", "pr-after", "merge-before", "merge-after"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as directory:
                ports = LifecyclePorts(self.c); ports.fault = fault
                first = m.Lifecycle(Path(directory), self.c, ports).run()
                ports.fault = None
                second = m.Lifecycle(Path(directory), self.c, ports).run()
                for op in ("atomic-branch-claim", "create-pr", "merge"):
                    self.assertLessEqual(ports.effects.count(op), 1)
                self.assertEqual(second["state"], "UNCERTAIN_EFFECT" if fault.endswith("before") else "VERIFIED", (first, second))

    def test_fifteen_minute_unchanged_ticks_coalesce_and_do_not_request_again(self):
        self.ports.accepted = False
        self.run_lifecycle()
        count = len(list(self.root.iterdir()))
        for _ in range(96):
            self.assertEqual(self.run_lifecycle()["status"], "HELD")
        self.assertEqual(len(list(self.root.iterdir())), count)
        self.assertEqual(self.ports.effects, [])

    def test_native_read_timeout_is_durable_without_duplicate_decision_or_effect(self):
        with patch.object(self.ports,'operand',side_effect=subprocess.TimeoutExpired(['gh','api'],45)):
            out=self.run_lifecycle()
        self.assertEqual((out['status'],out['state']),('HELD','UNCERTAIN_EFFECT'))
        self.assertIn('existing decision',out['next_action'])
        self.assertEqual(self.ports.effects,[])

    def test_missing_parent_wrong_candidate_and_tamper_fail_closed(self):
        self.ports.accepted = False
        self.run_lifecycle()
        rows = m.Journal(self.root, l1.promotion_plan(self.c)["candidate_sha256"]).rows
        self.assertGreater(len(rows), 1)
        (self.root / (sha(encode(rows[0]))+".lifecycle.json")).unlink()
        with self.assertRaises(ValueError): m.Journal(self.root, l1.promotion_plan(self.c)["candidate_sha256"])
        with self.assertRaises(ValueError): m.Journal(self.root, "9"*64)


class NativePortTests(unittest.TestCase):
    def test_native_github_transport_pins_public_host_without_authentication_bypass(self):
        from types import SimpleNamespace
        calls=[]
        def run(argv,**kwargs):
            calls.append((argv,kwargs)); return SimpleNamespace(returncode=0,stdout=b'{}')
        with patch.object(native.native.subprocess,'run',side_effect=run):
            native.native.output(['gh','api','--method','GET','user'])
            self.assertEqual(calls[0][0][:4],['gh','api','--hostname','github.com'])
            with self.assertRaisesRegex(ValueError,'HOST_SCOPE'):
                native.native.output(['gh','api','--hostname','other.invalid','--method','GET','user'])
        self.assertEqual(len(calls),1)

    def test_source_session_uses_verified_boot_guid_not_raw_clock_bias(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); integration=root/'integration'; integration.mkdir()
            ports=native.NativeLifecyclePorts(root,{}, {},integration,candidate=specimen(),anchor_issue=774)
            owner=dict(machine='HP',profile='C:/Users/fixture',sid='fixture-sid',session_id=1,authentication_id='fixture-logon',
                       boot=dict(boot_id='fixture-boot',firmware=2,method='kernel',boot_time_100ns=123))
            with patch.object(ports.authority,'owner',return_value=owner):
                before=ports.session()
                owner['boot']['boot_time_100ns']+=10000
                self.assertEqual(ports.session(),before)
                owner['boot']['boot_id']='different-actual-boot'
                self.assertNotEqual(ports.session(),before)

    def test_real_native_prepublication_ports_progress_and_reconcile_without_a_pr(self):
        # Actual production operand/authority/publication ports + L1 + journals.
        # Only original external QA, owner custody and GitHub/Git transports
        # are fixtures. No live GitHub write or owner decision is generated.
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); repo=root/'repo'; repo.mkdir(); state=root/'state'; state.mkdir(); integration=state/'integration'; integration.mkdir()
            c=specimen(); c.update(pr=None,prior_head=A,branch='fix/maw-native-port-fixture')
            files={}
            for name in m.EXECUTORS:
                path=repo/name; path.parent.mkdir(parents=True,exist_ok=True); path.write_bytes((ROOT/name).read_bytes())
                files[name]=sha(path.read_bytes())
            c['entries']={n:dict(mode='100644',blob=l1.git_oid('blob',(repo/n).read_bytes()),sha256=pin) for n,pin in files.items()}
            ports=native.NativeLifecyclePorts(repo,{},dict(files=files),integration,candidate=c,anchor_issue=774,apply=True)
            ports.mock_effects=True  # External owner/QA/GitHub/Git services are fixtures.
            plan=ports.plan; live=dict(branch=False,pr=None); sends=[]
            rule=dict(required_status_checks=dict(strict=True,contexts=['offline-regressions','Full offline suite (Windows, Python 3.12)']),
                      enforce_admins=dict(enabled=True),allow_force_pushes=dict(enabled=False),allow_deletions=dict(enabled=False))
            session=dict(machine='HP',sid='fixture',session_id=1)
            def comment():
                return original_decision(operand_sha256=sha(encode(ports.cached_operand)),owner_session_sha256=sha(encode(session)),
                                         nonce=ports.cached_operand['nonce'])
            def get(path):
                if path.endswith('branches/main'): return dict(name='main',protected=True,commit=dict(sha=A))
                if path.endswith('branches/main/protection'): return rule
                if path.endswith('issues/774'): return ANCHOR
                if 'issues/comments/' in path: return comment()
                if 'pulls?state=all' in path: return [live['pr']] if live['pr'] else []
                if path.endswith('pulls/881'): return live['pr']
                if 'git/commits/' in path: return dict(sha=plan['head'],tree=dict(sha=plan['tree']),parents=[dict(sha=A)])
                raise AssertionError(path)
            def git(repo,*args,data=None):
                if args[0]=='ls-tree': return b''  # Amendment not yet deployed in this legacy fixture.
                if args[0]=='ls-remote':
                    return (f"{plan['head']} refs/heads/{c['branch']}\n{ports.claim(ports.cached_operand)[0]} refs/heads/microgen-integration-claims/{c['task']}\n".encode() if live['branch'] else b'')
                if args[0]=='hash-object':
                    kind=args[args.index('-t')+1] if '-t' in args else 'blob'
                    return (l1.git_oid(kind,data)+'\n').encode()
                raise AssertionError(args)
            def push(*args,**kwargs):
                self.assertTrue(m.Journal(state,plan['candidate_sha256']).intent('CREATE_BRANCH'))
                sends.append('atomic-branch-claim'); live['branch']=True
            def output(argv,**kwargs):
                if argv[3]=='GET': return json.dumps(OWNER if argv[-1]=='user' else dict(full_name=l1.REPO,owner=OWNER)).encode()
                self.assertEqual(argv[3],'POST'); self.assertTrue(m.Journal(state,plan['candidate_sha256']).intent('CREATE_PR'))
                body=json.loads(kwargs['data']); self.assertEqual((body['head'],body['base']),(c['branch'],'main'))
                sends.append('create-pr'); live['pr']=dict(number=881,node_id='fixture-new-pr-node',url=f'https://api.github.com/repos/{l1.REPO}/pulls/881',
                    user=OWNER,head=dict(sha=plan['head'],ref=c['branch'],repo=dict(full_name=l1.REPO)),
                    base=dict(sha=A,ref='main',repo=dict(full_name=l1.REPO)),state='open',merged=False,draft=False)
                return json.dumps(live['pr']).encode()
            with patch.object(ports,'verify_candidate',return_value=l1.row('VERIFIED','FIXTURE_ORIGINAL_NATIVE_QA')), \
                 patch.object(ports,'reconcile_prior',return_value=l1.row('VERIFIED','FIXTURE_PRIOR_CLAIM')), \
                 patch.object(ports,'session',return_value=session),patch.object(ports,'adoption'), \
                 patch.object(ports,'protected_verifiers',return_value={n:'2'*64 for n in m.TRUSTED}), \
                 patch.object(ports,'custody',return_value=nullcontext()),patch.object(ports,'owner_comments',side_effect=lambda _: [comment()]), \
                 patch.object(native.native,'base_entries',return_value={}),patch.object(native.native,'github',side_effect=get), \
                 patch.object(native.native,'_git',side_effect=git),patch.object(native.native,'output',side_effect=output), \
                 patch.object(native.time,'time',return_value=NOW), \
                 patch('scripts.verified_git_integration_v1.push_new_frozen_with_claim',side_effect=push):
                out=m.Lifecycle(state,c,ports).run(until='PROMOTE_TESTED_SOURCE')
                self.assertEqual(out['state'],'VERIFIED',out)
                self.assertEqual(read_record(state/'pr-link.json')['node_id'],'fixture-new-pr-node')
                ports.cached_operand=None; ports.number=None  # Reload original evidence after a controller restart.
                self.assertEqual(m.Lifecycle(state,c,ports).run(until='PROMOTE_TESTED_SOURCE')['state'],'VERIFIED')
                self.assertEqual(sends,['atomic-branch-claim','create-pr'])

    def test_real_native_headless_consumer_reads_original_service_decision(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); integration=root/"integration"; integration.mkdir()
            c=specimen(); ports=native.NativeLifecyclePorts(root,{}, {},integration,candidate=c,anchor_issue=774,apply=True)
            session=dict(machine="HP",sid="fixture",session_id=3)
            operand=dict(anchor=ANCHOR,nonce="b"*64,owner_session_sha256=sha(encode(session)),source_sha256="d"*64)
            comment=original_decision(operand_sha256=sha(encode(operand)),owner_session_sha256=sha(encode(session)))
            reads=[]
            actor=copy.deepcopy(OWNER)
            def output(argv, **kwargs):
                reads.append(argv)
                self.assertEqual(argv[:4],["gh","api","--method","GET"])
                return json.dumps(actor if argv[-1]=="user" else dict(full_name=l1.REPO,owner=OWNER)).encode()
            with patch.object(ports,"session",return_value=session),patch.object(ports,"adoption"), \
                 patch.object(ports,"protected_verifiers",return_value={}),patch.object(ports,"owner_comments",return_value=[comment]), \
                 patch.object(native.native,"github",return_value=comment),patch.object(native.native,"_git",return_value=b""),patch.object(native.native,"output",side_effect=output),patch.object(native.time,"time",return_value=NOW):
                first=ports.source_authority(operand,apply=True)
                self.assertEqual(first["state"],"VERIFIED")
                self.assertEqual(ports.source_authority(operand,apply=True),first)
                actor['id']=99
                wrong=ports.source_authority(operand,apply=True)
                self.assertEqual(wrong['status'],'HELD')
                self.assertIn('already supplied decision',wrong['next_action'])
                ports.authority.apply=False
                self.assertEqual(ports.source_authority(operand,apply=True)["status"],"HELD")
            self.assertTrue(reads)

    def test_native_peer_first_and_changes_requested_veto_shadow_no_valid_owner(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); integration=root/"integration"; integration.mkdir()
            c=specimen(); ports=native.NativeLifecyclePorts(root,{}, {},integration,candidate=c,anchor_issue=774)
            snap=dict(head=ports.plan["head"],base=A,main=A,author="tlyoon")
            for state in ("APPROVED","CHANGES_REQUESTED"):
                rows=[dict(id=1,state=state,commit_id=ports.plan["head"],user=dict(login="peer",type="User"))]
                def get(path): return dict(permission="write") if "/permission" in path else rows
                with patch.object(ports,"snapshot",return_value=snap),patch.object(native.native,"github",side_effect=get), \
                     patch.object(ports,"decision",side_effect=AssertionError("Peer/veto must be evaluated first")):
                    out=ports.merge_review(c,ports.plan,dict(state="VERIFIED"))
                    self.assertEqual(out["state"],"VERIFIED" if state=="APPROVED" else "MISSING_PERMISSION")

    def test_bootstrap_calls_real_lifecycle_then_original_l1_without_installed_l2(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            c=specimen(); c.update(pr=None,prior_head=A,branch="fix/maw-fixture-new-pr")
            fixture=LifecyclePorts(c)
            options=dict(root=str(root),headless_owner_issue=774,new_pr_branch=c["branch"],qa_result_sha256=c["qa_result_sha256"],apply=True)
            port=bootstrap.CandidatePorts(ROOT,dict(task=c["task"],base=A),{},integration=options)
            with patch.object(native.native,"candidate",return_value=c), \
                 patch.object(native,"NativeLifecyclePorts",return_value=fixture):
                out=port.integration_step("MERGED_FILES")
            self.assertTrue(out["protected_integrated"])
            self.assertEqual(fixture.effects,["atomic-branch-claim","create-pr","merge"])

    def test_actual_bootstrap_entrypoint_exposes_headless_and_new_pr_without_effects(self):
        p = subprocess.run([sys.executable, "-B", "scripts/Continue-HPBootstrap.py", "--help"], cwd=ROOT,
            capture_output=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(b"--headless-owner-issue", p.stdout)
        self.assertIn(b"--new-pr-branch", p.stdout)
        self.assertIn("Lifecycle(root, frozen, ports)", (ROOT/"selenium_pipeline/development_hp_bootstrap_continuation_v1.py").read_text("utf8"))

    def test_native_candidate_cannot_replace_protected_verifier_or_adopt_policy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); integration = root/"integration"; integration.mkdir()
            c = specimen()
            ports = native.NativeLifecyclePorts(root, {}, {}, integration, candidate=c, anchor_issue=774)
            with patch.object(native.native, "_git", return_value=b"protected"), \
                 patch.object(native, "regular", return_value=type("Changed", (), {"read_bytes":lambda _:b"candidate"})()):
                with self.assertRaisesRegex(ValueError, "CANNOT_REPLACE"): ports.protected_verifiers()
            with patch.object(ports, "session", return_value={}), patch.object(ports, "protected_verifiers", side_effect=ValueError("CANDIDATE_SELF_ADMISSION_FORBIDDEN")):
                out = ports.decision(dict(anchor=ANCHOR), "SOURCE_ACCEPT_AND_PUBLISH", apply=False)
                self.assertEqual(out["status"], "HELD")

    def test_new_branch_port_uses_atomic_advertised_absence_and_no_force(self):
        from scripts import verified_git_integration_v1 as git
        calls = []
        with tempfile.TemporaryDirectory() as directory:
            def run(repo, *args):
                calls.append(args)
                if args[:2] == ("remote", "get-url"): return type("Result", (), {"stdout":git.EXPECTED_URL})()
                hook = next(a[15:] for a in args if a.startswith("core.hooksPath="))
                raw = (Path(hook)/"pre-push").read_text("ascii")
                self.assertIn("0"*40, raw)
                self.assertIn("microgen-integration-claims/fixture-new", raw)
                return type("Result", (), {"stdout":""})()
            with patch.object(git, "git", side_effect=run), patch.object(git, "ancestor", return_value=True):
                git.push_new_frozen_with_claim(Path(directory), Path(directory)/"state.json", "fix/maw-fixture", A,B,"fixture-new",C)
        args = calls[-1]
        self.assertIn("--atomic", args)
        self.assertFalse(any("force" in a or a.startswith("+") for a in args))

    def test_native_long_stage_start_is_real_headless_nonblocking_and_not_replayed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            spec = dict(source=str(root), deadline_seconds=5)
            code = "import time; from pathlib import Path; p=Path('starts.txt'); p.write_text('one'); time.sleep(2)"
            stage = longstage.LongStage(root, "a"*64)
            before = time.monotonic()
            result = stage.start([sys.executable,"-I","-B","-c",code], spec)
            self.assertLess(time.monotonic()-before, 1.8)
            self.assertEqual(result["status"], "RUNNING", result)
            self.assertGreater(result["actual_start"]["pid"], 0)
            self.assertTrue(result["actual_start"]["token"]["restricted"] or not result["independent_acceptance"])
            for _ in range(3): self.assertEqual(stage.start([sys.executable,"-I","-B","-c",code], spec)["actual_start"], result["actual_start"])
            # Wait only for this harmless fixture, never terminate an installed worker.
            time.sleep(2.2)
            self.assertEqual(stage.observe()["status"], "UNCERTAIN")
            self.assertEqual((root/"starts.txt").read_text(), "one")
            self.assertEqual(len(list(root.glob("*.long"))), 1)

    def test_real_guardian_survives_short_tick_job_close_with_ancestor_containment(self):
        from selenium_pipeline.development_hp_tick_process_v1 import execute_tick,in_job
        from selenium_pipeline import development_zenbook_windows_observer_v1 as observer
        from selenium_pipeline import development_hp_independent_qa_v1 as qa
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); tick=root/'tick'; tick.mkdir()
            child="import time;from pathlib import Path;time.sleep(2);Path('survived.txt').write_text('after short tick exit')"
            code='''import sys,os,json
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from selenium_pipeline.development_hp_tick_process_v1 import parent_binding,ENVIRONMENT
from selenium_pipeline.development_hp_native_long_stage_v1 import LongStage
root=Path(sys.argv[2]); binding=parent_binding(Path(os.environ[ENVIRONMENT]))
stage=LongStage(root,'b'*64)
r=stage.start([sys.executable,'-I','-B','-c',sys.argv[3]],dict(source=str(root),deadline_seconds=10),tick_parent=binding)
assert r['status']=='RUNNING',r
(root/'guardian.json').write_text(json.dumps(r))
'''
            result=execute_tick([sys.executable,'-I','-B','-c',code,str(ROOT),str(root),child],cwd=root,folder=tick,timeout=30)
            self.assertEqual(result['status'],'TERMINAL',result)
            self.assertEqual(result['terminal']['terminal']['exit_code'],0,(tick/'stderr.raw').read_text('utf8'))
            qa.verify_process(tick)  # Original protected verifier, unchanged.
            guardian=read_record(root/'guardian.json')
            original=read_record(tick/'intent.json')
            self.assertEqual(original['job_flags'],0x2800)
            if original['enclosing_job_flags'] is not None and not original['enclosing_job_flags'] & 0x1800:
                with observer.open_process(guardian['actual_start']['pid']) as handle:
                    self.assertTrue(in_job(handle.handle))  # No escape from the author's enclosing job.
            time.sleep(2.3)
            self.assertEqual((root/'survived.txt').read_text(),'after short tick exit')
            self.assertFalse(guardian['independent_acceptance'])


if __name__ == "__main__": unittest.main()
