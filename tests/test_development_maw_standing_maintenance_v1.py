"""Standing grant tests use service fixtures; no live effect or approval."""
from copy import deepcopy
from datetime import datetime, timezone
import json
import pytest
from selenium_pipeline import development_maw_standing_maintenance_v1 as s
from selenium_pipeline.development_hp_qa_process_v1 import encode, sha
from selenium_pipeline.development_hp_protected_integration_v1 import git_oid, REPO

OWNER = dict(id=s.OWNER, login="tlyoon", type="User")
REVIEWER = dict(id=123, login="reviewer", type="User")
ANCHOR = dict(number=s.ISSUE, node_id="issue", url=f"https://api.github.com/repos/{REPO}/issues/{s.ISSUE}")
NOW = int(datetime(2026, 12, 18, 12, tzinfo=timezone.utc).timestamp())
PATH = "tests/test_image_crop.py"
GRANT = dict(decision="GRANT", repository=REPO, grant_id="a"*64, policy_sha256=s.POLICY,
             protected_sha256="b"*64, allowed_paths=[PATH], max_files=2, max_changed_lines=30,
             expires="2026-12-19T00:00:00Z")


def comment(cid, user, value, when="2026-12-18T10:00:00Z"):
    return dict(id=cid, user=user, body=s.MARKER+"\n"+json.dumps(value), issue_url=ANCHOR["url"],
                html_url=f"https://github.com/{REPO}/issues/{s.ISSUE}#issuecomment-{cid}",
                created_at=when, updated_at=when)


def records():
    owner = comment(1, OWNER, GRANT)
    review = comment(2, REVIEWER, dict(decision="REVIEW", repository=REPO, grant_id=GRANT["grant_id"],
                                      owner_comment_sha256=sha(encode(owner))))
    return [owner, review]


def verify(items=None, **kw):
    items = records() if items is None else items
    args = dict(comments=items, direct=lambda i: next(c for c in items if c["id"]==i),
                permission=lambda _: "write", repository=dict(full_name=REPO, owner=OWNER),
                actor=OWNER, anchor=ANCHOR, now=NOW, operation=s.OPERATIONS[0],
                operand_sha256="c"*64, paths=[PATH], changed_lines=2, protected_sha256="b"*64)
    args.update(kw)
    return s.verify(**args)


def test_one_grant_authorizes_distinct_operations_and_operands_without_reissue():
    items = records()
    proofs = [verify(items, operation=op, operand_sha256=key*64)
              for key in ["c", "d", "e"] for op in s.OPERATIONS]
    assert all(p["state"] == "VERIFIED" and p["owner_comment_id"]==1 and
               p["independent_peer_review"] is False for p in proofs)
    assert len({(p["operation"],p["operand_sha256"]) for p in proofs}) == 6
    assert verify(items) == verify(items)  # stable recheck proof

@pytest.mark.parametrize("change,reason", [
    ({"now":NOW+86400}, s.SIGNATURE),
    ({"actor": REVIEWER}, "AUTHENTIC_OWNER_REQUIRED"),
    ({"paths":["tests/test_owner.py"]}, "SCOPE_MISMATCH"),
    ({"changed_lines":31}, "SCOPE_MISMATCH"),
    ({"protected_sha256":"f"*64}, "POLICY_OR_EXECUTOR_CHANGED"),
    ({"permission":lambda _: "read"}, "INDEPENDENT_GRANT_REVIEW_REQUIRED"),
])
def test_grant_fails_closed(change, reason):
    with pytest.raises(ValueError, match=reason): verify(**change)


def test_missing_review_or_grant():
    with pytest.raises(ValueError, match="INDEPENDENT_GRANT_REVIEW_REQUIRED"): verify(records()[:1])
    with pytest.raises(ValueError, match=s.SIGNATURE): verify([])


def test_revocation_before_any_effect():
    items = records()
    items.append(comment(3, OWNER, dict(decision="REVOKE", repository=REPO, grant_id=GRANT["grant_id"])))
    with pytest.raises(ValueError, match=s.SIGNATURE): verify(items)


def test_changed_comment_is_not_a_grant():
    items = records()
    with pytest.raises(ValueError, match="ORIGINAL_COMMENT_CHANGED"):
        verify(items, direct=lambda _: dict(items[0], body="changed"))


def test_grant_review_cannot_be_self_signed():
    items = records()
    items[1]["user"]=OWNER
    with pytest.raises(ValueError, match="INDEPENDENT_GRANT_REVIEW_REQUIRED"): verify(items)


def test_exact_blob_comparison_and_line_count():
    before, after = b"assert 1\n", b"assert 2\n"
    orig={PATH:("100644",git_oid("blob",before))}
    entries={PATH:dict(mode="100644",blob=git_oid("blob",after),sha256=sha(after))}
    assert s.delta(entries=entries, original=orig, paths=[PATH],
                   old_bytes=lambda _:before, new_bytes=lambda _:after)==([PATH],2)
    with pytest.raises(ValueError, match="RAW_BLOB_MISMATCH"):
        s.delta(entries=entries, original=orig, paths=[PATH], old_bytes=lambda _:before,
                new_bytes=lambda _:b"assert 3\n")
    with pytest.raises(ValueError, match="NO_ADD_DELETE"):
        s.delta(entries=entries, original={}, paths=[PATH], old_bytes=lambda _:before,
                new_bytes=lambda _:after)


