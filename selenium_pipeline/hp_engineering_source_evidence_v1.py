"""Stage read-only *copies* of immutable textbook evidence in the agent worktree.

Windows Codex workspace-write sandboxes can reject Google Drive G: mounts.
This module is called by the privileged HP *supervisor*, not by the coding
agent. It copies exact source-PDF bytes and selected failure-stage exhibits
to the agent's isolated worktree, SHA-pins each copied byte, and removes
the temporary evidence before allowing a PR/test candidate to be accepted.
Never grant the coding agent write access to the user's real source tree.
"""
from __future__ import annotations

from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import shutil

DIRECTORY=".hp_source_evidence_v1"
LEDGER="provenance.json"
MAX_FILE_BYTES=32*1024*1024
MAX_TOTAL_BYTES=64*1024*1024

def sha(path:Path)->str:
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda:f.read(1_048_576),b""):
            h.update(block)
    return h.hexdigest()

def inside_worktree(worktree:Path,evidence:Path):
    worktree=Path(worktree).resolve(strict=True)
    evidence=Path(evidence)
    if evidence.name!=DIRECTORY or evidence.parent.resolve(strict=True)!=worktree:
        raise ValueError("Recovery evidence location must be one exact isolated worktree child")
    if evidence.is_symlink():
        raise ValueError("Recovery evidence cannot be a symlink")

def copy_verified(original:Path,folder:Path,name:str,records:list[dict],
                  *,mandatory:bool=False,total:list[int]|None=None)->bool:
    original=Path(original)
    if original.is_symlink():
        raise ValueError("Refusing source/figure symlink")
    if not original.is_file():
        if mandatory:raise FileNotFoundError("Missing immutable source exhibit "+str(original))
        return False
    n=original.stat().st_size
    total=total if total is not None else [0]
    if n<1 or n>MAX_FILE_BYTES or total[0]+n>MAX_TOTAL_BYTES:
        if mandatory:raise ValueError("Source PDF cannot be copied within evidence limits")
        return False
    if Path(name).name!=name or name in (".",".."):
        raise ValueError("Unsafe evidence exhibit name")
    folder.mkdir(parents=True,exist_ok=True)
    out=folder/name
    if out.exists() or out.is_symlink():
        raise FileExistsError("Uncertain existing source snapshot")
    expected=sha(original)
    shutil.copyfile(original,out)
    if sha(out)!=expected:
        out.unlink(missing_ok=True)
        raise ValueError("Original-source evidence SHA mismatch during staging")
    total[0]+=n
    records.append({"name":name if folder.name==DIRECTORY else (folder.name+"/"+name),
      "sha256":expected,"size_bytes":n,
      "role":"original_textbook_source" if mandatory else "unverified_debug_exhibit"})
    return True

