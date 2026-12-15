"""Portable, source-bound machine-local owner enrollment for readback only.

The author checkout may collect observations, never approve an owner. Mutation
entrypoints are reachable only through the independently installed protected
guard and a fresh native ordinary-owner console approval of exact operands.
This layer does not register, enable or start a Scheduler task or a worker.
"""
import argparse
import copy
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time

from . import development_windows_owner_evidence_v1 as native
from . import development_zenbook_owner_executor_v1 as legacy
from .development_five_gates_v1 import ContinuityHold, global_claim_ref, require
from .development_universal_integration_contract_v1 import load_contract
from .recovery_registry import lookup_mechanism


KIND = "portable_windows_owner_enrollment"
SIGNATURE = "AUTHORIZED_WINDOWS_HOST_OWNER_IDENTITY_OR_CIM_EVIDENCE_UNAVAILABLE"
MECHANISM = "LOCAL_EXACT_OWNER_APPROVAL_AND_RETAINED_KERNEL_EVIDENCE_NO_CIM"
HOME = "portable-engineering-v1"
GUARD = "scripts/Enter-PortableWindowsOwner.py"
SHA40 = re.compile(r"[a-f0-9]{40}\Z")
SHA64 = re.compile(r"[a-f0-9]{64}\Z")
TASK = re.compile(r"[a-z0-9][a-z0-9-]{5,119}\Z")
EPOCH = 116444736000000000
MAX_LIFETIME = 2 * 3600 * 10000000
STANDING_MAX_LIFETIME = 30 * 86400 * 10000000
STANDING_SIGNATURE = "PORTABLE_TWO_HOUR_READBACK_GRANT_BLOCKS_RECURRING_ENGINEERING"
STANDING_MECHANISM = "OWNER_APPROVED_BOUNDED_STANDING_READBACK_WITH_FRESH_LOCAL_LEASE"
REVOCATION = "enrollment.revoked.json"


def standing_registered():
    require(lookup_mechanism(KIND, STANDING_SIGNATURE) == STANDING_MECHANISM,
            "PORTABLE_STANDING_GRANT_NOT_REGISTERED")


def proposal_lifetime(proposal):
    version = proposal.get("schema_version")
    require(type(version) is int and version in (1, 2), "PORTABLE_PROPOSAL_TYPES")
    if version == 2:
        standing_registered()
        return STANDING_MAX_LIFETIME
    return MAX_LIFETIME


def approval_operation(proposal):
    return "enroll_standing_identity_readback_only" if proposal["schema_version"] == 2 else "enroll_identity_readback_only"


def require_not_revoked(state):
    # lstat, not exists: even a broken link or malformed marker denies.
    # No controller path deletes or replaces this owner-private marker.
    try:
        (Path(state) / REVOCATION).lstat()
    except FileNotFoundError:
        return
    raise ContinuityHold("PORTABLE_OWNER_GRANT_REVOKED")


def lease_expiry(proposal, verified, current):
    # Only the sealed grant's independently checked original may yield a lease.
    # Rechecking is not renewal of consent. No lease survives grant expiry.
    require(type(current) is int and verified["proposal_sha256"] == native.digest(record(proposal))
            and verified["owner"] == proposal["owner"] and verified["source"] == proposal["source"]
            and verified["status"] == "PORTABLE_MACHINE_LOCAL_OWNER_READBACK_VERIFIED"
            and verified["scheduler_activation_authorized"] is False
            and verified["worker_start_proven"] is False, "PORTABLE_VERIFIED_GRANT_REQUIRED")
    life = proposal_lifetime(proposal)
    require(proposal["expires_100ns"] - proposal["created_100ns"] == life
            and proposal["created_100ns"] <= current < proposal["expires_100ns"],
            "PORTABLE_ENROLLMENT_STALE_OR_CLOCK_ROLLBACK")
    return min(proposal["expires_100ns"], current + MAX_LIFETIME)


