# Results: MANDO + Fuzzer

**64 contracts, reentrancy and access_control, 2026-08-04.**
First measurement taken after the ground-truth leak was closed.

---

## The short version

MANDO finds almost every bug but cries wolf a lot.
The fuzzer removes most of the false alarms, and loses some real bugs doing it.

|                    | precision | recall |
|--------------------|-----------|--------|
| MANDO alone        | 84%       | 94%    |
| **MANDO + fuzzer** | **93%**   | **76%** |

**Trade: +9 points of precision for −18 points of recall.**

Whether that is worth it depends on what you do with the output. For triage
feeding a human auditor, cutting false alarms by two thirds is usually worth
missing some bugs. For a system that must miss nothing, it is not.

---

## What the fuzzer did to MANDO's output

| MANDO said | reality | fuzzer's job | result |
|---|---|---|---|
| buggy | buggy | confirm it | **81%** confirmed (13/16) |
| buggy | clean | reject it  | **70%** rejected (14/20) |

Those two rates do not depend on the sample mix, so they are the trustworthy
numbers here. Applied to the full 256-contract population: MANDO's 23 false
positives drop to about 7, and its 119 true positives drop to about 97.

---

## An unexpected result

**The fuzzer found 6 of the 7 bugs MANDO missed.**

    proxy.sol              FibonacciBalance.sol     reentrancy_simple.sol
    simple_suicide.sol     simple_dao.sol           mapping_write.sol

So it is not only a filter on MANDO's output. It detects independently, which
argues for also running it on contracts MANDO calls clean.

---

## Are the confirmations trustworthy?

Yes, for this run. Every confirmation was re-tested against a fixed copy of the
contract: a result only counts if the test **fails on the buggy code and passes
once the bug is fixed**.

    confirmations checked : 16
    sound                 : 16
    false positives       :  0

Earlier runs lost 31–38% of confirmations at this step. They now survive because
the check runs *during* the run instead of afterwards, so bad tests are discarded
before they are ever reported.

---

## What this does not say

- **Two bug types only.** MANDO has no trained model for the other five, so
  arithmetic, timestamp, unchecked-calls, denial-of-service and front-running
  are untested here.
- **5 of 64 runs did not finish** and were excluded, not counted as "no bug".
- **The sample is deliberately unbalanced** (equal numbers of MANDO's correct and
  incorrect flags) to measure the filtering ability. The 50% MANDO precision in
  the raw log is an artifact of that. 84% is the real figure.
- **Small numbers.** 16 and 20 contracts behind the two headline rates.
- **Nothing new was discovered.** Every bug confirmed was already known.

---

## Why this run is different from earlier ones

Until now the contracts handed to the model still contained the answer:

    // <yes> <report> REENTRANCY        <- on the line above the bug
    @vulnerable_at_lines: 27

Both were being pasted into the prompt, and the line number was even relabelled
as "static analyser's suspected lines". Every previous detection figure was
inflated by an unknown amount. Those markers are now removed before the model
sees the code, so this is the first clean measurement.

Data: `twostage_64.json`, `twostage_64_verified`.
