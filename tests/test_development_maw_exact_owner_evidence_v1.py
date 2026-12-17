"""Offline adversaries. Synthetic comments are never real authority."""
import copy
import unittest
from datetime import datetime, timezone, timedelta
from selenium_pipeline import development_maw_exact_owner_evidence_v1 as m

class OwnerEvidenceTests(unittest.TestCase):
    def setUp(self):
        owner = {"id": 1, "login": "tlyoon", "type": "User"}
        self.head, self.packet = "a"*40, "b"*64
        self.now = datetime(2026,12,15,13,30,tzinfo=timezone.utc)
        self.args = dict(repository=m.REPO, owner=owner, actor=copy.deepcopy(owner),
            pr=774, head=self.head, packet=self.packet, complete=True, now=self.now,
            comments=[{"id":10, "user":copy.deepcopy(owner),
                       "body":m.statement(774,self.head,self.packet),
                       "created_at":"2026-12-15T13:00:00Z",
                       "updated_at":"2026-12-15T13:00:00Z"}], reviews=[])
    def result(self, **changes):
        return m.select_owner_evidence(**{**self.args, **changes})
    def test_exact_decision_is_only_evidence(self):
        r=self.result()
        self.assertEqual(r["state"],"VERIFIED_EVIDENCE_ONLY")
        self.assertFalse(r["effect_authorized"] or r["independent_peer_review"])
    def test_github_crlf_comment(self):
        c=copy.deepcopy(self.args["comments"]); c[0]["body"]=c[0]["body"].replace("\n","\r\n")
        self.assertEqual(self.result(comments=c)["state"],"VERIFIED_EVIDENCE_ONLY")
    def test_no_comment(self):
        self.assertEqual(self.result(comments=[])["reason"],"AUTHENTIC_EXACT_OWNER_COMMENT_REQUIRED")
    def test_wrong_repository_actor_operands(self):
        for changes in (dict(repository="other/repo"),dict(actor={"id":2,"login":"tlyoon","type":"User"}),
                        dict(pr=775),dict(head="b"*40),dict(packet="c"*64)):
            with self.subTest(changes=changes):
                self.assertEqual(self.result(**changes)["state"],"HELD")
    def test_wrong_comment_author(self):
        c=copy.deepcopy(self.args["comments"]); c[0]["user"]["id"]=2
        self.assertEqual(self.result(comments=c)["state"],"HELD")
    def test_expired_future_edited(self):
        for now in (self.now+timedelta(hours=2),self.now-timedelta(hours=2)):
            self.assertEqual(self.result(now=now)["state"],"HELD")
        c=copy.deepcopy(self.args["comments"]); c[0]["updated_at"]="2026-12-15T13:01:00Z"
        self.assertEqual(self.result(comments=c)["state"],"HELD")
    def test_revoked(self):
        c=copy.deepcopy(self.args["comments"]); c.append(dict(c[0],id=11,body=m.MARKER+" REVOKE"))
        self.assertEqual(self.result(comments=c)["state"],"HELD")
    def test_changes_requested(self):
        r=[{"id":3,"state":"CHANGES_REQUESTED","user":{"id":5}}]
        self.assertEqual(self.result(reviews=r)["reason"],"UNRESOLVED_CHANGES_REQUESTED")
    def test_missing_or_malformed_inventory(self):
        for changes in (dict(complete=False),dict(comments=[{}]),dict(reviews=[{}])):
            self.assertEqual(self.result(**changes)["state"],"HELD")
    def test_no_implicit_peer_or_routine_grant(self):
        c=copy.deepcopy(self.args["comments"]); c[0]["body"]=m.MARKER+"\nI approve everything"
        self.assertEqual(self.result(comments=c)["state"],"HELD")
    def test_duplicate_ids(self):
        c=self.args["comments"]*2
        self.assertEqual(self.result(comments=c)["reason"],"AMBIGUOUS_OWNER_DECISION")

if __name__=="__main__": unittest.main()
