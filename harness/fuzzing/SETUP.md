# Setup

Python dependencies are in `requirements.txt`. **They are not sufficient.** The
pipeline shells out to five external binaries that pip cannot install, and a
missing one does not produce a clean error — it produces a verdict that looks
valid. Install all of them before trusting any output.

Versions below are the ones the reported results were produced with.

## 1. Python

```bash
python -m venv .venv && source .venv/bin/activate    # Python 3.8.20
pip install -r requirements.txt
```

## 2. External binaries

| tool | version used | install |
|---|---|---|
| **Echidna** | 2.3.2 | release binary from `crytic/echidna`; put it on `PATH` or set `ECHIDNA_BIN` |
| **Foundry** (`forge`, `cast`) | forge 1.7.1 | `curl -L https://foundry.paradigm.xyz \| bash && foundryup` |
| **ItyFuzz** | `fb4e87a3` | build from source, or the release binary |
| **solc** via `solc-select` | 0.4.21 … 0.8.x | `solc-select install 0.4.25` etc. (see below) |
| **crytic-compile** | 0.3.11 | installed by `requirements.txt` |

**Echidna is the one that catches people out.** In the reference environment it is
*not* on `PATH` — it lives at `/data/marcusliow/tools/echidna/echidna` and is found
only because `config.py` falls back to that path. On any other machine, either put
it on `PATH` or set `ECHIDNA_BIN` explicitly.

### solc versions

The corpus spans Solidity 0.4.x to 0.8.x and `agent.py` selects a compiler per
contract, so several versions must be installed:

```bash
solc-select install 0.4.21 0.4.23 0.4.24 0.4.25 0.5.0 0.5.2 0.5.6 0.5.9
solc-select use 0.4.25
```

Echidna additionally requires **>= 0.4.25**, which is why `agent.relax_pragma()`
widens exact pins below that — in the working copy only, never the dataset.

## 3. Credentials

```bash
export OPENAI_API_KEY=...            # keep this OUT of the repository
```

For Claude, additionally:

```bash
export OPENAI_BASE_URL=https://api.anthropic.com/v1/
# then pass --model claude-sonnet-5
```

Store the key in a file outside the repo (`~/.claude_env`, mode 600) and `source`
it. `.env` is gitignored, but a key in the working tree is one `git add -f` away
from history.

## 4. Optional path overrides

Everything resolves automatically from the module's own location. Override only
if your layout differs:

| variable | overrides |
|---|---|
| `MANDO_REPO_ROOT` | repository root |
| `MANDO_DATA` | contract corpus |
| `MANDO_FINDINGS` | Solodit findings |
| `MANDO_CLONE_ROOT` | scratch space for cloned repos (large: ~7.7 GB for 53 repos) |
| `ECHIDNA_BIN` | Echidna binary |

## 5. Verify

```bash
python config.py
```

Five resolved paths, no `[MISSING]`. Then a single contract end to end:

```bash
python fuzz.py ../../experiments/ge-sc-data/source_code/reentrancy/source_files/etherstore.sol \
       --vuln-type reentrancy --budget 20 --model claude-sonnet-5
```

Expect `ItyFuzz : BUG_FOUND [Reentrancy]` and `Echidna : CONFIRMED (reentrancy)`.
If Echidna reports `ERROR` or the stage is skipped, the toolchain is incomplete —
fix that before running a benchmark, because an incomplete toolchain yields
`STATIC_ONLY` verdicts that are indistinguishable from genuine negatives.
