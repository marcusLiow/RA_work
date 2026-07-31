# MANDO-Fuzzer: Dynamic Confirmation of Static Vulnerability Predictions in Smart Contracts

<!-- FILL THESE IN BEFORE SUBMISSION -->
**Author:** *[your name]*
**Student ID:** *[id]*
**Course / Programme:** *[course code and title]*
**Supervisor:** *[supervisor name]*
**Institution:** *[institution]*
**Period:** May – July 2026 (10 weeks)
**Date:** *[submission date]*

---

## System overview

```
                        INPUT
                          |
                 +--------v---------+
                 |     fuzz.py      |   detect_sol(): invokes the compiler
                 |     (router)     |   to decide, rather than guessing
                 +--------+---------+
                          |
        SELF_CONTAINED    |    .json finding / NEEDS_REPO
        +-----------------+------------------+
        |                                    |
        v                                    v
  PATH A - inline                      PATH B - real-world
        |                                    |
  run_ityfuzz_inline.py              fuzz_finding.py
  (generic detectors,                (clone repo @ commit,
   no LLM, no oracle)                 submodules, deps)
        |                                    |
  fuzz_dataset.py                    fuzz_foundry.py
        |                                    |
     agent.py  <--- LLM writes ---> deployment BY INHERITANCE
   (oracle + gates +                (reuse the audited repo's
    repair loop)                     own test setUp())
        |                                    |
  run_echidna.py                     run_ityfuzz.py
                                     run_echidna_foundry.py
        |                                    |
        +-----------------+------------------+
                          |
                     RAW VERDICT
                  (CONFIRMED / STATIC_ONLY /
                   ERROR / HARNESS_FAILED)
                          |
                 +--------v---------------+
                 |  verify_confirms.py    |   THE SOUNDNESS GATE
                 |                        |
                 |  agent.make_safe_      |   generate a FIXED twin,
                 |    variant()           |   re-run the SAME harness
                 |  agent.negative_       |
                 |    control()           |
                 +--------+---------------+
                          |
        fails on buggy AND passes on fixed?
        +-----------------+------------------+
        | yes                                | no
        v                                    v
    VERIFIED                              UNSOUND
  (real bug, sound oracle)            (false positive)


  MANDO integration:  mando_targets.py  ->  work list  ->  fuzz.py
     predicted_label SELECTS targets; true_label SCORES only, post-hoc
```

---

## Abstract

MANDO is a heterogeneous graph neural network that flags vulnerable smart-contract code. Like every
static detector, what it produces is a *claim*: this contract, these lines, this bug class. Nothing in
the output distinguishes a claim that is true from one that merely looks true, and reported precision
figures are measured against labels that are themselves largely unverified.

This work builds the second stage of a two-stage pipeline. A large language model writes an executable
test — an Echidna harness or a Foundry invariant — intended to fail *only if the flagged vulnerability
is genuinely exploitable*, and two fuzzers attempt to break it. The central mechanism is a **negative
control**: a confirmation is accepted only if the test **fails on the original contract and passes once
the vulnerability is fixed**. Without that gate, measurements across this work show that **31–55% of
confirmations are provably false**.

The headline results, all re-derived from raw result files for this report rather than quoted from
earlier drafts:

- On 23 contracts carrying genuine line-level ground truth: **13 raw confirmations reduce to 8 verified**
  — 35% verified detection, with every surviving confirmation demonstrated sound.
- The bottleneck is **not** fuzzer reach. On 10 diagnosed misses, the fuzzer executed the annotated
  vulnerable line in **9 of 10 cases** at 68.8–100% coverage. The generated *property* failed, not the
  search.
- Retrieval-augmented generation was implemented twice, independently, and measured to give **no
  benefit** on either occasion.
- Cost is not a constraint: **≈7.2 ¢ per contract**.

The report also documents what did not work and, in a dedicated section, several **methodological
errors made during the work itself** — a broken random sampler that silently invalidated a before/after
comparison, a retracted cross-model claim, and a verifier lookup bug that made two bug classes
permanently unverifiable. These are included because a report that shows only successes is not
evidence of anything.

---

## 1. The problem

### 1.1 A static flag is not evidence

MANDO reports that a contract is vulnerable. Three things can be true when it does:

1. the contract is vulnerable and the flag is right;
2. the contract is fine and the flag is a false positive;
3. the contract is vulnerable but not in the way, or at the place, indicated.

Static analysis cannot separate these, because it never runs the code. The standard response is to
report precision against a labelled corpus — but that presumes the labels are trustworthy, and in the
corpus used here they mostly are not (§3.2).

Dynamic confirmation offers a different kind of evidence. If a concrete transaction sequence can be
found that makes the contract misbehave, the vulnerability is not a hypothesis. The question this work
asks is whether that confirmation can be produced automatically, at scale, and whether the resulting
verdicts can be trusted.

### 1.2 The oracle problem

Fuzzing a smart contract requires two things: a *deployment* (the contract, initialised, with realistic
state) and an *oracle* (a property that distinguishes correct behaviour from incorrect). Deployment is
an engineering problem. The oracle is the hard part, because it must encode what "wrong" means for this
specific contract and bug.

Consider a timestamp-dependent lottery. The naive oracle is `assert(won == 0)` — "the attacker must
never win". A fuzzer will break it, because someone does eventually win. But **a correctly fixed
lottery still has winners**: the bug is that a miner can *force* a win by shifting `block.timestamp`,
not that winning occurs. The oracle describes the game working, not the vulnerability. It fails on
buggy and fixed code alike, and proves nothing.

This is not a hypothetical. It is the observed failure mode of every `time_manipulation` confirmation
this system produced (§7.3).

### 1.3 Contributions

1. A two-path pipeline that dynamically confirms static flags on both self-contained contracts and
   real audited repositories.
