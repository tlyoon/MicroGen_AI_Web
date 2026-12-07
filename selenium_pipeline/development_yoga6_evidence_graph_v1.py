"""Durable Yoga6 dependency observations. These receipts never authorize work."""

from contextlib import closing, contextmanager
import json
import sqlite3

from .development_academic_handoff_v6 import _under
from .development_continuity_executor_v71 import _exclusive
from .development_yoga6_next_task_v1 import encode, sha


READY = "READY_TO_EXECUTE"
WAIT = "WAITING_FOR_VERIFIED_EVIDENCE"
REPAIR = "REPAIR_REQUIRED"


def dependency(artifact, *, verifier, authorization, event, expected=None, observed=None):
    return {"source_artifact": str(artifact), "expected_sha256": expected,
            "observed_sha256": observed, "verifier": verifier,
            "needed_authorization": authorization, "allowed_next_event": event}


def node(state, reason, dependencies, *, requires=(), receipt=None):
    return {"state": state, "reason": reason, "requires": list(requires),
            "dependencies": dependencies, "receipt_sha256": receipt}


class EvidenceJournal:
    def __init__(self, db):
        self.db = db
        db.executescript("""
            PRAGMA synchronous=FULL;
            PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS receipts (sha256 TEXT PRIMARY KEY, body BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS tips (
                lane TEXT PRIMARY KEY, sha256 TEXT NOT NULL REFERENCES receipts(sha256)
            );
        """)

    def read(self, lane):
        row = self.db.execute(
            "SELECT t.sha256,r.body FROM tips t LEFT JOIN receipts r USING(sha256) WHERE t.lane=?",
            (lane,),
        ).fetchone()
        if row is None:
            return None
        digest, body = row
        if not isinstance(body, bytes) or sha(body) != digest:
            raise ValueError("EVIDENCE_GRAPH_RECEIPT_HASH_CHANGED")
        return json.loads(body)

    def _record(self, lane, value):
        body = encode(value)
        digest = sha(body)
        self.db.execute("INSERT OR IGNORE INTO receipts VALUES (?,?)", (digest, body))
        if self.db.execute("SELECT body FROM receipts WHERE sha256=?", (digest,)).fetchone() != (body,):
            raise ValueError("EVIDENCE_GRAPH_RECEIPT_HASH_CHANGED")
        self.db.execute(
            "INSERT INTO tips VALUES (?,?) ON CONFLICT(lane) DO UPDATE SET sha256=excluded.sha256 "
            "WHERE tips.sha256!=excluded.sha256", (lane, digest),
        )
        return digest

    def record(self, lane, value):
        with self.db:
            return self._record(lane, value)

    def record_graph(self, graph, *, verified=None):
        with self.db:
            if verified is not None:
                self._record("verified_dependencies", verified)
            return self._record("graph", graph)


@contextmanager
def owner_journal(root):
    directory = _under(root, root / "evidence_graph_v1")
    with _exclusive(directory):
        db = _under(directory, directory / "dependencies.sqlite3")
        for suffix in ("-journal", "-wal", "-shm"):
            _under(directory, db.with_name(db.name + suffix))
        with closing(sqlite3.connect(db, timeout=12)) as conn:
            yield EvidenceJournal(conn)
