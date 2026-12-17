"""Fixed native HP L1 ports; default inspection, explicit independent owner effects.

The author process cannot become the ordinary owner, create an approval from
JSON, change a review rule or enable an alternative merge route. No L2, live
Scheduler, model, installer or credential changes are prerequisites here.
"""
from contextlib import ExitStack
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import subprocess
import time

from . import development_hp_protected_integration_v1 as l1
from . import development_hp_independent_qa_v1 as qa
from .development_hp_qa_process_v1 import encode, regular, read_record, sha, write_once
from .development_five_gates_v1 import require

PREFIX = "repos/" + l1.REPO + "/"


def output(argv, *, data=None, timeout=45, limit=8_000_000, cwd=None):
    if list(argv[:2]) == ["gh", "api"]:
        # Source authority is GitHub.com, never an inherited GH_HOST endpoint.
        if "--hostname" in argv:
            index = argv.index("--hostname")
            require(argv.count("--hostname") == 1 and index + 1 < len(argv)
                    and argv[index + 1] == "github.com", "HP_L1_GITHUB_HOST_SCOPE")
        else:
            argv = [*argv[:2], "--hostname", "github.com", *argv[2:]]
    value = subprocess.run(argv, input=data, capture_output=True, cwd=cwd,
                           stdin=subprocess.DEVNULL if data is None else None,
                           timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW)
    require(value.returncode == 0 and len(value.stdout) <= limit, "HP_L1_NATIVE_READ_OR_EFFECT_UNCERTAIN")
    return value.stdout


def github(path):
    require(type(path) is str and path.startswith(PREFIX) and ".." not in path
            and not any(x in path for x in ("\r", "\n", " ", ";", "|", "#")), "HP_L1_GITHUB_RESOURCE_SCOPE")
    raw = output(["gh", "api", "--method", "GET", path])
    def unique(pairs):
        value = {}
        for key, val in pairs:
            require(key not in value, "HP_L1_DUPLICATE_GITHUB_FIELD")
            value[key] = val
        return value
    return json.loads(raw, object_pairs_hook=unique, parse_constant=lambda _: require(False, "HP_L1_NONFINITE_GITHUB"))


def _git(repo, *args, data=None):
    return output(["git", "--no-replace-objects", "-C", str(repo), *args], data=data)


def base_entries(repo, base):
    result = {}
    for item in _git(repo, "ls-tree", "-rz", "--full-tree", base).split(b"\0"):
        if not item:
            continue
        metadata, name = item.split(b"\t", 1)
        mode, kind, oid = metadata.decode().split()
        require(kind == "blob" and mode in ("100644", "100755"), "HP_L1_BASE_SYMLINK_OR_GITLINK")
        result[name.decode()] = (mode, oid)
    return result


def candidate(repo, request, frozen, *, prior_head, pr, branch, qa_result_sha256):
    """Read and pin actual originals. This constructs operands, not a grant."""
    job = Path(request["state_root"]) / request["task"]
    result_raw = regular(job / "result.json").read_bytes()
    require(sha(result_raw) == qa_result_sha256, "HP_L1_ORIGINAL_QA_RESULT_PIN_CHANGED")
    value = read_record(job / "result.json")
    before, patch = qa.source_binding(repo)
    require(before == frozen and sha(encode(frozen)) == request["expected_source_sha256"]
            and frozen["head"] == request["base"] and sha(patch) == frozen["patch_sha256"], "HP_L1_FROZEN_SOURCE_OR_PATCH_CHANGED")
    require(value["identity"]["source_sha256"] == request["expected_source_sha256"]
            and value["identity"]["task"] == request["task"] and value["identity"]["tests"] == request["tests"]
            and value["identity"]["independent"] is True and value["identity"]["allow_public"] is False
            and value["identity"]["target"] is None and value["status"] == "PASSED"
            and value["independent_native_execution"] is True and value["source_unchanged"] is True,
            "HP_L1_EXACT_ORIGINAL_INDEPENDENT_QA_REQUIRED")
    qa.verify_result(job, value)  # Original native/report bytes; never launch tests.
    original = base_entries(repo, request["base"])
    entries = {}
    for name, pin in frozen["files"].items():
        raw = regular(Path(repo) / name).read_bytes()
        require(sha(raw) == pin, "HP_L1_FROZEN_RAW_BLOB_CHANGED")
        entries[name] = {"mode": original.get(name, ("100644", None))[0],
                         "blob": l1.git_oid("blob", raw), "sha256": pin}
    from .development_five_gates_v1 import CONTRACT_PATHS
    require(set(CONTRACT_PATHS[:3]) <= set(original), "HP_L1_ORIGINAL_PROTECTED_CONTRACTS_MISSING")
    # A pending new L1 policy is not retroactively present in the old protected
    # base. Its candidate bytes are pinned by frozen.files; main authority is
    # taken only from paths actually present in the original protected tree.
    contracts = {name: sha(_git(repo, "show", request["base"] + ":" + name)) for name in CONTRACT_PATHS if name in original}
    terminal = qa.verify_process(job / ("attempt-" + str(value["history"][-1]["attempt"])))
    stamp = terminal["terminal"]["terminal"]["exit_100ns"] // 10_000_000 - 11644473600
    return {"schema_version": 1, "repository": l1.REPO, "task": request["task"],
            "base": request["base"], "prior_head": prior_head, "pr": pr, "branch": branch,
            "source_sha256": request["expected_source_sha256"], "patch_sha256": frozen["patch_sha256"],
            "qa_result_sha256": qa_result_sha256, "contract_sha256": sha(encode(contracts)),
            "entries": entries, "commit_time": stamp}