def stage_source_evidence(worktree:Path,task:dict,manifest:Path,
                          campaign:Path)->Path:
    worktree=Path(worktree)
    evidence=worktree/DIRECTORY
    inside_worktree(worktree,evidence)
    if evidence.exists():
        raise FileExistsError("Earlier source evidence snapshot must be independently reconciled")
    manifest_data=json.loads(Path(manifest).read_text(encoding="utf-8-sig"))
    key=task["key"]
    jobs=manifest_data.get("jobs",{})
    if key not in jobs or not isinstance(jobs[key],dict):
        raise ValueError("Unknown Serway source section")
    original=Path(task["source_path"])
    expected=jobs[key].get("source_sha256")
    if not isinstance(expected,str) or len(expected)!=64 or sha(original)!=expected:
        raise ValueError("Source PDF hash not equal to authoritative 46-job manifest")
    copied=[]
    try:
        evidence.mkdir(parents=True,exist_ok=False)
        total=[0]
        copy_verified(original,evidence,"source.pdf",copied,mandatory=True,total=total)
        # Original failed source reader material is evidence, not proof of
        # content being valid. Copy only a small allowlist, never credentials,
        # APIs, original user output or provider claim/session payloads.
        work=original.parent/".microgen_work"
        for name in ("slides.tex","slides.pdf","source_figure_chain_v1.json"):
            copy_verified(work/name,evidence/"work_diagnostic",name,copied,total=total)
        latest=[]
        stages=campaign/"source_bound_auto_recovery_v1"
        pattern="stage_"+key.replace(".","_")+"_"+expected[:12]+"_*"
        if stages.is_dir():
            latest=sorted((p for p in stages.glob(pattern)
                           if p.is_dir() and not p.is_symlink()),
                          key=lambda p:p.stat().st_mtime_ns,reverse=True)
        if latest:
            stage=latest[0]
            # Only copy if the saved stage's source.pdf is byte-identical;
            # stage PDF/TEX are untrusted visualization exhibits.
            if (stage/"source.pdf").is_file() and sha(stage/"source.pdf")==expected:
                for name in ("slides.tex","slides.pdf",
                             "source_excerpt_deck_verification_v1.json"):
                    copy_verified(stage/name,evidence/"staged_candidate_diagnostic",
                                  name,copied,total=total)
        rec=campaign/"source_bound_auto_recovery_v1"/(
            "attempt_"+key.replace(".","_")+".json")
        if rec.is_file():
            raw=json.loads(rec.read_text("utf8"))
            restricted={k:raw.get(k) for k in (
                "subchapter","status","reason","error","source_sha256","code_sha",
                "blocked_at_utc","finished_utc") if k in raw}
            dest=evidence/"previous_safe_error_excerpt.json"
            dest.write_text(json.dumps(restricted,indent=2),encoding="utf8")
            copied.append({"name":dest.name,"sha256":sha(dest),
                           "size_bytes":dest.stat().st_size,
                           "role":"immutable_failure_excerpt"})
        record={
           "schema":1,
           "section":key,
           "original_source_path_reference":str(original),
           "original_source_sha256":expected,
           "generated_at_utc":datetime.now(timezone.utc).isoformat(),
           "disclaimer":"Private local debug copy, NOT a verified lecture or source-figure repair",
           "notes":"Source.pdf is original. All other candidate slides and captions are UNVERIFIED evidence for debugging only.",
           "files":copied,
        }
        (evidence/LEDGER).write_text(json.dumps(record,indent=2),encoding="utf8")
        return evidence
    except Exception:
        # This is a freshly created child of the isolated worktree only.
        if evidence.is_dir() and not evidence.is_symlink():
            shutil.rmtree(evidence)
        raise

def verify_and_clear_source_evidence(worktree:Path,task:dict)->dict:
    worktree=Path(worktree)
    evidence=worktree/DIRECTORY
    inside_worktree(worktree,evidence)
    if not evidence.is_dir():
        raise ValueError("Missing source-evidence snapshot prior to validating model output")
    ledger=evidence/LEDGER
    if ledger.is_symlink() or not ledger.is_file():
        raise ValueError("Missing immutable source-evidence provenance ledger")
    data=json.loads(ledger.read_text(encoding="utf8"))
    if data.get("section")!=task.get("key") or data.get("schema")!=1:
        raise ValueError("Source evidence task/ledger identity mismatch")
    entries=data.get("files")
    if not isinstance(entries,list) or not entries:
        raise ValueError("Empty original source evidence manifest")
    expected={row["name"] for row in entries}
    actual={str(p.relative_to(evidence)).replace("\\","/")
            for p in evidence.rglob("*") if p.is_file() or p.is_symlink()}
    if actual!={LEDGER,*expected}:
        raise ValueError("Agent changed the list of immutable source evidence exhibits")
    for row in entries:
        name=row["name"]
        destination=evidence/name
        if destination.is_symlink() or not destination.is_file():
            raise ValueError("Source evidence exhibit became a symlink or is absent")
        if destination.stat().st_size!=row["size_bytes"] or sha(destination)!=row["sha256"]:
            raise ValueError("Agent modified immutable source evidence: "+name)
    if not (evidence/"source.pdf").is_file():
        raise ValueError("Source PDF exhibit not present")
    if sha(evidence/"source.pdf")!=data["original_source_sha256"]:
        raise ValueError("Original source-PDF copy changed")
    result={"section":task["key"],"original_source_sha256":data["original_source_sha256"],
            "evidence_files_sha_verified":len(entries),
            "status":"EXACT_PRIVATE_SOURCE_EVIDENCE_VERIFIED_AND_CLEANED"}
    # Removal occurs only after proving no agent modification to any exhibit;
    # the original Google Drive source is never touched.
    shutil.rmtree(evidence)
    return result
