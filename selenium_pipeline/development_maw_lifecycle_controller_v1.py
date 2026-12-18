"""Fixed headless MAW owner ports. Inspection by default; no authority issuance.

Bootstrap admission comes from independent native QA, unchanged protected-base
verifiers and an ORIGINAL explicit owner source/executor decision under the
separately adopted MAW policy. Candidate flags/policy never admit themselves.
"""
from contextlib import ExitStack
from datetime import datetime, timezone
import json
from pathlib import Path
import secrets
import subprocess
import time

from . import development_maw_authorization_lifecycle_v1 as auth
from . import development_hp_integration_controller_v1 as native
from . import development_hp_protected_integration_v1 as l1
from .development_hp_qa_process_v1 import encode, regular, read_record, sha, write_once
from .development_five_gates_v1 import require


class HeadlessAuthority(native.NativeAuthority):
    def __init__(self, ports, apply):
        super().__init__(apply)
        self.ports = ports

    def confirm(self, operation, binding):
        require(operation in ("SOURCE_REVIEW", "PROMOTE_TESTED_SOURCE"), "MAW_HEADLESS_EXACT_OPERATION_REQUIRED")
        require(binding == (self.ports.plan["candidate_sha256"] if operation == "SOURCE_REVIEW"
                            else sha(encode(self.ports.plan))), "MAW_HEADLESS_BINDING_CHANGED")
        return self.ports.source_authority(self.ports.operand(self.ports.c, self.ports.plan),
                                           apply=operation != "SOURCE_REVIEW")


