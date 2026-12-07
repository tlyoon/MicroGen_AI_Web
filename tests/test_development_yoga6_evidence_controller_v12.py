"""Windows fault injection through the V12 entrypoint's actual cycle."""

from collections import Counter
import sqlite3

import pytest

from scripts import yoga6_native_reconcile_v1 as bootstrap
from selenium_pipeline import development_yoga6_controller_v12 as v12
from selenium_pipeline import development_yoga6_next_task_v1 as selector
from selenium_pipeline.development_five_gates_v1 import ContinuityHold
from selenium_pipeline.development_session_bootstrap_v2 import GitHubDiscoveryUnavailable
from selenium_pipeline.development_yoga6_evidence_graph_v1 import REPAIR, WAIT, dependency, owner_journal
from selenium_pipeline.development_zeno_live_code_v1 import read_live_dispatch, DispatchEvidenceHold


HEAD = "1" * 40
OTHER = "2" * 40
SHA = "a" * 64
NEW = "b" * 64


class Owner:
    integration_artifact = "original_integration_journal.json"

    def __init__(self, root):
        self.root = root
        self.calls = Counter()
        self.technical = {selector.CATALOG: SHA, "claims": {}}
        self.original = (None, [], "OWNER_ATTESTED_ORIGINAL_ACCEPTANCE_RECEIPT_REQUIRED")
        self.journal = root / v12.DISPATCH
        self.journal.parent.mkdir()
        self.owner = root / v12.OWNER_LEDGER
        self.owner.write_bytes(b'{"launches":13,"original_possible_send":true}')
        self.integration = "AWAITING_DISTINCT_TESTED_SOURCE"
        self.available = True
        self.live_main = HEAD
        self.guard_exit = 0
        self.initial = v12.SCOPE

    def verify_main(self, main):
        self.calls["verify"] += 1
        if not self.available:
            raise GitHubDiscoveryUnavailable("GITHUB_DISCOVERY_UNAVAILABLE")
        if self.live_main != main:
            raise ContinuityHold("V12_CURRENT_PROTECTED_MAIN_UNVERIFIED")

    def inputs(self, main):
        return self.technical, {}, self.original

    def local_evidence(self):
        self.calls["local"] += 1
        return {"original_owner_ledger_sha256": selector.sha(self.owner.read_bytes())}

    def dispatch(self, main):
        return read_live_dispatch(self.root, main)

    def preflight(self):
        self.calls["preflight"] += 1

    def integrate(self):
        self.calls["merge"] += 1
        return {"status": self.integration}

    def bootstrap(self, main):
        self.calls["bootstrap"] += 1

    def guard(self):
        self.calls["guard"] += 1
        if self.guard_exit == 0:
            result = selector.outcome(self.initial, main_sha=self.live_main,
                                      reason="NO_INDEPENDENTLY_VERIFIED_UNTESTED_SOURCE_GAP",
                                      next_dependency="NEW_REVIEWED_REQUIREMENT_OR_G2G3_ACCEPTANCE_EVIDENCE",
                                      model_send_authorized=False, candidate_id=None)
            with sqlite3.connect(self.journal) as db:
                selector.DispatchLedger(db).checkpoint(result)
        return self.guard_exit, None

    def observe(self, main, *, academic):
        self.calls["governor"] += 1
        if not academic:
            return {}
        self.calls["academic"] += 1
        return {"academic_continuation": v12.academic._wait(
            "OPEN_ORIGINAL_G2_G3_GATES", academic_receipt_sha256=SHA,
        )}

    def run(self, main=HEAD, now=1000):
        with owner_journal(self.root) as journal:
            return v12.cycle(journal, main, self, clock=lambda: now)

    def witness(self, observed):
        self.original = (NEW, [dependency(
            "completion/original.json", verifier="scheduler", authorization="protected owner pin",
            event="VERIFY_EXACT_ORIGINAL_RECEIPT", expected=SHA, observed=observed,
        )], None if observed == SHA else "ORIGINAL_ACCEPTANCE_EVIDENCE_UNVERIFIED")


