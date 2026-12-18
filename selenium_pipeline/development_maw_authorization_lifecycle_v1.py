"""MAW external authorization operands and finite prepublication continuation.

An operand, a local journal, author tests and the candidate's own policy grant
nothing. Native ports verify original GitHub decisions and unchanged protected
verification code. No installed L2, console, standing grant or provider is used.
"""
from datetime import datetime, timezone
from pathlib import Path
import re
import subprocess

from .development_five_gates_v1 import require
from .development_hp_qa_process_v1 import encode, regular, read_record, sha, write_once
from . import development_hp_protected_integration_v1 as l1
from .recovery_registry import lookup_mechanism

KIND = "maw_authorization_lifecycle"
SIGNATURE = "EXISTING_NATIVE_OWNER_CONSOLE_CONFIRMATION_AND_NEW_PR_PUBLICATION_PATH_REQUIRED"
MECHANISM = "EXTERNAL_EXACT_SOURCE_DECISION_ATOMIC_NEW_PR_AND_NONBLOCKING_NATIVE_CONTINUATION"
MARKER = "MAW_OWNER_SOURCE_DECISION_V1"
OWNER_ID = 42529757
POLICY = "e595a7d3691595a016e3f7f4ab2945d2262b6b42750b66410b554059a2579f22"
OPERATIONS = {"SOURCE_ACCEPT_AND_PUBLISH", "PROTECTED_MERGE"}
# These original verifiers may not be replaced by the candidate they verify.
TRUSTED = (
    "selenium_pipeline/development_hp_independent_qa_v1.py",
    "selenium_pipeline/development_hp_qa_process_v1.py",
    "selenium_pipeline/development_hp_pytest_evidence_v1.py",
    "selenium_pipeline/development_windows_owner_evidence_v1.py",
    "selenium_pipeline/development_retained_process_continuity_v1.py",
    "selenium_pipeline/development_ci_gated_merge_v1.py",
    "selenium_pipeline/development_zenbook_owner_executor_v1.py",
    "AGENTS.md", "development_specs/hp_protected_integration_v1.json",
    "development_specs/universal_verified_code_continuation_contract_v1.json",
)
EXECUTORS = (
    "selenium_pipeline/development_maw_authorization_lifecycle_v1.py",
    "selenium_pipeline/development_maw_lifecycle_controller_v1.py",
    "selenium_pipeline/development_maw_standing_maintenance_v1.py",
    "selenium_pipeline/development_maw_automatic_source_publication_v1.py",
    "selenium_pipeline/development_hp_integration_controller_v1.py",
    "selenium_pipeline/development_hp_protected_integration_v1.py",
    "selenium_pipeline/development_maw_owner_release_packet_v1.py",
    "selenium_pipeline/development_maw_exact_owner_evidence_v1.py",
    "selenium_pipeline/recovery_registry.py", "selenium_pipeline/recovery_registry_v1.json",
    "scripts/verified_git_integration_v1.py", "scripts/Continue-HPBootstrap.py",
    "selenium_pipeline/development_hp_bootstrap_continuation_v1.py",
    "selenium_pipeline/development_hp_native_long_stage_v1.py",
    "selenium_pipeline/development_hp_tick_process_v1.py",
    "selenium_pipeline/development_hp_native_adapter_v1.py",
    "selenium_pipeline/development_hp_native_workflow_v1.py",
    "selenium_pipeline/development_conditional_codex_supervisor_v1.py",
)


def held(reason, action, **proof):
    return dict(state="MISSING_PERMISSION", status="HELD", reason=reason,
                next_action=action, provider_calls=0, effect_authorized=False, **proof)


def utc(value):
    require(type(value) is str and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", value),
            "MAW_DECISION_UTC_REQUIRED")
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())


