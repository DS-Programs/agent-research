# Offline durable call journal experiment

This standard-library Python 3.10+ experiment asks one narrow question: after restarting a model-independent workflow, can a simulated publisher distinguish a definitely unsent action from an ambiguous one without turning a saved checkpoint into permission to write?

Run from this directory:

```sh
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s . -v
```

The tests use temporary directories. No Git, GitHub, news infrastructure, real providers, external packages, or network calls are involved.

## What is tested

- `journal.py`: a SQLite journal and a separate SQLite simulated destination. The fake destination counts effects and does **not** silently deduplicate them.
- `test_journal.py`: eight cases. A completed receipt is reused after reopening both stores; an acknowledgment lost after publication is recovered by exact read-only lookup with no second simulated publication; missing or mismatched receipts stay unknown; a known-unsent entry dispatches once only with a fresh scoped grant; absent or out-of-scope grants cannot dispatch; ID reuse with altered payload or target is rejected; multiple matches stay ambiguous; a real subprocess exit just after the fake effect is recoverable by lookup with one total simulated write. See [RESULT.txt](RESULT.txt).

The journal binds ID, exact target and exact string payload using a deterministic JSON encoding and SHA-256. It stores the encoding before considering dispatch and commits an atomic `prepared` → `inflight` claim **before** invoking the fake destination. A crash after that claim is deliberately ambiguous, even if the destination reports no match: an absence can mean not yet applied or a stale lookup. Neither a journal entry nor the grant authorizing result lookup permits publication. The fake adapter's lookup does not write to the destination; a matching receipt can update only the local journal. A `done` result returns only the locally recorded status, without reading or publishing at the destination.

## Limits before production

- This is a local experiment, not an exactly-once guarantee across systems, a validation of any provider's idempotency/receipt semantics, an outage test, or an integration test. Most restart cases recreate the adapters against the same two database files. One case exits the worker process; none simulate reboot, storage loss, or transport/service failures.
- The `Grant` value models the outcome of an independent trusted policy check. Python callers can construct it; it is **not** an authentication or authorization mechanism. A real broker must authenticate the caller, resolve the target through its own registry, enforce grant scope/revocation and keep publication credentials away from the model and from the checkpoint. Local receipt status is not a fresh verification that the remote effect still exists.
- A real adapter needs an authenticated receipt or reliable lookup linked to the exact request, full destination identity and payload fingerprint, plus timeout/transport handling that preserves uncertainty. Crash-durability, concurrent service retries, recovery procedures and retention have not been validated. Journal files contain exact payloads in this local design; do not store secrets in them. The fake destination's administrative writes in tests only seed inert fixtures.

## Design references and next check

[OpenHarness source](https://github.com/openharness-research/OpenHarness/blob/ed9eac14950f2aeb2c2d7aaa8797b6b0b9d9c8ba/packages/core/src/executionRecovery.ts#L16-L68) records a start before dispatch, saves results separately, and leaves missing write outcomes ambiguous. This experiment adds destination read-back against an exact operation identity. [Temporal Activity guidance](https://docs.temporal.io/activity-definition) distinguishes retries from preventing unintended external effects; an orchestration engine alone does not make a side effect safe to retry.

The next fixture should separate submitting a stable operation ID from proving what it applied: add the expected base revision, simulated concurrent updater, and published revision/artifact digest. Failed conditional write and ambiguous delivery are distinct outcomes. [HTTP If-Match](https://www.rfc-editor.org/rfc/rfc9110.html#name-if-match) is an example of a lost-update guard, not a substitute for an operation receipt. A real publisher would need to check the actual artifact, not only whether the home page returns HTTP 200.
