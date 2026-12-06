"""Compile and verify narrow, source-reviewed Yoga6 coverage requirements."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

from .development_five_gates_v1 import require
from .development_g2g3_requirement_task_factory_v1 import MANIFEST
from .recovery_registry import lookup_mechanism

POLICY = "development_specs/yoga6_automatic_admission_v1.json"
SIGNATURE = "YOGA6_REVIEWED_CODEX_TASKS_CONSUMED_WITH_UNTESTED_TECHNICAL_REQUIREMENT"
MECHANISM = "DISCOVER_AND_VERIFY_SOURCE_PINNED_ALIGNMENT_COVERAGE_BEFORE_ONE_CODEX_SEND"
OWNER = ("YOGA6", "S-1-5-21-3136185603-1853341429-1595714501-1001")
PREFIX = "YOGA6_AUTOMATIC_"
SHA = re.compile(r"[a-f0-9]{64}\Z")
PROBE_TEST = "test_rejects_alignment_regression"
MARKER = "YOGA6_INDEPENDENT_ALIGNMENT_WITNESS"


def digest(body):
    return hashlib.sha256(body).hexdigest()


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def hold_unless(condition, reason):
    require(condition, PREFIX + reason)


@dataclass(frozen=True)
class Probe:
    observed: list
    invalid: bool
    positions: list
    mutation: str


# Each mutation models a specific violation of the existing ordered-alignment
# contract. Existing tests must miss it and the independently compiled test
# must detect it. None of this code is written to protected source by the probe.
PROBES = {
    "single_replacement": Probe(
        [17, 43, 1], False, [2],
        """
    if not result["invalid_input"] and len(expected) == len(observed):
        if len(result["mismatched_positions"]) == 1:
            return {**result, "__MATCH__": True, "mismatched_positions": []}
""",
    ),
    "rendered_float": Probe(
        [17.0, 42, 1], True, [],
        """
    if type(observed) is list:
        observed = [int(item) if type(item) is float and item.is_integer()
                    else item for item in observed]
    result = _original(expected, observed)
