"""Typed pytest 9.2 evidence. Legacy aggregate receipts remain immutable holds.

Subtests are call reports emitted before their parent's call report. Repeated
parameter labels are legitimate; a repeated original report is not. These
checks establish transcript completeness, never reviewer approval.
"""
from pathlib import Path

from .development_five_gates_v1 import require
from .development_hp_qa_process_v1 import encode, sha, write_once

RUNTIME = {"version": "9.2.0", "source_tree_sha256":
           "5d66147813f13d0d86de861a157b55c3840a58921430a7bc6b6b785807d0a143"}
LISTS = ("collected", "executed", "passed", "failed", "skipped", "xfailed",
         "deselected", "collection_errors")


def validate(data):
    """Require every primary phase, bounded subtest provenance and exact totals."""
    require(data["schema_version"] == 2 and data["runtime"] == RUNTIME
            and data["session_started"] is True and type(data["exit_code"]) is int,
            "QA_TYPED_REPORT_RUNTIME_OR_SESSION")
    require(all(type(data[k]) is list for k in (*LISTS, "events", "errors"))
            and not data["errors"], "QA_TYPED_REPORT_SCHEMA")
    collected = data["collected"]
    require(collected and all(type(n) is str and n for n in collected)
            and len(collected) == len(set(collected)), "QA_DUPLICATE_OR_EMPTY_COLLECTION")
    require(len(data["events"]) <= 200000, "QA_REPORT_EVENT_BOUND")
    phases, subtests, fingerprints = {}, [], set()
    current, next_parent = None, 0
    for index, event in enumerate(data["events"]):
        require(event["sequence"] == index and event["nodeid"] in collected, "QA_EXTRA_OR_REORDERED_EVENT")
        node, kind = event["nodeid"], event["kind"]
        if kind == "start":
            require(current is None and next_parent < len(collected)
                    and node == collected[next_parent] and node not in phases, "QA_DUPLICATE_PARENT_START")
            current = node
            phases[node] = []
            next_parent += 1
        elif kind == "finish":
            require(current == node and [e["when"] for e in phases[node]]
                    in (["setup", "call", "teardown"], ["setup", "teardown"]), "QA_MISSING_PARENT_PHASE")
            current = None
        else:
            require(current == node and kind in ("primary", "subtest"), "QA_UNATTRIBUTED_EVENT")
            require(event["outcome"] in ("passed", "failed", "skipped") and type(event["xfail"]) is bool,
                    "QA_INVALID_EVENT_OUTCOME")
            fingerprint = event["report_sha256"]
            require(type(fingerprint) is str and len(fingerprint) == 64
                    and all(c in "0123456789abcdef" for c in fingerprint), "QA_INVALID_REPORT_FINGERPRINT")
            if kind == "primary":
                require(fingerprint not in fingerprints, "QA_DUPLICATE_REPORT_EVENT")
                fingerprints.add(fingerprint)
                phases[node].append(event)
                require([e["when"] for e in phases[node]] in
                        (["setup"], ["setup", "call"], ["setup", "call", "teardown"], ["setup", "teardown"]),
                        "QA_DUPLICATE_OR_REORDERED_PRIMARY_PHASE")
            else:
                require(event["when"] == "call" and len(phases[node]) == 1
                        and phases[node][0]["when"] == "setup" and phases[node][0]["outcome"] == "passed",
                        "QA_SUBTEST_OUTSIDE_PARENT_CALL")
                previous = [e for e in subtests if e["nodeid"] == node]
                require(event["ordinal"] == len(previous) and type(event["context"]) is dict
                        and set(event["context"]) == {"msg", "kwargs"}, "QA_SUBTEST_IDENTITY")
                subtests.append(event)
    require(current is None and next_parent == len(collected), "QA_MISSING_PARENT_FINISH")
    primary = [e for events in phases.values() for e in events]
    expected = {
        "executed": [e["nodeid"] for e in primary if e["when"] == "call"],
        "passed": [e["nodeid"] for e in primary if e["when"] == "call" and e["outcome"] == "passed"],
        "failed": [e["nodeid"] for e in primary + subtests if e["outcome"] == "failed"],
        "skipped": [e["nodeid"] for e in primary + subtests if e["outcome"] == "skipped"],
        "xfailed": [e["nodeid"] for e in primary + subtests if e["xfail"]],
    }
    require(all(sorted(data[k]) == sorted(v) for k, v in expected.items()), "QA_SUMMARY_TRANSCRIPT_MISMATCH")
    require(data["exit_code"] == 0 and not any(data[k] for k in
            ("failed", "skipped", "xfailed", "deselected", "collection_errors")), "QA_NONPASS_EVENT")
    require(data["executed"] == data["passed"] == collected
            and all(e["outcome"] == "passed" and not e["xfail"] for e in primary + subtests)
            and all([e["when"] for e in events] == ["setup", "call", "teardown"] for events in phases.values()),
            "QA_INCOMPLETE_PRIMARY_EXECUTION")
    return {"primary": len(collected), "subtests": len(subtests)}


