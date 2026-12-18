"""No service mutation; verify the protected automatic source decision."""
from copy import deepcopy
from pathlib import Path
import pytest
from selenium_pipeline import development_maw_automatic_source_publication_v1 as a

def fixture():
    policy=(Path(__file__).resolve().parents[1]/a.POLICY_PATH).read_bytes()
    candidate=dict(pr=None,branch="fix/independent-repair",base="a"*40,
        source_sha256="b"*64,patch_sha256="c"*64,qa_result_sha256="d"*64)
    plan=dict(branch=candidate["branch"],head="e"*40,tree="f"*40,candidate_sha256="1"*64)
    operand=dict(repository=a.REPO,existing_pr=None,merge_authorized=False,runtime_authorized=False,
        protection_sha256="2"*64,owner_session_sha256="3"*64,**plan,
        **{k:v for k,v in candidate.items() if k not in ("pr","branch")})
    owner=dict(id=42529757,login="tlyoon",type="User")
    return dict(operand=operand,candidate=candidate,plan=plan,protected_policy=policy,
        local_policy=policy,consumers={n:(b"base",b"base") for n in a.EFFECT_CONSUMERS},
        qa=dict(state="VERIFIED",qa_sha256=candidate["qa_result_sha256"]),
        custody=dict(state="VERIFIED"),repository=dict(full_name=a.REPO,owner=owner),
        actor=owner.copy(),owner_id=owner["id"],
        protection=dict(state="VERIFIED",original_sha256="2"*64),session_sha256="3"*64)

def test_no_per_candidate_owner_comment_or_grant_required():
    p=a.verify(**fixture())
    assert p["state"]=="VERIFIED" and p["effect_authorized"]
    assert not p["human_authorization_required"] and not p["merge_authorized"] and not p["runtime_authorized"]
    assert p["operation"]=="SOURCE_ACCEPT_AND_PUBLISH"
    assert p==a.verify(**fixture())

@pytest.mark.parametrize("field,value",[
    ("local_policy",b"changed"),("protected_policy",b"unadopted"),
    ("qa",dict(state="HELD",qa_sha256="d"*64)),
    ("custody",dict(state="HELD")),
    ("protection",dict(state="VERIFIED",original_sha256="9"*64)),
    ("session_sha256","9"*64),
    ("actor",dict(id=3,login="other",type="User")),
    ("consumers",{}),
])
def test_fail_closed(field,value):
    f=fixture(); f[field]=value
    with pytest.raises(ValueError): a.verify(**f)

@pytest.mark.parametrize("field,value",[
    ("merge_authorized",True),("runtime_authorized",True),("head","9"*40),
    ("qa_result_sha256","9"*64),("source_sha256","9"*64),("existing_pr",12),
])
def test_changed_operand_rejected(field,value):
    f=fixture(); f["operand"][field]=value
    with pytest.raises(ValueError): a.verify(**f)

def test_self_modified_consumer_and_protected_branch_rejected():
    f=fixture(); f["consumers"][a.EFFECT_CONSUMERS[0]]=(b"base",b"candidate")
    with pytest.raises(ValueError): a.verify(**f)
    f=fixture()
    for obj in ("candidate","operand","plan"): f[obj]["branch"]="main"
    with pytest.raises(ValueError): a.verify(**f)

def test_controller_uses_protected_automatic_route_no_exact_decision(monkeypatch):
    from types import SimpleNamespace
    import json
    from selenium_pipeline import development_maw_lifecycle_controller_v1 as c
    f=fixture()
    def git(repo, operation, *args):
        if operation=="ls-tree": return b"100644 blob policy"
        if args[0].endswith(a.POLICY_PATH): return f["protected_policy"]
        return b"base"
    def out(argv):
        return json.dumps(f["actor"] if argv[-1]=="user" else f["repository"]).encode()
    monkeypatch.setattr(c.native,"_git",git)
    monkeypatch.setattr(c.native,"output",out)
    monkeypatch.setattr(c,"regular",lambda p: SimpleNamespace(read_bytes=lambda: f["local_policy"] if p.as_posix().endswith(a.POLICY_PATH) else b"base"))
    session=dict(context="ordinary-controller")
    from selenium_pipeline.development_hp_qa_process_v1 import sha,encode
    f["operand"]["owner_session_sha256"]=sha(encode(session))
    def forbidden(*args,**kw): raise AssertionError("unexpected manual decision")
    port=SimpleNamespace(repo=Path("."), c=f["candidate"], plan=f["plan"],
        authority=SimpleNamespace(apply=True), operand=lambda *_: f["operand"],
        verify_candidate=lambda *_: f["qa"], reconcile_prior=lambda *_: f["custody"],
        protection=lambda *_: f["protection"], session=lambda:session, decision=forbidden)
    proof=c.NativeLifecyclePorts.source_authority(port,f["operand"],apply=True)
    assert proof["reason"]=="AUTOMATIC_TESTED_SOURCE_PUBLICATION"
    port.authority.apply=False
    assert c.NativeLifecyclePorts.source_authority(port,f["operand"],apply=True)["reason"]=="MAW_AUTOMATIC_SOURCE_INSPECTION_ONLY"
    port.authority.apply=True
    f["qa"]["state"]="HELD"
    assert c.NativeLifecyclePorts.source_authority(port,f["operand"],apply=True)["state"]=="MISSING_PERMISSION"

def test_undeployed_policy_uses_existing_bootstrap_route(monkeypatch):
    from types import SimpleNamespace
    from selenium_pipeline import development_maw_lifecycle_controller_v1 as c
    monkeypatch.setattr(c.native,"_git",lambda *_: b"")
    port=SimpleNamespace(repo=Path("."),c={"base":"a"*40},
        decision=lambda operand,operation,apply: (operand,operation,apply))
    assert c.NativeLifecyclePorts.source_authority(port,{"x":1},apply=True)==({"x":1},"SOURCE_ACCEPT_AND_PUBLISH",True)
