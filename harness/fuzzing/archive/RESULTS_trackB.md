# Track B — real-world confirmation via deployment reuse (`fuzz_foundry.py`)

**Reframe (from `archive/PROBLEM_realworld_harness.md`):** for real-world Solodit contracts the wall is
**deployment**, not fuzzing. An LLM can't reconstruct a 130-line `setUp()` (proxies, roles, deps,
funded actors). But **the audit repo already ships that `setUp()` in its own tests.** So instead of
writing an Echidna harness that deploys from scratch, reuse the repo's deployment.

## What I built

`fuzz_foundry.py`: clone finding's repo → **locate the repo test contract whose `setUp()` deploys/
reaches the target** → LLM writes a **Foundry invariant test that `is <TestBase>`** (inherits the
deployment for free) + an `invariant_*` oracle for the finding → run `forge test` → parse
(broken invariant = CONFIRMED). Compile-floor fallback measures whether the base at least deploys+fuzzes.

## What was proven ✅

- **The deployment wall is clearable.** Inheriting `PSMTest` and running `forge test` deploys the
  entire PSM system (USDC mock, YuzuUSD, StakedYuzuUSD, PSM-behind-proxy, roles, approvals) and the
  Foundry invariant fuzzer drives it — measured **256 runs × 128,000 calls**. The old Echidna path had
  this contract at HARNESS_FAILED / 0%.
- **Foundry, not Echidna, is required here.** Echidna's hevm rejects cheatcodes these setups use
  (`vm.createWallet` → `BadCheatCode`); `forge test` supports them all + has a native invariant fuzzer.
- **A reusable test base exists for 6/6 targets** (the locator finds one for every finding, incl.
  Book→CLOB test, RiskEngine→its own harness, FastSettlementV3 under `contracts/test/`).

## Where it hits new walls ⚠️ (honest)

End-to-end on the 6-finding benchmark: **1/6 deploys+fuzzes (PSM), 0/6 CONFIRMED.** Three compounding
obstacles, each real:

1. **Bases are not trivially inheritable (5/6).** Only `PSMTest` inherits cleanly. The others break a
   *trivial* `is Base` contract: `CLOBAmendIncreaseTest` (msg.value in non-payable context),
   `AdminPanelTest`, `IntegrationTestBase` (per-directory `@openzeppelin` remapping), abstract members,
   constructors. Each needs bespoke handling (placement, remappings, choosing a concrete base,
   implementing abstract methods). One repo (panoptic) hit an environment/network error compiling.
2. **Oracle authoring is the new hard problem.** Even where the base deploys (PSM), gpt-4o could not
   write a *compiling, meaningful* invariant for the nuanced finding
   ("`_redeem()` bypasses yzUSD pause restrictions"): it referenced an out-of-scope enum and fell back
   to a hollow `bool paused = true; assert(!paused)` placeholder. Interface grounding stopped the
   member hallucination but not the semantic gap.
3. **Some targets are the wrong entity.** `Book` is a `struct`, not a contract (fuzz CLOB instead);
   `SubnetActorCheckpointingFacet` is a diamond facet (reached via the diamond proxy). MANDO flagged
   things that aren't standalone-deployable.

## Honest conclusion

Deployment reuse is the **right architecture** and clears the #1 documented bottleneck *in principle*
(PSM proves it). It does **not** yield turnkey auto-confirmation of arbitrary protocol bugs, because
(a) each repo's test base needs bespoke plumbing to inherit, and (b) writing a correct invariant for a
custom multi-contract bug is itself hard — the honest prior (pro invariant work is human-authored)
holds. The realistic automation target is **"auto-deploy the system and hand a human / stronger model a
working, compiling invariant scaffold,"** not fully-automatic confirmation. `fuzz_foundry.py` is that
scaffold generator; today it delivers it cleanly for cleanly-inheritable bases (PSM) and honestly
reports NO_TEST_BASE / HARNESS_FAILED / DEPLOYED_NO_ORACLE otherwise instead of a fake 0%-coverage pass.

## Concrete next steps (ranked)

1. **Base-inheritability layer** (biggest unlock): place the invariant *next to* the base, inherit the
   repo's remappings, prefer a **concrete non-abstract** base with a no-arg constructor, and detect/skip
   abstract-or-constructor bases. This alone likely takes deploy+fuzz from 1/6 toward the ~4/6 whose
   bases are structurally usable.
2. **Target remapping**: if the flagged entity is a struct/library/facet, retarget to the contract that
   uses/owns it (Book→CLOB) before locating a base.
3. **Oracle library, not free-form**: give the LLM a menu of *parameterised, known-compiling* invariant
   templates (conservation/solvency, role-gated-action-must-revert, monotonicity, no-forbidden-state)
   and have it *select + fill* rather than author from scratch. Compiles reliably; catches whole bug
   classes.
