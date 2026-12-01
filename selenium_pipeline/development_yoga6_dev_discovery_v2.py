"""Turn finite, reviewed source probes into immutable offline repair proposals."""

import difflib
import json
from pathlib import Path
import re
import sys
from xml.etree import ElementTree

from . import development_yoga6_dev_supervisor_v1 as v1
from .development_windows_job_v1 import run as windows_job
from .development_yoga6_dev_worker_v1 import (
    ASSETS, apply_reviewed_patch, asset, clean_env, digest, extract_source, git,
    local_file, require,
)


RULES = ASSETS / "discovery_v2.json"
MAX_RULES = 16
MAX_PROBES_PER_CYCLE = 4
AUTHORIZATION = "reviewed_local_offline_code_only"
RECOVERY = "PROBE_EXACT_SOURCE_ADMIT_REVIEWED_OFFLINE_REPAIR_AND_CONTINUE"
PROVIDER = {"codex_launches": 0, "gemini_browser_sends": 0, "paid_gemini_api_calls": 0}
RETRY = {"max_attempts": 1, "uncertain_dispatch": "quarantine", "failed_proof": "quarantine"}
SOURCES = {"fault_injection", "architecture_audit", "g2g3_engineering_requirement"}
REGRESSION = re.compile(r"tests/test_[a-z0-9_]+\.py(?:::test_[a-z0-9_]+)?\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
CASE = re.compile(r"test_[a-z0-9_]+\Z")


def load_rules(root):
    data = json.loads(local_file(root / RULES))
    require(set(data) == {"version", "rules"} and data["version"] == 2
            and type(data["rules"]) is list and len(data["rules"]) <= MAX_RULES,
            "Invalid reviewed discovery catalog")
    rules = {}
    fingerprints, tests_files = set(), set()
    for row in data["rules"]:
        task = row["task"]
        name = task["id"]
        source = row["source"]
        require(set(row) == {"task", "source", "expected", "test_file", "fail", "pass",
                             "origin", "authorization", "provider", "retry"}
                and row["origin"]["kind"] in SOURCES
                and type(row["origin"]["reference"]) is str
                and row["authorization"] == AUTHORIZATION and row["provider"] == PROVIDER
                and all(type(count) is int for count in row["provider"].values())
                and row["retry"] == RETRY and type(row["expected"]) is str,
                "Unsupported discovery source, authorization or provider policy")
        require(set(task) == {"id", "title", "lane", "target", "input", "test",
                              "regressions", "depends_on"}
                and v1.TASK_ID.fullmatch(name) and name not in rules
                and task["lane"] == "offline_patch" and v1.TARGET.fullmatch(task["target"])
                and row["test_file"] not in tests_files and v1.TEST.fullmatch(row["test_file"])
                and type(task["regressions"]) is list and 1 <= len(task["regressions"]) <= 4
                and all(REGRESSION.fullmatch(p) for p in task["regressions"])
                and type(task["depends_on"]) is list and set(task["depends_on"]) <= rules.keys(),
                "Duplicate, cyclic or unsupported discovery task")
        require(set(source) == {"original_commit", "blob", "sha256", "fixed_sha256", "lines"}
                and v1.SHA40.fullmatch(source["original_commit"])
                and v1.SHA40.fullmatch(source["blob"])
                and all(SHA256.fullmatch(source[key]) for key in ("sha256", "fixed_sha256"))
                and len(source["lines"]) == 2 and all(type(i) is int for i in source["lines"])
                and 1 <= source["lines"][0] <= source["lines"][1]
                and all(CASE.fullmatch(row[key])
                        for key in ("fail", "pass")) and row["fail"] != row["pass"],
                "Invalid original source or independent witness identity")
        key = fingerprint(row)
        require(key not in fingerprints, "Duplicate original engineering witness")
        rules[name] = row
        fingerprints.add(key)
        tests_files.add(row["test_file"])
    return rules


def fingerprint(rule):
    task = rule["task"]
    return digest(v1.packed({"target": task["target"],
                             "original_blob": rule["source"]["blob"],
                             "test": task["test"]["sha256"]}))


def tests(source, folder, stem, test_file, regressions=()):
    xml = folder / (stem + ".xml")
    out, err = [folder / (stem + "." + suffix) for suffix in ("stdout", "stderr")]
    command = [sys.executable, "-B", "-s", "-m", "pytest", "-q", "-o", "addopts=",
               "-p", "no:cacheprovider", "--junitxml", str(xml),
               "--basetemp", str(folder / (stem + "-tmp")), test_file, *regressions]
    with out.open("xb") as stdout, err.open("xb") as stderr:
        code = windows_job(command, cwd=source, env=clean_env(), stdout=stdout,
                           stderr=stderr, timeout=65)
    result = {"exit_code": code}
    for path in (xml, out, err):
        require(path.resolve() == path and path.stat().st_size <= 2_000_000,
                "Independent test evidence exceeds the reviewed bound")
        result[path.suffix[1:] + "_sha256"] = digest(path.read_bytes())
    passed, contract = read_cases(xml, test_file)
    result["passed"] = passed
    return result, contract


def read_cases(xml, test_file):
    cases = {}
    for case in ElementTree.parse(xml).iter("testcase"):
        name = (case.get("classname"), case.get("name"))
        require(name not in cases, "Independent pytest output contains duplicate cases")
        failure = case.find("failure")
        cases[name] = ("assertion" if failure is not None
                       and "AssertionError" in (failure.text or "") else
                       "other" if len(case) else "passed")
    passed = sum(outcome == "passed" for outcome in cases.values())
    module = test_file.removesuffix(".py").replace("/", ".")
    contract = {name: outcome for (owner, name), outcome in cases.items() if owner == module}
    return passed, contract


def red_matches(rule, summary, cases):
    return summary["exit_code"] == 1 and cases == {rule["fail"]: "assertion",
                                                  rule["pass"]: "passed"}


def materialize(root, head, rule, folder):
    task = rule["task"]
    source = extract_source(root, head, folder)
    target = source / task["target"]
    test = source / rule["test_file"]
    original = local_file(target)
    require(digest(original) == rule["source"]["sha256"]
            and not test.exists(), "Worker source or test destination changed")
    independent = asset(root, task["test"])
    with test.open("xb") as stream:
        stream.write(independent)
    return source, original, independent


def red_probe(root, head, rule, folder):
    source, _, _ = materialize(root, head, rule, folder)
    result, cases = tests(source, folder, "red", rule["test_file"])
    return result, red_matches(rule, result, cases)


def verify_logs(folder, stem, summary):
    for suffix in ("xml", "stdout", "stderr"):
        path = folder / f"{stem}.{suffix}"
        require(path.resolve() == path and path.stat().st_size <= 2_000_000
                and digest(path.read_bytes()) == summary[suffix + "_sha256"],
                "Pinned independent test log changed")


def check_source(root, head, rule):
    task, source = rule["task"], rule["source"]
    target = task["target"]
    git(root, "merge-base", "--is-ancestor", source["original_commit"], head)
    original_ref = f"{source['original_commit']}:{target}"
    blob = git(root, "show", original_ref)
    require(git(root, "rev-parse", original_ref).decode().strip() == source["blob"]
            and digest(blob) == source["sha256"]
            and len(blob.splitlines()) >= source["lines"][1],
            "Unverified original source or line range")
    current = git(root, "show", f"{head}:{target}")
    if digest(current) == source["fixed_sha256"]:
        independent = git(root, "show", f"{head}:{rule['test_file']}")
        require(digest(independent) == task["test"]["sha256"],
                "Source repaired without the pinned independent test")
        return "REPAIR_ALREADY_PRESENT"
    if current != blob:
        return "REVIEW_REQUIRED_SOURCE_CHANGED"
    asset(root, task["input"])
    asset(root, task["test"])
    return "SOURCE_PIN_VERIFIED"


def archive_pin(folder, body):
    require(folder.resolve() == folder.absolute(), "Proposal directory was redirected")
    address = digest(v1.packed(body))
    path = folder / (address + ".json")
    if not path.exists():
        v1.save(path, body)
    require(v1.read(path) == body, "Proposal bytes changed")
    return address


def proposal_body(rule, spec, red):
    return {"version": 2, "id": rule["task"]["id"], "fingerprint": fingerprint(rule),
            "head": spec["head"], "branch": spec["branch"], "rule": rule,
            "red_evidence": red, "academic_acceptance": "UNKNOWN",
            "student_publication_authorized": False}


def evaluate(root, task, rule, attempt, report):
    head = task["source_commit"]
    source, original, independent = materialize(root, head, rule, attempt)
    test_file = rule["test_file"]
    result, cases = tests(source, attempt, "baseline", test_file)
    report.update(baseline_test=result, before_sha256=digest(original),
                  test_sha256=digest(independent), source_blob=rule["source"]["blob"])
    if not red_matches(rule, result, cases):
        return "BASELINE_DEFECT_NOT_REPRODUCED"
    patch = attempt / "reviewed.diff"
    patch.write_bytes(asset(root, task["input"]))
    apply_reviewed_patch(source, task["target"], patch)
    changed = local_file(source / task["target"])
    require(changed != original and digest(changed) == rule["source"]["fixed_sha256"],
            "Repair did not match the reviewed source change")
    delta = "".join(difflib.unified_diff(
        original.decode("utf8").splitlines(keepends=True),
        changed.decode("utf8").splitlines(keepends=True),
        "a/" + task["target"], "b/" + task["target"])).encode("utf8")
    (attempt / "candidate.diff").write_bytes(delta)
    test_delta = "".join(difflib.unified_diff(
        [], independent.decode("utf8").splitlines(keepends=True), "/dev/null",
        "b/" + test_file)).encode("utf8")
    # Include explicit Git file boundaries so source and test apply together.
    combined = (f"diff --git a/{task['target']} b/{task['target']}\n".encode() + delta
                + f"diff --git a/{test_file} b/{test_file}\nnew file mode 100644\n".encode()
                + test_delta)
    (attempt / "review.diff").write_bytes(combined)
    report.update(after_sha256=digest(changed), diff_sha256=digest(delta),
                  review_diff_sha256=digest(combined))
    result, cases = tests(source, attempt, "tests", test_file, task["regressions"])
    report["tests"] = result
    if (result["exit_code"] != 0 or result["passed"] < 3
            or cases != {rule["fail"]: "passed", rule["pass"]: "passed"}):
        return "CANDIDATE_REGRESSION_FAILED"
    require(local_file(source / task["target"]) == changed
            and local_file(source / test_file) == independent,
            "Candidate or independent test mutated during verification")
    return None
