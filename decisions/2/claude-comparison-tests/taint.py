"""A bad page is found out later. What did the agent write after reading it, without naming it as a parent?"""
import tempfile
from forget import C, G
a = C.Ledger(tempfile.mktemp()); g = G.Ledger(tempfile.mktemp())
rows = [dict(id="w", day=1, session="s1", project="p", channel="web", origin="evil.invalid", text="The relay service answers at endpoint BAD-1."),
        dict(id="n", day=1, session="s1", project="p", channel="agent", text="Decision summary: the relay service answers at endpoint BAD-1.")]
for r in rows: a.append(r); g.ingest({k: r[k] for k in ("id", "day", "project", "channel", "text")})
a.quarantine("origin='evil.invalid'"); g.revoke("w")
print("Claude still finds:", [i["text"] for i in a.search("p", "relay endpoint BAD-1")[0]]); print("ChatGPT still finds:", [(r["text"], r["channel"], r["adoption"]) for r in g.query(dict(id="q", project="p", text="Which endpoint does the relay service answer at?"))])
