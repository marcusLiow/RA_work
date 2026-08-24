# Sequenced plan: the next four weeks

**Recommended next action, read from `RESEARCH_next_steps.md` (not recalled):**

> Spend Monday on **F3: adjudicate the 43 unsound verdicts** offline with cached
> twins and local Slither, and report the per-class split between "the twin was
> never fixed" and "the oracle doesn't discriminate." Every other item is a guess
> until that number exists.

The detailed method for F3 is in `PLAN_adjudicate.md`. This document sequences
everything around it.

---

## The shape of the plan

F3 is a **fork in the road**, not just a task. Its result decides which of two
different months follows. So the sequence is:

    WEEK 1   things that are free, safe, and useful whatever F3 says
             |
             +-- F3 (the fork)
                     |
             +-------+-------+
             |               |
      TWIN branch      ORACLE branch
      (if mostly A)    (if mostly B)

Nothing in week 1 depends on the answer. Nothing after week 1 should start until
it exists.

---

## Week 1 — no-regret work (~4 days, $0 API)

Ordered so the cheapest checks come first.

### Day 1 — F3, the adjudication
Per `PLAN_adjudicate.md`. Three checks per record: did the twin change at all;
is the twin still alive under coverage; did Slither's class detector clear.
**Write the decision rule down before running it.**

Deliverable: `adjudication.json` + the per-class A/B split.

### Day 2 — F2, liveness gate in `negative_control()`
Build this regardless of F3's outcome, because the hole is real either way:
`negative_control()` (`agent.py:993`) checks the twin *compiles*, never that it
*works*. A twin whose functions all revert returns `STATIC_ONLY` for **any**
oracle, which we then record as "verified".

Both headline claims — "0 false positives" and "31–38% provably false" — depend
on this function. Day 1 produces exactly the coverage distribution needed to
calibrate the threshold rather than guess it.

Deliverable: a third verdict, `inconclusive`, distinct from `verified`; every past
`verified` re-checked against it.

### Day 3 — F6, automated reach-vs-property diagnostic
`coverage_gap()` already exists (`agent.py:804`). Replay the cached harnesses under
the coverage config and turn the hand-done "9 of 10 reached the line" table into a
figure for all 128. $0, no API.

This also **re-tests the claim this whole project rests on**. If the automated
version disagrees with the 10-contract hand sample, we need to know now.

### Day 4 — two one-hour pre-checks before anything is built
- **M2 cross-tab.** Does `confidence_buggy` separate MANDO's 23 false flags? The
  research already computed the naive version and it *fails* — precision at
  threshold ≥0.7 drops to 0.750, below the 0.84 baseline. Confirm before building
  any gate on it.
- **M3 checklist.** Hand-apply the eight known causes of reentrancy false
  positives to the 20 flag-but-clean contracts in `twostage_eval.py`. Count how
  many our fuzzer *already* rejects. Since it rejects 70% already, the incremental
  gain may round to zero.

Both are afternoon exercises that can cancel days of work.

---

## Then: whichever branch F3 selects

### If mostly (A) — the twin generator is the bottleneck

**F4, deterministic template twins.** 2–3 days. Replace LLM twin generation with
per-class source patches (reentrancy mutex, `require` on low-level call returns,
SafeMath). Scope to 0.4.x first — regex patchers are version-brittle across
0.4.x–0.8.x.

Two side effects worth having: twins become *reproducible* (today a cache miss
regenerates a different twin and can silently flip a verdict), and one API call
per confirmation disappears.

Then **re-adjudicate every historical verdict** against the new twins. This is the
point at which past numbers can be restated rather than retracted.

### If mostly (B) — the oracle is the bottleneck, as assumed

**F1, pass MANDO's lines and methods into the prompt.** Hours to build, ~$3.40 to
re-run 48 contracts. `mando_targets.py` already computes `lines`, `methods` and
`confidence` and passes none of them; the prompt currently renders
`suspected vulnerable lines: []`.

Pre-check first: measure median flagged-lines-per-file. On small contracts MANDO
may flag nearly every line, in which case it carries no localisation signal.

**F5, fix the `time_manipulation` prompt.** 3–4 hours. Our own exemplar ships
`assert(won == 0)` — we teach the model the non-discriminating pattern. It is 5 of
128 files so it will not move the headline; do it because it is cheap and it is
our own bug. Report as a case series, not a rate.

**F7, plan-first prompting**, only with a pre-declared kill criterion. The Foundry
arm already ran plan-first and gained nothing. Do **not** add few-shot examples
while in there — the reported result is that few-shot is worse than zero-shot for
property generation.

---

## Independent of the fork: the real-world arm

**F8, use the auditors' proof-of-concept text.** 1–2 days. 39% of findings ship a
human-written PoC and none of it reaches the prompt. The diagnosed failure on this
arm is *setup reverts before reaching the bug*, and a PoC is exactly the setup
choreography, written by someone who triggered it.

Primary endpoint is **deploy/reach rate, not confirmations** — reach is the
blocker and is measurable at higher n. Inject as prose context, not as code to
compile: PoCs are written against the audit-time commit.

Worth doing because the real-world arm is where the research claim is strongest
(no ground-truth leak by construction) and the evidence is weakest (2 verified
confirmations, 1,311 lines, 0 tests).

---

## Explicitly not doing, with reasons

Taken from the research document; recorded here so they are not re-litigated.

| do not | why |
|---|---|
| RAG attempt #3 / the ablation as specified | would compare an empty string against an empty string; **first** spend 30 min establishing whether either past trial ran against a live client |
| Daikon-style invariant mining (InvCon/InvSol) | reported 46% and 73.55% false positives, and 0% on reentrancy and time manipulation — our two broken classes |
| fine-tuning, or FLAMES weights locally | a single T4 (no bf16, no FlashAttention-2) rules out training |
| LLM-as-judge over generated oracles | reported meaningfully worse at judging than generating; the executable negative control stays the arbiter |
| re-enable coverage-guided repair | all nine instrumented misses were already above its 50% threshold — it would never have fired |
| mutation testing as a big build | free version first: score the harnesses already on disk, check whether mutation score separates the 43 unsound from the 59 verified |

---

## Ground rules for every measurement

- **n never exceeds ~128.** Every comparison **paired** on the same frozen contract
  set, McNemar on discordant pairs, discordant counts reported alongside any
  p-value.
- **Report per bug class.** unchecked_low_level_calls is 50 of 128 files and
  already 27/31; pooled numbers will be dominated by it.
- **Two endpoints, never pooled.** MANDO has predictions for 2 bug classes only;
  the 128-file corpus spans 7. "Fuzzer alone" and "two-stage" are different claims.
- **Headline numbers only on the annotated subset**, with ground-truth stripping
  on, and the negative control forced.

---

## One thing outside the research entirely

**Nothing is pushed anywhere.** ~40 commits across two repos, one machine, no
backup. This is not a research task and it will not appear in any paper, but it is
the largest single risk to the work.
