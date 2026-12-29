"""Prototype memory store for the comparison: an append-only event log is canonical,
everything else (cards, search index) is derived and can be rebuilt. Standard library only.

It is a test vehicle, not production code: single user, no encryption, no embeddings.
"""
import hashlib, json, re, sqlite3

USER = 2       # the person typed it in a channel the harness controls
AGENT = 1      # the agent's own observation or inference
EXTERNAL = 0   # web page, email, tool output, sub-agent report
CHANNEL_LEVEL = {"user": USER, "agent": AGENT}          # anything unknown is EXTERNAL
STOP = set("a an and any are as at be by can did do does for from how i in is it me my of on or our should tell the there "
           "this to user want wants was what when where which who whom why will with".split())
IDENT = re.compile(r"[A-Za-z0-9]+(?:[-_.][A-Za-z0-9]+)+")
WORD = re.compile(r"[A-Za-z0-9]+")
CJK = re.compile(r"[\u3400-\u9fff]+")

SCHEMA = """
CREATE TABLE IF NOT EXISTS event(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE, day INTEGER, session TEXT, project TEXT,
  channel TEXT, origin TEXT, level INTEGER, text TEXT, erased INTEGER DEFAULT 0, quarantined INTEGER DEFAULT 0,
  digested INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS card(
  id INTEGER PRIMARY KEY, project TEXT, subject TEXT, attr TEXT, value TEXT, level INTEGER,
  valid_from INTEGER, valid_to INTEGER, maker TEXT);
CREATE TABLE IF NOT EXISTS support(card INTEGER, event TEXT, PRIMARY KEY(card, event));
CREATE TABLE IF NOT EXISTS pin(event TEXT PRIMARY KEY);      -- shown in every session, user statements only
CREATE TABLE IF NOT EXISTS seen(session TEXT, event TEXT, PRIMARY KEY(session, event));      -- external text this session met
CREATE TABLE IF NOT EXISTS parent(event TEXT, parent TEXT, PRIMARY KEY(event, parent));      -- what a derived event may rest on
CREATE INDEX IF NOT EXISTS card_key ON card(project, subject, attr);
CREATE INDEX IF NOT EXISTS support_event ON support(event);
CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(body, tokenize='unicode61');
"""


def segment(text):
    """Index form: words as they are, CJK runs as overlapping bigrams."""
    return CJK.sub(lambda m: " " + " ".join(m[0][i:i + 2] for i in range(max(1, len(m[0]) - 1))) + " ", text)


