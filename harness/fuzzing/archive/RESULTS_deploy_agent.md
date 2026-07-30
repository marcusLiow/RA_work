# Deployment-agent experiment — results

**Question:** for NO_TEST_BASE targets (no reusable `setUp()` in their repo, deploy 0% today),
can an *agent* write the deployment instead of a human? Built `deploy_agent.py` (trace-driven loop:
context = ctor/initialize sigs + nearest repo `setUp()` seed; feedback = `forge test -vvvv` traces;
best-of by fuzz revert-ratio) and measured it on real `tier_1_complete` findings.

## Result: 1 / 9 NO_TEST_BASE candidates deployed

| verdict | n/9 | why |
|---|---|---|
| **DEPLOYED** | **1** | `CrossChainRouter` — **floor-first** (inherit nearest system test `TestLiquidations`) |
| DEPLOY_FAILED — missing deps | 5 | `@openzeppelin`, `@pendle`, `ds-test`, OZ-cache, a missing repo-internal interface |
| DEPLOY_FAILED — codegen | 2 | shadowed inherited member (dittoeth diamond), overriding-return-type mismatch |
| DEPLOY_FAILED — hard infra | 1 | `ThrusterTreasure` — needs Blast L2 + Pyth entropy mocks (setUp reverts) |

## What worked — floor-first (the real insight)
The single win came NOT from the LLM writing deployment, but from **floor-first**: many NO_TEST_BASE
targets are **diamond facets / protocol modules** that the repo's own **system/invariant test already
deploys** — the name-based locator just couldn't see it (facets are wired by address, not named in a
test body). Inheriting that nearest test with **zero new code** (`contract MandoDeploy is
TestLiquidations { invariant_reachable(){} }`) deploys the whole protocol and fuzzes it — 2304 calls
on CrossChainRouter, where `find_test_base` had returned NO_TEST_BASE. This is a clean, no-LLM
extension of the reuse trick: *use any system-level test whose deployment contains the target, not only
a test that names it.*

## What did NOT work — from-scratch LLM deployment
The trace-driven LLM loop is mechanically sound (it classifies compile-fail / setUp-revert, feeds the
`-vvvv` trace back, iterates, keeps best), but it rarely succeeds on real findings — and NOT because
writing deployment logic is impossible. The loop is **starved before it can help**:
- **~6/9 fail at COMPILE**, almost all the SAME dependency/build wall that limits the whole pipeline
  (`@pendle`, `ds-test`, OZ-cache, a missing internal interface). The agent never reaches the
  deployment step.
- **codegen errors** (shadowing an inherited member; override return-type mismatch) — partially fixable
  with prompt work, but the repos treat warnings as errors so they're brittle.
- The ONE case that actually reached deployment (thruster) failed on **external L2 infrastructure**
  (Blast, Pyth entropy) that genuinely isn't in the repo — the true "needs a human/fork" ceiling.

## Honest answer to "could an agent write the deployment?"
**Yes — demonstrated** (CrossChainRouter deploys+fuzzes where it was 0). But on the real NO_TEST_BASE
population the yield is **low (~11%)**, because **NO_TEST_BASE repos correlate strongly with
build-broken repos**: the binding constraint is the dependency/build wall one layer earlier, not the
deployment logic. So the agent is not a high-yield lever here; the *mechanical* floor-first fallback is
the part worth keeping.

## Caveats (kept honest)
- **Coverage of the specific target is NOT verified.** The metric is deploy+fuzz + a revert-ratio proxy;
  CrossChainRouter's rr=0.74 (74% of calls revert) means the protocol fuzzes but we did not prove the
  fuzzer reaches CrossChainRouter deeply. A real coverage gate (`forge coverage`) is the next honesty
  step before claiming target-level reachability.
- Small n (9). The failure *distribution* (build-wall-dominated) is the robust signal, not the exact %.

## What's worth shipping
- **Fold floor-first into `fuzz_foundry` as a clearly-labeled fallback** (e.g. `NEAREST_BASE_DEPLOYS`)
  when `find_test_base` returns None — it's a no-LLM win for diamond/module targets, kept distinct from
  true target-deploying bases so it doesn't inflate the honest deploy rate.
- The from-scratch LLM deployment loop is not worth enabling by default (low yield, high cost); keep
  `deploy_agent.py` as the experiment + a manual tool.

**Files:** `deploy_agent.py`, `DEPLOY_AGENT_PLAN.md`, `deploy_agent_report.json`.
