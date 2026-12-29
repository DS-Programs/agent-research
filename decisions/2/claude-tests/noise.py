"""Add natural-language lines as distractors in the same project. Usage: noise.py DB COUNT ROOT..."""
import glob, re, sys
from ledger import Ledger
s, n, seen = Ledger(sys.argv[1]), 0, set()
for root in sys.argv[3:]:
    for p in sorted(glob.glob(root + "/**/*.md", recursive=True)):
        for part in re.split(r"(?<=[.!?。])\s+|\n", open(p, errors="ignore").read()):
            t = part.strip(" -*#>|")
            if 30 <= len(t) <= 300 and t not in seen and n < int(sys.argv[2]):
                seen.add(t); n += 1
                s.append({"id": f"noise-{n}", "day": 1, "session": 0, "project": "atlas", "channel": "agent", "text": t})
print("added", n)
