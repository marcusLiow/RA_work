# MANDO-Fuzzer

*Single source of truth. Consolidated 2026-08-26; supersedes the twelve separate
markdown files listed at the end. Every figure below was re-derived from the raw
result files when this was written — none were copied forward from earlier drafts,
because several of those contain numbers we have since retracted.*

---

## 1. What this is

Second stage of a two-stage vulnerability pipeline. MANDO (a graph neural network)
flags a smart contract as vulnerable; this component tries to **confirm that flag
by executing the code**.

A large language model writes an executable test — an Echidna harness or a Foundry
invariant — and two fuzzers try to break it. The load-bearing mechanism is the
**negative control**: a confirmation counts only if the test **fails on the buggy
contract and passes once the vulnerability is fixed**. Without that gate, a large
share of confirmations are false.

Two paths, chosen automatically by compiling the input:

| input | path | how the contract is deployed |
|---|---|---|
| self-contained `.sol` | inline | the model writes a full attacker harness; ItyFuzz + Echidna |
| audit finding `.json` | real-world | clone repo @ commit, **inherit the repo's own `setUp()`**; Foundry + ItyFuzz + Echidna |

---

## 2. Current results

### Two-stage detection — 64 contracts, 28 of them genuinely buggy

|                | correct flags | bugs caught |
|----------------|---------------|-------------|
| MANDO alone    | 50% (20/40)   | 71% (20/28) |
| MANDO + fuzzer | **74% (14/19)** | **50% (14/28)** |

The fuzzer removed 21 of MANDO's 40 flags: **15 were false alarms** (correctly
removed) and 6 were real bugs (wrongly removed). Fewer contracts to review, a
higher share of them real, at the cost of some misses.

**All 14 confirmations passed the negative control — 0 unsound.** 9 of the 14 are
mainnet-scraped contracts rather than synthetic SolidiFI files.

> **On the 50%.** MANDO normally scores ~84% precision on its full benchmark. It
> looks worse here because the test set was deliberately built with equal numbers
> of its correct and incorrect flags, so the fuzzer's filtering ability could be
> measured. **Compare the two rows against each other, not against MANDO's
> published figures.**

### MANDO alone — 256 contracts, from its own labels

precision **84%**, recall **94%**, accuracy 88%, F1 0.88.
Its weakness is precision: 23 of 142 flags are on clean contracts. That is the
population this fuzzer exists to filter.

### Fix generation — 102 contracts

| | |
|---|---|
| **valid fix on all three checks** | **97/102 = 95%** |
| still runs after the fix | **102/102** |
| vulnerability gone (Slither) | 97/102 |

Per class: unchecked_low_level_calls 100%, access_control 100%, arithmetic 100%,
reentrancy 91%, time_manipulation 60%.

**This is the strongest component in the project**, and the best candidate for a
user-facing feature: most tools say "line 27 may be vulnerable"; this says "here is
the patch, and here is a test that fails before it and passes after."

Scope limit: these are fixes for contracts where a bug was *already confirmed* —
"given a known vulnerability, can we fix it", not "can we fix an arbitrary
contract".

### Real-world path — 40 distinct targets from 80 audit findings

28 deployable, 4 fail, 8 need an archive-node RPC we do not have.
**28/40 = 70%**, or 28/32 = 88% excluding what we cannot run.
Only 2 verified confirmations here in total — this path is thinly evidenced.

---

## 3. What we learned that changed the system

### The bottleneck is the property, not the fuzzer's search

Ten contracts with known bugs that the fuzzer missed were instrumented for
coverage. **In 9 of 10 it executed the exact vulnerable line, repeatedly, and
reported nothing** (68.8–100% coverage). Only one was a genuine reachability
failure.

Longer budgets and smarter search cannot help. Oracle quality is the constraint.

### Our own harnesses were suppressing real detections

Echidna fuzzes the **harness's own ABI**, and its source prepends the fallback to
the callable set. Every sender is funded. So a payable fallback that mutates state
lets the fuzzer break the assertion by sending ether directly — never touching the
target:

    EchidnaHarness.*fallback*()  from: 0x...030000  Value: 0x7fff