2. A **negative control** that mechanically distinguishes sound oracles from unsound ones, without
   reference to ground truth — and empirical evidence that it agrees with ground truth when both are
   available.
3. **Deployment by inheritance** for real-world repositories: reusing the audited project's own test
   fixture rather than synthesising deployment.
4. A measured localisation of the bottleneck to *property expression*, refuting the intuitive
   assumption that fuzzer reach is the limiting factor.
5. Negative results: two independent RAG implementations with no measurable benefit, and a
   deprioritisation of fine-tuning on the evidence.

---

## 2. Background

**MANDO** is a heterogeneous GNN operating over control-flow and call graphs, producing contract-level
predictions (`graph_classifier.py`) and node/line-level predictions (`run_node_inference.py`).

**Echidna** is a property-based fuzzer for Solidity. It deploys a contract and searches for a call
sequence that breaks a stated assertion. It requires an oracle, and is only as good as the property it
is given.

**ItyFuzz** is a snapshot-based fuzzer with *built-in* detectors for a small set of generic patterns
(reentrancy, self-destruct). It needs no oracle, so it never suffers the oracle problem — but it covers
only those patterns, and nothing about business logic or access control.

The two are complementary and both are used. Their disagreement is informative: ItyFuzz's verdicts are
not subject to LLM error, so where they agree confidence is higher, and where ItyFuzz fires on a
contract labelled with a different bug class, that is a signal about the label (§7.4).

**Foundry** (`forge`) provides the real-world execution environment, including stateful invariant
testing and access to the audited repository's own test fixtures.

---

## 3. Data

### 3.1 Two input types, two paths

| input | description | count |
|---|---|---|
| self-contained `.sol` | compiles standalone; mainnet-scraped or curated | 846 |
| audit finding `.json` | Solodit finding + repo URL + commit | 7,826 |

These require fundamentally different handling, and the system routes between them automatically
(§4.1).

### 3.2 Label provenance — the most important caveat in this report

The 846-contract corpus is *not* uniformly labelled ground truth. Only the SmartBugs-curated subset
carries line-level annotations of the form `// <yes> <report> REENTRANCY` marking the actual vulnerable
line. Everything else is labelled by **the folder it sits in**, derived from static-analyser output.

| bug type | contracts | with line-level ground truth |
|---|---|---|
| unchecked_low_level_calls | 190 | 50 |
| reentrancy | 142 | 31 |
| arithmetic | 120 | 15 |
| access_control | 114 | 17 |
| time_manipulation | 100 | 5 |
| denial_of_service | 92 | 6 |
| front_running | 88 | 4 |
| **total** | **846** | **128 (15%)** |

**85% of this corpus carries unverified claims, not ground truth.** Scoring against the full corpus
measures *agreement with a static analyser*, not correctness — a system that perfectly reproduced the
analyser's mistakes would score perfectly. Every headline number in this report is therefore computed
on the annotated 15%, and any figure computed on the remainder is labelled as such.

This has a second consequence that is easy to miss: a `STATIC_ONLY` verdict (no bug found) on an
unannotated contract is **ambiguous** between "our oracle was too weak" and "there was never a bug
here."

---

## 4. System design, in execution order

This section walks the pipeline from input to verdict. Each file is described where it appears in the
flow, with its design decisions, its command-line interface, and its failure modes.

All commands assume the environment of §9.

### 4.1 The router — `fuzz.py`

*366 lines · CLI · the entry point*

Everything starts here. `fuzz.py` inspects the input and dispatches to one of two paths.

**How routing works.** `detect_sol()` does not guess from file extension or heuristics. It *invokes the
compiler*. A `.sol` file that compiles standalone with an available `solc` is `SELF_CONTAINED`; one
whose imports cannot be resolved is `NEEDS_REPO`; one that fails for other reasons is `COMPILE_ERROR`
or `BAD_SOLC`. Using the compiler as the oracle for "can this be fuzzed in isolation" is more reliable
than parsing imports, and it is cheap — it runs before any LLM call, so uncompilable inputs cost
nothing. In the seven-type run of §7.4 this correctly skipped one contract before any spend.

```bash
# self-contained contract
python fuzz.py path/to/Contract.sol --vuln-type reentrancy --model claude-sonnet-5

# audit finding
python fuzz.py finding_64841.json --model claude-sonnet-5 --budget 60
```

| flag | meaning |
|---|---|
| `--vuln-type` | bug class; selects the oracle strategy. Omit to try all (expensive) |
| `--budget` | ItyFuzz seconds per contract |
| `--model` | oracle-generation model |
| `--best-of` | generate N candidate oracles, keep the first that verifies (default 3) |
| `--report` | write a machine-readable JSON verdict |
| `--no-oracle`, `--no-rag`, `--no-plan` | ablation switches |

**Gotcha.** `--model` must reach every stage. An earlier defect plumbed it into the real-world path but
not the inline one, so inline runs silently used a stale default and returned HTTP 404 — **while
printing a green `yes BUG FOUND` from the ItyFuzz stage that had run correctly.** A crashed stage
rendering as a passing verdict is the single most dangerous failure mode in this system, and it recurs
in §8.4.

### 4.2 Path configuration — `config.py`

*104 lines · library*

Every path outside the component resolves here, once: repository root, contract corpus, findings
directory, clone scratch space, and the Echidna binary. Resolution order is **environment variable →
auto-detection → fallback**, and `REPO_ROOT` derives from the module's own location, so a checkout
anywhere works with no configuration.

This exists because the paths were previously hardcoded to one developer's home directory. Copied
elsewhere the code *appeared* to work while silently reading from the original tree — the most
difficult class of bug to notice, because nothing fails.

```bash
python config.py     # print what resolved; flags missing paths
```

