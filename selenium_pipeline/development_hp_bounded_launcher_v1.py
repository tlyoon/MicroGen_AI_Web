"""Bounded native launcher protocol, disabled until an actual HP capability exists.

Only reviewed native ports may implement entitlement/usage/claim/launch/readback.
There is deliberately no command, credential, enabled flag or budget input in
the CLI/workflow JSON. The current release does not provision those ports.
"""
from pathlib import Path

from .development_five_gates_v1 import require, global_claim_ref
from .development_hp_qa_process_v1 import encode, read_record, regular, sha, write_once
from .development_conditional_codex_supervisor_v1 import lock, decide
from . import development_hp_independent_qa_v1 as qa
from .recovery_registry import lookup_mechanism

KIND = "hp_native_creative_launcher"
SIGNATURE = "HP_CONDITIONAL_CREATIVE_DISPATCH_WITHOUT_REAL_ENTITLEMENT_OR_USAGE"
MECHANISM = "EXACT_NATIVE_CAPABILITY_USAGE_CLAIM_ORIGINAL_PROCESS_NO_REPLAY"


class BoundedLauncher:
    def __init__(self, root, ports):
        require(lookup_mechanism(KIND, SIGNATURE) == MECHANISM, "HP_NATIVE_LAUNCHER_NOT_REGISTERED")
        self.root, self.ports = regular(Path(root), directory=True), ports

    def recover_quota(self, original):
        """Explicit same-task recovery, separate from distinct creative admission.

        Existing installed ports do not supply this capability. Missing ports
        hold; neither a tick nor JSON can enroll or authorize them. A reviewed
        controller must bind independent original-evidence and native stdio/
        resume ports, counting a resume as a model invocation under its quota.
        """
        from .development_codex_quota_recovery_v1 import QuotaResumeRecovery
        names = ("verify_original", "verify_authority", "verify_state_root", "worktree",
                 "reconcile", "resume_argv", "read_budget", "verify_budget", "now",
                 "launch_resume", "original_resume", "verify_resume")
        if not all(callable(getattr(self.ports, name, None)) for name in names):
            return dict(status="HELD", reason="HP_QUOTA_RECOVERY_NATIVE_PORTS_NOT_ENROLLED",
                        model_requests=0, independent_acceptance=False)
        return QuotaResumeRecovery(self.root, self.ports).run(original)

    def run(self, snapshot):
        with lock(self.root):
            # Healthy checks, local stages and registered repairs terminate here
            # before reading entitlement, reserving usage or touching a provider.
            decision = decide(snapshot)
            if decision["action"] != "CODEX":
                return dict(decision, provider_calls=0, mock_effects=self.ports.mock_effects)
            task = decision["task"]
            require(task["source_main_sha"] == self.ports.current_main(), "HP_LAUNCHER_MAIN_DRIFT")
            path = self.root / (task["task_id"] + ".intent.json")
            identity = dict(task=task, owner_pc="HP", source=task["source_main_sha"])
            if path.exists():
                require(read_record(path) == identity, "HP_LAUNCHER_ORIGINAL_TASK_CHANGED")
                # A missing original result remains uncertain, even if no
                # process appears live. Never repeat budget/claim/provider calls.
                return self.verify(task, self.ports.original(task, sha(encode(identity))), reconciled=True)
            prior = list(self.root.glob("*.intent.json"))
            require(len(prior) < 128, "HP_LAUNCHER_JOURNAL_BOUND")
            for original_path in prior:
                old = read_record(original_path)
                require(original_path.name == old["task"]["task_id"] + ".intent.json", "HP_LAUNCHER_PRIOR_IDENTITY")
                self.verify(old["task"], self.ports.original(old["task"], sha(encode(old))), reconciled=True)
            require(self.ports.worker_state() == "ABSENT", "HP_LAUNCHER_ONE_ACTIVE_WORKER")
            capability = self.ports.entitlement(task)
            require(capability["source_main_sha"] == task["source_main_sha"]
                    and capability["owner_pc"] == "HP" and capability["task_id"] == task["task_id"]
                    and capability["revoked"] is False and capability["current_identity_verified"] is True
                    and capability["allowed_purpose"] == task["purpose"]
                    and self.ports.verify_entitlement(capability, task) is True,
                    "HP_LAUNCHER_REAL_SOURCE_BOUND_OWNER_ENTITLEMENT_REQUIRED")
            usage = self.ports.usage(capability)
            require(type(usage["limit"]) is int and type(usage["used"]) is int
                    and 0 <= usage["used"] < usage["limit"]
                    and qa.SHA.fullmatch(usage["original_sha256"])
                    and self.ports.verify_usage(usage, capability) is True,
                    "HP_LAUNCHER_ACTUAL_USAGE_ALLOWANCE_REQUIRED")
            write_once(path, encode(identity))
            key = sha(encode(identity))
            # All three effects share the original durable intent. A crash at
            # any boundary enters original() above, without another launch.
            reservation = self.ports.reserve_usage(capability, usage, key)
            require(self.ports.verify_reservation(reservation, capability, usage, key) is True,
                    "HP_LAUNCHER_USAGE_RESERVATION_UNCERTAIN")
            claim = self.ports.claim(task, key)
            require(claim["status"] == "REMOTE_TASK_CLAIM_VERIFIED"
                    and claim["main_sha"] == task["source_main_sha"]
                    and claim["ref"] == global_claim_ref(task["task_id"])
                    and self.ports.verify_claim(claim, task, key) is True, "HP_LAUNCHER_ATOMIC_CLAIM_REQUIRED")
            require(self.ports.current_main() == task["source_main_sha"]
                    and self.ports.worker_state() == "ABSENT"
                    and self.ports.verify_entitlement(capability, task) is True,
                    "HP_LAUNCHER_REVOKED_STALE_OR_ACTIVE_BEFORE_START")
            self.ports.launch(task, key)  # fixed native argv owned by reviewed port
            return self.verify(task, self.ports.original(task, key), reconciled=False)

    def verify(self, task, original, *, reconciled):
        require(original["task"] == task and original["claim_verified"] is True
                and self.ports.verify_original(original) is True,
                "HP_LAUNCHER_ORIGINAL_EFFECT_CUSTODY_REQUIRED")
        process = qa.verify_process(regular(Path(original["process_folder"]), directory=True))
        require(process["start"]["pid"] > 0 and process["start"]["creation_100ns"] > 0
                and process["terminal"]["terminal"]["exit_code"] == 0,
                "HP_LAUNCHER_NATIVE_START_AND_TERMINAL_REQUIRED")
        if not self.ports.mock_effects:
            intent = read_record(Path(original["process_folder"]) / "intent.json")
            require(intent["independent_requested"] is True, "HP_LAUNCHER_AUTHOR_PROCESS_IS_NOT_INDEPENDENT")
        return dict(action="VERIFIED_DISPATCH", task_id=task["task_id"],
                    original_sha256=sha(encode(original)), actual_start=process["start"],
                    terminal_sha256=sha(regular(Path(original["process_folder"]) / "terminal.json").read_bytes()),
                    reconciled=reconciled, mock_effects=self.ports.mock_effects,
                    provider_calls=0 if self.ports.mock_effects or reconciled else 1)


def capability_status():
    return dict(state="MISSING_PERMISSION", codex_enabled=False, launcher_provisioned=False,
                quota_recovery_provisioned=False,
                actual_usage_allowance=None, reason="HP_REVIEWED_NATIVE_LAUNCHER_AND_ENTITLEMENT_NOT_PROVISIONED",
                next="Owner decides exact source/task purpose, executable, finite usage ceiling, expiry and revocation. Independent reviewer verifies fixed native ports before protected release and new guarded approval.")


def recover(launcher, snapshot):
    return launcher.run(snapshot)
