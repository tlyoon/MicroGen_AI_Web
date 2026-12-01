"""The only source-changing V7 capability. Write a candidate in isolated state."""

from __future__ import annotations

import difflib
from pathlib import Path
import re
from xml.etree import ElementTree

from . import development_yoga6_dev_discovery_v2 as discovery
from .development_yoga6_dev_worker_v1 import digest, extract_source, git, local_file, require
from .recovery_registry import lookup_mechanism

ACTION = "yoga6_reviewed_source_repair"
KIND = "yoga6_dev_code_supervisor"
SIGNATURE = "YOGA6_V7_REVIEWED_OFFLINE_REPAIR"
MECHANISM = "VERIFY_RED_CONTROL_AND_ISOLATED_GREEN_THEN_DISPATCH_NEXT"
SHA = re.compile(r"[0-9a-f]{64}\Z")
COMMIT = re.compile(r"[0-9a-f]{40}\Z")
TARGET = re.compile(r"selenium_pipeline/[a-z0-9_]+\.py\Z")
TEST = re.compile(r"tests/test_[a-z0-9_]+\.py\Z")
SUPPORT = re.compile(r"selenium_pipeline/[a-z0-9_]+\.json\Z")
CASE = re.compile(r"test_[a-z0-9_]+\Z")


def fingerprint(rule):
    # The original failure and test define the requirement. Changing the
    # checkout address or repackaging its evidence does not buy a new attempt.
    return digest(":".join(rule[k] for k in ("target", "red_sha256", "test_sha256")).encode("ascii"))


def validate_rule(rule):
    require(type(rule) is dict and set(rule) == {
        "base", "target", "red_sha256", "green_sha256", "test", "test_sha256",
        "failure", "control", "assertion", "support",
    }, "Invalid reviewed engineering requirement")
    require(COMMIT.fullmatch(rule["base"]) and TARGET.fullmatch(rule["target"])
            and TEST.fullmatch(rule["test"]) and CASE.fullmatch(rule["failure"])
            and CASE.fullmatch(rule["control"]) and rule["failure"] != rule["control"]
            and all(SHA.fullmatch(rule[k]) for k in ("red_sha256", "green_sha256", "test_sha256"))
            and rule["red_sha256"] != rule["green_sha256"]
            and type(rule["assertion"]) is str and 1 <= len(rule["assertion"]) <= 120
            and type(rule["support"]) is dict and len(rule["support"]) <= 2
            and all(SUPPORT.fullmatch(p) and SHA.fullmatch(h) for p, h in rule["support"].items()),
            "Unsupported reviewed engineering source, oracle or identity")


def validate_request(request):
    rule = request["requirement"]
    validate_rule(rule)
    require(COMMIT.fullmatch(request["head"]) and SHA.fullmatch(request["worker_sha256"])
            and request["fingerprint"] == fingerprint(rule), "Changed engineering claim")


def pinned_inputs(repo, request):
    validate_request(request)
    rule = request["requirement"]
    require(git(repo, "rev-parse", "HEAD").decode().strip() == request["head"],
            "Engineering checkout HEAD changed")
    require(digest(local_file(Path(__file__))) == request["worker_sha256"],
            "Reviewed repair worker source changed")
    git(repo, "merge-base", "--is-ancestor", rule["base"], request["head"])
    red = git(repo, "show", f'{rule["base"]}:{rule["target"]}')
    require(digest(red) == rule["red_sha256"], "Original failure source changed")
    pins = {rule["target"]: rule["green_sha256"], rule["test"]: rule["test_sha256"],
            **rule["support"]}
    files = {path: local_file(repo / path, limit=256_000) for path in pins}
    require(all(digest(files[path]) == sha for path, sha in pins.items()),
            "Reviewed candidate source or original test bytes changed")
    return red, files


def red_assertion(xml, rule):
    module = rule["test"].removesuffix(".py").replace("/", ".")
    for case in ElementTree.fromstring(local_file(xml, limit=2_000_000)).iter("testcase"):
        if case.get("classname") == module and case.get("name") == rule["failure"]:
            failure = case.find("failure")
            return failure is not None and failure.get("message", "").partition("\n")[0] == (
                "AssertionError: " + rule["assertion"])
    return False


def candidate_diff(target, original, candidate):
    return "".join(difflib.unified_diff(
        original.decode("utf8").splitlines(keepends=True),
        candidate.decode("utf8").splitlines(keepends=True),
        "a/" + target, "b/" + target,
    )).encode("utf8")


def evaluate(repo, request, state, token):
    require(lookup_mechanism(KIND, SIGNATURE) == MECHANISM, "Reviewed repair is unregistered")
    original, files = pinned_inputs(repo, request)
    rule = request["requirement"]
    proof = state / token[:16]
    proof.mkdir()
    source = extract_source(repo, rule["base"], proof)
    target = source / rule["target"]
    test = source / rule["test"]
    require(local_file(target) == original and not test.exists(),
            "Original export changed or contains a conflicting independent test")
    with test.open("xb") as stream:
        stream.write(files[rule["test"]])
    red, cases = discovery.tests(source, proof, "r", rule["test"])
    require(red["exit_code"] == 1 and red["passed"] == 1
            and cases == {rule["failure"]: "assertion", rule["control"]: "passed"}
            and red_assertion(proof / "r.xml", rule),
            "Original independent assertion or positive control did not reproduce")
    target.write_bytes(files[rule["target"]])
    for path in rule["support"]:
        (source / path).write_bytes(files[path])
    green, cases = discovery.tests(source, proof, "g", rule["test"])
    require(green["exit_code"] == 0 and green["passed"] == 2
            and cases == {rule["failure"]: "passed", rule["control"]: "passed"},
            "Independent candidate regression failed")
    require(all(local_file(source / path) == data for path, data in files.items()),
            "Candidate or independent test changed during verification")
    require(pinned_inputs(repo, request) == (original, files), "Original engineering inputs changed")
    delta = candidate_diff(rule["target"], original, files[rule["target"]])
    (proof / "candidate.diff").write_bytes(delta)
    return {"fingerprint": request["fingerprint"], "head": request["head"],
            "original_base": rule["base"], "test_sha256": rule["test_sha256"],
            "red_source_sha256": rule["red_sha256"], "green_source_sha256": rule["green_sha256"],
            "red": red, "green": green, "diff_sha256": digest(delta), "provider_calls": 0}
