# Dated advisory inventory replay (synthetic, 2026-12-22)

Use `python3 inventory.py --as-of 80 --summary` and repeat at 82; omit
`--summary` for exact ID and provenance enumeration. Run
`python3 -B -m unittest -v`. No real IDs, vendor URLs or private records
are present. The fixture shape intentionally matches the supplied aggregate
comparison; this is a controlled test, not an independent real-world audit.

At checkpoint 80, all-source enumeration finds 156 distinct IDs vs 76
first-source IDs (80 omitted by baseline). Four articles do not carry IDs:
two narrative-only and two unresolved. At 82, one article's newer revision
removes one binding and adds corroboration to another; a different
article resolves uncertainty with a newly linked ID. Counts remain
156 (and first-source rises to 77), but identity membership changes.
Three no-ID records remain. Removing a citation binding is **not** a
vendor withdrawal or a statement an advisory never existed. The earlier
checkpoint still enumerates the removed binding exactly as recorded.

Stable article identities and exact IDs are separate from source revisions;
an append-only event sequence determines each as-of view. A sorted,
SHA-256-pinned fixture detects revision drift but does not authenticate
authors. This prototype assumes complete, single linear history, and
structured source assertions already exist; it does not scrape,
resolve aliases, reason about conflicting issuers, support production
checkers or test applicability. No-ID is never equivalent to unaffected.
For a production knowledge store, keep the article/current-state index and
ID reverse index as rebuildable views, with the immutable source revision
and binding as evidence; report churn as added/removed identities, not just
count delta. Store unresolved assertions separately from narrative-only
records rather than forcing placeholder vulnerability IDs.

Primary context: [OSV schema](https://ossf.github.io/osv-schema/) separates
record identity, modification, aliases and withdrawal; this synthetic
binding-retraction mechanism is intentionally not OSV withdrawal.
[W3C PROV-O](https://www.w3.org/TR/prov-o/) supplies a vocabulary for
revision provenance (our local prototype does not implement RDF).
