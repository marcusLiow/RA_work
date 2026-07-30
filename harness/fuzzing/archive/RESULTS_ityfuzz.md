# ItyFuzz benchmark — results

Installed ItyFuzz (prebuilt nightly, `~/.ityfuzz/bin/ityfuzz`, features cmp+dataflow) and integrated it
via `run_ityfuzz.py`: reuse the repo's own Foundry `setUp()` (located by `fuzz_foundry.find_test_base`)
and fuzz with ItyFuzz's **setup mode** + built-in detectors:
`ityfuzz evm --target-type setup --deployment-script <TestContract> -d high_confidence -- forge build`.
Benchmarked on **12 real-world `tier_1_complete` findings that already deploy** (so ItyFuzz and Foundry
get the same compiling foundation), 240 s wall-clock each.

## Results

| target | ItyFuzz | executions | target coverage | bug (detector) |
|---|---|---:|---:|:---:|
| Book (gte-clob) | FUZZED | 35.9 k | **100%** | – |
| pt-v5 ContinuousGDA | FUZZED | 1.21 M | **95.7%** | – |
| PSM (ouroboros) | FUZZED | 2.01 M | **94.7%** | – |
| Unitas | FUZZED | 0.42 M | **93.3%** | – |
| VaultProxy (stader) | FUZZED | 0.14 M | 80.3% | – |
| FastSettlementV3 | FUZZED | 1.82 M | 59.5% | – |
| Market (gte-perps) | FUZZED | 1.20 M | 56.8% | – |
| BuyOrderIssuer (dinari) | FUZZED | 0.90 M | 51.6% | – |
| FighterFarm (ai-arena) | FUZZED | 0.51 M | 34.1% | – |
| ScalingPriceOracle (volt) | FUZZED | **9.27 M** | (proxy n/a) | – |
| DSCEngine | **SETUP_FAIL** | – | – | – |
| join (dss) | **SETUP_FAIL** | – | – | – |

**Aggregate: 10/12 deployed+fuzzed · median target coverage 80% · 0 bugs found by built-in detectors ·
~21 k exec/sec (millions of executions per run).**

## Interpretation — where ItyFuzz wins, and where it doesn't

**WIN — deep reachability (the wall Echidna/Foundry couldn't clear).** ItyFuzz's snapshot +
cmp/dataflow engine drove **median 80% coverage of the target** (several at 90–100%: Book 100, GDA 96,
PSM 95, Unitas 93) on real protocol contracts, with millions of executions. This is exactly the "deploys
but can't reach the bug" problem (Foundry's open-invariant runs on these were shallow / high-revert).
On *reaching the vulnerable code*, ItyFuzz is clearly stronger.

**NEUTRAL — deployment.** ItyFuzz's setup mode **reuses our `setUp()`**, so it deploys the same set
Foundry does (minus 2 ItyFuzz-specific panics). It does NOT change the ~38% deploy ceiling — it inherits
our deployment layer; it is not a deployment solution.

**NO WIN — confirming custom bugs.** **0 detector hits.** ItyFuzz's `high_confidence` detectors target
*generic* exploit classes (fund loss, price manipulation); the Solodit findings here are *custom
protocol* bugs (PSM pause-bypass, Market EMA, etc.) that no generic oracle recognizes. So — same as
Foundry — no CONFIRMs without a bug-specific oracle.

## The real takeaway (and the synergy)
- Was this an "Echidna issue"? **No.** We were already on Foundry. ItyFuzz confirms the walls are
  deployment (unchanged) and oracle (unchanged) — but it **decisively clears the third, fuzzer-relevant
  wall: reaching deep code.**
- **ItyFuzz + oracle-templates is the winning combination.** ItyFuzz gets the fuzzer *to* the
  vulnerable code (80%+ coverage); the oracle-template lever gives it a property to *break*. Foundry
  reached the code shallowly, so even a good oracle often wouldn't trigger; ItyFuzz's reachability makes
  a supplied oracle far more likely to fire. The natural next step is to feed our invariant templates
  into ItyFuzz's setup mode instead of Foundry's fuzzer.

