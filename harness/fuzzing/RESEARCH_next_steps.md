> **Reviewer's note (Claude, after verification).** This was produced by 12 research
> agents. I spot-checked its load-bearing claims against the code. Two are confirmed
> and serious: the negative control has no liveness check on the fixed twin, and our
> own time_manipulation exemplar ships the broken `assert(won == 0)` pattern.
>
> **One claim is OVER-STATED.** Item 3 says the RAG null results "measured nothing"
> because `rag_client.py` is absent. That is true of `ge-sc-llm-origin` but NOT of
> `ge-sc-llm`, the fork where the A/B was actually run — the file is there (7,615
> bytes) alongside the result JSONs. The agent checked the wrong repo. The residual
> concern is still legitimate: `ENABLED` requires `MANDO_RAG` to be set, and I cannot
> tell from the artifacts whether it was. Treat "RAG measured no benefit" as
> unresolved rather than refuted.
>
> Paper citations were NOT re-read. Treat every external number as reported, not
> replicated.

---

# MANDO + LLM Fuzzer: Research Summary

*Status: 2026-08-22. Written for the intern doing the work and the supervising professor. Everything marked "verified" was checked directly against the code on this machine. Everything attributed to a paper is cited by name only — I did not re-read the papers, so treat the numbers as reported, not as replicated.*

---

## The five things that actually matter

**1. We have two different benchmarks and we keep talking about them as one.** In this repo MANDO has usable prediction files for exactly **two** bug classes — reentrancy (142 contracts) and access_control (114). The 128-file annotated corpus that `simple_bench.py` runs on spans seven classes, and MANDO never sees 76 of those 128 files. So "verified confirmations over 128 contracts" measures *the fuzzer alone*; it cannot move the two-stage claim, which is the actual thesis. **Verified** (`twostage_eval.py` states `BUGS = ("reentrancy", "access_control")`; only two prediction JSONs exist at the repo root). Pre-register two endpoints and never pool them.

**2. MANDO already tells us which lines are vulnerable, and we throw that away.** `mando_targets.py` computes per-target `lines`, `methods` and `confidence`, then shells out to `fuzz.py` passing only path, budget, bug type and model. `fuzz.py` re-derives candidate lines by parsing the ground-truth annotation, which is deliberately stripped — so the prompt renders an empty list. **Verified** (the subprocess call at `mando_targets.py:171-172` carries none of the three fields). This is the cheapest real improvement available and it is specific to our architecture rather than borrowed from a paper.

**3. "RAG failed twice" is not a settled fact.** `rag_client.py` does not exist in `ge-sc-llm-origin` — only in the abandoned `ge-sc-llm` fork. `_rag_context` wraps the import in a bare `except: return ""`, so it has returned an empty string on every call in the canonical repo. The promised "second verified exemplar" in `build_system_prompt`'s docstring is not in the returned string either. **Verified.** At least one of our two RAG null results may have measured nothing. This does not mean build RAG attempt #3; it means stop writing "RAG measured no benefit" as evidence.

**4. The broken time_manipulation oracle is our prompt, not the model's failure.** `agent.py` STRATEGIES literally instructs the model to `assert(won == 0)`, and the exemplar file ships it. A correctly fixed lottery still has winners, so the test proves nothing. Zero of our time_manipulation records are negative-control verified. **Verified in the meta files** (across 142 records: 59 verified, 43 unsound, 9 legacy trusted, 5 unverified, 23 n/a).

**5. Our strongest claim rests on one unguarded function.** `negative_control()` runs the harness on an LLM-written "fixed twin" and treats a `STATIC_ONLY` result as proof of soundness. A twin whose functions all revert produces `STATIC_ONLY` for *any* oracle, good or bad. Nothing checks the twin still works. The "0 false positives" and "31–38% provably false" numbers both depend on this.

---

## Improve the fuzzer

### F1. Pass MANDO's lines and methods into the prompt
- **Effort:** hours. Add `--candidate-lines` / `--methods` passthrough to `fuzz.py`, thread into the target dict.
- **Cost:** $0 to build; ~$3.40 for one 48-contract re-run (reentrancy + access_control).
- **Expected effect:** unknown but plausibly large — the model currently gets no localisation at all.
- **How we'd know:** paired run on the same MANDO-flagged set; primary = verified confirmations; secondary = does the harness's covered lines intersect MANDO's flagged lines. **Check first:** many node records have `method: ""`, and on small files the flagged lines may span everything. Measure median lines-per-file before promising anything.