def verify_decision(*, comments, direct, repository, actor, anchor, operand, nonce,
                    session_sha256, operation, base, now):
    """Only original complete service readbacks enter this verifier.

    direct is an independent GET of the selected immutable comment. The native
    caller supplies service responses, never a JSON approval file. A revocation
    for the nonce is terminal. Identical valid readbacks can be reused without
    asking again. Explicit renewal is possible only after the old decision
    expires; two simultaneously current decisions remain ambiguous. A renewal
    cannot replay a journaled effect or undo a nonce revocation.
    """
    require(operation in OPERATIONS and type(now) is int, "MAW_DECISION_OPERATION_OR_CLOCK")
    require(repository["full_name"] == l1.REPO and repository["owner"]["id"] == OWNER_ID
            and type(repository["owner"]["id"]) is int and type(actor["id"]) is int
            and repository["owner"]["login"] == "tlyoon" and repository["owner"]["type"] == "User"
            and actor["id"] == OWNER_ID and actor["login"] == "tlyoon" and actor["type"] == "User",
            "MAW_AUTHENTIC_OWNER_ID_REQUIRED")
    require(type(anchor["number"]) is int and anchor["number"] > 0
            and type(anchor["node_id"]) is str and anchor["node_id"]
            and anchor["url"] == f"https://api.github.com/repos/{l1.REPO}/issues/{anchor['number']}",
            "MAW_ORIGINAL_ANCHOR_REQUIRED")
    require(type(comments) is list and len(comments) <= 1000, "MAW_COMPLETE_DISCUSSION_REQUIRED")
    require(all(type(c["id"]) is int and c["id"] > 0 for c in comments)
            and len({c["id"] for c in comments}) == len(comments), "MAW_DUPLICATE_COMMENT_ID")
    matches = []
    import json
    def unique(pairs):
        result = {}
        for key, val in pairs:
            require(key not in result, "MAW_DUPLICATE_DECISION_FIELD")
            result[key] = val
        return result
    for c in comments:
        user, body = c["user"], c["body"].replace("\r\n", "\n")
        if user.get("id") != OWNER_ID or not body.startswith(MARKER + "\n"):
            continue
        require(user.get("login") == "tlyoon" and user.get("type") == "User", "MAW_DECISION_ACTOR_CHANGED")
        require(c["issue_url"] == anchor["url"] and
                c["html_url"] == f"https://github.com/{l1.REPO}/issues/{anchor['number']}#issuecomment-{c['id']}"
                or (c["issue_url"] == anchor["url"] and
                    c["html_url"] == f"https://github.com/{l1.REPO}/pull/{anchor['number']}#issuecomment-{c['id']}"),
                "MAW_DECISION_LINK_CHANGED")
        require(len(body.encode()) <= 8192, "MAW_DECISION_SIZE")
        value = json.loads(body.split("\n", 1)[1], object_pairs_hook=unique,
                           parse_constant=lambda _: require(False, "MAW_NONFINITE_DECISION"))
        require(type(value) is dict, "MAW_DECISION_SCHEMA")
        if value.get("nonce") != nonce or value.get("operation") != operation:
            continue
        require(value.get("decision") != "REVOKE", "MAW_OWNER_DECISION_REVOKED")
        matches.append((c, value))
    current = []
    for c, v in matches:
        require(direct(c["id"]) == c, "MAW_ORIGINAL_COMMENT_CHANGED_DURING_READBACK")
        require(c["created_at"] == c["updated_at"], "MAW_DECISION_EDITED_EXPIRED_OR_FUTURE")
        issued, expires = utc(c["created_at"]), utc(v["expires"])
        require(issued <= now and issued < expires <= issued + 7200, "MAW_DECISION_EDITED_EXPIRED_OR_FUTURE")
        if now < expires:
            current.append((c, v, expires))
    require(len(current) <= 1, "MAW_DUPLICATE_ACTIVE_OWNER_DECISIONS")
    require(len(current) == 1, "MAW_EXACT_CURRENT_OWNER_DECISION_REQUIRED")
    c, v, expires = current[0]
    require(set(v) == set("decision operation repository policy_sha256 base operand_sha256 nonce owner_session_sha256 expires reason".split())
            and v["decision"] == "ACCEPT" and v["repository"] == l1.REPO
            and v["policy_sha256"] == POLICY and v["base"] == base
            and v["operand_sha256"] == operand and v["owner_session_sha256"] == session_sha256
            and re.fullmatch(r"[a-f0-9]{64}", operand) and re.fullmatch(r"[a-f0-9]{64}", nonce)
            and re.fullmatch(r"[a-f0-9]{64}", session_sha256)
            and type(v["reason"]) is str and 16 <= len(v["reason"]) <= 2000,
            "MAW_EXACT_DECISION_SCOPE_CHANGED")
    # The service assigns issuance. Requiring a human to predict the exact
    # server creation second would make a genuine unedited decision unusable.
    require(utc(c["created_at"]) <= now < expires, "MAW_DECISION_EDITED_EXPIRED_OR_FUTURE")
    return dict(state="VERIFIED", reason="ORIGINAL_AUTHENTICATED_EXACT_OWNER_DECISION",
                operation=operation, operand_sha256=operand, owner_comment_id=c["id"],
                original_sha256=sha(encode(c)), nonce=nonce, expires=expires,
                owner_session_sha256=session_sha256, independent_peer_review=False)


