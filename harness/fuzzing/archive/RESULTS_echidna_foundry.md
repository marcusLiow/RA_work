# Echidna foundry-mode benchmark — can Echidna reuse Foundry's deployment?

**Question.** Foundry and ItyFuzz deploy a real-world finding by re-running the repo's own
Foundry `setUp()` in their revm-based EVM. Echidna instead runs on **hevm**. So: *of the
`setUp()`s that forge/ItyFuzz can deploy, how many can Echidna's hevm ALSO run?* If enough
of them run, Echidna becomes useful here — because it has the one thing ItyFuzz lacks: a
**custom Solidity property** (a real oracle), the missing piece for confirming custom bugs.

**Tool.** `run_echidna_foundry.py` — reuses the SAME `setUp()` discovery as the other tools
(`fuzz_foundry.find_test_base`), installs deps, writes a tiny `MandoEchidna` contract that
`is <RepoTestBase>` (so `setUp()` runs), and runs:

```
echidna <base>/MandoEchidna.t.sol --contract MandoEchidna --test-mode foundry --test-limit N
```

Foundry test-mode = **assertion mode over the deployed system** (it fuzzes the setUp-deployed
contracts and flags assertion/`invariant_` violations), which is exactly what an oracle needs.

## Results (one finding per batch_1 repo, test-limit 15000)

| target | repo | Echidna verdict | why |
|---|---|---|---|
| Book | 2025-07-gte-clob | **FUZZED** ✅ | setUp ran; fuzzed, 9 checks held; cov 11% (210/1937, system-wide) |
| FastSettlementV3 | fastprotocolapp | **FUZZED** ✅ | setUp ran; fuzzed; cov 71% (374/528) |
| PSM | ouroboros-contracts | **SETUP_FAIL** ❌ | hevm lacks cheatcode: **createWallet** |
| PerpManager | 2025-08-gte-perps | **SETUP_FAIL** ❌ | hevm lacks cheatcode: **getCode** (deployCode) |
| RiskEngine | 2025-12-panoptic | NO_RUN ⚪ | Echidna load/compile error — repo also fails under forge/ItyFuzz (build-broken) |
| SubnetActorCheckpointingFacet | 2025-02-recall | NO_RUN ⚪ | same — recall doesn't deploy under any tool (@openzeppelin build) |

## Interpretation

**Of the 4 findings that actually deploy under Foundry/ItyFuzz** (Book, PSM, FastSettlementV3,
gte-perps — panoptic & recall don't build anywhere, so they're not counted against Echidna):

> **Echidna's hevm ran 2 of 4 (~50%). The other 2 are blocked by specific cheatcodes hevm
> doesn't implement — `vm.getCode`/`deployCode` and `vm.createWallet`** — both common in
> modern forge-std `setUp()`s (deploy-by-artifact, scripted wallets).

So the honest picture, consistent across all three fuzzers:

1. **Not a drop-in ItyFuzz replacement.** Echidna deploys a *strict subset* of what
   forge/ItyFuzz deploy (hevm cheatcode gaps), and where both run its reach is not deeper
   (coverage here is system-wide, not target-normalized, so not a clean A/B — but there's no
   evidence it beats ItyFuzz's 57–100% target coverage). As a raw engine it's a downgrade.
2. **But it's the natural ORACLE engine on the compatible subset.** On the ~half of
   deployable findings whose setUp avoids getCode/createWallet, Echidna can carry a
   bug-specific `assert`/`invariant_` property against the real deployment — the exact thing
   ItyFuzz can't do (its generic detectors fired 0×). That's the only path here that can turn
   "deployed + reached" into a **CONFIRMED**.

**Role in the pipeline:** Foundry for robust deployment; ItyFuzz for deepest reach; **Echidna
foundry-mode as a third, oracle-carrying engine on the subset its hevm can stand up.** They
stack; none is redundant.

## Caveats (honest)
- n=4 deployable in this sample → the "~50% hevm-runnable" split is **directional**, not exact.
- Coverage numbers are Echidna's whole-system instruction coverage (corpus dir), NOT
  target-normalized — do not compare directly to ItyFuzz's per-target coverage.
- "FUZZED" here used a trivial always-true property (milestone = *can the setUp run*). It does
  NOT yet mean a bug was confirmed — the payoff test is to inject a real bug-specific property
  on Book / FastSettlementV3 and see if Echidna falsifies it.
- panoptic/recall NO_RUN is a build failure shared with forge/ItyFuzz, not an Echidna-specific
  limitation (can be confirmed with a `fuzz_foundry.py --floor` check if needed).

**Files:** `run_echidna_foundry.py`, `echidna_foundry_report.json`. Binary: `/data/marcusliow/tools/echidna/echidna` (2.3.2).
