"""Read-only cross-session ChatGPT/Codex bootstrap and exact-head PR reconciliation."""
from __future__ import annotations
import argparse, hashlib, json, re, subprocess, time
from pathlib import Path
from datetime import datetime, timezone
from .recovery_registry import lookup_mechanism
from .development_five_gates_v1 import (
    REPO, compare_contract, handoff_write, live_main, pr_disposition,
    reconcile, require, git, ContinuityHold
)

class PRInventoryChanged(ContinuityHold):
    """Safe, no-write retry: GitHub changed a PR during one enumeration."""


class GitHubDiscoveryUnavailable(ContinuityHold):
    """GitHub discovery cannot authorize the remaining cycle."""


def gh_api(path):
    require(path.startswith("repos/"+REPO+"/") and ".." not in path,
            "DISALLOWED_GITHUB_RESOURCE")
    for attempt in range(3):
        try:
            p=subprocess.run(["gh","api","--method","GET",path],capture_output=True,timeout=30)
        except subprocess.TimeoutExpired:
            p=None
        if p is not None and p.returncode==0:
            return json.loads(p.stdout.decode("utf8"))
        if p is not None and re.search(rb"HTTP (401|403|404)", p.stderr):
            break
        if attempt < 2:
            time.sleep(attempt+1)
    raise GitHubDiscoveryUnavailable("GITHUB_DISCOVERY_UNAVAILABLE")

def fresh_open_prs():
    """Resolve live mergeable_state for each non-draft main PR."""
    rows=[]
    for page in range(1,11):
        batch=gh_api("repos/"+REPO+
            "/pulls?state=open&per_page=100&page="+str(page))
        require(type(batch) is list and len(batch)<=100,
                "PR_PAGE_INVALID")
        rows.extend(batch)
        require(len(rows)<=1000,"PR_INVENTORY_UNBOUNDED")
        if len(batch)<100:
            break
    else:
        raise ContinuityHold("PR_PAGINATION_EXCEEDS_SAFE_BOUND")
    updated=[]
    for row in rows:
        if row.get("draft") is not True and row.get("base",{}).get("ref")=="main":
            full=gh_api("repos/"+REPO+"/pulls/"+str(row["number"]))
            if full.get("head",{}).get("sha") != row.get("head",{}).get("sha"):
                raise PRInventoryChanged("PR_HEAD_CHANGED_DURING_ENUMERATION")
            updated.append(full)
        else:updated.append(row)
    return updated

def exact_pr_ci(pr):
    """Live exact-head Windows CI, never reuse a previous PR head's green run."""
    if pr.get("draft") or pr.get("base",{}).get("ref")!="main":
        return None
    head=pr["head"]["sha"];base=pr["base"]["sha"]
    items=gh_api("repos/"+REPO+
        "/actions/runs?event=pull_request&head_sha="+head+"&per_page=30")
    runs=items.get("workflow_runs",[])
    runs=[x for x in runs if x.get("head_sha")==head
          and x.get("name")=="MicroGen reliability regressions"]
    if not runs:return None
    latest=max(runs,key=lambda x:x["id"])
    jobdata=gh_api("repos/"+REPO+"/actions/runs/"+
                   str(latest["id"])+"/jobs?per_page=100")
    jobs={}
    for job in jobdata.get("jobs",[]):
        name=job.get("name")
        if name in ("offline-regressions","Full offline suite (Windows, Python 3.12)"):
            jobs[name]=(job.get("conclusion") or job.get("status") or "unknown")
    return {"head_sha":head,"base_sha":base,"jobs":jobs,
            "workflow_run_id":latest["id"]}

def read_owner_state(path):
    """Machine-specific unfinished coding evidence, not an authority to replay."""
    if path is None:return None
    path=Path(path)
    require(path.is_file() and not path.is_symlink()
            and path.stat().st_size<=250000,"OWNER_JOURNAL_UNAVAILABLE")
    data=json.loads(path.read_text("utf8"))
    require(type(data) is dict,"OWNER_JOURNAL_MALFORMED")
    return {"owner_path":str(path),"source_sha256":__import__("hashlib").sha256(
        path.read_bytes()).hexdigest(),"launch_count":data.get("launches"),
        "last":data.get("last"),"day":data.get("day")}

