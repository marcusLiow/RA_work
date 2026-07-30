# Problem statement: auto-generating Echidna harnesses for real-world Solidity contracts

You are a smart-contract security + program-analysis expert. I want you to think from first
principles about the following problem before proposing an approach. Do not jump to code; first
interrogate the problem, challenge my framing, and tell me what the *real* bottleneck is.

## The system

We have a pipeline: a static detector (MANDO, a GNN) flags a Solidity contract as possibly
vulnerable → an LLM (gpt-4o) writes an **Echidna assertion-mode harness** for it → Echidna fuzzes
the harness to *dynamically confirm* the bug (a broken `assert` = confirmed exploit). The harness is
a Solidity contract that deploys the target, drives it, and asserts an invariant that holds when the
contract is safe and fails when the bug fires.

There are two modes:
- **Inline** (single self-contained `.sol`): target + harness compiled together with bare `solc`.
- **Project** (multi-file Foundry project): the harness `import`s the target; `forge` builds the whole
  project; Echidna fuzzes the project.

## What works

On **small, self-contained contracts** (SmartBugs/SolidiFI-style singles) it works well:
median ~52% target coverage, and it soundly confirms known reentrancy / integer-overflow /
timestamp / access-control bugs. We have a validated harness of prompt strategies per bug class, a
coverage-guided repair loop (feed uncovered functions back, regenerate), a "best-of" rollback, a
hollow-harness detector (rejects empty/trivial harnesses), and a soundness gate (re-run the harness
against an LLM-fixed "safe twin"; if the assert still fires, it's a false positive → downgrade).

## The wall (this is the problem)

On **real-world contracts** — audit findings scraped from Solodit, i.e. actual Code4rena/audit repos
(order-books, perps, AMMs, PSMs: `Market.sol`, `PSM.sol`, `Book.sol`, `RiskEngine.sol`,
`FastSettlementV3.sol`) — it almost completely fails. Over a fixed sample of 6 (and a larger run of
15) the funnel is roughly:

```
clone repo → forge build (repo itself) → LLM writes harness → forge build (with harness) → deploy → fuzz
   ~80-100%          ~80%                       always            ~15-30%                  ~50%     …
```

Net: **~1 in 6 harnesses even compiles, ~0 deploy-and-run cleanly, 0% target coverage, 0 confirmed.**
The observed failure modes, in order of frequency:
1. **Harness won't compile** — the LLM can't write a contract that compiles against a huge custom
   target: wrong/missing constructor args, references to types/members that don't exist or are
   internal, version/pragma mismatches, complex generics/structs/libraries.
2. **Compiles but reverts on deploy** — the target's constructor or required setup isn't satisfied
   (needs other contracts deployed first, an init call, specific config, a nonzero msg.value, an
   admin/owner wiring). The harness deploys into a reverting state, so nothing fuzzes.
3. **The bug is custom protocol logic**, not one of the ~5 generic strategies (reentrancy, overflow,
   etc.), so even a deploying harness has the wrong oracle.

## What we already tried and it did NOT move the real-world numbers

- **Better prompting / interface-in-prompt**: we now extract and give the model the target's real
  function + constructor signatures and public state, and forbid inventing members. Helped small
  contracts; did nothing for real-world (still ~1/6 compile).
- **Coverage-guided repair**: feed the coverage report back and retry to reach uncovered code. This
  only helps *after* a harness compiles and deploys — useless when the harness never compiles.

The honest conclusion so far: for real-world contracts the bottleneck is **construction/deployment**
(getting a harness that compiles and deploys the target into a live, meaningful state), not fuzzing
guidance and not the oracle. Everything downstream is blocked on that.

## Key technical facts / constraints

- Tools available: `forge`/`cast` (Foundry), `echidna` (assertion mode, deterministic seed), `solc`,
  `solc-select`, `slither`, `crytic-compile`. Model: gpt-4o via API (open to local models too).
- The audit repos are real and **usually contain their own Foundry tests** with `setUp()` functions
  that already deploy the entire system correctly (deps, config, roles) — we are NOT currently using
  them.
- Echidna's EVM implements **EIP-6780** (a cross-transaction `selfdestruct` does not delete code) —
  relevant for some oracle designs.
- Measurement is fixed: a frozen benchmark + a scorecard (compile-rate, deploy/run-rate, target
  coverage %, confirm-rate on a known-buggy set, hollow-rate). Coverage can be gamed, so it is always
  cross-checked against confirm-rate on labeled bugs.
- Honest prior: professional Echidna/invariant work uses *human-written* harnesses and deployment
  scaffolds. Full automation for arbitrary protocol contracts may be partly out of reach; the goal is
  to move the frontier, not to make every contract auto-fuzzable.

## What I want from you

1. **Reframe the problem.** Is "make the LLM write a deploying harness for an arbitrary protocol
   contract from source" even the right target, or is it the wrong altitude? What is the true
   minimal thing that has to be solved first?
2. **Attack the deployment bottleneck.** How would you get a real-world target *deployed into a live,
   meaningful state* automatically and reliably? Consider (and critique) options like: extracting a
   deployment scaffold from the repo's existing test `setUp()`; auto-deploying the dependency graph
   via slither; generating constructor args by type; forking mainnet state; using Foundry invariant
   tests instead of/alongside Echidna; narrowing scope to contracts whose deployment is tractable.
3. **Be honest about the ceiling.** Which classes of real-world contracts are realistically
   auto-harnessable and which need a human, and how should the system *detect and route* the
   difference instead of silently producing 0% coverage.
4. **Give a concrete, measurable first experiment** that would tell us whether the deployment-first
   idea works, with a success metric on the benchmark above.

Push back on anything that seems like a dead end. I would rather hear "coverage-guided LLM harnessing
of arbitrary protocol contracts is the wrong bet, here's a better one" than a plan that politely
extends what we've already done.