def test_exhaustion_enters_restart_stable_wait_and_reopens_only_for_verified_change(tmp_path):
    owner = Owner(tmp_path)
    original_bytes = owner.owner.read_bytes()
    waiting = owner.run()
    assert waiting["status"] == WAIT
    assert waiting["selector"]["technical_scope_verified"]
    assert waiting["nodes"]["G3_SECOND_SUBSECTION_ACCEPTANCE"]["requires"] == [
        "G3_INDEPENDENT_SCIENCE", "G3_INDEPENDENT_ACOUSTIC_QA", "G3_WITHIN_SLIDE_VISUAL_HIGHLIGHT_QA"]
    for _ in range(6):
        assert owner.run()["graph_sha256"] == waiting["graph_sha256"]
    assert owner.calls["guard"] == owner.calls["governor"] == 1
    owner.live_main = OTHER
    moved = owner.run(OTHER)
    assert moved["selector"]["main_sha"] == HEAD
    assert moved["observed_main_sha"] == OTHER
    assert owner.calls["guard"] == 1
    owner.witness(NEW)
    bad = owner.run(OTHER)
    assert bad["nodes"]["G2_INDEPENDENT_SOURCE_AI"]["receipt_sha256"] is None
    assert owner.calls["guard"] == 1
    assert owner.calls["academic"] == 0
    owner.witness(SHA)
    permitted = owner.run(OTHER)
    assert permitted["nodes"]["G2_INDEPENDENT_SOURCE_AI"]["receipt_sha256"] == SHA
    assert owner.calls["guard"] == 2 and owner.calls["academic"] == 1
    assert owner.run(OTHER) == permitted
    owner.witness(None)
    assert owner.run(OTHER)["nodes"]["G2_INDEPENDENT_SOURCE_AI"]["receipt_sha256"] is None
    assert owner.calls["academic"] == 1
    owner.technical[selector.APPROVALS] = NEW
    owner.run(OTHER)
    assert owner.calls["guard"] == 3
    assert owner.owner.read_bytes() == original_bytes


def test_missing_registered_handler_is_durable_dependency_wait(tmp_path, monkeypatch):
    owner = Owner(tmp_path)
    monkeypatch.setattr(v12, "lookup_mechanism", lambda *_: None)
    first = owner.run()
    assert first["nodes"]["technical"]["reason"] == "EXECUTABLE_RECOVERY_HANDLER_NOT_REGISTERED"
    assert owner.run() == first
    assert not owner.calls


def test_github_outage_uses_only_local_evidence_and_cannot_reuse_stale_main(tmp_path):
    owner = Owner(tmp_path)
    owner.run()
    owner.available = False
    failed = owner.run(now=1010)
    assert failed["observed_main_sha"] is None
    assert failed["github_read_circuit"]["retry_after_epoch"] == 1310
    before = owner.calls["verify"]
    owner.available = True
    assert owner.run(now=1309) == failed
    assert owner.calls["verify"] == before and owner.calls["local"] == 2
    owner.live_main = OTHER
    with pytest.raises(ContinuityHold, match="UNVERIFIED"):
        owner.run(now=1310)
    assert owner.calls["guard"] == 1


def test_withheld_ci_and_transport_failure_after_preflight_block_selector(tmp_path):
    owner = Owner(tmp_path)
    owner.integration = "AWAITING_PROTECTED_CI"
    for _ in range(3):
        held = owner.run()
        assert held["nodes"]["technical"]["reason"] == "AWAITING_PROTECTED_CI"
    assert owner.calls["guard"] == owner.calls["bootstrap"] == owner.calls["governor"] == 0
    owner.integration = "CI_SERVICE_UNAVAILABLE"
    assert owner.run()["github_read_circuit"]["failures"] == 1
    assert owner.run()["status"] == WAIT
    assert owner.calls["merge"] == 4


def test_staged_ci_repair_requires_protected_settlement_before_a_successor(tmp_path):
    owner = Owner(tmp_path)
    owner.integration = "CI_FIX_READY_FOR_OWNER_UPDATE"
    repair = owner.run()
    assert repair["status"] == REPAIR
    assert repair["nodes"]["technical"]["dependencies"][0]["source_artifact"] == owner.integration_artifact
    assert owner.calls["guard"] == 0
    owner.integration = "AWAITING_PROTECTED_CI"
    assert owner.run()["status"] == WAIT
    assert owner.calls["guard"] == 0
    owner.integration = "AWAITING_DISTINCT_TESTED_SOURCE"
    owner.run()
    assert owner.calls["guard"] == 1


def test_failed_guard_cannot_promote_a_prior_valid_sqlite_tip(tmp_path):
    owner = Owner(tmp_path)
    owner.run()
    owner.technical[selector.APPROVALS] = NEW
    owner.witness(SHA)
    owner.guard_exit = 2
    result = owner.run()
    assert result["selector"]["status"] == "OWNER_GUARD_OR_SELECTOR_HELD"
    assert owner.calls["academic"] == 0