class NativeLifecyclePorts(native.NativePorts):
    def __init__(self, repo, request, frozen, root, *, candidate, anchor_issue, apply=False, successor=None):
        super().__init__(repo, request, frozen, root, apply=apply, successor=successor)
        require(type(anchor_issue) is int and anchor_issue > 0, "MAW_EXISTING_ISSUE_ANCHOR_REQUIRED")
        self.c, self.plan, self.anchor_issue = candidate, l1.promotion_plan(candidate), anchor_issue
        self.lifecycle_root = self.root.parent
        self.authority = HeadlessAuthority(self, apply)
        self.cached_operand = None

    def session(self):
        owner = self.authority.owner()  # Actual ordinary token; no impersonation.
        # Kernel boot GUID + logon identity discriminate restart/session. The
        # already-validated raw boot-time sample is clock-biased on this HP;
        # it is not a new authorization identity after an NTP adjustment.
        return {**{k: owner[k] for k in ("machine", "profile", "sid", "session_id", "authentication_id")},
                "boot": {k: owner["boot"][k] for k in ("boot_id", "firmware", "method")}}

    def custody(self):
        """Retain original owner/path locks during each actual mutation."""
        from . import development_windows_owner_evidence_v1 as owner_native
        stack, owner = ExitStack(), self.authority.owner()
        try:
            for path in (self.lifecycle_root, self.root, Path(self.request["state_root"]),
                         Path(self.request["state_root"]) / self.request["task"]):
                stack.enter_context(owner_native.locked_path(path, owner["sid"], directory=True))
            return stack
        except BaseException:
            stack.close()
            raise

    def protected_verifiers(self):
        pins = {}
        for name in auth.TRUSTED:
            original = native._git(self.repo, "show", self.c["base"] + ":" + name)
            require(original == regular(self.repo / name).read_bytes(), "MAW_CANDIDATE_CANNOT_REPLACE_ITS_VERIFIER:" + name)
            pins[name] = sha(original)
        return pins

    def adoption(self):
        from .development_maw_exact_owner_evidence_v1 import statement
        adopted = native.github(native.PREFIX + "pulls/774")
        require(adopted["merged"] is True and adopted["head"]["sha"] == "7b08f125049969b74a3ca58af503b8cf277552bf"
                and adopted["merge_commit_sha"] == "8748fc1ec3d32872e6d68482654db2c3b84f4a6a",
                "MAW_ORIGINAL_ADOPTION_RELEASE_CHANGED")
        comments = self.owner_comments(774)
        original = [v for v in comments if v["id"] == 7737649650]
        require(len(original) == 1, "MAW_ORIGINAL_POLICY_ADOPTION_MISSING")
        c = original[0]
        require(c["user"]["id"] == auth.OWNER_ID and c["user"]["login"] == "tlyoon" and c["user"]["type"] == "User"
                and c["created_at"] == c["updated_at"] == "2026-12-15T14:06:27Z"
                and c["body"].replace("\r\n", "\n").strip() == statement(774,
                    "7b08f125049969b74a3ca58af503b8cf277552bf", "15f1eabffb96838c8bdb00dc6d6335db2bc940f8cd22f1ff439bb51f639d8111"),
                "MAW_ORIGINAL_POLICY_ADOPTION_CHANGED")
        require(not any(v["user"]["id"] == auth.OWNER_ID and
                v["body"].splitlines()[:1] == ["MAW_OWNER_POLICY_REVOKE_V1"] for v in comments), "MAW_OWNER_POLICY_REVOKED")
        require(sha(regular(self.repo / "development_specs/maw_owner_technical_integration_v1.json").read_bytes()) == auth.POLICY,
                "MAW_CANDIDATE_POLICY_CANNOT_SELF_ADOPT")
        policy = read_record(self.repo / "development_specs/maw_owner_technical_integration_v1.json")
        require(sha(regular(Path("G:/My Drive/Projects/working_codes/7auto_cont_dev_prompt_v7.1.md")).read_bytes())
                == policy["contract_sha256"]["master"], "MAW_ORIGINAL_MASTER_CONTRACT_CHANGED")

    def operand(self, c, p):
        require(c == self.c and p == self.plan, "MAW_NATIVE_CANDIDATE_CHANGED")
        branch = native.github(native.PREFIX + "branches/main")
        require(branch["protected"] is True and branch["commit"]["sha"] == c["base"], "MAW_FRESH_PROTECTED_BASE_REQUIRED")
        protected = self.protected_verifiers()
        self.adoption()
        issue = native.github(native.PREFIX + "issues/" + str(self.anchor_issue))
        anchor = {k: issue[k] for k in ("number", "node_id", "url")}
        session = self.session()
        nonce_path = self.lifecycle_root / "nonce.json"
        if not nonce_path.exists():
            write_once(nonce_path, encode({"nonce": secrets.token_hex(32), "candidate": p["candidate_sha256"]}))
        original = read_record(nonce_path)
        require(original["candidate"] == p["candidate_sha256"] and l1.HEX64.fullmatch(original["nonce"]), "MAW_NONCE_CANDIDATE_CHANGED")
        executors = {name: sha(regular(self.repo / name).read_bytes()) for name in auth.EXECUTORS}
        require(all(self.frozen["files"].get(name) == pin for name, pin in executors.items()), "MAW_EXECUTOR_NOT_IN_NEW_INDEPENDENT_QA")
        base = native.base_entries(self.repo, c["base"])
        changed = sorted(n for n in set(base) | set(c["entries"]) if base.get(n) !=
                         (None if n not in c["entries"] else (c["entries"][n]["mode"], c["entries"][n]["blob"])))
        value = auth.source_operand(c, p, protection=self.protection(c, p), anchor=anchor,
                                    session=session, nonce=original["nonce"], executors=executors, trusted=protected, changed_paths=changed)
        previous = [r["evidence"] for r in auth.Journal(self.lifecycle_root, p["candidate_sha256"]).rows if r["stage"] == "SOURCE_OPERAND"]
        require(not previous or all(old == value for old in previous), "MAW_ORIGINAL_OPERAND_OR_SESSION_CHANGED_NEW_LANE_REQUIRED")
        path = self.lifecycle_root / (sha(encode(value)) + ".source-operand.json")
        if not path.exists(): write_once(path, encode(value))
        self.cached_operand = value
        return value

    def standing_decision(self, operand, operation, repo, actor):
        """Only an already protected verifier can consume a standing grant."""
        from . import development_maw_standing_maintenance_v1 as standing
        from .recovery_registry import lookup_mechanism
        require(lookup_mechanism(standing.KIND, standing.SIGNATURE) == standing.MECHANISM,
                "MAW_STANDING_RECOVERY_NOT_REGISTERED")
        paths = operand["changed_paths"]
        original = native.base_entries(self.repo, self.c["base"])
        paths, lines = standing.delta(entries=self.c["entries"], original=original, paths=paths,
            old_bytes=lambda n: native._git(self.repo, "show", self.c["base"] + ":" + n),
            new_bytes=lambda n: regular(self.repo / n).read_bytes())
        # No candidate can replace any authority consumer it is relying on.
        names = set(auth.EXECUTORS) | set(auth.TRUSTED) | {
            "selenium_pipeline/development_maw_standing_maintenance_v1.py",
            "development_specs/maw_owner_technical_integration_v1.json",
            "development_specs/maw_owner_delegated_machine_review_v1.json"}
        pins = {}
        for name in sorted(names):
            raw = native._git(self.repo, "show", self.c["base"] + ":" + name)
            require(raw == regular(self.repo / name).read_bytes(), "MAW_STANDING_EXECUTOR_NOT_PROTECTED")
            pins[name] = sha(raw)
        qa = self.verify_candidate(self.c, self.plan)
        require(qa["state"] == "VERIFIED" and qa["qa_sha256"] == self.c["qa_result_sha256"],
                "MAW_STANDING_ORIGINAL_QA_REQUIRED")
        require(self.reconcile_prior(self.c, self.plan)["state"] == "VERIFIED",
                "MAW_STANDING_QA_CLAIM_AND_TERMINAL_REQUIRED")
        machine_review = None
        self.machine_review_hold = None
        try:
            require(pins["development_specs/maw_owner_delegated_machine_review_v1.json"] == standing.MACHINE_POLICY,
                    "MAW_MACHINE_POLICY_NOT_PROTECTED")
            require(set(paths) <= set(self.request["tests"]), "MAW_MACHINE_REVIEW_CHANGED_TEST_NOT_EXECUTED")
            diff_review = standing.append_only_test_review(paths,
                old_bytes=lambda n: native._git(self.repo, "show", self.c["base"] + ":" + n),
                new_bytes=lambda n: regular(self.repo / n).read_bytes())
            machine_review = dict(status="VERIFIED_NATIVE_TECHNICAL_REVIEW", checked_paths=paths,
                                  qa_sha256=qa["qa_sha256"], diff_review_sha256=sha(encode(diff_review)))
            if operation == "PROTECTED_MERGE":
                ci = self.exact_ci(self.c, self.plan)
                require(ci["state"] == "VERIFIED" and ci["proof"]["head_sha"] == self.plan["head"]
                        and ci["proof"]["base_sha"] == self.c["base"], "MAW_MACHINE_REVIEW_CURRENT_CI_REQUIRED")
                machine_review["ci_sha256"] = sha(encode(ci))
        except (ValueError, SyntaxError, KeyError, TypeError) as exc:
            # An explicit old reviewer-endorsed grant remains a distinct route.
            # A machine grant cannot use a missing or failed machine review.
            machine_review = None
            self.machine_review_hold = str(exc)
        anchor = native.github(native.PREFIX + "issues/" + str(standing.ISSUE))
        self.standing_operand = dict(anchor_issue=standing.ISSUE,
            policy_sha256=standing.MACHINE_POLICY, legacy_policy_sha256=standing.POLICY,
            protected_sha256=sha(encode(pins)), machine_review_hold=getattr(self, "machine_review_hold", None),
            candidate_paths=paths, changed_lines=lines, max_days=30, max_files=8,
            max_changed_lines=400, authorization_issued=False)
        proof = standing.verify(comments=self.owner_comments(standing.ISSUE),
            direct=lambda cid: native.github(native.PREFIX + "issues/comments/" + str(cid)),
            permission=lambda login: native.github(native.PREFIX + "collaborators/" + login + "/permission")["permission"],
            repository=repo, actor=actor, anchor=anchor, now=int(time.time()), operation=operation,
            operand_sha256=sha(encode(operand)), paths=paths, changed_lines=lines,
            protected_sha256=sha(encode(pins)), machine_review=machine_review)
        return proof

    def decision(self, operand, operation, *, apply):
        if apply and not self.authority.apply:
            return auth.held("EXPLICIT_INDEPENDENT_OWNER_EXECUTION_REQUIRED",
                "The independent ordinary owner runs the reviewed entrypoint with explicit apply after authentic source acceptance.", operand_sha256=sha(encode(operand)))
        try:
            self.session()
            self.protected_verifiers()
            self.adoption()
            repo = json.loads(native.output(["gh", "api", "--method", "GET", "repos/" + l1.REPO]))
            actor = json.loads(native.output(["gh", "api", "--method", "GET", "user"]))
            anchor = operand["anchor"]
            try:
                proof = auth.verify_decision(comments=self.owner_comments(anchor["number"]),
                    direct=lambda cid: native.github(native.PREFIX + "issues/comments/" + str(cid)),
                    repository=repo, actor=actor, anchor=anchor, operand=sha(encode(operand)),
                    nonce=operand["nonce"], session_sha256=sha(encode(self.session())),
                    operation=operation, base=self.c["base"], now=int(time.time()))
            except ValueError as exc:
                # Never use a standing route to bypass revocation, duplicate,
                # stale scope, or a failed authenticated exact decision.
                if str(exc) != "MAW_EXACT_CURRENT_OWNER_DECISION_REQUIRED":
                    raise
                from . import development_maw_standing_maintenance_v1 as standing
                if not all(standing.allowed_path(n) for n in operand["changed_paths"]):
                    raise
                proof = self.standing_decision(operand, operation, repo, actor)
            # Source proposal alone cannot admit an executor. This external
            # account decision explicitly binds every executor byte + original QA.
            require(operand["owner_session_sha256"] == sha(encode(self.session())), "MAW_OWNER_SESSION_CHANGED")
            return proof
        except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            reason = str(exc)
            action = ("Use the existing ordinary HP owner context and authenticated tlyoon account to consume the already supplied decision; do not create another decision or change credentials."
                      if "AUTHENTIC_OWNER_ID" in reason or "PORTABLE_" in reason or "ORDINARY_HP_OWNER" in reason else
                      "Read the original service comment again after the readback race; preserve the existing decision and never repeat an uncertain effect."
                      if "CHANGED_DURING_READBACK" in reason or "UNCERTAIN" in reason or isinstance(exc, subprocess.SubprocessError) else
                      "Independent owner/controller reconciles the duplicate active decisions; do not add a third decision or replay an effect."
                      if "DUPLICATE_ACTIVE_OWNER" in reason else
                      "Restore the original protected verifier and independently accepted source; a new comment cannot admit a candidate-modified verifier."
                      if "CANNOT_REPLACE" in reason else
                      f"Owner tlyoon supplies one unedited {operation} decision on issue #{operand['anchor']['number']} for operand {sha(encode(operand))}; no old chat or local approval file substitutes.")
            if reason.startswith("MAW_STANDING_"):
                action = ("Use the existing exact decision for this candidate, or provision one genuine "
                          "bounded owner grant under the protected machine-review policy on the fixed governance issue. "
                          "Do not issue an approval as the source author. Reconcile existing service records; no replay.")
                return auth.held(reason, action, operand_sha256=sha(encode(operand)),
                                 standing_operand=getattr(self, "standing_operand", None))
            return auth.held(reason, action,
                             operand_sha256=sha(encode(operand)))

    def source_authority(self, operand, *, apply):
        from . import development_maw_automatic_source_publication_v1 as auto
        from .recovery_registry import lookup_mechanism
        # Distinguish undeployed policy from verification failure. No fallback
        # after an active policy fails its checks.
        try:
            protected = native._git(self.repo, "ls-tree", self.c["base"], "--", auto.POLICY_PATH)
            if not protected.strip():
                return self.decision(operand, "SOURCE_ACCEPT_AND_PUBLISH", apply=apply)
            if apply and not self.authority.apply:
                return auth.held("MAW_AUTOMATIC_SOURCE_INSPECTION_ONLY",
                    "Run the normal independent controller in its enabled execution mode; no new owner decision is required.")
            require(lookup_mechanism(auto.KIND, auto.SIGNATURE) == auto.MECHANISM,
                    "MAW_AUTOMATIC_SOURCE_RECOVERY_NOT_REGISTERED")
            require(self.operand(self.c, self.plan) == operand, "MAW_AUTOMATIC_SOURCE_OPERAND_CHANGED")
            consumers = {n: (native._git(self.repo, "show", self.c["base"] + ":" + n),
                             regular(self.repo / n).read_bytes()) for n in auto.EFFECT_CONSUMERS}
            repo = json.loads(native.output(["gh", "api", "--method", "GET", "repos/" + l1.REPO]))
            actor = json.loads(native.output(["gh", "api", "--method", "GET", "user"]))
            return auto.verify(operand=operand, candidate=self.c, plan=self.plan,
                protected_policy=native._git(self.repo, "show", self.c["base"] + ":" + auto.POLICY_PATH),
                local_policy=regular(self.repo / auto.POLICY_PATH).read_bytes(), consumers=consumers,
                qa=self.verify_candidate(self.c, self.plan), custody=self.reconcile_prior(self.c, self.plan),
                repository=repo, actor=actor, owner_id=auth.OWNER_ID,
                protection=self.protection(self.c, self.plan), session_sha256=sha(encode(self.session())))
        except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            return auth.held(str(exc), "Reconcile the protected source policy and original independent evidence; no effect or new approval.",
                             operand_sha256=sha(encode(operand)))

    def claim(self, operand):
        who = "MicroGen Verified Integration <microgen-integration@users.noreply.github.com> " + str(self.c["commit_time"]) + " +0000"
        raw = (f"tree {self.plan['tree']}\nparent {self.c['base']}\nauthor {who}\ncommitter {who}\n\n"
               f"MAW exact integration claim\nOperand-SHA256: {sha(encode(operand))}\n").encode()
        return l1.git_oid("commit", raw), raw

    def publication(self, c, p):
        if self.cached_operand is None:
            old = [r for r in auth.Journal(self.lifecycle_root, p["candidate_sha256"]).rows if r["stage"] == "SOURCE_OPERAND"]
            require(old, "MAW_ORIGINAL_SOURCE_OPERAND_REQUIRED")
            self.cached_operand = old[-1]["evidence"]
        claim, _ = self.claim(self.cached_operand)
        refs = native._git(self.repo, "ls-remote", "origin", "refs/heads/" + c["branch"],
                           "refs/heads/microgen-integration-claims/" + c["task"]).decode().splitlines()
        found = dict((line.split()[1], line.split()[0]) for line in refs)
        branch = found.get("refs/heads/" + c["branch"])
        claimed = found.get("refs/heads/microgen-integration-claims/" + c["task"])
        require(branch in (None, p["head"]) and claimed in (None, claim), "MAW_REMOTE_BRANCH_OR_GLOBAL_CLAIM_CONFLICT")
        require((branch is None) == (claimed is None), "MAW_ATOMIC_PUBLICATION_INCOMPLETE")
        if claimed:
            intent = auth.Journal(self.lifecycle_root, p["candidate_sha256"]).intent("CREATE_BRANCH")
            require(intent is not None and intent["evidence"]["operand"] == self.cached_operand,
                    "MAW_REMOTE_CLAIM_WITHOUT_ORIGINAL_LOCAL_INTENT")
            commit = native.github(native.PREFIX + "git/commits/" + p["head"])
            require(commit["sha"] == p["head"] and commit["tree"]["sha"] == p["tree"]
                    and [x["sha"] for x in commit["parents"]] == [c["base"]], "MAW_REMOTE_RAW_TREE_OR_PARENT_CHANGED")
        pulls = []
        for page in range(1, 11):
            batch = native.github(native.PREFIX + "pulls?state=all&head=tlyoon:" + c["branch"] + "&per_page=100&page=" + str(page))
            require(type(batch) is list and len(batch) <= 100, "MAW_PR_DISCOVERY_INCOMPLETE")
            pulls.extend(batch)
            if len(batch) < 100: break
        else: raise ValueError("MAW_PR_DISCOVERY_INCOMPLETE")
        require(len(pulls) <= 1, "MAW_DUPLICATE_PUBLICATION_PRS")
        if pulls:
            pull = native.github(native.PREFIX + "pulls/" + str(pulls[0]["number"]))
            require(type(pull["number"]) is int and pull["number"] == pulls[0]["number"]
                    and type(pull["node_id"]) is str and pull["node_id"]
                    and pull["url"] == f"https://api.github.com/repos/{l1.REPO}/pulls/{pull['number']}"
                    and pull["user"]["id"] == auth.OWNER_ID and pull["user"]["login"] == "tlyoon"
                    and branch == p["head"] and pull["head"]["sha"] == p["head"]
                    and pull["head"]["ref"] == c["branch"] and pull["base"]["sha"] == c["base"]
                    and pull["base"]["ref"] == "main" and not pull["draft"]
                    and pull["head"]["repo"]["full_name"] == pull["base"]["repo"]["full_name"] == l1.REPO
                    and (pull["state"] == "open" or pull["merged"] is True), "MAW_PUBLISHED_PR_IDENTITY_CHANGED")
            require(auth.Journal(self.lifecycle_root, p["candidate_sha256"]).intent("CREATE_PR") is not None,
                    "MAW_PR_WITHOUT_ORIGINAL_CREATE_INTENT")
        else: pull = None
        self.number = pull["number"] if pull else None
        if pull:
            link = self.lifecycle_root / "pr-link.json"
            value = dict(pr=self.number, node_id=pull["node_id"], url=pull["url"],
                         candidate_sha256=p["candidate_sha256"], head=p["head"])
            if not link.exists(): write_once(link, encode(value))
            require(read_record(link) == value, "MAW_ORIGINAL_PR_LINK_CHANGED")
        return dict(branch_verified=branch == p["head"], pr_verified=pull is not None,
                    pr=self.number, head=branch, claim=claimed)

    def reconciled_merge(self):
        if not list(self.lifecycle_root.glob("*.lifecycle.json")): return False
        if self.c["pr"] is None:
            current = self.publication(self.c, self.plan)
            if not current["pr_verified"]: return False
        number = self.resolved(self.c)["pr"]
        pull = native.github(native.PREFIX + f"pulls/{number}")
        return pull.get("merged") is True and pull["head"]["sha"] == self.plan["head"]

    def write_objects(self, c, p):
        for name, item in c["entries"].items():
            raw = regular(self.repo / name).read_bytes()
            require(sha(raw) == item["sha256"] and l1.git_oid("blob", raw) == item["blob"], "MAW_RAW_BLOB_DRIFT")
            require(native._git(self.repo, "hash-object", "-w", "--stdin", data=raw).decode().strip() == item["blob"], "MAW_WRITTEN_BLOB_DRIFT")
        tree, objects = l1.tree_objects(c["entries"])
        require(tree == p["tree"], "MAW_RAW_TREE_DRIFT")
        claim, raw = self.claim(self.cached_operand)
        for kind, oid, data in [("tree", oid, data) for oid, data in objects] + [
                ("commit", p["head"], p["commit_raw"].encode()), ("commit", claim, raw)]:
            require(native._git(self.repo, "hash-object", "-w", "-t", kind, "--stdin", data=data).decode().strip() == oid, "MAW_WRITTEN_OBJECT_DRIFT")

    def create_branch(self, c, p, operand, journal):
        from scripts.verified_git_integration_v1 import push_new_frozen_with_claim
        with self.custody():
            require(self.source_authority(operand, apply=True)["state"] == "VERIFIED"
                    and self.operand(c, p) == operand, "MAW_SOURCE_ACCEPTANCE_CHANGED")
            require(self.verify_candidate(c, p)["state"] == "VERIFIED" and self.reconcile_prior(c, p)["state"] == "VERIFIED",
                    "MAW_PUBLICATION_ORIGINAL_QA_OR_CUSTODY_CHANGED")
            require(not self.publication(c, p)["branch_verified"] and journal.intent("CREATE_BRANCH"), "MAW_PUBLICATION_ALREADY_ATTEMPTED")
            self.write_objects(c, p)
            require(self.operand(c, p) == operand and self.source_authority(operand, apply=True)["state"] == "VERIFIED", "MAW_FINAL_PUBLICATION_AUTHORITY_CHANGED")
            push_new_frozen_with_claim(self.repo, self.lifecycle_root / "publication.json", c["branch"], c["base"],
                                       p["head"], c["task"], self.claim(operand)[0])

    def create_pr(self, c, p, operand, journal):
        with self.custody():
            require(self.source_authority(operand, apply=True)["state"] == "VERIFIED"
                    and self.operand(c, p) == operand, "MAW_PR_ACCEPTANCE_CHANGED")
            require(self.verify_candidate(c, p)["state"] == "VERIFIED" and self.reconcile_prior(c, p)["state"] == "VERIFIED",
                    "MAW_PR_ORIGINAL_QA_OR_CUSTODY_CHANGED")
            current = self.publication(c, p)
            require(current["branch_verified"] and not current["pr_verified"] and journal.intent("CREATE_PR"), "MAW_PR_CREATION_OPERAND_CHANGED")
            # Exact body is data, not a fabricated owner decision or QA receipt.
            body = dict(title="Repair MAW authorization lifecycle and passive quota notifications", head=c["branch"], base="main",
                body=f"Exact independently tested technical source. Source SHA256: {c['source_sha256']}. "
                     f"Original native QA SHA256: {c['qa_result_sha256']}. Publication operand SHA256: {sha(encode(operand))}. "
                     "Separate independent review, original Windows CI and protected release remain required.", draft=False)
            native.output(["gh", "api", "--method", "POST", native.PREFIX + "pulls", "--input", "-"], data=encode(body))

    def resolved(self, c):
        if c["pr"] is not None: return c
        require(getattr(self, "number", None) is not None, "MAW_PUBLISHED_PR_LINK_REQUIRED")
        return dict(c, pr=self.number)

    def snapshot(self, c, p):
        if c["pr"] is None:
            require(self.publication(c, p)["pr_verified"], "MAW_PR_NOT_PUBLISHED")
        return super().snapshot(self.resolved(c), p)

    def verify_published(self, c, p, snap):
        return super().verify_published(self.resolved(c), p, snap)

    def exact_ci(self, c, p):
        return super().exact_ci(self.resolved(c), p)

    def owner_review_packet(self, c, p, ci):
        # build_packet retains the original prepublication candidate and binds
        # the independently discovered PR number separately from commit bytes.
        from .development_maw_owner_release_packet_v1 import build_packet
        number = self.resolved(c)["pr"]
        self.verify_published(c, p, self.snapshot(c, p))
        files = []
        for page in range(1, 12):
            batch = native.github(native.PREFIX + f"pulls/{number}/files?per_page=100&page={page}")
            require(type(batch) is list and len(batch) <= 100, "MAW_PACKET_FILE_PAGE_INVALID")
            files.extend(batch)
            require(len(files) <= 1000, "MAW_PACKET_FILE_LIMIT")
            if len(batch) < 100: break
        else: raise ValueError("MAW_PACKET_FILES_INCOMPLETE")
        packet = build_packet(c, p, ci, self.protection(c, p), native.base_entries(self.repo, c["base"]),
            native.github(native.PREFIX + f"pulls/{number}"), native.github(native.PREFIX + "git/commits/" + p["head"]), files,
            include_owner_statement=False)
        # No generated owner statement is emitted by this lifecycle path.
        packet.pop("owner_statement", None)
        return packet

    def release_operand(self, c, p, ci):
        source = self.operand(c, p)
        return dict(source, scope="EXACT_PROTECTED_TECHNICAL_MERGE_ONLY",
                    release=self.owner_review_packet(c, p, ci), merge_authorized=False)

    def merge_review(self, c, p, ci):
        number = self.resolved(c)["pr"]
        reviews = []
        for page in range(1, 11):
            batch = native.github(native.PREFIX + f"pulls/{number}/reviews?per_page=100&page={page}")
            require(type(batch) is list and len(batch) <= 100, "MAW_REVIEW_PAGE_INVALID")
            reviews.extend(batch)
            if len(batch) < 100: break
        else: raise ValueError("MAW_REVIEWS_INCOMPLETE")
        snap = self.snapshot(c, p)
        require(snap["head"] == p["head"] and snap["base"] == snap["main"] == c["base"], "MAW_REVIEW_SOURCE_DRIFT")
        peer = l1.peer_review(reviews, head=p["head"], author=snap["author"],
            permission=lambda login: native.github(native.PREFIX + "collaborators/" + login + "/permission")["permission"])
        if peer["state"] == "VERIFIED" or peer["reason"] != "EXACT_HEAD_INDEPENDENT_GITHUB_PEER_REQUIRED": return peer
        operand = self.release_operand(c, p, ci)
        owner = self.decision(operand, "PROTECTED_MERGE", apply=False)
        return dict(owner, route=owner.get("route", "OWNER_EXACT_HEAD"), independent_peer_review=False, release_operand=operand)

    def authorize(self, operation, c, p):
        if operation != "PROTECTED_MERGE": return super().authorize(operation, c, p)
        ci = self.exact_ci(c, p)
        require(ci["state"] == "VERIFIED", "MAW_ORIGINAL_CI_REQUIRED_FOR_MERGE_AUTHORITY")
        return self.decision(self.release_operand(c, p, ci), "PROTECTED_MERGE", apply=True)

    def merge(self, c, p, ci):
        from .development_ci_gated_merge_v1 import gate, canonical
        number = self.resolved(c)["pr"]
        def issue(actual, head):
            with self.custody():
                require(actual == number and head == p["head"], "MAW_MERGE_OPERAND_CHANGED")
                original = l1.Journal(self.root, c).original_intent("PROTECTED_MERGE")
                require(original is not None, "MAW_ORIGINAL_MERGE_INTENT_REQUIRED")
                saved = original["evidence"]
                require(saved == dict(plan=p, ci=self.exact_ci(c, p), review=self.merge_review(c, p, ci),
                    authority=self.authorize("PROTECTED_MERGE", c, p), protection=self.protection(c, p)), "MAW_RELEASE_EVIDENCE_CHANGED")
                require(self.verify_candidate(c, p)["state"] == "VERIFIED" and self.reconcile_prior(c, p)["state"] == "VERIFIED",
                        "MAW_ORIGINAL_QA_CUSTODY_CHANGED")
                require(self.authorize("PROTECTED_MERGE", c, p) == saved["authority"], "MAW_FINAL_OWNER_AUTHORITY_CHANGED")
                result = native.output(["gh", "api", "--method", "PUT", native.PREFIX + f"pulls/{number}/merge", "--input", "-"],
                                       data=canonical({"sha": head, "merge_method": "squash"}), timeout=100)
                require(json.loads(result).get("merged") is True, "MAW_MERGE_RESPONSE_UNCERTAIN")
        return gate(pr_number=number, perform_merge=True, fetch=native.github, merge_fn=issue)

    def verify_merged(self, c, p, snap):
        return super().verify_merged(self.resolved(c), p, snap)
