# Prototype evidence integration (2026-12-26)

Question: how can agents discover the methods already explored by the ten offline prototypes and distinguish what those experiments establish from implementation recommendations? Use the existing corpus schema; this does not decide the v2 schema.

The source revision for all prototype records is [`6ac52765539963e6bcf023a6154b75e5ca1c2dff`](https://github.com/DS-Programs/agent-research/tree/6ac52765539963e6bcf023a6154b75e5ca1c2dff/experiments). Each source URL is commit-pinned; locators identify the executable tests and relevant sections. The experiment code and fixtures are unchanged. New claims describe bounded offline observations; supporting evidence names the actual assertions, not a second copy of the claim. Qualifying evidence identifies the conditions under which each claim must be interpreted. A mock grant/receipt does not demonstrate real authorization, model resistance or cross-provider integration.

## Discovery map

Existing methods are extended where the experiment directly tests their existing design; distinct mechanisms get new method IDs. The 10 experiments map to 12 new claims on 12 methods (six existing and six new). Claims retain the pre-existing evidence and source records.

| Experiment | Method IDs | New claim suffix (prefix `claim-prototype-`) |
| --- | --- | --- |
| 12-15 knowledge inventory | method-cjk-alias, method-snapshot-list, method-mcp-broker | inventory-alias, inventory-pagination, inventory-broker |
| 12-16 evidence replay | method-frozen-evidence-handoff | evidence-replay |
| 12-17 conflicting evidence | method-claim-key-conflict-set | conflicting-evidence |
| 12-18 durable call journal | method-call-journal | call-journal |
| 12-18 evidence coverage | method-beyond-recall | evidence-coverage |
| 12-19 event inbox | method-scoped-event-inbox | event-inbox |
| 12-20 ledger reconciliation | method-pinned-ledger-reconciliation | ledger-reconciliation |
| 12-21 advisory inventory | method-advisory-join | advisory-inventory |
| 12-22 advisory replay | method-dated-advisory-binding-replay | advisory-replay |
| 12-22 terminal admission | method-terminal-result-admission | terminal-admission |

Query existing CLI/MCP via methods, then claims and their pinned supporting and qualifying evidence. For example, search `receipt reconciliation`, `矛盾證據`, or `event inbox`, then request `project_evidence` with the returned revision and selected method IDs. The prototype-specific implementation and tradeoff strings carry explicit `[Observed ... claim-...]` references or an `[Inference]` prefix. These prefixes are a temporary convention, not a new schema field. Pre-existing non-prototype statements are unchanged; not every historical implementation/tradeoff is individually supported.

## Gaps for discussion of data model v2 (not decisions)

1. **Field-to-evidence graph.** Implementation and tradeoffs are free strings; the schema cannot enforce that a referenced claim exists, identifies the individual step, or covers a recommendation. Add a structured way to identify steps/advantages/limitations and link them to their respective claims; legacy prefixes are only human-readable.
2. **Evidence kind and epistemic provenance.** A source revision and polarity do not distinguish an author report, code inspection, mock test replay, real integration, or extrapolation. The current `supported` status applies to the bounded claim, not to the whole method. Need separate observed/inferred status, verification procedure, test environment, sample scope, and counterevidence or limitations. A README limitation is not a contradictory result.
3. **Replayable artifacts and run identity.** URL/revision/locator identify existing source code but do not identify the rerun, fixture hash, command, environment, exact assertion, or output artifact. Consider structured links to immutable fixture revisions, run metadata and reproduction instructions without requiring test logs to be committed.
4. **Typed relationships and history.** `related_claim_ids` does not express corroboration vs alternative, scope-specific conflict, derivation, replacement, or invalidation. An evidence source's change is not necessarily a claim's retraction. Needs explicit relationship type and revision semantics.
5. **Queryable evidence and labels.** Search only examines method records. Aliases improve discoverability of these prototypes but do not enable claim/evidence full-text retrieval or reliable coverage by research topic such as security, memory, and ranking. Need to distinguish search scope from exhaustive inventory.
6. **No unsupported generalization.** The corpus has no first-class denominator/metric/unit or assumption fields and cannot enforce that the query agent distinguishes local fixture coverage from production coverage. Keep claims tightly scoped, with explicit qualifying evidence, until v2 addresses the distinction.

This is an inventory extension, not a replacement of the old M1 acceptance oracle. The 2026-12-25 real-agent task remains bound to its original corpus revision. Replaying that task requires the pinned corpus; evaluating the expanded corpus would require its own oracle. No index performance, schema, security policy or live model changes are part of this PR.
