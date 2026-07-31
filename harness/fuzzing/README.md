# MANDO-Fuzzer

Second stage of a two-stage vulnerability pipeline. MANDO (the static GNN in this repo) flags a
contract and the lines inside it; this component tries to **confirm that flag dynamically** by
generating an executable oracle and running a fuzzer against it.

A static flag is a claim. This turns claims into evidence — or rejects them.

## The idea in one paragraph

An LLM writes a test (an Echidna harness or a Foundry invariant) that should fail *only* if the
vulnerability is real. Two fuzzers then try to break it. The critical part is the **negative
control**: a confirmation counts only if the test **fails on the buggy code AND passes once the fix
is applied**. Without that gate, roughly a third of confirmations are false — measured, not
estimated. The negative control is the component's main contribution and the reason its numbers can
be trusted.

## Two paths, chosen automatically

`fuzz.py` inspects the input and routes:

| input | path | how the contract gets deployed |
|---|---|---|
| self-contained `.sol` | **inline** | LLM writes a full attack harness; ItyFuzz + Echidna |
| audit finding `.json` | **real-world** | clone repo @ commit, **inherit the repo's own `setUp()`**; Foundry + ItyFuzz + Echidna |

Deployment-by-inheritance is what makes the real-world path viable — reusing the audited repo's own
test fixture (proxies, roles, funding) took deployability from ~3% to ~38%.

## Files

### Entry point
| file | purpose |
|---|---|
| `fuzz.py` | **Start here.** Detects input type, routes to a path, prints the verdict. |
| `config.py` | Every path outside this folder, resolved once: env var → auto-detect → fallback. `REPO_ROOT` derives from this file's location, so a checkout anywhere works unconfigured. |

### Inline path (self-contained contracts)
| file | purpose |
|---|---|
| `agent.py` | Oracle generation. Per-bug strategies, exemplars, compile+runtime repair loop, soundness gates (hollow / unfalsifiable / exploitability), and `make_safe_variant` — the fixed twin the negative control needs. The largest and most important file. |
| `fuzz_dataset.py` | Drives `agent.py` over one or more contracts, then Echidna. |
| `run_echidna.py` | Runs Echidna, classifies output. Note: Echidna's `--format json` is *not* pure JSON — log lines wrap it, so it is parsed with `raw_decode`. |
| `run_ityfuzz_inline.py` | ItyFuzz's built-in detectors (reentrancy, selfdestruct…). No LLM, no cost. |
| `exemplars/*.sol` | **Required.** One worked harness per bug type, injected into every prompt. Without these, generation quality collapses. |
| `echidna_config*.yaml` | Echidna settings; the `_coverage` variant enables coverage output. |

### Real-world path (audit findings)
| file | purpose |
|---|---|
| `fuzz_finding.py` | Clones the repo at the finding's commit, initialises submodules, installs deps. |
| `fuzz_foundry.py` | Generates a Foundry test that inherits the repo's own `setUp()`; plan-first prompting, patch-based negative control, role mapping. |
| `run_echidna_foundry.py` | Echidna against a Foundry project. |
| `run_ityfuzz.py` | ItyFuzz against a cloned project. |

### The bridge (MANDO → fuzzer)
| file | purpose |
|---|---|
| `mando_targets.py` | Turns MANDO's predictions into a fuzzing work list, optionally runs it, and scores the result. **Label discipline is enforced structurally**: `select_targets()` is handed a dict with `true_label` stripped, so ground truth cannot leak into target selection; only `score()` may read it, and only after fuzzing. |

### Measurement
| file | purpose |
|---|---|
| `verify_confirms.py` | **The soundness gate.** Forces the negative control on every confirmation. Any result not passed through this is untrustworthy. |
| `simple_bench.py` | Benchmark driver over the inline corpus. `--annotated-only` restricts to contracts with real line-level ground truth. |
| `floor_sweep.py` | Deployability sweep for the real-world path. No API cost. |

## Requirements

Python deps are the repo's usual environment, plus an LLM key. External tools must be on `PATH`:

```
echidna   forge / cast (Foundry)   ityfuzz   solc + solc-select   crytic-compile
```

Config via env (all optional):
`MANDO_REPO_ROOT`, `MANDO_DATA`, `MANDO_FINDINGS`, `MANDO_CLONE_ROOT`, `ECHIDNA_BIN`.
LLM via `OPENAI_API_KEY`; for Claude set `OPENAI_BASE_URL=https://api.anthropic.com/v1/` and pass
`--model claude-sonnet-5`.

`python config.py` prints what resolved, and flags missing paths.

## Usage

```bash
# one contract
python fuzz.py path/to/Contract.sol --vuln-type reentrancy --model claude-sonnet-5

# what did MANDO flag, and is any of it real?
python mando_targets.py --bug reentrancy --fuzzable-only          # inspect the work list
python mando_targets.py --bug reentrancy --fuzzable-only --run \
       --model claude-sonnet-5 --out run.json                     # fuzz + score

# benchmark on genuine ground truth, then force the soundness gate
python simple_bench.py --annotated-only --per-type 6 --seed 7 \
       --model claude-sonnet-5 --out bench
python verify_confirms.py bench.json --model claude-sonnet-5 --out verified
```

**Always run `verify_confirms.py`** — and pass it the same `--model`, since it defaults to `gpt-4o`
independently of the run it is verifying.

## Verdicts

| verdict | meaning |
|---|---|
| `CONFIRMED` | oracle fired — **still needs the negative control** |
| `STATIC_ONLY` | harness ran, oracle held (no bug found, or oracle too weak) |
| `ERROR` | compiled but did not deploy |
| `HARNESS_FAILED` | did not compile |
| `NOT_FUZZABLE` | not self-contained; needs the real-world path |

## Known limitations

- **`time_manipulation` oracles are unreliable.** The generated oracles tend to assert an outcome
  never occurs (`assert(won == 0)`) when that outcome is the contract's intended behaviour — a
  correctly-fixed lottery still has winners — so they fail on buggy and fixed code alike and the
  negative control rejects them. Under investigation; other bug classes are unaffected.
- **`agent.exploitability_check` has a known false negative** (it called a contract not-exploitable
  that the negative control then proved genuinely buggy). Treat its output as an annotation, never
  as a gate.
- **Oracle generation is not deterministic.** The same contract can yield `CONFIRMED` on one run and
  `STATIC_ONLY` on the next. Judge on benchmarks, never a single contract.
- **Retrieval (RAG) gave no measurable benefit** across two independent attempts and is not included
  here. `rag_client.py` and the write-up live in the development fork.
- **`front_running` and `denial_of_service`** have no oracle strategy and are out of scope.
- Node-level line hints from MANDO over-flag; treat them as hints, not localisation.