## Caveats (honest)
- **Coverage is ItyFuzz-measured (its `coverage.txt`), absolute** — I did not measure a matched Foundry
  line-coverage on the same real-world contracts, so "deeper than Foundry" rests on ItyFuzz's high
  absolute numbers + Foundry's observed shallow/high-revert behavior, not a same-metric A/B. A
  same-metric coverage A/B is the clean follow-up.
- 2/12 SETUP_FAIL (ItyFuzz panics in `contract_utils`) — its setup mode is slightly less robust than
  `forge test` on some repos (research-tool quirk).
- Detector "0 bugs" ≠ "no bugs" — it means the generic detectors didn't fire; custom bugs need an oracle.
- Fork mode (fuzz a *deployed* contract, sidestep deployment) not benchmarked — contest code mostly
  isn't deployed to a chain we can fork; it's the promising angle for findings on live protocols.

**Files:** `run_ityfuzz.py`, `archive/ITYFUZZ_PLAN.md`, `ityfuzz_report.json`. Binary: `~/.ityfuzz/bin/ityfuzz`.

---

## BIG TEST — Foundry + ItyFuzz on ALL distinct batch_1 targets (`bench_combined.py`)

Ran BOTH fuzzers head-to-head on the **30 distinct target contracts** in
`batch_1/tier_1_complete` (deduped from 60 findings across 6 repos: gte-perps, gte-clob, panoptic,
recall, ouroboros, fastprotocol), 150 s ItyFuzz budget each. This broader, uncurated set gives a
truer picture than the earlier 12-contract curated run.

**Aggregate (29 with a base found, 1 no-solidity-tests):**
- **Foundry deploy+fuzz: 9/29 (~31%)** — consistent with the ~38% deploy ceiling.
- **ItyFuzz deploy+fuzz: ~6/29** — **LESS than Foundry**; ItyFuzz's setup mode SETUP_FAILs on several
  bases Foundry handles (CLOB, CheckpointingFacet, CrossMsgHelper) and NO_RUN on PSM (150 s budget was
  eaten by the slow build — with 240 s PSM fuzzed fine in the curated run).
- **Bugs found: 0** (both).

**The overlap (both fuzzers ran) — the clean coverage comparison:**

| target | Foundry (revert-ratio) | ItyFuzz (coverage / execs) |
|---|---|---|
| Book (gte-clob) | deploys, rr 0.80 (shallow) | **92% cov**, 18 k execs |
| ClearingHouse | deploys, rr 0.85 | **57% cov**, 1.6 M execs |
| LiquidatorPanel | deploys, rr 0.86 | **57% cov**, 1.4 M execs |
| FastSettlementV3 | deploys, rr 0.73 | **57% cov**, 1.2 M execs |
| RewardsTracker | deploys, rr 0.47 | 11% cov, 0.8 M execs |

Where both ran, **Foundry's fuzzing is shallow** (73–86% of calls revert) while **ItyFuzz reaches
57–92% of the target** — the reachability win holds (RewardsTracker is the exception where ItyFuzz's
setup didn't reach much).

**Refined conclusions from the big test (vs the curated 12-run):**
1. **Foundry is the more ROBUST deployer/runner** — it ran on more contracts (9 vs ~6). ItyFuzz's setup
   mode is more fragile (panics on some repos) and its heavier build cost means a fixed time budget
   starves it on big projects.
2. **ItyFuzz reaches DEEPER where it runs** — confirmed again (57–92% coverage vs Foundry's shallow
   high-revert fuzzing).
3. **Neither confirms custom bugs** (0 detector hits / 0 broken invariants) — the oracle wall is unchanged.

**Caveats:** 150 s budget hurt ItyFuzz on slow-build repos (some NO_RUN are budget, not capability);
several targets are libraries or in build-broken repos (recall @openzeppelin, panoptic) → NO_TEST_BASE /
fail regardless of fuzzer; and the parallel run's per-row reporting had minor duplication, so treat the
aggregate as directional (±1–2), not exact.

**Net across both runs:** *Foundry runs on more contracts; ItyFuzz reaches deeper on the ones it runs;
neither finds bugs without an oracle.* The pipeline should keep **Foundry for deployment/robustness**,
use **ItyFuzz as the engine where it deploys** (for depth), and add **oracle templates** to convert that
depth into confirmations.