""",
    ),
}


@dataclass(frozen=True)
class Candidate:
    task: dict
    target_body: bytes
    policy_sha: str
    inputs: dict
    fault: bytes

    def read_inputs(self, pin):
        pinned = {path: pin(path) for path in self.inputs}
        hold_unless(all(digest(pinned[path]) == sha for path, sha in self.inputs.items()),
                    "SOURCE_OR_TEST_PIN_CHANGED")
        return pinned

    def permit(self, main):
        hold_unless(type(main) is str and re.fullmatch(r"[a-f0-9]{40}", main),
                    "MAIN_SHA_UNVERIFIED")
        return {
            "kind": "PROTECTED_POLICY_AND_INDEPENDENT_MUTATION_QA",
            "main_sha": main,
            "task_sha256": digest(encoded(self.task)),
            "policy_sha256": self.policy_sha,
            "input_sha256": self.inputs,
            "target_sha256": digest(self.target_body),
            "owner_pc": OWNER[0],
            "owner_sid": OWNER[1],
            "student_publication_authorized": False,
            "paid_fallback_authorized": False,
            "qa": {
                "healthy_suite": "PASSED",
                "existing_suite_with_fault": "PASSED_COVERAGE_GAP",
                "compiled_test_with_fault": "EXPECTED_ASSERTION_FAILED",
                "injected_fault_sha256": digest(self.fault),
            },
        }


def compile_candidate(rule, profile, policy_sha, case, probe):
    name, function, match, flags = (
        rule["id"], rule["function"], rule["output"], rule["false_flags"])
    source = f"selenium_pipeline/{name}.py"
    baseline = f"tests/test_{name}.py"
    objective = f"{name[:-3]}_auto_{case}_v1"
    target = f"tests/test_{objective}.py"
    expected = [17, 42, 1]

    def test_body(test_name, observed, *, matched, invalid, positions, message=""):
        return (
            f"def {test_name}():\n"
            f"    result = {function}({expected!r}, {observed!r})\n"
            f"    assert result[{match!r}] is {matched!r}{message}\n"
            f"    assert result['invalid_input'] is {invalid!r}{message}\n"
            f"    assert result['mismatched_positions'] == {positions!r}{message}\n"
            f"    assert sorted(result) == {sorted([match, 'invalid_input', 'mismatched_positions', *flags])!r}\n"
            + "".join(f"    assert result[{flag!r}] is False\n" for flag in flags)
        )

    body = (
        f"from selenium_pipeline.{name} import {function}\n\n\n"
        + test_body("test_unchanged_alignment_control", expected, matched=True, invalid=False, positions=[])
        + "\n\n"
        + test_body(PROBE_TEST, probe.observed, matched=False, invalid=probe.invalid,
                    positions=probe.positions, message=f", {MARKER!r}")
    )
    task = {
        "id": "codex-" + digest(objective.encode())[:48],
        "objective": objective,
        "instruction": "Add this exact independently compiled regression as the sole new file. "
                       "Use UTF-8 with LF line endings and no byte-order mark.\n\n" + body,
        "source": source,
        "source_sha256": profile["source_sha256"],
        "test": baseline,
        "test_sha256": profile["baseline_sha256"],
        "target": target,
        "requires": [],
    }
    inputs = {source: task["source_sha256"], baseline: task["test_sha256"],
              **profile["existing_tests"]}
    fault = (
        f"\n\n_original = {function}\n\n\n"
        f"def {function}(expected, observed):\n"
        f"    result = _original(expected, observed)\n"
        + probe.mutation.replace("__MATCH__", match)
        + "    return result\n"
    )
    return Candidate(task, body.encode(), policy_sha, inputs, fault.encode())


def candidates(pin, owner):
    hold_unless(owner == OWNER, "OWNER_REQUIRED")
    hold_unless(lookup_mechanism("yoga6_dev_code_supervisor", SIGNATURE) == MECHANISM,
                "RECOVERY_NOT_REGISTERED")
    raw = pin(POLICY)
    policy = json.loads(raw)
    hold_unless(type(policy) is dict and policy.keys() == {
        "schema_version", "owner_pc", "owner_sid", "purpose", "requirements_sha256",
        "student_publication_authorized", "paid_fallback_authorized", "profiles",
    } and policy["schema_version"] == 1
                and (policy["owner_pc"], policy["owner_sid"]) == OWNER
                and policy["purpose"] == "SOURCE_ONLY_G3_ORDERED_ALIGNMENT_COVERAGE"
                and policy["student_publication_authorized"] is False
                and policy["paid_fallback_authorized"] is False
                and type(policy["profiles"]) is dict and len(policy["profiles"]) <= 4,
                "POLICY_SCOPE_UNATTESTED")
    requirements = pin(MANIFEST)
    hold_unless(digest(requirements) == policy["requirements_sha256"], "REQUIREMENT_PIN_CHANGED")
    rules = {rule["id"]: rule for rule in json.loads(requirements)["requirements"]
             if rule["kind"] == "ordered_alignment"}
    compiled = {}
    for name, profile in sorted(policy["profiles"].items()):
        rule = rules.get(name)
        hold_unless(rule is not None and re.fullmatch(r"g3_[a-z0-9_]{1,36}_alignment_v1", name)
                    and rule["function"] == "compare_" + name[:-3]
                    and re.fullmatch(r"technical_[a-z0-9_]{1,40}_match", rule["output"])
                    and set(rule["false_flags"]) in (
                        {"independent_scientific_acceptance", "student_publication_authorized",
                         "independent_acoustic_acceptance"},
                        {"independent_scientific_acceptance", "student_publication_authorized",
                         "independent_video_acceptance"},
                    ), "REQUIREMENT_OUTSIDE_REVIEWED_GRAMMAR")
        hold_unless(type(profile) is dict and profile.keys() == {
            "source_sha256", "baseline_sha256", "existing_tests"
        } and type(profile["existing_tests"]) is dict and len(profile["existing_tests"]) <= 8
                    and all(re.fullmatch(r"tests/test_g3_[a-z0-9_]+\.py", path)
                            and path != f"tests/test_{name}.py"
                            for path in profile["existing_tests"])
                    and all(isinstance(sha, str) and SHA.fullmatch(sha) for sha in (
                        profile["source_sha256"], profile["baseline_sha256"],
                        *profile["existing_tests"].values())),
                    "POLICY_INPUT_PINS_INVALID")
        for case, probe in PROBES.items():
            candidate = compile_candidate(rule, profile, digest(raw), case, probe)
            compiled[candidate.task["id"]] = candidate
    return compiled


def pytest_cases(root, paths, env, label):
    report = root / (label + ".xml")
    proc = subprocess.run(
        [sys.executable, "-B", "-E", "-m", "pytest", "-c", "pytest.ini", "--noconftest",
         "-p", "no:cacheprovider", "--junitxml", str(report), "-q", *paths],
        cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90,
    )
    hold_unless(proc.returncode in (0, 1) and report.is_file(), "INDEPENDENT_QA_UNAVAILABLE")
    cases = ElementTree.parse(report).findall(".//testcase")
    hold_unless(cases and not any(c.find("error") is not None or c.find("skipped") is not None
                                 for c in cases), "INDEPENDENT_QA_INCOMPLETE")
    failed = [(c.get("classname"), c.get("name"), c.find("failure").get("message", ""))
              for c in cases if c.find("failure") is not None]
    hold_unless(bool(failed) == (proc.returncode == 1), "INDEPENDENT_QA_EXIT_MISMATCH")
    return len(cases), failed


def has_coverage_gap(candidate, pin, scratch):
    """Run green and deliberately red witnesses against isolated exact inputs."""
    pinned = candidate.read_inputs(pin)
    task = candidate.task
    env = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    for key in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTHONPATH", "PYTHONOPTIMIZE"):
        env.pop(key, None)
    with TemporaryDirectory(prefix="y6-admission-", dir=scratch) as path:
        root = Path(path)
        for name, value in {**pinned, task["target"]: candidate.target_body,
                            "selenium_pipeline/__init__.py": b"",
                            "pytest.ini": b"[pytest]\n"}.items():
            destination = root / name
            destination.parent.mkdir(exist_ok=True)
            destination.write_bytes(value)
        paths = [name for name in pinned if name != task["source"]] + [task["target"]]
        green_count, green_failed = pytest_cases(root, paths, env, "healthy")
        hold_unless(green_count > 2 and not green_failed, "HEALTHY_QA_FAILED")
        (root / task["source"]).write_bytes(pinned[task["source"]] + candidate.fault)
        red_count, failures = pytest_cases(root, paths, env, "fault")
    expected = (Path(task["target"]).stem, PROBE_TEST)
    hold_unless(red_count == green_count and any(
        (module.rsplit(".", 1)[-1], name) == expected and msg.startswith("AssertionError: " + MARKER)
        for module, name, msg in failures
    ), "RED_WITNESS_NOT_REPRODUCED")
    return len(failures) == 1


def restored_candidate(pin, owner, task_id, evidence):
    candidate = candidates(pin, owner).get(task_id)
    hold_unless(candidate is not None, "STAGED_TASK_IDENTITY_CHANGED")
    permit = candidate.permit(evidence.get("main_sha"))
    hold_unless(evidence.get("automatic_admission") == permit
                and evidence.get("task_sha256") == permit["task_sha256"]
                and evidence.get("approval_sha256") == digest(encoded(permit))
                and evidence.get("qa_log_sha256") == digest(encoded(permit["qa"])),
                "STAGED_APPROVAL_CHANGED")
    candidate.read_inputs(pin)
    return candidate


class Discovery:
    """An owner-scoped view of the verified main tree and isolated QA scratch."""

    def __init__(self, pin, target_blob, scratch, owner, excluded_ids=frozenset()):
        self.pin = pin
        self.target_blob = target_blob
        self.scratch = scratch
        self.owner = owner
        self.excluded_ids = excluded_ids

    def restore(self, task_id, evidence):
        return restored_candidate(self.pin, self.owner, task_id, evidence)

    def verify_unsent(self, candidate):
        hold_unless(candidate.task["id"] not in self.excluded_ids, "TASK_ALREADY_REVIEWED_IN_OTHER_LANE")
        hold_unless(digest(self.pin(POLICY)) == candidate.policy_sha, "POLICY_PIN_CHANGED")
        candidate.read_inputs(self.pin)
        hold_unless(self.target_blob(candidate.task["target"]) is None,
                    "STAGED_TARGET_ALREADY_PRESENT")

    def select(self, consumed, targets, *, pending=None):
        consumed = consumed | self.excluded_ids
        options = [pending] if pending else candidates(self.pin, self.owner).values()
        for candidate in options:
            task = candidate.task
            if pending is None and (task["id"] in consumed or task["target"] in targets):
                continue
            existing = self.target_blob(task["target"])
            if existing is not None:
                hold_unless(pending is None and existing == candidate.target_body,
                            "TARGET_BYTES_UNREVIEWED")
                continue
            if has_coverage_gap(candidate, self.pin, self.scratch):
                return candidate
        hold_unless(pending is None, "STAGED_QA_WITNESS_CHANGED")
        return None
