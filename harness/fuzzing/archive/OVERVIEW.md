# Fuzzing component — consolidated overview & state

*Single source of truth for the `harness/fuzzing/` module: what it does, what was built, current
results, how to run it, and what's next. Detailed per-track write-ups are linked at the end.*

---

## 1. What this is

Given a Solidity contract (or a Solodit audit finding), automatically **generate a harness /
deployment and fuzz it to try to confirm a bug**. Two input shapes, three fuzzers:

- **Inline path** — a *self-contained* `.sol` (no imports). Generate an Echidna assertion harness (LLM),
  compile, fuzz. Works well.
- **Real-world path** — a *multi-file* Solodit finding (contract from an audit repo). Clone the repo,
  install deps, **reuse the repo's own Foundry `setUp()` to deploy**, then fuzz with Foundry and/or
  ItyFuzz. This is where the hard problems live.

It is **MANDO-free** (stdlib + openai + the fuzzer binaries).

## 2. The three fuzzers (and when each is used)

| fuzzer | binary | role | verdict |
|---|---|---|---|
| **Echidna** | `/data/marcusliow/tools/echidna/echidna` | inline path (legacy real-world) | weakest on real-world — its EVM rejects the cheatcodes real `setUp()`s use |
| **Foundry** (`forge test`) | `~/.foundry/bin/forge` | **real-world deployment layer** — reuses repo `setUp()` | most **robust** (deploys the most); mutational fuzzer, reaches shallowly |
| **ItyFuzz** | `~/.ityfuzz/bin/ityfuzz` (`fb4e87a`, cmp+dataflow) | **real-world engine** — fuzz from the same `setUp()` | reaches **deepest** (57–92% target cov) but setup mode is more fragile |

**Mental model:** they *stack*, not compete. Foundry gets contracts *running* (deployment); ItyFuzz
reaches *deep code* on the ones that run; Echidna is the inline workhorse. None confirms a *custom*
protocol bug without a bug-specific oracle.

## 3. The files

| file | what it does |
|---|---|
| **`fuzz.py`** | **THE entry point.** Drop a `.sol` (or a finding `.json`); it compiles-to-detect, routes (inline vs real-world), runs the right engines, prints ONE merged verdict. Everything below is an engine it drives. |
| `agent.py` | LLM harness generator (inline + project mode): bug strategies, interface extraction, hollow-gate, coverage-guided repair, soundness gate. `PROMPT_VERSION=v7`. |
| `run_echidna.py` | Run Echidna (assertion mode), classify CONFIRMED/STATIC_ONLY/ERROR, `coverage_pct()`. |
| `fuzz_dataset.py` | Inline **Echidna** engine (and batch/dataset runner): `.sol`/dir → generate + fuzz + report. `--all-strategies`, `--coverage`. |
| `fuzz_finding.py` | Solodit finding → clone repo → `forge build` → project-mode Echidna. (clone-root now `/data/marcusliow/tmp_repos_broad`.) |
| `fuzz_foundry.py` | **Real-world main path.** clone → deps → find repo test `setUp()` → inherit it → Foundry invariant fuzz. Has `ensure_deps`, `ensure_foundry_project`, `find_test_base` (retargeting), `--floor`, `--finding-file`. |
| `run_ityfuzz.py` | Fuzz a finding with **ItyFuzz setup mode** (reuses the located `setUp()`); parses objectives/execs/coverage. |
| `run_echidna_foundry.py` | Fuzz a finding with **Echidna `--test-mode foundry`** (reuses the same located `setUp()`); reports whether hevm can run it + the oracle. |
| `run_ityfuzz_inline.py` | Inline **ItyFuzz** engine: self-contained contract → offline `glob` mode (generic detectors). |
| `archive/` | Not in the pipeline (kept for provenance): superseded plan docs, the deploy-agent experiment, and the dev/benchmark tools `eval_harness_gen.py` (scorecard) + `bench_combined.py` (Foundry-vs-ItyFuzz). |
| `exemplars/`, `demo/`, `echidna_config*.yaml`, `benchmark/` | per-bug examples, demo set, Echidna config (assertion, seed 1), frozen benchmark + scorecards. |

## 4. What was built this session (changelog)

1. **Phase 0 — instrumentation.** `eval_harness_gen.py` + frozen `benchmark/manifest.json` (Tiers S/M/
   labeled/L) + baseline scorecard + a hollow-harness detector. Found+fixed a basename cache collision.