def test_deny_sensitive_paths_even_if_requested():
    for name in ["tests/test_authority.py","tests/test_owner.py","selenium_pipeline/foo.py",
                 "tests/test_ci_integration.py","tests/test_x/../test_x.py"]:
        assert not s.allowed_path(name)


def test_native_controller_consumes_standing_only_for_missing_exact_decision(tmp_path):
    from unittest.mock import patch
    from selenium_pipeline import development_maw_lifecycle_controller_v1 as native
    from selenium_pipeline import development_maw_authorization_lifecycle_v1 as auth
    from tests.test_development_maw_authorization_lifecycle_v1 import specimen
    root=tmp_path/"integration"; root.mkdir()
    c=specimen()
    ports=native.NativeLifecyclePorts(tmp_path, {}, {}, root, candidate=c, anchor_issue=s.ISSUE, apply=True)
    session=dict(machine="HP",sid="fixture",session_id=3)
    operand=dict(anchor=ANCHOR,nonce="a"*64,owner_session_sha256=sha(encode(session)),changed_paths=[PATH])
    def output(argv, **kw):
        return json.dumps(OWNER if argv[-1]=="user" else dict(full_name=REPO,owner=OWNER)).encode()
    proof=verify()
    with patch.object(ports,"session",return_value=session), patch.object(ports,"adoption"), \
         patch.object(ports,"protected_verifiers",return_value={}), patch.object(ports,"owner_comments",return_value=[]), \
         patch.object(native.native,"output",side_effect=output), patch.object(native.native,"_git",return_value=b""), \
         patch.object(auth,"verify_decision",side_effect=ValueError("MAW_EXACT_CURRENT_OWNER_DECISION_REQUIRED")), \
         patch.object(ports,"standing_decision",return_value=proof) as standing:
        assert ports.source_authority(operand, apply=True)==proof
        assert standing.call_count==1
        assert ports.source_authority(dict(operand,changed_paths=["tests/test_owner.py"]),apply=True)["state"]=="MISSING_PERMISSION"
        assert standing.call_count==1
        ports.authority.apply=False
        assert ports.source_authority(operand,apply=True)["state"]=="MISSING_PERMISSION"
        assert standing.call_count==1
    ports.authority.apply=True
    with patch.object(ports,"session",return_value=session), patch.object(ports,"adoption"), \
         patch.object(ports,"protected_verifiers",return_value={}), patch.object(ports,"owner_comments",return_value=[]), \
         patch.object(native.native,"output",side_effect=output), patch.object(native.native,"_git",return_value=b""), \
         patch.object(auth,"verify_decision",side_effect=ValueError("MAW_OWNER_DECISION_REVOKED")), \
         patch.object(ports,"standing_decision") as standing:
        assert ports.source_authority(operand,apply=True)["reason"]=="MAW_OWNER_DECISION_REVOKED"
        standing.assert_not_called()


def machine_records():
    return [comment(1, OWNER, dict(GRANT,policy_sha256=s.MACHINE_POLICY))]


def machine_evidence(merge=False):
    value=dict(status="VERIFIED_NATIVE_TECHNICAL_REVIEW", checked_paths=[PATH],
               qa_sha256="1"*64,diff_review_sha256="2"*64)
    if merge: value["ci_sha256"]="3"*64
    return value


def test_history_machine_review_needs_no_human_collaborator_for_distinct_tasks():
    items=machine_records()
    for key in ("c","d","e"):
        for op in s.OPERATIONS:
            proof=verify(items,operation=op,operand_sha256=key*64,
                         machine_review=machine_evidence(op=="PROTECTED_MERGE"),
                         permission=lambda _:pytest.fail("No human review lookup"))
            assert proof["route"]=="OWNER_BOUNDED_MACHINE_REVIEW"
            assert proof["independent_peer_review"] is False
            assert proof["owner_comment_id"]==1


def test_machine_review_cannot_merge_without_current_ci_or_independent_qa():
    with pytest.raises(ValueError,match="ORIGINAL_EVIDENCE_REQUIRED"):
        verify(machine_records(),operation="PROTECTED_MERGE",machine_review=machine_evidence())
    with pytest.raises(ValueError,match="ORIGINAL_EVIDENCE_REQUIRED"):
        verify(machine_records(),machine_review=None)
    with pytest.raises(ValueError,match="ORIGINAL_EVIDENCE_REQUIRED"):
        verify(machine_records(),machine_review=dict(machine_evidence(),qa_sha256="fake"))
    # A machine proof cannot silently broaden the old grant policy.
    with pytest.raises(ValueError,match="INDEPENDENT_GRANT_REVIEW_REQUIRED"):
        verify(records()[:1],machine_review=machine_evidence())