The oracle then breaks on a *correctly fixed* contract too, and the negative
control discards a real detection. **Our own reentrancy exemplar shipped the
unguarded pattern**, so we were teaching it.

Measured across 97 harnesses: **22/39 failing oracles had this shape vs 7/58
passing** (Fisher exact p = 0.000004, OR 9.4). A literature search found no
comparable measurement anywhere.

Fixed four ways: guarded exemplar, a prompt rule requiring
`require(msg.sender == address(<target>))` as the first statement of any payable
fallback, a `contaminated_check()` gate in the repair loop, and `maxValue: 0`.
Regenerating all 22 affected contracts: **22/22 guarded, 19 recovered as verified**.

**The per-class result is the general finding:**

| bug class | genuine oracle failures before | after |
|---|---|---|
| **reentrancy** | **23** | **2** |
| access_control | 7 | 7 |
| unchecked_low_level_calls | 4 | 4 |
| time_manipulation | 3 | 2 |
| arithmetic | 2 | 2 |

Reentrancy is the only class whose harness *structurally requires* a payable
fallback — to receive drained ether and re-enter. **The bug classes needing the
most harness machinery are the most exposed to harness-induced false positives.**

### The fix generator was never the problem

We suspected rejected confirmations were caused by broken "fixed twins". Adjudicating
all 102 records: twins are 95% valid, **102/102 still run**, and no dead twins exist
at all. The 43 rejections break down as 4 bad twins, 19 harness contamination
(recovered), 3 contaminated but still not confirming, and **17 genuine oracle
failures** — not the 39 originally reported.

### Ground-truth leakage, found and closed

The corpus carries `// <yes> <report> REENTRANCY` above the vulnerable line and
`@vulnerable_at_lines` in the header. **Both were being pasted into the model's
prompt**, and the line number was relabelled "static analyser's suspected lines" —
the answer key wearing a static-analyser label. `strip_ground_truth()` now removes
both from the in-memory copy (line count preserved; the dataset is never written).

---

## 4. What did not work

**Retrieval (RAG), twice.** A verified-oracle corpus, then a separate audit-finding
retrieval service. Neither measured any benefit. The lesson: text similarity is not
property similarity — a topically-related but structurally different reference
anchors the model to the wrong property. Disabled by default rather than deleted.

**Three "levers"** — constructor preconditions, an exploitability pre-filter,
boundary-value seeding — showed no measurable improvement. The pre-filter also
produced a false negative: it called `reentrancy_insecure.sol` unexploitable and the
negative control then proved the bug real. **Keep it as an annotation; never gate on
it.**

**Fine-tuning**, deprioritised on evidence. The literature does not show it beating a
strong general model for specification generation, and a single T4 (no bf16, no
FlashAttention-2) forecloses training anyway.

**A `time_manipulation` claim we withdrew.** We asserted the property was
structurally inexpressible as a single assertion. Our own data contradicted it. What
is evidenced is narrower: the generated oracles assert that an outcome *never
occurs* (`assert(won == 0)`) when that outcome is the contract's intended behaviour —
a fixed lottery still has winners.

---

## 5. Setup

Python deps in `requirements.txt`. **They are not sufficient** — five external
binaries are required, and a missing one does not fail cleanly, it yields
`STATIC_ONLY` verdicts indistinguishable from genuine negatives.

| tool | version used |
|---|---|
| Echidna | 2.3.2 — **not on PATH by default**; set `ECHIDNA_BIN` |
| Foundry (`forge`, `cast`) | 1.7.1 |
| ItyFuzz | `fb4e87a3` |
| solc via `solc-select` | 0.4.21 … 0.5.9 (eight versions; Echidna needs ≥ 0.4.25) |
| crytic-compile | 0.3.11 |
| Slither | 0.11.3 |

Credentials: `OPENAI_API_KEY`, kept outside the repo. For Claude also
`OPENAI_BASE_URL=https://api.anthropic.com/v1/` and `--model claude-sonnet-5`.

Optional overrides: `MANDO_REPO_ROOT`, `MANDO_DATA`, `MANDO_FINDINGS`,
`MANDO_CLONE_ROOT`, `ECHIDNA_BIN`.

    python config.py        # prints what resolved; flags anything missing

