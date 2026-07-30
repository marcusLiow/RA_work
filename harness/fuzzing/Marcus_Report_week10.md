# MANDO-Fuzzer — Week 10 Report
## What changed since the project overview

*This report records only what is **new or corrected** relative to the previous overview document
(`MANDO-Fuzzer: Detector-Guided Confirmation of Smart Contract Vulnerabilities`). Every figure was
measured on this machine; none is estimated. Where a previously reported number is now known to be
wrong or unverified, that is stated explicitly.*

---

## 1. Headline: two claims in the overview are no longer correct

**(a) "On real audit findings the pipeline confirmed zero bugs."**
This is now false. **gte-clob H-01 is CONFIRMED and negative-control VERIFIED** end-to-end
([Book.sol#L275-L289](https://github.com/code-423n4/2025-07-gte-clob/blob/9f06332ebd4cfe2577d9eae81aeb58d3662ffccd/contracts/clob/types/Book.sol#L275-L289)
— a doubly-linked-list back-pointer written to a memory copy and never persisted). A second finding
(ouroboros PSM M-02, a redeem path bypassing a pause) **reproduces** but cannot yet be certified.

**(b) Part of that zero was our own instrumentation.** `fuzz.py`'s real-world path **never invoked the
oracle generator**. It ran a deployment check, ItyFuzz's generic detectors, and an Echidna harness whose
property is literally `return true`. None of those can confirm a protocol-specific bug. The conclusion
"reaches the code but does not know what to assert" was therefore partly a measurement artefact: the
component that asserts was not being called. It is now step 2 of 4 in the real-world flow.

## 2. Reported confirmation rates were unverified — and ~36% were false

The overview reports 44% (labeled corpus) and 50% (end-to-end) confirmation rates. Those count
*confirmations*, not *verified* confirmations. The pipeline's soundness gate is cost-optimised: it only
applies the negative control when the falsifying sequence is a **single call**, and accepts every
multi-call confirmation as "trusted" without checking.

Forcing the negative control on **every** confirmation (`verify_confirms.py`) gives:

| corpus | confirmations | verified | **false positive** | unverifiable |
|---|---|---|---|---|
| statically-labelled scraped contracts | 11 | 2 (18%) | **4 (36%)** | 5 (45%) |
| SmartBugs-curated ground truth | 10 | 6 (60%) | **3 (30%)** | 1 (10%) |

**Roughly a third of confirmations are provably false** — the oracle fires on the *fixed* contract too,
so it was never detecting the bug. False positives were rejected on well-known contracts including
`parity_wallet_bug_2.sol` and `roulette.sol`.

*Consequence: any confirmation figure not passed through the negative control should be restated.*

## 3. The "labeled corpus" is mostly not ground truth

Of 846 contracts in `ge-sc-data/source_code`, only **128 carry a line-level annotation**
(`// <yes> <report> <TYPE>`, inherited from the SmartBugs curated benchmark). The other **85% are
labelled only by folder name** — i.e. by a static analyser's flag, which is precisely the
false-positive-prone signal this project exists to filter. Scoring against those measures agreement
with a static tool, not correctness.

This matters for interpretation: on a statically-labelled contract, a non-confirmation may simply mean
**there was no exploitable bug to find**. The overview's "100 labeled buggy contracts" and "64/70" are
drawn from that pool.

### New baseline on genuine ground truth

23 SmartBugs-curated contracts (random sample, 6 per class; `time_manipulation` has only 5 annotated),
every one containing a human-verified, line-annotated vulnerability:

| bug class | files | ran | confirmed | **verified** | false pos. | missed |
|---|---|---|---|---|---|---|
| arithmetic | 6 | 6 | 4 | **4** | 0 | 2 |
| access_control | 6 | 6 | 2 | **1** | 1 | 4 |
| time_manipulation | 5 | 3 | 3 | **1** | 2 | 0 |
| reentrancy | 6 | 5 | 1 | **0** | 0 | 4 |
| **total** | **23** | 20 | 10 | **6** | 3 | 10 |

- **True detection rate 6/23 = 26%**; **precision 6/10 = 60%**; **3 false positives auto-rejected**.
- Arithmetic is strongest (4/6, zero false positives): an overflow produces a *wrong value*, which is
  directly assertable without inventing a threshold.
- Execution health is high (23/23 compiled and deployed) because curated contracts are small and
  self-sufficient, unlike scraped contracts with hardcoded external dependencies.

## 4. The bottleneck is now located precisely — and it is not coverage

The overview lists low coverage (12–18%) as a core limitation. On curated contracts we measured
**69–100% coverage**, and for each of the 10 missed files checked whether the **annotated bug line was
actually executed**:

| diagnosis | count |
|---|---|
| **bug line REACHED, oracle still held** → property/exploit-construction failure | **9** |
| bug line never executed → reachability failure | 1 |

**Reach is not the limitation; oracle correctness is.** This generalises the overview's own observation
about unchecked-calls (highest coverage, zero confirmations) into a measured, general result.

A representative case: for `reentrancy_cross_function`, the generated harness had the attacker as the
**only depositor**, so the target never held more than the attacker deposited and the assertion
`withdrawn <= deposited` was *mathematically unfalsifiable* — regardless of how well the re-entrancy
worked. The strategy prompt already warns about exactly this and the model ignored it.

## 5. A limitation the overview does not record: some benchmark bugs are not exploitable at all

Roughly **4 of the 10 misses are not dynamically detectable in isolation**, so `STATIC_ONLY` is the
*correct* answer:

| contract | why |
|---|---|
| `reentrancy_cross_function.sol` | no deposit function and no payable fallback → balances are permanently 0; `withdrawBalance()` always sends 0 |
| `integer_overflow_1.sol` | `uint private sellerBalance` with no getter; the file ships the intended assertion **commented out** |
| `mycontract.sol` | guarded by `tx.origin`, which Echidna cannot forge |
| `BECToken.sol` | needs a crafted array *and* token balances (15% coverage) |

These are teaching snippets: they illustrate a vulnerability *pattern* for a human reader. Counting them
as pipeline failures understates the tool and, worse, invites tuning against impossible cases. Excluding
them, the honest denominator is ~19 and the detection rate is **6/19 ≈ 32%**.

## 6. Defects found and fixed this period

**Soundness (real-world path).** Because the generated test *inherits* the repository's test base,
`forge test --match-contract MandoInvariant` also ran the base's entire suite (83 tests on gte-perps,
127 on panoptic), and the FAIL/PASS parser scanned the whole output. An inherited test failing on buggy
source and passing on fixed source would have been reported as **`CONFIRMED + neg-control VERIFIED`
with an oracle asserting nothing**. Attribution is now restricted to functions the generated file
declares, on both sides of the negative control.

