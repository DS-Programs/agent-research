"""Deterministic, local-only demo of reconciliation against a pinned slot ledger."""
from dataclasses import dataclass
import hashlib
import json
import re
import sqlite3
from datetime import date


class ContractError(ValueError):
    pass


@dataclass(frozen=True)
class Grab:
    # Set by a trusted read adapter. Not extracted from a document or model response.
    pin: str
    raw: bytes
    digest_from_manifest: str


@dataclass(frozen=True)
class ReadGrant:
    # An in-process test stand-in, not a portable credential.
    scopes: frozenset[str]


@dataclass(frozen=True)
class View:
    scope: str
    through: int


def require(scope, grant):
    if not isinstance(grant, ReadGrant) or scope not in grant.scopes:
        raise PermissionError("scope requires an independent grant")


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ContractError("duplicate JSON field")
        result[key] = value
    return result


def load_batch(grab, pin, scope, slot):
    if grab.pin != pin:
        raise ContractError("mixed revisions")
    if hashlib.sha256(grab.raw).hexdigest() != grab.digest_from_manifest:
        raise ContractError("batch bytes differ from pinned manifest")
    doc = json.loads(grab.raw, object_pairs_hook=unique_fields)
    if (not isinstance(doc, dict) or set(doc) != {"scope", "slot", "status", "rows"}
        or doc["scope"] != scope or type(doc["slot"]) is not int or doc["slot"] != slot
        or doc["status"] != "complete" or not isinstance(doc["rows"], list)):
        raise ContractError("invalid or incomplete slot")
    ids = set()
    for r in doc["rows"]:
        if (not isinstance(r, dict) or set(r) != {"id", "article_date", "claim", "source"}
            or any(not isinstance(v, str) or not v.strip() for v in r.values())
            or not re.fullmatch(r"[a-z0-9-]+", r["id"])
            or not r["source"].startswith("https://")):
            raise ContractError("invalid row")
        date.fromisoformat(r["article_date"])
        if r["id"] in ids:
            raise ContractError("duplicate identity within slot")
        ids.add(r["id"])
    return doc["rows"]


class Inbox:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS checkpoints(scope TEXT PRIMARY KEY, slot INTEGER);
        CREATE TABLE IF NOT EXISTS evidence(
            scope TEXT, id TEXT, slot INTEGER, source_pin TEXT, body TEXT,
            PRIMARY KEY(scope,id));
        CREATE TABLE IF NOT EXISTS slots(
            scope TEXT, slot INTEGER, source_pin TEXT, digest TEXT,
            PRIMARY KEY(scope,slot));
        CREATE TABLE IF NOT EXISTS gaps(
            scope TEXT, slot INTEGER, last_seen_pin TEXT, PRIMARY KEY(scope,slot));
        """)

    def close(self):
        self.db.close()

    def _through(self, scope):
        return next(iter(self.db.execute("SELECT slot FROM checkpoints WHERE scope=?", (scope,))), (0,))[0]

    def gap_slots(self, scope, grant):
        require(scope, grant)
        return [r[0] for r in self.db.execute(
            "SELECT slot FROM gaps WHERE scope=? ORDER BY slot", (scope,))]

    def reconcile(self, scope, grant, pin, target, grabbed):
        """Pure-read fixture input; atomic local evidence/checkpoint write.

        target is a trusted adapter's expected high-water (including empty slots),
        not guessed from caller-visible rows or any source timestamp.
        """
        require(scope, grant)
        if type(target) is not int or not 0 <= target <= 10000 or not pin:
            raise ContractError("invalid target")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            done = self._through(scope)
            if target < done:
                raise ContractError("checkpoint cannot move backwards")
            # If the adapter supplies any already-acknowledged slot, ensure immutability.
            for slot, grab in grabbed.items():
                if type(slot) is not int or not 1 <= slot <= target:
                    raise ContractError("unexpected slot")
                if slot <= done:
                    load_batch(grab, pin, scope, slot)
                    row = self.db.execute(
                        "SELECT digest FROM slots WHERE scope=? AND slot=?", (scope, slot)).fetchone()
                    if row != (grab.digest_from_manifest,):
                        raise ContractError("previously committed slot changed")
            needed = range(done + 1, target + 1)
            missing = [slot for slot in needed if slot not in grabbed]
            if missing:
                self.db.executemany("""
                    INSERT INTO gaps VALUES(?,?,?)
                    ON CONFLICT(scope,slot) DO UPDATE SET last_seen_pin=excluded.last_seen_pin
                    """, [(scope, slot, pin) for slot in missing])
                return {"status": "gap", "through": done, "missing": missing, "added": 0}
            added = 0
            for slot in needed:
                grab = grabbed[slot]
                for r in load_batch(grab, pin, scope, slot):
                    try:
                        self.db.execute("INSERT INTO evidence VALUES(?,?,?,?,?)",
                            (scope, r["id"], slot, pin, json.dumps(r, ensure_ascii=False, sort_keys=True)))
                    except sqlite3.IntegrityError as e:
                        raise ContractError("event ID was already used; append a separate correction") from e
                    added += 1
                self.db.execute("INSERT INTO slots VALUES(?,?,?,?)", (scope, slot, pin, grab.digest_from_manifest))
            self.db.execute("""
                INSERT INTO checkpoints VALUES(?,?)
                ON CONFLICT(scope) DO UPDATE SET slot=excluded.slot""", (scope, target))
            self.db.execute("DELETE FROM gaps WHERE scope=? AND slot<=?", (scope, target))
            return {"status": "complete", "through": target, "missing": [], "added": added}

    def view(self, scope, grant):
        require(scope, grant)
        return View(scope, self._through(scope))

    def inventory(self, view, grant):
        require(view.scope, grant)
        if type(view.through) is not int or not 0 <= view.through <= self._through(view.scope):
            raise ContractError("view is ahead of local reconciliation")
        return [dict(json.loads(body), published_slot=slot, source_pin=pin)
                for slot, pin, body in self.db.execute(
                    "SELECT slot, source_pin, body FROM evidence WHERE scope=? AND slot<=? ORDER BY slot,id",
                    (view.scope, view.through))]
