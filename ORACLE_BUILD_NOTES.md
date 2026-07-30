# Oracle Generation — Build Notes

*Plain-language running notes on what we're building, what it is, and why. Updated as we go.
Hand this file to Claude at the end and it can turn it into a clean writeup of what we built.*

---

## What we're building (in one breath)
A smarter way for the system to **automatically write the "bug-check"** for a real-world smart-contract
vulnerability — so it can *prove* the bug by itself, without a human writing the check.

## Why we're building it
Our pipeline already does the hard parts: it takes an audit finding, clones the real project, **deploys**
it (by reusing the project's own test setup), and **fuzzes** deep into the code. The one thing it can't do
reliably is write the **oracle** — the check that says *"this is the bug."* Right now it only succeeds on
about **1 in 6** even for *simple* bugs. That's the last missing link, so it's what we're fixing.

## The key terms (so anyone can read this)
- **Oracle** = the "this must never happen" check. The fuzzer *runs* the contract; the oracle *decides* if
  something went wrong. No oracle = the fuzzer sees nothing.
- **Negative control** = our way of proving an oracle is *real*: it must **fail on the buggy code** and
  **pass once the bug is fixed**. If it fails either way, it's a false alarm and we throw it out. This is
  our secret weapon — it's free, automatic, and no other system in the research has it.
- **RAG (retrieval)** = instead of asking the AI to invent an oracle from a blank page, we **hand it a
  similar, proven oracle to copy and adapt.** Much higher success rate.
- **crytic-properties** = a free library (~170 ready-made checks for standard token/vault contracts) from
  Trail of Bits, a top security firm. We use it as high-quality examples to feed the AI.
- **Best-of-N** = generate several oracle attempts, run each through the negative control, and **keep only
  the one that's verified real.** Cheap, because verification is free.

## The approach (two pieces that work together)
1. **RAG** — give the AI a similar, proven oracle to adapt (raises the odds each attempt is good).
2. **Best-of-N + verify** — make several attempts, keep only the negative-control-verified one (guarantees
   we only ever trust a real result, and grows our library of good oracles automatically).

## Why NOT fine-tune an AI model (for now)
We researched it (July 2026). The evidence says fine-tuning a custom model for this doesn't beat a strong
general model + RAG — one system trained on 500,000+ contracts still only got ~44% right. So we're using
RAG first. Our verified oracles are more useful as a *library to look things up in* than as training data.

---

## Build log
*(newest entries at the bottom; each entry = what we did + why)*

### 2026-07-20 — Starting point
- **Where we are:** pipeline deploys + fuzzes real contracts and has the negative-control verifier working
  (0 false positives). First verified real-world bug caught: **Book H-01** (a broken linked-list pointer in
  the gte-clob order book).
- **The problem, measured:** on 6 hand-picked *simple* bugs, only **1** produced a verified confirmation.
  The rest: the AI couldn't write a sound oracle. So oracle generation is the bottleneck.
- **Decision:** build RAG + best-of-N next (full reasoning + research citations in `ORACLE_GEN_PLAN.md`).
- **Next:** assemble the oracle library (crytic-properties + our verified oracles) and add retrieval.

### 2026-07-20 — Step 1: built the oracle library (RAG corpus)
- **what:** assembled a searchable library of ~231 example oracles (`harness/fuzzing/oracle_corpus/corpus.json`,
  built by `build_oracle_corpus.py`). Sources: Trail of Bits **crytic-properties** (230 reusable checks for
  ERC20 tokens, ERC721 NFTs, ERC4626 vaults, and fixed-point math) + our own **verified Book H-01 oracle**.
- **why:** this is the library the AI will "look things up in" — instead of inventing an oracle from a
  blank page, it retrieves a similar proven one and adapts it. It's the foundation the rest builds on.
- **result:** 231 entries, each with a plain-English description + the real Solidity code. Notably it
  includes `verify_sharePriceInflationAttack` — the exact reference for a vault inflation bug we failed on
  before (GTL 64844). The library also **grows itself**: every future negative-control-verified oracle gets
  added, so it gets smarter as we confirm more bugs.
- **next:** step 2 — retrieval (find the most similar entry for a new finding) + wire it into the prompt +
  best-of-N.

### 2026-07-20 — Step 2: retrieval + wired RAG into the generator + best-of-N
- **what (3 pieces):**
  1. **Retrieval** (`oracle_rag.py`): for a new finding, embed its title + vulnerable-code snippet
     (OpenAI `text-embedding-3-small`) and return the top-k most similar library oracles by cosine
     similarity. Embeddings are computed once and cached to disk (`corpus_emb.npy`), auto-rebuilt only
     when the library changes.
  2. **Wired it into the prompt** (`fuzz_foundry.build_invariant_prompt`): the closest proven
     oracle(s) are now injected as a **"REFERENCE ORACLE(S)"** section the AI adapts, instead of
     inventing from a blank page. A **similarity threshold (0.45)** gates it — a weak/tangential match
     injects nothing (so we never mislead the AI), and generation falls back to the old no-RAG behaviour.
     A `--no-rag` flag turns it off for A/B comparison.
  3. **Best-of-N** (`--best-of N`): generate N *independent* oracle candidates and **stop at the first
     one the negative control VERIFIES**; otherwise keep the best-ranked fallback. This is the cheap
     high-leverage win — verification is free, so more attempts ≈ higher yield at pure compute cost.
     `--best-of 1` reproduces the exact previous behaviour.
- **why:** these two levers (RAG + best-of-N) are the top evidence-backed way to raise oracle yield
  (PropertyGPT recipe), and they compound: RAG makes each attempt better, best-of-N takes more shots.
- **result / eyeball:** retrieval is sensible — for the **GTL inflation attack** (a bug we *failed* on
  before) it retrieves the **exact** `verify_sharePriceInflationAttack` property (sim 0.54); for the PSM
  redeem/pause bypass it retrieves the ERC4626 redeem properties (0.52). For bugs *outside* the library's
  coverage (custom order-book structures, protocol-specific shutdown), matches are weak — the known
  coverage gap our verified-oracle library fills over time.
- **next:** the live test — re-run **GTL 64844** with RAG + best-of-3. Previously it failed (the AI
  guessed an inflation formula the negative control rejected); the goal is a negative-control-VERIFIED
  confirmation now that it's handed the proven property. Then A/B RAG-vs-no-RAG to prove the lift.

### 2026-07-20 — First live test: 4 blockers fixed, Book still verifies, GTL honestly fails
Ran the new RAG + best-of-N path end-to-end. Peeling the onion, we hit and fixed four separate
blockers — most were **infrastructure/prompt bugs, not the AI's oracle logic**:
1. **Clone timed out** (a big repo's git submodules took >10 min) → the run crashed before generating
   anything. Fixed by giving the clone more time.
2. **The project wouldn't compile** — the timed-out clone left some dependencies (solady, permit2)
   half-downloaded. Fixed by force-repairing submodules, and hardened the installer so a partial
   download **self-heals** on the next run instead of silently failing forever.
3. **The AI's tests reverted during setup** — it wasn't funding the test accounts. Root cause was
   *ours*: the base project's funding helpers (`_mintAndApprove`, ...) were **hidden from the AI**
   (our code skipped "internal" helpers) **and** a prompt rule wrongly told it "never call functions
   starting with `_`" — which is exactly what those helpers are named. Fixed both: we now show the AI
   the funding helpers and tell it to use them.
4. **The AI hallucinated the contract's API** — the retrieved reference oracle (a standard vault
   property) made it *assume* the target had standard vault functions (`deposit`, `mint`, ...) that it
   doesn't. Fixed the prompt: "the reference is a PATTERN only; every function name must come from the
   target's REAL interface." Also banned two recurring syntax mistakes (`assert(x, "msg")`, calling
   `.safeTransfer` on a bare address).