**Verdict classification.** The assertion-vs-revert classifier inferred from prose shape and was wrong
in both directions: a bare-string revert (`[FAIL: Only admin]`) could be promoted to CONFIRMED, while
the oracle form the prompt itself mandates was misread as "setup reverted". It now keys off a required
`MANDO_BUG:` sentinel plus forge's fixed assertion phrasings, and **fails safe** (an unrecognised
assertion is demoted to a lead, never promoted to proof).

**Compiler handling (inline path), three stacked bugs.** Exact-pinned pragmas (`pragma solidity
0.4.24;`) were compiled with 0.4.25 and rejected; Echidna's ≥0.4.25 floor then blocked those contracts
entirely; and the generated harness contributed a *second* pragma that reintroduced the conflict. All
three were reported as **`HARNESS_FAILED` — i.e. blamed on the language model.** After fixing,
**`HARNESS_FAILED` fell from 37% to 4%.**

*Methodological note: in each case the model had been instructed correctly in the prompt and ignored the
instruction. The reliable fix was to enforce the rule in code (a sanitiser, a gate) rather than in prose.*

## 7. Capability findings

- **ItyFuzz accepts custom oracles.** Verified experimentally: it honours Echidna-style
  `echidna_<name>() returns (bool)` invariants (`[Echidna]: Invariant "..." violated`), does **not**
  detect plain `assert()` failures, and **has no solc version floor** — it found a violated invariant in
  a `pragma 0.4.24` contract that Echidna refuses to run. Relevant to the overview's note that Echidna
  can only execute about half of successful deployments.
- **Retrieval-augmented oracle generation was tested and rejected.** A controlled A/B over 6 in-corpus
  findings showed **no lift and one regression** (a finding confirmed without retrieval became
  unconfirmed with it, because a sibling bug's oracle anchored the model onto the wrong property).
  This is a second negative result alongside the overview's MANDO-lines-as-hints finding.
  The project's own retrieval corpus (Trail of Bits `crytic-properties`, 231 entries + cached
  embeddings, ~4.3 MB) was consequently **deleted**, and replaced with a client for the team's
  existing RAG service (SWC registry, Slither detector docs, audit findings, and indexed repository
  code — 995 chunks). It is currently wired into the **inline path only**; the real-world path has no
  retrieval at present.

### 7.1 Retrieval quality must be inspected before it is measured