| variable | overrides |
|---|---|
| `MANDO_REPO_ROOT` | repository root |
| `MANDO_DATA` | contract corpus |
| `MANDO_FINDINGS` | Solodit findings |
| `MANDO_CLONE_ROOT` | clone scratch directory |
| `ECHIDNA_BIN` | Echidna binary (otherwise `PATH`) |

**Design note.** `CLONE_ROOT` deliberately prefers an *existing populated directory* over any new
default. Cloned audit repositories are large (53 repos ≈ 7.7 GB observed) and slow to build — one
required roughly ten minutes with submodules — so a changed default would silently orphan them and
re-clone gigabytes.

---

### Path A — self-contained contracts (inline)

### 4.3 Generic detectors — `run_ityfuzz_inline.py`

*170 lines · CLI*

Runs ItyFuzz's built-in detectors. **No LLM, no cost, no oracle**, and therefore not subject to oracle
error. Returns `BUG_FOUND` (with detector names), `FUZZED` (ran, found nothing), or `NOTHING_TO_FUZZ`.

Because it needs no oracle it is a useful independent check — but its coverage is narrow, and reading
its output requires care (§7.4).

### 4.4 Oracle generation — `agent.py`

*1,385 lines · 44 functions · the largest and most consequential file*

`agent.py` turns a contract and a bug class into a compiling, deploying, executable Echidna harness. It
is where most of the system's intelligence and most of its failure modes live.

**Prompt construction.** `build_system_prompt(vuln_type)` assembles shared rules, a per-bug strategy
from the `STRATEGIES` registry, and a **worked exemplar** for that bug class from `exemplars/`. The
exemplars are required, not decorative: without them, generation quality collapses and the prompt
degrades to a placeholder.

**Assembly, not import.** The generated harness is *inlined* into a copy of the target source rather
than importing it. `crytic-compile` mishandles relative imports in this configuration, and inlining
sidesteps it entirely.

**Pragma relaxation.** `relax_pragma()` widens an exact version pin to a caret range **in the combined
copy only** — never the dataset. Echidna requires ≥ 0.4.25, and many corpus contracts pin below it.
This only ever relaxes and never crosses a minor version line. Correspondingly, `assemble()` strips any
pragma or SPDX header the model emits in its half, since two pragmas in one file will not compile.

**Soundness gates**, applied before a harness is accepted:

| gate | rejects |
|---|---|
| hollow check | a harness that asserts nothing, or only trivially true things |
| `unfalsifiable_check` | e.g. a reentrancy drain oracle where no third party ever funds the victim, so the drain always moves zero |
| `exploitability_check` | contracts where the bug cannot be triggered or observed in isolation |

**`exploitability_check` has a known false negative and must not be used as a gate.** It labelled
`reentrancy_insecure.sol` "not exploitable — no payable function, the drain path always moves 0", and
the negative control subsequently *proved the bug real*. Used to skip work it would have discarded a
true positive. It is retained as an annotation only.

**Repair loop.** Up to `max_repairs` (default 3) retries feed compiler errors and runtime revert traces
back to the model, escalating temperature to diversify. A cached harness that reverts at runtime is
re-seeded rather than reused.

**`make_safe_variant()` — the negative control's other half.** Generates a *fixed twin* of the
contract: the standard mitigation for the bug class applied, every contract name, function name,
signature and visibility unchanged, so the existing harness still compiles against it. Cached at
`generated/.safe_<stem>__<bug>.sol`.

**`negative_control()`** runs the harness against that twin. If the harness still fails, the oracle does
not discriminate buggy code from fixed code, and the confirmation is rejected as **unsound**.

```bash
python agent.py --targets targets.json --model claude-sonnet-5 --max-repairs 3
```

**A significant design flaw in the inline path.** The gate is applied *conditionally*:

```python
if not is_trivial_confirm(rt_d):
    return rt_v, "trusted"          # negative control SKIPPED
```

Confirmations reached by a multi-call sequence are assumed genuine on the theory that a multi-step
exploit is unlikely to occur by accident. **This heuristic is empirically wrong.** In §7.2, all 13 raw
confirmations passed this gate and forcing the control on every one found 4 provably false. The gate
should be unconditional; `verify_confirms.py` (§4.9) exists to force it.

### 4.5 Inline driver — `fuzz_dataset.py`

*242 lines · CLI*

Drives `agent.py` over one or more contracts, then invokes Echidna on each surviving harness. Handles
per-contract `solc` selection and caching.

### 4.6 Echidna execution — `run_echidna.py`

*187 lines · CLI*

Runs Echidna in assertion mode and classifies the result.

**Output parsing.** Echidna's `--format json` emits blank-named placeholder entries and is unusable;
`--format text` is reliable and names each test. Classification keys off:

| signal | verdict |
|---|---|
| `Test <fn>() falsified!` | `CONFIRMED` |
| `Test limit reached` / `: passing` / `passed!` | `STATIC_ONLY` |
| neither (deploy revert, crytic error) | `ERROR` |

**On the name `STATIC_ONLY`.** It has nothing to do with static analysis. It means Echidna exhausted its
50,000-test budget without breaking the assertion — i.e. *only the static label claims a bug here; we
could not confirm it dynamically.* `UNCONFIRMED` would be the honest name. It is a null result, and
because of §3.2 it is a **weak** one: it does not distinguish a weak oracle from an absent bug.

Harness requirements learned the hard way: the constructor must be `payable` (the config funds it 5 ETH;
a non-payable constructor reverts on deploy), and for access-control bugs the target must be deployed
via a *helper* contract so the privileged role belongs to the helper and the harness acts as an
unprivileged attacker.

---

### Path B — real-world audit findings

### 4.7 Repository acquisition — `fuzz_finding.py`

*228 lines · CLI*

Clones the audited repository at the finding's commit, initialises submodules, installs dependencies.

**`ensure_deps` uses `git submodule update --init --force --recursive`.** Without `--force`, a
previously partial or timed-out clone leaves the tree in a state that silently breaks compilation
later, presenting as an inexplicable build failure rather than a clone problem.

