# Snapshot reconciliation after a non-replayable notification

Date: 2026-12-20 (Taipei). Standard-library Python, offline, one synthetic feed. No private news, production credentials, external calls, or provider APIs.

## Decision

Treat notification as a wake-up hint unless the feed advertises a durable application cursor and validated retention. If that cursor is invalid or null, **do not claim gaps are recovered by reconnecting**. For a source with a retained, immutable publication ledger, use the ledger to recover the exact missing completed batches; otherwise resnapshot current state and report a gap in historical events. For the scheduled checker, key intake by publication-window progress, not article date and not the newest batch alone.

| Method | Reconstructs | Failure mode |
|---|---|---|
| Native application replay | Historical events within retention and scope | Cursor expired, filtered scope changed, unknown durability |
| Pinned publication ledger | All declared completed slots between the last acknowledged checkpoint and new high-water; includes explicitly empty slots | Missing pages, mixed revisions, rewritten slots, incomplete schedule contract |
| Authoritative current list | Present state at a new revision | Intermediate create/delete changes can be gone; never backdate completeness |

See [methods.json](methods.json) for stable IDs, evidence and tradeoffs, without having to do ranked search.

## Run

`python3 -B -m unittest -v` in this directory. Expected: **15 tests pass**.

The synthetic fixture has a prior-date story published in slot 1, an explicitly empty slot 2, and a current-date story published in slot 3. A last-batch-only reader and an article-date-only reader each see one of two entries. The reconciliation reads both while preserving article date, exact source URL, publication slot, and revision locator. If slot 2 is absent it reports a gap, keeps the last checkpoint unchanged, and persists the gap across a new DB connection. Once slot 2 is observed as an explicit complete empty batch, it can resume. The SQLite transaction stores recovered evidence and the contiguous ledger checkpoint together; it isn't a downstream-processing acknowledgment.

`target` is the highest scheduled slot due as determined by a trusted adapter; never infer it from the latest file found. A production adapter must map contiguous sequence numbers to canonical slot IDs with the actual schedule, time zone and cutover; pin the ref once and load scoped manifests and all required data from that ref. `Grab.pin` and the expected digest must come from this authorized adapter and pinned manifest or equivalent trusted metadata. This fixture invents revisions and per-batch digests; it does not imply that an existing publisher provides such a manifest. For GitHub, resolve the branch to a commit, acquire candidate metadata and read files with `ref=<commit>`; keep the prior pinned artifact or validate ancestry and append-only ledger behavior. Digest equality is a byte check, not authentication or coverage proof. A changed historical slot is rejected when that slot is supplied. For production, require full overlap or an independently trusted append-only contract; this demo cannot detect a rewrite of an old slot it was never shown.

This is deterministic enumeration at a frozen local high-water, not a ranked query or a guarantee that upstream reporting was exhaustive. Two mock serializations of the handoff view are tested, not model providers. The test grant stands in for a broker decision kept outside requests, evidence, and checkpoints. Claim text is inert, and the view grants no scope. Before using this outside one trusted process, add authenticated authorization, payload limits, pagination, explicit staleness/retention behavior and crash/load integration tests. No tool is invoked based on retrieved text. Do not blindly retry external writes.

## Sources

- [MCP Streamable HTTP version 2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports): optional SSE resume using Last-Event-ID. [2026-07-28 transport](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http) does not support that transport-level resumption. The [official Go SDK protocol guide](https://go.sdk.modelcontextprotocol.io/protocol/) describes the version split explicitly.
- [OpenAI MCP Events guide, subscription lifecycle and replay](https://developers.openai.com/plugins/build/mcp-events): application event cursors are distinct from HTTP transport; null cursor means missed events cannot be replayed through the protocol, including on a subscribed integration.
- [Kubernetes API concepts, efficient detection of changes](https://kubernetes.io/docs/reference/using-api/api-concepts/#efficient-detection-of-changes): lost historical resourceVersion may return 410 Gone; relist then resume watch from the new snapshot's resourceVersion. This recovers current state, not every intermediate transition.
- [GitHub REST repository contents](https://docs.github.com/en/rest/repos/contents#get-repository-content): contents can be read at a commit via ref. [Git revision docs](https://git-scm.com/docs/gitrevisions): resolves immutable revision identities and defines reachability; successful Git reads alone do not establish that a ledger exists or that the chosen slot range is complete.

Next: use a disposable upstream with 3–4 explicit publications, dropped delivery and deliberate retention expiry; verify real adapter receipt, response loss, version negotiation and fresh broker grants, then run two real providers on the same frozen evidence without giving either write access.