class NativeAuthority:
    """Genuine existing owner console only. Never opens a console or reads stdin.

    No standing or owner-alternative authority is installed. Confirmations are
    current-process, exact-operand decisions and are not reusable local JSON.
    """
    def __init__(self, apply=False):
        self.apply, self.decisions = apply, {}

    def owner(self):
        from . import development_windows_owner_evidence_v1 as native
        observed = native.observe_current()
        owner = native.ordinary_owner(observed)
        require(owner["machine"].upper() == "HP", "HP_L1_ORDINARY_HP_OWNER_REQUIRED")
        return owner

    def confirm(self, operation, binding):
        require(operation in ("SOURCE_REVIEW", "PROMOTE_TESTED_SOURCE", "PROTECTED_MERGE"), "HP_L1_AUTHORITY_OPERATION")
        if not self.apply:
            return l1.row("MISSING_PERMISSION", "EXTERNAL_CONTROLLER_EXACT_" + operation + "_REQUIRED",
                          operand_sha256=binding, next_action="Independent controller reviews the frozen source and originals; author cannot approve or execute this effect.")
        owner = self.owner()
        login = json.loads(output(["gh", "api", "--method", "GET", "user"]))
        require(login.get("login") == "tlyoon" and login.get("type") == "User", "HP_L1_AUTHENTIC_REPOSITORY_OWNER_REQUIRED")
        key = operation + ":" + binding
        previous = self.decisions.get(key)
        if previous and previous["owner"] == owner and 0 <= time.monotonic() - previous["time"] < 600:
            return l1.row("VERIFIED", "GENUINE_EXACT_OWNER_CONSOLE_DECISION", operation=operation,
                          binding_sha256=binding, owner=owner)
        require(os.name == "nt" and l1.HEX64.fullmatch(binding), "HP_L1_NATIVE_CONSOLE_REQUIRED")
        kernel = c.WinDLL("kernel32", use_last_error=True)
        def api(name, result, *types):
            function = getattr(kernel, name)
            function.restype, function.argtypes = result, types
            return function
        get = api("GetStdHandle", w.HANDLE, w.DWORD)
        input_, output_, mode = get(-10), get(-11), w.DWORD()
        for handle in (input_, output_):
            require(api("GetConsoleMode", w.BOOL, w.HANDLE, c.POINTER(w.DWORD))(handle, c.byref(mode)),
                    "HP_L1_EXISTING_NATIVE_OWNER_CONSOLE_REQUIRED")
        expected = "APPROVE MAW " + operation + " " + binding
        prompt, count = "Review the exact frozen diff, original QA and operation operands.\r\n" + expected + "\r\n> ", w.DWORD()
        require(api("WriteConsoleW", w.BOOL, w.HANDLE, w.LPCWSTR, w.DWORD, c.POINTER(w.DWORD), c.c_void_p)(
            output_, prompt, len(prompt), c.byref(count), None), "HP_L1_CONSOLE_OUTPUT_FAILED")
        buffer = c.create_unicode_buffer(256)
        require(api("ReadConsoleW", w.BOOL, w.HANDLE, w.LPWSTR, w.DWORD, c.POINTER(w.DWORD), c.c_void_p)(
            input_, buffer, 255, c.byref(count), None) and buffer.value.rstrip("\r\n") == expected,
            "HP_L1_EXACT_OWNER_DECISION_DENIED")
        require(self.owner() == owner, "HP_L1_OWNER_CHANGED_DURING_DECISION")
        self.decisions[key] = {"owner": owner, "time": time.monotonic()}
        return l1.row("VERIFIED", "GENUINE_EXACT_OWNER_CONSOLE_DECISION", operation=operation,
                      binding_sha256=binding, owner=owner)


