"""Synchronize ALL native Yoga6 SHA pins after an append-only recovery edit.

The SHA dependency graph is intentionally acyclic:
three trusted proof modules -> integrator;
reviewed integration test -> runner and V8 guard;
registry -> integrator -> runner -> V8 guard -> V10 guard and V12 controller.
Existing source and historical recovery rules must remain source-reviewed.
Never resets an owner ledger, bypasses CI or performs a GitHub operation.
"""
from __future__ import annotations
import argparse, hashlib, json, re, subprocess
from pathlib import Path

REGISTRY="selenium_pipeline/recovery_registry_v1.json"
TEST="tests/test_yoga6_v7_verified_git_integration.py"
INTEGRATOR="scripts/verified_git_integration_v1.py"
RUNNER="scripts/Invoke-Yoga6LongHorizonCodexAutoV8.ps1"
GUARD="scripts/Run-Yoga6LongHorizonV8-Guard.ps1"
V10="scripts/Run-Yoga6LongHorizonV10-Guard.ps1"
V12="scripts/Run-Yoga6V12AutonomousController.ps1"
HELPER="scripts/Yoga6ProtectedMergeAutoV1.py"
PROOF_SOURCES=(
    "selenium_pipeline/recovery_registry.py",
    "selenium_pipeline/development_ci_gated_merge_v1.py",
    "selenium_pipeline/development_pending_merge_restart_bridge_v1.py",
)
HEX=re.compile(r"[0-9A-Fa-f]{64}\Z")
PIN_PATTERN=re.compile(r'(?m)^CI_REGISTRY_SHA = "([a-f0-9]{64})"$')
EDGES=(
    *((name,(INTEGRATOR,)) for name in PROOF_SOURCES),
    (TEST,(RUNNER,GUARD)),
    (INTEGRATOR,(RUNNER,GUARD,V12)),
    (RUNNER,(GUARD,)),
    (GUARD,(V10,V12)),
    (HELPER,(V12,)),
)
# Match the actual native PowerShell operand, never an unrelated hash in
# a comment, immutable receipt or provider safety proof.
LOCATORS={
    (PROOF_SOURCES[0],INTEGRATOR):r'(?m)^    "recovery_registry": "([a-f0-9]{64})",$',
    (PROOF_SOURCES[1],INTEGRATOR):r'(?m)^    "development_ci_gated_merge_v1": "([a-f0-9]{64})",$',
    (PROOF_SOURCES[2],INTEGRATOR):r'(?m)^    "development_pending_merge_restart_bridge_v1": "([a-f0-9]{64})",$',
    (TEST,RUNNER):r"(?m)^\$integrationTestHash='([A-F0-9]{64})'$",
    (TEST,GUARD):r"\(Get-FileHash -LiteralPath \$integrationTest -Algorithm SHA256\)\.Hash -cne '([A-F0-9]{64})'",
    (INTEGRATOR,RUNNER):r"(?m)^\$integratorHash='([A-F0-9]{64})'$",
    (INTEGRATOR,GUARD):r"\(Get-FileHash -LiteralPath \$integrator -Algorithm SHA256\)\.Hash -cne '([A-F0-9]{64})'",
    (INTEGRATOR,V12):r"@\(\$integrator,'([A-F0-9]{64})'\)",
    (RUNNER,GUARD):r"\(Get-FileHash -LiteralPath \$runner -Algorithm SHA256\)\.Hash -cne '([A-F0-9]{64})'",
    (GUARD,V10):r"(?m)^\$expected = '([A-F0-9]{64})'$",
    (GUARD,V12):r"@\(\$guard,'([A-F0-9]{64})'\)",
    (HELPER,V12):r"@\(\$helper,'([A-F0-9]{64})'\)",
}

class IntegrityHold(ValueError):pass
def need(condition,reason):
    if not condition:raise IntegrityHold(reason)
def sha(body):return hashlib.sha256(body).hexdigest().upper()
def canonical_reg(blob):return blob.replace(b"\r\n",b"\n")
def read(repo,path):
    p=repo/path
    need(p.is_file() and not p.is_symlink(),"PIN_GRAPH_SOURCE_NOT_REGULAR_"+path)
    return p.read_bytes()
def old(repo,path):
    result=subprocess.run(["git","-C",str(repo),"show","HEAD:"+path],
        capture_output=True,timeout=40)
    need(result.returncode==0,"PREVIOUS_REVIEWED_SOURCE_UNAVAILABLE_"+path)
    return result.stdout