### 4.8 Real-world oracle generation — `fuzz_foundry.py`

*1,311 lines · 36 functions*

Generates a Foundry test — a targeted `test_repro` or a stateful `invariant_` — from the finding text.

**Deployment by inheritance — the key idea of this path.** Rather than synthesising deployment for a
protocol with proxies, roles, oracles and funding requirements, the generated test **inherits the
audited repository's own test contract** and reuses its `setUp()`. Everything the project's own test
suite already arranges is obtained for free. This is the single largest contributor to real-world
viability.

**Supporting machinery**: `_role_map` extracts privileged addresses; `_contract_sources_deep` and
`_role_defs` surface relevant definitions; `_relevant_test_idiom` supplies examples of the project's own
testing conventions; `_SYS_PLAN` implements plan-first prompting (plan the exploit, then write it).

**Patch-based negative control.** For real-world contracts the fixed twin is produced as a *search and
replace patch* (`_apply_patch`, `%%%OLD/NEW/END%%%`), not a whole-file rewrite. Full-file regeneration
truncated on large contracts (~1,000 lines), so confirmations on exactly the largest and most
interesting targets could never be verified. Whole-file rewrite is retained as a small-file fallback.

**`declared_tests` and `--match-test`.** Because the generated test inherits the repository's test
contract, it also inherits *its* tests — and a pre-existing failure in the project's own suite would be
scanned as our confirmation. `declared_tests()` parses the functions *we* generated and restricts
execution to them.

The match expression must be `^(name1|name2)\(` and not `^name`: `forge` matches against the full
signature, so an anchored bare name matches nothing and the run silently executes zero tests.

### 4.9 Real-world execution — `run_ityfuzz.py`, `run_echidna_foundry.py`

*168 and 218 lines · CLI*

ItyFuzz and Echidna against a cloned Foundry project.

---

### Verification and measurement

### 4.10 The soundness gate — `verify_confirms.py`

*106 lines · CLI · the most important 106 lines in the system*

Forces the negative control on **every** confirmation, closing the conditional-trust hole of §4.4. For
each confirmed row it regenerates the fixed twin, re-runs the same harness, and assigns:

| verdict | meaning |
|---|---|
| `verified` | fails on buggy, passes on fixed — **sound oracle, real bug** |
| `unsound` | fails on both — the oracle does not discriminate; **false positive** |
| `unverified` | the twin could not be built or compiled; unknown |

```bash
python verify_confirms.py bench.json --model claude-sonnet-5 --out verified.json
```

**Pass the same `--model` as the run being verified.** It defaults independently, so verifying a Claude
run without the flag calls a different provider for every fix. If that provider's quota is exhausted,
every row returns `unverified` and the output reads as a clean "0 verified" — attributable to entirely
the wrong cause.

**A bug found and fixed during this work (commit `a407bd1`).** The harness was looked up by *corpus
label*. But bug types with no entry in `STRATEGIES` — `denial_of_service`, `front_running` — run in
all-strategies mode, so a `denial_of_service` contract may be confirmed by an *access-control* oracle.
The label-named harness never existed, the lookup found nothing, and the row was silently recorded as
`unverified`. **The two bug classes whose confirmations are least trustworthy could therefore never be
verified at all**, and the failure presented as missing data rather than a defect. Now keyed on the
strategy that actually fired.

### 4.11 The MANDO bridge — `mando_targets.py`

*257 lines · CLI*

Converts MANDO's predictions into a fuzzing work list, optionally runs it, and scores the outcome.

**Inputs.** `<bug>_graph_labels_contract_predictions.json` (contract-level, with `predicted_label`,
`true_label`, `confidence_buggy`) and `<bug>_node_lines.txt` (node-level: `source_file`, `method`,
`lines`, `line_spans`).

The latter is *not* pure JSON — human log lines precede the object — so it is parsed with
`JSONDecoder().raw_decode` from the first `{`. Missing or unparsable line detail is non-fatal, since
the contract-level prediction alone is sufficient to fuzz.

**Label discipline, enforced structurally.** The prediction file contains ground truth alongside
predictions. Selecting targets using `true_label` would mean using the answer to ask the question, and
every downstream number would be meaningless. The two are therefore *physically* separated:
`select_targets()` receives a dictionary from which `true_label` has been stripped and **cannot read it
even by mistake**; only `score()` may, and only after fuzzing. This is enforced in code rather than by
convention because convention is not a safeguard.

```bash
python mando_targets.py --bug reentrancy --fuzzable-only               # inspect work list
python mando_targets.py --bug reentrancy --fuzzable-only --run \
       --model claude-sonnet-5 --out run.json                          # fuzz and score
```

### 4.12 Benchmarks — `simple_bench.py`, `floor_sweep.py`

*154 and 177 lines · CLI*

`simple_bench.py` drives `fuzz.py` across the inline corpus, N files per bug type.
**`--annotated-only` restricts to contracts with genuine line-level ground truth** and should be used
for any headline claim (§3.2).

```bash
python simple_bench.py --annotated-only --per-type 6 --seed 7 \
       --model claude-sonnet-5 --out bench
```

`floor_sweep.py` measures real-world deployability with **no API cost**: clone, install, locate the
repository test whose `setUp()` reaches the target, write a minimal inheriting invariant, `forge test`.
It answers "could we fuzz this at all?" separately from "did we find the bug?"

---

## 5. The negative control

The single most important mechanism in this system, and the reason its numbers can be trusted.

### 5.1 Why the fuzzer cannot be trusted directly

Echidna never lies. `CONFIRMED` means exactly one thing, and it is true: *a call sequence was found that
makes assertion X fail.*

