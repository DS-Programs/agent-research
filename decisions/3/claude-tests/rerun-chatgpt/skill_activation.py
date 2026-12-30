import sys, tempfile, pathlib; sys.path.insert(0, sys.argv[1])
from extension_test import Updates; from persistent_gate import Gate, body
t = pathlib.Path(tempfile.mkdtemp()); g = Gate(t/"h", t/"d"); u = Updates(g)
for kind, p in (("skill", {"text": "x"}), ("tool", {"description": "a", "schema": "b", "artifact": "c"}), ("policy", {"scope": ["note"]})):
    print(kind, "| tests passed, nobody authorised ->", u.activate(kind, u.stage(kind, p, True)))
