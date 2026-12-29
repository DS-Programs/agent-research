"""Template parser shared by the tests."""
import hashlib, re

# Template parser: stands in for a PERFECT extractor. It is an upper bound, not a claim about any model.
RULES = [("endpoint", r"The (\S+) service answers at endpoint (\S+)\.$"), ("endpoint", r"(\S+) 服務的端點是 (\S+)。$"),
         ("owner!", r"(\S+) is the owner of (\S+)\.$"), ("owner", r"(\S+) 的負責人是 (\S+)。$"),
         ("deploy", r"Deploy (\S+) with the command (\S+)\.$"), ("deploy", r"部署 (\S+) 要用 (\S+) 這個指令。$"),
         ("style", r"For (\S+), the user wants reports written in the (\S+) format\.$"), ("style", r"(\S+) 的報告，使用者要用 (\S+) 格式。$")]


def extractor(coverage):
    def run(e):
        if int(hashlib.sha256(("cov" + e["id"]).encode()).hexdigest(), 16) % 100 >= coverage:
            return None
        for attr, rule in RULES:
            m = re.search(rule, e["text"])
            if m:
                return (m[2], "owner", m[1]) if attr == "owner!" else (m[1], attr, m[2])
    return run