The problem is that **we wrote assertion X** — or rather, a language model did. The fuzzer faithfully
breaks whatever property it is given. If the property is wrong, breaking it says nothing about the
vulnerability. `roulette.sol` is the clean example from §1.2: Echidna performed perfectly and the
result was meaningless.

The negative control is therefore **not a test of the contract. It is a test of the test.**

### 5.2 Why it cannot be done statically

Whether an assertion encodes the right property cannot be determined by inspection. "Would this fire on
correct code?" is only answerable by *having* correct code and running it. Producing correct code
requires understanding the bug — hence the generated fixed twin, and hence the API cost. Roughly one
call per confirmation, ≈7 ¢.

### 5.3 Evidence that it works

In §7.5 the negative control and ground truth were both available for five contracts. The negative
control, **which never sees `true_label`**, agreed with ground truth on **all four confirmations** —
including correctly rejecting a confirmation on a contract that was genuinely clean. This is a small
sample and is offered as corroboration, not proof.

### 5.4 What it does *not* establish

A sound oracle proves that *some* property distinguishes the original contract from the fixed one. It
does **not** prove that property corresponds to the bug class on the label. In §7.4 a contract labelled
`denial_of_service` was confirmed, soundly, by an *access-control* oracle. The verdict "verified" means
**there is a real, exploitable defect here**, not **the labelled bug is real**. This distinction is
currently not surfaced in output and is the most significant open defect (§8.3).

---

## 6. Evaluation method

**Corpus.** The 128 annotated contracts of §3.2, sampled per bug type with a fixed seed.

**Sampling.** `simple_bench.py --seed N` shuffles deterministically per bug type. This must use
`zlib.crc32` and not Python's `hash()` — see §8.1.

**Metrics.**

- *Verified detection*: verified confirmations ÷ contracts attempted. The headline.
- *Raw confirmations*: before the gate. Reported only alongside the verified figure, never alone.
- *Soundness rate*: verified ÷ raw confirmations — how much of the raw signal survives.
- *Deployability*: compiled **and** deployed ÷ attempted. A harness that does not deploy yields "no
  bug", indistinguishable from a genuine negative.

**Model.** `claude-sonnet-5` via the OpenAI-compatible endpoint, so existing client code is unchanged.
Earlier work used `gpt-4o`; the two are **not** compared in this report, for reasons given in §8.2.

---

## 7. Results

All figures re-derived from raw result files for this report.

### 7.1 Cost

| measure | value |
|---|---|
| API calls per contract (first-attempt success) | 1 |
| tokens per call | 5,181 in / 3,770 out |
| **cost per contract** | **≈ 7.2 ¢** |
| 23-contract benchmark | ≈ $1.70 |
| with verification | ≈ $2.60 |

Worst case, with four repair attempts, ≈29 ¢. **Cost is not a constraint on this pipeline**, which
matters for the design: expensive-but-sound mechanisms such as the negative control and best-of-N are
affordable.

### 7.2 Main benchmark — 23 annotated ground-truth contracts

| | raw confirmations | verified | unsound | unverified | compiled + deployed |
|---|---|---|---|---|---|
| claude-sonnet-5 | 13 | **8** | 4 | 1 | **21 / 23 (91%)** |

**Verified detection: 8 / 23 = 35%.** Soundness rate 8/13 = 62% — **38% of raw confirmations were
false**.

Per bug class:

| bug class | verified | unsound |
|---|---|---|
| access_control | 4 | 0 |
| reentrancy | 2 | 0 |
| arithmetic | 2 (+1 undetermined) | 0 |
| **time_manipulation** | **0** | **4** |

Every false positive fell in one class. On the three classes the current oracle form can express:
**8 verified / 18 contracts = 44% detection with zero false positives.**

### 7.3 The `time_manipulation` failure

All four rejected oracles share one shape — asserting that an outcome *never occurs*:

| contract | oracle | why it cannot discriminate |
|---|---|---|
| `roulette.sol` | `assert(won == 0)` | a fixed roulette still has winners |
| `ether_lotto.sol` | `assert(won == 0)` | the lottery still pays out |
| `lottopollo.sol` | `assert(won == 0)` | as above |
| `timed_crowdsale.sol` | `assert(!finished)` | a fixed sale still finishes |

Inspection of the rejected pairs shows the generated **fixes were correct** — each replaced
`block.timestamp` with `block.number` or `blockhash(block.number - 1)`, the standard remediation. The
defect is in the *oracles*: winning and finishing are the contracts' intended behaviour, and the
vulnerability is that a miner can **force** the outcome, not that it occurs.

An independent seven-type run (§7.4) reproduced this: two further `time_manipulation` confirmations,
both rejected. **Six unsound confirmations in this class across two independent runs.**

**A hypothesis stated earlier in this work — that the property is structurally inexpressible as a
single assertion — is not supported and has been withdrawn.** Our own data contradicts it:
`ether_lotto.sol` verified successfully under an earlier model. What is evidenced is the failure mode
above, not a proof of impossibility. Settling it requires per-attempt oracle capture, which
`diag_capture.py` provides and which has not yet been run.

### 7.4 Seven-type run from the integrated repository

14 contracts, two randomly drawn per bug type, 65 minutes.

| bug type | contract | raw | negative control |
|---|---|---|---|
| access_control | `0x1a1759d9…` | STATIC_ONLY | — |
| access_control | `buggy_30.sol` | CONFIRMED | **verified** |
| arithmetic | `0x831b1cf1…` | STATIC_ONLY | — |
| arithmetic | `0x676abde4…` | STATIC_ONLY | — |
| reentrancy | `0xa3cd2dd8…` | STATIC_ONLY | — |
| reentrancy | `0xbaf51e76…` | CONFIRMED | **verified** |
| time_manipulation | `buggy_3.sol` | CONFIRMED | unsound |
| time_manipulation | `roulette.sol` | CONFIRMED | unsound |
| unchecked_low_level | `buggy_30.sol` | STATIC_ONLY | — |
| unchecked_low_level | `0x787f552b…` | NOT_FUZZABLE | — |
| denial_of_service | `buggy_16.sol` | CONFIRMED | **verified** |
| denial_of_service | `buggy_48.sol` | CONFIRMED | unverified |
| front_running | `buggy_2.sol` | TIMEOUT | — |
| front_running | `0x25e9efe2…` | STATIC_ONLY | — |

