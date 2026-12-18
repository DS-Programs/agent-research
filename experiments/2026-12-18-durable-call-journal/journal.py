"""Offline experiment: reconcile one simulated publication without retrying uncertainty."""
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
import sqlite3


def connect(path):
    return sqlite3.connect(path, timeout=5, isolation_level=None)


@dataclass(frozen=True)
class Call:
    id: str
    target: str
    payload: str

    def __post_init__(self):
        if (not all(isinstance(v, str) for v in (self.id, self.target, self.payload))
                or not self.id or not self.target):
            raise ValueError("Expected non-empty string ID/target and a string payload")

    def identity(self):
        return json.dumps(
            {"id": self.id, "target": self.target, "payload": self.payload},
            sort_keys=True, separators=(",", ":"), ensure_ascii=True,
        )

    def fingerprint(self):
        return hashlib.sha256(self.identity().encode("ascii")).hexdigest()


@dataclass(frozen=True)
class Receipt:
    id: str
    target: str
    fingerprint: str


@dataclass(frozen=True)
class Grant:
    # Supplied and scoped by a trusted caller every invocation; never journaled.
    publish_target: str | None = None
    read_target: str | None = None


class IdentityConflict(ValueError):
    pass


class AckLost(Exception):
    pass


class FakeDestination:
    """Separate SQLite database; each publish invocation records its effect."""
    def __init__(self, path):
        self.path = path
        with closing(connect(self.path)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS writes
                       (seq INTEGER PRIMARY KEY, id TEXT, target TEXT, fingerprint TEXT)""")

    def publish(self, call, *, lose_ack=False):
        with closing(connect(self.path)) as db:
            db.execute("INSERT INTO writes VALUES (NULL, ?, ?, ?)",
                       (call.id, call.target, call.fingerprint()))
        if lose_ack:
            raise AckLost("effect committed but acknowledgment was lost")
        return Receipt(call.id, call.target, call.fingerprint())

    def lookup(self, call_id, target):
        with closing(connect(self.path)) as db:
            db.execute("PRAGMA query_only = ON")
            rows = db.execute(
                "SELECT id,target,fingerprint FROM writes WHERE id=? AND target=? LIMIT 2",
                (call_id, target),
            ).fetchall()
        # Multiple candidate receipts are ambiguous; never choose one arbitrarily.
        return Receipt(*rows[0]) if len(rows) == 1 else None

    def write_count(self):
        with closing(connect(self.path)) as db:
            return db.execute("SELECT COUNT(*) FROM writes").fetchone()[0]


class Journal:
    def __init__(self, path):
        self.path = path
        with closing(connect(self.path)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS journal
                          (id TEXT PRIMARY KEY, identity TEXT NOT NULL,
                           state TEXT NOT NULL CHECK(state IN ('prepared','inflight','done')),
                           receipt TEXT)""")

    def prepare(self, call):
        with closing(connect(self.path)) as db:
            db.execute("INSERT INTO journal VALUES (?, ?, 'prepared', NULL) "
                       "ON CONFLICT(id) DO NOTHING", (call.id, call.identity()))
            self._load(db, call)

    def _load(self, db, call):
        row = db.execute(
            "SELECT identity,state,receipt FROM journal WHERE id=?", (call.id,)
        ).fetchone()
        if row is not None and row[0] != call.identity():
            raise IdentityConflict("same ID with a different target or payload")
        return row

    def _store_exact(self, call, receipt):
        expected = Receipt(call.id, call.target, call.fingerprint())
        if receipt != expected:
            return "unknown"
        with closing(connect(self.path)) as db:
            db.execute("UPDATE journal SET state='done',receipt=? WHERE id=? "
                       "AND identity=? AND state='inflight'",
                       (receipt.fingerprint, call.id, call.identity()))
        return "complete"

    def reconcile(self, call, destination, grant):
        """Observe only. Never dispatch, even if a receipt is absent."""
        with closing(connect(self.path)) as db:
            row = self._load(db, call)
        if row is None or row[1] == "prepared":
            return "not_dispatched"
        if row[1] == "done":
            return "complete" if row[2] == call.fingerprint() else "unknown"
        if grant.read_target != call.target:
            return "unknown"
        return self._store_exact(call, destination.lookup(call.id, call.target))

    def run(self, call, destination, grant, *, lose_ack=False):
        self.prepare(call)
        with closing(connect(self.path)) as db:
            row = self._load(db, call)
            if row[1] == "prepared":
                if grant.publish_target != call.target:
                    return "denied"
                # Autocommit completes before publish; exactly one caller can claim.
                claimed = db.execute("UPDATE journal SET state='inflight' WHERE id=? "
                                     "AND identity=? AND state='prepared'",
                                     (call.id, call.identity())).rowcount
            else:
                claimed = 0
        if not claimed:
            return self.reconcile(call, destination, grant)
        try:
            receipt = destination.publish(call, lose_ack=lose_ack)
        except AckLost:
            return "unknown"
        return self._store_exact(call, receipt)
