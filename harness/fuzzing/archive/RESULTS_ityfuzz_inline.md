# ItyFuzz vs Echidna on the SIMPLE (self-contained) contracts

**Question.** On the inline path we use Echidna with a **tailored, LLM-generated oracle**
(an `assert` encoding the specific bug). ItyFuzz instead ships **generic built-in detectors**
(reentrancy, selfdestruct, integer overflow, fund loss, …) and needs *no* oracle. How do they
compare on ground-truth buggy contracts?

**Set.** The `labeled` tier — 5 known-buggy self-contained contracts, one per bug class.

**Tool.** `run_ityfuzz_inline.py` — a raw `.sol` gives ItyFuzz "nothing to fuzz", so it:
pick solc by pragma → `solc --bin --abi` → `ityfuzz evm -t "<dir>/*" --target-type glob -d all`
→ parse `Found vulnerabilities!` + the `[Detector]` tag.
(Echidna numbers are from the frozen phase-2 scorecard, `benchmark/scorecard_p2.json`.)

## Head-to-head

| contract | true bug | **Echidna** (LLM oracle) | **ItyFuzz** (generic detectors) |
|---|---|---|---|
| etherstore.sol | reentrancy | ✅ CONFIRMED | ✅ BUG_FOUND — `Reentrancy` (right) |
| simple_dao.sol | reentrancy | ⚠️ STATIC_ONLY (missed) | ✅ BUG_FOUND — `Reentrancy` (right) |
| simple_suicide.sol | access_control (selfdestruct) | ✅ CONFIRMED | ✅ BUG_FOUND — `Selfdestruct` (right) |
| roulette.sol | time_manipulation | ✅ CONFIRMED | ⚠️ BUG_FOUND — `Reentrancy` (**mislabeled**) |
| overflow_simple_add.sol | arithmetic | ✅ CONFIRMED | ❌ FUZZED (missed) |
| **flagged buggy** | | **4 / 5** | **4 / 5** |
| **correct bug class** | | **4 / 5** | **3 / 5** |

## The three findings

**1. Same raw score (4/5) — but they miss DIFFERENT contracts, so the union is 5/5.**
Echidna misses `simple_dao` (its generated harness only reached STATIC_ONLY); ItyFuzz misses
`overflow_simple_add`. Each catches what the other misses → **running both inline confirms all 5.**
Same complementarity we see on real-world (Foundry deploys / ItyFuzz reaches / Echidna oracles).

**2. ItyFuzz's win: zero setup, no oracle, no API.** Out of the box its generic detectors nailed
both reentrancy contracts and the selfdestruct — including `simple_dao`, which Echidna's
LLM-written oracle only got STATIC_ONLY on. No LLM call, no harness authoring.

**3. ItyFuzz's limit: it detects the CONSEQUENCE, not the CLASS.**
- **Missed arithmetic** (`overflow_simple_add`): a bare `balance += deposit` overflow with no
  fund-loss consequence doesn't trip any detector. ItyFuzz avoids flagging "benign" overflows,
  so a pure arithmetic bug slips through.
- **Mislabeled time-manipulation** (`roulette`): the real bug is `now % 15 == 0` (a miner can
  pick the timestamp to win the pot). ItyFuzz fuzzed the block timestamp, found the drain, and
  tagged the *effect* as `Reentrancy`. It flagged the contract as buggy but named the wrong class
  (it has no timestamp-dependence detector).

So ItyFuzz tells you "**something** is exploitable here" with high recall on its supported
classes and **zero effort** — but its label is unreliable and it's blind to classes without a
generic consequence-detector. Echidna's tailored oracle is **class-accurate** and covers
arithmetic, at the cost of an LLM writing (and sometimes fumbling, cf. simple_dao) the oracle.

## Verdict for the pipeline
**Add ItyFuzz as a zero-cost first pass on the inline path**, exactly as we should on real-world:

```
self-contained .sol ──► ItyFuzz glob (free, generic detectors)  ──┐
                    └─► Echidna (LLM tailored oracle, class-accurate) ──┴─► union
```
ItyFuzz for free recall on reentrancy/selfdestruct/fund-loss classes; Echidna for class-accuracy
and the classes ItyFuzz can't see (arithmetic, and anything without an observable consequence).
On this set, the union beats either alone (5/5 vs 4/5).

## Caveats (honest)
- n=5 → directional. Confirms *characteristics* (which classes each engine sees), not precise rates.
- ItyFuzz's `roulette` hit is counted as "flagged buggy" but NOT "correct class" (label wrong).
- `-d all` was used (ItyFuzz's most aggressive detector set) to give it its best shot.
- Echidna numbers are the frozen deterministic phase-2 scorecard (seed 1, agent v7), not re-run here.

**Files:** `run_ityfuzz_inline.py`, `ityfuzz_inline_report.json`.
