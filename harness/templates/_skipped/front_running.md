# front_running — Skipped

## Why we don't have a template

Front-running is **fundamentally about transaction ordering between independent parties** in the mempool:

1. Alice broadcasts a transaction to win an auction
2. Bob sees Alice's pending tx, submits his own with higher gas
3. Bob's tx mines first → Bob wins instead of Alice

Echidna runs in a **single-actor, single-VM sandbox** — there is no mempool, no gas-priced ordering, no independent broadcasters. So Echidna's standard fuzzing model cannot reproduce the front-running scenario.

## What you'd need to actually test for it

- **Multi-actor simulation** — multiple Echidna senders with realistic call ordering (Echidna supports this partially via `--sender` flags, but it's limited)
- **Foundry invariant testing** — Foundry's actor model is better suited
- **MEV-specific tools** — like `mev-inspect` or simulation against a real RPC fork
- **Manual auditing** — for now, this is the practical answer

## Recommendation

When MANDO flags `front_running`, the harness runner should:
1. Mark this vulnerability as `SKIPPED` in the combined report
2. Include the MANDO confidence score so the user can decide if it warrants manual review
3. **Don't claim safety** — front-running risks are real even if Echidna can't catch them

## Future work

If you want to add front-running coverage in Phase 3+:
1. Use Foundry's `invariant_*` tests with multi-actor setup
2. Wrap that as another runner alongside Echidna
3. The harness orchestrator just calls a different fuzzer for this vuln class
