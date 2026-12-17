"""Finite L1 exact-tested-tree promotion, independent of an installed L2.

Data records describe operands, never grant authority. Production ports must
independently authenticate QA, source review and each effect's actual authority.
Peer review gates merge; its absence cannot shadow eligible publication or CI.
No owner-alternative route is adopted by this module or its default policy.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import subprocess

from .development_five_gates_v1 import handoff_write, require
from .development_hp_qa_process_v1 import encode, read_record, regular, sha, write_once
from .recovery_registry import lookup_mechanism

REPO = "tlyoon/MicroGen_AI_Web"
KIND = "hp_protected_integration"
SIGNATURE = "HP_INDEPENDENT_QA_READY_WITHOUT_EXACT_TESTED_PR_PROMOTION_TRANSITION"
MECHANISM = "FINITE_AUTHENTICATED_FROZEN_TREE_FAST_FORWARD_CI_REVIEW_AND_MERGE_READBACK"
POLICY_PATH = "development_specs/hp_protected_integration_v1.json"
POLICY = {
    "schema_version": 1, "repository": REPO, "contract_id": "MAW_L1_PROTECTED_INTEGRATION_V1",
    "bootstrap_independent_of_l2": True, "publish_before_peer_merge_review": True,
    "exact_raw_tested_blobs": True, "existing_pr_fast_forward_only": True,
    "authentic_effect_authority_required": True, "no_uncertain_replay": True,
    "default_review_route": "INDEPENDENT_GITHUB_PEER", "owner_alternative_adopted": False,
    "source_acceptance_separate_from_activation": True,
}
HEX40 = re.compile(r"[a-f0-9]{40}\Z")
HEX64 = re.compile(r"[a-f0-9]{64}\Z")
PATH = re.compile(r"[A-Za-z0-9_.][A-Za-z0-9_. /-]{0,239}\Z")
STAGES = ("RECONCILE", "SOURCE_REVIEW", "PROMOTE_TESTED_SOURCE", "EXACT_CI", "PR_REVIEW",
          "PROTECTED_MERGE", "MERGED_FILES", "STAGE_SUCCESSOR")
STATES = {"VERIFIED", "READY", "MISSING_PERMISSION", "PENDING_CI", "ENGINEERING_DEFECT", "UNCERTAIN_EFFECT"}


def load_policy(repo):
    require(read_record(regular(Path(repo) / POLICY_PATH)) == POLICY, "HP_L1_POLICY_DRIFT")
    return dict(POLICY)


def git_oid(kind, raw):
    require(kind in ("blob", "tree", "commit") and type(raw) is bytes, "HP_L1_GIT_OBJECT_TYPE")
    return hashlib.sha1(kind.encode() + b" " + str(len(raw)).encode() + b"\0" + raw).hexdigest()


def tree_objects(entries):
    """Compute Git tree objects from exact raw blob OIDs; never normalize LF/CRLF.

    No index, hooks, worktree or Git configuration is changed. Path and mode
    rejection includes Windows case collisions, symlinks and gitlinks.
    """
    require(type(entries) is dict and 0 < len(entries) <= 10000, "HP_L1_FILE_INVENTORY_BOUND")
    root, folded = {}, set()
    for name, row in sorted(entries.items()):
        require(type(name) is str and PATH.fullmatch(name) and "\\" not in name
                and all(p not in ("", ".", "..") and p.casefold() != ".git" and not p.endswith((".", " ")) for p in name.split("/"))
                and name.casefold() not in folded, "HP_L1_UNSAFE_OR_COLLIDING_SOURCE_PATH")
        folded.add(name.casefold())
        require(type(row) is dict and set(row) == {"mode", "blob", "sha256"}
                and row["mode"] in ("100644", "100755") and HEX40.fullmatch(row["blob"])
                and HEX64.fullmatch(row["sha256"]), "HP_L1_UNTESTED_FILE_MODE_OR_DIGEST")
        node = root
        parts = name.split("/")
        for part in parts[:-1]:
            require(not any(k.casefold() == part.casefold() and k != part for k in node), "HP_L1_DIRECTORY_CASE_COLLISION")
            node = node.setdefault(part, {})
            require(type(node) is dict, "HP_L1_FILE_DIRECTORY_COLLISION")
        require(not any(k.casefold() == parts[-1].casefold() and k != parts[-1] for k in node), "HP_L1_DIRECTORY_CASE_COLLISION")
        require(parts[-1] not in node, "HP_L1_FILE_DIRECTORY_COLLISION")
        node[parts[-1]] = (row["mode"], row["blob"])
    objects = []
    def build(node):
        raw = b""
        ordered = sorted(node, key=lambda name: (name + ("/" if type(node[name]) is dict else "")).encode())
        for name in ordered:
            value = node[name]
            mode, oid = ("40000", build(value)) if type(value) is dict else value
            raw += mode.encode() + b" " + name.encode() + b"\0" + bytes.fromhex(oid)
        oid = git_oid("tree", raw)
        objects.append((oid, raw))
        return oid
    return build(root), objects


def validate_candidate(candidate):
    require(type(candidate) is dict and set(candidate) == set((
        "schema_version repository task base prior_head pr branch source_sha256 patch_sha256 qa_result_sha256 "
        "contract_sha256 entries commit_time").split()), "HP_L1_CANDIDATE_SCHEMA")
    require(candidate["schema_version"] == 1 and candidate["repository"] == REPO
            and re.fullmatch(r"[a-z][a-z0-9_-]{1,79}", candidate["task"])
            and ((type(candidate["pr"]) is int and 1 <= candidate["pr"] <= 1000000)
                 or (candidate["pr"] is None and candidate["prior_head"] == candidate["base"]))
            and all(type(candidate[x]) is str and HEX40.fullmatch(candidate[x]) for x in ("base", "prior_head"))
            and all(type(candidate[x]) is str and HEX64.fullmatch(candidate[x]) for x in
                    ("source_sha256", "patch_sha256", "qa_result_sha256", "contract_sha256"))
            and type(candidate["commit_time"]) is int and 946684800 <= candidate["commit_time"] <= 4102444800
            and type(candidate["branch"]) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{2,119}", candidate["branch"])
            and candidate["branch"] != "main" and not candidate["branch"].startswith("microgen-task-claims/")
            and all(p not in ("", ".", "..") and not p.endswith(".lock") for p in candidate["branch"].split("/")),
            "HP_L1_CANDIDATE_IDENTITY")
    tree, _ = tree_objects(candidate["entries"])
    return tree


def promotion_plan(candidate):
    tree = validate_candidate(candidate)
    binding = sha(encode(candidate))
    who = "MicroGen Verified Integration <microgen-integration@users.noreply.github.com> " + str(candidate["commit_time"]) + " +0000"
    raw = ("tree " + tree + "\nparent " + candidate["prior_head"] + "\nauthor " + who + "\ncommitter " + who
           + "\n\nPromote exact independently tested MAW source\n\nMAW-Candidate-SHA256: " + binding
           + "\nMAW-QA-SHA256: " + candidate["qa_result_sha256"] + "\n").encode()
    return {"candidate_sha256": binding, "tree": tree, "head": git_oid("commit", raw),
            "parent": candidate["prior_head"], "base": candidate["base"], "pr": candidate["pr"],
            "branch": candidate["branch"], "commit_raw": raw.decode()}


def row(state, reason, **evidence):
    require(state in STATES and type(reason) is str and reason, "HP_L1_INVALID_STAGE_RESULT")
    return dict(state=state, reason=reason, **evidence)


def peer_review(reviews, *, head, author, permission):
    """Real GitHub non-author human review, latest decisive state per reviewer."""
    require(type(reviews) is list and len(reviews) <= 1000, "HP_L1_REVIEW_INVENTORY_UNBOUNDED")
    latest, ids = {}, set()
    for item in sorted(reviews, key=lambda r: r["id"]):
        require(type(item["id"]) is int and item["id"] > 0 and item["id"] not in ids, "HP_L1_REVIEW_IDENTITY")
        ids.add(item["id"])
        if item["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            latest[item["user"]["login"]] = item
    if any(r["state"] == "CHANGES_REQUESTED" for r in latest.values()):
        return row("MISSING_PERMISSION", "UNRESOLVED_GITHUB_CHANGES_REQUESTED")
    approved = [r for user, r in latest.items() if user != author and r["state"] == "APPROVED"
                and r.get("commit_id") == head and r["user"].get("type") == "User"
                and permission(user) in ("write", "maintain", "admin")]
    if not approved:
        return row("MISSING_PERMISSION", "EXACT_HEAD_INDEPENDENT_GITHUB_PEER_REQUIRED",
                   next_action="Obtain a real non-author authorized review on this exact head, or separately review and adopt a MAW owner route. BOSLA section 25 supplies no MAW authority.")
    return row("VERIFIED", "REAL_EXACT_HEAD_INDEPENDENT_GITHUB_PEER", route="INDEPENDENT_GITHUB_PEER",
               head=head, review_ids=[r["id"] for r in approved])


def proposed_owner_route(policy, approval, binding, *, verify_original, current, sensitive):
    """Unactivated proposal. A caller-created approval or BOSLA policy never counts.

    The current native adapter NEVER supplies an adopted alternative policy.
    This validator defines the reviewable boundary for a future owner decision.
    """
    if (type(policy) is not dict or policy.get("repository") != REPO
            or policy.get("id") != "MAW_OWNER_TECHNICAL_INTEGRATION_V1"
            or policy.get("adopted") is not True or not verify_original("policy", policy, binding)):
        return row("MISSING_PERMISSION", "MAW_OWNER_ALTERNATIVE_NOT_ADOPTED")
    if type(approval) is not dict or not verify_original("approval", approval, binding):
        return row("MISSING_PERMISSION", "AUTHENTIC_EXTERNAL_OWNER_DECISION_REQUIRED")
    route = approval.get("route")
    if route not in ("OWNER_EXACT_HEAD", "OWNER_BOUNDED_MAINTENANCE"):
        return row("MISSING_PERMISSION", "OWNER_ROUTE_UNKNOWN")
    if route == "OWNER_BOUNDED_MAINTENANCE":
        paths = binding.get("paths")
        excluded = ("auth", "owner", "guard", "review", "contract", "policy", "credential", "secret", "sign", "provider", "codex", "academic", "paid", "workflow", "permission", "pin", "enrollment", "publication", "scheduler")
        if sensitive or type(paths) is not list or any(not path.startswith("tests/test_") or not path.endswith(".py")
                or any(token in path.casefold() for token in excluded) for path in paths):
            return row("MISSING_PERMISSION", "TRUST_BOUNDARY_EXCLUDED_FROM_DELEGATION")
        if (type(policy.get("allowed_paths")) is not list or type(policy.get("max_files")) is not int
                or type(policy.get("max_changed_lines")) is not int or type(binding.get("changed_lines")) is not int
                or not 1 <= len(paths) == len(set(paths)) <= policy["max_files"] <= 8
                or not set(paths) <= set(policy["allowed_paths"])
                or not 0 < binding["changed_lines"] <= policy["max_changed_lines"] <= 400):
            return row("MISSING_PERMISSION", "BOUNDED_OWNER_ROUTE_DIFF_OR_PATH_LIMIT")
    require(set(approval) == set("repository route owner task pr head base tree source_sha256 patch_sha256 qa_result_sha256 ci_sha256 paths issued expires revoked".split()),
            "HP_L1_OWNER_DECISION_SCHEMA")
    if (approval["repository"] != REPO or approval["owner"] != "tlyoon" or approval["revoked"] is not False
            or type(current) is not int or type(approval["issued"]) is not int or type(approval["expires"]) is not int
            or not approval["issued"] <= current < approval["expires"]
            or approval["expires"] - approval["issued"] > (7200 if route == "OWNER_EXACT_HEAD" else 30 * 86400)
            or any(approval[k] != binding[k] for k in ("task", "pr", "head", "base", "tree", "source_sha256",
                                                       "patch_sha256", "qa_result_sha256", "ci_sha256", "paths"))):
        return row("MISSING_PERMISSION", "OWNER_DECISION_STALE_REVOKED_OR_SCOPE_MISMATCH")
    return row("VERIFIED", "EXTERNALLY_ADOPTED_EXACT_MAW_OWNER_DECISION", route=route,
               original_sha256=sha(encode(approval)))


class Journal:
    """Existing immutable handoff writer, with causal chain and no mutable cursor."""
    def __init__(self, root, candidate):
        self.root = regular(Path(root), directory=True)
        self.candidate = candidate
        self.identity = sha(encode(candidate))
        self.chain = []
        for path in self.root.glob("handoff_*.json"):
            raw = regular(path).read_bytes()
            require(path.name == "handoff_" + sha(raw) + ".json", "HP_L1_HANDOFF_HASH_CHANGED")
            wrapped = read_record(path)
            require(wrapped.get("kind") == "MICROGEN_SESSION_HANDOFF" and wrapped.get("schema_version") == 1,
                    "HP_L1_HANDOFF_SCHEMA")
            record = wrapped["record"]
            require(record["candidate_sha256"] == self.identity and record["repository"] == REPO,
                    "HP_L1_HANDOFF_WRONG_CANDIDATE")
            self.chain.append((record["sequence"], sha(raw), record))
            require(len(self.chain) <= 2048, "HP_L1_HANDOFF_CAPACITY_HELD")
        self.chain.sort(key=lambda x: x[0])
        for index, (_, pin, record) in enumerate(self.chain):
            require(record["sequence"] == index and record["parent_sha256"] == (self.chain[index-1][1] if index else None),
                    "HP_L1_HANDOFF_FORK_OR_MISSING_PARENT")

    def append(self, stage, state, evidence):
        require(stage in STAGES and state in STATES | {"INTENT"}, "HP_L1_HANDOFF_STAGE")
        previous = next((item for item in reversed(self.chain) if item[2]["stage"] == stage), None)
        if previous and {"stage": stage, "state": state, "evidence": evidence} == {
                k: previous[2][k] for k in ("stage", "state", "evidence")}:
            return previous[1]
        require(len(self.chain) < 2048, "HP_L1_HANDOFF_CAPACITY_HELD")
        value = {"main_sha": self.candidate["base"], "contract_sha256": self.candidate["contract_sha256"],
                 "open_prs": ([] if self.candidate["pr"] is None else
                              [{"number": self.candidate["pr"], "head_sha": self.candidate["prior_head"]}]),
                 "repository": REPO, "candidate_sha256": self.identity, "sequence": len(self.chain),
                 "parent_sha256": self.chain[-1][1] if self.chain else None,
                 "stage": stage, "state": state, "evidence": evidence}
        dest = handoff_write(self.root, value)
        pin = sha(dest.read_bytes())
        self.chain.append((value["sequence"], pin, value))
        return pin

    def original_intent(self, stage):
        matches = [r for _, _, r in self.chain if r["stage"] == stage and r["state"] == "INTENT"]
        require(len(matches) <= 1, "HP_L1_DUPLICATE_EFFECT_INTENT")
        return matches[0] if matches else None


class Integration:
    """One finite controller pass; no polling, L2 import, QA launch or model call."""
    def __init__(self, root, candidate, ports):
        require(lookup_mechanism(KIND, SIGNATURE) == MECHANISM, "HP_L1_RECOVERY_NOT_REGISTERED")
        self.candidate, self.ports = candidate, ports
        self.plan = promotion_plan(candidate)
        self.journal = Journal(root, candidate)

    def snapshot(self):
        value = self.ports.snapshot(self.candidate, self.plan)
        require(type(value) is dict and value["repository"] == REPO
                and (value["pr"] == self.candidate["pr"] or (self.candidate["pr"] is None
                     and type(value["pr"]) is int and value["pr"] > 0))
                and value["branch"] == self.candidate["branch"]
                and all(type(value.get(x)) is str and HEX40.fullmatch(value[x]) for x in ("head", "base", "main"))
                and type(value.get("merged")) is bool, "HP_L1_REMOTE_IDENTITY_UNVERIFIED")
        return value

    def checkpoint(self, stage, value):
        require(type(value) is dict and value.get("state") in STATES, "HP_L1_PORT_RESULT_SCHEMA")
        self.journal.append(stage, value["state"], value)
        return value

    def run(self, *, until=None):
        from .development_conditional_codex_supervisor_v1 import lock
        require(until is None or until in STAGES, "HP_L1_UNREVIEWED_STAGE")
        self.until = until
        self.protected_verified = False
        with lock(self.journal.root):
            try:
                return self._run()
            except PermissionError as exc:
                return self.finish("RECONCILE", row("MISSING_PERMISSION", str(exc), next_action="Independent controller supplies genuine native access; do not change ACLs or credentials."))
            except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as exc:
                value = row("UNCERTAIN_EFFECT", str(exc), next_action="Read original evidence and reconcile; do not replay or issue another model request.")
                return self.finish("RECONCILE", value)

    def finish(self, stage, value):
        if value["state"] != "VERIFIED" and "next_action" not in value:
            steps = {
                "PENDING_CI": "Read the original exact-head/base workflow after its state changes; no QA rerun, merge or idle polling loop.",
                "MISSING_PERMISSION": "Supply the exact missing external authority or native evidence for this operand; preserve eligible source publication and CI as separate stages.",
                "UNCERTAIN_EFFECT": "Inspect the immutable original intent, error and actual remote head/merge/tree. Do not replay. If unchanged, stage a distinct source-bound root-cause action with original evidence.",
                "ENGINEERING_DEFECT": "Preserve the failing source and original receipts; reuse a registered repair or stage a distinct source-pinned reproducer and independent QA.",
                "READY": "Complete the indicated deterministic stage or supply the exact missing original evidence; no deployment or worker start is implied.",
            }
            value = dict(value, next_action=steps[value["state"]])
        pin = self.journal.append(stage, value["state"], value)
        return dict(value, stage=stage, candidate_sha256=self.plan["candidate_sha256"],
                    expected_head=self.plan["head"], expected_tree=self.plan["tree"],
                    checkpoint_sha256=pin, provider_calls=0,
                    protected_integrated=self.protected_verified,
                    owner_refreshed=False, cycle_closed=False, mock_effects=self.ports.mock_effects)

    def operation_error(self, stage, error):
        # A failed response may still have consumed the operation. Keep its
        # original diagnostic before readback; do not silently discard it.
        message = re.sub(r"(?:gh[opusr]_[A-Za-z0-9_]{12,}|github_pat_[A-Za-z0-9_]{12,})", "[REDACTED_TOKEN]", str(error))
        evidence = {"error_class": type(error).__name__, "detail": message[:2000], "original_request_retried": False}
        self.journal.append(stage, "UNCERTAIN_EFFECT", evidence)

    def _run(self):
        c, p = self.candidate, self.plan
        try:
            verified = self.ports.verify_candidate(c, p)
        except ValueError as exc:
            return self.finish("RECONCILE", row("ENGINEERING_DEFECT", str(exc), next_action="Preserve original receipts; repair the exact source or QA identity mismatch before any effect."))
        if verified["state"] != "VERIFIED":
            return self.finish("RECONCILE", verified)
        prior = self.ports.reconcile_prior(c, p)
        if prior["state"] != "VERIFIED":
            return self.finish("RECONCILE", prior)
        snap = self.snapshot()
        if snap["merged"]:
            return self.after_merge(snap)
        if snap["base"] != c["base"] or snap["main"] != c["base"]:
            return self.finish("RECONCILE", row("ENGINEERING_DEFECT", "MAIN_OR_PR_BASE_ADVANCED_RECOMPOSE_RETEST",
                                              next_action="Preserve original QA; compose a new isolated current-main candidate and new independent QA/CI."))
        if snap["head"] not in (c["prior_head"], p["head"]):
            return self.finish("RECONCILE", row("ENGINEERING_DEFECT", "PR_HEAD_CHANGED_REVIEW_ORIGINAL_HISTORY"))
        if snap["head"] != p["head"]:
            if self.journal.original_intent("PROMOTE_TESTED_SOURCE"):
                return self.finish("PROMOTE_TESTED_SOURCE", row("UNCERTAIN_EFFECT", "ORIGINAL_PUSH_OUTCOME_UNCERTAIN_NO_REPLAY"))
            reviewed = self.ports.source_review(c, p)
            if reviewed["state"] != "VERIFIED":
                return self.finish("SOURCE_REVIEW", reviewed)
            self.checkpoint("SOURCE_REVIEW", reviewed)
            authority = self.ports.authorize("PROMOTE_TESTED_SOURCE", c, p)
            if authority["state"] != "VERIFIED":
                return self.finish("PROMOTE_TESTED_SOURCE", authority)
            if self.snapshot() != snap:
                return self.finish("RECONCILE", row("ENGINEERING_DEFECT", "REMOTE_CHANGED_BEFORE_PUBLICATION"))
            self.journal.append("PROMOTE_TESTED_SOURCE", "INTENT", {"plan": p, "authority": authority})
            try:
                self.ports.publish(c, p)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                self.operation_error("PROMOTE_TESTED_SOURCE", exc)
            snap = self.snapshot()
            if snap["head"] != p["head"]:
                return self.finish("PROMOTE_TESTED_SOURCE", row("UNCERTAIN_EFFECT", "ORIGINAL_PUSH_OUTCOME_UNCERTAIN_NO_REPLAY"))
        self.ports.verify_published(c, p, snap)
        self.checkpoint("PROMOTE_TESTED_SOURCE", row("VERIFIED", "EXACT_TESTED_BLOBS_PUBLISHED_TO_ORIGINAL_PR", head=p["head"], tree=p["tree"]))
        if self.until == "PROMOTE_TESTED_SOURCE":
            return self.finish(self.until, row("VERIFIED", "EXACT_TESTED_BLOBS_PUBLISHED_TO_ORIGINAL_PR", head=p["head"], tree=p["tree"]))
        # CI is intentionally before the independent merge-review gate.
        ci = self.ports.exact_ci(c, p)
        if ci["state"] != "VERIFIED":
            return self.finish("EXACT_CI", ci)
        self.checkpoint("EXACT_CI", ci)
        if self.until == "EXACT_CI":
            return self.finish(self.until, ci)
        reviewed = self.ports.merge_review(c, p, ci)
        if reviewed["state"] != "VERIFIED":
            return self.finish("PR_REVIEW", reviewed)
        self.checkpoint("PR_REVIEW", reviewed)
        if self.until == "PR_REVIEW":
            return self.finish(self.until, reviewed)
        if self.journal.original_intent("PROTECTED_MERGE"):
            return self.finish("PROTECTED_MERGE", row("UNCERTAIN_EFFECT", "ORIGINAL_MERGE_OUTCOME_UNCERTAIN_NO_REPLAY"))
        authority = self.ports.authorize("PROTECTED_MERGE", c, p)
        if authority["state"] != "VERIFIED":
            return self.finish("PROTECTED_MERGE", authority)
        fresh = self.snapshot()
        if fresh != snap or self.ports.exact_ci(c, p) != ci or self.ports.merge_review(c, p, ci) != reviewed:
            return self.finish("RECONCILE", row("ENGINEERING_DEFECT", "SOURCE_CI_OR_REVIEW_CHANGED_BEFORE_MERGE"))
        protection = self.ports.protection(c, p)
        if protection["state"] != "VERIFIED":
            return self.finish("PROTECTED_MERGE", protection)
        self.journal.append("PROTECTED_MERGE", "INTENT", {"plan": p, "ci": ci, "review": reviewed, "authority": authority, "protection": protection})
        try:
            self.ports.merge(c, p, ci)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            self.operation_error("PROTECTED_MERGE", exc)
        fresh = self.snapshot()
        if not fresh["merged"]:
            return self.finish("PROTECTED_MERGE", row("UNCERTAIN_EFFECT", "ORIGINAL_MERGE_OUTCOME_UNCERTAIN_NO_REPLAY"))
        return self.after_merge(fresh)

    def after_merge(self, snap):
        require(snap["head"] == self.plan["head"], "HP_L1_MERGED_WRONG_HEAD")
        value = self.ports.verify_merged(self.candidate, self.plan, snap)
        if value["state"] != "VERIFIED":
            return self.finish("MERGED_FILES", value)
        self.checkpoint("MERGED_FILES", value)
        self.protected_verified = True
        if self.until in ("PROMOTE_TESTED_SOURCE", "EXACT_CI", "PR_REVIEW", "PROTECTED_MERGE", "MERGED_FILES"):
            return self.finish(self.until, value)
        next_task = self.ports.stage_successor(self.candidate, self.plan, value)
        require(next_task["state"] != "VERIFIED" or (next_task.get("task") != self.candidate["task"]
                and type(next_task.get("task")) is str and next_task.get("dispatched") is False),
                "HP_L1_SUCCESSOR_MUST_BE_DISTINCT_STAGED_NOT_FABRICATED_START")
        return self.finish("STAGE_SUCCESSOR", next_task)


def recover(integration):
    return integration.run()