def source_operand(candidate, plan, *, protection, anchor, session, nonce, executors, trusted, changed_paths):
    require(l1.promotion_plan(candidate) == plan and protection["state"] == "VERIFIED",
            "MAW_PREPUBLICATION_SOURCE_OR_PROTECTION")
    require(set(executors) == set(EXECUTORS) and set(trusted) == set(TRUSTED)
            and all(type(v) is str and l1.HEX64.fullmatch(v) for v in (*executors.values(), *trusted.values())),
            "MAW_PREPUBLICATION_EXECUTOR_OR_TRUST_PINS")
    require(type(changed_paths) is list and 0 < len(changed_paths) <= 1000
            and changed_paths == sorted(set(changed_paths))
            and all(type(n) is str and l1.PATH.fullmatch(n) for n in changed_paths), "MAW_EXACT_CHANGED_PATH_ALLOWLIST_REQUIRED")
    return dict(schema_version=1, repository=l1.REPO, task=candidate["task"], base=candidate["base"],
                prior_head=candidate["prior_head"], existing_pr=candidate["pr"], branch=plan["branch"],
                head=plan["head"], tree=plan["tree"], candidate_sha256=plan["candidate_sha256"],
                source_sha256=candidate["source_sha256"], patch_sha256=candidate["patch_sha256"],
                qa_result_sha256=candidate["qa_result_sha256"], protection_sha256=protection["original_sha256"],
                anchor=anchor, owner_session_sha256=sha(encode(session)), nonce=nonce,
                executors=executors, protected_verifiers=trusted,
                changed_paths=changed_paths,
                scope="EXACT_TECHNICAL_SOURCE_ACCEPTANCE_EXECUTOR_AND_PR_PUBLICATION_ONLY",
                standing_grant=False, merge_authorized=False, runtime_authorized=False)


class Journal:
    """Immutable causal chain; intents are permanent, repeated holds coalesce."""
    def __init__(self, root, identity):
        self.root, self.identity = regular(Path(root), directory=True), identity
        self.rows = []
        for p in self.root.glob("*.lifecycle.json"):
            raw = regular(p).read_bytes()
            require(p.name == sha(raw) + ".lifecycle.json", "MAW_JOURNAL_BYTES_CHANGED")
            self.rows.append(read_record(p))
        require(len(self.rows) <= 512, "MAW_JOURNAL_BOUND")
        self.rows.sort(key=lambda r: r["sequence"])
        for i, r in enumerate(self.rows):
            require(r["sequence"] == i and r["identity"] == identity
                    and r["parent"] == (sha(encode(self.rows[i-1])) if i else None),
                    "MAW_JOURNAL_FORK_OR_WRONG_CANDIDATE")

    def append(self, stage, state, evidence):
        prior = next((r for r in reversed(self.rows) if r["stage"] == stage), None)
        if prior and (prior["state"], prior["evidence"]) == (state, evidence):
            return sha(encode(prior))
        require(len(self.rows) < 512, "MAW_JOURNAL_BOUND")
        r = dict(identity=self.identity, sequence=len(self.rows),
                 parent=sha(encode(self.rows[-1])) if self.rows else None,
                 stage=stage, state=state, evidence=evidence)
        raw = encode(r)
        write_once(self.root / (sha(raw) + ".lifecycle.json"), raw)
        self.rows.append(r)
        return sha(raw)

    def intent(self, stage):
        rows = [r for r in self.rows if r["stage"] == stage and r["state"] == "INTENT"]
        require(len(rows) <= 1, "MAW_DUPLICATE_ORIGINAL_INTENT")
        return rows[0] if rows else None