- **result:**
  - **Book (our known-good bug) still CONFIRMS**, negative-control VERIFIED — on the FIRST try now,
    because RAG hands it its own proven oracle as the template. So the rebuild didn't break anything.
  - **GTL (the inflation bug) honestly fails** — and we proved *why*: GTL is a non-standard "vault"
    with **no deposit function and no test-reachable way to mint its shares** (you'd need the whole
    perps liquidity lifecycle). This is a genuine "complex bug" the research predicted RAG alone won't
    crack — not a pipeline defect. Good to know the pipeline *fails honestly* here rather than
    inventing a fake confirmation.
- **takeaway:** RAG helps most when the bug's contract resembles the library (tokens/vaults/math with
  real deposit/redeem entry points). For exotic custom contracts, retrieval can even mislead — so the
  next measurement should be a **batch A/B on in-corpus, tractable findings**, not one hard case.
- **next:** batch A/B — run several deploy-able, in-corpus findings BOTH ways (no-RAG single-shot vs
  RAG + best-of-3) to measure the real yield lift.

### 2026-07-20 — 2nd order-book bug confirmed + made the verifier work on BIG contracts
- **what:**
  1. Confirmed a **second** order-book bug (CLOB M-03, "removing the tail order doesn't fix the tree")
     — same class as our verified Book bug. The oracle fired (CONFIRMED). This shows the approach
     **generalizes within a class**: RAG retrieved Book's own proven oracle as the template.
  2. Rebuilt the **negative control** (our soundness verifier). Before, it applied the fix by asking
     the AI to re-type the WHOLE corrected file — which silently **truncates on big contracts**
     (CLOB.sol is ~1,000 lines), so we could never verify a confirmation on a large file. Now it asks
     for a tiny **search/replace patch** (only the changed lines) and applies it programmatically —
     works at any file size. Full-file rewrite kept only as a fallback for small files.
