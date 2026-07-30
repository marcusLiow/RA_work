# Plan: integrate ItyFuzz and benchmark it on real-world (tier_1_complete) contracts

## Why ItyFuzz (recap)
Our walls are (1) deployment/build, (2) reaching deep code (revert_ratio high), (3) oracle authoring.
ItyFuzz's architecture attacks (2) and (3) directly: **snapshot-based stateful fuzzing** + **cmp/dataflow
guidance** (solves magic-value guards Foundry/Echidna can't) + **built-in detectors** (oracles for common
exploit classes, so no hand-written invariant for those) + **on-chain fork mode** (fuzz a *deployed*
contract with its real deps — sidesteps deployment).

## Install status (DONE)
Installed the prebuilt nightly binary via `ityfuzzup` (no Rust build needed) → `~/.ityfuzz/bin/ityfuzz`
`fb4e87a` with features `cmp,dataflow,evm,force_cache,full_trace,real_balance`. Verified `evm` subcommand.

## The three modes and which fits our data
| mode | invocation | fits our findings? |
|---|---|---|
| **setup** (PRIMARY) | `ityfuzz evm --target-type setup --deployment-script <TestWithSetUp> -d high_confidence -- forge build` | ✅ reuse the repo's `setUp()` we already locate; ItyFuzz deploys via it and fuzzes with its engine |
| offchain glob | `ityfuzz evm -t 'out/**/Target.json' --constructor-args '...'` | ⚠️ needs constructor args = the deployment problem |
| onchain fork | `ityfuzz evm -t <address> -c eth -b <block>` | ⚠️ needs a DEPLOYED address + RPC; contest code often isn't deployed |

**Verified:** setup mode runs on `ouroboros/PSMTest` (accepts `--deployment-script`, deploys, fuzzes).

## Integration design — `run_ityfuzz.py`
Reuse the existing pipeline (`fuzz_finding.clone_repo`, `ff.ensure_deps`, `ff.ensure_foundry_project`,
`ff.find_test_base`), then swap the fuzzer:
```
finding -> clone -> ensure_deps -> ensure_foundry -> find_test_base (locate a setUp that deploys the target)
        -> ityfuzz evm --target-type setup --deployment-script <baseContract> -d high_confidence -- forge build
        -> parse ItyFuzz output: bug found? (detector hit) | ran (execs, coverage) | build/setup fail
```
This is a **head-to-head**: same deployment (the repo's `setUp()`), Foundry invariant fuzzer vs ItyFuzz.
Parse `work_dir` + stdout for: vulnerability reports (detectors), exec count/speed, and any found tx
sequence. Cap each run at a fixed wall-clock budget (e.g. 180–300s) for a fair comparison.

## Benchmark protocol
1. **Candidate set:** the tier_1_complete findings where `fuzz_foundry` already reaches DEPLOY+FUZZ
   (so ItyFuzz gets a fair, compiling foundation) — e.g. PSM, DSCEngine, unitas, dyad, dinari, ai-arena,
   plus the original gte/market cases. Held-out seed recorded. (ItyFuzz can't help where nothing builds.)
2. **Run both** on each: Foundry invariant (existing `run_forge_invariant`) vs ItyFuzz setup mode, same
   deployment, same time budget.
3. **Metrics:**
   - **bug found?** — ItyFuzz detector hit vs Foundry invariant broken (the headline: does ItyFuzz find
     anything Foundry didn't?).
   - **reachability** — execs, and (proxy) ItyFuzz's coverage / Foundry's revert-ratio.
   - **ran-at-all rate** — did ItyFuzz successfully deploy+fuzz via the setup (integration robustness).
4. **Honest controls:** ItyFuzz's `high_confidence` detectors target common classes (fund loss, etc.) —
   a miss ≠ "no bug", and a hit must be sanity-checked (replay the tx). Coverage/execs are the fairer
   comparison for "reaches deeper," since most Solodit bugs are custom logic ItyFuzz's generic detectors
   won't flag without an oracle.

## Honest expectations / limits
- **setup mode still needs a compiling test base** — so it inherits our ~38% deploy ceiling; ItyFuzz
  does NOT fix the build/deploy wall for the other ~62%. Its value is *on the ones that deploy*: does its
  smarter engine reach more code / find bugs Foundry's mutational fuzzer misses?
- **fork mode** is the one that could sidestep deployment, but needs deployed addresses we mostly lack for
  contest code — I'll try it on 1 finding that maps to a deployed protocol if I can find one, as a
  proof-of-concept, but it won't be the main benchmark.
- ItyFuzz is a research tool; per-repo quirks and long runs expected. Runs are time-boxed.

## Deliverable
`run_ityfuzz.py` + a benchmark table: for each candidate, Foundry(bug?/execs) vs ItyFuzz(bug?/execs/cov),
plus the honest read on whether ItyFuzz clears the deep-reachability wall Foundry couldn't.