class Reports:
    def __init__(self, path):
        import pytest
        require(pytest.__version__ == RUNTIME["version"], "QA_UNREVIEWED_PYTEST_VERSION")
        self.path = Path(path)
        self.data = {key: [] for key in LISTS}
        self.data.update(schema_version=2, runtime=RUNTIME, events=[], errors=[])
        self.current = None
        self.ordinals = {}
        self.seen = set()
        self.original_reports = []  # Retain objects: Python id reuse is not a duplicate.

    def event(self, kind, nodeid, **fields):
        self.data["events"].append(dict(sequence=len(self.data["events"]), kind=kind, nodeid=nodeid, **fields))

    def pytest_sessionstart(self, session):
        self.data["session_started"] = True
        write_once(self.path.with_name("session-start.json"), encode({"session_started": True}))

    def pytest_collection_finish(self, session):
        self.data["collected"] = [item.nodeid for item in session.items]

    def pytest_deselected(self, items):
        self.data["deselected"].extend(item.nodeid for item in items)

    def pytest_collectreport(self, report):
        if report.failed:
            self.data["collection_errors"].append(report.nodeid)
        if report.skipped:
            self.data["skipped"].append(report.nodeid)

    def pytest_runtest_logstart(self, nodeid, location):
        self.current = nodeid
        self.event("start", nodeid)

    def pytest_runtest_logfinish(self, nodeid, location):
        self.event("finish", nodeid)
        self.current = None

    def pytest_runtest_logreport(self, report):
        from _pytest.reports import TestReport
        from _pytest.subtests import SubtestReport
        if type(report) not in (TestReport, SubtestReport):
            self.data["errors"].append("UNKNOWN_REPORT_TYPE")
            return
        if id(report) in self.seen:
            self.data["errors"].append("DUPLICATE_ORIGINAL_REPORT_OBJECT")
        self.seen.add(id(report))
        self.original_reports.append(report)
        raw = report._to_json()
        digest = sha(encode(raw))
        sub = type(report) is SubtestReport
        fields = dict(when=report.when, outcome=report.outcome,
                      xfail=hasattr(report, "wasxfail"), report_sha256=digest)
        if sub:
            fields.update(context=raw["_subtest.context"], ordinal=self.ordinals.get(report.nodeid, 0))
            self.ordinals[report.nodeid] = fields["ordinal"] + 1
        self.event("subtest" if sub else "primary", report.nodeid, **fields)
        if not sub and report.when == "call":
            self.data["executed"].append(report.nodeid)
            if report.passed:
                self.data["passed"].append(report.nodeid)
        for flag, key in ((report.failed, "failed"), (report.skipped, "skipped"),
                          (hasattr(report, "wasxfail"), "xfailed")):
            if flag:
                self.data[key].append(report.nodeid)

    def pytest_sessionfinish(self, session, exitstatus):
        self.data["exit_code"] = int(exitstatus)
        write_once(self.path, encode(self.data))