- **why:** "CONFIRMED" is only trustworthy if the negative control can VERIFY it (fail-on-buggy +
  pass-on-fixed). The truncation bug was blocking verification on exactly the big real-world contracts
  we care about.
- **result:**
  - **Book still CONFIRMS + VERIFIED sound** through the rewrite — no regression on the gold standard.
  - **CLOB M-03 CONFIRMS but stays UNVERIFIED** — honestly. Two reasons: the AI's patch didn't match
    the file verbatim, and this fix is genuinely hard to auto-apply ("implement a new function"). The
    pipeline does NOT upgrade it to "sound" — it fails honestly, which is the whole point.
- **honest state:** 2 real-world bugs now reach CONFIRMED; **1 is negative-control-VERIFIED** (Book).
  The remaining gaps are (a) some fixes are too complex to auto-apply (verbatim-match brittleness — a
  future refinement: whitespace-tolerant matching), and (b) some bugs (GTL) aren't test-reachable at all.
- **next:** broader **batch A/B** (RAG + best-of-N vs no-RAG single-shot) across deploy-able, in-corpus
  findings to measure the yield lift — scope is a cost decision for Marcus.

### 2026-07-20 — A/B result: RAG did NOT help on this batch (and hurt one case). Important.
Ran the planned A/B: 6 in-corpus findings, each BOTH ways — old pipeline (single-shot, no RAG) vs new
(RAG + best-of-3). **Headline: 0 verified confirmations in EITHER arm; RAG produced no lift and
regressed one case.**

| finding | class | baseline (old) | treatment (RAG+best-of-3) |
|---|---|---|---|
| 64874_CLOB | order-book | CONFIRMED (unverified) | **STATIC_ONLY (worse)** |
| 64870_CLOB | order-book | DEPLOYED_NO_ORACLE | DEPLOYED_NO_ORACLE |
| 64851_GTELaunchpadV2Pair | token/AMM | DEPLOYED_NO_ORACLE | DEPLOYED_NO_ORACLE |
| 64868_LaunchToken | token | STATIC_ONLY | STATIC_ONLY |
| 64860_Distributor | vault/rewards | DEPLOYED_NO_ORACLE | DEPLOYED_NO_ORACLE |
| 65015_PSM | vault (redeem) | DEPLOYED_NO_ORACLE | DEPLOYED_NO_ORACLE |