4. **Human-in-the-loop handoff**: when steps 1–3 leave DEPLOYED_NO_ORACLE, emit the compiling scaffold
   (`MandoInvariant is <Base>` with the finding text as a comment) for a human to finish — this is the
   pragmatic industry reality.

**Files:** `fuzz_foundry.py` (module), `foundry_report.json` (last run), `archive/PROBLEM_realworld_harness.md`
(the reframed problem). Reuses `fuzz_finding.py` (clone/locate) and `agent.py` (LLM/interface).

---

## UPDATE (2026-07-05) — base-inheritability fixed + broad generalization test

**Two bugs were blocking base inheritance (found by diagnosing the floors):**
1. **Leftover generated files poisoned the build** — stale `EchidnaHarness_gen.sol` from earlier
   project-mode runs sat in `contracts/` and broke `forge build` for the whole project. Fix:
   `scrub_generated()` removes them before every run.
2. **Whole-project `forge build` failed on unrelated broken files** (repo scripts/mocks). Fix: compile
   + run in ONE `forge test --match-contract MandoInvariant --no-match-path 'script/**'` (only builds
   what the matched test needs, skips broken `script/`). Also place the invariant **next to the base
   file** so its relative imports + remappings resolve identically, and added a **`--floor`** mode
   (minimal inheriting invariant, NO API) to isolate base-inheritability.