def previous_registry_allowed(repo):
    before=json.loads(old(repo,REGISTRY).decode("utf8"))
    after=json.loads(read(repo,REGISTRY).decode("utf8"))
    # A matching hash is not evidence that the runtime registry is admissible.
    import importlib.util
    spec=importlib.util.spec_from_file_location("reviewed_registry_validator",repo/PROOF_SOURCES[0])
    validator=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(validator)
    need(validator.load_registry(repo/REGISTRY)==after,"RUNTIME_REGISTRY_SCHEMA_VALIDATION_FAILED")
    need(type(before) is dict and type(after) is dict and
         type(before.get("entries")) is list and
         type(after.get("entries")) is list,
         "RECOVERY_REGISTRY_STRUCTURE_INVALID")
    prior=before["entries"];new=after["entries"]
    need(len(new)>len(prior) and new[:len(prior)]==prior,
         "RECOVERY_RULE_CHANGE_NOT_APPEND_ONLY")
    ids=set()
    for entry in new:
        need(type(entry) is dict and type(entry.get("id")) is str
             and entry["id"] not in ids,"RECOVERY_RULE_IDENTITY_COLLISION")
        ids.add(entry["id"])
    for entry in new[len(prior):]:
        need(entry.get("enabled") is True and
             all(isinstance(entry.get(key),str) and entry[key]
                 for key in ("signature","mechanism","handler",
                             "preconditions","verification_test")),
             "UNREVIEWED_NEW_RECOVERY_RULE")
        test=entry["verification_test"].split("::")[0]
        need(test.startswith("tests/") and test.endswith(".py")
             and (repo/test).is_file(),
             "NEW_REPAIR_WITHOUT_INDEPENDENT_TEST")
    return len(new)-len(prior)
def _pin(repo,parent,consumer):
    key=(parent,consumer)
    need(key in LOCATORS,"UNKNOWN_NATIVE_HASH_DEPENDENCY")
    content=read(repo,consumer).decode("utf8")
    matches=list(re.finditer(LOCATORS[key],content))
    need(len(matches)==1,"PIN_OPERAND_MISSING_OR_DUPLICATED_"+consumer)
    return content,matches[0]

def _replace_pin(repo,parent,consumer,new_hash):
    need(HEX.fullmatch(new_hash),"INVALID_PIN_DEPENDENCY_SHA")
    text,match=_pin(repo,parent,consumer)
    prior=match.group(1)
    if prior==new_hash:
        return
    start,end=match.span(1)
    updated=(text[:start]+new_hash+text[end:]).encode("utf8")
    path=repo/consumer
    path.write_bytes(updated)
    _,verified=_pin(repo,parent,consumer)
    need(verified.group(1)==new_hash,
         "PIN_OPERAND_WRITE_NOT_VERIFIED_"+consumer)

def append_reviewed_rule(repo, entry):
    """Append one reviewed recovery rule without reformatting historical bytes.

    Never dump the whole JSON registry: several prior protected tests pin its
    exact original bytes, not just the semantic list of entries.
    """
    repo=Path(repo).resolve(strict=True)
    verify_historical_registry_prefix(repo)
    require=need
    require(type(entry) is dict and entry.get("enabled") is True
            and all(type(entry.get(k)) is str and entry[k]
                    for k in ("id","signature","mechanism","handler",
                              "preconditions","verification_test")),
            "NEW_REGISTRY_ENTRY_UNREVIEWED")
    path=repo/REGISTRY
    old=read(repo,REGISTRY)
    parsed=json.loads(old.decode("utf8"))
    require(type(parsed.get("entries")) is list and len(parsed["entries"]) < 2048
            and all(row.get("id")!=entry["id"] and
                    (row.get("match_type"),row.get("signature"))
                    != (entry.get("match_type"),entry["signature"])
                    for row in parsed["entries"]),
            "NEW_REGISTRY_IDENTITY_COLLISION")
    # Preserve the *existing* checked-out newline convention byte for byte.
    # Windows GitHub Actions may supply CRLF even when the Git blob uses LF.
    newline=(b"\r\n" if old.endswith(b"\r\n  ]\r\n}\r\n") else b"\n")
    end=newline+b"  ]"+newline+b"}"+newline
    require(old.endswith(end), "REGISTRY_APPEND_BOUNDARY_INVALID")
    new_entry=json.dumps(entry,indent=2,ensure_ascii=True).encode("utf8")
    new_entry=new_entry.replace(b"\n",newline+b"    ")
    proposed=old[:-len(end)]+b","+newline+b"    "+new_entry+end
    require(len(proposed) <= 2097152, "RECOVERY_REGISTRY_BYTE_CAPACITY_REACHED")
    require(json.loads(proposed)["entries"]==parsed["entries"]+[entry],
            "REGISTRY_APPEND_ENTRY_ALTERED")
    stage=path.with_name(path.name+".append-reviewed.pending")
    need(not stage.exists(),"REGISTRY_APPEND_PENDING_FILE_EXISTS")
    with stage.open("xb") as stream:
        stream.write(proposed);stream.flush()
        import os
        os.fsync(stream.fileno())
    import os
    os.replace(stage,path)
    need(read(repo,REGISTRY)==proposed,"REGISTRY_APPEND_READBACK_CHANGED")
    verify_historical_registry_prefix(repo)
    return {"status":"HISTORICAL_REGISTRY_BYTES_PRESERVED","new_entries":1}


