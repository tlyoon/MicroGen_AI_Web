"""Offline packet and native hold-path regression tests, no real authority."""
import copy
import tempfile
import unittest
from unittest.mock import patch
from selenium_pipeline import development_hp_protected_integration_v1 as l1
from selenium_pipeline import development_hp_integration_controller_v1 as native
from selenium_pipeline.development_ci_gated_merge_v1 import canonical,PASS
from selenium_pipeline.development_hp_qa_process_v1 import sha
from selenium_pipeline.development_maw_owner_release_packet_v1 import build_packet
from tests.test_development_hp_protected_integration_v1 import specimen

class PacketTests(unittest.TestCase):
    def setUp(self):
        self.c=specimen();self.p=l1.promotion_plan(self.c)
        proof={"status":PASS,"repo":l1.REPO,"pr_number":774,"head_sha":self.p["head"],
               "base_sha":self.c["base"],"workflow_run_id":42}
        proof["evidence_fingerprint"]=sha(canonical(proof))
        self.ci={"state":"VERIFIED","proof":proof}
        self.protection={"state":"VERIFIED","original_sha256":"f"*64}
        self.base={"source.py":("100644","a"*40)}
        self.pr={"number":774,"state":"open","merged":False,"draft":False,
                 "head":{"sha":self.p["head"],"repo":{"full_name":l1.REPO}},
                 "base":{"sha":self.c["base"],"ref":"main","repo":{"full_name":l1.REPO}},
                 "changed_files":1,"additions":1,"deletions":1}
        self.commit={"sha":self.p["head"],"tree":{"sha":self.p["tree"]}}
        self.files=[{"filename":"source.py","status":"modified",
                     "sha":self.c["entries"]["source.py"]["blob"],"additions":1,"deletions":1}]
    def build(self):
        return build_packet(self.c,self.p,self.ci,self.protection,self.base,self.pr,self.commit,self.files)
    def test_deterministic_bound_packet_not_authority(self):
        a,b=self.build(),self.build()
        self.assertEqual(a,b)
        self.assertFalse(a["effect_authorized"] or a["independent_peer_review"])
        self.assertIn(a["packet_sha256"],a["owner_statement"])
        self.assertEqual(a["packet"]["qa_result_sha256"],self.c["qa_result_sha256"])
    def test_prepublication_candidate_binds_real_pr_without_changing_commit(self):
        self.c.update(pr=None,prior_head=self.c["base"])
        self.p=l1.promotion_plan(self.c)
        self.pr["head"]["sha"]=self.commit["sha"]=self.ci["proof"]["head_sha"]=self.p["head"]
        proof=self.ci["proof"]
        proof["evidence_fingerprint"]=sha(canonical({k:v for k,v in proof.items() if k!="evidence_fingerprint"}))
        expected=copy.deepcopy(self.p)
        with patch("selenium_pipeline.development_maw_owner_release_packet_v1.statement",side_effect=AssertionError("No owner statement generated on lifecycle path")):
            value=build_packet(self.c,self.p,self.ci,self.protection,self.base,self.pr,self.commit,self.files,include_owner_statement=False)
        self.assertEqual(value["packet"]["pr"],774)
        self.assertEqual(l1.promotion_plan(self.c),expected)
        self.assertNotIn("owner_statement",value)
    def test_reject_diff_inventory_failures(self):
        original=copy.deepcopy(self.files)
        for change in ([],original*2,[dict(original[0],sha="e"*40)],
                       [dict(original[0],filename="wrong.py")],[dict(original[0],additions=100)],
                       [dict(original[0],status="renamed")]):
            self.files=change
            with self.subTest(change=change),self.assertRaises(ValueError): self.build()
    def test_reject_stale_ci_protection_and_tree(self):
        for obj,key,value in ((self.ci,"state","PENDING_CI"),(self.ci["proof"],"base_sha","e"*40),
                              (self.protection,"state","MISSING_PERMISSION"),(self.commit["tree"],"sha","b"*40),
                              (self.pr,"state","closed")):
            before=obj[key];obj[key]=value
            with self.subTest(key=key),self.assertRaises(ValueError): self.build()
            obj[key]=before
    def test_added_and_removed_paths_are_bound(self):
        self.base={"old.py":("100644","a"*40)}
        self.pr.update(changed_files=2,additions=1,deletions=1)
        self.files=[dict(self.files[0],status="added",deletions=0),
                    {"filename":"old.py","status":"removed","sha":"a"*40,"additions":0,"deletions":1}]
        self.assertEqual(self.build()["packet"]["changed_paths"],["old.py","source.py"])
    def test_native_hold_generates_only_operand(self):
        with tempfile.TemporaryDirectory() as root:
            ports=native.NativePorts(root,{}, {},root)
            snap={"head":self.p["head"],"base":self.c["base"],"main":self.c["base"],"author":"tlyoon"}
            with patch.object(ports,"snapshot",return_value=snap),patch.object(native,"github",return_value=[]),patch.object(ports,"owner_review_packet",return_value=self.build()) as pack:
                result=ports.merge_review(self.c,self.p,self.ci)
                self.assertEqual(result["state"],"MISSING_PERMISSION")
                self.assertFalse(result["owner_review_packet"]["effect_authorized"])
                pack.assert_called_once()
            reviews=[{"id":1,"state":"CHANGES_REQUESTED","user":{"login":"peer","type":"User"}}]
            with patch.object(ports,"snapshot",return_value=snap),patch.object(native,"github",return_value=reviews),patch.object(ports,"owner_review_packet",side_effect=AssertionError("must not override review")):
                self.assertEqual(ports.merge_review(self.c,self.p,self.ci)["reason"],"UNRESOLVED_GITHUB_CHANGES_REQUESTED")

    def test_unadmitted_candidate_cannot_use_own_policy(self):
        with tempfile.TemporaryDirectory() as root:
            ports=native.NativePorts(root,{}, {},root,apply=True)
            self.assertFalse(ports.owner_policy_admitted(self.c))
            snap={"head":self.p["head"],"base":self.c["base"],"main":self.c["base"],"author":"tlyoon"}
            with patch.object(ports,"snapshot",return_value=snap),patch.object(native,"github",return_value=[]),patch.object(ports,"owner_review_packet",return_value=self.build()),patch.object(ports,"exact_owner_review",side_effect=AssertionError("unadmitted route")):
                self.assertEqual(ports.merge_review(self.c,self.p,self.ci)["state"],"MISSING_PERMISSION")

    def test_admitted_owner_route_preserves_peer_first_and_changes_requested(self):
        with tempfile.TemporaryDirectory() as root:
            ports=native.NativePorts(root,{}, {},root)
            snap={"head":self.p["head"],"base":self.c["base"],"main":self.c["base"],"author":"tlyoon"}
            decision=l1.row("VERIFIED","AUTHENTIC_PROTECTED_MAW_EXACT_OWNER_DECISION",route="OWNER_EXACT_HEAD",independent_peer_review=False)
            with patch.object(ports,"snapshot",return_value=snap),patch.object(native,"github",return_value=[]),patch.object(ports,"owner_policy_admitted",return_value=True),patch.object(ports,"owner_review_packet",return_value=self.build()),patch.object(ports,"exact_owner_review",return_value=decision) as check:
                self.assertEqual(ports.merge_review(self.c,self.p,self.ci),decision)
                check.assert_called_once()
            reviews=[{"id":1,"state":"CHANGES_REQUESTED","user":{"login":"peer","type":"User"}}]
            with patch.object(ports,"snapshot",return_value=snap),patch.object(native,"github",return_value=reviews),patch.object(ports,"owner_policy_admitted",return_value=True),patch.object(ports,"exact_owner_review",side_effect=AssertionError("change request cannot be overridden")):
                self.assertEqual(ports.merge_review(self.c,self.p,self.ci)["reason"],"UNRESOLVED_GITHUB_CHANGES_REQUESTED")

    def test_owner_comment_effect_requires_explicit_apply_and_native_owner(self):
        review=l1.row("VERIFIED","AUTHENTIC_PROTECTED_MAW_EXACT_OWNER_DECISION",route="OWNER_EXACT_HEAD")
        with tempfile.TemporaryDirectory() as root:
            for apply in (False,True):
                ports=native.NativePorts(root,{}, {},root,apply=apply)
                with patch.object(ports,"exact_ci",return_value=self.ci),patch.object(ports,"merge_review",return_value=review),patch.object(ports.authority,"owner",return_value={"machine":"HP"}) as own:
                    result=ports.authorize("PROTECTED_MERGE",self.c,self.p)
                    self.assertEqual(result["state"],"VERIFIED" if apply else "MISSING_PERMISSION")
                    self.assertEqual(own.call_count,int(apply))
            ports=native.NativePorts(root,{}, {},root,apply=True)
            with patch.object(ports,"exact_ci",return_value=self.ci),patch.object(ports,"merge_review",return_value=review),patch.object(ports.authority,"owner",side_effect=ValueError("restricted author")):
                with self.assertRaisesRegex(ValueError,"restricted author"):
                    ports.authorize("PROTECTED_MERGE",self.c,self.p)

    def test_owner_merge_requires_original_matching_durable_intent(self):
        review=l1.row("VERIFIED","AUTHENTIC_PROTECTED_MAW_EXACT_OWNER_DECISION",route="OWNER_EXACT_HEAD")
        with tempfile.TemporaryDirectory() as root:
            ports=native.NativePorts(root,{}, {},root,apply=True)
            from selenium_pipeline import development_ci_gated_merge_v1 as gate
            def invoke(**kwargs):
                return kwargs["merge_fn"](774,self.p["head"])
            with patch.object(gate,"gate",side_effect=invoke),patch.object(ports,"exact_ci",return_value=self.ci),patch.object(ports,"protection",return_value=self.protection),patch.object(ports,"merge_review",return_value=review),patch.object(l1.Journal,"original_intent",return_value=None),patch.object(native,"output",side_effect=AssertionError("no effect")):
                with self.assertRaisesRegex(ValueError,"INTENT_REQUIRED"):
                    ports.merge(self.c,self.p,self.ci)
            old={"evidence":{"plan":self.p,"ci":self.ci,"review":dict(review,owner_comment_id=99),"protection":self.protection}}
            with patch.object(gate,"gate",side_effect=invoke),patch.object(ports,"exact_ci",return_value=self.ci),patch.object(ports,"protection",return_value=self.protection),patch.object(ports,"merge_review",return_value=review),patch.object(l1.Journal,"original_intent",return_value=old),patch.object(native,"output",side_effect=AssertionError("no effect")):
                with self.assertRaisesRegex(ValueError,"INTENT_CHANGED"):
                    ports.merge(self.c,self.p,self.ci)


    def test_real_native_decision_readback_and_policy_revocation(self):
        from datetime import datetime, timezone
        from selenium_pipeline.development_maw_exact_owner_evidence_v1 import statement
        import json
        owner={"id":42529757,"login":"tlyoon","type":"User"}
        adoption={"id":7737649650,"user":owner,"created_at":"2026-12-15T14:06:27Z",
                  "updated_at":"2026-12-15T14:06:27Z","body":statement(774,
                    "7b08f125049969b74a3ca58af503b8cf277552bf",
                    "15f1eabffb96838c8bdb00dc6d6335db2bc940f8cd22f1ff439bb51f639d8111")}
        self.c["pr"]=775;self.p=l1.promotion_plan(self.c)
        packet={"packet_sha256":"b"*64}
        issued=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        decision={"id":99,"user":owner,"created_at":issued,"updated_at":issued,
                  "body":statement(775,self.p["head"],packet["packet_sha256"])}
        original={"merged":True,"head":{"sha":"7b08f125049969b74a3ca58af503b8cf277552bf"},
                  "merge_commit_sha":"8748fc1ec3d32872e6d68482654db2c3b84f4a6a"}
        with tempfile.TemporaryDirectory() as root:
            ports=native.NativePorts(root,{}, {},root)
            def output(argv):
                value=owner if argv[-1]=="user" else {"full_name":l1.REPO,"owner":owner}
                return json.dumps(value).encode()
            rows={774:[adoption],775:[decision]}
            with patch.object(ports,"owner_policy_admitted",return_value=True),patch.object(native,"output",side_effect=output),patch.object(native,"github",return_value=original),patch.object(ports,"owner_comments",side_effect=lambda pr:rows[pr]),patch.object(ports,"owner_review_packet",return_value=packet):
                result=ports.exact_owner_review(self.c,self.p,self.ci,packet,[])
                self.assertEqual(result["route"],"OWNER_EXACT_HEAD")
                self.assertFalse(result["independent_peer_review"])
                rows[775]=[]
                self.assertEqual(ports.exact_owner_review(self.c,self.p,self.ci,packet,[])["state"],"MISSING_PERMISSION")
                rows[775]=[decision]
                rows[774]=[adoption,dict(adoption,id=7737649651,body="MAW_OWNER_POLICY_REVOKE_V1")]
                with self.assertRaisesRegex(ValueError,"POLICY_REVOKED"):
                    ports.exact_owner_review(self.c,self.p,self.ci,packet,[])
                rows[774]=[dict(adoption,body="tampered")]
                with self.assertRaisesRegex(ValueError,"ADOPTION_MISSING_OR_CHANGED"):
                    ports.exact_owner_review(self.c,self.p,self.ci,packet,[])

    def test_final_native_route_cannot_drift_from_durable_intent(self):
        original=l1.row("VERIFIED","AUTHENTIC_PROTECTED_MAW_EXACT_OWNER_DECISION",route="OWNER_EXACT_HEAD")
        peer=l1.row("VERIFIED","REAL_EXACT_HEAD_INDEPENDENT_GITHUB_PEER",route="INDEPENDENT_GITHUB_PEER")
        with tempfile.TemporaryDirectory() as root:
            ports=native.NativePorts(root,{}, {},root,apply=True)
            from selenium_pipeline import development_ci_gated_merge_v1 as gate
            intent={"evidence":{"plan":self.p,"ci":self.ci,"review":original,"protection":self.protection}}
            with patch.object(gate,"gate",side_effect=lambda **kw:kw["merge_fn"](774,self.p["head"])),patch.object(ports,"exact_ci",return_value=self.ci),patch.object(ports,"protection",return_value=self.protection),patch.object(ports,"merge_review",return_value=peer),patch.object(l1.Journal,"original_intent",return_value=intent),patch.object(native,"output",side_effect=AssertionError("no effect")):
                with self.assertRaisesRegex(ValueError,"INTENT_CHANGED"):
                    ports.merge(self.c,self.p,self.ci)

if __name__=="__main__":unittest.main()