def test_machine_grant_is_revocable_and_owner_only():
    items=machine_records()
    items.append(comment(3,OWNER,dict(decision="REVOKE",repository=REPO,grant_id=GRANT["grant_id"])))
    with pytest.raises(ValueError,match=s.SIGNATURE):
        verify(items,machine_review=machine_evidence())
    with pytest.raises(ValueError,match="AUTHENTIC_OWNER_REQUIRED"):
        verify(machine_records(),actor=REVIEWER,machine_review=machine_evidence())


def test_machine_review_only_accepts_additional_tests_preserving_original_assertions():
    old=b"def test_original():\n    assert 1 == 1\n"
    new=old+b"\ndef test_added():\n    assert 2 == 2\n"
    assert s.append_only_test_review([PATH],lambda _:old,lambda _:new)[0]["new_sha256"]==sha(new)
    for bad in (old.replace(b"assert 1 == 1",b"pass")+new[len(old):],
                old+b"\ndef test_original():\n    assert True\n",
                old+b"\ndef test_added():\n    import os\n    assert True\n",
                old+b"\ndef test_added():\n    pytest.skip('skip')\n    assert True\n"):
        with pytest.raises(ValueError,match="MAW_MACHINE_REVIEW"):
            s.append_only_test_review([PATH],lambda _:old,lambda _:bad)


def test_machine_policy_pin_matches_actual_source():
    from pathlib import Path
    path=Path(__file__).resolve().parents[1]/"development_specs/maw_owner_delegated_machine_review_v1.json"
    assert sha(path.read_bytes())==s.MACHINE_POLICY


def test_native_machine_review_builds_original_source_and_ci_evidence(tmp_path):
    from unittest.mock import patch
    from pathlib import Path
    from selenium_pipeline import development_maw_lifecycle_controller_v1 as native
    from selenium_pipeline import development_maw_authorization_lifecycle_v1 as auth
    root=Path(__file__).resolve().parents[1]
    actual=object.__new__(native.NativeLifecyclePorts)
    actual.repo=tmp_path
    actual.request=dict(tests=[PATH])
    before=b"def test_prior():\n    assert 1 == 1\n"
    after=before+b"\ndef test_extra():\n    assert 2 == 2\n"
    actual.c={"base":"a"*40,"qa_result_sha256":"1"*64,
              "entries":{PATH:dict(mode="100644",blob=git_oid("blob",after),sha256=sha(after))}}
    actual.plan={"head":"b"*40}
    paths=set(auth.EXECUTORS)|set(auth.TRUSTED)|{
        "selenium_pipeline/development_maw_standing_maintenance_v1.py",
        "development_specs/maw_owner_technical_integration_v1.json",
        "development_specs/maw_owner_delegated_machine_review_v1.json"}
    for n in sorted(paths):
        p=tmp_path/n; p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes((root/n).read_bytes())
    p=tmp_path/PATH; p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(after)
    pins={n:sha((tmp_path/n).read_bytes()) for n in sorted(paths)}
    grant=comment(1,OWNER,dict(GRANT,policy_sha256=s.MACHINE_POLICY,protected_sha256=sha(encode(pins))))
    def git(repo, command, name):
        n=name.split(":",1)[1]
        return before if n==PATH else (tmp_path/n).read_bytes()
    def github(path):
        if path==native.native.PREFIX+"issues/"+str(s.ISSUE): return ANCHOR
        if path==native.native.PREFIX+"issues/comments/1": return grant
        pytest.fail("No human reviewer read permitted for machine grant")
    operand=dict(changed_paths=[PATH])
    ci=dict(state="VERIFIED",proof=dict(head_sha=actual.plan["head"],base_sha=actual.c["base"]))
    with patch.object(native.native,"base_entries",return_value={PATH:("100644",git_oid("blob",before))}), \
         patch.object(native.native,"_git",side_effect=git),patch.object(native.native,"github",side_effect=github), \
         patch.object(native.time,"time",return_value=NOW), \
         patch.object(actual,"owner_comments",return_value=[grant]), \
         patch.object(actual,"verify_candidate",return_value=dict(state="VERIFIED",qa_sha256="1"*64)), \
         patch.object(actual,"reconcile_prior",return_value=dict(state="VERIFIED")), \
         patch.object(actual,"exact_ci",return_value=ci) as ci_read:
        source=actual.standing_decision(operand,s.OPERATIONS[0],dict(full_name=REPO,owner=OWNER),OWNER)
        assert source["route"]=="OWNER_BOUNDED_MACHINE_REVIEW" and ci_read.call_count==0
        merged=actual.standing_decision(operand,s.OPERATIONS[1],dict(full_name=REPO,owner=OWNER),OWNER)
        assert merged["machine_review"]["ci_sha256"]==sha(encode(ci)) and ci_read.call_count==1
        ci_read.return_value=dict(state="PENDING_CI")
        with pytest.raises(ValueError,match="ORIGINAL_EVIDENCE_REQUIRED"):
            actual.standing_decision(operand,s.OPERATIONS[1],dict(full_name=REPO,owner=OWNER),OWNER)
