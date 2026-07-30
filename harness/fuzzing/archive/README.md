# Echidna Fuzzing Component (standalone)

> **➡️ Start with [`OVERVIEW.md`](OVERVIEW.md)** — the current consolidated state: all three fuzzers
> (Echidna / Foundry / ItyFuzz), the real-world Solodit path, results, and how to run everything.
> This README covers only the original **inline** Echidna path.

A self-contained module that, given **a Solidity contract + a target vulnerability type**,
generates an Echidna harness, fuzzes it, and validates whether the bug is real.

**It does not depend on MANDO.** Its only external needs are: Python stdlib, the `openai`
package, the `echidna` binary, and `solc-select`. There are **no** imports of MANDO, graphs,
checkpoints, `torch`, `dgl`, or `networkx`.

---

## Files

| File | Role |
|---|---|
| `agent.py` | Generate a bug-aware harness (LLM) + compile/runtime repair + the **soundness gate** |
| `run_echidna.py` | Run Echidna (assertion mode) on a harness and classify the verdict |
| `fuzz_dataset.py` | **Location-driven entry point** — point it at a file/folder, get a report |
| `exemplars/` | Per-bug example harnesses shown to the LLM |
| `echidna_config.yaml` | Echidna settings (funding, test limit, seed) — owned by the component |
| `generated/` | Output: generated harnesses + `.meta.json` (created on first run) |

## Quickstart

```bash
source /data/chenzhi/miniconda3/etc/profile.d/conda.sh
conda activate /data/marcusliow/envs/my_mando
export OPENAI_API_KEY=sk-...
cd /data/marcusliow/ge-sc-llm/harness/fuzzing

# run a whole dataset by changing only the path:
python fuzz_dataset.py /path/to/contracts/ --all-strategies      # unlabeled data
python fuzz_dataset.py /path/to/labeled_tree/ --by-folder        # bug inferred from path
python fuzz_dataset.py /path/to/contracts/ --bug reentrancy      # force one bug
python fuzz_dataset.py /path/to/contracts/ --all-strategies --dry-run   # preview, no API
```

As a library (for another pipeline):
```python
import agent, run_echidna
meta = agent.generate_one({"contract": "X.sol", "source_path": "/abs/X.sol",
                           "pragma": "^0.4.25", "vuln_type": "reentrancy",
                           "candidate_lines": []}, "gpt-4o", 3, False, True, 5000, 180)
verdict, detail, _ = run_echidna.run_one(meta, run_echidna.DEFAULT_CONFIG, 50000, 600)
```

## Supported bug types
`reentrancy`, `access_control`, `arithmetic`, `time_manipulation`, `unchecked_low_level_calls`.
(`denial_of_service` / `front_running` are not confirmable by single-actor Echidna.)

## What is NOT part of this component (the MANDO side)
- `../graph_gen/scan_and_confirm.py` — the **optional** MANDO→fuzzer bridge (uses MANDO to pick the
  bug type, then calls this component). Use it only when you want MANDO-driven detection.
- `../llm_gen/make_labels.py`, `../llm_gen/select_targets.py` — MANDO-pipeline helpers that read
  `graphs/*.gpickle` / detector output. They are **not** needed to fuzz a dataset.

(Full design notes, the four stages, verdict meanings, and results are maintained separately
in the project's Google Doc.)

## Docs archived in the 2026-07-13 doc cleanup
Benchmark/technical write-ups moved out of the top level (the plain-language
`FUZZERS_EXPLAINED.md` stays there as the one day-to-day doc):
`OVERVIEW.md`, `README.md`, `RESULTS_trackB.md`, `RESULTS_ityfuzz.md`,
`RESULTS_echidna_foundry.md`, `RESULTS_ityfuzz_inline.md`.
