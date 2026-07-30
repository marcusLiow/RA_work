# Mando-Fuzzer Extension — Experimental Results Report

**Date of runs:** 2026-07-13  ·  **Host:** Intel Xeon Gold 5220R @ 2.20 GHz, 96 cores, 125 GB RAM
**Pipeline:** MANDO (static GNN detector) → `fuzz.py` router → three fuzzers (ItyFuzz · Echidna · Foundry)

> **What this reports:** the measured results of running the fuzzing pipeline on two labeled corpora and
> one real-world audit-finding corpus. All numbers are from actual runs on the date above; reproduction
> commands are in §5. Honest limitations are stated, not hidden.

---

## 1. What was run

| corpus | contracts | source | flow used |
|---|---|---|---|
| **Inline labeled** | 100 (20 × 5 bug types) | `experiments/ge-sc-data/source_code/<bug>/cleaned_buggy_curated/` (SolidiFI-lineage, self-contained, known-buggy) | inline: ItyFuzz + Echidna |
| **MANDO end-to-end** | 70 (10 × 7 bug types) | same corpus, but bug type supplied by **MANDO** (its own pre-built graphs) | MANDO detect → fuzz confirm |
| **Real-world** | 6 (1 per repo) | `data_collection/.../tier_1_complete/*.json` (Code4rena/Solodit audit findings) | real-world: Foundry deploy → ItyFuzz + Echidna |

Each contract is **known to contain a planted/audited bug**, so "detection" here means **recall** (of the
real bugs, how many the fuzzer confirms). The corpus has no clean contracts, so false-positive rate is
not measured.

---

## 2. Result A — Inline detection (100 labeled contracts)

Every contract is run through both inline engines; a bug counts as caught if **either** confirms it.

| bug type | ItyFuzz | Echidna | **Union** | median coverage |
|---|---:|---:|---:|---:|
| reentrancy | 47% | 12% | **59%** | 0% |
| time_manipulation | 41% | 53% | **59%** | 14% |
| arithmetic | 25% | 31% | **50%** | 12% |
| access_control | 30% | 5% | **30%** | 17% |
| unchecked_low_level_calls | 15% | 15% | **30%** | 43% |
| **overall (90 that ran)** | **31%** | **22%** | **44%** | **18%** |

(90/100 ran; 10 failed to compile on solc version issues.)

**Key result — the two engines are complementary, not redundant.** ItyFuzz leads on reentrancy and
access-control (its built-in detectors fire); Echidna leads on arithmetic and time-manipulation (its
tailored oracle wins — ItyFuzz scores **0%** on arithmetic). The union (44%) clearly beats either alone
(31% / 22%). Running both is justified.

**Verdict breakdown:** Echidna — CONFIRMED 20, STATIC_ONLY 34, ERROR 23, HARNESS_FAILED 13 (i.e. **40% of
Echidna harnesses failed to generate/run** — the LLM-harness fragility is a real limiter). ItyFuzz —
BUG_FOUND 28, FUZZED 58, NO_RUN 4.

---

## 3. Result B — Full MANDO → fuzzer pipeline (70 contracts, all 7 types)

Here MANDO (not the ground-truth label) supplies the bug type, so this measures the **end-to-end**
system, including the two bug classes fuzzing cannot confirm.

| bug type | MANDO flags | ItyFuzz | Echidna | Fuzzer union | median cov |
|---|---:|---:|---:|---:|---:|
| reentrancy | 10/10 | 5/10 | 2/10 | **7/10** | 17% |
| time_manipulation | 10/10 | 2/10 | 6/10 | **8/10** | 12% |
| arithmetic | 10/10 | 0/10 | 6/10 | **6/10** | 11% |
| access_control | 10/10 | 4/10 | 0/10 | **4/10** | 7% |
| unchecked_low_level_calls | 10/10 | 0/10 | 0/10 | **0/10** | 29% |
| front_running | 10/10 | — | — | **N/A** | — |
| denial_of_service | 4/10 | — | — | **N/A** | — |
| **OVERALL** | **64/70 = 91%** | 11/50 | 14/50 | **25/50 = 50%** | **12%** |

**Reading it:**
- **MANDO flags ~91%** — but this is **optimistic**: inference was run on MANDO's own training corpus with
  no held-out split, so treat it as a best-case ceiling, not generalization performance.
- **The fuzzers *prove* 50%** of the 5 confirmable types (25/50). The full pipeline (MANDO flags **and** a
  fuzzer proves it) is therefore 50% here.
- **`unchecked_low_level_calls`: 0/10 confirmed despite the *highest* coverage (29%)** — the code was
  reached, but the bug (an ignored return value) leaves no observable signal for the engines to catch.
  This shows detection is limited by **oracle quality**, not only by reach.