def now():
    return EPOCH + time.time_ns() // 100


def record(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")) + "\n").encode("utf8")


def fields(value, names, reason):
    require(type(value) is dict and set(value) == set(names.split()), reason)


def strict(raw):
    require(type(raw) is bytes and 0 < len(raw) <= 262144, "PORTABLE_RECORD_SIZE")
    value = legacy.native.strict_record(raw)
    require(record(value) == raw, "PORTABLE_CANONICAL_RECORD_REQUIRED")
    return value


def pin(value, pattern=SHA64):
    return type(value) is str and pattern.fullmatch(value) is not None


def owner_home(owner):
    if owner["machine"].upper() == "HP":
        from .development_hp_owner_layout_v1 import home
        return Path(home(owner))
    return Path(owner["profile"]) / "AppData/Local/BrilliantContentGenerator" / HOME


def source_binding(manifest, release):
    fields(manifest, "head tree files", "PORTABLE_SOURCE_MANIFEST_SCHEMA")
    require(pin(manifest["head"], SHA40) and pin(manifest["tree"], SHA40)
            and type(manifest["files"]) is dict and GUARD in manifest["files"]
            and all(pin(value) for value in manifest["files"].values()), "PORTABLE_SOURCE_PINS_REQUIRED")
    return {"main": manifest["head"], "tree": manifest["tree"],
            "manifest_sha256": native.digest(record(manifest)),
            "release_sha256": native.digest(legacy.record(release)), "guard_sha256": manifest["files"][GUARD]}


def github(path):
    require(type(path) is str and path.startswith("repos/tlyoon/MicroGen_AI_Web/") and ".." not in path,
            "PORTABLE_GITHUB_RESOURCE_OUTSIDE_PROJECT")
    raw = legacy._output([legacy.GH, "api", "--hostname", "github.com", "--method", "GET", path], limit=4_000_000)
    return legacy._large_record(raw)


def live_main():
    return legacy.live_main(fetch=github)


def job_log(job):
    require(type(job) is int and job > 0, "PORTABLE_CI_JOB_ID_REQUIRED")
    return legacy._output([legacy.GH, "api", "--hostname", "github.com", "--method", "GET",
                           f"repos/tlyoon/MicroGen_AI_Web/actions/jobs/{job}/logs"], limit=8_000_000)


def build_proposal(observation, binding, *, created, nonce, standing=False):
    owner = native.ordinary_owner(observation)
    require(type(created) is int and created > EPOCH and pin(nonce), "PORTABLE_PROPOSAL_NONCE_OR_TIME")
    home = owner_home(owner)
    require(type(standing) is bool, "PORTABLE_STANDING_MODE_REQUIRED")
    if standing:
        standing_registered()
    return copy.deepcopy({"schema_version": 2 if standing else 1,
            "kind": "PORTABLE_STANDING_OWNER_READBACK_PROPOSAL" if standing else "PORTABLE_LOCAL_OWNER_READBACK_PROPOSAL",
            "owner": owner, "source": binding, "home": str(home), "nonce": nonce,
            "created_100ns": created, "expires_100ns": created + (STANDING_MAX_LIFETIME if standing else MAX_LIFETIME),
            "approval_process": observation["process"], "allowed_operations": ["identity_readback"],
            "scheduler_activation_authorized": False, "model_sends_authorized": False,
            "student_publication_authorized": False})


def check_proposal(proposal, observation, binding, current):
    fields(proposal, "schema_version kind owner source home nonce created_100ns expires_100ns "
           "approval_process allowed_operations scheduler_activation_authorized model_sends_authorized "
           "student_publication_authorized", "PORTABLE_PROPOSAL_SCHEMA")
    require(type(proposal["schema_version"]) is int and proposal["schema_version"] in (1, 2)
            and all(type(proposal[key]) is bool for key in ("scheduler_activation_authorized",
                     "model_sends_authorized", "student_publication_authorized")), "PORTABLE_PROPOSAL_TYPES")
    require(type(proposal["created_100ns"]) is int and type(proposal["expires_100ns"]) is int
            and proposal["created_100ns"] <= current < proposal["expires_100ns"]
            and proposal["expires_100ns"] - proposal["created_100ns"] == proposal_lifetime(proposal),
            "PORTABLE_ENROLLMENT_STALE_OR_CLOCK_ROLLBACK")
    owner = native.ordinary_owner(observation)
    require(proposal["owner"] == owner and proposal["home"] == str(owner_home(owner)),
            "PORTABLE_ENROLLED_HOST_SID_SESSION_PROFILE_OR_BOOT_MISMATCH")
    require(proposal["source"] == binding, "PORTABLE_ENROLLED_SOURCE_MISMATCH")
    require(pin(proposal["nonce"]), "PORTABLE_PROPOSAL_NONCE_REQUIRED")
    original = {**observation, "process": proposal["approval_process"]}
    require(proposal == build_proposal(original, binding, created=proposal["created_100ns"], nonce=proposal["nonce"], standing=proposal["schema_version"] == 2),
            "PORTABLE_PROPOSAL_SCOPE_OR_OPERAND_DRIFT")
    process = proposal["approval_process"]
    fields(process, "pid creation_100ns image token", "PORTABLE_APPROVAL_PROCESS_SCHEMA")
    require(type(process["pid"]) is int and process["pid"] > 0
            and type(process["creation_100ns"]) is int and EPOCH < process["creation_100ns"] <= current
            and process["token"] == observation["process"]["token"]
            and process["image"] == observation["process"]["image"], "PORTABLE_APPROVAL_PROCESS_MISMATCH")
    return owner


def verify_claim_readback(task, source, *, reader):
    """Read existing claim only. Never create/recreate a claim or attest its sender."""
    require(pin(task, TASK) and pin(source, SHA40), "PORTABLE_MIGRATION_TASK_OR_BASE_INVALID")
    expected = global_claim_ref(task)
    remote = reader("repos/tlyoon/MicroGen_AI_Web/git/ref/" + expected[5:])
    require(type(remote) is dict and remote.get("ref") == expected
            and remote.get("object", {}).get("type") == "commit"
            and remote["object"].get("sha") == source, "PORTABLE_ORIGINAL_CLAIM_MISSING_OR_CHANGED_NO_RECREATE")
    return {"ref": expected, "sha": source, "creation_or_worker_start_proven": False}


def github_candidate_commit(ref, expected):
    """Concrete read-only GitHub ref, Git object and ancestry adapter."""
    require(type(ref) is str and re.fullmatch(r"refs/heads/[a-zA-Z0-9/_-]{1,180}", ref)
            and pin(expected, SHA40), "PORTABLE_CANDIDATE_REF_INVALID")
    remote = github("repos/tlyoon/MicroGen_AI_Web/git/ref/" + ref[5:])
    require(remote.get("ref") == ref and remote.get("object", {}).get("type") == "commit"
            and remote["object"].get("sha") == expected, "PORTABLE_CANDIDATE_REF_DRIFT")
    commit = github("repos/tlyoon/MicroGen_AI_Web/git/commits/" + expected)
    require(commit.get("sha") == expected and pin(commit.get("tree", {}).get("sha"), SHA40),
            "PORTABLE_CANDIDATE_GIT_OBJECT_UNAVAILABLE")
    return commit


def github_candidate_proof(ref, expected, base):
    commit = github_candidate_commit(ref, expected)
    require(pin(base, SHA40), "PORTABLE_CANDIDATE_BASE_INVALID")
    comparison = github("repos/tlyoon/MicroGen_AI_Web/compare/" + base + "..." + expected)
    require(comparison.get("status") == "ahead" and comparison.get("merge_base_commit", {}).get("sha") == base,
            "PORTABLE_CANDIDATE_NOT_DESCENDED_FROM_ORIGINAL_BASE")
    return {"sha": expected, "tree": commit["tree"]["sha"], "base": base}


def verify_migration_handoff(raw, expected_sha, *, read_artifact, read_claim=github, read_commit=None):
    """Recover nonsecret evidence against independently retained digest/source refs.

    Drive artifacts are bytes, never imported, executed, or used as owner trust.
    A ref to the protected base alone is explicitly insufficient candidate proof.
    """
    require(pin(expected_sha) and native.digest(raw) == expected_sha, "PORTABLE_HANDOFF_DIGEST_MISMATCH")
    handoff = strict(raw)
    fields(handoff, "schema_version repository task base candidate_ref candidate_commit candidate_tree artifacts "
           "patch_sha256 independent_qa_sha256 prior_unresolved_tasks", "PORTABLE_HANDOFF_SCHEMA")
    require(handoff["schema_version"] == 1 and handoff["repository"] == "tlyoon/MicroGen_AI_Web"
            and pin(handoff["base"], SHA40) and pin(handoff["candidate_commit"], SHA40)
            and pin(handoff["candidate_tree"], SHA40)
            and type(handoff["candidate_ref"]) is str
            and re.fullmatch(r"refs/heads/[a-zA-Z0-9/_-]{1,180}", handoff["candidate_ref"]),
            "PORTABLE_HANDOFF_SOURCE_INVALID")
    claim = verify_claim_readback(handoff["task"], handoff["base"], reader=read_claim)
    require(type(handoff["prior_unresolved_tasks"]) is list
            and all(pin(task, TASK) for task in handoff["prior_unresolved_tasks"])
            and len(set(handoff["prior_unresolved_tasks"])) == len(handoff["prior_unresolved_tasks"])
            and handoff["task"] not in handoff["prior_unresolved_tasks"], "PORTABLE_TASK_REUSE_OR_LOST_HISTORY")
    items = handoff["artifacts"]
    require(type(items) is list and 2 <= len(items) <= 64, "PORTABLE_MIGRATION_ARTIFACTS_REQUIRED")
    seen, purposes, total = set(), {}, 0
    for item in items:
        fields(item, "sha256 size purpose", "PORTABLE_MIGRATION_ARTIFACT_SCHEMA")
        require(pin(item["sha256"]) and item["sha256"] not in seen and type(item["size"]) is int
                and 0 <= item["size"] <= 4 * 1024 * 1024
                and item["purpose"] in ("source_patch", "independent_qa", "raw_stdout", "raw_stderr", "checkpoint"),
                "PORTABLE_MIGRATION_NONSECRET_EVIDENCE_ONLY")
        # A purpose label cannot sanitize secrets. Exporter/reviewer must inspect
        # originals before inclusion; no descriptor/seal/key/credential purposes.
        total += item["size"]
        require(total <= 16 * 1024 * 1024, "PORTABLE_MIGRATION_BYTE_LIMIT")
        artifact = read_artifact(item["sha256"])
        require(type(artifact) is bytes and len(artifact) == item["size"]
                and native.digest(artifact) == item["sha256"], "PORTABLE_MIGRATION_ARTIFACT_CHANGED")
        seen.add(item["sha256"])
        purposes.setdefault(item["purpose"], set()).add(item["sha256"])
    require(handoff["patch_sha256"] in purposes.get("source_patch", set())
            and handoff["independent_qa_sha256"] in purposes.get("independent_qa", set()),
            "PORTABLE_CANDIDATE_SOURCE_OR_INDEPENDENT_QA_UNAVAILABLE")
    commit = (read_commit(handoff["candidate_ref"], handoff["candidate_commit"]) if read_commit is not None
              else github_candidate_proof(handoff["candidate_ref"], handoff["candidate_commit"], handoff["base"]))
    require(commit == {"sha": handoff["candidate_commit"], "tree": handoff["candidate_tree"],
                       "base": handoff["base"]} and handoff["candidate_commit"] != handoff["base"],
            "PORTABLE_ORIGINAL_CANDIDATE_UNAVAILABLE_CLAIM_IS_NOT_SOURCE")
    return {"status": "ORIGINAL_SOURCE_AND_EVIDENCE_RECOVERED_REVIEW_REQUIRED", "claim": claim,
            "candidate_commit": handoff["candidate_commit"], "candidate_tree": handoff["candidate_tree"],
            "owner_enrollment_transferred": False, "dispatch_authorized": False}


class LocalEnrollment:
    """Installed-guard adapter. No user-supplied identity or descriptor location."""
    def __init__(self, home, manifest, source_reader):
        self.home, self.manifest, self.source_reader = Path(home), manifest, source_reader
        self.source = self.home / "source"
        load_contract(self.source)
        require(lookup_mechanism(KIND, SIGNATURE) == MECHANISM, "PORTABLE_RECOVERY_NOT_REGISTERED")

    def context(self, release_pr, stack):
        observation = native.observe_current()
        owner = native.ordinary_owner(observation)
        require(self.home == owner_home(owner), "PORTABLE_INSTALLED_NATIVE_OWNER_HOME_REQUIRED")
        controlled = (self.home, self.source, self.source / ".git", self.home / "state", self.home / "owner-guard")
        # Ancestors cannot replace the controlled tree. Their ACLs must also
        # be independently reviewed for prospective installation inheritance.
        for parent in reversed(self.home.parents):
            stack.enter_context(native.locked_path(parent, owner["sid"], directory=True, ancestor=True,
                hp_volume_root=owner["machine"].upper() == "HP" and parent == Path("C:/")))
        for path in controlled:
            stack.enter_context(native.locked_path(path, owner["sid"], directory=True))
        guard = self.home / "owner-guard" / "Enter-PortableWindowsOwner.py"
        handle, _ = stack.enter_context(native.locked_path(guard, owner["sid"]))
        require(native.digest(native.read_handle(handle)) == self.manifest["files"][GUARD],
                "PORTABLE_INSTALLED_GUARD_CHANGED")
        interpreter = Path(owner["profile"]) / "AppData/Local/Programs/Python/Python312/python.exe"
        if owner["machine"].upper() == "HP":
            from .development_hp_owner_layout_v1 import interpreter as hp_interpreter
            interpreter = Path(hp_interpreter(owner))
        require(Path(observation["process"]["image"]) == interpreter
                and os.path.samefile(sys.executable, interpreter) and sys.version_info[:2] == (3, 12),
                "PORTABLE_DIRECT_NATIVE_OWNER_PYTHON312_REQUIRED")
        for parent in reversed(interpreter.parents):
            stack.enter_context(native.locked_path(parent, owner["sid"], directory=True, ancestor=True,
                hp_volume_root=owner["machine"].upper() == "HP" and parent == Path("C:/")))
        image_handle, _ = stack.enter_context(native.locked_path(interpreter, owner["sid"]))
        image_sha = native.digest(native.read_handle(image_handle, limit=32 * 1024 * 1024))
        require(self.source_reader(self.source) == self.manifest and live_main() == self.manifest["head"],
                "PORTABLE_CURRENT_PROTECTED_SOURCE_REQUIRED")
        release = legacy.release_receipt(release_pr, self.manifest, fetch=github, read_log=job_log)
        binding = source_binding(self.manifest, release)
        binding.update(interpreter=str(interpreter), interpreter_sha256=image_sha)
        return observation, binding

    def read(self, name, sid, stack):
        handle, _ = stack.enter_context(native.locked_path(self.home / "state" / name, sid))
        return native.read_handle(handle)

    def create(self, name, raw, sid):
        path = self.home / "state" / name
        # No replacement or rollback. Interrupted writes remain visible holds.
        with path.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        with native.locked_path(path, sid) as (handle, _):
            require(native.read_handle(handle) == raw, "PORTABLE_LOCAL_WRITE_READBACK_MISMATCH")

    def prepare(self, release_pr, *, standing=False):
        with ExitStack() as stack:
            observed, binding = self.context(release_pr, stack)
            owner = native.ordinary_owner(observed)
            require(not any((self.home / "state" / name).exists()
                            for name in ("proposal.json", "enrollment.sealed", "active.json", "approval-intent.json")),
                    "PORTABLE_EXISTING_OR_UNCERTAIN_ENROLLMENT_NO_REPLAY")
            require_not_revoked(self.home / "state")
            proposal = build_proposal(observed, binding, created=now(), nonce=secrets.token_hex(32), standing=standing)
            raw = record(proposal)
            self.create("proposal.json", raw, owner["sid"])
            return {"status": "PORTABLE_PROPOSAL_REQUIRES_INDEPENDENT_OWNER_REVIEW", "proposal": proposal,
                    "proposal_sha256": native.digest(raw), "owner_approved": False}

    def approve(self, release_pr, expected_sha):
        with ExitStack() as stack:
            observed, binding = self.context(release_pr, stack)
            owner = native.ordinary_owner(observed)
            require_not_revoked(self.home / "state")
            raw = self.read("proposal.json", owner["sid"], stack)
            require(pin(expected_sha) and native.digest(raw) == expected_sha, "PORTABLE_EXACT_PROPOSAL_REQUIRED")
            proposal = strict(raw)
            check_proposal(proposal, observed, binding, now())
            require(not any((self.home / "state" / name).exists()
                            for name in ("enrollment.sealed", "active.json", "approval-intent.json")),
                    "PORTABLE_EXISTING_OR_UNCERTAIN_ENROLLMENT_NO_REPLAY")
            # Persist intent BEFORE asking/any seal; a crash is never a retry.
            self.create("approval-intent.json", record({"proposal_sha256": expected_sha}), owner["sid"])
            native.console_approval(expected_sha)
            fresh = native.observe_current()
            check_proposal(proposal, fresh, binding, now())
            require(self.source_reader(self.source) == self.manifest and live_main() == binding["main"],
                    "PORTABLE_SOURCE_CHANGED_DURING_APPROVAL")
            require_not_revoked(self.home / "state")
            approval = {"proposal": proposal, "proposal_sha256": expected_sha,
                        "operation": approval_operation(proposal), "approved_100ns": now(),
                        "native_approval_process": fresh["process"]}
            sealed = native.protect_record(record(approval))
            self.create("enrollment.sealed", sealed, owner["sid"])
            self.create("active.json", record({"proposal_sha256": expected_sha, "sealed_sha256": native.digest(sealed),
                                               "nonce": proposal["nonce"]}), owner["sid"])
            return {"status": "LOCAL_ENROLLMENT_WRITTEN_INDEPENDENT_READBACK_REQUIRED",
                    "proposal_sha256": expected_sha, "scheduler_activation_authorized": False}

    def verify(self, release_pr):
        with ExitStack() as stack:
            observed, binding = self.context(release_pr, stack)
            owner = native.ordinary_owner(observed)
            require_not_revoked(self.home / "state")
            sealed = self.read("enrollment.sealed", owner["sid"], stack)
            active = strict(self.read("active.json", owner["sid"], stack))
            require(active.get("sealed_sha256") == native.digest(sealed), "PORTABLE_LOCAL_SEAL_CHANGED")
            original = self.read("proposal.json", owner["sid"], stack)
            intent = strict(self.read("approval-intent.json", owner["sid"], stack))
            approval = strict(native.protect_record(sealed, unprotect=True))
            verified = validate_enrollment(approval, active, original, intent, observed, binding, now())
            require_not_revoked(self.home / "state")
            return verified


def validate_enrollment(approval, active, original, intent, observation, binding, current):
    fields(approval, "proposal proposal_sha256 operation approved_100ns native_approval_process", "PORTABLE_APPROVAL_SCHEMA")
    fields(active, "proposal_sha256 sealed_sha256 nonce", "PORTABLE_ACTIVE_SCHEMA")
    proposal = approval["proposal"]
    check_proposal(proposal, observation, binding, current)
    expected = native.digest(record(proposal))
    require(original == record(proposal) and approval["proposal_sha256"] == active["proposal_sha256"] == expected
            and active["nonce"] == proposal["nonce"] and pin(active["sealed_sha256"])
            and intent == {"proposal_sha256": expected}, "PORTABLE_ENROLLMENT_REPLAY_OR_OPERAND_DRIFT")
    require(approval["operation"] == approval_operation(proposal)
            and type(approval["approved_100ns"]) is int
            and proposal["created_100ns"] <= approval["approved_100ns"] <= current,
            "PORTABLE_APPROVAL_OPERATION_OR_TIME_MISMATCH")
    approver = approval["native_approval_process"]
    fields(approver, "pid creation_100ns image token", "PORTABLE_APPROVER_PROCESS_SCHEMA")
    require(approver["token"] == observation["process"]["token"]
            and approver["image"] == observation["process"]["image"]
            and type(approver["pid"]) is int and approver["pid"] > 0
            and type(approver["creation_100ns"]) is int
            and EPOCH < approver["creation_100ns"] <= approval["approved_100ns"], "PORTABLE_APPROVER_IDENTITY_CHANGED")
    require(observation["process"]["pid"] != approver["pid"]
            or observation["process"]["creation_100ns"] != approver["creation_100ns"],
            "PORTABLE_DISTINCT_READBACK_PROCESS_REQUIRED")
    return {"status": "PORTABLE_MACHINE_LOCAL_OWNER_READBACK_VERIFIED", "owner": proposal["owner"],
            "source": binding, "proposal_sha256": expected, "observed_process": observation["process"],
            "scheduler_activation_authorized": False, "worker_start_proven": False}


def recover(enrollment, release_pr):
    """Registered executable recovery: normal independent local readback only."""
    require(lookup_mechanism(KIND, SIGNATURE) == MECHANISM, "PORTABLE_RECOVERY_NOT_REGISTERED")
    return enrollment.verify(release_pr)


def main(home, manifest, source_reader, argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("preflight", "prepare", "prepare-standing", "approve", "verify"))
    parser.add_argument("--release-pr", type=int, required=True)
    parser.add_argument("--proposal-sha256")
    args = parser.parse_args(argv)
    try:
        require(args.release_pr > 0 and (args.operation == "approve") == (args.proposal_sha256 is not None),
                "PORTABLE_EXACT_OPERATION_OPERANDS_REQUIRED")
        enrollment = LocalEnrollment(home, manifest, source_reader)
        if args.operation == "preflight":
            with ExitStack() as stack:
                observation, binding = enrollment.context(args.release_pr, stack)
                result = {"status": "PORTABLE_PREFLIGHT_UNENROLLED", "observation": observation, "source": binding}
        elif args.operation in ("prepare", "prepare-standing"):
            result = enrollment.prepare(args.release_pr, standing=args.operation == "prepare-standing")
        elif args.operation == "approve":
            result = enrollment.approve(args.release_pr, args.proposal_sha256)
        else:
            result = recover(enrollment, args.release_pr)
        print(record(result).decode("utf8"), end="")
        return 0
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print(record({"status": "HELD_PORTABLE_OWNER_ENROLLMENT", "reason": str(exc),
                      "next": "Preserve originals; independently inspect exact local authority and operands. Do not retry uncertain enrollment."}).decode("utf8"), end="")
        return 2