def snapshot(*,repo,remote_head=None,main_blob=None,
             list_prs=None,state_dir=None,owner_state=None,ci_lookup=None):
    require(lookup_mechanism("global_checkpoint_handoff",
        "CROSS_SESSION_CONTEXT_LOSS_STALE_PR_AND_UNREGISTERED_REPAIR")
        =="SOURCE_PINNED_CONTRACT_BOOTSTRAP_PR_RECONCILIATION_ATOMIC_REMOTE_CLAIM",
        "FIVE_GATES_RECOVERY_NOT_REGISTERED")
    main=live_main(repo,main_provider=remote_head)
    if remote_head is None:
        require(git(repo,"rev-parse","HEAD")==main,
                "CODE_SOURCE_MAIN_STALE_REQUIRES_GUARDED_REFRESH")
    # The exact-main HEAD check already guarantees the commit is local.
    # A read-only handoff must not write FETCH_HEAD or remote-tracking refs.
    proof=compare_contract(repo,main,read_blob=main_blob)
    prs=list_prs() if list_prs is not None else fresh_open_prs()
    require(type(prs) is list and len(prs)<=1000,
            "OPEN_PR_INVENTORY_INCOMPLETE")
    out=reconcile(prs,main_sha=main,
                  ci_lookup=ci_lookup if ci_lookup is not None
                  else (exact_pr_ci if list_prs is None else None))
    if remote_head is None and main_blob is None:
        require(live_main(repo)==main,"MAIN_CHANGED_DURING_BOOTSTRAP")
    digest=hashlib.sha256(json.dumps(
        proof["hashes"],sort_keys=True).encode()).hexdigest()
    data={"schema_version":2,"status":"GLOBAL_HANDOFF_DISCOVERED",
          "generated_utc":datetime.now(timezone.utc).isoformat(),
          "main_sha":main,"contract_sha256":digest,
          "contract_files":proof["hashes"],"open_prs":out["items"],
          "unresolved_pr_count":out["unresolved_count"],
          "next_action":"RECONCILE_PRS_AND_GUARDED_CONTINUATION",
          "source_of_truth":"protected_GitHub_main",
          "global_claim_authority":"atomic_GitHub_create_ref",
          "model_sends":0,"publication_authorized":False,
          "owner_state":read_owner_state(owner_state)}
    if state_dir is not None:
        data["handoff_file"]=str(handoff_write(Path(state_dir),
            {k:v for k,v in data.items() if k!="generated_utc"}))
    return data

def format_handoff(data):
    lines=["# MicroGen_AI_Web — handoff for a fresh ChatGPT Chrome/Codex session",
       "This is read-only recovered context, not proof of a new worker launch.",
       "Read current repository AGENTS.md and the v7.1 contract before code work.",
       "Protected main SHA: "+data["main_sha"],
       "Contract digest: "+data["contract_sha256"],
       "Open PR count: "+str(data["unresolved_pr_count"])]
    owner=data.get("owner_state")
    if owner is not None:
        lines.append("Owning PC run count: "+str(owner.get("launch_count")))
        lines.append("Owning PC last recorded status: "+str(owner.get("last")))
        lines.append("Owning PC source journal SHA256: "+owner["source_sha256"])
    # Do not overload a new Chrome conversation with hundreds of old drafts.
    # The immutable JSON retains EVERY PR and its exact disposition.
    actionable=[pr for pr in data["open_prs"]
                if pr["status"]!="DRAFT_NOT_READY"]
    lines.append("Draft PRs preserved in full JSON ledger: "+
                 str(len(data["open_prs"])-len(actionable)))
    lines.append("Actionable/needs-review PR count: "+str(len(actionable)))
    for pr in actionable:
        lines.append("PR #"+str(pr["number"])+": "+pr["status"]+
                     " head "+pr["head_sha"]+" https://github.com/"+
                     REPO+"/pull/"+str(pr["number"]))
    lines+=["Mandatory: verify PC owner and original handoff evidence,",
            "then develop → Windows tests → review and reusable repair registry",
            "→ exact-head Windows CI → protected merge → guarded source refresh",
            "→ distinct claimed next task and actual worker-start receipt.",
            "Run a fresh main/contract verification before new GitHub or model action."]
    return "\n".join(lines)+"\n"

def managed_for_auto_integration(pr):
    """Never auto-refresh a decades-old open PR just because it is behind."""
    label_names=[x.get("name","").lower()
        for x in pr.get("labels",[]) if type(x) is dict]
    if "microgen-reviewed-autointegrate" in label_names:
        return True
    created=pr.get("created_at","")
    return (type(created) is str and created>="2026-12-04T04:25:44Z"
        and pr.get("head",{}).get("repo",{}).get("full_name")==REPO)

