## Appendix B. Component reference and usage

The system is 5,073 lines across 14 modules in `harness/fuzzing/`. This appendix documents what each
module does and how to run it. Modules are listed in execution order; the pipeline diagram in §3 shows
how they connect.

### B.1 Setup

**External tools**, all required on `PATH`:

| tool | used for |
|---|---|
| `echidna` | property-based fuzzing (both paths) |
| `forge`, `cast` (Foundry) | real-world execution, invariant testing |
| `ityfuzz` | oracle-free generic detectors |
| `solc`, `solc-select` | per-contract compiler version selection |
| `crytic-compile` | Echidna's compilation backend |

**Credentials.** `OPENAI_API_KEY`. For Claude, additionally set
`OPENAI_BASE_URL=https://api.anthropic.com/v1/` and pass `--model claude-sonnet-5`.

**Paths.** All resolve automatically from the module's own location. Override only if needed:

| variable | overrides |
|---|---|
| `MANDO_REPO_ROOT` | repository root |
| `MANDO_DATA` | contract corpus |
| `MANDO_FINDINGS` | Solodit findings directory |
| `MANDO_CLONE_ROOT` | scratch space for cloned repositories |
| `ECHIDNA_BIN` | Echidna binary (otherwise taken from `PATH`) |

Verify before anything else — this prints what resolved and flags missing paths:

```bash
python config.py
```

### B.2 Entry point

**`fuzz.py`** (366 lines) — the router, and the only entry point most users need. `detect_sol()`
classifies the input by *invoking the compiler* rather than guessing: a file that compiles standalone
is `SELF_CONTAINED`, one whose imports cannot be resolved is `NEEDS_REPO`. This runs before any model
call, so unusable inputs cost nothing.

```bash
# standalone contract
python fuzz.py Contract.sol --vuln-type reentrancy --model claude-sonnet-5

# audit finding against a real repository
python fuzz.py finding_64841.json --model claude-sonnet-5 --budget 60
```

| flag | effect |
|---|---|
| `--vuln-type` | bug class; selects the test strategy. Omitting it tries all five (~5x cost) |
| `--budget` | ItyFuzz seconds per contract |
| `--model` | generation model |
| `--best-of N` | generate N candidate tests, keep the first that verifies (default 3) |
| `--report FILE` | write a machine-readable verdict |
| `--no-oracle`, `--no-rag`, `--no-plan` | ablation switches |

**`config.py`** (104 lines) — path resolution, described in B.1. Library only, but runnable as a
diagnostic.

### B.3 Path A — standalone contracts

**`run_ityfuzz_inline.py`** (170 lines) — ItyFuzz's built-in detectors. No model, no cost, no test to
write, and therefore not subject to test-quality error. Returns `BUG_FOUND` (with detector names),
`FUZZED`, or `NOTHING_TO_FUZZ`. Its coverage is narrow — reentrancy and self-destruct — so read the
detector name, not just the verdict (§4.4 of the main report explains why this matters).

**`agent.py`** (1,385 lines, 44 functions) — test generation; the largest and most consequential
module.

- *Prompt.* Shared rules + a per-bug strategy from the `STRATEGIES` registry + a worked example from
  `exemplars/`. **The exemplars are required, not decorative**: without them the prompt degrades to a
  placeholder and quality collapses.
- *Assembly.* The generated test is pasted into a copy of the contract rather than importing it,
  because `crytic-compile` mishandles relative imports here. `assemble()` strips any pragma or SPDX
  line the model emits, since two pragmas in one file will not compile.
- *Pragma relaxation.* `relax_pragma()` widens an exact version pin to a caret range **in the combined
  copy only, never the dataset**. Echidna requires >= 0.4.25 and many corpus contracts pin below it.
  It only ever relaxes, and never crosses a minor version line.
- *Three soundness gates.* A **hollow check** rejects a test that asserts nothing meaningful. An
  **unfalsifiable check** rejects e.g. a reentrancy drain test where no third party ever funds the
  victim, so the drain always moves zero. An **exploitability check** flags contracts where the bug
  cannot be triggered in isolation — **this one has a proven false negative and must never be used to
  skip work** (§5 of the main report).
- *Repair loop.* Up to `--max-repairs` (default 3) retries feed compiler errors and revert traces back
  to the model, escalating temperature.
- *`make_safe_variant()`* generates the fixed twin: standard mitigation applied, every name and
  signature unchanged so the existing test still compiles. Cached at
  `generated/.safe_<contract>__<bug>.sol`. *`negative_control()`* runs the test against it.

**Known defect.** The inline path applies the gate *conditionally* — confirmations reached by a
multi-call sequence are accepted as "trusted" without it. This heuristic is empirically wrong: all 13
raw confirmations in the main benchmark passed it, and forcing the gate found 4 false. Always run
`verify_confirms.py` (B.5).

```bash
python agent.py --targets targets.json --model claude-sonnet-5 --max-repairs 3
```

**`fuzz_dataset.py`** (242 lines) — drives `agent.py` over one or more contracts, then Echidna.
Handles per-contract `solc` selection and harness caching.

**`run_echidna.py`** (187 lines) — runs Echidna and classifies the result. Echidna's `--format json`
emits blank-named placeholder entries and is unusable, so `--format text` is parsed instead:

| Echidna output | verdict |
|---|---|
| `Test <fn>() falsified!` | `CONFIRMED` |
| `Test limit reached` / `: passing` / `passed!` | `STATIC_ONLY` |
| neither (deploy revert, compile error) | `ERROR` |