Examining what the model actually receives — rather than assuming the service returns useful text —
revealed that the retrieved block was **almost entirely noise**. For a reentrancy contract, the three
returned chunks were:

| chunk | size | content |
|---|---|---|
| 1 | 15,537 chars | SWC registry **deprecation notice** ("no longer actively maintained…") |
| 2 | 321 chars | Slither documentation for **a different vulnerability** (arbitrary send) |
| 3 | 7,631 chars | the **same deprecation notice again** |

Three compounding defects, two of them ours:

1. **Query dilution (ours).** The query concatenated the bug type with 2,500 characters of contract
   source. Measured across four query forms on the same contract: bug-type-only, bug-type-plus-phrase,
   and signatures-only each returned **3 useful / 0 junk** chunks, while the source-carrying query
   returned **1 useful / 2 junk**. A long, mostly-generic blob of Solidity drags the embedding toward
   "some smart contract" and matches an undifferentiated catch-all chunk.
2. **Global truncation (ours).** The block was cut at 2,500 characters *after* concatenation, and the
   junk chunk alone was 15,537 characters — so the model received **only** the deprecation notice and
   never reached the other chunks. The truncation systematically preserved the worst content.
3. **Chunking in the corpus (upstream).** Scraped SWC pages retained their website furniture, and the
   deprecation banner became a single ~15 KB chunk. A chunk that large matches almost any query. The
   durable fix is in ingestion and belongs to the corpus owner; a client-side filter only suppresses
   the symptom.

*Methodological point worth carrying: had the A/B been run in this state, it would have concluded that
the team's knowledge base does not help oracle generation, when what was actually being measured was
our own query construction. Retrieval quality must be inspected directly before any retrieval
experiment is interpreted.*

## 8. Status and next steps

**Resolved:** the three interventions from §4 (constructor preconditions, exploitability pre-filter,
boundary-value seeding) plus a change of generation model have been measured end-to-end under the
forced negative control. See §9.

**Ranked next work:**
1. **Fix generation** — 45% of unverifiable confirmations fail because the auto-generated fixed twin
   will not compile. This is the same component blocking real-world verification (PSM's fix requires
   `!_vault0.paused()`, but the field is typed `IERC4626`, which does not declare it), and it is also
   step 8 of the target workflow. One component, three payoffs.
2. **Report the evidence, not just the verdict** — the falsifying call sequence and assertion message
   are captured but discarded before reaching the report, so a confirmation cannot currently be shown
   to correspond to the *annotated* bug.
3. **Re-baseline deployability.** The previously measured figure is invalid: closing the soundness
   defect in §6 changed what `BASE_DEPLOYS` means. Pre- and post-fix numbers must not be mixed.

**Unchanged from the overview and still true:** deployment-by-inheritance (~3% → 38%); front-running
and denial-of-service remain structurally out of scope; and no previously-unknown vulnerability has been
discovered — every confirmation reproduces a known bug.

---

## 9. Changing the generation model, and a structural limit it exposed

The oracle-generation model was switched from GPT-4o to Claude Sonnet 5 (same prompts, same harness
scaffold, retrieval disabled in both arms), and re-measured on 23 SmartBugs ground-truth contracts
with the negative control forced on **every** confirmation.

> ### ⚠ The cross-model comparison is NOT controlled — do not quote it
>
> The three runs did **not** use the same contracts. The sampler previously keyed on `hash(t)`, which
> Python randomises per process (§6); the `crc32` fix landed only for the Claude run. Overlap with the
> Claude sample is **11 / 23** for the GPT-4o baseline and **12 / 23** for the levers run. Restricted
> to the files each pair genuinely shares, the two comparisons **contradict each other**:
>
> | common subset | GPT-4o verified | Claude verified |
> |---|---|---|
> | vs. `bench_sb6` (pre-levers), n=11 | **3** | 2 |
> | vs. `bench_levers` (+levers), n=12 | 0 | **5** |
>
> On one subset Claude is worse, on the other far better. At n≈11 with per-class counts in low single
> digits, sample variance dominates and **no reliable model conclusion can be drawn**. Settling it
> requires re-running GPT-4o on the identical seed-7 sample (blocked: the OpenAI quota is exhausted).

What can be stated from the Claude run **on its own terms**, since the negative control is absolute
rather than comparative — a confirmation either survives its fixed twin or it does not:

| Claude Sonnet 5, 23 contracts | |
|---|---|
| raw confirmations | 13 |
| **verified real bugs** | **8 (35% of contracts)** |
| provably false positives | 4 (31% of confirmations) |
| undetermined | 1 |
| harnesses that compiled **and** deployed | **21 / 23 (91%)** |

