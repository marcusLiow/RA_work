# FUZZER_FACTPACK.md

> Fact pack for an instructional/academic paper about the **Mando-Fuzzer extension**.
> Compiled by reading the repository directly. Every claim is cited `path:Lstart-Lend`.
> Code is quoted verbatim. Where something is absent it is written `UNKNOWN — not present in repo`.
> Measured numbers come from runs performed on **2026-07-13** on the host described in §6; the exact
> reproduce command is given each time. Nothing here is inferred or rounded.

> **READ THIS FIRST — what kind of fuzzer this is.** This is **not** a classic single-protocol
> Foundry-invariant harness (one SUT, a fixed catalogue of `invariant_*` functions, hand-written
> handlers, ghost variables). It is a **detector→confirmer meta-fuzzer**: a static GNN detector
> (MANDO) flags a bug *type + location*, and a router (`harness/fuzzing/fuzz.py`) drives **three
> off-the-shelf fuzzers** (ItyFuzz, Echidna, Foundry) to *dynamically confirm* the flag on
> **arbitrary** contracts. Consequently several template sections (fixed invariant catalogue, ghost
> framework, single actor model) map to *"not that kind of system — here is what exists instead."*
> Those are called out explicitly rather than forced.

---

## §0 — Orientation

- **Project name:** Mando-Fuzzer extension (the fuzzing component lives at `harness/fuzzing/`; the
  detector side is the `ge-sc`/MANDO code at the repo root).
- **One-line purpose:** given a Solidity contract, use MANDO (static GNN) to predict a vulnerability
  type/location, then route the contract to the appropriate dynamic fuzzer(s) to *confirm* the bug
  with an executable exploit. Entry point: `harness/fuzzing/fuzz.py`.
- **Repo root:** `/data/marcusliow/ge-sc-llm`
- **Git HEAD:** `c66aa27a09879f45e5d17c1964fcc56d498d9b23` — *"gitignore legacy/experimental artifacts"* — committed **2026-06-17 15:11:56 +0800**.
- **⚠️ CRITICAL PROVENANCE DRIFT:** the *entire modern fuzzing component is UNCOMMITTED working-tree
  state* as of 2026-07-13. `harness/fuzzing/fuzz.py`, `run_echidna_foundry.py`, `run_ityfuzz_inline.py`,
  `run_ityfuzz.py`, `fuzz_foundry.py`, and edits to `agent.py` post-date HEAD (`c66aa27`, 2026-06-17).
  The paper must not treat `c66aa27` as the state of the fuzzer; it is the state of the *detector*.
  There is **no commit** capturing the fuzzer described here. (Repo is a git repo; `git log --oneline -15`
  shown below is the full recent history and contains no fuzzing-component commits after `f109715`
  "LLM harness pipeline: llm_gen, llm_validate, exemplars, config".)

```
c66aa27 gitignore legacy/experimental artifacts
f109715 LLM harness pipeline: llm_gen, llm_validate, exemplars, config
1486cf4 Updated
9f42fa1 node_inference done
1c425f9 pipeline guide added
045b97e read me updates
f140418 graphs
01613b6 WIP
526ac7b graph processing and consistency report
0154e81 validated
0b1d62d generate fix code done
9e096bb extraction related issues fixed
be36e02 WIP : validation to be updated
2dc4f6a extraction from markdown done
7d2692b WIP
```

**Toolchain / dependency versions (measured):**

| component | version | source |
|---|---|---|
| Python | 3.8.20 | `python --version` (conda env `/data/marcusliow/envs/my_mando`) |
| Foundry `forge` | 1.7.1 | `forge --version` |
| ItyFuzz | `fb4e87a36ae3b4596fe74178004d1b51e4cfcad5`, features `cmp,dataflow,evm,force_cache,full_trace,print_txn_corpus,real_balance` | `ityfuzz --version` |
| Echidna | 2.3.2 | `echidna --version` |
| torch | 2.4.1+cu121 | import |
| dgl | 2.4.0+cu121 | import |
| networkx | 2.8.8 | import |
| openai (python) | 2.2.0 | import |
| numpy | 1.24.3 | import |
| scikit-learn | 1.3.2 | import |
| solc | managed via `solc-select`; installed: 0.4.21–0.4.25, 0.5.0/2/6/9/11, 0.8.0 | `~/.solc-select/artifacts` |
| LLM used by the Echidna harness generator | `gpt-4o` (default), via OpenAI API | `harness/fuzzing/agent.py` default arg + `fuzz_dataset.py --model` |

Binaries are **not** on `$PATH` by default; the tools hard-code them: Echidna at
`/data/marcusliow/tools/echidna/echidna` (`run_echidna_foundry.py:35` — `ECHIDNA = "..."`), ItyFuzz at
`~/.ityfuzz/bin/ityfuzz` (`run_ityfuzz.py:36`), Foundry at `~/.foundry/bin`.

**Fuzzing-relevant directory tree** (`harness/fuzzing/`):

```
harness/fuzzing/
├── fuzz.py                  # THE entry point: compile-to-detect routing (inline vs real-world)
├── agent.py                 # LLM Echidna-harness generator + the 5 bug STRATEGIES (oracle catalogue)
├── run_echidna.py           # runs Echidna (assertion mode), classifies CONFIRMED/STATIC_ONLY/ERROR
├── run_ityfuzz_inline.py    # ItyFuzz offline "glob" mode on a self-contained .sol (generic detectors)
├── run_ityfuzz.py           # ItyFuzz "setup" mode on a real-world finding (reuses repo setUp())
├── run_echidna_foundry.py   # Echidna --test-mode foundry on a real-world finding
├── fuzz_foundry.py          # real-world main path: reuse repo setUp() -> forge invariant fuzz
├── fuzz_dataset.py          # batch inline entry (Echidna) over a .sol/dir
├── fuzz_finding.py          # clone repo from a finding's source_url; shared clone/parse helpers
├── echidna_config.yaml      # Echidna config (assertion, testLimit 50000, seed 1) — coverage off
├── echidna_config_coverage.yaml   # identical but coverage: true
├── exemplars/               # 5 worked example harnesses shown to the LLM (per bug type)
│   ├── access_control.sol  arithmetic.sol  reentrancy.sol  time_manipulation.sol
│   └── unchecked_low_level_calls.sol
├── demo/                    # 5 small self-contained buggy SUTs (SWC-registry / sigp)
├── benchmark/               # frozen manifest.json + baseline/p1/p2 scorecards
├── FUZZERS_EXPLAINED.md     # the one plain-language doc kept at top level
└── archive/                 # older benchmark write-ups + plan docs + a dead deploy-agent experiment
```

