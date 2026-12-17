"""Executable HP local-first workflow, called by the installed Scheduler guard.

The native owner supplies custody, not caller-selected callbacks or commands.
Every effect is fixed below. Original QA receipts are read again on restart;
missing terminal evidence never becomes permission to relaunch a child.
"""
from pathlib import Path
import json
import os

from . import development_conditional_codex_supervisor_v1 as policy
from . import development_hp_independent_qa_v1 as qa
from .development_hp_qa_process_v1 import encode, sha, read_record, regular, write_once
from .development_five_gates_v1 import require
from .development_zeno_governor_v1 import observe as observe_governor
from .recovery_registry import lookup_mechanism
from .development_hp_bounded_launcher_v1 import capability_status

KIND = "hp_native_engineering_integration"
SIGNATURE = "HP_REVIEWED_SCHEDULER_AND_LOCAL_FIRST_POLICY_NOT_BOUND_TO_NATIVE_WORKFLOW"
MECHANISM = "GUARDED_RECURRING_NATIVE_QA_RECOVERY_AND_ORIGINAL_EFFECT_READBACK"
PLAN = "development_specs/hp_native_engineering_workflow_v1.json"


def load_plan(source, manifest):
    raw = regular(Path(source) / PLAN).read_bytes()
    require(sha(raw) == manifest["files"][PLAN], "HP_WORKFLOW_PROTECTED_PLAN_DRIFT")
    plan = json.loads(raw)
    require(set(plan) == {"schema", "content_tasks_enabled", "codex_enabled", "steps"}
            and plan["schema"] == 1 and plan["content_tasks_enabled"] is False
            and plan["codex_enabled"] is False, "HP_WORKFLOW_PROVIDER_OR_CONTENT_AUTHORITY_REQUIRED")
    require(type(plan["steps"]) is list and 1 <= len(plan["steps"]) <= 8, "HP_WORKFLOW_STEP_BOUND")
    ids = []
    for step in plan["steps"]:
        require(set(step) == {"id", "stage", "tests"}
                and qa.TASK.fullmatch(step["id"]), "HP_WORKFLOW_STEP_SCHEMA")
        require(step["stage"] in {"RUN_INDEPENDENT_WINDOWS_TESTS", "REVIEW_SOURCE", "VERIFY_EXACT_CI", "GUARDED_REFRESH"},
                "HP_WORKFLOW_UNREVIEWED_STAGE")
        if step["stage"] == "RUN_INDEPENDENT_WINDOWS_TESTS":
            qa.test_paths(source, step["tests"])
            require(all(name in manifest["files"] for name in step["tests"]), "HP_WORKFLOW_UNREVIEWED_TEST")
        else:
            require(step["tests"] == [], "HP_WORKFLOW_UNEXPECTED_TESTS")
        ids.append(step["id"])
    require(len(ids) == len(set(ids)), "HP_WORKFLOW_DISTINCT_SUCCESSOR_REQUIRED")
    return plan