def test_worker_restart_does_not_launch_or_clear_the_original_claim(tmp_path):
    owner = Owner(tmp_path)
    task = {"id": "codex-" + "a" * 48, "target": "tests/test_example.py"}
    with sqlite3.connect(owner.journal) as db:
        ledger = selector.DispatchLedger(db)
        ledger.reserve(task, HEAD, ("2026-12-07", 0, 0), {})
        ledger.transition(task["id"], "CLAIM_INTENT", "CLAIM_VERIFIED", selector.outcome(
            "REMOTE_TASK_CLAIM_VERIFIED", task_id=task["id"], main_sha=HEAD))
        ledger.transition(task["id"], "CLAIM_VERIFIED", "MODEL_INTENT", selector.outcome(
            "MODEL_INTENT", task_id=task["id"], main_sha=HEAD), day="2026-12-07")
        start = selector.outcome("PROCESS_STARTED", task_id=task["id"], main_sha=HEAD, pid=123)
        ledger.transition(task["id"], "MODEL_INTENT", "PROCESS_STARTED", start)
    proof = read_live_dispatch(tmp_path, HEAD)
    assert proof["worker_start"] == {"pid": 123, "receipt_sha256": v12.digest(start)}
    owner.initial = "HELD_TASK_RECONCILIATION"
    held = owner.run()
    assert held["selector"]["status"] == owner.initial
    assert owner.run() == held
    assert owner.calls["guard"] == 1
    assert v12.task_rows(tmp_path)[task["id"]] == ("PROCESS_STARTED", v12.digest(start))
    with sqlite3.connect(owner.journal) as db:
        db.execute("UPDATE checkpoints SET evidence=? WHERE sha256=?", (b"{}", v12.digest(start)))
    with pytest.raises(ContinuityHold, match="WORKER_CLAIM_RECEIPT_CHANGED"):
        v12.task_rows(tmp_path)


def test_tampered_graph_and_current_dispatch_cannot_authorize_work(tmp_path):
    owner = Owner(tmp_path)
    owner.run()
    with owner_journal(tmp_path) as graph:
        with graph.db:
            graph.db.execute("UPDATE receipts SET body=? WHERE sha256=(SELECT sha256 FROM tips "
                             "WHERE lane='verified_dependencies')", (b"{}",))
    with pytest.raises(ValueError, match="GRAPH_RECEIPT_HASH_CHANGED"):
        owner.run()
    with sqlite3.connect(owner.journal) as db:
        db.execute("UPDATE checkpoints SET evidence=?", (b"{}",))
    with pytest.raises(DispatchEvidenceHold, match="RECEIPT_HASH_CHANGED"):
        owner.dispatch(HEAD)
    assert owner.calls["guard"] == 1


def test_native_outer_circuit_is_persistent_and_never_dispatches_cached_sha(tmp_path):
    class Reconciler:
        reads = 0
        starts = 0

        def reconcile(self):
            self.reads += 1
            if self.reads == 1:
                raise bootstrap.GitHubReadUnavailable("temporary network failure", "retry read")
            return OTHER

        def before_dispatch(self, sha):
            assert sha == OTHER
            self.starts += 1

        def local_check(self):
            return {"last_enrolled_sha": HEAD}

    reconciler = Reconciler()
    path = tmp_path / "release.sqlite3"
    for now, expected in ((1000, None), (1299, None), (1300, OTHER)):
        reconciler.journal = bootstrap.Journal(path, enroll=not path.exists())
        try:
            sha, held = bootstrap.reconcile_with_read_circuit(reconciler, clock=lambda: now)
        finally:
            reconciler.journal.db.close()
        assert sha == expected
        if held:
            assert held["local_evidence"]["last_enrolled_sha"] == HEAD and held["github_writes"] == 0
    assert reconciler.reads == 2 and reconciler.starts == 1


def test_local_release_byte_drift_holds_without_live_authority(tmp_path):
    class LocalGit:
        def owner(self):
            return OTHER

    journal = bootstrap.Journal(tmp_path / "release.sqlite3", enroll=True)
    source = {"runner": b"exact bytes"}
    journal.record("COMPLETE", {"target": HEAD, "after": bootstrap.hashes(source)})
    reconciler = bootstrap.Reconciler(LocalGit(), None, tmp_path, journal, None, None, {})
    reconciler.release = lambda sha: source
    try:
        with pytest.raises(bootstrap.Held, match="LOCAL_BASELINE_CHANGED"):
            reconciler.local_check()
    finally:
        journal.db.close()
