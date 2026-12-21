"""Offline synthetic advisory enumeration."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load():
    raw = (ROOT / "fixture.json").read_bytes()
    revision = hashlib.sha256(raw).hexdigest()
    if revision != (ROOT / "fixture.sha256").read_text().strip():
        raise ValueError("fixture revision mismatch")
    document = json.loads(raw)
    if document["schema"] != 1:
        raise ValueError("unsupported fixture schema")
    return revision, document["articles"]


def enumerate_advisories(articles, *, first=False, ecosystem=None, package=None, active_only=False):
    result = {}
    for article in articles:
        refs = article["advisories"][:1] if first else article["advisories"]
        for ref in refs:
            ident = ref["id"]
            metadata = {k: ref[k] for k in ("ecosystem", "package", "withdrawn")}
            row = result.setdefault(ident, {"id": ident, **metadata, "provenance": []})
            if any(row[k] != v for k, v in metadata.items()):
                raise ValueError(f"conflicting synthetic identity: {ident}")
            location = {"article_id": article["id"], "source": ref["source"]}
            if location not in row["provenance"]:
                row["provenance"].append(location)
    for row in result.values():
        row["provenance"].sort(key=lambda p: (p["article_id"], p["source"]))
    return [row for _, row in sorted(result.items())
            if (ecosystem is None or row["ecosystem"] == ecosystem)
            and (package is None or row["package"] == package)
            and (not active_only or not row["withdrawn"])]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--ecosystem")
    p.add_argument("--package")
    p.add_argument("--active-only", action="store_true")
    args = p.parse_args()
    revision, articles = load()
    filters = vars(args)
    indexed = enumerate_advisories(articles, **filters)
    baseline = enumerate_advisories(articles, first=True, **filters)
    missing = sorted({x["id"] for x in indexed} - {x["id"] for x in baseline})
    print(json.dumps({"revision": revision, "articles_scanned": len(articles),
                      "known_ids": len(indexed), "first_source_ids": len(baseline),
                      "missed_by_first_source": missing, "advisories": indexed}, indent=2))


if __name__ == "__main__":
    main()
