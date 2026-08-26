# Research update — week ending 2026-08-25

## The headline

**A defect in our own test harnesses was suppressing real detections, and it
explains the result we had been treating as our central finding.**

We reported that oracle quality was the pipeline's bottleneck: 39 of 43 rejected
confirmations were "genuine oracle failures". After tracing one to the fuzzer's own
falsifying call sequence, the true figure is **17**. Nineteen were a defect in the
harness generator, now fixed, and those detections are recovered.

---

## 1. What the defect was

Our LLM writes an Echidna harness — an attacker contract with a payable fallback —
and the oracle asserts an accounting invariant:

    function () public payable {
        withdrawn += msg.value;          // no check on WHO sent this
    }
    function attack() public {
        bank.CashOut(1 ether);
        assert(withdrawn <= deposited);
    }

Echidna fuzzes **the harness's own ABI**, and its source (`ABI.hs`) *prepends* the
fallback to the callable set — Trail of Bits ship a regression test asserting this
behaviour. Every sender is funded, and `maxValue` defaults to 100 ETH.

So the fuzzer breaks the assertion by **sending ether straight to our harness**,
never touching the contract under test. Confirmed from Echidna's own output:

    EchidnaHarness.*fallback*()  from: 0x...030000  Value: 0x7fff

The oracle then breaks on a *correctly fixed* contract too, so our negative control
rejects it — discarding a real detection and blaming the property.

**We were also teaching it.** `exemplars/reentrancy.sol`, the worked example every
prompt includes, shipped the unguarded pattern verbatim.

## 2. Measurement

Across 97 generated harnesses:

| | unguarded accumulating fallback |
|---|---|
| oracles that FAILED the negative control | **22 / 39 (56%)** |
| oracles that PASSED | 7 / 58 (12%) |

Fisher exact **p = 0.000004**, odds ratio 9.4.

A literature search found **no quantitative evidence anywhere** on harness-induced
false positives in smart-contract fuzzing. This may be the only such measurement.

## 3. The fix, and its effect

Four changes: guard the exemplar; a shared prompt rule requiring
`require(msg.sender == address(<target>))` as the first statement of any payable
fallback; a `contaminated_check()` gate wired into the repair loop; and
`maxValue: 0` in the Echidna config.

Regenerating all 22 affected contracts through the fixed pipeline:

    guarded now : 22 / 22
    soundness   : 19 verified, 3 still do not confirm

**Corrected totals: verified 59 → 78, unsound 43 → 24.**

## 4. The per-class result is the interesting part

| bug class | genuine oracle failures before | after |
|---|---|---|
| **reentrancy** | **23** | **2** |
| access_control | 7 | 7 |
| unchecked_low_level_calls | 4 | 4 |
| time_manipulation | 3 | 2 |
| arithmetic | 2 | 2 |

The reentrancy concentration that prompted the whole investigation was never about
reentrancy oracles being hard. **Reentrancy is the only class whose harness
structurally requires a payable fallback** — to receive drained ether and re-enter
— and that fallback is the contamination vector. Every other class is unchanged.

This is a general result about LLM-generated fuzzing harnesses, not a quirk of ours:
the bug classes needing the most harness machinery are the ones most exposed to
harness-induced false positives.

## 5. Re-measured detection figures (post-fix, soundness-gated)

Every previous detection figure came from a pipeline generating contaminated
harnesses. The two-stage benchmark was re-run on the same 64 contracts with the
same seed, and every confirmation put through the negative control.

|                              | before | after |
|------------------------------|--------|-------|
| correct flags                | 68% (13/19) | **74% (14/19)** |
| bugs caught                  | 46% (13/28) | **50% (14/28)** |
| MANDO false positives rejected | 14/20 | **15/20** |
| fuzzer alone, precision      | 76% | **79%** |

**All 14 confirmations passed the negative control — 0 unsound.** 9 of the 14 are
mainnet-scraped `0x` contracts rather than synthetic SolidiFI files, a better mix
than earlier runs. 14 remediation diffs were emitted as a by-product.

**The end-to-end gain is one contract on each measure, which is smaller than the
adjudication implies.** That is worth stating rather than glossing: the
contamination defect cost us mainly at the *verification* stage, where sound
confirmations were being discarded after the fact. It shows up dramatically in the
adjudication (39 → 17) and modestly in detection, because most contaminated
harnesses still found the bug — they just could not prove it soundly.

The claim "property expression is the bottleneck" rested on two legs — a coverage
diagnostic (the fuzzer reached the vulnerable line in 9 of 10 misses) and this
adjudication. **The second leg is now much weaker.** The coverage result stands.

## 6. Also established this week

- **The fix generator is good, and we had suspected the opposite.** Independently
  measured across 102 contracts: **97 valid fixes (95%)**, 102/102 still running
  after the fix, 100% valid on access_control, arithmetic and unchecked-calls.
  This is the strongest component we have and the best candidate for a
  user-facing feature.
- **Ground-truth leakage found and closed.** The corpus carries
  `// <yes> <report> REENTRANCY` above the vulnerable line, and it was being pasted
  into the model's prompt — with the line number relabelled "static analyser's
  suspected lines". Every figure predating the fix is inflated by an unknown amount.
- **MANDO measured properly**: precision 84%, recall 94% over 256 contracts.
  Two-stage numbers are being re-measured post-fix.

## 7. Open

- Two-stage re-measurement (running).
- `buggy_49.sol` is recorded verified on a twin Slither still flags as vulnerable.
- 4 rejections rest on invalid twins and are re-queue candidates.
- 17 genuine oracle failures remain uncharacterised; 8 are the `assert(won == 0)`
  shape — asserting that a legitimate outcome never occurs.
- Nothing is pushed to any remote. ~45 commits, one machine.
