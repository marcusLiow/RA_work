# Oracle Generation — Plan (simplified)

*How the pipeline turns an audit finding into a **proven** bug confirmation, what we've built, and what's next.
Last updated after the 2026-07 build + experiments.*

---

## The goal
Given a real audit finding, automatically write a Foundry test that **reproduces the bug** on the real
deployed contract — and **prove it's sound** (not a false alarm).

## How we prove soundness (our key asset)
The **negative control**: a confirmation only counts if the test **fails on the buggy code AND passes once
the audit's fix is applied.** If it fails either way, it's a false alarm and we throw it out. This is a free,
automatic soundness check that published systems don't have. Result so far: **0 false positives.**

## The two hard steps (this is the whole story)
1. **Reproduce** — drive the contract into the vulnerable state and assert the broken property.
2. **Verify** — apply the fix and re-run (the negative control).

---

## What we built (and it works)
To make step 1 (reproduce) succeed, we give the model everything it needs, mined from the project itself:

- **Lever #1 — precondition/actor context.** From the project's own tests we extract a **role map** (which
  account holds which permission; which functions are permission-gated; how to grant a missing role) and the
  **setup choreography** (inject the repo's own passing test that reaches the same state).
- **Lever #2 — plan-first.** The model must first write a plan — *vulnerable state → ordered setup → trigger →
  the exact property* — then code the test from that plan.
- **Best-of-N + the free verifier.** Generate many independent attempts; keep only one the negative control
  certifies as sound. More attempts = higher chance one lands.

**Result:** the pipeline reproduces real bugs it previously couldn't touch (e.g. a vault pause-bypass), and
Book H-01 is fully verified end-to-end.

## What we tried that did NOT work (so nobody redoes it)
- **RAG (retrieve a similar oracle as a template):** A/B-tested it — **no improvement, and it can mislead** the
  model when the retrieved oracle is for a *different* bug. Kept only as a narrow "same-bug memory". Not a lever.
- **Fine-tuning a custom model:** deprioritized — the research shows it doesn't beat a strong general model +
  good context.

---

## Where we are now: two ceilings
- **Ceiling 1 — reproduction: mostly solved.** Context-mining + plan-first + best-of-N reproduce complex bugs.
- **Ceiling 2 — verification: the current wall.** To verify, the negative control must apply a **compiling,
  correct fix** — and auto-writing that fix is nearly as hard as the reproduction (e.g. it needs the right type
  cast/import). This now blocks verifying complex bugs.

**Bottom line:** with strong context provided, **the LLM itself — not the surrounding system — is the bottleneck.**

## Next steps (ranked)
1. **Human-in-the-loop verification** for reproduced-but-unverified bugs — a person certifies the one-line fix
   in minutes. Turns the pipeline into a strong assistant today.
2. **Give the fix-generator contract type info** so it can write fixes that compile (targets Ceiling 2).
3. **Try a stronger generation model** — directly attacks both ceilings.
4. **Tighten the "must-revert" property check** so a setup failure can't be mistaken for the bug being absent.

## Success metric
Fraction of deploying findings that produce a **negative-control-verified** confirmation, with false positives
held at **0**. (Today: verified on tractable bugs; reproduced-but-not-yet-verified on complex ones.)

---

## Evidence (brief)
- **PropertyGPT** (NDSS'25, arXiv 2405.02580) — RAG for property generation; the technique that *didn't* transfer
  to our Foundry/custom-bug setting in our A/B.
- **FLAMES** (arXiv 2510.21401) — fine-tuning on 500k+ contracts still hit a hard ceiling → we deprioritized it.
- **Trail of Bits `crytic-properties`** — the reusable-invariant library that seeds our (standard-heavy) corpus.
- Full build history + experiment logs: `ORACLE_BUILD_NOTES.md`.