Cost: **≈7.2 US cents per contract** (5,181 in / 3,770 out tokens per call).

---

## 6. Usage

    # one contract
    python fuzz.py Contract.sol --vuln-type reentrancy --model claude-sonnet-5

    # what did MANDO flag, and is any of it real?
    python mando_targets.py --bug reentrancy --fuzzable-only --run \
           --model claude-sonnet-5 --out run.json

    # benchmark on genuine ground truth, then FORCE the soundness gate
    python simple_bench.py --annotated-only --per-type 6 --seed 7 \
           --model claude-sonnet-5 --out bench
    python verify_confirms.py bench.json --model claude-sonnet-5 --out verified

    # measure MANDO, the fuzzer, and the two together
    python twostage_eval.py --seed 11 --model claude-sonnet-5 \
           --preds-root <where MANDO's predictions live> --out twostage

    # real-world deployability, no API cost
    python floor_sweep.py

**`--annotated-only` and the `verify_confirms.py` step are mandatory for any
reportable number.** Omitting the first measures agreement with a static analyser
rather than correctness. Omitting the second overstates results.

---

## 7. The modules

**Entry point.** `fuzz.py` routes by *compiling* the input, not by guessing.
`config.py` resolves every external path once: env var → auto-detect → fallback.

**Inline path.** `run_ityfuzz_inline.py` (generic detectors, no LLM, no cost) →
`fuzz_dataset.py` → `agent.py` → `run_echidna.py`.

`agent.py` (1,535 lines) is the largest and most consequential module: prompt
construction, per-bug strategies, worked exemplars (`exemplars/*.sol` — **required**,
injected into every prompt), pragma relaxation, a compile-and-runtime repair loop,
four gates, and `make_safe_variant()` which produces the fixed twin.

The four gates: **hollow** (asserts nothing), **unfalsifiable** (the oracle can
never fire), **contaminated** (the oracle fires for free — see §3), and
**exploitability** (annotation only; has a proven false negative, never gate on it).

`run_echidna.py` — note Echidna's `--format json` emits blank placeholder entries
and is unusable; text output is parsed instead.

**Real-world path.** `fuzz_finding.py` (clone repo @ commit; `--force` on submodules
matters) → `fuzz_foundry.py` (test inherits the audited repo's own `setUp()`;
patch-based negative control because whole-file rewrites truncate on large
contracts) → `run_ityfuzz.py`, `run_echidna_foundry.py`.

**Verification and measurement.** `verify_confirms.py` forces the negative control
on every confirmation and can emit fix diffs (`--emit-fixes`). `mando_targets.py`
bridges MANDO to the fuzzer, with ground truth firewalled: `select_targets()`
receives predictions with `true_label` stripped and cannot read it.
`twostage_eval.py`, `simple_bench.py`, `floor_sweep.py` are the benchmarks.
`adjudicate_twins.py` classifies rejected confirmations.

29 tests: `python -m unittest discover -s tests`
Static checks: `python -m pylint --disable=all --enable=E0601,E0606,E0602 *.py`
(pyflakes does **not** catch unbound locals — verified against a reproduction.)

### Verdicts

| verdict | meaning |
|---|---|
| `CONFIRMED` | a test broke — **not reportable until the negative control has run** |
| `STATIC_ONLY` | ran and held. Nothing to do with static analysis: only the *static label* claims a bug here |
| `ERROR` | compiled but did not deploy |
| `HARNESS_FAILED` | did not compile |
| `NOT_FUZZABLE` | not standalone; needs the real-world path |
| `NEEDS_FORK_RPC` | the project's tests fork mainnet; we lack an archive node |

---

## 8. Data, and what the labels are worth

**846 self-contained contracts**, foldered by bug class. **Only 128 carry
line-level ground truth** (`// <yes> <report>`). The other 85% are labelled by the
folder they sit in, derived from static-analyser output. **Scoring against the full
corpus measures agreement with a static analyser, not correctness.**

Per class annotated: unchecked_low_level_calls 50, reentrancy 31, access_control 17,
arithmetic 15, denial_of_service 6, time_manipulation 5, front_running 4.