MANDO (detector) side, repo root: `graph_classifier.py`, `node_classifier.py`, `sco_models/`,
`checkpoints/node_detection/nodetype/<bug>_tree_sitter_cfg_cg_hgt.pth` (7 bug-type checkpoints),
`graphs/node_detection/<bug>_cfg_cg_compressed_graphs.gpickle` (pre-built graphs),
`test/run_node_inference.py` and `/data/marcusliow/ge-sc-llm-origin/test/run_node_inference.py`
(the working inference wrapper — see §5), and the intended bridge
`harness/graph_gen/scan_and_confirm.py`.

---

## §1 — System under test

**There is no single SUT.** The fuzzer is contract-agnostic; it runs against whatever `.sol`/finding
you point it at. Two concrete corpora are used:

1. **Inline corpus (self-contained contracts).** `experiments/ge-sc-data/source_code/<bug>/cleaned_buggy_curated/*.sol`
   — a labeled, per-bug-type set of *flattened, single-file* vulnerable contracts (SolidiFI/SmartBugs
   lineage; the exemplar comment names them explicitly: *"unlike the SolidiFI buggy_N contracts"*,
   `exemplars/reentrancy.sol:7`). Counts (measured, `cleaned_buggy_curated/*.sol`): access_control 57,
   arithmetic 127, denial_of_service 92, front_running 88, reentrancy 142, time_manipulation 100,
   unchecked_low_level_calls 162. Pragmas are old (0.4.x / 0.5.x). All are self-contained (no imports).
   Plus 5 demo SUTs in `harness/fuzzing/demo/` with cited provenance:
   - `demo/access_control/simple_suicide.sol:1-4` — SWC-registry `unprotected_critical_functions/simple_suicide.sol`
   - `demo/arithmetic/overflow_simple_add.sol:1-4` — SWC-101 `overflow-simple-add`
   - `demo/reentrancy/etherstore.sol:1-4` — sigp `solidity-security-blog` (author Suhabe Bugrara)
   - `demo/time_manipulation/roulette.sol:1-4` — sigp `solidity-security-blog`
   - `demo/reentrancy/clean_migrations.sol` — a Truffle `Migrations.sol` (a *clean* control)

2. **Real-world corpus (multi-file audit findings).** `data_collection/batch_1_extracted_contracts/tier_1_complete/*.json`
   — Code4rena/Solodit audit findings. Each `.json` carries a `source_url`
   (e.g. `github.com/code-423n4/2025-08-gte-perps/blob/<sha>/contracts/perps/PerpManager.sol`); the tool
   clones the repo at that commit and fuzzes the target file **inside** it (`fuzz_finding.parse_source_url`,
   `fuzz_finding.clone_repo`). In `tier_1_complete` there are ~60 findings across 6 distinct repos
   (measured: 2025-08-gte-perps 28, 2025-12-panoptic 15, 2025-02-recall 10, 2025-07-gte-clob 5,
   ouroboros-contracts 1, fastprotocolapp 1).

**Trust assumptions / external deps / mocks:** For the **real-world** path the SUT is the *entire real
repo deployed by its own test `setUp()`* — proxies, tokens, oracles, roles are whatever the repo's
`setUp()` builds; the fuzzer does **not** supply mocks, it *inherits* the repo's (`fuzz_foundry.find_test_base`
locates a repo test whose `setUp()` deploys the target; `fuzz_foundry._SYS` instructs the LLM
*"You inherit it, so the whole system is deployed for you — DO NOT redeploy anything"*,
`fuzz_foundry.py:193-198`). So **mock faithfulness = whatever the audited repo shipped** — UNKNOWN and
per-repo; the fuzzer neither adds nor audits mocks. For the **inline** path there is no external
dependency (contracts are self-contained by construction); the LLM harness may deploy small helper
contracts (`Victim`, `ForceFund`, a reverting receiver) — see §3.

---

## §2 — Engine and configuration

**This system uses THREE engines**, selected by `fuzz.py` routing (§3). Versions in §0.

### 2a. Echidna (inline path) — assertion mode
Config is `harness/fuzzing/echidna_config.yaml` (verbatim):
```yaml
# Echidna config for the reentrancy test
# Gives the test contract enough ETH to deploy target with 1 ETH funding

testMode: assertion
testLimit: 50000

# Fixed RNG seed -> reproducible runs (same verdict each time, no STATIC_ONLY
# vs CONFIRMED flapping between runs).
seed: 1

# Test contract (harness) starting balance. Generous so harnesses can seed pots
# and meet large msg.value requirements (e.g. games requiring 10 ETH/play).
balanceContract: 1000000000000000000000

# Each sender address starts with this much
balanceAddr: 10000000000000000000

# Suppress noisy output
coverage: false
```
`echidna_config_coverage.yaml` is **byte-identical except `coverage: true`** (used when a coverage
number is wanted).

Non-default knobs and why:
- `testMode: assertion` — the whole oracle model is "a broken `assert` = bug confirmed" (see §4).
- `testLimit: 50000` — max test sequences. **DRIFT:** this config value is frequently *overridden* at
  the call site: `fuzz_dataset`/`fuzz.py` inline runs pass `test_limit=20000` and `run_echidna.run_one`
  takes `test_limit` as a parameter (`run_echidna.py:77`, `:154`). So the effective limit depends on the
  caller, not this file.
- `seed: 1` — deterministic runs (comment lines 7-9); this is why verdicts don't flap.
- `balanceContract: 1000 ETH`, `balanceAddr: 10 ETH` — generous funding so harnesses can seed pots /
  meet `require(msg.value == 10 ether)` gates.
- `fail_on_revert` — **not set** (assertion mode: a revert is simply not an assertion failure, so
  reverts are ignored by construction; there is no explicit flag).
- **senders / targetContract / targetSelector / dictionary / shrinking / timeout / corpusDir — NOT set
  in the config** → Echidna defaults. (Echidna 2.3.2 default senders/deployer.) `UNKNOWN` beyond defaults.
- **DRIFT:** the header comment says *"config for the reentrancy test"* but the same file is used for all
  5 bug types (`build_system_prompt`, `run_echidna.run_one`). Stale comment.

Invocation (inline): `run_echidna.run_one(meta, config, test_limit, timeout, corpus_dir)` shells Echidna
in `--format text` and classifies output (`run_echidna.py:46-99`); the campaign is driven by
`fuzz_dataset.py` (batch) or `fuzz.py` (single), which call `agent.generate_one` then `run_echidna.run_one`.