- **What it means (honest):**
  - **5 of 6 findings were IDENTICAL in both arms** — RAG changed nothing, even though 4 of them got a
    reference injected. The bottleneck for these bugs is NOT "lack of a reference." It is that the AI
    **can't express the specific property** (DEPLOYED_NO_ORACLE, 3/6) or **writes an oracle that
    doesn't fire** (STATIC_ONLY, 2/6). A reference for a *different* bug fixes neither.
  - **RAG HURT 64874.** It was handed Book's proven oracle (a back-pointer check) as the reference, but
    64874's bug is a *different* property (a tree not shrinking when the tail is removed). The reference
    **anchored** the AI to check the wrong thing → its oracle held (didn't fire) → STATIC_ONLY. The
    no-RAG arm, reasoning freshly, fired (CONFIRMED). All 3 best-of-3 RAG shots failed to confirm while
    1 no-RAG shot succeeded — so this is systematic, not just noise.
  - This matches the GTL lesson: **RAG helps only when the retrieved oracle is for the SAME bug/property
    (Book's self-match: perfect). A topically-close-but-different reference anchors the AI wrong and can
    hurt.** Cosine similarity of text (0.47 here) is NOT a reliable proxy for "same property."
- **caveat:** N=6, single run per arm, moderate corpus matches (0.39–0.58) — suggestive, not definitive.
  But the pattern (no lift + a systematic regression) is consistent with GTL.
- **revised takeaway for the plan:** RAG's real value today is narrow — *recognize a bug we've already
  verified and reuse its exact oracle* (the self-growing corpus), not transfer standard token/vault
  properties to custom bugs. The bigger yield lever is the **property-expression + exploit-setup**
  bottleneck (why 5/6 can't produce a firing oracle) — i.e. the plan's T1.3 (internal-testing for
  non-getter state; stateful/invariant mode for multi-step bugs), not more RAG.
- **next (decision for Marcus):** (a) make RAG safe — only inject near-duplicate/same-property matches
  (raise the bar well above 0.45) or reframe the reference as a class hint, AND (b) shift effort to the
  property/setup bottleneck (T1.3) rather than more retrieval.

### 2026-07-20 — Diagnostic verdict: the fix is CONTEXT + PLANNING, NOT stateful fuzzing
Captured the real generation trajectory (every attempt's generated code + forge revert) for 3 failing
findings, then ran a 7-agent workflow (diagnose → adversarially verify → synthesize) that cross-checked
each claim against the actual repo source. **All 3 fail the same way: they REVERT in setup, never
reaching the vulnerable state.** But the right FIX differs by case, and — importantly — **stateful /
invariant fuzzing is NOT the answer for any of them** (all verified): each precondition is a *privileged,
deterministic, one-time setup* a bounded random-sender fuzzer can't stumble into.

| finding | why it can't reach the bug | fix (verified) |
|---|---|---|
| 65015_PSM | pranks `admin` to call `pause()`, but admin lacks `PAUSE_MANAGER_ROLE` → `AccessControlUnauthorized`. (Also: user never funded with styz shares.) | **context**: give the model the base's ROLE MAP (admin can self-grant) + the happy-path funding idiom |
| 64851_GTELaunchpadV2Pair | doesn't know the repo's swap idiom to accrue fees (deal→getAmountsOut→transfer→swap); skips it / miscalls the existing `_attemptSmallSwap` helper | **context**: surface the base's setup idiom / `this._attemptSmallSwap(amt)` |
| 64868_LaunchToken | has all the pieces (launchpad actor, unlock, getter) but ORDERS them wrong: must seed shares WHILE locked, THEN unlock, THEN trigger. One wrong order even produced a **spurious CONFIRMED** (confirmed on a setup assert, not the bug). | **planning**: force an explicit state-to-reach + legal ordered sequence + invariant |

- **verdict — build order:**
  1. **`better-precondition-actor-context` FIRST** (pure prompt/context fix, no new machinery, verified to fix 2/3): inject into the generator (a) the base's **role map** (who holds/administers which role, how to self-grant) and (b) the repo's **precondition-establishing idioms** — which are *already present in the base's own passing tests* (funding, fee-accrual, role setup). The single richest untapped context source is **the repo's existing test suite.**
  2. **`plan-first-agentic` SECOND** (covers the ordering case 64868 + guards incomplete setup): make the model output state-to-reach + exact legal sequence + the invariant BEFORE coding, then generate from that plan.
  3. **De-prioritize stateful/invariant fuzzing** — the evidence says it won't reach these privileged, deterministic preconditions. (Corrects the earlier hypothesis.)
- **also flagged:** the pipeline can emit a **spurious CONFIRMED** when a *setup* assertion breaks instead of the bug (64868 attempt 2). The negative control catches this ONLY if the fix can be applied; when it can't, we currently report CONFIRMED-unverified — honest, but don't over-trust an unverified CONFIRMED. A cheap guard: put bug-triggering assertions in a form that can't be satisfied by setup asserts.

### 2026-07-20 — Built lever #1 (precondition/actor context). Partial win; needs lever #2.
- **what:** two new context blocks in the generation prompt, both MINED FROM THE REPO'S OWN TESTS:
  (1) `_role_map` — from the base's `grantRole()` calls: which test actor holds which role, plus the
  target's `onlyRole`-gated functions, plus the rule "prank a holder, or self-grant via admin";
  (2) `_relevant_test_idiom` — scores the repo's OWN passing tests against the finding and injects the
  best-matching one as a "copy this setup choreography" example. Plus a trust fix: the prompt now
  mandates `require()` for setup preconditions vs `assertEq/assertTrue` ONLY for the bug property
  (so a broken SETUP check reverts instead of faking a CONFIRMED).
- **unit check:** extractors surface exactly the diagnosed gaps — PSM role map lists
  `redeem/createRedeemOrder requires USER_ROLE`, `fillRedeemOrders requires ORDER_FILLER_ROLE` + the
  right holders; 64851 idiom surfaces the `deal→getAmountsOut→transfer→swap` fee-accrual choreography.
- **end-to-end result (3 diagnosed findings, RAG+best-of-3):**
  - 65015_PSM: DEPLOYED_NO_ORACLE → **STATIC_ONLY** — the auth blocker is CLEARED (setup no longer
    reverts), but the model wrote the WRONG property (test_CancelRedeemOrders, not pause-bypass) so it
    doesn't fire.
  - 64851_Pair: DEPLOYED_NO_ORACLE → DEPLOYED_NO_ORACLE, but reverts moved DEEPER (no-swap →
    INSUFFICIENT_LIQUIDITY/subtraction): the idiom got it doing the swap, just botching amounts.
  - 64868_LaunchToken: STATIC_ONLY → STATIC_ONLY (expected — needs planning/ordering, not context).
    The neg-control correctly REJECTED a spurious CONFIRMED here — trust guard holding.
- **verdict:** lever #1 does its job (clears the reach-authorization blocker, advances the idiom) but is
  NOT sufficient alone — **0 new confirmations**. The remaining gaps are exactly what lever #2 targets:
  picking the RIGHT property, getting setup MECHANICS exact, and ORDERING. Build lever #2 (plan-first:
  force state-to-reach + exact legal sequence + the specific invariant, then generate from the plan) and
  run #1+#2 together.
- **next:** lever #2 (plan-first agentic), then re-measure #1+#2 combined on the same findings.

### 2026-07-20 — Lever #2 (plan-first) built + a long fix-iterate cycle. Honest: reach improved, 0 new confirms.
- **what:** built lever #2 (plan-first: the model must emit VULNERABLE STATE -> ordered SETUP SEQUENCE
  (with the authorized actor per step) -> TRIGGER -> the exact PROPERTY, THEN code from that plan), and
  ran a diagnose-fix-rerun loop that fixed **9 general pipeline bugs** (each helps every finding):
  1. role map now scans the DEPLOYED contracts (not just the target);
  2. ...and resolves the INHERITANCE chain (access-control declared in a parent, e.g. pause());
  3. planner now inserts an explicit grantRole step for a role NO actor holds;
  4. deterministic code sanitizer: `assert(x,"msg")` -> `assertTrue(x,"msg")` (the model kept emitting it);
  5. prompt rule: build dynamic arrays (`new uint256[](1); a[0]=x`), not `[x]`;
  6. prompt rule: "must revert" property via `try/catch` + `assertTrue(!ok)`;
  7. role map now shows HOW to reference each role constant (public `c.ROLE()` vs internal literal
     `keccak256("ROLE")`) -- an internal constant can't be `c.ROLE()` (was a compile error);
  8. planner + repair rule: apply RESTRICTIVE states (pause/shutdown) LAST -- they block the deposits/
     orders you still need (PSM was pausing before depositing -> ExceededMaxDeposit);
  9. idiom retrieval now injects the test that EXERCISES the vulnerable function (e.g. test_FillRedeemOrders)
     and injects 2 of them, for fuller setup coverage.
- **final cumulative measurement (4 findings, all fixes, best-of-3, max-repairs 4):**
  | finding | original | now |
  |---|---|---|
  | 65015_PSM | DEPLOYED_NO_ORACLE | STATIC_ONLY (now compiles, grants role, pauses, deposits, reaches trigger -- but property doesn't fire; setup still incomplete + try/catch masks a setup-revert as "held") |
  | 64851_Pair | DEPLOYED_NO_ORACLE | DEPLOYED_NO_ORACLE (still botches the exact UniV2 swap-amount math) |
  | 64868_LaunchToken | STATIC_ONLY | STATIC_ONLY (neg-control REJECTED 2 spurious confirms -- trust guard working) |
  | 64869_Book | CONFIRMED+VERIFIED | CONFIRMED+VERIFIED (no regression through any change) |
- **honest verdict:** **0 new verified confirmations** on the 3 hard findings. What DID improve: the
  pipeline now REACHES far deeper into complex multi-step reproductions (PSM went from instant
  auth-revert to reaching the trigger), and the general fixes raise the floor for every future attempt.
  What did NOT: converting a complex multi-step reproduction into a VERIFIED confirmation. The remaining
  wall is the LAST MILE -- getting ~6 exact setup steps (right ids, liquidity, ordering) AND a
  non-masking property correct in a single generation. With excellent context now provided, **the model
  (gpt-4o) is the bottleneck, not the scaffolding.** Trust is intact (0 false positives; neg-control
  actively rejects spurious confirms; Book stays verified).
- **realistic next levers (not yet done):** (a) crank best-of-N much higher (10-20) -- the negative
  control is FREE and SOUND, so more samples + verifier-filter may eventually land a correct repro
  ("loop until verified"); (b) try a stronger model for generation; (c) fetch the real PoC (not in our
  data); (d) tighten the try/catch masking (require the revert reason to match, so a setup-revert
  can't read as "property holds"). Fine-tuning still deprioritized.

### 2026-07-20/21 — best-of-N (loop-until-verified) + neg-control fix-repair. Two ceilings identified.
- **what:** ran best-of-15 (the free negative control filters to keep only a VERIFIED-sound candidate),
  then added a **fix-repair loop** to the negative control (if the auto-applied fix doesn't compile,
  feed the error back and retry) + a "don't invent identifiers / mind interface types" guard.
- **result on the 3 hard findings:**
  - **65015_PSM -> CONFIRMED (reproduced!), but UNVERIFIED.** best-of-N reliably lands a candidate that
    fires on the buggy code -- a real reproduction of the pause-bypass (huge jump from "can't set up").
    BUT the negative control can't verify it: the audit fix needs `!_vault0.paused()`, and `_vault0` is
    typed `IERC4626` (no `paused()`), so the auto-fix won't COMPILE even after 3 repair rounds. The model
    can't infer the right cast/import.
  - **64868_LaunchToken -> STATIC_ONLY.** best-of-15 produced ~5 confirming candidates; the negative
    control REJECTED every one as a false positive. Trust guard flawless.
  - **64851_Pair -> DEPLOYED_NO_ORACLE.** never fired in 15 tries (exact UniV2 swap math is the wall).
  - **Book -> CONFIRMED+VERIFIED** throughout (no regression).
- **two ceilings, both now explicit:**
  1. **Reproduction** of a complex multi-step bug: best-of-N + our context/plan scaffolding CRACKS this
     for PSM (it reproduces). Cost: ~5-15 samples. This lever WORKS.
  2. **Verification** (auto-applying a compiling, correct fix for the negative control): this is now the
     binding constraint for complex bugs. Applying the audit fix correctly is nearly as hard as writing
     the repro, and interface-typing (IERC4626) defeats the auto-fix. The fix-repair loop helps simpler
     cases but not PSM's typing.
- **honest bottom line:** the pipeline now REPRODUCES a real non-order-book audit bug (PSM) and stays
  perfectly honest (0 false positives; 64868's FPs all rejected). It cannot yet self-VERIFY complex
  reproductions, because the fix-application subproblem + the gpt-4o ceiling block it.
- **realistic next options:** (a) HUMAN-IN-THE-LOOP verify the CONFIRMED-unverified repros (PSM is a
  genuine reproduction a human can certify in minutes); (b) give the fix-generator the deployed-contract
  TYPES so it can cast/import correctly (moderate build, may unblock IERC4626-style cases); (c) stronger
  generation model. Diag tools kept: `diag_capture.py`, `diag_negfix.py`.

### 2026-07-21 — Wired the entry point + fixed a CRITICAL soundness hole (A1-A3)
A 9-agent adversarially-verified review of the pipeline (full ranked plan in
`harness/fuzzing/PIPELINE_IMPROVEMENT_PLAN.md`) found a real false-positive channel. Three fixes:

- **Phase 0 (entry point):** `fuzz.py`'s real-world flow only ran the deploy check + ItyFuzz +
  Echidna — it **never called the oracle generator**, so levers/best-of-N/negative-control were
  unreachable from the entry point. Now step [2] of 4. Verified: Book via `fuzz.py` →
  `✅ BUG CONFIRMED -- negative-control VERIFIED sound` (ItyFuzz corroborates at 93.7% coverage).
  Verdict logic now separates *proof* (CONFIRMED+VERIFIED) from *lead* (CONFIRMED unverified) from
  *generic detector hit* — previously any engine's BUG_FOUND printed a flat "✅ BUG FOUND".
- **A1 — false-CONFIRMED channel CLOSED (the important one).** Our test *inherits* the repo's test
  base, so `forge test --match-contract MandoInvariant` also ran the base's whole suite (83 tests on
  gte-perps, 127 on panoptic), and the FAIL/PASS regexes scanned the **whole output**. An inherited
  test that failed on buggy source and passed on fixed source would be reported as
  `CONFIRMED + neg-control VERIFIED` **with an oracle that asserts nothing** (and forge re-seeds its
  fuzzer per run, so a flaky inherited test could fake it). Fix: `declared_tests()` parses the
  functions WE wrote and `run_forge_invariant(only_tests=...)` restricts attribution to them —
  threaded through all 4 call sites **including the negative control** (same filter both sides).
  Used `^(name)\(` not `^name$`: forge matches the *signature*, so the anchored form matches nothing.
  Evidence it works: the floor detail went from listing inherited tests to `invariant_system_deployed`
  alone. **Book's existing verified result was NOT affected** (its FAIL was always on `test_repro`).
- **A2 — assertion-vs-revert classifier fixed.** The old `_ASSERTION_HINT` inferred from prose shape
  and was wrong both ways: `"Only admin"` (a revert) could be promoted to CONFIRMED, while the oracle
  form our own prompt mandates (`assertTrue(!ok, "should have reverted")`) was misread as
  "setup reverted" → wasted repairs → likely caused several of our "failures". Now `_fail_kind()`
  keys off (a) our required `MANDO_BUG:` sentinel and (b) forge's fixed assertion phrasings;
  everything else (incl. an EMPTY reason) is a revert. **Fails safe** — proof→lead, never lead→proof.
  9/9 unit cases pass.
- **A3 — `vm.expectRevert` idiom taught** to `_SYS` and `_SYS_PLAN`. "Forbidden action wrongly
  ALLOWED" (paused/unauthorized/over-limit) is the largest audit shape and was stuck at
  reproduced-but-unverified. Measured route: buggy → `next call did not revert as expected`
  (assertion → CONFIRMED); fixed → reverts → passes → **neg-control VERIFIED**. Planner is also told
  to refuse rather than invent a magnitude threshold.
- **⚠️ Re-baseline needed:** A1 changes floor semantics (`BASE_DEPLOYS` no longer requires the whole
  inherited suite to survive). The 14/16 deployability figure must be re-measured, and pre/post-A1
  numbers must never be mixed in the write-up.
- **Also found (not yet fixed), highest-value next items:** panoptic's 22 findings are mislabelled
  `BASE_FAIL` because `foundry.toml` has `eth_rpc_url = ""` (forge treats it as configured → IPC
  fallback → connection refused); the repo genuinely needs a fork via hardcoded mainnet addresses (my
  earlier "no fork calls" claim was wrong). Plus: unconditional `forge clean` makes every compile cold
  (gte-perps 67s vs 0.41s warm), 4× duplicated clone/deps/locate per finding, and the neg-control
  patch can survive a crash and contaminate later findings on the same file.

### 2026-07-28 — Simple-contract bench: 3 plumbing bugs found, and 36% of "confirmations" were FALSE
Tested the INLINE path (ItyFuzz + Echidna) on `experiments/ge-sc-data/source_code` — 7 bug types of
mainnet-scraped contracts (avg ~9KB; "self-contained" != "simple").

**Three plumbing bugs found, all of which I initially MISREPORTED as "the LLM can't write harnesses":**
1. `pick_solc` mapped an EXACT pin (`pragma solidity 0.4.24;`) to the line's top patch (0.4.25) →
   solc rejects it → files marked BAD_SOLC though the right compiler was installed. Fixed: exact pins
   get their exact compiler (8/12 → 12/12 runnable on a sample).
2. Echidna refuses solc < 0.4.25, so old exact-pinned contracts couldn't compile at all. Fixed:
   `relax_pragma()` relaxes the pin to `^<compiler>` **in the generated combined copy only** (dataset
   file untouched); only ever relaxes, never crosses a minor line.
3. The LLM's harness added its OWN pragma, re-introducing the conflict further down the file. Fixed:
   `assemble()` strips pragma/SPDX from the harness half (one combined file needs exactly one).
   → **HARNESS_FAILED fell from 37% to 4%.** The generator was never the problem at that scale.

**Then the important measurement — forcing the negative control on EVERY confirmation**
(`verify_confirms.py`; the inline gate normally skips verification for multi-call confirms, accepting
them as "trusted"). On a RANDOM sample (seed 42, 50 files, 5 fuzzable bug types):

| reported | rate |
|---|---|
| "flagged BUG" headline | 16/50 = 32% |
| Echidna CONFIRMED | 11/45 = 24% |
| **negative-control VERIFIED** | **2/45 = 4%** |

Of 11 confirmations: **2 VERIFIED, 4 UNSOUND (provable false positives, 36%), 5 UNVERIFIED (45%)**.
The apparent synthetic-vs-real gap (SolidiFI `buggy_N` 64% vs scraped 12%) largely evaporated —
5 of 7 `buggy_N` confirms were UNVERIFIABLE (safe twin wouldn't compile), not better.

**Consequences (this changed the plan):**
- **The honest inline confirm rate is ~4%, not 32%.** Never quote a "flagged" count as a result.
- **Decided AGAINST consolidating onto ItyFuzz** (which we proved supports custom `echidna_*` bool
  invariants, has NO solc floor, and reaches deeper — see below). The bottleneck is oracle
  CORRECTNESS, not reach: more reach × wrong oracles = more false positives delivered faster.
- **Next target = the safe-twin/fix generator** (the 45% UNVERIFIED). It is the SAME component as
  real-world Ceiling 2 (auto-generating a compiling fix), so one fix pays off on both paths.
- **ItyFuzz capability recorded for later:** verified by experiment that ItyFuzz honours
  `echidna_<name>() returns (bool)` invariants (`[Echidna]: Invariant "..." violated`), does NOT
  detect plain `assert()` failures, and works on `pragma 0.4.24` where Echidna refuses. Worth
  revisiting only after oracle correctness improves.
- **Also honest:** RAG remains measured-useless (zero lift, one regression) and is still on by
  default — should be turned off or deleted.

<!-- Add the next entry here as each piece lands:
### YYYY-MM-DD — <what we built>
- what: ...
- why: ...
- result / what changed: ...
-->
