# Plan: a trace-driven deployment agent for NO_TEST_BASE targets

## Goal (one sentence)
For real-world targets that have **no reusable test `setUp()`** in their repo, build an agent that
**writes the deployment itself** — iterating against `forge` execution traces — and measure how many it
can get to **deploy + fuzz with meaningful coverage**, versus 0 today.

## The single metric
Per target: does it reach **DEPLOYED + FUZZED**, AND is **target coverage > ~15%** (proof the fuzzer
actually executed the target's code, not just deployed an empty shell). Coverage is the honesty gate —
"setUp didn't revert" alone can be faked with zero/garbage args.

## Scope (kept honest)
Only attempt targets that are **concrete, deployable contracts in Foundry repos** with NO test base:
- INCLUDE: `NO_TEST_BASE` verdict + the target is a `contract` (not struct/library/interface).
- EXCLUDE: `NO_SOLIDITY_TESTS` (Hardhat/Truffle — deployment lives in JS), structs/libs (not
  deployable), and dead/uncompilable repos. These are out of scope by construction, and saying so is
  part of the result.

## Why this can beat the old 3% (the design)
The old from-scratch loop failed because it was under-equipped. This agent fixes each cause:

| old loop | deployment agent |
|---|---|
| saw only target source | full cloned repo + **constructor/`initialize` signatures** + **dependency graph** |
| guessed deploy in one shot | **iterative** loop, up to N attempts |
| thin feedback ("it reverted") | **`forge test -vvvv` trace**: exact failing call + revert reason |
| no style to copy | **seeded from the repo's nearest existing `setUp()`** (its mocks/actors/conventions) |

## Two tiers (try the cheap one first)
1. **Reuse-and-extend (primary).** Even NO_TEST_BASE repos usually have *some* test with a `setUp()`
   (for other contracts). Inherit that base to get the repo's mocks/helpers/funded actors for free, then
   the agent writes only the *extra* lines to deploy the target on top. Far easier than from-scratch.
2. **From-scratch scaffold (fallback).** If no `setUp()` exists anywhere: deploy dependencies →
   deploy target (behind a proxy + `initialize()` if the pattern is detected) → grant roles / fund.

## The agent loop (per target)
```
context = { target ctor+initialize sigs, dependency contracts & their types,
            nearest repo setUp() as a seed, finding's vuln text }
for attempt in 1..N:
    code = LLM writes MandoDeploy { setUp() { <deployment> }  invariant_reachable() {...} }
    write it next to the seed base; forge test --match-contract MandoDeploy -vvvv
    parse:
      compile error      -> feed truncated errors, retry
      setUp/ctor revert  -> feed the -vvvv trace (which call, what reason), retry
      deploys + fuzzes   -> measure target coverage -> SUCCESS (record coverage)
```
Keep the **best attempt** (highest coverage that runs) — same best-of rollback idea as Track C.

## What I'll build
- `deploy_agent.py` (or a `generate_deployment()` fn in `fuzz_foundry.py`): the context-gather +
  trace-driven loop above. Reuses existing pieces: `clone_repo`, `ensure_deps`,
  `ensure_foundry_project`, `agent.call_openai`, `agent.extract_interface`, `run_forge_invariant`,
  `run_echidna.coverage_pct`.
- A small **dependency/constructor extractor** (parse the target's constructor args + `initialize`
  params + which repo contracts satisfy those types) — lightweight regex + `forge inspect abi`, not full
  slither (more robust, faster).
- A `--nearest-base` relaxation of `find_test_base` (return any repo `setUp()` to seed tier-1).

## How I'll measure (and not fool myself)
1. **Candidate set:** the concrete-contract `NO_TEST_BASE` targets from the 28-repo run + a **fresh
   sample** of NO_TEST_BASE findings from `tier_1_complete` (held-out, so it's not tuned to the first
   set). Record the seed.
2. **Baseline = 0** (these deploy 0% today, by definition of NO_TEST_BASE).
3. **Run the agent**, parallel via a Workflow, report:
   - deploy+fuzz rate, **coverage distribution** (the real signal), attempts-to-success,
   - a **failure taxonomy** (revert-in-ctor / missing-dep / needs-fork-state / needs-domain-knowledge).
4. **Adversarial check:** hand-read 3–5 "successful" deployments — did it deploy a *real* system, or a
   degenerate all-zero-args shell that technically runs at ~0% coverage? Coverage gate + eyeballing
   guards against a fake win.
5. Deploy ≠ confirm: I'll state plainly that this raises the *deploy* frontier; turning deploys into
   CONFIRMs is still the separate oracle-template lever.

## Cost & expected ceiling (honest)
- **Cost:** API-heavy — up to N (≈4–6) LLM calls × forge runs per target. I'll cap N and the candidate
  count, and run in parallel. Bounded and worth it for the data point.
- **Expected ceiling:** it will NOT hit 100%. Genuine limits remain — deployments that need a
  **mainnet fork** at a specific block, or **domain knowledge not in the repo** (exact init sequence,
  valid oracle values). The honest deliverable is a *number* ("agent deploys X% of NO_TEST_BASE Foundry
  targets") plus a clear map of what's left and why.

## First 3 steps (once you approve)
1. Build the context extractor + `--nearest-base` seed; unit-check on 1 known case (no API).
2. Build the trace-driven loop; test end-to-end on **one** NO_TEST_BASE target, read the trace behavior.
3. Fan out over ~12–15 NO_TEST_BASE candidates via a Workflow; report deploy rate + coverage + taxonomy.
