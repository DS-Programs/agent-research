"""Synthetic revisioned advisory and narrative inventory; no I/O beyond stdout."""
import argparse
import hashlib
import json


def fixture():
    events = []
    for i in range(1, 81):
        article = f"article-{i:03}"
        ids = [f"SYN-{i:03}-{j}" for j in range(1, (4 if i <= 4 else 3) if i <= 76 else 1)]
        sources = [{"url": f"https://news.example/{article}/{j}", "ids": [a]}
                   for j, a in enumerate(ids, 1)]
        if not sources:
            sources = [{"url": f"https://news.example/{article}/1", "ids": []}]
        events.append(dict(article=article, revision=1, parent=None, seq=i,
                           status="narrative" if i <= 78 else "unresolved",
                           title=f"Synthetic bulletin {i}", sources=sources))
    # A revised bulletin retracts one binding, plus independent corroboration.
    original = events[0]
    events.append(dict(original, revision=2, parent=1, seq=81,
                       sources=original["sources"][:2] +
                       [{"url":"https://corroboration.example/1","ids":["SYN-001-1"]}]))
    # A later bulletin resolves uncertainty without changing the article ID.
    original = events[-3]
    assert original["article"] == "article-079"
    events.append(dict(original, revision=2, parent=1, seq=82, status="narrative",
                       sources=[{"url":"https://advisories.example/later","ids":["SYN-LATER-1"]}]))
    return events


def digest(events):
    return hashlib.sha256(json.dumps(sorted(events, key=lambda e:e["seq"]),
                                    sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def at(events, cutoff, revision):
    if digest(events) != revision:
        raise ValueError("input revision mismatch")
    ordered = sorted(events, key=lambda e:e["seq"])
    if [e["seq"] for e in ordered] != list(range(1, len(ordered) + 1)):
        raise ValueError("sequence gap or collision")
    if not 0 <= cutoff <= len(ordered):
        raise ValueError("unknown checkpoint")
    heads = {}
    history = []
    for e in ordered:
        article = e["article"]
        prior = heads.get(article, {}).get("revision")
        if e["parent"] != prior or e["revision"] != (prior or 0) + 1:
            raise ValueError("revision gap or fork")
        heads[article] = e
        if e["seq"] == cutoff:
            history = list(heads.values())
    rows, first, no_id = {}, set(), []
    for e in history:
        article = e["article"]
        if e["sources"]:
            first.update(e["sources"][0]["ids"])
        located = set()
        for source in e["sources"]:
            for ident in source["ids"]:
                entry = (article, e["revision"], source["url"])
                rows.setdefault(ident, set()).add(entry)
                located.add(ident)
        if not located:
            no_id.append(dict(article=article, revision=e["revision"], title=e["title"],
                              state=e["status"], sources=sorted(s["url"] for s in e["sources"])))
    return dict(checkpoint=cutoff, input_revision=revision, articles=len(history),
                first_source_ids=sorted(first), advisory_ids=sorted(rows),
                provenance={k:sorted(rows[k]) for k in sorted(rows)},
                without_id=sorted(no_id, key=lambda e:e["article"]))


PIN = "81bed1643a219d7916b8354f2e4f4807f265e5047f410402dfbc3ab814004dc2"

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--as-of", type=int, default=82)
    p.add_argument("--summary", action="store_true")
    args = p.parse_args()
    data = at(fixture(), args.as_of, PIN)
    if args.summary:
        data = {k: len(v) if isinstance(v, (list, dict)) else v for k,v in data.items()}
    print(json.dumps(data, indent=2))