**Effect on the original 6:** DEPLOY+FUZZ **1/6 → 4/6** (Book, FastSettlementV3, Market, PSM). Running
the full LLM-oracle path: 3 → DEPLOYED_NO_ORACLE, **Market → a real compiling invariant**
(`invariant_EMAAccuracy`, STATIC_ONLY), 0 CONFIRMED, 2 fail (recall = dead repo missing @openzeppelin;
panoptic base won't inherit). vs old Track B's **0/6 useful**.

**Broad generalization — 28 NEW distinct audit repos** (one finding each, sampled across
code4rena / sherlock / Cyfrin, floor-tested in parallel via a Workflow):

| outcome | n/28 | notes |
|---|---|---|
| **BASE_DEPLOYS** (works) | **5** | dinari, dyad, unitas, ai-arena, pt-v5-cgda |
| BASE_FAIL (base found, won't compile) | 8 | mostly **fixable**: missing @openzeppelin / forge-std / uniswap deps, solc version |
| NO_TEST_BASE | 9 | Foundry repo but target not directly tested (often a lib/util) |
| NO_FOUNDRY (out of scope) | 6 | Hardhat/Truffle repos — approach N/A |

- **78% (22/28) were Foundry projects**; of those, **22% (5/22) deploy+fuzz directly**.
- **Combined (34 distinct real-world findings): 9/34 = 26% now DEPLOY+FUZZ**, vs ~1/34 (3%) with the
  old Echidna project path. **~8× improvement in reaching a live fuzzing state on real audit code.**

**Actionable failure taxonomy (ranked by fixability):**
1. **BASE_FAIL (29%) — highest leverage.** Almost all are missing-dependency / remapping / solc-version
   issues. Running `forge install` / `npm install` / `soldeer install` + pinning the repo's solc after
   clone would recover several. (`fuzz_finding.clone_repo` only does `git submodule update`; many repos
   use npm/soldeer deps instead.)
2. **NO_TEST_BASE (32%).** The flagged target is a library/util not tested directly → retarget to the
   contract that *uses* it, or broaden the base search to transitive references.
3. **NO_FOUNDRY (21%).** Out of scope for Foundry; would need a Hardhat/generic path.
4. **Oracle authoring** — even where it deploys, the bug-specific invariant usually doesn't compile
   (DEPLOYED_NO_ORACLE). The oracle-template library (select+fill known-compiling invariants) is the
   next lever to turn deployments into CONFIRMs.

**Honest bottom line:** the deployment wall — the thing that made real-world fuzzing ~0 — is now
cleared for ~1/4 of arbitrary audit findings and ~1/2 of the cases where a directly-testable Foundry
base exists. Confirming the *specific* bug remains gated on oracle authoring (next), but the pipeline
now reliably reaches a live, fuzzing deployment on real protocol code, which it previously almost never
did. Broad-run artifacts: the 28-repo Workflow journal + `foundry_oracle6.json`.

---

## LEVER #1 — dependency auto-install (`ensure_deps`, 2026-07-05)

Most BASE_FAIL cases were missing-dependency compile errors, so `fuzz_foundry.py` now runs, after
clone and before compiling: **git submodule update** (lib/forge-std, openzeppelin), **npm / pnpm
install** (repos whose remappings point at `node_modules/`; pnpm uses `--shamefully-hoist` for a flat
layout), **`forge soldeer install`**, and **`forge clean`** (stale-cache repos literally error "Run
forge clean"). Also set **`FOUNDRY_INVARIANT_FAIL_ON_REVERT=false`** so a random reverting fuzz call is
not miscounted as an invariant failure — this both recovers repos and makes any future CONFIRMED sound
(a broken assert, not an unrelated revert). Flags: `--no-install`, `--dep-timeout`. Tools present:
npm 9, pnpm 10, node 18, forge soldeer; npm registry + github reachable.

**Recovered 3 of 8 BASE_FAIL** on the broad set: `stader/VaultProxy` + `volt/ScalingPriceOracle` (npm/
submodule deps), `Cyfrin/foundry-defi-stablecoin/DSCEngine` (forge clean + fail_on_revert). Remaining 5
are genuine long tail: pnpm **monorepo workspace** (revolution), **Solc 0.8.18** repo compile bugs
(maia, flex), forge-std not declared as a submodule (zaros), npm workspace OZ resolution (taiko).

**Deploy+fuzz progression on the 34-finding real-world set:**

| stage | deploy+fuzz | note |
|---|---|---|
| old Echidna project path | ~1/34 (3%) | write harness from scratch — almost never deploys |
| base-inheritance fix | 9/34 (26%) | inherit repo test setUp() |
| **+ dependency auto-install** | **12/34 (35%)** | broad 8/28 (36% of Foundry repos) + original 4/6 |

**~12× over the original Echidna path.** Still gated on **oracle authoring** for CONFIRMs (lever #2:
the oracle-template library).

---

## LEVER #2 — NO_TEST_BASE (retargeting) + NO_FOUNDRY (foundry synthesis) (2026-07-05)

Attacked the two structural buckets.

**Feature A — broaden the locator + retarget.** `find_test_base` now (a) searches for the target OR any
concrete contract in its file OR any concrete contract that **inherits** it, so an
abstract/library/struct/interface target retargets to a deployable child (e.g. salty's
`abstract StakingRewards` → the concrete `Staking`, located as `SharedRewardsTest`); (b) matches tests
that **import** the target file; (c) fixed a real bug — the old regex matched the word "contract" in
**comments/prose** (`// this contract allows…` → bogus "allows"/"with" targets); now comments are
stripped and a declaration must be followed by `is`/`{`; (d) matches the invariant's **pragma** to the
base's; (e) reads are UTF-8-tolerant (some repos have non-UTF-8 bytes — was crashing).

**Feature B — NO_FOUNDRY.** `ensure_foundry_project` synthesizes a minimal `foundry.toml` for repos
that ship **Solidity tests but no foundry.toml** (dapptools / plain-forge) — this recovered
**`makerdao/dss`** (a Solidity 0.5.12 dapptools repo → `JoinTest` deploys+fuzzes). Repos with only
JS/TS tests (Hardhat/Truffle) now get the precise verdict **`NO_SOLIDITY_TESTS`**: their deployment
lives in JavaScript and cannot be inherited into a Solidity harness — an honest structural limit, not a
bug.

**Measured on the same 28 repos (before → after all fixes):** DEPLOY+FUZZ **5/28 (18%) → 9/28 (32%)**.
New deployers: `DSCEngine` (forge clean + fail_on_revert), `VaultProxy`/stader + `ScalingPriceOracle`/
volt (dep-install), **`dss`/join (Feature B)**. **Combined 34 findings: 13/34 = 38%.**

| stage | deploy+fuzz |
|---|---|
| old Echidna path | ~1/34 (3%) |
| base-inheritance | 9/34 (26%) |
| + dependency install | 12/34 (35%) |
| + retargeting / foundry-synthesis / hardening | **13/34 (38%)** |

**Honest read on the two features.** Feature B clearly works (recovered dss, a real dapptools repo) and
adds a precise verdict for the ~15% of findings that are pure-JS repos. Feature A **broadens and hardens
the locator** (import-aware search, retargeting, the comment-match bugfix, encoding safety) — a general
correctness win — but its *net new deploys* on this sample were limited: the retargeted abstract-base
cases (salty) located a base that then failed on a **test-base constructor**, and most remaining
`NO_TEST_BASE` targets (Merkle, PoolCommons, ThrusterTreasure, diamond facets) are **genuinely not
deployed by any test** — retargeting can't help when no inheritor/user has a test either. That is the
real ceiling: a chunk of audit targets simply aren't dynamically testable without a human writing a
deployment. The remaining `BASE_FAIL` long tail is pnpm **monorepo workspaces** (revolution), forge's
incompatibility with some **Solc 0.8.18** repos (maia, flex), and unusual dep layouts (zaros, taiko).

**Net:** the two most-fixable structural buckets are addressed; the deploy frontier moved 26%→38% across
this session's levers, and what remains is largely structural (untested targets, JS-only repos) rather
than plumbing. The next real gain is **lever #2-oracle** (templates) to convert the 38% that deploy into
actual CONFIRMs.