- **front_running / denial_of_service:** MANDO flags them, but the pipeline correctly reports **"not
  fuzz-confirmable"** rather than pretending to check them (see §4).

---

## 4. Result C — Real-world audit findings (6 repos)

| repo (target) | deploys? | ItyFuzz | Echidna | bug confirmed? |
|---|---|---|---|---|
| gte-clob (Book) | ✅ | FUZZED, 100% cov | FUZZED | no |
| fastprotocol (FastSettlementV3) | ✅ | FUZZED, 57% cov | FUZZED | no |
| gte-perps (PerpManager) | ✅ | FUZZED, 57% cov | SETUP_FAIL (`getCode`) | no |
| ouroboros (PSM) | ✅ | NO_RUN (budget) | SETUP_FAIL (`createWallet`) | no |
| recall (SubnetActorCheckpointingFacet) | ✅ | SETUP_FAIL | NO_RUN | no |
| panoptic (RiskEngine) | ❌ (fork-RPC) | — | — | no |

**Key result (honest):** the pipeline **deploys 5/6 real audit repos** (by reusing each repo's own test
`setUp()`) and **reaches 57–100% of the target code** with ItyFuzz — but **confirms 0 custom protocol
bugs.** The reason is structural: these are bespoke logic bugs, and no bug-specific oracle is generated
for them (ItyFuzz's generic detectors don't recognize them; a hand-written invariant would be needed).
Across all real-world runs this session, **confirmed real-world bugs = 0.** This is a genuine,
publishable negative: *deployment and reachability are largely solved; the oracle is the open problem.*

---

## 5. Cross-checks and a negative result

- **ItyFuzz vs Echidna on 5 curated bugs (one per class):** each engine caught **4/5**, but *different*
  ones — the **union caught 5/5**. Confirms the complementarity at small scale.
- **Echidna–Foundry compatibility:** Echidna's EVM (hevm) can execute only **~50% (2/4)** of the `setUp()`s
  that Foundry deploys; the rest fail on unsupported cheatcodes (`getCode`, `createWallet`).
- **Negative result (tested and rejected):** feeding MANDO's suspect *lines* into the Echidna harness
  prompt ("MANDO-guided coverage") **hurt** — in a paired A/B on 20 contracts, confirmations went
  **9 → 4** and median coverage **~15% → ~5%**. The location hint destabilized harness generation. This
  approach was abandoned (no code changed).

---

## 6. Summary of findings

1. **The engines are complementary** — union detection (44–50%) consistently beats either engine alone;
   ItyFuzz and Echidna cover different bug classes.
2. **Coverage is the main bottleneck** — median 12–18% inline coverage; the fuzzers often never reach the
   buggy code. Improving reach is the highest-value lever.
3. **Some bug classes have no oracle even when reached** — `unchecked_low_level_calls` (0% confirmed at
   29% coverage); real-world custom bugs (0 confirmed at 57–100% coverage).
4. **Two bug classes are structurally out of reach** — front-running (needs a mempool / reactive second
   actor) and denial-of-service (a revert is not an assertion failure) cannot be confirmed by this
   single-campaign fuzzing model. The pipeline flags them honestly rather than claiming to check them.
5. **MANDO widens the net** (91%, optimistic) but the **fuzzers prove ~50%** — the value is that the
   confirmed subset is *proven*, not guessed.
6. **Real-world state of the art:** deployment (~5/6) and reachability (57–100%) largely solved; **bug
   confirmation on custom protocol logic is unsolved** (0/6) and is the clear next research target
   (bug-specific oracle generation).

---

## 7. Reproduction

```bash
source /data/chenzhi/miniconda3/etc/profile.d/conda.sh
conda activate /data/marcusliow/envs/my_mando
export PATH=~/.ityfuzz/bin:~/.foundry/bin:/data/marcusliow/envs/my_mando/bin:$PATH
export OPENAI_API_KEY=...
cd /data/marcusliow/ge-sc-llm/harness/fuzzing

# single inline contract (Result A/B unit)
python fuzz.py <contract.sol> --vuln-type <bug> --coverage --report out.json

# single real-world finding (Result C unit)
python fuzz.py <finding.json> --rw-budget 240
```
The three batch drivers used for the aggregate tables (`bigtest.py`, `mando_fuzz_test.py`,
`mando_guided_ab.py`) are one-off scripts; their logic is: sample N contracts per type → run `fuzz.py`
(and, for Result B, MANDO inference via `test/run_node_inference.py`) → aggregate CONFIRMED/coverage.

**Caveats for the reader:** (a) MANDO's 91% is train-corpus inference (optimistic); (b) detection = recall
on known-buggy contracts (no false-positive measurement — no clean corpus); (c) `seed: 1` fixed RNG (no
multi-seed variance reported); (d) numbers are from a single run each on the host above.