Two harness requirements learned the hard way: the constructor **must be `payable`** (the config funds
it 5 ETH; a non-payable constructor reverts on deployment), and for access-control bugs the target
must be deployed **via a helper contract**, so the privileged role belongs to the helper and the test
contract acts as an unprivileged attacker.

### B.4 Path B — real-world audit findings

**`fuzz_finding.py`** (228 lines) — clones the audited repository at the finding's commit, initialises
submodules, installs dependencies. Uses `git submodule update --init --force --recursive`; without
`--force`, a previously interrupted clone leaves a state that silently breaks compilation later and
presents as an inexplicable build failure.

**`fuzz_foundry.py`** (1,311 lines, 36 functions) — generates a Foundry test from the finding text.

- *Deployment by inheritance*, the key idea of this path: the generated test **inherits the audited
  project's own test contract** and reuses its `setUp()`, so proxies, roles, funding and oracles come
  for free.
- *Supporting extraction*: `_role_map` finds privileged addresses; `_contract_sources_deep` and
  `_role_defs` surface relevant definitions; `_relevant_test_idiom` supplies examples of the project's
  own conventions; `_SYS_PLAN` implements plan-first prompting.
- *Patch-based negative control*: the fix is applied as a search-and-replace patch (`_apply_patch`),
  not a whole-file rewrite, because full regeneration truncated on contracts of ~1,000 lines — so
  confirmations on exactly the largest targets could never be verified.
- *`declared_tests` + `--match-test`*: because the generated test inherits the repository's test
  contract, it inherits *its* tests too, and a pre-existing failure in the project's own suite would
  otherwise be read as our confirmation. Only functions we generated are executed. The match
  expression must be `^(name1|name2)\(` — `forge` matches the full signature, so an anchored bare name
  silently matches nothing and the run executes zero tests.

**`run_ityfuzz.py`** (168 lines), **`run_echidna_foundry.py`** (218 lines) — the two fuzzers against a
cloned Foundry project.

### B.5 Verification

**`verify_confirms.py`** (106 lines) — the soundness gate, and the most important module in the
system. Forces the negative control on **every** confirmation, closing the conditional-trust hole in
B.3.

```bash
python verify_confirms.py bench.json --model claude-sonnet-5 --out verified.json
```

**Pass the same `--model` as the run being verified.** It defaults independently, so verifying a
Claude run without the flag calls a different provider for every fix; if that provider's quota is
exhausted, every row returns `unverified` and the output reads as a clean "0 verified" attributable to
entirely the wrong cause.

Since commit `a407bd1` the fixed twin is looked up by *the strategy that actually fired*, not the
corpus label — see §5 of the main report for why that distinction made two bug classes permanently
unverifiable.

### B.6 The MANDO bridge

**`mando_targets.py`** (257 lines) — converts MANDO's predictions into a work list, optionally runs it,
and scores the outcome.

Reads `<bug>_graph_labels_contract_predictions.json` (contract-level) and `<bug>_node_lines.txt`
(node-level: file, method, lines). The latter is **not** pure JSON — log lines precede the object — so
it is parsed with `JSONDecoder().raw_decode` from the first `{`.

**Label discipline is enforced structurally**: `select_targets()` receives a dictionary with
`true_label` stripped out and cannot read ground truth even by mistake; only `score()` may, and only
after fuzzing.

```bash
python mando_targets.py --bug reentrancy --fuzzable-only            # inspect the work list
python mando_targets.py --bug reentrancy --fuzzable-only --run \
       --model claude-sonnet-5 --out run.json                       # fuzz and score
```

### B.7 Benchmarks

**`simple_bench.py`** (154 lines) — drives `fuzz.py` across the corpus, N contracts per bug type.
**`--annotated-only` restricts to contracts with genuine line-level ground truth and must be used for
any reportable number** (§2 of the main report).

**`floor_sweep.py`** (177 lines) — measures real-world deployability with no model cost: clone,
install, locate the repository test whose `setUp()` reaches the target, write a minimal inheriting
invariant, `forge test`. Answers "could we fuzz this at all?" separately from "did we find the bug?"

### B.8 Verdicts

| verdict | meaning |
|---|---|
| `CONFIRMED` | a test broke — **not reportable until the negative control has run** |
| `STATIC_ONLY` | the test ran and held. Nothing to do with static analysis: it means only the *static label* claims a bug here. "Unconfirmed" would be the honest name |
| `ERROR` | compiled but did not deploy |
| `HARNESS_FAILED` | did not compile |
| `NOT_FUZZABLE` | not standalone; needs the real-world path |
| `BASE_DEPLOYS` | (real-world) the repository's own fixture reaches the target |
| `DEPLOYED_NO_ORACLE` | deployed, but no property could be expressed |

### B.9 Reproducing the reported results

```bash
python config.py                      # confirm paths resolve

# main benchmark (§4.1) -- the --annotated-only flag is mandatory
python simple_bench.py --annotated-only --per-type 6 --seed 7 \
       --model claude-sonnet-5 --out bench
python verify_confirms.py bench.json --model claude-sonnet-5 --out verified

# two-stage MANDO run (§4.5)
python mando_targets.py --bug reentrancy --fuzzable-only --run \
       --model claude-sonnet-5 --out run.json

# real-world deployability (§4.7), no model cost
python floor_sweep.py --per-repo 2
```

**Both `--annotated-only` and the `verify_confirms.py` step are required for any number that leaves
this repository.** Omitting the first measures agreement with a static analyser rather than
correctness; omitting the second reports roughly one and a half times as many bugs as the evidence
supports.
