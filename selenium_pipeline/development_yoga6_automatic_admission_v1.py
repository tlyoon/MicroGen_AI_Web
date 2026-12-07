"""Compile and verify narrow, source-reviewed Yoga6 coverage requirements."""
from __future__ import annotations

from dataclasses import dataclass
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

from .development_five_gates_v1 import ContinuityHold, require
from .development_g2g3_requirement_task_factory_v1 import MANIFEST, STATUS as REQUIREMENT_STATUS
from .development_yoga6_technical_frontier_v1 import (
    PROBES as FRONTIER_PROBES, compile_case as compile_frontier_case,
    TEST as FRONTIER_TEST, MARKER as FRONTIER_MARKER,
)
from .recovery_registry import lookup_mechanism

POLICY = "development_specs/yoga6_automatic_admission_v1.json"
SIGNATURE = "YOGA6_REVIEWED_CODEX_TASKS_CONSUMED_WITH_UNTESTED_TECHNICAL_REQUIREMENT"
MECHANISM = "DISCOVER_AND_VERIFY_SOURCE_PINNED_ALIGNMENT_COVERAGE_BEFORE_ONE_CODEX_SEND"
SET_SIGNATURE = "YOGA6_ALIGNMENT_EXHAUSTED_WITH_UNTESTED_SET_COVERAGE"
SET_MECHANISM = "DISCOVER_SOURCE_PINNED_G2G3_SET_COVERAGE_BEFORE_ONE_CODEX_SEND"
FRONTIER_SIGNATURE = "YOGA6_REVIEWED_G2G3_REQUIREMENTS_NOT_INCLUDED_IN_FINITE_TASK_POLICY"
FRONTIER_MECHANISM = "VERIFY_ADDITIONAL_SOURCE_PINNED_REQUIREMENT_FAMILIES_WITH_MUTATION_QA"
OWNER = ("YOGA6", "S-1-5-21-3136185603-1853341429-1595714501-1001")
PREFIX = "YOGA6_AUTOMATIC_"
SHA = re.compile(r"[a-f0-9]{64}\Z")
COMMIT = re.compile(r"[a-f0-9]{40}\Z")
PROBE_TEST = "test_rejects_alignment_regression"
MARKER = "YOGA6_INDEPENDENT_ALIGNMENT_WITNESS"


def digest(body):
    return hashlib.sha256(body).hexdigest()


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def hold_unless(condition, reason):
    require(condition, PREFIX + reason)


def witness_names(is_set, objective=""):
    if any(objective.endswith("_auto_" + case + "_v1")
           for cases in FRONTIER_PROBES.values() for case in cases):
        return FRONTIER_TEST, FRONTIER_MARKER
    if is_set:
        return "test_rejects_set_coverage_regression", "YOGA6_INDEPENDENT_SET_COVERAGE_WITNESS"
    return PROBE_TEST, MARKER


@dataclass(frozen=True)
class Probe:
    observed: list
    invalid: bool
    differences: dict
    mutation: str


# Each mutation models a specific violation of the existing ordered-alignment
# contract. Existing tests must miss it and the independently compiled test
# must detect it. None of this code is written to protected source by the probe.
ALIGNMENT_PROBES = {
    "single_replacement": Probe(
        [17, 43, 1], False, {"mismatched_positions": [2]},
        """
    if not result["invalid_input"] and len(expected) == len(observed):
        if len(result["mismatched_positions"]) == 1:
            return {**result, "__MATCH__": True, "mismatched_positions": []}
""",
    ),
    "rendered_float": Probe(
        [17.0, 42, 1], True, {"mismatched_positions": []},
        """
    if type(observed) is list:
        observed = [int(item) if type(item) is float and item.is_integer()
                    else item for item in observed]
    result = _original(expected, observed)
""",
    ),
}