### 2b. ItyFuzz — two modes, NO config file (all flags on the CLI)
- **Inline "glob" mode** (`run_ityfuzz_inline.py`): the raw `.sol` is compiled to `abi`+`bin` with `solc`,
  then (`run_ityfuzz_inline.py:66`, docstring `:15`):
  ```
  ityfuzz evm -t "<artifact_dir>/*" --target-type glob -d all --work-dir <wd>
  ```
  `-d all` = enable **all** built-in detectors. A raw single `.sol` gives *"nothing to fuzz"* — the
  `solc --bin --abi` pre-compile is required (documented in the module docstring).
- **Real-world "setup" mode** (`run_ityfuzz.py:75-77`), reuses the repo's located `setUp()`:
  ```python
  cmd = ["timeout", str(budget), ITYFUZZ, "evm", "--target-type", "setup",
         "--deployment-script", deploy_contract, "-d", "high_confidence",
         "--work-dir", work_dir, "--", "forge", "build"]
  ```
  `-d high_confidence` = the conservative detector bundle. Budget (wall-clock seconds) is `--rw-budget`
  (default 240; `fuzz.py`). NOTE the build (`-- forge build`) consumes part of the budget — a too-small
  budget yields `NO_RUN` on slow repos (observed, §7).

### 2c. Foundry invariant (real-world deploy-check + LLM oracle)
`fuzz_foundry.run_forge_invariant` (`fuzz_foundry.py:389-401`, verbatim env):
```python
env = dict(os.environ, FOUNDRY_INVARIANT_RUNS="64", FOUNDRY_INVARIANT_DEPTH="64",
           FOUNDRY_INVARIANT_FAIL_ON_REVERT="false")
cmd = ["forge", "test", "--match-contract", contract,
       "--no-match-path", "script/**", "-vv"]
```
- `FOUNDRY_INVARIANT_RUNS=64`, `DEPTH=64` — small campaign (fast floor check; not a long soak).
- `FOUNDRY_INVARIANT_FAIL_ON_REVERT="false"` — **explicitly set**; comment (`:394-396`): *"a fuzzed call
  that reverts is NOT a bug — only a broken assert() counts."* **This is a deliberate false-negative
  trade** (a revert-based DoS won't be flagged; see §8).
- `--no-match-path 'script/**'` — audit-repo deploy scripts are often broken; skip them.
- There is **no `foundry.toml [invariant]` block owned by this project** — it uses the *cloned repo's*
  foundry.toml, or synthesizes a minimal one (`fuzz_foundry.ensure_foundry_project`,
  `fuzz_foundry.py:362-386`) with `auto_detect_remappings = true`. `UNKNOWN` per-repo beyond that.

### 2d. How a campaign is actually invoked
No `make`/CI/cron for the fuzzer was found (`UNKNOWN — no Makefile / .github workflow for
harness/fuzzing in repo`). It is invoked manually:
```
python fuzz.py <contract.sol | finding.json> [--no-echidna] [--vuln-type T] [--budget N] [--rw-budget N] [--coverage] [--report path]
```
`fuzz.py` routes and calls the engines above.

---

## §3 — Harness architecture

Redrawable from this text. Because the "harness" is *generated per contract* (inline) or *inherited
from the repo* (real-world), it is not a single fixed handler set.

### 3a. Router — `fuzz.py`
`detect_sol(path)` (`fuzz.py:58`) classifies a `.sol`: it scans for `import` statements; any
unresolved import (relative sibling not present, or a package import like `@openzeppelin/`) →
`NEEDS_REPO`; otherwise it compiles standalone with the pragma-selected solc → `SELF_CONTAINED` /
`BAD_SOLC` / `COMPILE_ERROR`. Routing (`fuzz.py` `main`):
- `*.json` → `run_realworld` (real-world flow).
- `*.sol` self-contained → `run_inline`.
- `*.sol` with imports → prints *"NOT self-contained … pass the finding JSON"* and stops.

`run_inline` (`fuzz.py` ~L108-160): (1) ItyFuzz glob via `run_ityfuzz_inline.py`; (2) Echidna via
`fuzz_dataset.py` (needs `OPENAI_API_KEY`); merges — `bug_found = ItyFuzz BUG_FOUND OR Echidna CONFIRMED`.
`run_realworld` (`fuzz.py:179`): (1) Foundry floor deploy-check; if not `BASE_DEPLOYS`, stop;
else (2) ItyFuzz setup mode + (3) Echidna foundry-mode.

### 3b. Inline handler/actor contracts — LLM-GENERATED per contract
There is **no fixed handler contract**. For each inline target, `agent.generate_one` asks `gpt-4o` to
write ONE contract named exactly `EchidnaHarness` (`agent.py:43`, `_COMMON_RULES:11`) that inlines the
target and attacks it. The harness may itself deploy helper "actor" contracts. Shared rules
(`agent.py:52-82`, verbatim):
```
You are a senior smart-contract security engineer who writes Echidna fuzzing
harnesses. ...
- The harness contract MUST be named exactly `EchidnaHarness`.
- Match the target's Solidity version syntax (these are 0.4.x): use
  `function () public payable { ... }` for the fallback (NOT `receive()`), and
  `addr.call.value(x)()` (NOT `addr.call{value:x}()`).
- The harness constructor MUST be `payable` (Echidna funds it via balanceContract;
  a non-payable constructor makes deployment revert).
- Provide a public `attack()` (or similar) entry point Echidna can call.
- A failing assertion is how Echidna reports the bug CONFIRMED, so the assertion
  must hold when the contract is SAFE and FAIL when the bug is triggered.
- NEVER emit a placeholder. ... The oracle MUST read real state (never a constant
  `return true;`), so it can actually fail. ...
- Only call functions/members that ACTUALLY EXIST in the target's interface ...
```
The concrete actor set is per-strategy (see the exemplar in §3d and the strategies in §4): e.g.
reentrancy deploys a `Victim` helper + an attacker with a re-entrant fallback; access_control deploys
the target through a `HELPER` so the harness is an *unprivileged* address; unchecked-calls deploys a
reverting receiver.

### 3c. Input bounding — **AD-HOC, no framework**
There is **no systematic clamp/`bound()` layer** (unlike a hand-written Foundry handler). Input bounding
is whatever the LLM writes into the generated harness, guided only by prose (e.g.
`STRATEGIES["time_manipulation"]`: *"Read the EXACT required msg.value from the target (often 10 ether)
and send that"*, `agent.py:161-162`). **This is a genuine finding: there is no principled input-domain
control; it is delegated to the LLM per contract.** (`UNKNOWN` what any given generated harness clamps.)

### 3d. Actor model, ghost state, setup — per strategy, from the exemplars
Full worked example the LLM is shown for reentrancy (`exemplars/reentrancy.sol`, verbatim):
```solidity
pragma solidity ^0.4.0;
import "../experiments/ge-sc-data/source_code/reentrancy/source_files/etherstore.sol";

// A "victim" that deposits from its own address, so there are OTHER funds to steal.
contract Victim {
    constructor(EtherStore s) public payable { s.depositFunds.value(msg.value)(); }
    function () public payable {}
}

contract EtherStoreAttack {
    EtherStore public store;
    uint256 public deposited;
    uint256 public withdrawn;

    constructor() public payable {
        store = new EtherStore();
        Victim v = (new Victim).value(4 ether)(store);  // victim deposits 4 ETH
        store.depositFunds.value(1 ether)();            // attacker deposits 1 ETH
        deposited = 1 ether;
    }

    function attack() public {
        store.withdrawFunds(1 ether);
        assert(withdrawn <= deposited);   // assertion fails => reentrancy CONFIRMED
    }

    function() public payable {
        withdrawn += msg.value;
        if (address(store).balance >= 1 ether) {
            store.withdrawFunds(1 ether); // re-enter before balance is decremented
        }
    }
}
```
- **Actors (inline):** the `EchidnaHarness` contract + helper contracts it deploys (here `Victim`).
  Echidna's default sender set calls `attack()`. So there IS a modeled adversary contract for reentrancy
  (the re-entrant fallback) — important for §8.
- **Ghost state (inline):** LLM-declared per strategy — e.g. `deposited`/`withdrawn` (reentrancy),
  `won` (time_manipulation, `agent.py:163-164`), `funded` (access_control selfdestruct, `agent.py:126-128`),
  `credited`-read (unchecked, `agent.py:179-181`). No shared ghost framework.
- **Setup (inline):** the harness **constructor** deploys the target (+ helpers) and seeds funds; there
  is no `setUp()` — Echidna deploys the harness with `balanceContract` ETH.
- **Setup (real-world):** the target's deployment is the **cloned repo's own `setUp()`**, reused by
  inheritance (`fuzz_foundry.find_test_base` → `_floor_src`/`build_invariant_prompt`). Nothing is
  re-deployed (`fuzz_foundry._SYS:196-198`).

### 3e. Call-sequence generation
Delegated entirely to the underlying engines (Echidna's sequence fuzzer up to `testLimit`; ItyFuzz's
snapshot + cmp/dataflow scheduler; Foundry's invariant runner at `RUNS=64, DEPTH=64`). **No custom
weighting/scheduling in this project** (`UNKNOWN — not present`). Note the LLM harness typically exposes
a single `attack()` entry, so for the inline path Echidna's "sequence" is largely repeated `attack()`
calls across advancing block state.

---

## §4 — Oracle / invariant catalogue (the heart)

This system has **three distinct oracle families**. There is **no fixed `invariant_*` catalogue**; the
inline oracles are *LLM-generated per contract following one of 5 strategy templates*, the ItyFuzz
oracles are *built-in detectors*, and the real-world oracle is a *floor invariant + an LLM-written
invariant*. All are catalogued below verbatim.

### Family A — the 5 inline Echidna strategy oracles (`agent.py:85-183`, verbatim)

**A1 — `reentrancy`** · `agent.py:86-102` · category: solvency/accounting · fires when a re-entrant
withdraw drains more than the attacker deposited.
```
- Track `deposited` (attacker's own deposit) and `withdrawn` (total received in the
  fallback) and assert `withdrawn <= deposited`. Reentrancy drains the victims too,
  so withdrawn > deposited => assertion FAILS => CONFIRMED.
```
Exploit story: attacker deposits 1 ETH into a bank holding other depositors' funds; a re-entrant
fallback re-calls `withdraw` before the balance is zeroed, extracting victims' ETH → `withdrawn >
deposited`. Precondition (baked in): the target MUST hold more ETH than the attacker deposits, else
"nothing extra to drain" (`agent.py:88-94`) — the single most common cause of a false `STATIC_ONLY`.

**A2 — `access_control`** · `agent.py:104-132` · category: access control · fires when an unprivileged
caller performs a privileged action.
```
- Assert that the privileged state could NOT be changed by the unauthorized
  caller, e.g. `assert(target.owner() == originalOwner)` ...
- SPECIAL CASE -- selfdestruct / kill / suicide: the modern EVM (EIP-6780) does NOT
  delete a pre-existing contract's code ... The ONLY observable effect is that
  selfdestruct SENDS the target's ETH to the caller. So FORCE-FUND the target ...
  then ... invoke the kill and assert the funds were NOT drained:
      function checkFunds() public { assert(address(target).balance >= funded); }
```
Exploit story: a missing `onlyOwner` lets anyone call `changeOwner`/`kill`; the harness (deployed as a
*non-owner* via a HELPER) calls it and the ownership/funds change. **Notable real bug-class insight
encoded:** post-EIP-6780 `selfdestruct` no longer deletes code, so a code-based oracle is unsound — the
strategy switches to a **balance oracle** (`agent.py:118-131`).

**A3 — `arithmetic`** · `agent.py:134-151` · category: arithmetic · fires when an over/underflow lets a
zero-balance actor "succeed".
```
  Call the vulnerable spend/transfer from your zero balance and assert it does NOT
  succeed: `bool ok = target.transfer_intouX(addr, amt); assert(!ok);`. A 0-balance
  transfer that returns true only happens because of the underflow => CONFIRMED.
```
Exploit story: `balances[msg.sender] -= amt` on a `uint` with no check underflows to a huge number, so a
0-balance attacker "transfers" successfully. Precondition: must call the *vulnerable* function (often a
`_intou`-suffixed twin) not the safe one (`agent.py:137-143`).

**A4 — `time_manipulation`** · `agent.py:153-170` · category: protocol-specific / arithmetic (miner
timestamp) · fires when a timestamp-gated payout ever pays out.
```
- Oracle: record any payout in a payable fallback (`won += msg.value`) and
  `assert(won == 0)` -- the attacker must NEVER win via the timestamp. Echidna
  warps time to the winning value, the payout fires, won != 0, assertion breaks => CONFIRMED.
```
Exploit story: `if (now % 15 == 0) pay(msg.sender)` — a miner nudges `block.timestamp` to win. **Warp
policy:** Echidna *auto-advances* `block.timestamp` between calls (relied upon, `agent.py:156-157`); no
explicit `vm.warp`.

**A5 — `unchecked_low_level_calls`** · `agent.py:172-182` · category: accounting/state-machine · fires
when an ignored failed call is treated as success.
```
- Assert the target did NOT update state as if the call succeeded, e.g.
  `assert(target.credited(addressOfHelper) == 0)`. The ignored failure breaks the
  assertion => CONFIRMED.
```
Exploit story: `to.call.value(x)()` return value ignored; a reverting recipient makes the call fail but
the target still credits it → accounting corrupts.

**Oracle mechanism (all A):** Echidna assertion mode — a broken `assert` = `CONFIRMED`; surviving
`testLimit` = `STATIC_ONLY`; deploy/compile failure = `ERROR` (`run_echidna.classify`, `run_echidna.py:46-71`):
```python
falsified = _FALSIFIED_RE.findall(combined)   # 'Test <fn>() falsified!'
if falsified: ... return "CONFIRMED", detail
if "test limit reached" in low or ": passing" in low or "passed!" in low:
    return "STATIC_ONLY", "no assertion broken (survived test limit)"
```

**Exclusions (family A):** only these 5 types have a strategy. `denial_of_service` and `front_running`
have **no strategy** (`agent.STRATEGIES` keys = the 5 above). `harness/fuzzing/FUZZERS_EXPLAINED.md`
states DoS/front-running are not single-actor-confirmable; see §8 for the code-grounded reason.

### Family B — ItyFuzz built-in detectors (generic, no oracle written)
Enabled via `-d all` (inline glob) / `-d high_confidence` (real-world setup). The project does not define
these; it consumes ItyFuzz's. Detectors observed firing in this repo's runs (parsed from ItyFuzz output,
`run_ityfuzz_inline._DETECT`, `run_ityfuzz_inline.py:39`): **`Selfdestruct`**, **`Reentrancy`**. Full
detector list is ItyFuzz's, not enumerated in this repo → the authoritative list is `UNKNOWN — not
present in repo` (ItyFuzz docs: `docs.ityfuzz.rs/docs-evm-contract/detecting-common-vulns`, referenced
in `run_ityfuzz_inline.py` help text `-d` line). `BUG_FOUND` iff the string `Found vulnerabilities`
appears (`run_ityfuzz_inline.py:72`); real-world setup mode uses `objectives:N>0` (`run_ityfuzz.py:94`).

### Family C — real-world Foundry/Echidna-foundry oracle
- **Floor invariant** (`fuzz_foundry._floor_src`, `fuzz_foundry.py:419-422`, verbatim) — a *trivial*
  always-true invariant used only to test that the repo's `setUp()` deploys:
  ```solidity
  contract MandoInvariant is <BASE> {
      function invariant_system_deployed() public { assert(true); }
  }
  ```
  Verdict `BASE_DEPLOYS` (it compiled + ran) vs `BASE_FAIL` (`fuzz_foundry.generate_and_run` floor branch).
  **This confirms deployment, never a bug.**
- **LLM-written invariant** (real bug oracle) — `fuzz_foundry._SYS` (`fuzz_foundry.py:193-229`) asks
  `gpt-4o` to write `contract MandoInvariant is <BASE>` with `invariant_*()` functions asserting the
  finding's safety property (conservation, authorization, monotonicity/solvency, or "forbidden state
  never reached"), fuzzed by `forge test`; a broken `invariant_`/`statefulFuzz_` = `CONFIRMED`
  (`_FAIL_RE`, `fuzz_foundry.py:293`). `DEPLOYED_NO_ORACLE` if it deploys but the oracle can't be written.
- **Echidna foundry-mode** (`run_echidna_foundry.py`): `echidna <file> --contract MandoEchidna
  --test-mode foundry` inheriting the same repo base; verdicts `FUZZED` / `BUG_FOUND` /
  `SETUP_FAIL_CHEATCODE` (hevm lacks a cheatcode) / `NO_RUN` (`run_echidna_foundry._classify`).

### Has any invariant/oracle ever actually *fired* on a real bug?
- **Inline (family A):** yes, routinely, on the *labeled buggy* corpus (that is the confirm), but these
  are known-planted bugs, not discoveries. Measured confirm counts in §6/§7.
- **Real-world (family C):** **0 confirmations** across every real-world run this session (§7). The
  floor invariant fires (deploy check) but no *bug-specific* invariant has ever broken on a Solodit
  finding.
- `git log` shows **no** commit recording an invariant catching a real bug (fuzzer is uncommitted, §0).

---

## §5 — The rest of the testing stack

- **MANDO (static GNN detector) — the front half of the pipeline.** Heterogeneous-graph HGT node
  classifier; 7 per-bug checkpoints `checkpoints/node_detection/nodetype/<bug>_tree_sitter_cfg_cg_hgt.pth`;
  inputs are pre-built graphs `graphs/node_detection/<bug>_cfg_cg_compressed_graphs.gpickle`. Inference
  wrapper `test/run_node_inference.py::run_for_graph(graph, ckpt, "nodetype", device)` returns
  `vulnerable_nodes` each with `{node_id, confidence, lines, source_file, method}` (measured: `method`
  is `None`, only `lines` are populated). **What it catches that the fuzzers don't:** it "sees" bugs by
  code *structure* without executing — so it covers all 7 types (incl. DoS/front-running) and flags
  code the fuzzer can never *reach*. It proves nothing (it is a classifier). Measured MANDO flag rate on
  its own corpus is ~91% but **optimistic (train-set inference, no held-out split)** — §6.
- **The intended bridge** `harness/graph_gen/scan_and_confirm.py` — docstring: *"MANDO scan → Echidna
  confirmation, end to end."* **DRIFT:** it states *"Harness strategies exist for reentrancy +
  access_control only"* while `agent.STRATEGIES` now has 5, and it uses `build_graph` (the *new-contract*
  graph builder with the known call-edge gap) rather than the pre-built graphs. Treat it as **stale**.
- **Frozen inline scorecard harness** `benchmark/manifest.json` + `benchmark/scorecard_{baseline,p1,p2}.json`
  — a fixed before/after benchmark of the Echidna harness generator (Tiers S/M/labeled/L).
- **Assertion/unit/integration/differential/fork tests, formal verification (Certora/Halmos/Kontrol),
  Slither/Aderyn:** `UNKNOWN — none present for the fuzzing component`. (Slither is pulled in indirectly:
  Echidna invokes `slither` during compile; `run_echidna_foundry` runs warn *"Running slither failed …
  fuzzing will likely be less effective"* — i.e. Slither is a *dependency*, not a separate stage here.)

---

## §6 — Coverage and cost

There is **no single `forge coverage`** target — coverage is measured per-run: Echidna line coverage via
`run_echidna.coverage_pct` (parses `covered.*.lcov`, `run_echidna.py:102`), and ItyFuzz instruction
coverage via its `coverage.txt` (`run_ityfuzz._cov_of`). The numbers below are **measured this session
(2026-07-13)** on the host in this section; each row gives the reproduce command.

**Hardware:** Intel Xeon Gold 5220R @ 2.20 GHz, **96 cores** (`nproc`), **125 GB** RAM.

### Inline "big test" — 100 labeled buggy contracts (20 × 5 types), full inline flow
Reproduce: `python <driver> ` running `fuzz.py <c> --vuln-type <bug> --coverage --budget 45` over a
seeded sample of `experiments/ge-sc-data/source_code/<bug>/cleaned_buggy_curated/` (driver:
scratchpad `bigtest.py`, 10-way parallel). Raw aggregate:
- 90/100 ran (10 errored on solc/compile).
- **Union detection (ItyFuzz OR Echidna): 40/90 = 44.4%.** ItyFuzz alone 28/90 (31.1%); Echidna alone
  20/90 (22.2%).
- Echidna verdict spread: `CONFIRMED 20, STATIC_ONLY 34, ERROR 23, HARNESS_FAILED 13`.
- ItyFuzz verdict spread: `BUG_FOUND 28, FUZZED 58, NO_RUN 4`.
- **Median Echidna line coverage of the target: 18.0%** (mean 31.6%).

### MANDO→fuzzer end-to-end — 10 contracts × 7 types
Reproduce: scratchpad `mando_fuzz_test.py` (MANDO inference on pre-built graphs → `fuzz.py --vuln-type
<bug> --coverage --budget 45`). Raw per-type (MANDO flag / fuzzer union / median cov):

| type | MANDO | ItyFuzz | Echidna | union | med cov |
|---|---|---|---|---|---|
| reentrancy | 10/10 | 5/10 | 2/10 | 7/10 | 17% |
| time_manipulation | 10/10 | 2/10 | 6/10 | 8/10 | 12% |
| arithmetic | 10/10 | 0/10 | 6/10 | 6/10 | 11% |
| access_control | 10/10 | 4/10 | 0/10 | 4/10 | 7% |
| unchecked_low_level_calls | 10/10 | 0/10 | 0/10 | **0/10** | 29% |
| front_running | 10/10 | — | — | N/A | — |
| denial_of_service | 4/10 | — | — | N/A | — |

Overall: MANDO 64/70 (91%, **optimistic — train corpus**); fuzzer union of the 5 confirmable types
**25/50 = 50%**; median coverage 12%. Notable: `unchecked_low_level_calls` got **0/10 confirmed despite
the HIGHEST coverage (29%)** → reached but no oracle signal.

### Real-world — one finding per repo (6 repos, `tier_1_complete`), full real-world flow
Reproduce: `python fuzz.py <finding>.json --rw-budget 90` per repo. Raw:
- Foundry deploy-check: **5/6 deploy** (`BASE_DEPLOYS`); panoptic `BASE_FAIL` (`Connection refused (os
  error 111)` — a fork-RPC the host can't reach, not a compile failure).
- ItyFuzz target coverage where it ran: Book 100%, FastSettlementV3 57%, PerpManager 57%; PSM `NO_RUN`
  (90s budget eaten by build — fuzzes at 240s); recall `SETUP_FAIL` (ItyFuzz panic).
- Echidna foundry-mode: Book/FastSettlementV3 `FUZZED`; PerpManager `SETUP_FAIL_CHEATCODE (getCode)`,
  PSM `SETUP_FAIL_CHEATCODE (createWallet)`.
- **Confirmed bugs: 0.**

### Real-world Foundry deploy ceiling & Echidna-hevm compatibility (earlier session benchmarks)
- Foundry deploy+fuzz reaches **~35–38%** of arbitrary `tier_1_complete` findings (the rest are
  non-Foundry repos / untested targets / dep-build failures) — see `archive/RESULTS_trackB.md`,
  `archive/RESULTS_ityfuzz.md`.
- Echidna `--test-mode foundry` can execute **~50% (2/4)** of the `setUp()`s Foundry deploys; the other
  half fail on hevm-unsupported cheatcodes (`getCode`, `createWallet`) — `archive/RESULTS_echidna_foundry.md`.

**Which SUT functions are never reached / why:** for the inline path, the median 12–18% coverage means
the *majority of each contract's code is never executed* — the LLM harness typically exposes one
`attack()` path and cannot satisfy deep preconditions/guards (documented cause of `STATIC_ONLY`,
`agent.py:88-94`). Per-function reach is `UNKNOWN` (not separately logged). **Corpus size / calls-per-sec
for Echidna are NOT separately recorded**; ItyFuzz reports executions (e.g. Book setup mode 54,304 execs;
PSM curated run 2.01M execs — `archive/RESULTS_ityfuzz.md`). A clean same-metric A/B of coverage across
engines is **NOT RUN** (`archive/RESULTS_ityfuzz.md` "Caveats").

---

## §7 — Findings

- **Real bugs discovered by the fuzzer in production:** **NONE.** Every "confirm" is on a *known,
  labeled* buggy contract (inline corpus) — the fuzzer reproduces planted bugs, it has not *discovered*
  a new one. On the real-world (Solodit) corpus it has run clean of confirmations across every session
  run (**0 CONFIRMED**, e.g. the 6-repo run above and all earlier real-world benchmarks). This is an
  honest, publishable negative: the pipeline *deploys and reaches* real contracts (57–100% ItyFuzz
  coverage) but confirms **0 custom protocol bugs**, because no bug-specific oracle is generated for them.
- **Fixed self-inflicted issues (from this session's development; not user bugs but methodology
  findings):** (a) an assertion-mode misclassification (EIP-6780 broke the selfdestruct code-oracle →
  switched to a **balance oracle**, `agent.py:118-131`); (b) reentrancy harnesses returning `STATIC_ONLY`
  because the target wasn't force-funded → the **victim-funding** requirement (`agent.py:88-94`).
- **False positives / flaky oracles:** the `seed: 1` config (`echidna_config.yaml:9`) exists
  *specifically* to stop `STATIC_ONLY↔CONFIRMED` flapping between runs — i.e. run-to-run flakiness was
  observed and pinned by fixing the RNG seed. The `hollow_harness_check`/soundness gate in `agent.py`
  exists to reject "harness that deploys but exercises nothing" (`_COMMON_RULES:22-25`).
- **A tested-and-rejected improvement (negative result, this session):** feeding MANDO's suspect lines
  into the Echidna harness prompt as `candidate_lines` ("MANDO-guided coverage") **hurt** — in a paired
  A/B on 20 contracts, `CONFIRMED` went **9 → 4** and median coverage **~15% → ~5%**; the location hint
  destabilized harness generation. No code was kept; this lives only in this fact pack.

---

## §8 — Blind spots

Grounded in the actual harness code. "Solo fuzzer" caveat: the inline path *does* let the generated
harness deploy adversary/helper contracts, so **reentrancy is modeled** (a real re-entrant fallback,
`exemplars/reentrancy.sol:40-44`) — that one adversarial-actor class is handled.

| bug class | can this harness catch it? | mechanical why (code-grounded) |
|---|---|---|
| **reentrancy** | **Yes** | inline harness deploys a re-entrant attacker + funded victim (`exemplars/reentrancy.sol`); `withdrawn<=deposited` oracle (`agent.py:99-101`). |
| **arithmetic / rounding-precision** | Partly | over/underflow: yes (`agent.py:134-151`). *Accumulating* rounding drift: `UNKNOWN` — no invariant tracks cumulative precision loss. |
| **access-control bypass** | Yes | non-owner harness via HELPER + `owner()`/balance oracle (`agent.py:104-131`). |
| **time-dependent** | Yes | Echidna auto-advances `block.timestamp`; `won==0` oracle (`agent.py:153-170`). ItyFuzz fuzzes timestamp. `warp/roll` policy = **engine-automatic; no explicit `vm.warp`/`vm.roll` set anywhere**. |
| **selfdestruct / upgradeability-storage** | selfdestruct: yes (balance oracle, EIP-6780-aware, `agent.py:118-131`). Proxy/storage-collision: **No** — no proxy harness, no storage-layout oracle (`UNKNOWN — not present`). |
| **front-running / MEV / tx-ordering** | **No** | the inline harness is a single deployed campaign; there is **no mempool and no second independent actor reacting to a *pending* tx**. Echidna/ItyFuzz choose the call order themselves — they cannot model "adversary observes victim's pending tx and inserts ahead." No `agent.STRATEGIES` entry. |
| **denial-of-service / griefing / gas-exhaustion** | **No** | assertion mode + real-world `FOUNDRY_INVARIANT_FAIL_ON_REVERT="false"` (`fuzz_foundry.py:397`) mean **a revert is never a failure** — a "function can be made to always revert" DoS produces no signal; there is no liveness/gas oracle. |
| **oracle manipulation** | Real-world only, in principle | inline contracts have no oracle dependency; real-world would need an LLM-written invariant — 0 confirmed to date. |
| **cross-contract / cross-chain composability** | Inline: No (single self-contained file). Real-world: whatever the repo's `setUp()` wires; cross-chain **No**. |
| **economic / incentive attacks** | **No** | no value-flow/profit invariant beyond the per-strategy asserts; no multi-step economic model. |
| **signature replay** | **No** | no nonce/signature oracle; `UNKNOWN — not present`. |

**Checking the user's prose (front-running & DoS "structurally invisible to a solo fuzzer"):**
**Largely correct.** Front-running: correct — nothing in the code models a mempool or a reactive
second actor; the fuzzer picks ordering itself, so "someone front-runs your pending tx" is unrepresentable.
DoS: correct *and* reinforced by config — `FOUNDRY_INVARIANT_FAIL_ON_REVERT="false"` and Echidna
assertion-mode both make reverts non-failures, so a griefing/always-revert DoS is oracle-invisible.
**One correction to nuance:** the "solo fuzzer can't model an adversary" claim is too strong for
*reentrancy* — the inline harness *does* deploy an adversarial re-entrant contract, so reentrancy is the
one adversarial case that IS caught. The blind spot is specifically about **inter-transaction ordering
between independent externally-owned parties**, not about adversarial contracts in general.

**Out-of-scope-by-design:** front-running/MEV, DoS/griefing, signature replay, proxy/storage-collision,
cross-chain, economic/incentive — none have a strategy or oracle.
**Valuable-but-hard:** oracle manipulation and economic attacks on the real-world path (would need
LLM-written invariants that currently don't fire).

**Sources of false negatives (from the code):**
1. `FOUNDRY_INVARIANT_FAIL_ON_REVERT="false"` (`fuzz_foundry.py:397`) — masks all revert-based failures.
2. Echidna assertion mode — only broken `assert`s count; reverts/OOG ignored.
3. **No systematic input clamping** (§3c) — but conversely, LLM harnesses can *over-constrain* (the
   §7 negative result shows generation is fragile: 40%+ `ERROR`/`HARNESS_FAILED`), so real bugs are
   missed when the harness fails to compile/exercise the target at all.
4. **Coverage floor** — median 12–18% inline coverage means most code is never executed (§6).
5. **ItyFuzz built-in detectors are consequence-based** — they miss bugs with no fund-loss/destruct
   consequence (measured: 0/10 on `unchecked_low_level_calls` despite 29% coverage, §6).
6. Real-world `NO_TEST_BASE` / `SETUP_FAIL_CHEATCODE` — a finding whose repo has no reusable `setUp()`,
   or whose `setUp()` uses hevm-unsupported cheatcodes, is silently un-fuzzable (`getCode`/`createWallet`, §6).
7. MANDO flag rate is train-corpus-optimistic (§6) — in deployment MANDO would miss more, so fewer
   contracts reach the fuzzer with a (correct) type.

---

## §9 — Design decisions and trade-offs

- **Reuse the repo's own `setUp()` instead of reconstructing deployment** (`fuzz_foundry._SYS:193-198`)
  — rationale (docstring `fuzz_foundry.py:6-9`): *"An LLM cannot reconstruct a 130-line setUp()… But the
  repo ALREADY SHIPS that setUp in its tests."* This is the key design move that took real-world
  deploy-rate from ~3% (old reconstruct approach) to ~35-38%.
- **Fixed RNG `seed: 1`** (`echidna_config.yaml:7-9`) — trades exploration diversity for reproducible
  verdicts (stops flapping). Deliberate soundness-over-variety choice.
- **`fail_on_revert=false` real-world** (`fuzz_foundry.py:394-397`) — trades DoS/revert sensitivity for a
  robust floor ("CONFIRMED means the oracle actually failed, not that some unrelated call reverted").
- **Balance oracle for selfdestruct** (`agent.py:118-131`) — chosen because EIP-6780 broke the naive
  code-existence oracle; soundness fix.
- **Compile-to-detect routing** (`fuzz.py detect_sol`) — uses the compiler as the inline/real-world
  oracle rather than heuristics.
- **`-d high_confidence` (real-world) vs `-d all` (inline)** — real-world uses the conservative ItyFuzz
  detector bundle (fewer false positives on big systems); inline uses all (maximize recall on small
  contracts).
- **Alternatives considered & rejected (from this session, in `archive/`):** (a) a trace-driven
  *deployment-writer agent* for `NO_TEST_BASE` targets — rejected, honest 1/9
  (`archive/RESULTS_deploy_agent.md`); (b) MANDO-guided `candidate_lines` — rejected, negative A/B (§7).
- **Undocumented rationale:** the exact `RUNS=64/DEPTH=64` and `testLimit` values, and the 4-strategy→
  5-strategy expansion history, have no ADR/PR trail (repo has no PRs; the fuzzer is uncommitted). →
  §12.

---

## §10 — Reproduction

Environment: the conda env `/data/marcusliow/envs/my_mando` (Python 3.8.20) with torch/dgl per §0;
`forge`, `ityfuzz`, Echidna binaries per §0; `OPENAI_API_KEY` set (needed only for Echidna harness gen).

```bash
# ---- setup (once per shell) ----
source /data/chenzhi/miniconda3/etc/profile.d/conda.sh
conda activate /data/marcusliow/envs/my_mando
export PATH=~/.ityfuzz/bin:~/.foundry/bin:/data/marcusliow/envs/my_mando/bin:$PATH
export OPENAI_API_KEY=...            # required only for the Echidna step
cd /data/marcusliow/ge-sc-llm/harness/fuzzing
TC=/data/marcusliow/ge-sc-llm/data_collection/batch_1_extracted_contracts/tier_1_complete

# ---- short campaign, no API (free ItyFuzz only) ----
python fuzz.py demo/access_control/simple_suicide.sol --no-echidna

# ---- full inline campaign (ItyFuzz + Echidna), one bug type, with coverage + JSON report ----
python fuzz.py demo/reentrancy/etherstore.sol --vuln-type reentrancy --coverage --report /tmp/rep.json

# ---- real-world campaign (clone repo, deploy via setUp, fuzz) ----
python fuzz.py "$TC/64869_Book.json" --rw-budget 240

# ---- reproduce a known confirm (inline) ----
python fuzz.py demo/access_control/simple_suicide.sol --vuln-type access_control   # -> BUG FOUND

# ---- MANDO inference on the pre-built graphs (detector half) ----
cd /data/marcusliow/ge-sc-llm-origin && python - <<'PY'
import sys; sys.path.insert(0,"."); sys.path.insert(0,"test")
from pathlib import Path; from run_node_inference import run_for_graph
r=run_for_graph(Path("graphs/node_detection/reentrancy_cfg_cg_compressed_graphs.gpickle"),
  Path("checkpoints/node_detection/nodetype/reentrancy_tree_sitter_cfg_cg_hgt.pth"),"nodetype","cpu")
print(r["vulnerable_nodes_count"])
PY
```
The `--coverage` flag makes `fuzz.py` write a JSON report (`fuzz.py:139-150`) and print Echidna line
coverage. The batch drivers used for §6 (`bigtest.py`, `mando_fuzz_test.py`, `mando_guided_ab.py`) are
scratchpad scripts, **NOT in the repo** — they must be re-authored from §6 descriptions (→ §12).

---

## §11 — Prior art (only what the repo actually references)

- **MANDO / ge-sc** — the whole detector is this. `UNKNOWN` — the repo does not contain a citation
  string for the MANDO paper; the code is the artifact. (The published paper is Nguyen et al., *MANDO*,
  but the repo does not cite it — flagged so the paper author can add it deliberately, not have it invented.)
- **SWC Registry** — cited in demo headers (`demo/*/*.sol:1-2`): `SmartContractSecurity/SWC-registry`.
- **sigp `solidity-security-blog`** (Suhabe Bugrara) — cited in `demo/reentrancy/etherstore.sol:1-3`,
  `demo/time_manipulation/roulette.sol`.
- **SolidiFI** — named in `exemplars/reentrancy.sol:7` (*"the SolidiFI buggy_N contracts"*); the inline
  corpus `cleaned_buggy_curated` is of this lineage.
- **ItyFuzz docs** — URL in `run_ityfuzz_inline.py` help (`docs.ityfuzz.rs/.../detecting-common-vulns`).
- **Trail of Bits invariant handbook / any published invariant checklist** — `UNKNOWN — not referenced
  in repo`. The real-world `_SYS` prompt's invariant categories (conservation, authorization,
  monotonicity/solvency, forbidden-state; `fuzz_foundry.py:206-212`) resemble ToB's taxonomy but the
  repo does **not** cite it. Do not claim influence without the author confirming (→ §12).
- Echidna, ItyFuzz, Foundry — used as tools; their papers are **not** cited in-repo.

---

## §12 — Gaps

**(a) Asked for but not in the repo:**
- No commit captures the fuzzer — it is entirely **uncommitted working-tree** state (§0). No version
  history, PRs, or ADRs for any fuzzing-component decision.
- No `Makefile` / CI / cron / campaign runner — invocation is manual (§2d).
- No `foundry.toml [invariant]` owned by the project; no `echidna.yaml` senders/dictionary/shrink
  config beyond the 6 keys in §2a.
- No unit/integration/differential/fork tests, no formal verification, no standalone Slither/Aderyn
  stage (§5).
- No recorded corpus size / calls-per-sec / per-function reachability for Echidna (§6).
- The §6 batch drivers (`bigtest.py`, `mando_fuzz_test.py`, `mando_guided_ab.py`) are scratchpad-only,
  not in the repo.
- Authoritative ItyFuzz detector list is not in the repo (§4 Family B).
- `scan_and_confirm.py` (the MANDO→fuzzer bridge) is **stale** and does not match the current 5-strategy
  agent (§5).
- No proxy/storage, signature-replay, economic, or cross-chain oracle exists (§8).

**(b) Questions only you (the author) can answer — the paper must not invent these:**
1. **Motivation/novelty framing:** is the paper's thesis "GNN-detector-guided fuzzing" (MANDO→confirm),
   or "a multi-engine confirmation harness"? The repo supports both readings.
2. Why were exactly these **5** bug types given strategies, and DoS/front-running deliberately excluded
   vs. simply not yet built?
3. Provenance of the `cleaned_buggy_curated` corpus — is it SolidiFI, SmartBugs-curated, or a custom
   relabeling? (Repo implies SolidiFI lineage but doesn't state it.)
4. Are the **real-world 0-confirmations** the intended honest result to publish, or is an oracle-template
   library planned (the write-ups call it the "next lever")?
5. Is MANDO's **train-corpus inference** (no held-out split) acceptable for the paper's numbers, or
   should MANDO be re-evaluated on a proper test split before publishing the 91% flag rate?
6. Intended deployment target: audit tooling, a research artifact, or a teaching example? (Changes how
   §7's "0 real bugs found" should be framed.)
7. Should the MANDO paper (and ItyFuzz/Echidna papers) be cited? They are not referenced in-repo (§11).
8. Is `seed: 1` (single fixed seed) acceptable for evaluation, or should multi-seed variance be reported?
9. The exact hardware/wall-clock for any headline number you want in the paper — §6 gives this host, but
   confirm it is the machine the paper should cite.
```
```