class NativePorts:
    mock_effects = False

    def __init__(self, repo, request, frozen, root, *, apply=False, successor=None):
        self.repo, self.request, self.frozen, self.root = Path(repo), request, frozen, Path(root)
        self.authority, self.successor = NativeAuthority(apply), successor
        self.manifest = self.release_proof = None

    def verify_candidate(self, candidate_, plan):
        actual = candidate(self.repo, self.request, self.frozen, prior_head=candidate_["prior_head"],
                           pr=candidate_["pr"], branch=candidate_["branch"], qa_result_sha256=candidate_["qa_result_sha256"])
        require(actual == candidate_, "HP_L1_IMMUTABLE_CANDIDATE_CHANGED")
        # Native custody is separate from a matching hash or independent=True.
        from . import development_windows_owner_evidence_v1 as native
        try:
            owner = self.authority.owner()
        except ValueError as exc:
            return l1.row("MISSING_PERMISSION", "ORIGINAL_INDEPENDENT_NATIVE_CUSTODY_READBACK_UNAVAILABLE",
                          original_error=str(exc), next_action="Use the independent ordinary HP owner controller; a restricted author cannot certify custody.")
        job = Path(self.request["state_root"]) / self.request["task"]
        with ExitStack() as stack:
            for path in (Path(self.request["state_root"]), job, self.root):
                stack.enter_context(native.locked_path(path, owner["sid"], directory=True))
            value = read_record(job / "result.json")
            for name in value["processes"]:
                intent = read_record(job / name / "intent.json")
                original_owner = native.ordinary_owner(intent["observer"])
                require(intent["independent_requested"] is True
                        and all(original_owner[k] == owner[k] for k in ("sid", "profile", "machine")),
                        "HP_L1_ORIGINAL_QA_CUSTODY_REQUIRED")
        return l1.row("VERIFIED", "IMMUTABLE_ORIGINAL_QA_SOURCE_PATCH_AND_NATIVE_CUSTODY", qa_sha256=candidate_["qa_result_sha256"])

    def reconcile_prior(self, c_, plan):
        qa.verify_claim(self.request["task"], c_["base"])
        job = Path(self.request["state_root"]) / self.request["task"]
        children = list(job.iterdir())
        require(len(children) <= 128, "HP_L1_PRIOR_INTENT_INVENTORY_BOUND")
        for child in children:
            if not child.is_dir() or not (child / "intent.json").exists():
                continue
            intent = read_record(child / "intent.json")
            if "argv" in intent:
                if not (child / "terminal.json").exists():
                    return l1.row("UNCERTAIN_EFFECT", "ORIGINAL_QA_PROCESS_UNCERTAIN_NO_REPLAY", original=str(child))
                qa.verify_process(child)
        return l1.row("VERIFIED", "ORIGINAL_ATOMIC_QA_CLAIM_AND_ALL_PROCESS_INTENTS_RECONCILED")

    def snapshot(self, c_, plan):
        branch = github(PREFIX + "branches/main")
        pull = github(PREFIX + "pulls/" + str(c_["pr"]))
        require(branch["protected"] is True and branch["name"] == "main" and pull["draft"] is False
                and pull["base"]["ref"] == "main" and pull["base"]["repo"]["full_name"] == l1.REPO
                and pull["head"]["repo"]["full_name"] == l1.REPO
                and (pull["state"] == "open" or pull["merged"] is True), "HP_L1_PR_OR_MAIN_SCOPE")
        return {"repository": l1.REPO, "pr": pull["number"], "branch": pull["head"]["ref"],
                "head": pull["head"]["sha"], "base": pull["base"]["sha"], "main": branch["commit"]["sha"],
                "author": pull["user"]["login"], "merged": pull["merged"], "merge": pull.get("merge_commit_sha") if pull["merged"] else None}

    def source_review(self, c_, plan):
        return self.authority.confirm("SOURCE_REVIEW", plan["candidate_sha256"])

    def authorize(self, operation, c_, plan):
        if operation == "PROTECTED_MERGE" and self.authority.apply:
            ci = self.exact_ci(c_, plan)
            if ci["state"] == "VERIFIED":
                review = self.merge_review(c_, plan, ci)
                if review.get("route") == "OWNER_EXACT_HEAD" and review["state"] == "VERIFIED":
                    # Retain genuine native owner custody and the explicit
                    # apply boundary; no console duplicate of the exact comment.
                    self.authority.owner()
                    return l1.row("VERIFIED", "AUTHENTIC_EXACT_OWNER_MERGE_EFFECT",
                                  operation=operation, binding_sha256=sha(encode(plan)),
                                  review=review)
        return self.authority.confirm(operation, sha(encode(plan)))

    def publish(self, c_, plan):
        from scripts.verified_git_integration_v1 import push_frozen_update
        require(self.authority.confirm("PROMOTE_TESTED_SOURCE", sha(encode(plan)))["state"] == "VERIFIED", "HP_L1_PUBLISH_NOT_AUTHORIZED")
        remote = self.ensure_parent_cache(c_)
        # Raw-object construction preserves the tested bytes even with autocrlf.
        for name, item in c_["entries"].items():
            raw = regular(self.repo / name).read_bytes()
            require(sha(raw) == item["sha256"] and l1.git_oid("blob", raw) == item["blob"], "HP_L1_BLOB_CHANGED_BEFORE_PUBLICATION")
            require(_git(self.repo, "hash-object", "-w", "--stdin", data=raw).decode().strip() == item["blob"], "HP_L1_WRITTEN_BLOB_CHANGED")
        tree, objects = l1.tree_objects(c_["entries"])
        for oid, raw in objects:
            require(_git(self.repo, "hash-object", "-w", "-t", "tree", "--stdin", data=raw).decode().strip() == oid, "HP_L1_WRITTEN_TREE_CHANGED")
        require(tree == plan["tree"] and _git(self.repo, "hash-object", "-w", "-t", "commit", "--stdin",
                data=plan["commit_raw"].encode()).decode().strip() == plan["head"], "HP_L1_WRITTEN_COMMIT_CHANGED")
        current = self.snapshot(c_, plan)
        require(current["base"] == current["main"] == c_["base"] and current["head"] == c_["prior_head"] and not current["merged"],
                "HP_L1_REMOTE_CHANGED_BEFORE_PUSH")
        require(self.authority.confirm("PROMOTE_TESTED_SOURCE", sha(encode(plan)))["state"] == "VERIFIED", "HP_L1_PUBLISH_AUTHORITY_EXPIRED")
        push_frozen_update(self.repo, self.root / "publication.json", c_["branch"], c_["prior_head"], plan["head"], remote=remote)

    def ensure_parent_cache(self, c_):
        """Bounded exact source read; no ref, worktree, index or FETCH_HEAD update.

        This runs only inside the genuinely authorized native publication port.
        The author tests replace every Git call. No provider/remote mutation.
        """
        remote = "github" if "github" in _git(self.repo, "remote").decode().splitlines() else "origin"
        require(_git(self.repo, "remote", "get-url", remote).decode().strip() == "https://github.com/" + l1.REPO + ".git",
                "HP_L1_EXACT_LOCAL_REMOTE_REQUIRED")
        try:
            _git(self.repo, "cat-file", "-e", c_["prior_head"] + "^{commit}")
        except ValueError:
            _git(self.repo, "fetch", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules", remote, c_["prior_head"])
            _git(self.repo, "cat-file", "-e", c_["prior_head"] + "^{commit}")
        _git(self.repo, "merge-base", "--is-ancestor", c_["base"], c_["prior_head"])
        return remote

    def verify_published(self, c_, plan, snap):
        value = github(PREFIX + "git/commits/" + plan["head"])
        require(snap["head"] == plan["head"] and snap["base"] == snap["main"] == c_["base"]
                and value["sha"] == plan["head"] and value["tree"]["sha"] == plan["tree"]
                and [r["sha"] for r in value["parents"]] == [c_["prior_head"]], "HP_L1_PUBLISHED_HEAD_PARENT_OR_TREE_CHANGED")

    def exact_ci(self, c_, plan):
        from .development_ci_gated_merge_v1 import inspect
        from .development_zenbook_owner_executor_v1 import _checkout_proof
        try:
            proof = inspect(pr_number=c_["pr"], fetch=github)
            require(proof["head_sha"] == plan["head"] and proof["base_sha"] == c_["base"], "HP_L1_CI_WRONG_HEAD_OR_BASE")
            run = github(PREFIX + "actions/runs/" + str(proof["workflow_run_id"]))
            associations = run.get("pull_requests")
            if associations:
                require([(r["number"], r["head"]["sha"], r["base"]["sha"], r["base"]["ref"]) for r in associations]
                        == [(c_["pr"], plan["head"], c_["base"], "main")], "HP_L1_CI_ORIGINAL_BASE_CHANGED")
                base_proof = {"pull_requests": associations}
            else:
                base_proof = _checkout_proof(proof["workflow_run_id"], proof["workflow_run_attempt"], c_["base"], plan["head"], plan["tree"],
                    github, lambda job: output(["gh", "api", "--method", "GET", PREFIX + "actions/jobs/" + str(job) + "/logs"]))
            return l1.row("VERIFIED", "ORIGINAL_EXACT_HEAD_BASE_WINDOWS_CI", proof=proof, base_proof=base_proof)
        except ValueError as exc:
            runs = github(PREFIX + "actions/runs?head_sha=" + plan["head"] + "&event=pull_request&per_page=100")
            require(type(runs.get("total_count")) is int and runs["total_count"] == len(runs["workflow_runs"]) <= 100, "HP_L1_CI_HISTORY_INCOMPLETE")
            latest = {}
            for run in runs["workflow_runs"]:
                require(run["head_sha"] == plan["head"], "HP_L1_CI_HISTORY_WRONG_HEAD")
                key = run["workflow_id"]
                if key not in latest or (run["id"], run["run_attempt"]) > (latest[key]["id"], latest[key]["run_attempt"]):
                    latest[key] = run
            if not latest or any(r["status"] != "completed" for r in latest.values()):
                return l1.row("PENDING_CI", "EXACT_CI_PENDING", original_error=str(exc), next_action="Read the original runs after their state changes; do not rerun QA or merge.")
            return l1.row("ENGINEERING_DEFECT", "EXACT_CI_FAILED_OR_BASE_UNVERIFIED", original_error=str(exc),
                          next_action="Preserve original workflow/job evidence; stage a distinct exact-source CI repair or recover original checkout-base evidence.")

    def merge_review(self, c_, plan, ci):
        reviews = []
        for page in range(1, 11):
            batch = github(PREFIX + "pulls/" + str(c_["pr"]) + "/reviews?per_page=100&page=" + str(page))
            require(type(batch) is list and len(batch) <= 100, "HP_L1_REVIEW_PAGE_INVALID")
            reviews.extend(batch)
            if len(batch) < 100:
                break
        else:
            return l1.row("MISSING_PERMISSION", "REVIEW_PAGINATION_EXCEEDS_FINITE_BOUND")
        snap = self.snapshot(c_, plan)
        require(snap["head"] == plan["head"] and snap["base"] == snap["main"] == c_["base"], "HP_L1_REVIEW_HEAD_OR_BASE_CHANGED")
        peer = l1.peer_review(reviews, head=plan["head"], author=snap["author"],
            permission=lambda login: github(PREFIX + "collaborators/" + login + "/permission")["permission"])
        # The alternate route is admitted only from reviewed protected main.
        # Until admission, a packet remains an operand and cannot grant authority.
        if (peer["reason"] == "EXACT_HEAD_INDEPENDENT_GITHUB_PEER_REQUIRED"
                and ci.get("state") == "VERIFIED"):
            try:
                packet = self.owner_review_packet(c_, plan, ci)
            except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
                return dict(peer, owner_packet_hold=str(exc))
            if not self.owner_policy_admitted(c_):
                return dict(peer, owner_review_packet=packet)
            try:
                return self.exact_owner_review(c_, plan, ci, packet, reviews)
            except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
                return dict(peer, owner_review_packet=packet, owner_packet_hold=str(exc))
        return peer

    def owner_policy_admitted(self, c_):
        # A candidate cannot activate its own authority implementation.
        # The exact current adapter and policy must already be protected.
        from .development_maw_exact_owner_evidence_v1 import POLICY
        paths = ("development_specs/maw_owner_technical_integration_v1.json",
                 "selenium_pipeline/development_maw_exact_owner_evidence_v1.py",
                 "selenium_pipeline/development_maw_owner_release_packet_v1.py",
                 "selenium_pipeline/development_hp_integration_controller_v1.py",
                 "selenium_pipeline/development_hp_protected_integration_v1.py",
                 "selenium_pipeline/recovery_registry.py")
        try:
            if sha(regular(self.repo / paths[0]).read_bytes()) != POLICY:
                return False
            if any(_git(self.repo, "show", c_["base"] + ":" + name)
                   != regular(self.repo / name).read_bytes() for name in paths):
                return False
            # The recovery entry itself must already be in protected main.
            # Other append-only repairs may add registry entries.
            path = "selenium_pipeline/recovery_registry_v1.json"
            def entry(raw):
                found = [v for v in json.loads(raw)["entries"]
                         if v["match_type"] == "hp_protected_integration"
                         and v["signature"] == "EXACT_HEAD_INDEPENDENT_GITHUB_PEER_REQUIRED"]
                return found[0] if len(found) == 1 else None
            protected = entry(_git(self.repo, "show", c_["base"] + ":" + path))
            local = entry(regular(self.repo / path).read_bytes())
            return (protected is not None and protected == local and protected["enabled"] is True
                    and protected["mechanism"] == "PROTECTED_OWNER_EXACT_PACKET_AND_AUTHENTIC_RELEASE_READBACK")
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            return False

    def owner_comments(self, pr):
        rows = []
        for page in range(1, 11):
            batch = github(PREFIX + "issues/" + str(pr) + "/comments?per_page=100&page=" + str(page))
            require(type(batch) is list and len(batch) <= 100, "MAW_OWNER_COMMENT_PAGE_INVALID")
            rows.extend(batch)
            if len(batch) < 100:
                return rows
        raise ValueError("MAW_OWNER_COMMENT_INVENTORY_INCOMPLETE")

    def exact_owner_review(self, c_, plan, ci, packet, reviews):
        from datetime import datetime, timezone
        from .development_maw_exact_owner_evidence_v1 import POLICY, statement, select_owner_evidence
        from .recovery_registry import lookup_mechanism
        require(self.owner_policy_admitted(c_), "MAW_OWNER_POLICY_NOT_PROTECTED")
        require(lookup_mechanism("hp_protected_integration", "EXACT_HEAD_INDEPENDENT_GITHUB_PEER_REQUIRED")
                == "PROTECTED_OWNER_EXACT_PACKET_AND_AUTHENTIC_RELEASE_READBACK",
                "MAW_OWNER_ROUTE_NOT_REGISTERED")
        # Repository identity is read from the original authenticated service.
        actor = json.loads(output(["gh", "api", "--method", "GET", "user"]))
        repo = json.loads(output(["gh", "api", "--method", "GET", "repos/" + l1.REPO]))
        owner = repo["owner"]
        require(repo["full_name"] == l1.REPO and owner["id"] == actor["id"] == 42529757
                and owner["login"] == actor["login"] == "tlyoon"
                and owner["type"] == actor["type"] == "User", "MAW_OWNER_IDENTITY_CHANGED")
        # Historical authenticated adoption is distinct from a current release.
        # The adoption comment's exact release expired; only its explicit
        # policy-adoption statement is retained for this protected policy.
        adopted = github(PREFIX + "pulls/774")
        require(adopted["merged"] is True and adopted["head"]["sha"] == "7b08f125049969b74a3ca58af503b8cf277552bf"
                and adopted["merge_commit_sha"] == "8748fc1ec3d32872e6d68482654db2c3b84f4a6a",
                "MAW_ORIGINAL_ADOPTION_RELEASE_CHANGED")
        adoption = self.owner_comments(774)
        original = [v for v in adoption if v["id"] == 7737649650]
        require(len(original) == 1 and original[0]["user"]["id"] == owner["id"]
                and original[0]["user"]["login"] == owner["login"]
                and original[0]["user"]["type"] == "User"
                and original[0]["created_at"] == original[0]["updated_at"] == "2026-12-15T14:06:27Z"
                and original[0]["body"].replace("\r\n", "\n").strip() == statement(
                    774, "7b08f125049969b74a3ca58af503b8cf277552bf",
                    "15f1eabffb96838c8bdb00dc6d6335db2bc940f8cd22f1ff439bb51f639d8111"),
                "MAW_AUTHENTIC_POLICY_ADOPTION_MISSING_OR_CHANGED")
        require(not any(v["user"]["id"] == owner["id"] and
                        v["body"].splitlines()[0:1] == ["MAW_OWNER_POLICY_REVOKE_V1"]
                        for v in adoption), "MAW_OWNER_POLICY_REVOKED")
        evidence = select_owner_evidence(repository=repo["full_name"], owner=owner, actor=actor,
            pr=c_["pr"], head=plan["head"], packet=packet["packet_sha256"],
            comments=self.owner_comments(c_["pr"]), reviews=reviews, complete=True, now=datetime.now(timezone.utc))
        if evidence["state"] != "VERIFIED_EVIDENCE_ONLY":
            return l1.row("MISSING_PERMISSION", evidence["reason"], owner_review_packet=packet)
        require(self.owner_review_packet(c_, plan, ci) == packet, "MAW_OWNER_PACKET_CHANGED_DURING_REVIEW")
        return l1.row("VERIFIED", "AUTHENTIC_PROTECTED_MAW_EXACT_OWNER_DECISION",
                      route="OWNER_EXACT_HEAD", packet_sha256=packet["packet_sha256"],
                      owner_comment_id=evidence["owner_comment_id"], issued=evidence["issued"],
                      independent_peer_review=False)

    def owner_review_packet(self, c_, plan, ci):
        from .development_maw_owner_release_packet_v1 import build_packet
        self.verify_published(c_, plan, self.snapshot(c_, plan))
        protection = self.protection(c_, plan)
        pr = github(PREFIX + "pulls/" + str(c_["pr"]))
        commit = github(PREFIX + "git/commits/" + plan["head"])
        files = []
        for page in range(1, 12):
            batch = github(PREFIX + "pulls/" + str(c_["pr"]) + "/files?per_page=100&page=" + str(page))
            require(type(batch) is list and len(batch) <= 100, "MAW_PACKET_FILE_PAGE_INVALID")
            files.extend(batch)
            require(len(files) <= 1000, "MAW_PACKET_FILE_LIMIT")
            if len(batch) < 100:
                break
        else:
            raise ValueError("MAW_PACKET_FILE_PAGINATION_INCOMPLETE")
        result = build_packet(c_, plan, ci, protection, base_entries(self.repo, c_["base"]), pr, commit, files)
        fresh = self.snapshot(c_, plan)
        require(fresh["head"] == plan["head"] and fresh["base"] == fresh["main"] == c_["base"]
                and fresh["merged"] is False and self.protection(c_, plan) == protection,
                "MAW_PACKET_REMOTE_CHANGED_DURING_INSPECTION")
        return result

    def protection(self, c_, plan):
        try:
            rule = github(PREFIX + "branches/main/protection")
        except (OSError, ValueError, subprocess.SubprocessError):
            return l1.row("MISSING_PERMISSION", "CURRENT_FULL_BRANCH_PROTECTION_READBACK_REQUIRED")
        checks = rule.get("required_status_checks") or {}
        require(checks.get("strict") is True and {"offline-regressions", "Full offline suite (Windows, Python 3.12)"} <= set(checks.get("contexts", []))
                and rule.get("enforce_admins", {}).get("enabled") is True
                and rule.get("allow_force_pushes", {}).get("enabled") is False
                and rule.get("allow_deletions", {}).get("enabled") is False, "HP_L1_REQUIRED_SERVER_PROTECTION_NOT_VERIFIED")
        return l1.row("VERIFIED", "STRICT_DUAL_WINDOWS_ADMIN_ENFORCED_NO_FORCE_OR_DELETE", original_sha256=sha(encode(rule)))

    def merge(self, c_, plan, ci):
        from .development_ci_gated_merge_v1 import gate, canonical
        def issue(number, head):
            # The existing CI gate repeats original CI immediately before PUT.
            require(number == c_["pr"] and head == plan["head"], "HP_L1_MERGE_OPERAND_CHANGED")
            fresh_ci = self.exact_ci(c_, plan)
            require(fresh_ci == ci, "HP_L1_MERGE_CI_CHANGED")
            protection = self.protection(c_, plan)
            reviewed = self.merge_review(c_, plan, ci)
            require(protection["state"] == reviewed["state"] == "VERIFIED",
                    "HP_L1_MERGE_REVIEW_OR_PROTECTION_CHANGED")
            intent = l1.Journal(self.root, c_).original_intent("PROTECTED_MERGE")
            require(intent is not None, "MAW_OWNER_MERGE_INTENT_REQUIRED")
            saved = intent["evidence"]
            require(saved["plan"] == plan and saved["ci"] == ci and saved["review"] == reviewed
                    and saved["protection"] == protection,
                    "MAW_OWNER_ORIGINAL_MERGE_INTENT_CHANGED")
            if reviewed.get("route") == "OWNER_EXACT_HEAD":
                require(self.verify_candidate(c_, plan)["state"] == "VERIFIED"
                        and self.reconcile_prior(c_, plan)["state"] == "VERIFIED",
                        "MAW_OWNER_ORIGINAL_QA_OR_CUSTODY_CHANGED")
                authority = self.authorize("PROTECTED_MERGE", c_, plan)
                require(authority == saved["authority"] and authority["state"] == "VERIFIED",
                        "MAW_OWNER_MERGE_AUTHORITY_CHANGED")
                require(self.exact_ci(c_, plan) == ci
                        and self.protection(c_, plan) == protection
                        and self.merge_review(c_, plan, ci) == reviewed,
                        "MAW_OWNER_FINAL_RECHECK_CHANGED")
            else:
                authority = self.authority.confirm("PROTECTED_MERGE", sha(encode(plan)))
                require(authority == saved["authority"] and authority["state"] == "VERIFIED",
                        "HP_L1_MERGE_AUTHORITY_CHANGED")
            result = output(["gh", "api", "--method", "PUT", PREFIX + "pulls/" + str(number) + "/merge", "--input", "-"],
                            data=canonical({"sha": head, "merge_method": "squash"}), timeout=100)
            require(json.loads(result).get("merged") is True, "HP_L1_MERGE_RESPONSE_UNCERTAIN")
        return gate(pr_number=c_["pr"], perform_merge=True, fetch=github, merge_fn=issue)

    def verify_merged(self, c_, plan, snap):
        from .development_zenbook_owner_executor_v1 import release_receipt
        commit = github(PREFIX + "git/commits/" + snap["merge"])
        require(commit["sha"] == snap["merge"] and commit["tree"]["sha"] == plan["tree"]
                and [r["sha"] for r in commit["parents"]] == [c_["base"]]
                and snap["head"] == plan["head"], "HP_L1_ORIGINAL_MERGED_BYTES_OR_PARENT_CHANGED")
        if snap["main"] != snap["merge"]:
            return l1.row("READY", "MERGED_SOURCE_VERIFIED_LATER_MAIN_REQUIRES_GUARDED_LINEAGE_RECONCILIATION",
                          merge=snap["merge"], next_action="Verify the existing protected descendant chain and guarded current-main refresh; never refresh stale source.")
        self.manifest = {"head": snap["merge"], "tree": plan["tree"], "files": self.frozen["files"]}
        self.release_proof = release_receipt(c_["pr"], self.manifest, fetch=github,
            read_log=lambda job: output(["gh", "api", "--method", "GET", PREFIX + "actions/jobs/" + str(job) + "/logs"]))
        return l1.row("VERIFIED", "ORIGINAL_PROTECTED_MERGE_AND_RAW_FROZEN_TREE_READBACK", merge=snap["merge"],
                      tree=plan["tree"], release=self.release_proof, owner_refreshed=False)

    def stage_successor(self, c_, plan, merged):
        if self.successor is None:
            return l1.row("READY", "DISTINCT_REVIEWED_SUCCESSOR_BOUNDARY_REQUIRED", dispatched=False)
        require(self.successor["repository"] == l1.REPO and self.successor["task"] != c_["task"]
                and self.successor["required_predecessor_source_sha256"] == c_["source_sha256"], "HP_L1_SUCCESSOR_DEPENDENCY_OR_IDENTITY")
        value = {**self.successor, "predecessor_merge": merged["merge"], "source_main_sha": merged["merge"], "dispatched": False}
        raw = encode(value)
        path = self.root / (sha(raw) + ".successor.json")
        if not path.exists():
            write_once(path, raw)
        require(read_record(path) == value, "HP_L1_SUCCESSOR_CHANGED")
        return l1.row("VERIFIED", "DISTINCT_SUCCESSOR_STAGED_ACTIVATION_AND_AUTHORITY_STILL_REQUIRED", task=value["task"],
                      receipt_sha256=sha(raw), dispatched=False, next_stage="OWNER_PREPARATION")