# Both set directions come from the same contract. The original tests already
# catch the added-ID fault. Only an uncovered direction may produce a task.
SET_IDS = ["Fig_8-4", "8.3A"]
SET_PROBES = {
    "set_missing_only": Probe(
        ["Fig_8-4"], False, {"missing_ids": ["8.3A"], "unexpected_ids": []},
        """
    if result["missing_ids"] and not result["unexpected_ids"]:
        return {**result, "__MATCH__": True, "missing_ids": []}
""",
    ),
    "set_unexpected_only": Probe(
        ["8.3A", "Fig_8-4", "8.7"], False, {"missing_ids": [], "unexpected_ids": ["8.7"]},
        """
    if result["unexpected_ids"] and not result["missing_ids"]:
        return {**result, "__MATCH__": True, "unexpected_ids": []}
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
    reviewed_base: str | None = None

    def read_inputs(self, pin):
        try:
            pinned = {path: pin(path) for path in self.inputs}
        except (KeyError, OSError, subprocess.SubprocessError) as exc:
            raise ContinuityHold(PREFIX + "SOURCE_OR_TEST_PIN_UNAVAILABLE") from exc
        hold_unless(all(digest(pinned[path]) == sha for path, sha in self.inputs.items()),
                    "SOURCE_OR_TEST_PIN_CHANGED")
        return pinned

    def permit(self, main):
        hold_unless(type(main) is str and COMMIT.fullmatch(main),
                    "MAIN_SHA_UNVERIFIED")
        permit = {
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
        if self.reviewed_base is not None:
            permit["reviewed_base_sha"] = self.reviewed_base
        return permit


def compile_candidate(rule, profile, policy_sha, case, probe, *, reviewed_base=None,
                      requirements_sha=None):
    name, function, match, flags = (
        rule["id"], rule["function"], rule["output"], rule["false_flags"])
    source = f"selenium_pipeline/{name}.py"
    baseline = f"tests/test_{name}.py"
    objective = f"{name[:-3]}_auto_{case}_v1"
    target = f"tests/test_{objective}.py"
    is_set = rule["kind"] == "set_coverage"
    expected = SET_IDS if is_set else [17, 42, 1]
    control = SET_IDS[::-1] if is_set else expected
    control_name = "test_unchanged_set_coverage_control" if is_set else "test_unchanged_alignment_control"
    probe_test, marker = witness_names(is_set)

    def test_body(test_name, observed, *, matched, invalid, differences, message=""):
        return (
            f"def {test_name}():\n"
            f"    result = {function}({expected!r}, {observed!r})\n"
            f"    assert result[{match!r}] is {matched!r}{message}\n"
            f"    assert result['invalid_input'] is {invalid!r}{message}\n"
            + "".join(f"    assert result[{key!r}] == {value!r}{message}\n"
                      for key, value in differences.items())
            + f"    assert sorted(result) == {sorted([match, 'invalid_input', *differences, *flags])!r}\n"
            + "".join(f"    assert result[{flag!r}] is False\n" for flag in flags)
        )

    if rule["kind"] in FRONTIER_PROBES:
        body_bytes, frontier_fault = compile_frontier_case(rule, case)
        body = body_bytes.decode("utf8")
    else:
        body = (
            f"from selenium_pipeline.{name} import {function}\n\n\n"
            + test_body(control_name, control, matched=True, invalid=False,
                        differences=dict.fromkeys(probe.differences, []))
            + "\n\n"
            + test_body(probe_test, probe.observed, matched=False, invalid=probe.invalid,
                        differences=probe.differences, message=f", {marker!r}")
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
    if reviewed_base is not None:
        inputs[MANIFEST] = requirements_sha
    if rule["kind"] in FRONTIER_PROBES:
        fault = frontier_fault
    else:
        fault = (
            f"\n\n_original = {function}\n\n\n"
            f"def {function}(expected, observed):\n"
            f"    result = _original(expected, observed)\n"
            + probe.mutation.replace("__MATCH__", match)
            + "    return result\n"
        ).encode()
    return Candidate(task, body.encode(), policy_sha, inputs, fault, reviewed_base)


def candidates(pin, owner):
    hold_unless(owner == OWNER, "OWNER_REQUIRED")
    hold_unless(lookup_mechanism("yoga6_dev_code_supervisor", SIGNATURE) == MECHANISM,
                "RECOVERY_NOT_REGISTERED")
    raw = pin(POLICY)
    policy = json.loads(raw)
    common = {
        "schema_version", "owner_pc", "owner_sid", "purpose", "requirements_sha256",
        "student_publication_authorized", "paid_fallback_authorized", "profiles",
    }
    hold_unless(type(policy) is dict and type(policy.get("schema_version")) is int
                and ((policy["schema_version"] == 1 and policy.keys() == common
                      and policy["purpose"] == "SOURCE_ONLY_G3_ORDERED_ALIGNMENT_COVERAGE")
                     or (policy["schema_version"] in (2, 3)
                         and policy.keys() == (common | ({"set_coverage"}
                              if policy["schema_version"] == 2 else {"set_coverage", "frontier"}))
                         and policy["purpose"] == "SOURCE_ONLY_G2G3_TECHNICAL_COVERAGE"))
                and (policy["owner_pc"], policy["owner_sid"]) == OWNER
                and policy["student_publication_authorized"] is False
                and policy["paid_fallback_authorized"] is False,
                "POLICY_SCOPE_UNATTESTED")
    requirements = pin(MANIFEST)
    hold_unless(digest(requirements) == policy["requirements_sha256"], "REQUIREMENT_PIN_CHANGED")
    spec = json.loads(requirements)
    hold_unless(type(spec) is dict and spec.get("status") == REQUIREMENT_STATUS
                and type(spec.get("schema_version")) is int and spec["schema_version"] == 1
                and spec.get("paid_api_authorized") is False
                and spec.get("student_publication_authorized") is False
                and type(spec.get("requirements")) is list and 1 <= len(spec["requirements"]) <= 16,
                "REQUIREMENT_SCHEMA_UNATTESTED")
    rules = {rule["id"]: rule for rule in spec["requirements"] if type(rule) is dict
             and type(rule.get("id")) is str}
    hold_unless(len(rules) == len(spec["requirements"]), "REQUIREMENT_IDENTITY_INVALID")
    policy_sha = digest(raw)
    compiled = compile_profiles(rules, policy["profiles"], policy_sha)
    if policy["schema_version"] >= 2:
        hold_unless(lookup_mechanism("yoga6_dev_code_supervisor", SET_SIGNATURE) == SET_MECHANISM,
                    "SET_COVERAGE_RECOVERY_NOT_REGISTERED")
        scoped = policy["set_coverage"]
        hold_unless(type(scoped) is dict and scoped.keys() == {"reviewed_base", "profiles"}
                    and type(scoped["reviewed_base"]) is str and COMMIT.fullmatch(scoped["reviewed_base"]),
                    "SET_COVERAGE_REVIEW_BASE_UNATTESTED")
        compiled.update(compile_profiles(rules, scoped["profiles"], policy_sha,
                                         reviewed_base=scoped["reviewed_base"],
                                         requirements_sha=policy["requirements_sha256"]))
    if policy["schema_version"] == 3:
        hold_unless(lookup_mechanism("yoga6_dev_code_supervisor", FRONTIER_SIGNATURE)
                    == FRONTIER_MECHANISM, "FRONTIER_RECOVERY_NOT_REGISTERED")
        frontier = policy["frontier"]
        hold_unless(type(frontier) is dict and frontier.keys() == {"reviewed_base", "profiles"}
                    and type(frontier["reviewed_base"]) is str
                    and COMMIT.fullmatch(frontier["reviewed_base"]),
                    "FRONTIER_REVIEW_BASE_UNATTESTED")
        compiled.update(compile_profiles(rules, frontier["profiles"], policy_sha,
                                         reviewed_base=frontier["reviewed_base"],
                                         requirements_sha=policy["requirements_sha256"],
                                         frontier=True))
    return compiled


def compile_profiles(rules, profiles, policy_sha, *, reviewed_base=None, requirements_sha=None, frontier=False):
    is_set = reviewed_base is not None
    hold_unless(type(profiles) is dict and len(profiles) <= 4, "POLICY_SCOPE_UNATTESTED")
    compiled = {}
    for name, profile in sorted(profiles.items()):
        rule = rules.get(name)
        name_pattern = r"g[23]_[a-z0-9_]{1,40}_v1" if is_set else r"g3_[a-z0-9_]{1,36}_alignment_v1"
        kind = rule.get("kind") if frontier and rule else ("set_coverage" if is_set else "ordered_alignment")
        gate = "g2_source_review_evidence_open" if name.startswith("g2_") else "g3_source_complete_qa_open"
        if frontier:
            alternatives = {"independent_reviewer_agreement_established"} if name.startswith("g2_") else {
                "independent_video_acceptance", "independent_acoustic_acceptance"}
        elif is_set:
            independent = ("independent_reviewer_agreement_established" if name.startswith("g2_")
                           else "independent_visual_semantic_acceptance")
            alternatives = {independent}
        else:
            alternatives = {"independent_acoustic_acceptance", "independent_video_acceptance"}
        flags = rule.get("false_flags") if rule else None
        hold_unless(rule is not None and re.fullmatch(name_pattern, name)
                    and (not frontier or kind in FRONTIER_PROBES)
                    and rule.get("kind") == kind and rule.get("gate") == gate
                    and rule.get("function") == "compare_" + name[:-3]
                    and type(rule.get("output")) is str
                    and re.fullmatch(r"technical_[a-z0-9_]{1,40}_match", rule["output"])
                    and type(flags) is list
                    and len(flags) == (4 if frontier and kind == "highlight_timing" else 3)
                    and all(type(flag) is str for flag in flags)
                    and (set(flags) == ({"independent_scientific_acceptance",
                                        "student_publication_authorized"} | alternatives)
                         if frontier else any(set(flags) == {"independent_scientific_acceptance",
                                             "student_publication_authorized", independent}
                                             for independent in alternatives)),
                    "REQUIREMENT_OUTSIDE_REVIEWED_GRAMMAR")
        hold_unless(type(profile) is dict and profile.keys() == {
            "source_sha256", "baseline_sha256", "existing_tests"
        } and type(profile["existing_tests"]) is dict and len(profile["existing_tests"]) <= 8
                    and all(re.fullmatch(rf"tests/test_{name[:2]}_[a-z0-9_]+\.py", path)
                            and path != f"tests/test_{name}.py"
                            and (not is_set or "_auto_set_" not in path)
                            for path in profile["existing_tests"])
                    and all(isinstance(sha, str) and SHA.fullmatch(sha) for sha in (
                        profile["source_sha256"], profile["baseline_sha256"],
                        *profile["existing_tests"].values())),
                    "POLICY_INPUT_PINS_INVALID")
        probes = ({case: None for case in FRONTIER_PROBES[kind]}
                  if frontier else (SET_PROBES if is_set else ALIGNMENT_PROBES))
        for case, probe in probes.items():
            candidate = compile_candidate(rule, profile, policy_sha, case, probe,
                                          reviewed_base=reviewed_base, requirements_sha=requirements_sha)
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


def _inventory_git(repo, *args, grep=False):
    proc = subprocess.run(["git", *args], cwd=repo, capture_output=True, timeout=30)
    hold_unless(proc.returncode in ((0, 1) if grep else (0,)),
                "REVIEW_BASE_OR_TEST_INVENTORY_UNVERIFIED")
    return proc.stdout


def direct_coverage_tests(repo, main, module):
    """Find actual importers of the independently reviewed source unit."""
    hold_unless(type(main) is str and COMMIT.fullmatch(main), "MAIN_SHA_UNVERIFIED")
    test_dirs = ("tests", "selenium_pipeline/tests")
    references = _inventory_git(repo, "grep", "--full-name", "-lzaF", "-e", f"selenium_pipeline.{module}",
                                "-e", "compare_" + module[:-3], main, "--",
                                *(f":(glob){path}/**/test_*.py" for path in test_dirs), grep=True)
    # Git grep finds literal names in review manifests/fault-injection tests
    # as well as executable imports. Treat only runtime imports as direct
    # independent test coverage; otherwise a new reviewed architecture test
    # falsely blocks all future tasks for the named requirement.
    def runtime_imports(path):
        contents = _inventory_git(repo, "cat-file", "blob", f"{main}:{path}")
        try:
            syntax = ast.parse(contents.decode("utf-8-sig"), filename=path)
        except (UnicodeError, SyntaxError) as exc:
            raise ContinuityHold(PREFIX + "CHANGED_TEST_SOURCE_INVALID") from exc
        package = "selenium_pipeline." + module
        for node in ast.walk(syntax):
            if isinstance(node, ast.Import):
                if any(alias.name == package for alias in node.names):
                    return True
            elif isinstance(node, ast.ImportFrom):
                if node.module == package:
                    return True
                if node.module == "selenium_pipeline" and any(
                        alias.name == module for alias in node.names):
                    return True
        return False

    return {path for entry in references.decode().split("\0") if entry
            for path in (entry.removeprefix(main + ":"),) if runtime_imports(path)}


def audit_reviewed_tree(repo, main, candidate, options):
    """Check the frozen set-coverage basis and account for later direct tests."""
    base = candidate.reviewed_base
    hold_unless(type(main) is str and COMMIT.fullmatch(main), "MAIN_SHA_UNVERIFIED")
    _inventory_git(repo, "merge-base", "--is-ancestor", base, main)
    candidate.read_inputs(lambda path: _inventory_git(repo, "cat-file", "blob", f"{base}:{path}"))
    changed = set(_inventory_git(repo, "diff", "--no-ext-diff", "--name-only", "-z", "--diff-filter=ACMRT",
                                 base, main, "--", "tests", "selenium_pipeline/tests").decode().split("\0"))
    direct_tests = direct_coverage_tests(repo, main, Path(candidate.task["source"]).stem)
    oracles = {row.task["target"]: row.target_body for row in options
               if row.task["source"] == candidate.task["source"]}
    prior = {}
    for path in sorted((direct_tests | oracles.keys()) & changed - candidate.inputs.keys()):
        hold_unless(path in oracles, "UNREVIEWED_SET_COVERAGE_TEST")
        body = _inventory_git(repo, "cat-file", "blob", f"{main}:{path}")
        hold_unless(body == oracles[path], "TARGET_BYTES_UNREVIEWED")
        if path != candidate.task["target"]:
            prior[path] = body
    return prior


def has_coverage_gap(candidate, pin, scratch, *, prior=None):
    """Run green and deliberately red witnesses against isolated exact inputs."""
    pinned = candidate.read_inputs(pin)
    task = candidate.task
    env = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    for key in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTHONPATH", "PYTHONOPTIMIZE"):
        env.pop(key, None)
    with TemporaryDirectory(prefix="y6-admission-", dir=scratch) as path:
        root = Path(path)
        tests = {name: body for name, body in pinned.items() if name.startswith("tests/")}
        tests.update(prior or {})
        for name, value in {**tests, task["source"]: pinned[task["source"]],
                            task["target"]: candidate.target_body,
                            "selenium_pipeline/__init__.py": b"",
                            "pytest.ini": b"[pytest]\n"}.items():
            destination = root / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(value)
        paths = [*tests, task["target"]]
        green_count, green_failed = pytest_cases(root, paths, env, "healthy")
        hold_unless(green_count > 2 and not green_failed, "HEALTHY_QA_FAILED")
        (root / task["source"]).write_bytes(pinned[task["source"]] + candidate.fault)
        red_count, failures = pytest_cases(root, paths, env, "fault")
    probe_test, marker = witness_names(candidate.reviewed_base is not None,
                                       candidate.task["objective"])
    target_module = Path(task["target"]).stem
    target_failures = [(name, msg) for module, name, msg in failures
                       if module.rsplit(".", 1)[-1] == target_module]
    hold_unless(red_count == green_count and len(target_failures) == 1
                and target_failures[0][0] == probe_test
                and target_failures[0][1].startswith("AssertionError: " + marker),
                "RED_WITNESS_NOT_REPRODUCED")
    return len(failures) == 1


def restored_candidate(pin, owner, task_id, evidence):
    candidate = candidates(pin, owner).get(task_id)
    hold_unless(candidate is not None, "STAGED_TASK_IDENTITY_CHANGED")
    permit = candidate.permit(evidence.get("main_sha"))
    hold_unless(encoded(evidence.get("automatic_admission")) == encoded(permit)
                and evidence.get("task_sha256") == permit["task_sha256"]
                and evidence.get("approval_sha256") == digest(encoded(permit))
                and evidence.get("qa_log_sha256") == digest(encoded(permit["qa"])),
                "STAGED_APPROVAL_CHANGED")
    candidate.read_inputs(pin)
    return candidate


class Discovery:
    """An owner-scoped view of the verified main tree and isolated QA scratch."""

    def __init__(self, pin, target_blob, scratch, owner, excluded_ids=frozenset(), *, audit=None):
        self.pin = pin
        self.target_blob = target_blob
        self.scratch = scratch
        self.owner = owner
        self.excluded_ids = excluded_ids
        self.audit = audit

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
        compiled = candidates(self.pin, self.owner)
        options = [pending] if pending else compiled.values()
        for candidate in options:
            task = candidate.task
            is_set = candidate.reviewed_base is not None
            reserved = task["id"] in consumed or task["target"] in targets
            if pending is None and reserved and not is_set:
                continue
            existing = self.target_blob(task["target"])
            if existing is not None:
                hold_unless(pending is None and existing == candidate.target_body,
                            "TARGET_BYTES_UNREVIEWED")
                continue
            if pending is None and reserved:
                continue
            prior = None
            if is_set:
                hold_unless(self.audit is not None, "REVIEWED_TEST_INVENTORY_UNAVAILABLE")
                prior = self.audit(candidate, compiled.values())
            if has_coverage_gap(candidate, self.pin, self.scratch, prior=prior):
                return candidate
        hold_unless(pending is None, "STAGED_QA_WITNESS_CHANGED")
        return None