### F2. Put a liveness gate on the negative control
- **Effort:** ~1 day plus a few CPU-hours.
- **Cost:** $0 — every twin is cached on disk.
- **Expected effect:** defends an existing claim rather than adding capability. Re-run the verifier over cached twins and count how many VERIFIED results flip.
- **How we'd know:** this is a census, not a sample — no confidence interval needed. Record the twin/buggy coverage ratio for a week before enforcing a threshold, so we don't downgrade genuine results on a badly-calibrated cutoff.
- **Source:** *"Do Automated Fixes Truly Mitigate Smart Contract Exploits?"* reports that most reproducible repair tools break contract functionality in some cases. Reported, not replicated.

### F3. Adjudicate the 43 unsound verdicts offline before writing any new generator code
- **Effort:** 1 day, one throwaway script. **Cost:** $0 (slither is local, twins are cached).
- **Expected effect:** tells us whether "property expression is the bottleneck" is true. Split each unsound record into (A) twin was never actually fixed → negative control invalid, we discarded a true positive; (B) twin is clean and the oracle still doesn't discriminate → genuine oracle failure.
- **How we'd know:** this *is* the measurement. Hand-read five twins as a sanity check on the automated split.
- **Why it matters:** 25 of 33 reentrancy confirmations rejected, against 27 verified / 4 unsound for unchecked calls. That asymmetry looks more like a twin-generator problem than an oracle problem. This experiment decides whether the next month goes into twins or into oracles — do it before F4 or F5.

### F4. Deterministic template twins, and a three-valued verdict
- **Effort:** 2–3 days (the reentrancy mutex patcher is the hard one). **Cost:** negative — removes one API call per confirmed contract.
- **Expected effect:** reproducible twins (today a cache miss regenerates a different twin and can silently flip a verdict), plus a "inconclusive" verdict instead of collapsing twin-compile-failure into a passing CONFIRMED.
- **How we'd know:** paired re-adjudication of the existing 43 unsound records, McNemar on discordant pairs.
- **Caveat:** our corpus spans 0.4.x–0.8.x and regex patchers are version-brittle. Scope to 0.4.x first.

### F5. Fix the time_manipulation prompt; route the class to a differential oracle
- **Effort:** 3–4 hours for the prompt and exemplar rewrite; 3–5 days for a proper `vm.warp` / snapshot-and-replay differential test. **Cost:** ~$0.35 to re-run the five contracts.
- **Expected effect:** takes a class from zero sound oracles to possibly non-zero. It is 5 of 128 files, so it will not move the headline. Do it because it is cheap and embarrassing.
- **How we'd know:** report as a named case series, not a rate. n=5 supports no statistics.
- **Honest caveat:** the ICSE 2024 fuzzer survey found the block-dependency oracle broken in *every* fuzzer studied. There is no published sound generic timestamp oracle. Also, plenty of correct contracts legitimately depend on `block.timestamp` (vesting, deadlines), so a naive differential test will fire on them.

### F6. Free per-contract diagnostic: reach vs. property, automated
- **Effort:** half a day. **Cost:** $0 API — replay cached harnesses under the coverage config.
- **Expected effect:** turns the hand-done 10-contract "9 of 10 reached the line" table into a number we have for all 128, using `coverage_gap()`, which already exists.
- **How we'd know:** it is the measurement. It measures *reach*, not oracle quality — a complement to mutation scoring, not a substitute, but we can have it this week.

### F7. Plan-first prompting in the Echidna path
- **Effort:** hours. `_SYS_PLAN` already exists in `fuzz_foundry.py`; `agent.py` still generates in one shot. **Cost:** ~+2–3¢/contract.
- **How we'd know:** paired, with a pre-declared kill criterion. **Genuine risk:** we already ran plan-first on the Foundry arm and got zero new confirmations. The argument for trying again is that the two arms fail differently — Foundry fails at setup, the inline corpus fails at the property.
- **Do not add few-shot examples while in there.** The Solady/SUMO property-generation study reports few-shot as worse than zero-shot for every model tested.

### F8. Use the auditors' own proof-of-concept code (real-world arm)
Of 19,628 downloaded Solodit findings, roughly 13% contain a runnable test signature, and none of that reaches the prompt. The diagnosed failure on this arm is *setup reverts before reaching the bug* — and a PoC is exactly the setup choreography, written by a human who triggered it.
- **Effort:** 1–2 days. **Cost:** slightly longer prompts.
- **How we'd know:** restrict to findings that have a PoC, run paired, primary endpoint = deploy/reach rate (not confirmations — reach is the blocker and is measurable at higher n).
- **Caveat:** PoCs are written against the audit-time commit. Inject as prose context, not as code to compile. Check the join against our ~40 cloned repos before building.

---

## Improve MANDO