2. **Phase 1 — Track A (prompt engineering).** Interface-in-prompt, hollow gate, type-aware struct
   wrappers, sounder strategy oracles (reentrancy victim-funding; **selfdestruct balance-oracle** after
   discovering Echidna's EVM is EIP-6780; no-invent rule). Kept confirm-rate sound.
3. **Phase 2 — Track C (coverage-guided repair).** Feed uncovered functions back + best-of rollback →
   **inline Tier S coverage 30.9% → 52.2%**, no regression.
4. **Track B — real-world via deployment reuse (`fuzz_foundry.py`).** The key reframe: don't reconstruct
   deployment, **reuse the repo's own test `setUp()`** by inheriting it. Fixes: scrub leftovers,
   next-to-base placement, `forge test --no-match-path script`, dependency auto-install
   (submodules/npm/pnpm/soldeer/forge-clean), `fail_on_revert=false`, retargeting abstract/lib/struct →
   concrete inheritor, foundry.toml synthesis for dapptools repos.
5. **Deploy-agent experiment.** Trace-driven deployment writer for NO_TEST_BASE targets — honest result
   1/9 (build wall dominates); floor-first (inherit nearest system test) is the useful nugget.
6. **ItyFuzz — installed + integrated + benchmarked.** `run_ityfuzz.py` (setup mode) + `bench_combined.py`.

## 5. Current results (the numbers)

**Inline (self-contained `.sol`) — works well.**
- Labeled known-buggy confirm-rate **4/5** (sound), Tier S median coverage **52%**, hollow-rate 0.

**Real-world (Solodit tier_1_complete) — deployment + reachability partly solved, oracle not.**
- **Deploy+fuzz (Foundry): ~35–38%** of arbitrary findings (from ~3% with the old Echidna path). On
  batch_1's 30 distinct targets: Foundry deployed 9/29.
- **Reachability (ItyFuzz): median 57–92% target coverage** on the contracts that deploy — deep, where
  Foundry's mutational fuzzing was shallow (73–86% of calls revert).
- **Confirmed real-world bugs: 0.** No fuzzer confirms a *custom* protocol bug without a bug-specific
  oracle (ItyFuzz's generic detectors don't fire on these; Foundry needs a hand-written invariant).
- The remaining ~62% that don't deploy: not a Foundry project (~21%), target not tested / is a library
  (~32%), or dependency/version build failures (~10%) — mostly structural.

## 6. How to run

```bash
conda activate /data/marcusliow/envs/my_mando
export PATH=~/.ityfuzz/bin:~/.foundry/bin:/data/marcusliow/envs/my_mando/bin:$PATH
export OPENAI_API_KEY=...
cd /data/marcusliow/ge-sc-llm/harness/fuzzing
TC=/data/marcusliow/ge-sc-llm/data_collection/batch_1_extracted_contracts/tier_1_complete

# ── THE ONE COMMAND: drop a target, it routes + fuzzes + prints one verdict ──
python fuzz.py path/to/Contract.sol           # self-contained → inline (ItyFuzz + Echidna)
python fuzz.py "$TC/65015_PSM.json"           # audit finding  → real-world (Foundry + ItyFuzz + Echidna)
python fuzz.py Contract.sol --no-echidna      # inline, free only (skip the LLM/Echidna step)

# ── the engines fuzz.py drives (run directly only if you need to) ──
python run_ityfuzz_inline.py --contract <file.sol>                       # inline ItyFuzz
python fuzz_dataset.py <file-or-dir> --all-strategies --coverage         # inline Echidna (+ batch)
python fuzz_foundry.py --finding-file "$TC/65015_PSM.json" --floor       # real-world deploy check
python run_ityfuzz.py --finding-file "$TC/65015_PSM.json" --budget 240   # real-world ItyFuzz
python run_echidna_foundry.py --finding-file "$TC/65015_PSM.json"        # real-world Echidna
```
Cloned repos are cached in `/data/marcusliow/tmp_repos_broad`.

## 7. The three walls (honest state)
- **Deployment** — *partly solved* (~38%) by reusing the repo's `setUp()`; the rest is structural
  (non-Foundry repos, untested targets).
- **Reachability** — *solved where a contract deploys* by ItyFuzz (57–92% coverage).
- **Oracle** — **unsolved and the binding constraint.** No fuzzer confirms a custom bug without a
  bug-specific property. → **Next lever: an oracle-template library** (parameterised, known-compiling
  invariants: conservation/solvency, role-gated-revert, monotonicity, no-forbidden-state) fed into
  ItyFuzz's setup mode, so its deep reach actually breaks something.

## 8. Detailed docs
- `FUZZERS_EXPLAINED.md` — **plain-language explainer of the three fuzzers (start here).**
- `RESULTS_trackB.md` — real-world deployment-reuse + dependency + retarget/foundry-synth levers (full).
- `RESULTS_ityfuzz.md` — ItyFuzz real-world benchmark + the big 30-target combined test.
- `RESULTS_echidna_foundry.md` — Echidna `--test-mode foundry`: can hevm run the setUps forge/ItyFuzz deploy? (~50%).
- `RESULTS_ityfuzz_inline.md` — ItyFuzz vs Echidna on the simple (self-contained) contracts (union 5/5).
- `benchmark/BASELINE.md`, `benchmark/RESULTS_phase1_2.md` — inline baseline + Track A/C results.
- `archive/` — superseded plan docs (HARNESS_GENERATION_PLAN, ITYFUZZ_PLAN, DEPLOY_AGENT_PLAN,
  PROBLEM_realworld_harness) + the deploy-agent experiment. Kept for provenance.
