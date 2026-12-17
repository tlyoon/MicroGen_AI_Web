"""Read-only construction of an exact MAW owner review packet.

A packet is an operand, not an authorization. Peer review, source acceptance,
effect authority, native custody and server protection remain separate.
"""
from . import development_hp_protected_integration_v1 as l1
from .development_hp_qa_process_v1 import encode, sha
from .development_five_gates_v1 import require
from .development_maw_exact_owner_evidence_v1 import POLICY, statement

def build_packet(candidate, plan, ci, protection, base_entries, pr, commit, files, *, include_owner_statement=True):
    """Construct a deterministic packet from independently fetched originals.

    base_entries is the protected-base Git inventory, not a mutable index.
    The file listing must be complete and agree with the frozen source.
    """
    require(l1.promotion_plan(candidate) == plan, "MAW_PACKET_PLAN_CHANGED")
    number = pr["number"]
    require(type(number) is int and number > 0 and
            candidate["pr"] in (None, number), "MAW_PACKET_PUBLICATION_LINK_CHANGED")
    require(ci.get("state") == protection.get("state") == "VERIFIED",
            "MAW_PACKET_CI_OR_PROTECTION_UNVERIFIED")
    proof = ci["proof"]
    from .development_ci_gated_merge_v1 import canonical, PASS
    payload = {k:v for k,v in proof.items() if k!="evidence_fingerprint"}
    require(proof["evidence_fingerprint"] == sha(canonical(payload))
            and proof["status"] == PASS and proof["repo"] == l1.REPO
            and proof["pr_number"] == number
            and proof["head_sha"] == plan["head"] and proof["base_sha"] == candidate["base"],
            "MAW_PACKET_ORIGINAL_CI_CHANGED")
    require(l1.HEX64.fullmatch(protection["original_sha256"]),
            "MAW_PACKET_PROTECTION_PIN_REQUIRED")
    require(pr["state"] == "open"
            and pr["merged"] is False and pr["draft"] is False
            and pr["head"]["repo"]["full_name"] == pr["base"]["repo"]["full_name"] == l1.REPO
            and pr["head"]["sha"] == plan["head"]
            and pr["base"]["sha"] == candidate["base"] and pr["base"]["ref"] == "main"
            and commit["sha"] == plan["head"] and commit["tree"]["sha"] == plan["tree"],
            "MAW_PACKET_REMOTE_SOURCE_CHANGED")
    entries = candidate["entries"]
    changed = {n for n in set(entries)|set(base_entries)
               if (None if n not in entries else (entries[n]["mode"],entries[n]["blob"])) != base_entries.get(n)}
    require(type(files) is list and 0 < len(files) == pr["changed_files"] <= 1000,
            "MAW_PACKET_DIFF_INVENTORY_INCOMPLETE")
    inventory=[]; seen=set()
    for f in files:
        n=f["filename"]
        require(n in changed and n not in seen and f["status"] in ("added","modified","removed")
                and type(f["additions"]) is int and f["additions"] >= 0
                and type(f["deletions"]) is int and f["deletions"] >= 0,
                "MAW_PACKET_DIFF_PATH_OR_COUNT")
        seen.add(n)
        expected_status="removed" if n not in entries else "added" if n not in base_entries else "modified"
        expected_blob=base_entries[n][1] if n not in entries else entries[n]["blob"]
        require(f["status"]==expected_status and f["sha"]==expected_blob,
                "MAW_PACKET_DIFF_BLOB_OR_STATUS_CHANGED")
        inventory.append({"path":n,"status":f["status"],"blob":f["sha"],
                          "additions":f["additions"],"deletions":f["deletions"]})
    require(seen == changed, "MAW_PACKET_DIFF_PATHS_CHANGED")
    inventory.sort(key=lambda item:item["path"])
    lines=sum(f["additions"]+f["deletions"] for f in inventory)
    require(lines == pr["additions"]+pr["deletions"],"MAW_PACKET_TOTAL_LINES_CHANGED")
    packet={"repository":l1.REPO,"task":candidate["task"],"pr":number,
            "head":plan["head"],"base":candidate["base"],"tree":plan["tree"],
            "source_sha256":candidate["source_sha256"],"patch_sha256":candidate["patch_sha256"],
            "qa_result_sha256":candidate["qa_result_sha256"],"ci_sha256":proof["evidence_fingerprint"],
            "workflow_run_id":proof["workflow_run_id"],"policy_proposal_sha256":POLICY,
            "protection_sha256":protection["original_sha256"],"diff_inventory_sha256":sha(encode(inventory)),
            "changed_paths":sorted(seen),"changed_lines":lines}
    pin=sha(encode(packet))
    result = {"packet":packet,"packet_sha256":pin,"diff_inventory":inventory,
              "effect_authorized":False,"independent_peer_review":False}
    if include_owner_statement:
        result["owner_statement"] = statement(number,plan["head"],pin)
    return result