The 91% compile-and-deploy rate is the most useful single figure, and it is measured within one run
rather than across runs. It matters more than it appears: a harness that does not deploy yields
"no bug", indistinguishable from a genuine negative in the raw verdict.

### 9.1 The residual error is one class, and it is not the model's fault

Per-class verified results:

| bug type | verified | false positive |
|---|---|---|
| reentrancy | 2 | 0 |
| access_control | 4 | 0 |
| arithmetic | 2 (+1 undetermined) | 0 |
| **time_manipulation** | **0** | **4** |

Every false positive is `time_manipulation`, and every `time_manipulation` confirmation is false.
Under GPT-4o the false positives clustered instead in reentrancy (9 spurious to 1 real); that class is
now clean, and the failure has relocated rather than diminished proportionally.

Inspecting the four rejected pairs shows the generated **fixes are correct** — each replaces
`block.timestamp` with `block.number` or `blockhash(block.number - 1)`, the standard remediation. The
**oracles** are the defect. All four take the form "this outcome never occurs":

| file | oracle | why it cannot discriminate |
|---|---|---|
| `roulette.sol` | `assert(won == 0)` | a correctly fixed roulette still has winners (`blockhash % 15 == 0`) |
| `ether_lotto.sol` | `assert(won == 0)` | the lottery still pays out |
| `lottopollo.sol` | `assert(won == 0)` | as above |
| `timed_crowdsale.sol` | `assert(!finished)` | a fixed sale still finishes, on a block deadline |

Winning, and finishing, are the contracts' **intended behaviour**. The vulnerability is not that the
outcome occurs but that a miner can **force** it by shifting the timestamp within the permitted drift.
The oracle therefore fails on buggy and fixed code alike, and the negative control correctly rejects it.

The natural reading is that this is a limit of the **oracle form** rather than of the model. Timestamp
dependence is a *relational* property — "an adversary cannot steer the outcome" — and falsifying it
compares two executions (identical call sequence, two attacker-chosen timestamps), which one assertion
over one execution cannot express.

**That reading is not yet supported, and one datum contradicts it.** `ether_lotto.sol` was *verified*
under GPT-4o (`verified_sb6.json`) and *unsound* under Claude — so a sound single-assertion oracle for
this class demonstrably exists, and the class is not inexpressible. The GPT-4o harness was overwritten
before it could be inspected, so the mechanism is unknown. A plausible one: under Echidna the fuzzer
controls `block.timestamp` but not `blockhash`, so `assert(won == 0)` *can* discriminate if the fixed
variant's randomness source is fuzzer-inert — making soundness depend on the emulator's `blockhash`
behaviour rather than on the property being expressible. This is testable and untested.

What **is** evidenced: the four specific oracles above cannot discriminate, and the code shows exactly
why. What is **not** evidenced: that no sound oracle exists for the class. Do not present the stronger
claim.

Restricting to the three classes with no observed false positives:

> **8 verified / 18 contracts = 44% detection, 0 false positives** (9 confirmations: 8 verified,
> 1 undetermined, 0 unsound).

This subsetting is *post-hoc* — the classes were chosen after seeing which ones failed — so it
describes this run rather than predicting the next. It is reportable as an observation, not as the
pipeline's detection rate.

### 9.2 Two defects this exposed

- **The exploitability pre-filter (§5) produces false negatives.** It labelled
  `reentrancy_insecure.sol` `not_exploitable` ("no payable function … the drain path always moves 0"),
  yet the negative control *proved the bug real*. Used as a gate rather than an annotation, it would
  have suppressed a genuine detection. It must not gate benchmark runs until re-validated.
- **A third instance of the same plumbing defect.** `--model` reached the real-world path but not the
  inline path in `fuzz.py`, then not `simple_bench.py`, and `verify_confirms.py` defaults to `gpt-4o`
  independently of the run it verifies. Each failure was silent or misleading: the first reported
  `✅ BUG FOUND` while the generation stage was returning 404, and the third would have produced a
  clean "0 verified" attributable to the wrong cause (an exhausted GPT-4o quota, not Claude). Verdict
  rendering must distinguish "stage crashed" from "stage ran and found nothing".

---

*Artefacts: `fuzz.py` (entry point), `fuzz_foundry.py` (real-world), `agent.py` (inline generation),
`verify_confirms.py` (forced negative control), `diag_missed.py` (coverage diagnosis),
`simple_bench.py` / `floor_sweep.py` (benchmarks). Full build log: `ORACLE_BUILD_NOTES.md`.
Machine: Intel Xeon Gold 5220R, 96 cores, 125 GB RAM. All work uncommitted.*