### M1. Report MANDO honestly on (buggy, fixed-twin) pairs before retraining anything
MANDO-HGT's negatives were selected as contracts that *no static tool flags*. So a safe-but-suspicious contract — a guarded external call, SafeMath arithmetic — is excluded from the negative class by construction. That is a plausible structural explanation for our 23 false flags. Measuring accuracy on twin pairs is the honest stage-1 number. **Effort:** days. **Cost:** $0. **Blocked** on the known cfg_cg graph-generation gap — do not start until that lands.

### M2. Report a risk-coverage curve, not a single operating point — but the naive version does not work
I computed it. Reentrancy: flag-everything gives precision 0.893 / recall 0.944; threshold ≥0.6 gives 0.917 / 0.775; threshold ≥0.7 gives **0.750** / 0.127 — precision drops *below* baseline. Access_control behaves similarly. `confidence_buggy` is badly calibrated and non-monotone, and today it is used only as a sort key.
- **Effort:** the curve took minutes and $0. A composite gate (confidence × `exploitability_check` status × whether the flagged line sits in a reachable function) is 1–2 days.
- **How we'd know:** build the cross-tab first — an afternoon, $0 — and only build the gate if it separates the 23 false flags. Stated plainly: the strongest single component is nearly useless, so the composite may be too.

### M3. Static pre-filtering of MANDO's flags — do the one-hour pre-check before writing code
GPTScan reports removing ~66% of false positives via LLM-named-facts + static confirmation; a large ICSE 2023 reentrancy study catalogues eight concrete, statically checkable causes of reentrancy false positives. Before building anything: hand-apply that eight-cause checklist to the 20 flag-but-clean contracts already sampled in `twostage_eval.py`, and count how many the fuzzer *already* rejects. **Our fuzzer already rejects 70% of MANDO's false positives, so the incremental gain could round to zero.** The real case for this is cost and the real-world arm, where MANDO's precision is far below its in-distribution 84%.

---

## What NOT to do (and why)

- **Do not run the RAG / exemplar ablation as specified.** It would compare an empty string against an empty string for ~$27. Spend 30 minutes instead confirming which historical RAG trial ran against a live client.
- **Do not build a Daikon-style invariant miner** (InvCon / InvCon+ / InvSol). Reported false-positive rates of 46% and 73.55%, and 0% on reentrancy and time manipulation — our two broken classes. Structurally these infer what the code *does*, which cannot separate a buggy contract from itself.
- **Do not fine-tune, and do not run FLAMES weights locally.** A single T4 (no bf16, no FlashAttention-2) rules out training. Reported per-class scores do not justify the inference path either.
- **Do not add an LLM-as-judge pass over generated oracles.** A controlled study reports LLMs are meaningfully *worse* at judging oracles than generating them, with correctness classification near chance. The executable negative control stays the arbiter.
- **Do not re-enable coverage-guided repair (Track C).** It is defaulted off, and all nine of our instrumented "misses" already sat above its 50% threshold. It would not have fired. Document it as retired so nobody re-litigates it.
- **Do not combine best-of-N with mutation-scored candidate selection as both were specified.** 10 mutants × 4 candidates × 128 contracts × ~40s ≈ 57 hours of serial CPU *inside* the generation loop. And the full proposed programme of paired 128-contract runs exceeds $200 against a few-hundred-dollar total budget.
- **Do not treat mutation testing as a big build yet.** The free version first: score the harnesses already on disk and check whether mutation score separates the 43 unsound from the 59 verified (say, AUC ≥ 0.7). $0, cached artifacts, and a genuine go/no-go. If it fails, we saved a month.

---

## Where the literature genuinely has no answer

There is no published sound generic oracle for timestamp dependence. Reported LLM oracle quality tops out near the human baseline on mutation score, so prompt engineering has a low ceiling. Equivalent mutants are an unsolved confound — usable for *ranking* candidates, not for reporting an absolute number. And the field's own survey declines to pool effectiveness numbers across studies because they are incomparable, which means our external comparisons will always be soft.

## Statistics, stated once

n will never exceed ~128. Every comparison must be **paired** on the same frozen contract set with McNemar on the discordant pairs; report per class, because unchecked-low-level-calls is 50 of 128 files and already 27/31, and will drown everything else. Report discordant counts alongside any p-value. (The `PYTHONHASHSEED` sampling bug this was originally raised against is already fixed and documented in `simple_bench.py`.)

---

## The single recommended next action

**Spend Monday on F3: adjudicate the 43 unsound verdicts offline with cached twins and local slither, and report the per-class split between "the twin was never fixed" and "the oracle doesn't discriminate."** It costs one day and zero dollars, it needs no new code in the pipeline, and its answer decides whether the next month goes into twin generation or into oracle generation. Every other item on this list is a guess until that number exists.