def verify_historical_registry_prefix(repo):
    """Refuse registry reserialization before generating new native SHA pins."""
    verify_historical_registry_bytes(read(repo, REGISTRY))


def verify_historical_registry_bytes(registry):
    raw = canonical_reg(registry)
    marker = b',\n    {\n      "id": "YOGA6_V11_EXACT_HEAD_WINDOWS_CI_FAILURE_20261203"'
    need(marker in raw
         and hashlib.sha256(raw.split(marker, 1)[0]).hexdigest()
         == "33fa8411496cf1b646dfa368ba968be3ee0e74b7ee1d35dcd726682fd83158ae",
         "HISTORICAL_REGISTRY_PREFIX_BYTES_CHANGED")


def check(repo):
    repo=Path(repo).resolve(strict=True)
    return check_blobs(lambda path: read(repo,path))


def check_blobs(blob):
    """Check the same graph for a checkout or an immutable release tree."""
    raw=blob(REGISTRY)
    verify_historical_registry_bytes(raw)
    registry=sha(canonical_reg(raw)).lower()
    content=blob(INTEGRATOR).decode("utf8")
    matches=PIN_PATTERN.findall(content)
    need(len(matches)==1 and matches[0]==registry,
         "RECOVERY_REGISTRY_INTEGRATOR_SHA_MISMATCH")
    for parent,consumers in EDGES:
        pinned=(sha(canonical_reg(blob(parent))).lower() if parent in PROOF_SOURCES
                else sha(blob(parent)))
        for consumer in consumers:
            matches=re.findall(LOCATORS[parent,consumer],blob(consumer).decode("utf8"))
            need(len(matches)==1 and matches[0]==pinned,
                 "PIN_GRAPH_DEPENDENCY_OUTDATED_"+parent+"_TO_"+consumer)
    return {"status":"ALL_NATIVE_SHA_DEPENDENCIES_VERIFIED",
            "registry_sha256":registry,
            "dependency_edges":sum(len(x[1]) for x in EDGES)}
def sync(repo,*,allow_existing=False):
    repo=Path(repo).resolve(strict=True)
    verify_historical_registry_prefix(repo)
    current=json.loads(read(repo,REGISTRY).decode("utf8"))
    prior=json.loads(old(repo,REGISTRY).decode("utf8"))
    if current==prior:
        need(allow_existing,"NO_NEW_REGISTRY_RULE_TO_SYNC")
        added=0
    else:
        added=previous_registry_allowed(repo)
    registry=sha(canonical_reg(read(repo,REGISTRY))).lower()
    file=repo/INTEGRATOR
    text=read(repo,INTEGRATOR).decode("utf8")
    matches=PIN_PATTERN.findall(text)
    need(len(matches)==1,"MULTIPLE_OR_MISSING_CI_REGISTRY_PINS")
    text=PIN_PATTERN.sub('CI_REGISTRY_SHA = "'+registry+'"',text)
    file.write_bytes(text.encode("utf8"))
    # Module source hashes were previously outside the sanctioned graph:
    # the legacy V7 integration import then held even after all nine visible
    # native pins passed. Every proof-module mutation must repin its owner.
    for module in PROOF_SOURCES:
        _replace_pin(repo,module,INTEGRATOR,
                     sha(canonical_reg(read(repo,module))).lower())
    now_integrator=sha(read(repo,INTEGRATOR))
    for consumer in (RUNNER,GUARD,V12):
        _replace_pin(repo,INTEGRATOR,consumer,now_integrator)
    now_test=sha(read(repo,TEST))
    for consumer in (RUNNER,GUARD):
        _replace_pin(repo,TEST,consumer,now_test)
    now_runner=sha(read(repo,RUNNER))
    _replace_pin(repo,RUNNER,GUARD,now_runner)
    now_guard=sha(read(repo,GUARD))
    for consumer in (V10,V12):
        _replace_pin(repo,GUARD,consumer,now_guard)
    _replace_pin(repo,HELPER,V12,sha(read(repo,HELPER)))
    result=check(repo)
    result["new_reviewed_registry_rules"]=added
    return result
def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo",type=Path,default=Path.cwd())
    selector=p.add_mutually_exclusive_group(required=True)
    selector.add_argument("--check",action="store_true")
    selector.add_argument("--sync-reviewed-append",action="store_true")
    selector.add_argument("--repair-existing-pins",action="store_true")
    args=p.parse_args(argv)
    result=(check(args.repo) if args.check else
            sync(args.repo,allow_existing=args.repair_existing_pins))
    print(json.dumps(result,sort_keys=True))
    return 0
if __name__=="__main__":
    raise SystemExit(main())