**13 of 13 compilable contracts deployed and ran.** 6 raw confirmations → **3 verified, 2 unsound, 1
unknown.**

**The wrong-bug-class finding.** ItyFuzz fired three times and in *every* case it was its **reentrancy**
detector — on a `time_manipulation` contract and two `denial_of_service` contracts. ItyFuzz has no
timestamp or DoS detector. Likewise `buggy_16.sol` is labelled `denial_of_service` but was confirmed by
an access-control oracle.

The system found real defects. It did not find *the labelled* defects, and **nothing in the output
distinguishes the two cases**. See §8.3.

The two bug classes with no oracle strategy consumed the most time (440–680 s each, one 900 s timeout)
and produced the least trustworthy signal.

### 7.5 The MANDO bridge — two-stage confirmation

Five contracts MANDO flagged as buggy:

| contract | ground truth | fuzzer | negative control |
|---|---|---|---|
| `0x6805661283…` | **clean** | CONFIRM | **unsound** |
| `buggy_24.sol` | buggy | CONFIRM | verified |
| `buggy_49.sol` | buggy | CONFIRM | verified |
| `0x67793426…` | **clean** | no bug | — |
| `buggy_2.sol` | buggy | CONFIRM | verified |

**MANDO alone: 60% precision (3/5). After dynamic confirmation: 3/3.** Both false flags were eliminated
by different mechanisms — one the fuzzer simply failed to confirm; the other it *did* confirm, and the
negative control rejected it.

**This validates the mechanism, not the effectiveness.** n = 5; the entire precision improvement is one
contract; and three of the four verified contracts are `buggy_N` SolidiFI files — synthetic, uniformly
injected bugs, substantially easier than mainnet-scraped code. The one scraped confirmation was the
false positive.

Work-list scale: MANDO flags **75 reentrancy** and **67 access_control** contracts, **100% of which are
present in the fuzzer's corpus** and immediately fuzzable.

### 7.6 Where the misses come from — the central diagnostic

Ten contracts with verified bugs that the fuzzer missed, instrumented for coverage:

| contract | coverage | reached the annotated line? | diagnosis |
|---|---|---|---|
| `0xf015c356…` | 93.0% | yes | property |
| `0x7a8721a9…` | 86.0% | yes | property |
| `reentrancy_cross_function.sol` | 87.0% | yes | property |
| `0xaae1f51c…` | 91.7% | yes | property |
| `wallet_04_confused_sign.sol` | 68.8% | yes | property |
| `mycontract.sol` | 83.3% | yes | property |
| `incorrect_constructor_name1.sol` | 95.5% | yes | property |
| `wallet_02_refund_nosub.sol` | 76.7% | yes | property |
| `integer_overflow_1.sol` | 100.0% | yes | property |
| `BECToken.sol` | 15.2% | **no** | reachability |

**In 9 of 10 cases the fuzzer executed the exact vulnerable line — repeatedly — and reported nothing.**

This refutes the intuitive assumption. The search is not the bottleneck: longer budgets, better
seeding, and smarter exploration cannot help, because the fuzzer already arrives. **Oracle quality is
the entire bottleneck.** It explains why changing the generation model moved the numbers, and why the
`time_manipulation` failures are property errors rather than search failures.

### 7.7 Real-world deployability

An 80-finding sweep: 16 `BASE_DEPLOYS`, 7 `BASE_FAIL`, 5 `NOT_FUZZABLE`, 52 `NOT_RUN`.

Of the 28 findings actually attempted, **16 (57%) reached a deployable state**. The large `NOT_RUN`
fraction reflects clone and dependency failures rather than pipeline capability, and this figure should
be re-measured — the definition of `BASE_DEPLOYS` changed when the inherited-test defect of §4.8 was
fixed, so pre- and post-fix numbers must not be mixed.

---

## 8. What did not work, and what we got wrong

A report showing only successes is not evidence. This section is deliberately as detailed as §7.

### 8.1 Retrieval-augmented generation — implemented twice, no benefit twice

**Attempt 1** retrieved a previously *verified* oracle and offered it as a reference, following the
PropertyGPT recipe. Corpus: Trail of Bits' `crytic-properties` plus our own verified oracles, embedded
with `text-embedding-3-small`, cosine gate 0.45.

Result on six in-corpus findings, both arms: **0 verified in either arm, and one regression.**
Finding `64874_CLOB` went `CONFIRMED → STATIC_ONLY`: it was handed a different order-book bug's
back-pointer oracle as its reference, and the reference *anchored* the model to the wrong property. All
three retrieval-augmented attempts failed where the single unaugmented attempt had succeeded —
systematic, not noise.

**The lesson: text cosine similarity is not property similarity.** A perfect self-match helps; a
topically-related but structurally different reference (0.45–0.58) does not transfer and can actively
mislead.

**Attempt 2** used a teammate's audit-finding retrieval service over six Solodit repositories, on the
inline path. Three genuine retrieval defects were found and fixed along the way — query dilution,
global truncation discarding relevance ranking, and boilerplate chunks crowding the results — which
unlocked roughly 890 previously unreachable chunks. Measured A/B across the annotated corpus: **no
significant benefit.**

**Disposition.** Retrieval is disabled by default (`MANDO_RAG=1` to enable) rather than deleted, so the
negative result stays inspectable. Full record in the supplementary document `RAG_INTEGRATION_REPORT.md` (not included here). Two alternatives with
better published evidence remain untried: version-conditioned prompting (a `solc` version cheat-sheet;
49.6% of Solidity compile errors are version or type-system issues) and richer repository context.

