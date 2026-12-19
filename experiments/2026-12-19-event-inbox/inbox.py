"""Offline single-subscription inbox. No network, model clients or external actions."""
from contextlib import contextmanager
from dataclasses import dataclass
import json
import sqlite3


@dataclass(frozen=True)
class PageToken:
    scope: str
    highwater: int
    after: int = 0


class Inbox:
    def __init__(self, path):
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS stream (
            scope TEXT PRIMARY KEY, cursor TEXT, gap TEXT
          );
          CREATE TABLE IF NOT EXISTS event (
            seq INTEGER PRIMARY KEY, scope TEXT NOT NULL, event_id TEXT NOT NULL,
            evidence TEXT NOT NULL, UNIQUE(scope, event_id)
          );
        """)

    def close(self):
        self.db.close()

    @contextmanager
    def tx(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def state(self, scope):
        row = self.db.execute(
            "SELECT cursor,gap FROM stream WHERE scope=?", (scope,)
        ).fetchone()
        return tuple(row) if row else (None, None)

    def observe(self, *, scope, expected, cursor, event_id, evidence,
                before_commit=lambda: None):
        # Scope is bound by the transport configuration, never by the payload.
        # expected is our own previous saved cursor, not a remote sequence number.
        if not all(isinstance(x, str) and x for x in (scope, cursor, event_id)):
            raise ValueError("nonempty scoped identity and cursor required")
        if not isinstance(evidence, dict):
            raise ValueError("evidence must be an object")
        payload = json.dumps(evidence, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False)
        with self.tx():
            saved, gap = self.state(scope)
            if gap is not None:
                return "gap_open"
            previous = self.db.execute(
                "SELECT evidence FROM event WHERE scope=? AND event_id=?",
                (scope, event_id),
            ).fetchone()
            if previous is not None:
                # An opaque cursor on a duplicate need not be newer.
                return "identity_conflict" if previous[0] != payload else "replayed"
            if saved != expected:
                return "stale"
            if cursor == saved:
                return "no_advance"
            self.db.execute(
                "INSERT INTO event(scope,event_id,evidence) VALUES(?,?,?)",
                (scope, event_id, payload),
            )
            self.db.execute(
                """INSERT INTO stream(scope,cursor) VALUES(?,?)
                   ON CONFLICT(scope) DO UPDATE SET cursor=excluded.cursor""",
                (scope, cursor),
            )
            before_commit()
            return "stored"

    def gap(self, *, scope, expected, reason):
        if not all(isinstance(x, str) and x for x in (scope, reason)):
            raise ValueError("scope and reason required")
        with self.tx():
            saved, old = self.state(scope)
            if saved != expected or old is not None:
                return False
            self.db.execute(
                """INSERT INTO stream(scope,cursor,gap) VALUES(?,?,?)
                   ON CONFLICT(scope) DO UPDATE SET gap=excluded.gap""",
                (scope, saved, reason),
            )
            return True

    def page(self, *, scope, grants, token=None, limit=10):
        # Prototype caller supplies its fresh *harness-side* scope grants.
        # Cursors are ordinary data, never bearer credentials.
        if scope not in grants:
            raise PermissionError(scope)
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("bad page size")
        upper = self.db.execute(
            "SELECT coalesce(max(seq),0) FROM event WHERE scope=?", (scope,)
        ).fetchone()[0]
        if token is None:
            token = PageToken(scope, upper)
        if (token.scope != scope or type(token.highwater) is not int
                or type(token.after) is not int
                or not 0 <= token.after <= token.highwater <= upper):
            raise ValueError("invalid snapshot cursor")
        rows = self.db.execute(
            """SELECT seq,event_id,evidence FROM event
              WHERE scope=? AND seq>? AND seq<=? ORDER BY seq LIMIT ?""",
            (scope, token.after, token.highwater, limit + 1),
        ).fetchall()
        entries = [{"seq": r[0], "event_id": r[1], "evidence": json.loads(r[2])}
                   for r in rows[:limit]]
        more = (PageToken(scope, token.highwater, entries[-1]["seq"])
                if len(rows) > limit else None)
        return entries, more