class Lifecycle:
    """Real native entry uses these ports; no dynamic command from input data."""
    def __init__(self, root, candidate, ports):
        require(lookup_mechanism(KIND, SIGNATURE) == MECHANISM, "MAW_LIFECYCLE_NOT_REGISTERED")
        self.c, self.p, self.ports = candidate, l1.promotion_plan(candidate), ports
        self.root = regular(Path(root), directory=True)

    def finish(self, journal, stage, value):
        pin = journal.append(stage, value["state"], value)
        return dict(value, stage=stage, checkpoint_sha256=pin, mock_effects=self.ports.mock_effects,
                    candidate_sha256=self.p["candidate_sha256"], provider_calls=0,
                    owner_refreshed=False, cycle_closed=False)

    def run(self, *, until=None):
        from .development_conditional_codex_supervisor_v1 import lock
        with lock(self.root):
            j = Journal(self.root, self.p["candidate_sha256"])
            try:
                proof = self.ports.verify_candidate(self.c, self.p)
                if proof["state"] != "VERIFIED": return self.finish(j, "INDEPENDENT_QA", proof)
                proof = self.ports.reconcile_prior(self.c, self.p)
                if proof["state"] != "VERIFIED": return self.finish(j, "RECONCILE", proof)
                merged = getattr(self.ports, "reconciled_merge", lambda: False)()
                operand = (self.ports.cached_operand if merged else self.ports.operand(self.c, self.p))
                j.append("SOURCE_OPERAND", "VERIFIED", operand)
                if self.c["pr"] is None and not merged:
                    remote = self.ports.publication(self.c, self.p)
                    for stage, done, effect in (
                        ("CREATE_BRANCH", "branch_verified", self.ports.create_branch),
                        ("CREATE_PR", "pr_verified", self.ports.create_pr),
                    ):
                        if remote[done]:
                            j.append(stage, "VERIFIED", remote)
                            continue
                        if j.intent(stage):
                            return self.finish(j, stage, l1.row("UNCERTAIN_EFFECT",
                                "ORIGINAL_" + stage + "_OUTCOME_UNCERTAIN_NO_REPLAY",
                                next_action="Reconcile the exact original remote intent; do not repeat the mutation."))
                        authority = self.ports.source_authority(operand, apply=True)
                        if authority["state"] != "VERIFIED":
                            return self.finish(j, "SOURCE_ACCEPTANCE", authority)
                        require(self.ports.operand(self.c, self.p) == operand, "MAW_OPERAND_CHANGED_BEFORE_EFFECT")
                        j.append(stage, "INTENT", dict(operand=operand, authority=authority))
                        try:
                            effect(self.c, self.p, operand, j)
                        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                            j.append(stage, "UNCERTAIN_EFFECT", dict(error_class=type(exc).__name__, reason=str(exc)[:1000]))
                        remote = self.ports.publication(self.c, self.p)
                        if not remote[done]:
                            return self.finish(j, stage, l1.row("UNCERTAIN_EFFECT",
                                "ORIGINAL_" + stage + "_OUTCOME_UNCERTAIN_NO_REPLAY",
                                next_action="Reconcile original remote evidence; an absent ref or PR is not permission to replay."))
                        j.append(stage, "VERIFIED", remote)
                # Reuse the independently tested L1 CI/review/protected-merge
                # implementation after publication. Its journal is separate.
                integration = self.root / "integration"
                integration.mkdir(exist_ok=True)
                return l1.Integration(integration, self.c, self.ports).run(until=until)
            except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as exc:
                if isinstance(exc, subprocess.SubprocessError):
                    return self.finish(j, "RECONCILE", l1.row("UNCERTAIN_EFFECT", "REMOTE_READ_UNCERTAIN_NO_REPLAY",
                        status="HELD", error_class=type(exc).__name__, detail=str(exc)[:1000],
                        next_action="Read original remote evidence after the transport failure; preserve every intent and existing decision. Never replay an uncertain mutation."))
                reason = str(exc)
                action = ("An independent native QA controller runs and verifies the new exact source; preserve the old candidate and its QA." if "QA" in reason else
                          "Recompose an isolated candidate from current protected main and obtain new independent QA; preserve this lane." if "BASE" in reason or "MAIN" in reason else
                          "Independent controller verifies the original full server protection readback; no rule changes or new source decision are authorized." if "PROTECTION" in reason else
                          "Independent controller reconciles the original remote claim and immutable publication intent; do not request an identical decision or replay." if any(k in reason for k in ("CLAIM", "INTENT", "CONFLICT", "LINK_CHANGED", "UNCERTAIN")) else
                          "Recover the original immutable operand and session journal; a changed PC/session requires a separate genuinely accepted lane." if "SESSION" in reason or "OPERAND" in reason else
                          "A separately reviewed trust-root integration is required; this candidate cannot replace its own protected verifier." if "VERIFIER" in reason else
                          "Independent ordinary HP owner verifies this new operand and supplies its one exact external decision; author evidence and old approval cannot authorize it.")
                return self.finish(j, "SOURCE_ACCEPTANCE", held(str(exc),
                    action))


def recover(lifecycle):
    return lifecycle.run()