def refresh_behind(*,pr,main_sha,apply=False,writer=None):
    item=pr_disposition(pr,main_sha=main_sha)
    if not apply or item["status"]!="HEAD_PINNED_REFRESH_AND_RETEST":
        return item
    require(pr.get("state")=="open" and not pr.get("draft") and
        pr.get("mergeable_state")=="behind" and pr["base"].get("ref")=="main",
        "BRANCH_UPDATE_NOT_AUTHORIZED")
    if writer is None:
        def writer(url,sha):
            p=subprocess.run(["gh","api","-X","PUT",url,
                "-f","expected_head_sha="+sha],capture_output=True,
                encoding="utf-8",errors="strict",timeout=75)
            require(p.returncode==0,"UNCERTAIN_BRANCH_UPDATE_REQUERY_BEFORE_RETRY")
            return json.loads(p.stdout)
    value=writer("repos/"+REPO+"/pulls/"+str(pr["number"])+
                 "/update-branch",item["expected_head_sha"])
    require(type(value) is dict,"GITHUB_BRANCH_UPDATE_RESULT_INVALID")
    return {**item,"status":"UPDATE_SUBMITTED_VERIFY_HEAD_AND_RERUN_CI"}

def safe_refresh_inventory(snapshot_record, current_prs, current_main):
    """Reconcile *identities*, not only count; defer all mutations on a race.

    A legitimately created, merged, or refreshed PR between two GitHub reads
    is not a source-code failure. It does not authorize updating a stale PR
    either. Return an explicit no-write retry for the next scheduled cycle.
    """
    require(type(snapshot_record) is dict and
            type(snapshot_record.get("open_prs")) is list and
            type(snapshot_record.get("unresolved_pr_count")) is int and
            snapshot_record["unresolved_pr_count"] == len(snapshot_record["open_prs"])
            and type(snapshot_record.get("main_sha")) is str and
            re.fullmatch(r"[a-f0-9]{40}",snapshot_record["main_sha"]),
            "UNTRUSTED_BOOTSTRAP_PR_SNAPSHOT")
    require(type(current_main) is str and re.fullmatch(r"[a-f0-9]{40}", current_main)
            and type(current_prs) is list and len(current_prs) <= 1000,
            "UNTRUSTED_LIVE_PR_INVENTORY")

    def identity(items, historical):
        indexed={}
        for item in items:
            require(type(item) is dict and type(item.get("number")) is int
                    and 1<=item["number"]<=100000000,
                    "UNTRUSTED_PR_NUMBER")
            if historical:
                sha = item.get("head_sha")
            else:
                require(type(item.get("head")) is dict,
                        "UNTRUSTED_LIVE_PR_HEAD_RECORD")
                sha = item["head"].get("sha")
            require(type(sha) is str and re.fullmatch(r"[a-f0-9]{40}",sha),
                    "UNTRUSTED_PR_HEAD")
            number=item["number"]
            require(number not in indexed, "DUPLICATE_PR_IDENTITY")
            indexed[number]=sha
        return indexed

    previous=identity(snapshot_record["open_prs"],True)
    current=identity(current_prs,False)
    if previous != current or current_main != snapshot_record["main_sha"]:
        return {
            "status":"PR_INVENTORY_ADVANCED_RECHECK_NEXT_CYCLE",
            "github_mutation_authorized":False,
            "previous_count":len(previous),"current_count":len(current),
            "new_pr_numbers":sorted(set(current)-set(previous)),
            "closed_pr_numbers":sorted(set(previous)-set(current)),
            "revised_pr_numbers":sorted(number for number in set(previous)&set(current)
                                        if previous[number] != current[number]),
            "source_main_sha":snapshot_record["main_sha"],
            "current_main_sha":current_main,
        }
    return {"status":"EXACT_PR_INVENTORY_STABLE",
            "github_mutation_authorized":True,
            "previous_count":len(previous),"current_count":len(current),
            "source_main_sha":current_main}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",type=Path,default=Path.cwd())
    parser.add_argument("--check",action="store_true")
    parser.add_argument("--state-dir",type=Path)
    parser.add_argument("--owner-state",type=Path)
    parser.add_argument("--shared-state-dir",type=Path)
    parser.add_argument("--markdown",type=Path)
    parser.add_argument("--apply-pr-refresh",action="store_true")
    opts=parser.parse_args(argv)
    require(opts.check,"EXPLICIT_CHECK_REQUIRED")
    try:
        record=snapshot(repo=opts.repo,state_dir=opts.state_dir,
                        owner_state=opts.owner_state)
    except PRInventoryChanged as exc:
        # The earlier full list and later per-PR detail were different valid
        # GitHub moments. No source can safely be refreshed this cycle; this
        # is a normal bounded discovery retry, not an operator deadlock.
        print(json.dumps({"schema_version":2,
                          "status":"PR_INVENTORY_CHANGED_DURING_DISCOVERY_NO_REMOTE_WRITE",
                          "reason":str(exc),
                          "github_mutation_authorized":False,
                          "model_sends":0,"publication_authorized":False},
                         sort_keys=True))
        return 0
    if opts.shared_state_dir is not None:
        shared=opts.shared_state_dir
        require(shared.is_dir() and not shared.is_symlink(),
                "SHARED_CROSS_PC_HANDOFF_NOT_AVAILABLE")
        stable={k:v for k,v in record.items()
                if k not in ("generated_utc","handoff_file")}
        record["shared_handoff_file"]=str(handoff_write(shared,stable))
        # Provide a readable new-Chrome-session handoff alongside its
        # immutable machine-readable record. Never overwrite earlier bytes.
        text=format_handoff(record).encode("utf8")
        digest=hashlib.sha256(text).hexdigest()
        output=shared/("START_NEW_CHATGPT_SESSION_"+digest+".md")
        if output.exists():
            require(output.is_file() and not output.is_symlink()
                    and output.read_bytes()==text,
                    "SHARED_STARTUP_HANDOFF_BYTES_CHANGED")
        else:
            with output.open("xb") as f:
                f.write(text);f.flush();__import__("os").fsync(f.fileno())
        record["shared_chat_startup"]=str(output)
    if opts.apply_pr_refresh:
        require(opts.state_dir is not None,
                "PR_REFRESH_REQUIRES_DURABLE_MUTATION_LEDGER")
        try:
            prs=fresh_open_prs()
        except PRInventoryChanged as exc:
            inventory={"status":"PR_INVENTORY_CHANGED_DURING_DISCOVERY_NO_REMOTE_WRITE",
                       "reason":str(exc),"github_mutation_authorized":False}
        else:
            inventory=safe_refresh_inventory(record,prs,live_main(opts.repo))
        if not inventory["github_mutation_authorized"]:
            # Preserve the snapshot and the changed identities as evidence.
            # A new/closed/rebased PR is normal during autonomous source
            # development, but no refresh from a stale snapshot is safe.
            record["refresh_results"]=[inventory]
            record["refresh_deferred"]=True
        else:
            results=[]
            for pr in prs:
                if pr_disposition(pr,main_sha=record["main_sha"])["status"]=="HEAD_PINNED_REFRESH_AND_RETEST":
                    if not managed_for_auto_integration(pr):
                        results.append({"number":pr["number"],
                            "status":"LEGACY_OR_UNREVIEWED_PR_REQUIRES_DISPOSITION"})
                        continue
                    # Durable intent is written BEFORE any uncertain GitHub PUT.
                    # Do not repeat the request when this exact claim exists.
                    claim=opts.state_dir/("pr_refresh_"+
                        str(pr["number"])+"_"+pr["head"]["sha"]+".json")
                    require(not claim.exists() and not claim.is_symlink(),
                            "PR_REFRESH_ALREADY_ATTEMPTED_RECONCILE_REMOTE_FIRST")
                    with claim.open("xb") as stream:
                        intent=json.dumps({"pr":pr["number"],
                            "head_sha":pr["head"]["sha"],"main_sha":record["main_sha"],
                            "status":"REMOTE_UPDATE_OUTCOME_UNCERTAIN_NO_REPLAY"}).encode()
                        stream.write(intent);stream.flush();__import__("os").fsync(stream.fileno())
                    results.append(refresh_behind(pr=pr,main_sha=record["main_sha"],apply=True))
            record["refresh_results"]=results
    if opts.markdown is not None:
        require(opts.markdown.parent.is_dir() and not opts.markdown.exists(),
                "HANDOFF_OUTPUT_UNSAFE")
        opts.markdown.write_text(format_handoff(record),encoding="utf8")
    print(json.dumps(record,indent=2,sort_keys=True))
    return 0

if __name__=="__main__":
    try:
        raise SystemExit(main())
    except GitHubDiscoveryUnavailable as error:
        print(json.dumps({
            "status":"HELD",
            "reason":str(error),
            "action":"Allow the next scheduled cycle to retry GitHub discovery.",
            "model_sends":0,
            "publication_authorized":False,
        },sort_keys=True))
        raise SystemExit(2)
