"""Atomic GitHub task reference claim. Only the authenticated owner dispatcher calls it."""
from __future__ import annotations
import json, subprocess
from .development_five_gates_v1 import (
    REPO, require, global_claim_ref, verify_global_claim, _sha
)

def _gh(args):
    p=subprocess.run(["gh","api",*args],capture_output=True,timeout=65)
    require(p.returncode==0,
        "UNCERTAIN_GITHUB_GLOBAL_CLAIM_RECONCILE_REMOTE_REF_NO_REPLAY")
    return json.loads(p.stdout.decode("utf8"))

def reserve_task(*,task_id,owner_pc,verified_main_sha,
                 creator=None,reader=None,main_reader=None):
    """No unverified second owner may claim an already existing task ref.

    An uncertain GitHub POST must be rechecked separately; DO NOT repeat it.
    After a successful 201, read back ref and current main before model sends.
    """
    require(_sha(verified_main_sha),"MODEL_TASK_BASE_NOT_VERIFIED")
    ref=global_claim_ref(task_id)
    require(type(owner_pc) is str and owner_pc.strip(),"OWNER_PC_NOT_ATTESTED")
    creator=creator or (lambda path,branch,sha:
        _gh(["-X","POST",path,"-f","ref="+branch,"-f","sha="+sha]))
    reader=reader or (lambda path:_gh([path]))
    main_reader=main_reader or (lambda :_gh(
        ["repos/"+REPO+"/git/ref/heads/main"])["object"]["sha"])
    result=creator("repos/"+REPO+"/git/refs",ref,verified_main_sha)
    require(type(result) is dict and result.get("ref")==ref and
            result.get("object",{}).get("sha")==verified_main_sha,
            "GITHUB_GLOBAL_TASK_CLAIM_RESPONSE_CHANGED")
    persisted=reader("repos/"+REPO+"/git/ref/heads/microgen-task-claims/"+task_id)
    require(type(persisted) is dict and persisted.get("ref")==ref and
            persisted.get("object",{}).get("sha")==verified_main_sha,
            "ATOMIC_GLOBAL_TASK_CLAIM_NOT_STORED")
    require(main_reader()==verified_main_sha,"MAIN_CHANGED_AFTER_GLOBAL_CLAIM_HOLD")
    return verify_global_claim(task_id,owner_pc,ref,
                               persisted["object"]["sha"],verified_main_sha)
