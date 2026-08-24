# Adjudication results: were the rejected confirmations the oracle's fault?

**102 records, ~2 hours, $0. The hypothesis was wrong.**

---

## The question

When our system rejects a confirmation as `unsound`, the test broke on both the
buggy contract and the fixed twin. Two explanations, never distinguished:

- **(A)** the twin was invalid — unchanged, dead, or still vulnerable — so the
  check proved nothing and we discarded a real bug
- **(B)** the twin was fine and the test genuinely could not discriminate

The suspicion was (A), because 25 of 43 rejections were reentrancy while
unchecked_low_level_calls sat at 27 verified / 4 unsound. A decision rule was
written down in advance: >50% of reentrancy rejections being (A) would mean the
twin generator is the bottleneck.

---

## The answer

| of 43 `unsound` records | |
|---|---|
| **(B) genuine oracle failure** | **39 (91%)** |
| (A) invalid control | 4 (9%) — 3 still-vulnerable, 1 no-op |

Reentrancy specifically: **2 of 25 invalid (8%)**, far below the 50% rule.

**The twin generator is not the bottleneck. Property expression is, as assumed.**
The reentrancy concentration needs a different explanation — it is not that
reentrancy twins are broken.

---

## Gate 2 could not be thresholded, and that is the finding

Twin ÷ original coverage ratio across all 99 measurable records:

    <0.5     0
    0.5-0.7  ####  4
    0.7-0.9  #############  13
    0.9-1.0  ###########################################  43
    >=1.0    #######################################  39

Unimodal near 1.0, no gap, nothing below 0.5. **There is no population of dead
twins.** The plan anticipated this ("if the histogram is unimodal with no gap,
gate 2 cannot be thresholded") and it is what happened. Gates 1 and 3 carried the
decision.

This is worth stating plainly: the failure mode the fix was designed around
**does not occur in practice**. The twins are alive.

---

## One confirmation needs retracting

`buggy_49.sol` (reentrancy) is recorded **verified**, but Slither still detects
the vulnerability in its twin. The negative control passed for the wrong reason —
either the twin was never fixed, or the property does not detect that instance.

Slither is a heuristic, so this is a flag for review rather than proof. But
"verified" is not currently safe for that record.

Four more invalid controls sit among the rejections:

    0x941d225236464a25eb18076df7da6a91   reentrancy         still_vulnerable
    modifier_reentrancy.sol              reentrancy         still_vulnerable
    ether_lotto.sol                      time_manipulation  still_vulnerable
    auction.sol                          time_manipulation  no_op

Those four are **re-queue candidates**: confirmations we discarded on a control
that told us nothing. They may be real bugs.

---

## A secondary signal, causally ambiguous

Unsound twins have systematically *higher* coverage ratios than verified ones:

| | median ratio | exactly 1.000 |
|---|---|---|
| unsound | 1.000 | 10/41 |
| verified | 0.942 | 7/58 |

Mann-Whitney, unsound > verified: **p < 0.001**.

A ratio of exactly 1.000 means the twin exercises the same lines as the original.
A genuine fix usually shifts coverage, because guards make some paths unreachable.

**But the causality runs both ways and this experiment cannot separate them:**

- the twin is a weak fix → behaviour unchanged → property cannot discriminate, or
- the property is bad → it exercises the same paths regardless → coverage matches

Both predict this observation. Suggestive, not conclusive. Worth a follow-up, not
worth a conclusion.

---

## What this changes

**Confirmed:** oracle generation is the bottleneck. The next month goes into
property expression — differential/metamorphic oracles, passing MANDO's lines
through, fixing the `time_manipulation` exemplar we ship.

**Refuted:** the twin generator is broken. Do not spend 2-3 days building
deterministic template twins to fix a problem that occurs in 4 of 102 records.

**Still worth doing, but smaller than planned:** a validity gate in
`negative_control()`. Not for dead twins — those do not exist — but for the
`still_vulnerable` and `no_op` cases, which are cheap to detect (gates 1 and 3,
no Echidna run needed) and which currently corrupt results in both directions.

---

## Method

`adjudicate_twins.py`, three gates per record, run over all 43 unsound **and all
59 verified** — the verified ones deliberately included, since a dead twin would
manufacture false confirmations, the more damaging direction.

- gate 1 — normalised diff (comments and whitespace stripped) vs the original
- gate 2 — Echidna with coverage on twin and original, ratio recorded, **no
  threshold applied**
- gate 3 — class-matched Slither detectors on both

All artifacts were cached: 43/43 twins, 43/43 harnesses. No API calls.

**Not yet done:** the plan's hand-validation of 5 records by eye. The automated
split should be spot-checked before these numbers are quoted anywhere.