### 8.2 A comparison that had to be retracted

An earlier draft reported "8 verified with Claude versus 6 with gpt-4o" as a model improvement. **This
was withdrawn.** The three benchmark runs did not use the same contracts: the sampler used Python's
`hash()`, which is randomised per process by `PYTHONHASHSEED`, so the *same* `--seed` produced a
*different* sample on every invocation. Overlap between the arms is 11/23 and 12/23.

On the shared subsets the comparisons **contradict each other** — gpt-4o 3 vs Claude 2 on one, 0 vs 5 on
the other. At n ≈ 11, sample variance dominates entirely.

The sampler now uses `zlib.crc32`, which is stable across processes. Settling the comparison requires
re-running gpt-4o on the identical seeded sample, which is blocked on quota. **This report therefore
makes no cross-model claim**, and the 91% compile-and-deploy rate of §7.2 is quoted only as a
within-run figure.

While preparing this report a further error in the earlier draft surfaced: gpt-4o's raw confirmation
count was stated as 15; the raw data gives **10**. Every figure here was re-derived from result files
rather than copied forward, and that is why.

### 8.3 Wrong-bug-class reporting — open defect

Described in §5.4 and §7.4. A confirmation currently reports *that* a defect was confirmed, never
*which*. A reentrancy detector firing on a `denial_of_service` contract is indistinguishable in the
output from a correct detection. Every per-class figure in this report is therefore an **upper bound**.

The fix is not difficult — the confirming detector and oracle strategy are both known at verdict time —
but it is not yet implemented.

### 8.4 Failures that render as successes

The most dangerous defect class encountered, three instances:

1. `--model` reached the real-world path but not the inline one. Inline runs used a stale default,
   returned HTTP 404 — and printed `yes BUG FOUND` from the ItyFuzz stage that *had* run.
2. `simple_bench.py` had no `--model` flag at all; the benchmark silently used a different model than
   requested.
3. `verify_confirms.py` defaults its model independently of the run being verified. Verifying a Claude
   run without the flag would exhaust a different provider's quota and report a clean "0 verified".

In each case the failure was silent or actively misleading. **A crashed stage must never render as a
passing verdict**, and the verdict taxonomy does not currently distinguish "ran and found nothing" from
"did not run".

### 8.5 The three levers — no measurable improvement

Constructor precondition assertions (so a setup achieving nothing fails loudly rather than reporting
"no bug"), an exploitability pre-filter, and boundary-value seeding for arithmetic were implemented
together. The run scored **5 verified against 6 in the preceding baseline** — but the samples differ
(§8.2), so the honest statement is that **no improvement was demonstrated, and no regression was
either.**

The pre-filter additionally produced the false negative of §4.4.

### 8.6 Fine-tuning — deprioritised on the evidence

A literature review found fine-tuning open models for specification generation is not a demonstrated
win over a strong general model: FLAMES reports 44.5% match and 20.4% mitigation; generic test-generation
fine-tuning has been measured to *hurt* correctness; and "small fine-tuned model beats general model"
claims did not survive scrutiny. Local hardware (Tesla T4, sm75, 15 GB, no bf16, no FlashAttention-2)
independently forecloses most options. Verified oracles are more valuable as a retrieval corpus than as
training rows — though §8.1 tempers even that.

---

## 9. Reproduction

**Toolchain** (on `PATH`): `echidna`, `forge`/`cast`, `ityfuzz`, `solc` + `solc-select`,
`crytic-compile`.

**Credentials**: `OPENAI_API_KEY`. For Claude, additionally
`OPENAI_BASE_URL=https://api.anthropic.com/v1/` and `--model claude-sonnet-5`.

```bash
python config.py        # verify path resolution before anything else
```

**One contract**
```bash
python fuzz.py Contract.sol --vuln-type reentrancy --model claude-sonnet-5
```

**The headline benchmark**
```bash
python simple_bench.py --annotated-only --per-type 6 --seed 7 \
       --model claude-sonnet-5 --out bench
python verify_confirms.py bench.json --model claude-sonnet-5 --out verified
```

**Two-stage MANDO run**
```bash
python mando_targets.py --bug reentrancy --fuzzable-only --run \
       --model claude-sonnet-5 --out run.json
```

`--annotated-only` and the `verify_confirms.py` step are both mandatory for any reportable number.

---

## 10. Limitations

1. **Small samples.** 23 annotated contracts for the main benchmark, 5 for the bridge, 10 for the
   coverage diagnostic. No rate here has a meaningful confidence interval.
2. **Synthetic bias.** Most verified confirmations are `buggy_N` SolidiFI contracts — uniformly
   injected, materially easier than mainnet-scraped code. Only one scraped contract verified in each
   of the two most recent runs.
3. **No novel vulnerability has been discovered.** Every confirmation reproduces a known bug. This is a
   *confirmation* system, not a discovery system, and it has not been evaluated as the latter.
4. **Bug class is unverified** (§8.3). Per-class figures are upper bounds.
5. **Non-determinism.** The same contract can yield `CONFIRMED` on one run and `STATIC_ONLY` on the
   next — observed directly during this work. Single-contract results are not evidence.
6. **Two bug classes are out of scope**: `front_running` and `denial_of_service` have no oracle
   strategy; in all-strategies mode they cost the most and yield the least.
7. **The real-world path is thinly evidenced**: two verified confirmations in total, and the
   deployability figure needs re-measuring after the §4.8 fix.
8. **A single generation model** was used for all reported figures.

---

## 11. Future work

**Immediate.**

