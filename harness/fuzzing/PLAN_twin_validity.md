# Concrete plan: fix the negative control

**The diagnostic and the fix are the same code.** Build one twin-validity check,
use it to classify the 43 rejected verdicts, then leave it in the pipeline.

---

## The defect, precisely

`agent.py:993 negative_control()` decides whether a confirmation is sound:

```python
ok, _ = compile_check(ctrl, solc_v)          # 1000 - does the twin COMPILE?
if not ok: return "unverified"
rt_v, _ = runtime_check(ctrl, solc_v, ...)   # 1003 - run the property on it
if rt_v == "CONFIRMED":   return "unsound"   # property broke -> blame the property
if rt_v == "STATIC_ONLY": return "verified"  # property held  -> trust it
```

Between lines 1000 and 1003 there is **no check that the twin is a valid control**.
It is never asked whether it changed anything, whether it still runs, or whether
the vulnerability is gone. Two consequences, in opposite directions:

- a **dead** twin (every function reverting) can never break any property, so it
  returns `STATIC_ONLY` → we stamp **any** oracle `verified`
- a **no-op or still-vulnerable** twin breaks the property exactly as the original
  does → we stamp a possibly-good oracle `unsound` and discard a real bug

Both headline claims — "0 false positives" and "31–38% provably false" — are
produced by this function.

---

## The fix: `twin_is_valid()`

Three gates, cheapest first, run **before** the verdict is decided.

```python
def twin_is_valid(original_src, safe_src, harness_code, solc_v, tag, ...):
    """Is the fixed twin a usable NEGATIVE CONTROL?
    -> ("ok", ev) | ("no_op", ev) | ("dead", ev) | ("still_vulnerable", ev)"""
```

**Gate 1 — did it change anything?**  Free, instant.
Normalise (strip comments and whitespace), diff against the original.
Identical → `no_op`. Resolves some fraction of the 43 at zero cost.

**Gate 2 — is it still alive?**  One extra Echidna run.
`runtime_check(..., corpus_dir=...)` already accepts a corpus dir and runs the
coverage config; `coverage_pct()` reads it back. Compare twin coverage against the
original's. Collapse → `dead`.

Note the twin is *already* being run at line 1003 — this gate mostly means passing
`corpus_dir` to a call we make anyway.

**Gate 3 — is the vulnerability gone?**  Slither 0.11.3, local, seconds.
Class-matched detector (`reentrancy-eth`, `arbitrary-send`, `unchecked-lowlevel`,
`timestamp`, …) on both. Still fires on the twin → `still_vulnerable`.
Slither is a heuristic: treat a cleared detector as evidence, not proof.

---

## The verdict change

`negative_control()` currently returns three values. It needs four, because
`unsound` today conflates two different things:

| verdict | meaning | whose fault |
|---|---|---|
| `verified` | twin valid, property held | — sound result |
| `unsound` | **twin valid**, property broke anyway | the **oracle** |
| `invalid_control` | twin failed a gate | the **twin generator** — re-queue, do not discard |
| `unverified` | could not determine | unknown |

`invalid_control` is the new one, and it is the whole point: those cases stop
counting against the oracle, and stop being silently thrown away.

---

## Order of work

### Step 1 — build it standalone, change nothing (½ day)
`adjudicate_unsound.py` importing `twin_is_valid`. Run over **all 43 unsound and
all 59 verified** records — verified too, because gate 2 may reveal that some
"verified" results came from dead twins.

Output: per-record table + the coverage-ratio distribution.

### Step 2 — calibrate, do not guess (1 hour)
Plot the twin/original coverage ratio across all 102 records and pick the cutoff
from the distribution. A guessed threshold misclassifies in both directions:
too strict discards good twins, too loose keeps dead ones.

**Do not hard-code a number before seeing this histogram.**

### Step 3 — report the A/B split (1 hour)
Per bug class, with the decision rule written down beforehand:

- **>50% of reentrancy `unsound` are `invalid_control`** → the twin generator is
  the bottleneck → build deterministic template twins next
- **>50% remain genuinely `unsound`** → the oracle is the bottleneck, as assumed

### Step 4 — wire into the pipeline (½ day)
Insert `twin_is_valid()` into `negative_control()` between the compile check and
the runtime check, with the calibrated threshold. Add `invalid_control` to the
verdict set and thread it through `verify_confirms.py` and the benchmark drivers
(the field-passthrough fix already makes new fields flow automatically).

### Step 5 — re-adjudicate history (½ day, $0)
Re-run every past verdict through the gate using cached twins. This is the point
at which past numbers can be **restated** rather than retracted.

### Step 6 — hand-validate (1 hour)
Read 5 twins by eye — 2 classified valid, 2 invalid, 1 borderline. If the
automated split disagrees on more than one, fix the classifier before trusting
the table.

---

## Cost

| | |
|---|---|
| API | **$0** — 43/43 twins and 43/43 harnesses already cached |
| compute | ~1.5–2 h Echidna (102 records × coverage run), unattended |
| developer | **~2 days** |

---

## What we get, whichever way the split falls

1. The hole is closed. A dead twin can no longer certify an oracle as sound, in
   either direction.
2. Past numbers become restatable instead of retracted.
3. The A/B split decides the next month on evidence rather than assumption.
4. `invalid_control` cases become a **re-queue list** — confirmations we discarded
   that may be real bugs, recoverable once twin generation improves.

Point 4 is the one worth saying out loud: if a meaningful share of the 43 are
`invalid_control`, we have real detections sitting in a discard pile.

---

## Risks

- **Slither disagrees with reality.** It is a heuristic detector. Where gates 2
  and 3 conflict, mark `unclear` rather than forcing a call.
- **The coverage ratio may not separate cleanly.** If the histogram is unimodal
  with no gap, gate 2 cannot be thresholded and we fall back on gates 1 and 3.
  That is a real possible outcome and step 2 exists to find it before step 4.
- **Some twins may be legitimately lower-coverage.** A fix that adds a guard
  genuinely makes some paths unreachable. This is why the cutoff is calibrated
  against the *distribution*, not set at "any drop".