A negative class exists (71 clean reentrancy, 58 clean access_control) but is
**confounded**: clean is 100% mainnet-scraped, buggy is 66% synthetic. A system
could separate them by coding style. For a clean evaluation, prefer **matched
pairs** — the annotated contracts against their own fixed twins.

**7,826 audit findings**; the `tier_1_complete` subset is 80, deduping to 40
distinct targets. 94% carry a recommendation, 39% a proof-of-concept **which we do
not currently use**.

MANDO has checkpoints for all seven bug classes, but **saved predictions exist for
only two** (reentrancy, access_control), which caps two-stage evaluation. How those
two prediction files were generated is not known — `graph_classifier.py` does not
write them.

---

## 9. Limitations

1. **Small samples.** 64 contracts for the two-stage figures, 102 for the twins, 10
   for the coverage diagnostic. No rate here has a meaningful confidence interval.
2. **Synthetic bias.** Many verified confirmations are SolidiFI `buggy_N` files —
   uniformly injected and materially easier than mainnet code.
3. **No novel vulnerability has been found.** Every confirmation reproduces a known
   bug. This is a confirmation system, not a discovery system.
4. **Bug class is only partly verified.** A sound oracle proves a real defect
   exists, not that it is the labelled one. Per-class figures are upper bounds.
5. **Non-determinism.** The same contract can be `CONFIRMED` on one run and
   `STATIC_ONLY` on the next. Single-contract results are not evidence.
6. **Two bug classes are out of scope** — `front_running` and `denial_of_service`
   have no oracle strategy and cost the most in all-strategies mode.
7. **The real-world path is thinly evidenced** — 1,311 lines, 2 verified
   confirmations, no tests.
8. **One generation model** (`claude-sonnet-5`) produced every reported figure.

---

## 10. Next

1. **17 genuine oracle failures remain uncharacterised.** 8 are the
   `assert(won == 0)` shape — asserting a legitimate outcome never occurs.
2. **`buggy_49.sol`** is recorded verified on a twin Slither still flags as
   vulnerable. Needs review.
3. **4 rejections rest on invalid twins** and are re-queue candidates.
4. **Generate MANDO predictions for the other five bug classes** — checkpoints
   exist; only the saved predictions are missing. This caps every two-stage number.
5. **Use the auditors' proof-of-concept text** on the real-world path. 39% of
   findings ship one; none reaches the prompt. The diagnosed failure there is setup
   reverting before the bug is reached, and a PoC is exactly that choreography.
6. **Nothing is pushed to any remote.** ~48 commits, one machine, no backup.

---

## Appendix: numbers we have retracted

Recorded so they are not resurrected from older drafts.

| retracted | why |
|---|---|
| "39 of 43 rejections are genuine oracle failures" | 22 were harness contamination; the figure is **17** |
| every detection figure before 2026-08-25 (26%, 35%, 41%, 56%) | produced with ground-truth annotations visible to the model |
| "8 verified with Claude vs 6 with gpt-4o" | different samples (11/23 overlap); the arms contradict each other |
| "gpt-4o produced 15 raw confirmations" | the data says 10 |
| deployability of 20% / 38% / 57% | conflated findings with distinct targets; it is **70%** (28/40) |
| "`time_manipulation` is structurally inexpressible" | our own data contradicted it |
| "pyflakes would catch unbound locals" | verified against a reproduction: it does not; pylint E0606 does |

## Superseded files

Consolidated into this document: `MANDO_FUZZER_REPORT.md`,
`APPENDIX_B_component_reference.md`, `README.md`, `SETUP.md`,
`FUZZERS_EXPLAINED.md`, `RESULTS_twostage.md`, `RESULTS_explained.md`,
`RESULTS_adjudication.md`, `WEEKLY_UPDATE.md`, `RESEARCH_next_steps.md`,
`PLAN_adjudicate.md`, `PLAN_twin_validity.md`, `PLAN_next_steps.md`.

Raw data behind every figure: `twostage_64_postfix.json`,
`twostage_postfix_verified`, `adjudication.json`, `regen_after_fix.json`,
`floor_full40.json`, `diag_missed.json`, `guardfix_test.json`.
