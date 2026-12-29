"""Deterministic, read-only queries over an explicitly rebuilt JSONL corpus index."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import sqlite3
import stat
import sys
import tempfile
import unicodedata
from contextlib import closing, contextmanager
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
FORMAT = "knowledge-sqlite-v3"
ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
STATUS = {"current", "experimental", "historical"}
CLAIM_STATUS = {"supported", "author_reported", "uncertain", "superseded", "contradicted"}
KINDS = ("topic", "method", "claim", "evidence", "source")
DETAIL = {"full", "compact"}
# search_records skips these fields and every reference to another record (*_id, *_ids).
NOT_SEARCHED = ("accessed_at", "coverage", "polarity", "record_type", "status")


class IndexIntegrityError(ValueError):
    """The derived index is missing, stale, malformed, or inconsistent; rebuild it."""


class CorpusReadError(ValueError):
    """Canonical source cannot be read."""


class RevisionError(ValueError):
    """Requested revision is invalid or no longer current."""


class CursorError(ValueError):
    """Cursor is malformed, stale, or not bound to this query."""


class ProjectionLimitError(ValueError):
    """The selected evidence projection exceeds its declared bounds."""


def json_text(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _pairs(pairs):
    row = {}
    for key, value in pairs:
        if key in row:
            raise ValueError(f"duplicate JSON key {key!r}")
        row[key] = value
    return row


def _bad_constant(value):
    raise ValueError(f"non-JSON literal {value}")


def _proper_string(value):
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("invalid Unicode surrogate") from exc


def _format(value, kind):
    if kind == "date":
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError("expected ISO calendar date")
        date.fromisoformat(value)
    elif kind == "date-time":
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?:[Zz]|[+-][0-9]{2}:[0-9]{2})", value):
            raise ValueError("expected date-time with UTC offset")
        # Python 3.10 recognizes only 3 or 6 fractional digits; normalize
        # for validation without rewriting the actual corpus value.
        value = re.sub(r"\.([0-9]+)", lambda m: "." + m[1][:6].ljust(6, "0"), value)
        datetime.fromisoformat(value.replace("Z", "+00:00").replace("z", "+00:00"))
    elif kind == "uri":
        if re.search(r"\s", value):
            raise ValueError("whitespace in URL")
        parts = urlsplit(value)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None:
            raise ValueError("expected an HTTP(S) URL without embedded credentials")
        _ = parts.port


def _check(data, spec, path):
    # This validator intentionally implements only the vocabulary used by our bundled schema.
    def fail(message):
        raise ValueError(f"{path}: {message}")
    if "anyOf" in spec:
        for branch in spec["anyOf"]:
            try:
                _check(data, branch, path)
                return
            except ValueError:
                pass
        fail("expected date or timezone-qualified date-time")
    if "const" in spec and data != spec["const"]:
        fail(f"expected {spec['const']!r}")
    typ = spec.get("type")
    if typ == "object":
        if not isinstance(data, dict):
            fail("expected object")
        fields = spec["properties"]
        missing = sorted(fields.keys() - data.keys())
        extra = sorted(data.keys() - fields.keys())
        if missing or extra:
            fail(f"missing fields {missing}; unknown fields {extra}")
        for key, value in data.items():
            _check(value, fields[key], path + "." + key)
    if typ == "array":
        if not isinstance(data, list):
            fail("expected array")
        for i, value in enumerate(data):
            _check(value, spec["items"], f"{path}[{i}]")
        if spec.get("uniqueItems") and len(set(data)) != len(data):
            fail("duplicate values")
    if typ == "string":
        if not isinstance(data, str):
            fail("expected string")
        try:
            _proper_string(data)
            if "format" in spec:
                _format(data, spec["format"])
        except ValueError as exc:
            fail(str(exc))
        if len(data) < spec.get("minLength", 0):
            fail("empty string")
        if "pattern" in spec and not re.search(spec["pattern"], data):
            fail("invalid string format")
        if "enum" in spec and data not in spec["enum"]:
            fail(f"expected one of {spec['enum']}")


def _read(path):
    try:
        return path.read_bytes()
    except OSError as exc:
        raise CorpusReadError(f"cannot read corpus {path}: {exc}") from exc


def _revision(raw):
    return hashlib.sha256(raw).hexdigest()


def _validate(raw):
    schema = json.loads((HERE / "corpus.schema.json").read_text(encoding="utf-8"))
    specs = schema["$defs"]
    records = {}
    try:
        lines = raw.decode("utf-8").split("\n")
    except UnicodeDecodeError as exc:
        raise ValueError("corpus is not UTF-8") from exc
    if lines[-1] == "":
        lines.pop()
    for i, line in enumerate(lines, 1):
        try:
            row = json.loads(line, object_pairs_hook=_pairs, parse_constant=_bad_constant)
            if not isinstance(row, dict) or not isinstance(row.get("record_type"), str) or row["record_type"] not in specs:
                raise ValueError("missing or unknown record_type")
            _check(row, specs[row["record_type"]], row["record_type"])
            key = row["id"]
            if not ID.fullmatch(key):
                raise ValueError(f"invalid ID {key!r}")
            if key in records:
                raise ValueError(f"duplicate ID {key!r}")
            records[key] = row
        except (ValueError, RecursionError) as exc:
            raise ValueError(f"line {i}: {exc}") from exc
    if not records or not any(r["record_type"] == "topic" for r in records.values()):
        raise ValueError("corpus must contain at least one topic")

    def ref(owner, key, kind):
        if key not in records or records[key]["record_type"] != kind:
            raise ValueError(f"{owner['id']}: {key!r} is not an existing {kind} ID")
        return records[key]

    def link(owner, key, kind, reverse):
        other = ref(owner, key, kind)
        rev = other[reverse]
        if (owner["id"] not in rev if isinstance(rev, list) else owner["id"] != rev):
            raise ValueError(f"{owner['id']}: {key!r} does not link back via {reverse}")

    for row in records.values():
        kind = row["record_type"]
        if kind == "method":
            ref(row, row["topic_id"], "topic")
            for key in row["claim_ids"]:
                link(row, key, "claim", "method_id")
        elif kind == "claim":
            link(row, row["method_id"], "method", "claim_ids")
            for key in row["evidence_ids"]:
                link(row, key, "evidence", "claim_id")
            for key in row["related_claim_ids"]:
                if key == row["id"]:
                    raise ValueError(f"{key}: self-related claim")
                ref(row, key, "claim")  # Relationships between distinct claims may be directional.
        elif kind == "evidence":
            link(row, row["claim_id"], "claim", "evidence_ids")
            ref(row, row["source_id"], "source")
    return records


def validate(corpus):
    raw = _read(Path(corpus))
    records = _validate(raw)
    return _info(_revision(raw), records.values())


def _info(revision, records):
    counts = dict.fromkeys(["topic", "method", "source", "claim", "evidence"], 0)
    for row in records:
        counts[row["record_type"]] += 1
    return {"revision": revision, "format": FORMAT, "counts": counts}


def _index_digest(rows):
    digest = hashlib.sha256()
    for row in rows:  # Include query columns, not only the JSON payload.
        id_, kind, topic, body = row
        if (not isinstance(id_, str) or not isinstance(kind, str)
                or (topic is not None and not isinstance(topic, str))
                or not isinstance(body, str)):
            raise IndexIntegrityError("index records contain invalid storage types; run build")
        digest.update(json_text(tuple(row)).encode("utf-8") + b"\n")
    return digest.hexdigest()


def _check_distinct_paths(corpus, db):
    if corpus.resolve() == db.resolve():
        raise ValueError("corpus and DB must be different paths")
    try:
        same_file = corpus.samefile(db)
    except FileNotFoundError:
        return  # A new destination is allowed.
    if same_file:
        raise ValueError("corpus and DB must be different paths")


def build(corpus, db):
    corpus, db = Path(corpus), Path(db)
    try:
        parent_mode = db.parent.stat().st_mode
    except (FileNotFoundError, NotADirectoryError) as exc:
        raise ValueError(f"index directory not found: {db.parent}") from exc
    if not stat.S_ISDIR(parent_mode):
        raise ValueError(f"index directory not found: {db.parent}")
    _check_distinct_paths(corpus, db)
    raw = _read(corpus)
    records = _validate(raw)
    rev = _revision(raw)
    rows = sorted(
        (r["id"], r["record_type"], r.get("topic_id"), json_text(r)) for r in records.values()
    )
    fd, temp = tempfile.mkstemp(prefix=f".{db.name}.", suffix=".tmp", dir=db.parent)
    try:
        os.close(fd)
        with closing(sqlite3.connect(temp)) as conn, conn:
            conn.executescript("""
                CREATE TABLE meta (
                    key TEXT PRIMARY KEY, value TEXT NOT NULL
                ) WITHOUT ROWID;
                CREATE TABLE records (
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, topic TEXT, body TEXT NOT NULL
                ) WITHOUT ROWID;
            """)
            conn.executemany("INSERT INTO meta VALUES(?, ?)", [
                ("revision", rev), ("format", FORMAT), ("row_count", str(len(rows))),
                ("records_digest", _index_digest(rows)),
            ])
            conn.executemany("INSERT INTO records VALUES(?, ?, ?, ?)", rows)
        if _revision(_read(corpus)) != rev:
            raise ValueError("corpus changed during index build; retry")
        _check_distinct_paths(corpus, db)
        os.replace(temp, db)
    finally:
        Path(temp).unlink(missing_ok=True)
    return _info(rev, records.values())


def _normal(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _words(q):
    # Tokenize each whitespace-delimited segment independently: retain a
    # punctuation-bearing alias when splitting would discard all its terms
    # (C++, C#, R&D), even if other segments have ordinary words.
    # Ignore isolated ASCII characters and punctuation-only separators.
    words = []
    for segment in q.split():
        segment = segment.strip(",;:!?()[]{}\"'")
        terms = [w for w in re.findall(r"[^\W_]+", segment)
                 if len(w) > 1 or not w.isascii()]
        words.extend(terms or ([segment] if len(segment) > 1 and any(map(str.isalnum, segment)) else []))
    return words or [q]


def _find(word, value):
    """Where a normalized word matches in a normalized value, or -1."""
    if len(word) == 1 and word.isascii() and word.isalnum():
        # A bare ASCII letter/digit is a token, not an arbitrary
        # substring of unrelated words. Short CJK remains searchable.
        match = re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", value)
        return match.start() if match else -1
    return value.find(word)


def _contains(word, value):
    return _find(word, value) >= 0


def _texts(row):
    """Every searchable string of a record."""

    def walk(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for item in value.values():
                yield from walk(item)
        elif isinstance(value, list):
            for item in value:
                yield from walk(item)
    for key, value in sorted(row.items()):
        if key not in NOT_SEARCHED and not key.endswith(("_id", "_ids")):
            yield from walk(value)


def _snippet(text, word, width=200):
    """The original text around the match that the search found in the normalized text.

    A match of at most `width` original characters is always shown whole. A longer one is cut at its end.
    """
    # Normalizing moves positions (full width, ligatures, runs of spaces), so look for the
    # shortest prefix of the original whose normalized form is longer than a given length.
    def prefix(length):
        low, high = 0, len(text)
        while low < high:
            middle = (low + high) // 2
            if len(_normal(text[:middle])) > length:
                high = middle
            else:
                low = middle + 1
        return low
    at = _find(word, _normal(text))
    begin, end = prefix(at) - 1, prefix(at + len(word) - 1)
    # A combining mark adds no length, so it may still be missing from the end of the match.
    while end < len(text) and end - begin < width and word not in _normal(text[begin:end]):
        end += 1
    start = max(0, begin - max(0, min(width // 4, width - (end - begin))))
    return ("…" if start else "") + text[start:start + width] + ("…" if start + width < len(text) else "")


def _limit(value):
    if type(value) is not int or not 1 <= value <= 100:
        raise ValueError("limit must be an integer between 1 and 100")


def _token(data):
    return base64.urlsafe_b64encode(json_text(data).encode("utf-8")).decode("ascii").rstrip("=")


def _untoken(value):
    try:
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,8192}", value):
            raise ValueError("invalid cursor characters")
        result = json.loads(base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True))
        if not isinstance(result, dict) or _token(result) != value:
            raise ValueError("invalid cursor encoding")
        return result
    except (ValueError, RecursionError, UnicodeError) as exc:
        raise CursorError("invalid cursor") from exc


class KnowledgeDB:
    """Existing derived index. Requires the canonical corpus and never builds on read."""

    def __init__(self, corpus: Path, db: Path, *, eager=True):
        self.corpus = Path(corpus)
        self.db = Path(db)
        if eager:
            with self._open():
                pass

    @contextmanager
    def _open(self, expected_revision=None):
        rev = _revision(_read(self.corpus))
        if expected_revision is not None and expected_revision != rev:
            raise RevisionError("requested revision does not match the current corpus snapshot")
        if not self.db.is_file():
            raise IndexIntegrityError(f"index missing: {self.db}; run build")
        try:
            # Named read-only file, pinned sqlite transaction to avoid mixed-query snapshots.
            with closing(sqlite3.connect(self.db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
                conn.execute("PRAGMA query_only=ON")
                conn.execute("BEGIN")
                # No independent secondary index or rowid lookup can bypass the
                # digest-checked logical rows. Check SQLite's physical structure
                # too, under the same read transaction as the actual query.
                if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise IndexIntegrityError("index SQLite integrity check failed; run build")
                meta = dict(conn.execute("SELECT key, value FROM meta"))
                if meta.get("format") != FORMAT:
                    raise IndexIntegrityError("unsupported index format; run build")
                if meta.get("revision") != rev:
                    raise IndexIntegrityError("index is stale; run build")
                count, = conn.execute("SELECT count(*) FROM records").fetchone()
                rows = conn.execute("SELECT id, kind, topic, body FROM records ORDER BY id")
                if str(count) != meta.get("row_count") or _index_digest(rows) != meta.get("records_digest"):
                    raise IndexIntegrityError("index records do not match the built snapshot; run build")
                if not conn.execute("SELECT 1 FROM records WHERE kind='topic' LIMIT 1").fetchone():
                    raise IndexIntegrityError("index has no topics; run build")
                yield conn, rev
        except (sqlite3.Error, UnicodeDecodeError) as exc:
            raise IndexIntegrityError(f"cannot read index: {exc}; run build") from exc

    @staticmethod
    def _rows(conn, kind, topic=None):
        sql, params = "SELECT body FROM records WHERE kind=?", [kind]
        if topic is not None:
            sql += " AND topic=?"
            params.append(topic)
        return [json.loads(body) for (body,) in conn.execute(sql + " ORDER BY id", params)]

    @staticmethod
    def _get(conn, key, kind):
        if not isinstance(key, str):
            raise ValueError(f"expected {kind} ID string")
        result = conn.execute("SELECT body FROM records WHERE id=? AND kind=?", (key, kind)).fetchone()
        if result is None:
            raise KeyError(f"unknown {kind} {key!r}")
        return json.loads(result[0])

    @staticmethod
    def _page(items, total, rev, **fields):
        return {"items": items, "total": total, "returned": len(items), "revision": rev, **fields}

    @staticmethod
    def _continue(rows, bound, limit, cursor):
        """One page of ID-ordered rows, plus a cursor bound to the revision and filters."""
        offset = 0
        if cursor is not None:
            data = _untoken(cursor)
            anchor = data.pop("after", None)
            if data != bound:
                raise CursorError("cursor does not match corpus revision, topic or filters")
            ids = [record["id"] for record in rows]
            if anchor not in ids or anchor == ids[-1]:
                raise CursorError("cursor anchor is not a valid continuation")
            offset = ids.index(anchor) + 1
        page = rows[offset : offset + limit]
        more = offset + len(page) < len(rows)
        return page, _token({**bound, "after": page[-1]["id"]}) if more else None

    def _coverage(self, conn, topic):
        topics = self._rows(conn, "topic") if topic is None else [self._get(conn, topic, "topic")]
        return {t["id"]: {"coverage": t["coverage"], "coverage_note": t["coverage_note"]} for t in topics}

    def info(self):
        with self._open() as (conn, rev):
            data = _info(rev, ())
            data["counts"].update(dict(conn.execute("SELECT kind, count(*) FROM records GROUP BY kind")))
            return data

    def list_topics(self):
        with self._open() as (conn, rev):
            rows = self._rows(conn, "topic")
            return self._page(rows, len(rows), rev)

    def list_methods(self, topic, limit=20, cursor=None, scope=None, status=None, detail="full"):
        _limit(limit)
        if not isinstance(detail, str) or detail not in DETAIL:
            raise ValueError("invalid detail level")
        if scope is not None and (not isinstance(scope, str) or not _normal(scope)):
            raise ValueError("scope filter must be a non-empty string")
        if status is not None and (not isinstance(status, str) or status not in STATUS):
            raise ValueError("invalid method status")
        scope = _normal(scope) if scope is not None else None
        with self._open() as (conn, rev):
            owner = self._get(conn, topic, "topic")
            rows = [
                row for row in self._rows(conn, "method", topic)
                if (scope is None or scope in map(_normal, row["scope"]))
                and (status is None or status == row["status"])
            ]
            bound = {"revision": rev, "topic": topic, "scope": scope, "status": status}
            page, continuation = self._continue(rows, bound, limit, cursor)
            if detail == "compact":
                page = [{key: row[key] for key in ("id", "title", "aliases", "status")} for row in page]
            return self._page(
                page, len(rows), rev, topic=topic, coverage=owner["coverage"],
                coverage_note=owner["coverage_note"], scope=scope, status=status, next_cursor=continuation,
            )

    def search(self, query, topic=None, limit=10):
        _limit(limit)
        if not isinstance(query, str) or not _normal(query):
            raise ValueError("search query must be a non-empty string")
        q = _normal(query)
        words = _words(q)
        with self._open() as (conn, rev):
            coverage = self._coverage(conn, topic)
            selected = []
            for row in self._rows(conn, "method", topic):
                exact = q in {_normal(row["title"]), _normal(row["id"]), *map(_normal, row["aliases"])}
                fields = [
                    (8, [row["title"], row["id"], *row["aliases"]]),
                    (4, [row["summary"], *row["scope"]]),
                    (1, [*row["implementation"], *row["tradeoffs"]["pros"], *row["tradeoffs"]["cons"]]),
                ]
                score = 0
                matched = set()
                for weight, values in fields:
                    normalized = [_normal(value) for value in values]
                    matches = {word for word in words if any(_contains(word, value) for value in normalized)}
                    score += weight * (len(matches) + 2 * any(_contains(q, value) for value in normalized))
                    matched.update(matches)
                if score or exact:
                    selected.append((exact, len(matched), score, row))
            selected.sort(key=lambda result: (-result[0], -result[1], -result[2], result[3]["id"]))
            return self._page(
                [row for _, _, _, row in selected[:limit]], len(selected), rev,
                topic=topic, query=query, coverage=coverage, ranked=True, search_scope="method_records_only",
            )

    def list_claims(self, topic=None, status=None, source_id=None, limit=50, cursor=None):
        """Every claim that passes the filters, in ID order. Rows are compact; read one with get_claim."""
        _limit(limit)
        if status is not None and (not isinstance(status, str) or status not in CLAIM_STATUS):
            raise ValueError("invalid claim status")
        with self._open() as (conn, rev):
            coverage = self._coverage(conn, topic)  # An unknown topic or source is an error, not an empty list.
            methods = None if topic is None else {m["id"] for m in self._rows(conn, "method", topic)}
            cited = None
            if source_id is not None:
                self._get(conn, source_id, "source")
                cited = {e["claim_id"] for e in self._rows(conn, "evidence") if e["source_id"] == source_id}
            rows = [
                {key: claim[key] for key in ("id", "method_id", "status")} for claim in self._rows(conn, "claim")
                if (methods is None or claim["method_id"] in methods)
                and (status is None or claim["status"] == status) and (cited is None or claim["id"] in cited)
            ]
            bound = {"list": "claims", "revision": rev, "topic": topic, "status": status, "source_id": source_id}
            page, continuation = self._continue(rows, bound, limit, cursor)
            return self._page(page, len(rows), rev, topic=topic, status=status, source_id=source_id,
                              coverage=coverage, next_cursor=continuation)

    def search_records(self, query, topic=None, kind=None, limit=20):
        """Literal word search over all record text. Compact hits, most matched words first."""
        _limit(limit)
        if not isinstance(query, str) or not _normal(query):
            raise ValueError("search query must be a non-empty string")
        if kind is not None and (not isinstance(kind, str) or kind not in KINDS):
            raise ValueError("invalid record kind")
        words = list(dict.fromkeys(_words(_normal(query))))
        with self._open() as (conn, rev):
            coverage = self._coverage(conn, topic)
            records = {k: self._rows(conn, k) for k in KINDS}
            if topic is not None:
                # Sources belong to a topic only through the evidence that cites them.
                keep = {"topic": {topic}, "method": {m["id"] for m in records["method"] if m["topic_id"] == topic}}
                keep["claim"] = {c["id"] for c in records["claim"] if c["method_id"] in keep["method"]}
                evidence = [e for e in records["evidence"] if e["claim_id"] in keep["claim"]]
                keep["evidence"] = {e["id"] for e in evidence}
                keep["source"] = {e["source_id"] for e in evidence}
                records = {k: [r for r in rows if r["id"] in keep[k]] for k, rows in records.items()}
            parent = {"method": "topic_id", "claim": "method_id", "evidence": "claim_id"}
            hits = []
            for rank, k in enumerate(KINDS):
                if kind not in (None, k):
                    continue
                for row in records[k]:
                    texts = [(text, _normal(text)) for text in _texts(row)]
                    found = [w for w in words if any(_contains(w, normal) for _, normal in texts)]
                    if not found:
                        continue
                    # Show the text that holds the most words; the ID alone says little.
                    best = max(texts, key=lambda t: (sum(_contains(w, t[1]) for w in found), t[0] != row["id"]))
                    word = next(w for w in found if _contains(w, best[1]))
                    item = {"kind": k, "id": row["id"], "matched_words": len(found), "snippet": (best[0], word)}
                    item.update({key: row[key] for key in ("title", "status", parent.get(k)) if key in row})
                    hits.append((-len(found), rank, row["id"], item))
            hits.sort(key=lambda hit: hit[:3])
            shown = [item for *_, item in hits[:limit]]
            for item in shown:
                item["snippet"] = _snippet(*item["snippet"])
            return self._page(shown, len(hits), rev, topic=topic, kind=kind,
                              query=query, words=words, coverage=coverage, ranked=True,
                              search_scope="all_records" if kind is None else f"{kind}_records_only")

    def project_evidence(self, method_ids, revision):
        """Exact compact provenance for the supplied method subset; no topic coverage claim."""
        if not isinstance(revision, str) or not re.fullmatch("[0-9a-f]{64}", revision):
            raise RevisionError("invalid requested revision")
        if (not isinstance(method_ids, (list, tuple)) or not 1 <= len(method_ids) <= 32
                or not all(isinstance(x, str) and 0 < len(x) <= 256 for x in method_ids)
                or len(set(method_ids)) != len(method_ids)):
            raise ValueError("expected 1–32 distinct method IDs")
        with self._open(revision) as (conn, rev):
            methods, paths = [], []
            claims, evidence_records, sources = {}, {}, {}
            claim_count = 0
            for mid in sorted(method_ids):
                method = self._get(conn, mid, "method")
                methods.append({"id": mid, "topic_id": method["topic_id"]})
                claim_ids = method["claim_ids"]
                claim_count += len(claim_ids)
                if len(set(claim_ids)) != len(claim_ids):
                    raise IndexIntegrityError("index duplicate claim IDs; run build")
                if claim_count > 128:
                    raise ProjectionLimitError("projection claim cap exceeded")
                for cid in sorted(claim_ids):
                    claim = self._get(conn, cid, "claim")
                    if claim["method_id"] != mid:
                        raise IndexIntegrityError("index claim ownership mismatch; run build")
                    claims[cid] = claim
                    evidence_ids = claim["evidence_ids"]
                    if len(set(evidence_ids)) != len(evidence_ids):
                        raise IndexIntegrityError("index duplicate evidence IDs; run build")
                    if len(paths) + len(evidence_ids) > 128:
                        raise ProjectionLimitError("projection evidence cap exceeded")
                    for eid in sorted(evidence_ids):
                        evidence = self._get(conn, eid, "evidence")
                        if evidence["claim_id"] != cid:
                            raise IndexIntegrityError("index evidence ownership mismatch; run build")
                        evidence_records[eid] = evidence
                        sid = evidence["source_id"]
                        if sid not in sources:
                            sources[sid] = self._get(conn, sid, "source")
                        source = sources[sid]
                        paths.append(dict(method_id=mid, claim_id=cid, evidence_id=eid,
                                          source_id=source["id"], locator=evidence["locator"],
                                          source_revision=source["revision"]))
            out = dict(revision=rev, methods=methods, paths=paths,
                       claims=claims, evidence=evidence_records, sources=sources,
                       scope="requested_methods_only")
            if len(json.dumps(out, ensure_ascii=True).encode()) > 48_000:
                raise ProjectionLimitError("projection output cap exceeded")
            return out

    def get_method(self, id, revision=None):
        with self._open(revision) as (conn, rev):
            return {**self._get(conn, id, "method"), "revision": rev}

    def get_claim(self, id, revision=None):
        with self._open(revision) as (conn, rev):
            return {**self._get(conn, id, "claim"), "revision": rev}

    def get_evidence(self, id, revision=None):
        with self._open(revision) as (conn, rev):
            evidence = self._get(conn, id, "evidence")
            return {**evidence, "source": self._get(conn, evidence["source_id"], "source"), "revision": rev}


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--corpus", type=Path, default=HERE / "corpus.jsonl")
    cli.add_argument("--db", type=Path, default=HERE / "index.sqlite")
    sub = cli.add_subparsers(dest="command", required=True)
    for command in ("build", "validate", "info", "list-topics"):
        sub.add_parser(command)
    list_methods = sub.add_parser("list-methods")
    list_methods.add_argument("topic")
    list_methods.add_argument("--limit", type=int, default=20)
    list_methods.add_argument("--cursor")
    list_methods.add_argument("--scope")
    list_methods.add_argument("--status", choices=sorted(STATUS))
    list_methods.add_argument("--detail", choices=sorted(DETAIL), default="full")
    list_claims = sub.add_parser("list-claims")
    list_claims.add_argument("--topic")
    list_claims.add_argument("--status", choices=sorted(CLAIM_STATUS))
    list_claims.add_argument("--source-id")
    list_claims.add_argument("--limit", type=int, default=50)
    list_claims.add_argument("--cursor")
    search_records = sub.add_parser("search-records")
    search_records.add_argument("query")
    search_records.add_argument("--topic")
    search_records.add_argument("--kind", choices=KINDS)
    search_records.add_argument("--limit", type=int, default=20)
    search = sub.add_parser("search")
    search.add_argument("query")
    search.add_argument("--topic")
    search.add_argument("--limit", type=int, default=10)
    for command in ("get-method", "get-evidence", "get-claim"):
        getter = sub.add_parser(command)
        getter.add_argument("id")
        getter.add_argument("--revision", help="required corpus revision from a prior response")
    project = sub.add_parser("project-evidence")
    project.add_argument("method_ids", nargs="+")
    project.add_argument("--revision", required=True)
    args = cli.parse_args(argv)
    options = vars(args).copy()
    for key in ("command", "corpus", "db"):
        options.pop(key)
    try:
        if args.command == "build":
            result = build(args.corpus, args.db)
        elif args.command == "validate":
            result = validate(args.corpus)
        else:
            db = KnowledgeDB(args.corpus, args.db, eager=args.command != "project-evidence")
            result = getattr(db, args.command.replace("-", "_"))(**options)
        print(json_text(result))
    except (ValueError, KeyError, OSError, sqlite3.Error) as exc:
        print(f"kb: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    # The CLI is a machine-facing UTF-8 JSON interface, independent of locale.
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
