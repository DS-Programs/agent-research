"""Synthetic receipt writer, separate process; no network or real tool."""
import sqlite3,sys
with sqlite3.connect(sys.argv[1]) as db:
    db.execute("CREATE TABLE IF NOT EXISTS receipt(id TEXT PRIMARY KEY, action TEXT)")
    db.execute("INSERT INTO receipt VALUES(?,?)",(sys.argv[2],sys.argv[3]))
