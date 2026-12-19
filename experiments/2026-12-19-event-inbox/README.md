# Event inbox and provider-neutral evidence handoff

Date: 2026-12-19 (Taipei). Offline experiment, not a production client.

Question: can a harness keep a scope-specific resume cursor and original evidence consistent across a crash, then let a successor enumerate the same frozen evidence without inheriting permissions?

Run: `python3 -m unittest -v` in this directory. Standard library only. `frozen.json` contains three hand-extracted public-news assertions and source locators, not a private feed or an entire edition. Fixture delivery IDs and resume cursors are artificial. No copy of untrusted code was installed or executed.

## Contract

- The trusted transport adapter maps an authorized upstream subscription to a stable internal scope. The inbox stores a unique `(scope, event_id)` and the opaque upstream resume cursor in the **same SQLite transaction**. In-order delivery and a semantically safe upstream resume cursor for new events are preconditions; the consumer compares its locally expected previous cursor, not an invented numeric ordering. Application code may acknowledge only after the transaction succeeds. Measure the consumer separately from the upstream delivery.
- A repeated scoped event ID with the same normalized evidence is a replay, even when its supplied cursor differs; it cannot advance or rewind the saved cursor. Identical text under different event IDs is two source observations, not one occurrence. If an ID reappears with different evidence, return a conflict and retain the previous evidence. Caller must surface the conflict; this fixture does not persist it. Upstream correction events should have distinct IDs with explicit provenance links, not overwrite the old event. Digest-based heuristics cannot substitute for event identity. An upstream gap is persisted without silently advancing; no gap-clearing operation is implemented.
- A reader's snapshot freezes a local row high-water mark. Later writes don't enter a snapshot mid-page; use a fresh, out-of-band scope grant on each read. Test two *mock serializations* of a handoff token, not two model providers. The token is plain caller data, not sealed or proof of authorization; expose only through a trusted harness for this prototype. This is deterministic evidence enumeration within a **local snapshot**, not semantic retrieval or global completeness.
- The public evidence is not a permission grant. Scope/query authorization is independent from article content and from checkpoint data.

## Results and limits

Ten tests include two actual subprocess terminations (`os._exit`): before commit leaves neither cursor nor evidence; after commit but before the hypothetical acknowledgment permits replay without adding another record or changing the saved cursor. The pagination test closes and reopens the DB connection in the same process, and represents the snapshot token in two mock wire shapes. Same-ID different-content is surfaced; two distinct IDs with identical content are retained.

A duplicate cannot move an opaque cursor, so reconnecting from the conservative saved location may replay old messages until the adapter accepts a new event. Never infer elapsed retention, ordering across subscriptions, or remote consistency from these tests. No real MCP connection, provider API, power-loss durability, live redelivery, sustained load, ACL service, or production integration was exercised. SQLite on one machine is not distributed replication. Unidentified or non-resumable events require a separate policy. Nothing is sent or published on the consuming side.

## Source-backed implications

- [MCP Events extension, SEP-3415, Ordering and Delivery Guarantees](https://modelcontextprotocol.io/seps/3415-events-extension#ordering-and-delivery-guarantees): event IDs are scoped to a subscription; resumable at-least-once requires durable upstream backing. Push, polling and webhook differ. A push-enabled [Cloudflare portal](https://developers.cloudflare.com/changelog/post/2026-12-18-mcp-portals-events/) supports compatible upstreams through stateless MCP 2026-07-28, but the portal update does not establish upstream retention, replay durability, or data access rights. [EMA](https://developers.cloudflare.com/changelog/post/2026-12-18-mcp-portals-ema/) separately requires compatible upstream authorization and trust in an identity provider.
- [Mistral Studio trigger signals](https://docs.mistral.ai/resources/release-notes/2026-12-16-triggers-signaling-and-activation) route subsequent connector events to existing handlers; inactive events are marked skipped. It's a managed routing comparator, not evidence of replay after a portable provider handoff.
- [Hermes Agent canary 62d8d85](https://github.com/NousResearch/hermes-agent/releases/tag/canary.20261219T064340Z-v1.0.7) exposes single-snapshot session watcher reads, a useful local persistence pattern, not remote delivery.
- [Ryan, LCM-X audit, v1](https://arxiv.org/html/2612.25039v1), §3 and Table 9, separates occurrences from replays and explicitly scopes retention vs retrieval. Author-maintained audit of Hermes plugin v0.30.4; its leaderboard rows did not exercise host ingestion or compaction. [DocsQA v1](https://arxiv.org/html/2612.23599v1), §§3–4, provides a separate precedent for measuring recovered pages, required answer coverage and token cost. Neither replaces instance-specific occurrence and readback tests.

Next: add a reconciliation window against a known documented upstream with explicit snapshot/replay boundaries, separately measure old-ID replays, irreversible gaps, evidence actually offered to the model, and answer sufficiency. Only then run the existing provider-neutral handoff fixture against two authorized model adapters without publication credentials.
