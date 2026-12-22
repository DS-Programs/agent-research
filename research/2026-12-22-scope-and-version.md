# Scope-complete recall and revision-aware memory (2026-12-22)

## RepeatMem (paper v1, 2026-12-21)

- Evidence: [paper, sections 3 and 5](https://arxiv.org/html/2612.34253v1), [source snapshot a6ad88ec](https://github.com/asmath472/RepeatMem/tree/a6ad88ec50b136aae7d6ed665120b2012a7bd349) (2026-12-22 UTC), inspected as text, not executed.
- Mechanism: index named phrases as postings to their originating sessions during ingestion. Compile query scope into a limited Boolean grammar, use postings for candidate expansion, then fuse scope-aware ranking with native memory retrieval. Authors show Mem0 on LongMemEval complete recall at 10 improves from 17.8% to 80.0%; across settings, improvements are uneven (Mem0/MemBench stays 0%). This is not a guarantee of completeness. The reported timing comparison is 1.2 s/query versus semantic full scan's 13.1 s; different corpus construction and failed-run exclusions limit comparison.
- Static review: [openie.py](https://github.com/asmath472/RepeatMem/blob/a6ad88ec50b136aae7d6ed665120b2012a7bd349/src/methods/memconstruct/openie.py) has bounded NER and an empty-result cache on failure; [selection_expression.py](https://github.com/asmath472/RepeatMem/blob/a6ad88ec50b136aae7d6ed665120b2012a7bd349/src/methods/meminference/selection_expression.py) parses and restricts expressions, not arbitrary code; [repeatmem.py](https://github.com/asmath472/RepeatMem/blob/a6ad88ec50b136aae7d6ed665120b2012a7bd349/src/methods/meminference/repeatmem.py) cuts fusion output to the smaller of top-k and baseline count.

**Inference for our design:** borrow the postings and safe query grammar as an optional discovery layer. Exact typed IDs/aliases and coverage manifests should be deterministic. Distinguish unprocessed/failed extraction from an empty posting; a capped ranking cannot certify all known methods. For an inventory query, paginate full scope against a pinned snapshot instead of capping the answer at 10. Never evaluate model-generated Python or grant capabilities based on the query.

## T-MEM (paper v1, 2026-12-21)

- Evidence: [paper sections Method and Experiments](https://arxiv.org/html/2612.34037v1), author results not independently reproduced.
- Mechanism: normalized subject/predicate/type/scope form a slot; a fact family tracks confirmations, concurrent states and replacements rather than relying on semantic similarity. Retrieval combines structured constraints with semantic evidence, packages facts with original events and signals uncertainty about available support. Authors report strongest overall results on LoCoMo and LongMemEval-S for two model backbones (largest relative gains 6.3% and 18.9%, respectively). Those measures concern conversational QA, not exhaustive method catalogs.
- **Inference for our design:** use explicit scope/version edges with immutable source revisions. Current-state and as-of views should be independent of ranking. Never infer that a newer statement replaces an older one merely because the labels resemble each other: it could cover a different product version, another issuer, or a conflicting claim. A confidence heuristic is not an authorization or proof of truth.

## Next discriminating test

Gold fixture with exact typed method IDs and aliases, overlapping scope, mixed positive/negative constraints, >10 matching records, missing extraction and conflicting revisions. Compare deterministic scope enumeration, BM25, hybrid top-k, and scope-aware ranking, measuring full-set recall, failure/unknown detection, temporal correctness and context budget separately. Query engine must validate a restricted declarative grammar; test unknown key, stale cursor, invalid expression, and incomplete indexing separately. No third-party package installation or live model run here.