1. **Fix suggestions from the negative control.** `make_safe_variant` already generates a fixed twin,
   uses it once, and discards it. A `verified` verdict means the harness *fails on the original and
   passes on the fix* — that is **machine-checked remediation**, not an unvalidated suggestion, and it
   is currently thrown away. Emit it as a diff. Only `verified` fixes carry evidence; `unsound` proves
   nothing about the fix. This completes detect → confirm → remediate.
2. **Report the bug class** with every confirmation (§8.3).
3. **Make the negative control unconditional** in the inline path (§4.4).
4. **Distinguish "stage crashed" from "stage ran and found nothing"** in the verdict taxonomy (§8.4).

**Research.**

5. **Oracle quality is the entire bottleneck** (§7.6). Everything else is secondary. Version-conditioned
   prompting and richer repository context are the two untried levers with published support.
6. **Settle `time_manipulation`** with `diag_capture.py` rather than the withdrawn hypothesis.
7. **Re-validate `exploitability_check`**, which has a proven false negative (§4.4).
8. **Scale the bridge** to all 75 reentrancy and 67 access-control flagged contracts (≈$10, hours).
9. **A clean cross-model comparison** on an identical seeded sample (§8.2).

---

## 12. Conclusion

The system does what it was built to do. On contracts with genuine ground truth it confirms roughly a
third of real vulnerabilities, and — critically — **the confirmations it reports survive an independent
soundness check**. On the two-stage task it eliminated both of MANDO's false flags in a small trial,
and the negative control agreed with ground truth on every confirmation where both were available.

The two findings most worth carrying forward are negative ones. First, **the bottleneck is property
expression, not fuzzer reach**: the fuzzer stands on the vulnerable line in 9 of 10 misses. Second,
**raw confirmations cannot be trusted** — 38% of them were provably false in the main benchmark, and
without the negative control this system would report roughly one and a half times as many bugs as it
can actually justify.

The honest summary is a pipeline that is **precise but incomplete**, whose remaining error is
concentrated in one diagnosed class, and whose most valuable component is the one that throws results
away.

---

## 13. References

> **VERIFY BEFORE SUBMISSION.** The works below are named in this report and are real, but the
> bibliographic details were written from memory and have **not** been checked against the published
> record. Authors, venues, years and page numbers must be confirmed — and the quantitative claims
> marked (†) re-checked at source — before this document is submitted. Do not submit this section
> as-is.

**Systems this work builds on**

- **MANDO** — heterogeneous graph embeddings for fine-grained smart-contract vulnerability detection.
  The static detector whose predictions this work confirms. *(Verify: authors, venue, year.)*
- **Echidna** — property-based fuzzer for Ethereum smart contracts, Trail of Bits. Used as the
  primary oracle-driven fuzzer. *(Verify: ISSTA paper details.)*
- **ItyFuzz** — snapshot-based smart-contract fuzzer with built-in vulnerability detectors. Used for
  oracle-free generic detection. *(Verify: ISSTA paper details.)*
- **Foundry** (`forge`) — Solidity testing and fuzzing toolchain. Provides the real-world execution
  environment and stateful invariant testing.
- **SmartBugs** — curated vulnerability dataset and analysis framework. Source of the 128 contracts
  carrying line-level ground-truth annotations (§3.2).
- **`crytic-properties`** — Trail of Bits' reusable property library for ERC20/721/4626 and
  arithmetic. Considered as a retrieval corpus in §8.1.

**Work referenced in the discussion**

- **SmartInv** — invariant inference for smart contracts using multimodal learning. Cited in §8.6 as
  context for LLM-based specification generation.
- **Trace2Inv** — invariant inference from execution traces. Cited as a non-LLM alternative.
- **PropertyGPT** — retrieval-augmented property generation for smart-contract verification. **The
  approach attempted and measured in §8.1**; our negative result concerns this recipe applied to our
  setting, and should not be read as a refutation of the original work, which evaluates a different
  pipeline.
- **FLAMES** (†) — fine-tuning for specification/mitigation generation. §8.6 cites 44.5% match and
  20.4% mitigation. **These figures came from a literature review conducted during this project and
  must be re-verified at source before quoting.**
- **SolContractEval** (†) — Solidity code-generation benchmark. §8.1 cites the finding that 49.6% of
  Solidity compile errors are version or type-system related, and per-model `pass@1` / `compile@1`
  figures. **Re-verify before quoting.**

**Note on the two (†) items.** Both are used in this report only to justify a *decision* — to
deprioritise fine-tuning, and to identify version-conditioned prompting as a promising untried lever.
Neither underpins any measured result reported here. If a figure proves wrong, the corresponding
decision may need revisiting, but no result in §7 depends on it.

---

## Appendix A. Supplementary material (not included in this document)

The report cites the following, which live alongside the code rather than in this document:

| document | contains |
|---|---|
| `RAG_INTEGRATION_REPORT.md` | full record of both retrieval attempts, the five defects found, and the A/B methodology |
| `ORACLE_BUILD_NOTES.md` | running development notes: per-finding build log for the real-world path |
| `README.md` | component quick reference: per-file purpose, usage, verdict taxonomy |
| `bench_claude.json` / `verified_claude.json` | raw and verified results for the §7.2 benchmark |
| `diag_missed.json` | per-contract coverage data for the §7.6 diagnostic |
| `origin_smoke.json` / `verified_origin_smoke.json` | raw and verified results for the §7.4 seven-type run |
| `mando_run_reentrancy.json` / `verified_mando_run.json` | the §7.5 two-stage bridge results |

Every quantitative claim in §7 is re-derivable from these files.

---

*Code: `harness/fuzzing/` — 5,073 lines across 14 modules. Supporting records:
`RAG_INTEGRATION_REPORT.md`, `ORACLE_BUILD_NOTES.md`, `README.md`. Result data:
`bench_*.json`, `verified_*.json`, `diag_missed.json`, `origin_smoke.json`, `mando_run_*.json`.*