class Workflow:
    """One real entrypoint for Scheduler ticks and fixture acceptance.

    Only NativeOwner is constructed by the installed guard. Tests instantiate
    this class with a fixture owner and retain the author's actual token in
    child receipts; those runs are never labeled independent acceptance.
    """
    def __init__(self, owner, plan):
        require(lookup_mechanism(KIND, SIGNATURE) == MECHANISM, "HP_NATIVE_WORKFLOW_NOT_REGISTERED")
        self.owner, self.plan = owner, plan
        self.source, self.root = owner.source, owner.workflow
        self.selected = None

    def effect_path(self, key):
        require(policy.matches(key, "[a-f0-9]{64}"), "HP_WORKFLOW_INTENT_ID")
        return self.root / (key + ".effect.json")

    def request(self, step):
        return self.owner.qa_request(step)

    def verify_original(self, step, effect):
        require(effect["step"] == step and effect["main"] == self.owner.manifest["head"], "HP_WORKFLOW_ORIGINAL_SOURCE_DRIFT")
        if step["stage"] == "RUN_INDEPENDENT_WINDOWS_TESTS":
            request = self.request(step)
            job = Path(request["state_root"]) / request["task"]
            result = read_record(job / "result.json")
            require(sha(regular(job / "result.json").read_bytes()) == effect["original_sha256"], "HP_WORKFLOW_QA_RESULT_DRIFT")
            qa.verify_result(job, result)
            require(result["status"] == "PASSED" and result["source_unchanged"]
                    and result["identity"]["source_sha256"] == request["expected_source_sha256"]
                    and result["identity"]["tests"] == step["tests"]
                    and result["identity"]["task"] == request["task"]
                    and result["identity"]["independent"] == request["independent"], "HP_WORKFLOW_QA_NOT_ACCEPTED")
            starts = [read_record(job / name / "start.json") for name in result["processes"]]
            require(starts and all(s.get("pid", 0) > 0 and s.get("creation_100ns", 0) > 0 for s in starts),
                    "HP_WORKFLOW_ACTUAL_WORKER_START_REQUIRED")
            if request["independent"]:
                require(result["independent_native_execution"], "HP_WORKFLOW_ORDINARY_QA_REQUIRED")
        else:
            proof = self.owner.read_stage(step["stage"])
            require(sha(encode(proof)) == effect["original_sha256"], "HP_WORKFLOW_ORIGINAL_STAGE_DRIFT")
        return True

    def completed(self, step):
        path = self.root / (step["id"] + ".accepted.json")
        if not path.exists():
            return False
        effect = read_record(path)
        self.verify_original(step, effect)
        return True

    def observe(self):
        worker = self.owner.worker_state()
        self.selected = next((s for s in self.plan["steps"] if not self.completed(s)), None)
        evidence = {"main": self.owner.manifest["head"], "plan": self.plan, "step": self.selected}
        return {"main_sha": self.owner.manifest["head"], "local_sha": self.owner.manifest["head"],
                "evidence_sha256": sha(encode(evidence)), "effect_id_sha256": sha(encode(evidence)),
                "owner_pc": "HP", "source_attested": True, "owner_attested": True,
                "owner_acl_attested": True, "engineering_authorized": True, "unsafe_or_unauthorized": False,
                "worker_state": worker, "worker_stale": False, "uncertain_effect": worker == "UNKNOWN",
                "terminal_reconciled": worker != "UNKNOWN", "registered_repair": None,
                "local_stage": self.selected["stage"] if self.selected else None,
                "creative_task": None, "actual_budget_available": False}

    def perform(self, decision, intent):
        step = self.selected
        require(step is not None and decision["stage"] == step["stage"], "HP_WORKFLOW_DECISION_DRIFT")
        mapping = self.root / (intent + ".task.json")
        write_once(mapping, encode({"step": step, "main": self.owner.manifest["head"]}))
        if step["stage"] == "RUN_INDEPENDENT_WINDOWS_TESTS":
            request = self.request(step)
            if callable(getattr(self.owner, "start_qa", None)):
                state = self.owner.start_qa(request, intent)
                if state["status"] == "RUNNING": raise policy.LocalStageRunning(state)
                require(state["status"] == "TERMINAL", "HP_WORKFLOW_LONG_QA_UNCERTAIN_NO_REPLAY")
                require(state["proof"]["terminal"]["terminal"]["exit_code"] == 0, "HP_WORKFLOW_LONG_QA_FAILED")
            else:
                self.owner.run_qa(request)  # Fixture/legacy synchronous port only.
            original = regular(Path(request["state_root"]) / request["task"] / "result.json").read_bytes()
        else:
            original = encode(self.owner.read_stage(step["stage"]))
        effect = {"step": step, "main": self.owner.manifest["head"], "intent_sha256": intent,
                  "original_sha256": sha(original)}
        self.verify_original(step, effect)
        write_once(self.effect_path(intent), encode(effect))
        return effect

    def reconcile(self, item, intent):
        mapping = read_record(self.root / (intent + ".task.json"))
        require(mapping["main"] == self.owner.manifest["head"] and mapping["step"] in self.plan["steps"],
                "HP_WORKFLOW_PENDING_MAPPING_DRIFT")
        step = mapping["step"]
        require(item["decision"]["stage"] == step["stage"], "HP_WORKFLOW_ORIGINAL_DECISION_DRIFT")
        path = self.effect_path(intent)
        if path.exists():
            return read_record(path)
        # Read only the original effect. Never call run_qa or a stage writer.
        if step["stage"] == "RUN_INDEPENDENT_WINDOWS_TESTS":
            request = self.request(step)
            if callable(getattr(self.owner, "observe_qa", None)):
                state = self.owner.observe_qa(intent)
                if state["status"] == "RUNNING": raise policy.LocalStageRunning(state)
                require(state["status"] == "TERMINAL", "HP_WORKFLOW_LONG_QA_UNCERTAIN_NO_REPLAY")
                require(state["proof"]["terminal"]["terminal"]["exit_code"] == 0, "HP_WORKFLOW_LONG_QA_FAILED")
            original = regular(Path(request["state_root"]) / request["task"] / "result.json").read_bytes()
        else:
            original = encode(self.owner.read_stage(step["stage"]))
        effect = {"step": step, "main": self.owner.manifest["head"], "intent_sha256": intent,
                  "original_sha256": sha(original)}
        self.verify_original(step, effect)
        write_once(path, encode(effect))
        return effect

    def verify(self, decision, intent, receipt):
        saved = read_record(self.effect_path(intent))
        require(receipt == saved and saved["intent_sha256"] == intent
                and decision["stage"] == saved["step"]["stage"], "HP_WORKFLOW_EFFECT_RECEIPT_DRIFT")
        self.verify_original(saved["step"], saved)
        accepted = self.root / (saved["step"]["id"] + ".accepted.json")
        if not accepted.exists():
            write_once(accepted, encode(saved))
        require(read_record(accepted) == saved, "HP_WORKFLOW_ACCEPTED_RECEIPT_DRIFT")
        return {"verified": True, "intent_sha256": intent, "receipt_sha256": sha(encode(saved)),
                "effect_status": "SUCCEEDED", "codex_invocations": 0}

    def forbidden_provider(self, *_):
        # This release has no reviewed HP Codex budget/launcher capability.
        # Never borrow Yoga6 credentials, provider limits or claim authority.
        raise ValueError("HP_REVIEWED_CREATIVE_TASK_BUDGET_AND_NATIVE_LAUNCHER_REQUIRED")

    def cycle(self):
        outcomes = []
        with self.owner.locked_context():
            self.owner.check_enabled()
            observe_governor(state_dir=self.owner.governor, main_sha=self.owner.manifest["head"],
                summary={"status": "HP_NATIVE_LOCAL_FIRST_CYCLE", "provider_sends": 0,
                         "student_publication_authorized": False})
            for _ in range(len(self.plan["steps"]) + 2):
                outcome = policy.tick(repo=self.source, state_dir=self.root, observe=self.observe,
                    current_main=self.owner.current_main, local_step=self.perform,
                    repair_step=self.forbidden_provider, codex_step=self.forbidden_provider,
                    verify=self.verify, reconcile_pending=self.reconcile)
                outcomes.append(outcome)
                if outcome["action"] not in ("VERIFIED", "VERIFIED_RECONCILIATION"):
                    break
            body = {"status": "HELD" if all(self.completed(s) for s in self.plan["steps"]) else outcomes[-1]["action"],
                    "reason": "REVIEWED_LOCAL_WORK_EXHAUSTED_CREATIVE_AUTHORITY_NOT_PROVISIONED" if
                              all(self.completed(s) for s in self.plan["steps"]) else outcomes[-1]["reason"],
                    "outcomes": outcomes, "creative_capability": capability_status(), "provider_calls": 0, "academic_progress": False,
                    "protected_merge": False, "owner_refreshed": False, "student_publication_authorized": False}
            raw = encode(body)
            path = self.root / (sha(raw) + ".cycle.json")
            if not path.exists():
                write_once(path, raw)
            return body


def recover(workflow):
    return workflow.cycle()
