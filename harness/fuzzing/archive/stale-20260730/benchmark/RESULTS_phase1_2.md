# Phase 1 (Track A) + Phase 2 (Track C) — results

Measured with `eval_harness_gen.py` over the frozen `benchmark/manifest.json`, model gpt-4o,
Echidna seed 1. Scorecards: `scorecard_baseline.json`, `scorecard_p1.{json,md}` (Track A, prompt
`v7`), `scorecard_p2.{json,md}` (Track C, `v7` + `--cov-repair`).

## Three-way comparison

| metric | Baseline | Track A (p1) | Track C (p2) |
|--------|:--------:|:------------:|:------------:|
| **Tier S** median coverage | 30.9% | 29.3% | **52.2%** |
| Tier S compiled | 15/15 | 15/15 | 15/15 |
| Tier S hollow | 0/15 | 0/15 | 0/15 |
| Tier S confirmed | 7 | 6 | 6 |
| **labeled** confirm-rate | 5/5 | 4/5\* | 4/5\* |
| labeled hollow | 0/5 | 0/5 | 0/5 |
| **Tier L** compiled | 3/6 | 1/6 | 1/6 |
| Tier L hollow | 1/1 | 0/0 | 0/0 |
| Tier L coverage / confirmed | 0% / 0 | 0% / 0 | 0% / 0 |

\* The "lost" labeled confirm is `simple_dao`, which the soundness gate now correctly downgrades: its
oracle was **empirically verified** to fire on a safe (fixed) twin too, so the baseline's 5/5 counted a
false positive. 4/5 sound > 5/5 with a false positive.

## What worked

- **Track C (coverage-guided repair) is the coverage lever.** Feeding the *uncovered functions* back to
  the model lifted Tier S median coverage **30.9% → 52.2%** (+21 pts). Examples: `BECToken` 29% → 52%,
  and in repeat runs it reaches CONFIRMED on the `batchTransfer` overflow; low-coverage `buggy_N`
  contracts climbed 10–20 pts each. 13 coverage retries fired across the tier.
- **Rollback makes Track C non-regressive.** Early runs showed the repair loop could break a working
  harness chasing more coverage (`buggy_14` → HARNESS_FAILED; Tier M collapsed). Fix: the loop now keeps
  the best compiling+running harness and rolls back to it if a retry breaks compilation/deploy. Result:
  Tier S back to **15/15 compiled** with the coverage gain intact (5 rollbacks fired).
- **Hollow-rate → 0.** The hollow gate + type-aware struct wrapper turned `Book`'s fake-pass
  (compiled-but-empty STATIC_ONLY at 0%) into an honest HARNESS_FAILED. No more misleading "no bug".
- **Sounder oracles (Track A):**
  - `selfdestruct` access-control now confirms *soundly* via a balance oracle. Discovered Echidna's EVM
    implements **EIP-6780** (a cross-tx selfdestruct does NOT delete code), so `extcodesize`/`address!=0`
    checks can never fire — the only observable effect is the ETH drain. Force-fund + assert-balance
    works (`simple_suicide` → CONFIRMED via `checkFunds()`).
  - "Only call members that exist" rule stopped the `_mint` hallucination (`buggy_23` now compiles).
  - Interface-in-prompt (real function/constructor signatures) + forbid-placeholder rule.

## The honest limit (what Track A+C did NOT fix)

**Tier L (real-world multi-file) is unchanged: 1/6 compile, 0% coverage, 0 confirmed.** Track A (prompt)
and Track C (coverage feedback) only help once a harness *compiles and deploys*. The real-world
protocol contracts (`Market`, `PSM`, `FastSettlementV3`, `Book`) fail at the **compile/deploy** step —
huge custom types, complex constructors, dependency contracts. Coverage guidance can't run on a harness
that never compiles. This is exactly the frontier the next track targets:

- **Track B (deployment & interface grounding)** — extract constructor args + dependency contracts +
  a deployment scaffold (via `slither` / `forge inspect`) and hand the model a working deploy skeleton.
  This is the prerequisite for Tier L; without it the harness never reaches the code to fuzz.

## Measurement caveats

- **Generation is stochastic** (temperature 0.2), so single-run coverage on the low-coverage `buggy_N`
  contracts and the tiny Tier M (n=4) is noisy run-to-run; the Tier S median trend (+21 pts) is the
  robust signal. Tier M also has a permanent `0x543a…` solc-version failure.
- Coverage is always cross-checked with confirm-rate on the labeled set (a harness can raise coverage
  without catching a bug) — labeled stayed at 4/5 *sound* confirms across A and C.

## State of the code (all in `harness/fuzzing/agent.py`, additive, inline path preserved)

- `hollow_harness_check` (gate, both loops) · interface/type extraction in prompts · reentrancy
  victim-funding + selfdestruct balance-oracle + no-invent strategy text · `coverage_gap` +
  `_coverage_feedback` + coverage-guided repair with best-of rollback (`generate_one`) · `--cov-repair`
  / `--cov-threshold` in `eval_harness_gen.py`. `PROMPT_VERSION = v7`.
- **Follow-ups:** add rollback + cov-repair polish to `generate_one_project`; Track B deployment
  scaffolds for Tier L; soundness-gate hardening (the `is_trivial_confirm` multi-call heuristic lets some
  unsound multi-call reentrancy confirms through — the inverse of the simple_dao case).
