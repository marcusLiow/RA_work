# Plan: adjudicate the 43 unsound verdicts

**One day. Zero API cost. Decides where the next month goes.**

---

## Why this first

Every "unsound" verdict means: the generated test failed on the buggy contract
AND on the fixed twin, so it does not discriminate and we discarded the
confirmation. We have been reading that as *the oracle was bad*.

There is a second explanation we have never checked: **the twin was bad**. If the
LLM-generated "fixed" contract is broken — functions reverting, a no-op edit, or
the vulnerability never actually removed — then the test failing on it proves
nothing about the oracle, and we threw away a true positive.

The current split makes this worth an experiment rather than an assumption:

| bug type | unsound |
|---|---|
| reentrancy | **25** |
| access_control | 7 |
| time_manipulation | 5 |
| unchecked_low_level_calls | 4 |
| arithmetic | 2 |

25 of 43 in one class, while unchecked_low_level_calls sits at 27 verified / 4
unsound. That asymmetry is more consistent with a twin-generator problem than
with reentrancy oracles being uniquely hard.

**If most are twin failures, the "property expression is the bottleneck"
conclusion this project has been repeating is wrong**, and the next month belongs
to twin generation, not oracle generation.

---

## Verified before writing this

- 43 unsound records in `generated/*.meta.json` (per-run `verified_*.json` files
  show only 17 because they are snapshots; the meta files accumulate).
- **43/43 fixed twins cached** at `generated/.safe_<contract>__<bug>.sol`.
- **43/43 harnesses cached** at the `harness_file` path in each meta.
- `coverage_pct()` (`run_echidna.py:106`), `coverage_gap()` (`agent.py:804`),
  `runtime_check(..., corpus_dir=)` (`agent.py:448`), and
  `echidna_config_coverage.yaml` all exist.
- Slither 0.11.3 runs locally.

So: nothing to regenerate, no API calls, no new dependencies.

---

## The question, stated so it can be answered

For each unsound record, decide between:

- **(A) INVALID CONTROL** — the twin is broken, unchanged, or still vulnerable.
  The negative control told us nothing. We may have discarded a real bug.
- **(B) GENUINE ORACLE FAILURE** — the twin is alive and genuinely fixed, and the
  oracle still fires on it. The oracle really does not discriminate.

---

## Three checks per record

### Check 1 — did the twin change anything at all?  (free, instant)

`difflib` the twin against the original source.

- empty diff → **(A)**, immediately. A no-op twin cannot discriminate anything.
- diff touches only comments/whitespace → **(A)**.

Run this first: it is instant and may resolve a chunk of the 43 with no compute.

### Check 2 — is the twin still alive?  (Echidna, local, ~1–2 min each)

The core check, and the one nothing in the pipeline currently does.
`negative_control()` verifies the twin *compiles*; it never verifies it *works*.
A twin whose functions all revert returns `STATIC_ONLY` for any oracle, which we
then record as "verified".

Re-run the cached harness against the twin **with coverage enabled**
(`echidna_config_coverage.yaml`, via `runtime_check(..., corpus_dir=...)`), and
compare to the original contract's coverage.

- twin coverage collapses versus the original → the twin is dead → **(A)**
- twin coverage comparable to the original → alive, continue to check 3

**Do not hard-code a threshold yet.** Record the raw ratio for all 43 first, plot
it, and pick the cutoff from the distribution. A guessed threshold will
misclassify records in both directions.

### Check 3 — was the vulnerability actually removed?  (Slither, local, seconds)

Run Slither on original and twin, restricted to the detector matching the bug
class (`reentrancy-eth`/`reentrancy-no-eth`, `arbitrary-send`, `unchecked-lowlevel`,
`timestamp`, …).

- detector still fires on the twin → not fixed → **(A)**
- detector cleared and the twin is alive → **(B)**, a genuine oracle failure

Slither is a heuristic, so treat a cleared detector as *evidence* of a fix rather
than proof. Where checks 2 and 3 disagree, mark **UNCLEAR** rather than guessing.

---

## Deliverable

`adjudicate_unsound.py` writing `adjudication.json` and a table:

    contract                    bug              diff  twin-cov  slither  verdict
    0x01f8c4e3...               reentrancy       yes   0.94      cleared  B
    buggy_12                    reentrancy       yes   0.11      fires    A (dead twin)
    ...

plus the summary that drives the decision:

    category A (invalid control) : N   of which dead twin / no-op / still-vulnerable
    category B (real oracle fail): M
    UNCLEAR                      : K
    per bug type: reentrancy A=?/25 ...

---

## Validation

Automated classification of 43 records is itself a system that can be wrong.
**Hand-read 5 twins** — 2 classified A, 2 classified B, 1 UNCLEAR — and confirm
the label by eye. If the automated split disagrees with the hand read on more
than one of the five, fix the classifier before trusting the table.

---

## Decision rule — write this down BEFORE running

| result | what we do next |
|---|---|
| **> 50% of reentrancy unsound are (A)** | Twin generation is the bottleneck. Next month: deterministic template twins, a liveness gate in `negative_control()`, and re-adjudication of every past verdict. |
| **> 50% are (B)** | Oracle generation is the bottleneck, as assumed. Next month: property expression — differential/metamorphic oracles, plan-first prompting. |
| **mixed / mostly UNCLEAR** | The classifier is the problem. Fix it before drawing any conclusion. |

Committing to this in advance stops the result being read to fit what we already
believe.

---

## What this changes regardless of outcome

Even if every record comes back (B), the work is not wasted: the liveness check
built for check 2 becomes a permanent gate inside `negative_control()`, closing
the hole where a dead twin silently certifies any oracle as sound. That hole
currently underwrites both headline claims — "0 false positives" and "31–38% of
confirmations provably false".

---

## Time and cost

| step | time | cost |
|---|---|---|
| write `adjudicate_unsound.py` | 2–3 h | $0 |
| check 1 (diff, all 43) | seconds | $0 |
| check 2 (Echidna + coverage, 43) | 1–1.5 h compute | $0 |
| check 3 (Slither, 43) | ~5 min | $0 |
| hand-validate 5 | 1 h | $0 |
| write up | 1 h | $0 |

**One working day, no API spend.** Every artifact is already on disk.