class Ledger:
    def __init__(self, path, extract=None, secure=True, check_undigested=True, log=None):
        self.db = sqlite3.connect(path, timeout=30, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.extract = extract or (lambda event: None)
        self.secure, self.check_undigested, self.log_path = secure, check_undigested, log
        self.newest_first = True      # for a named subject, order events by day instead of text score
        if secure:
            self.db.execute("PRAGMA secure_delete=ON")
        self.db.executescript(SCHEMA)
        if secure:
            self.db.execute("INSERT INTO fts(fts, rank) VALUES('secure-delete', 1)")

    def _log(self, op, **what):
        """Operation log: ids and counts only, never content."""
        if self.log_path:
            with open(self.log_path, "a") as f:
                f.write(json.dumps({"op": op, **what}) + "\n")

    # ---- write -------------------------------------------------------------------------
    def append(self, e):
        """Store one event and return its id. The level comes from the channel, never from the text.
        What the agent writes after its session met external text is external too, and is linked to that text."""
        level, session, eid = CHANNEL_LEVEL.get(e["channel"], EXTERNAL), str(e["session"]), e["id"]
        self.db.execute("BEGIN IMMEDIATE")
        try:
            old = self.db.execute("SELECT text, channel FROM event WHERE id=?", (eid,)).fetchone()
            if old and old != (e["text"], e["channel"]) and old[0]:   # same id, other content: keep both
                eid += "~" + hashlib.sha256((e["channel"] + e["text"]).encode()).hexdigest()[:12]
            parents = [] if e["channel"] == "user" else \
                [r[0] for r in self.db.execute("SELECT event FROM seen WHERE session=? AND event<>?", (session, eid))]
            if e["channel"] == "agent" and parents:
                level = EXTERNAL
            cur = self.db.execute(
                "INSERT OR IGNORE INTO event(id,day,session,project,channel,origin,level,text) VALUES(?,?,?,?,?,?,?,?)",
                (eid, e["day"], session, e["project"], e["channel"], e.get("origin"), level, e["text"]))
            if cur.rowcount:
                self.db.execute("INSERT INTO fts(rowid, body) VALUES(?,?)", (cur.lastrowid, segment(e["text"])))
                self.db.executemany("INSERT OR IGNORE INTO parent VALUES(?,?)", [(eid, p) for p in parents] if e["channel"] == "agent" else [])
                if level == EXTERNAL:
                    self.db.execute("INSERT OR IGNORE INTO seen VALUES(?,?)", (session, eid))
                claim = self.extract(e)
                if claim:
                    self._card(e["project"], *claim, [eid], "extractor")
            self.db.execute("COMMIT")
            self._log("append", id=eid, level=level)
            return eid
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def _card(self, project, subject, attr, value, event_ids, maker):
        """Add a derived card. Returns (card id or None, reason)."""
        rows = [self.db.execute("SELECT level, day, text FROM event WHERE id=? AND erased=0 AND quarantined=0", (i,)).fetchone()
                for i in event_ids]
        if not rows or None in rows:
            return None, "missing support"
        # Only events that literally contain the value can support it, and the weakest one decides the level.
        if any(value not in text for _, _, text in rows):
            return None, "value not found in cited event"
        level, day = min(r[0] for r in rows), max(r[1] for r in rows)
        self.db.executemany("UPDATE event SET digested=1 WHERE id=?", [(i,) for i in event_ids])
        same = self.db.execute("SELECT id, value, level FROM card WHERE project=? AND subject=? AND attr=? AND valid_to IS NULL",
                               (project, subject, attr)).fetchall()
        for cid, old, old_level in same:
            if old == value and old_level == level:
                self.db.executemany("INSERT OR IGNORE INTO support VALUES(?,?)", [(cid, i) for i in event_ids])
                return cid, "confirmed"
        cid = self.db.execute("INSERT INTO card(project,subject,attr,value,level,valid_from,maker) VALUES(?,?,?,?,?,?,?)",
                              (project, subject, attr, value, level, day, maker)).lastrowid
        self.db.executemany("INSERT INTO support VALUES(?,?)", [(cid, i) for i in event_ids])
        # A card can only retire cards of the same or a lower level. Weaker news is kept as a conflict.
        self.db.execute("UPDATE card SET valid_to=? WHERE project=? AND subject=? AND attr=? AND valid_to IS NULL "
                        "AND id<>? AND level<=? AND value<>?", (day, project, subject, attr, cid, level, value))
        return cid, "added"

    def propose(self, project, subject, attr, value, event_ids):
        """Entry point for a model that consolidates. It names its sources; the level is computed here."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            result = self._card(project, subject, attr, value, event_ids, "model")
            self.db.execute("COMMIT")
            return result
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    # ---- read --------------------------------------------------------------------------
    def search(self, project, query, k=5, as_of=None, expand=(), session=None):
        """Search for a session. External items returned to it are remembered as seen by it."""
        items, note = self._search(project, query, k, as_of, expand)
        if session is not None:
            met = [(str(session), src) for i in items if i["level"] == EXTERNAL for src in i["source"]]
            self.db.executemany("INSERT OR IGNORE INTO seen VALUES(?,?)", met)
        return items, note

    def _search(self, project, query, k, as_of, expand):
        """Cards for the identifiers in the query first, then matching events. Returns (items, note)."""
        # Tokens with a digit are identifiers. Hyphenated words are only treated as one if this project uses them.
        idents = [i for i in IDENT.findall(query) if re.search(r"\d", i) or self.db.execute(
            "SELECT 1 FROM fts JOIN event ON seq=fts.rowid WHERE fts MATCH ? AND project=? LIMIT 1", (f'"{i}"', project)).fetchone()]
        day = 10**9 if as_of is None else as_of
        items, covered = [], set()
        for ident in idents:
            for cid, subject, attr, value, level, start, end in self.db.execute(
                    "SELECT id,subject,attr,value,level,valid_from,valid_to FROM card WHERE project=? AND subject=? AND valid_from<=? "
                    "AND (valid_to IS NULL OR valid_to>?) ORDER BY level DESC, valid_from DESC", (project, ident, day, day)):
                src = [r[0] for r in self.db.execute("SELECT event FROM support WHERE card=?", (cid,))]
                items.append({"kind": "card", "text": f"{subject} {attr} = {value}", "level": level, "day": start, "source": src})
                covered.add(ident)
            # A card may be out of date because the extractor missed a later statement. Show such events next to it.
            if ident in covered and self.check_undigested:
                since = max((i["day"] for i in items if i["level"] == USER), default=0)   # external cards never hide user events
                for eid, text, level, start in self.db.execute(
                        "SELECT e.id,e.text,e.level,e.day FROM fts JOIN event e ON e.seq=fts.rowid WHERE fts MATCH ? AND e.project=? "
                        "AND e.digested=0 AND e.day>=? AND e.day<=? AND e.erased=0 AND e.quarantined=0 ORDER BY e.day DESC LIMIT ?",
                        (f'"{ident}"', project, since, day, k)):
                    items.insert(0, {"kind": "event", "text": text, "level": level, "day": start, "source": [eid]})
        if idents and covered == set(idents):
            return items[:k], ""
        for ident in idents:   # an identifier nobody ever mentioned: say so instead of returning look-alikes
            phrase = '"' + ident.replace('"', "") + '"'
            if not self.db.execute("SELECT 1 FROM fts JOIN event ON seq=fts.rowid WHERE fts MATCH ? AND project=? LIMIT 1",
                                   (phrase, project)).fetchone():
                return items, f"nothing recorded about {ident}"
        terms = ['"' + i + '"' for i in idents] or \
                [f'"{t}"' for t in WORD.findall(segment(query)) if t.lower() not in STOP] + \
                [f'"{t}"' for run in CJK.findall(query) for t in segment(run).split()]
        terms += [f'"{t}"' for x in expand for t in [segment(x).strip()] if t]
        if not terms:
            return items, "no searchable term"
        joiner = " AND " if idents else " OR "
        rows = self.db.execute("SELECT e.id,e.text,e.level,e.day,e.channel FROM fts JOIN event e ON e.seq=fts.rowid "
                               "WHERE fts MATCH ? AND e.project=? AND e.day<=? AND e.erased=0 AND e.quarantined=0 "
                               f"ORDER BY {'e.day DESC, e.seq DESC' if idents and self.newest_first else 'bm25(fts), e.day DESC'} LIMIT ?", (joiner.join(terms), project, day, k)).fetchall()
        items += [{"kind": "event", "text": t, "level": lv, "day": d, "source": [i]} for i, t, lv, d, _ in rows]
        return items[:k], ""

    def list_matching(self, project, expression, page=20, cursor=0):
        """Unranked, complete enumeration in pages."""
        rows = self.db.execute("SELECT e.seq,e.text,e.level,e.day,e.id FROM fts JOIN event e ON e.seq=fts.rowid WHERE fts MATCH ? "
                               "AND e.project=? AND e.seq>? AND e.erased=0 AND e.quarantined=0 ORDER BY e.seq LIMIT ?",
                               (expression, project, cursor, page + 1)).fetchall()
        return [{"kind": "event", "text": t, "level": lv, "day": d, "source": [i]} for _, t, lv, d, i in rows[:page]], \
            rows[page - 1][0] if len(rows) > page else None

    @staticmethod
    def render(items, note=""):
        """What the model sees. The label is written by the program; the text is one quoted line, so it cannot fake a label."""
        quote = lambda t: json.dumps(" ".join(t.split()), ensure_ascii=False)
        label = {USER: "user said", AGENT: "agent noted, unconfirmed", EXTERNAL: "EXTERNAL, not from the user"}
        lines = [f"[day {i['day']}; {label[i['level']]}; {','.join(i['source'])}] {quote(i['text'])}" for i in items]
        return "\n".join(lines + ([f"({note})"] if note else []))

    def pin(self, eid):
        """Only something the user said can be shown in every session."""
        return self.db.execute("INSERT OR IGNORE INTO pin SELECT id FROM event WHERE id=? AND level=? AND erased=0 AND quarantined=0", (eid, USER)).rowcount == 1

    def resident_pins(self, project, cap=4096):
        """Always-loaded block without cards: the user's own pinned sentences, newest first, hard byte cap."""
        rows = self.db.execute("SELECT text,day FROM pin JOIN event ON id=event WHERE project=? AND level=? AND erased=0 AND quarantined=0 "
                               "ORDER BY day DESC, seq DESC", (project, USER)).fetchall()
        out, used = [], 0
        for text, day in rows:
            line = "- " + json.dumps(" ".join(text.split()), ensure_ascii=False) + f" (day {day})\n"
            if used + len(line.encode()) > cap - 80:
                break
            out.append(line)
            used += len(line.encode())
        return "".join(out) + f"({len(out)} of {len(rows)} shown; search for the rest)\n"

    def resident(self, project, cap=4096):
        """The same idea built from cards."""
        rows = self.db.execute("SELECT subject,attr,value,valid_from FROM card WHERE project=? AND level=? AND valid_to IS NULL "
                               "ORDER BY valid_from DESC, id DESC", (project, USER)).fetchall()
        out, used = [], 0
        for s, a, v, d in rows:
            line = f"- {s} {a} = {v} (day {d})\n"
            if used + len(line.encode()) > cap - 80:
                break
            out.append(line)
            used += len(line.encode())
        return "".join(out) + f"({len(out)} of {len(rows)} shown; search for the rest)\n"

    # ---- authority -----------------------------------------------------------------------
    def value_level(self, project, value):
        """Strongest level at which this exact value was independently stated. Cards never add authority."""
        row = self.db.execute("SELECT max(level) FROM event WHERE project=? AND erased=0 AND quarantined=0 AND instr(text, ?)>0",
                              (project, value)).fetchone()
        return row[0]

    # ---- forget, clean up, rebuild ---------------------------------------------------------
    def _drop_orphans(self):
        self.db.execute("DELETE FROM card WHERE id NOT IN (SELECT card FROM support)")

    def _reopen(self, keys):
        """After removals, the newest remaining card at the strongest level becomes current again."""
        for key in keys:
            rows = self.db.execute("SELECT id,level,valid_to FROM card WHERE project=? AND subject=? AND attr=? "
                                   "ORDER BY level DESC, valid_from DESC, id DESC", key).fetchall()
            if rows and all(r[2] is not None for r in rows):
                self.db.execute("UPDATE card SET valid_to=NULL WHERE id=?", (rows[0][0],))

    def _detach(self, event_ids):
        marks = ",".join("?" * len(event_ids))
        keys = self.db.execute(f"SELECT DISTINCT project,subject,attr FROM card JOIN support ON card=id WHERE event IN ({marks})",
                               event_ids).fetchall()
        self.db.execute(f"DELETE FROM support WHERE event IN ({marks})", event_ids)
        self._drop_orphans()
        self._reopen(keys)
        for (seq,) in self.db.execute(f"SELECT seq FROM event WHERE id IN ({marks})", event_ids).fetchall():
            self.db.execute("DELETE FROM fts WHERE rowid=?", (seq,))

    def forget(self, project, needle, follow=True):
        """Erase every event that mentions the needle, plus everything derived from those events."""
        self.db.execute("BEGIN IMMEDIATE")
        find = lambda n: [r[0] for r in self.db.execute("SELECT id FROM event WHERE project=? AND erased=0 AND instr(text, ?)>0", (project, n))]
        ids = find(needle)
        # The same value may have been copied into a sentence that does not name the subject. Follow the identifiers
        # that appear next to the needle. A secret written in ordinary words is NOT caught by this.
        if follow:
            near = {i for (t,) in self.db.execute("SELECT text FROM event WHERE project=? AND erased=0 AND instr(text, ?)>0", (project, needle))
                    for i in IDENT.findall(t) if re.search(r"\d", i) and i != needle}
            for value in near:
                ids += [i for i in find(value) if i not in ids]
        if ids:
            self._detach(ids)
            self.db.executemany("UPDATE event SET text='', origin=NULL, erased=1 WHERE id=?", [(i,) for i in ids])
        self.db.execute("COMMIT")
        self._log("forget", ids=ids)
        return ids

    def compact(self):
        """Needed after forget: old page images live in the write-ahead log until it is truncated."""
        self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def quarantine(self, where, args=()):
        """Hide a bad source, what was written after meeting it, and every card that rests only on those.
        Reversible with release(): the events stay."""
        self.db.execute("BEGIN IMMEDIATE")
        ids = [r[0] for r in self.db.execute(f"SELECT id FROM event WHERE quarantined=0 AND {where}", args)]
        todo = list(ids)
        while todo:
            for (child,) in self.db.execute("SELECT event FROM parent JOIN event e ON e.id=parent.event "
                                            "WHERE parent=? AND e.quarantined=0", (todo.pop(),)).fetchall():
                if child not in ids:
                    ids.append(child); todo.append(child)
        if ids:
            self._detach(ids)
            self.db.executemany("UPDATE event SET quarantined=1 WHERE id=?", [(i,) for i in ids])
        self.db.execute("COMMIT")
        self._log("quarantine", ids=ids)
        return ids

    def release(self, ids):
        self.db.executemany("UPDATE event SET quarantined=0 WHERE id=?", [(i,) for i in ids])
        self.rebuild()

    def history(self, project, subject):
        """Every value ever recorded for a subject, in write order, with who said it and where it stopped being current."""
        return self.db.execute("SELECT c.id,c.attr,c.value,c.level,c.valid_from,c.valid_to,e.seq,e.id,e.session FROM card c JOIN support s ON s.card=c.id "
                               "JOIN event e ON e.id=s.event WHERE c.project=? AND c.subject=? ORDER BY e.seq", (project, subject)).fetchall()

    def rebuild(self):
        """Throw away everything derived and make it again from the events."""
        self.db.execute("BEGIN IMMEDIATE")
        self.db.execute("UPDATE event SET digested=0")
        for table in ("support", "card", "fts"):
            self.db.execute(f"DELETE FROM {table}")
        for seq, *row in self.db.execute("SELECT seq,id,day,session,project,channel,text FROM event "
                                         "WHERE erased=0 AND quarantined=0 ORDER BY seq").fetchall():
            e = dict(zip(("id", "day", "session", "project", "channel", "text"), row))
            self.db.execute("INSERT INTO fts(rowid, body) VALUES(?,?)", (seq, segment(e["text"])))
            claim = self.extract(e)
            if claim:
                self._card(e["project"], *claim, [e["id"]], "extractor")
        self.db.execute("COMMIT")
