# Harness Generation — Improvement Plan (handoff to Fable 5)

**Goal:** raise the rate at which our system auto-generates a *meaningful* Echidna harness for
real-world / complex Solidity contracts — measured by **code coverage of the target contract** and
**confirm-rate on known-buggy contracts**, not just "did it compile."

This document is self-contained: read Section 0 to orient, Section 1–2 for the problem + how to
measure it, Section 3 for the solution tracks, Section 4–5 for the iteration/checking loop, Section 6
for the roadmap. Do NOT skip the measurement section — every change is judged against it.

> **STATUS — Phases 0, 1, 2 DONE.** Full results: **`benchmark/RESULTS_phase1_2.md`**.
> - Phase 0: `eval_harness_gen.py` + frozen `benchmark/manifest.json` + baseline (`BASELINE.md`).
> - Phase 1 (Track A): hollow gate (hollow-rate→0), interface-in-prompt, type-aware struct wrappers,
>   sounder strategy oracles (reentrancy victim-funding; selfdestruct **balance** oracle after finding
>   Echidna's EVM is EIP-6780; no-invent rule). `PROMPT_VERSION=v7`.
> - Phase 2 (Track C): coverage-guided repair with **best-of rollback** → **Tier S median coverage
>   30.9% → 52.2%**, non-regressive (15/15 compile), labeled 4/5 *sound* confirms.
> - **The wall that remains:** Tier L (real-world) still **1/6 compile, 0% coverage** — a compile/deploy
>   problem prompting can't touch. **Next = Track B (deployment scaffolds / interface grounding).**

---

## 0. Orientation (read these first)

- **Component:** `/data/marcusliow/ge-sc-llm/harness/fuzzing/` — the standalone, MANDO-free Echidna
  fuzzing component.
  - `agent.py` — **the thing to improve.** Generates harnesses. Two paths: `generate_one` (inline,
    single-file) and `generate_one_project` (multi-file Foundry projects). Also has the soundness
    gate (`make_safe_variant`/`negative_control`).
  - `run_echidna.py` — runs Echidna; `run_one(meta, config, test_limit, timeout, corpus_dir=)`;
    `coverage_pct(corpus_dir, only_file=)` parses `.lcov`; `COVERAGE_CONFIG` / `DEFAULT_CONFIG`.
  - `fuzz_dataset.py` — location-driven CLI for self-contained `.sol` (inline mode). `--coverage` flag.
  - `fuzz_finding.py` — Solodit-finding → clone repo → build → project-mode fuzz. `--coverage`,
    `--sample N`, `--one-per-repo`.
  - `exemplars/` — per-bug example harnesses shown to the LLM (inline, 0.4.x flavored).
  - `echidna_config.yaml` (coverage off) / `echidna_config_coverage.yaml` (coverage on).
- **Env:** `conda activate /data/marcusliow/envs/my_mando`; `export PATH=~/.foundry/bin:$PATH`;
  `export OPENAI_API_KEY=...`. Tools: `forge` (Foundry 1.7.1), `echidna`
  (`/data/marcusliow/tools/echidna/echidna`), `solc-select`, `slither`, `crytic-compile`.
- **Background memory:** `/home/marcusliow/.claude/projects/-data-marcusliow/memory/llm-harness-pipeline.md`
  (full history: project mode, coverage finding, the 15-run results).
- **Data:** self-contained benchmark = `experiments/ge-sc-data/source_code/<bug>/source_files/`;
  real-world = `data_collection/batch_*_extracted_contracts/tier_1_complete/*.json` (Solodit findings;
  the `.sol` is one file, deps live in the repo → cloned by `fuzz_finding.py`).

---

## 1. The problem (precise)

Harness generation **works well on small, self-contained contracts** (the `demo/` set: 90–100%
coverage, correct CONFIRMs) and **fails on large / custom protocol contracts**. Three observed
failure modes (all from real runs):

1. **Won't compile** — the LLM can't write a harness that compiles against a huge contract with
   complex types/constructors (e.g. `Market`, `CLOB`, `CollateralTracker`). 4 repair attempts exhaust.
2. **Compiles but reverts** — harness deploys but every call reverts before reaching contract logic
   (missing setup/state, wrong constructor args) → `ERROR` / 0% coverage.
3. **Hollow placeholder** (the worst, because it *looks* fine) — the LLM emits a harness that
   *compiles and deploys but does nothing*. Real example for `Book` (a `struct`, not a contract):
   ```solidity
   function attack() public {
       // This is a placeholder for the actual vulnerable function call
       // book.vulnerableFunction();          <-- commented out; attack() is EMPTY
   }
   function echidna_test_invariant() public view returns (bool) { return true; }  // always passes
   ```
   Result: `STATIC_ONLY` with **0% coverage** — a "no bug found" that tested nothing.

**Root causes:** (a) the LLM only gets a source blob, not the contract's real interface / how to
deploy it; (b) protocol contracts need multi-step state setup to reach their logic; (c) library/struct
"types" can't be `new`'d and need wrapper harnesses; (d) nothing rejects a hollow harness.

**Honest ceiling:** writing a real harness for an order-book/AMM contract is hard even for humans
(pro Echidna work uses human-authored invariants). The goal is to **move the frontier**, not to make
every contract auto-fuzzable. Coverage is the yardstick for when it worked.

---

## 2. Objective & measurement (the loop's ground truth — build this FIRST)

**Primary metric:** for each generated harness, **coverage % of the *target contract file*** (via
`run_echidna.coverage_pct(corpus_dir, only_file=<target>.sol)`), plus:
- **compile-success** (harness compiles),
- **deploy/run-success** (not ERROR),
- **confirm-rate on KNOWN-buggy contracts** (the real accuracy signal; see below),
- **hollow-rate** (harnesses with empty/trivial `attack()` or ~0% coverage).

**Build a repeatable eval harness (Fable 5's first deliverable):** `eval_harness_gen.py` that runs the
current `agent.py` over a fixed benchmark and emits a JSON scorecard (the metrics above, per contract
+ aggregate). Everything downstream is measured against this, same seed, same set.

**Benchmark tiers (fixed sets, don't change them between iterations):**
- **Tier S — self-contained (should already be ~90%+):** the `demo/` set + ~15 curated
  `ge-sc-data/*/source_files` singles. Regression guard: improvements must NOT drop these.
- **Tier M — self-contained-but-harder:** scraped `0x…` mainnet singles (varied, some deps).
- **Tier L — real-world multi-file:** a fixed `--sample` of Solodit `tier_1_complete` findings
  (record the seed). This is where the current system scores ~0–12% coverage.
- **A labeled sub-set with KNOWN bugs** (SmartBugs curated + a few Solodit findings whose bug type
  matches one of the 5 strategies) — used for **confirm-rate**, because coverage alone can be gamed.

**Success criteria (targets, tune with the baseline):**
- Tier L median target-coverage: **0–12% → ≥ 40%**, hollow-rate → **~0%**.
- Tier S coverage stays **≥ 90%** (no regression).
- Confirm-rate on the labeled buggy set **increases** (coverage gains must translate to catching real bugs).

---

## 3. Solution tracks (independent hypotheses — try cheapest first, keep what measures better)

Each track is a hypothesis to implement + measure against Section 2. They compose.

### Track A — Prompt & context engineering (cheapest; do first)
- **Forbid placeholders / hollow harnesses.** Explicit instruction + a post-gen check that rejects a
  harness whose `attack()` (or any entry point) makes no external call to the target, or contains
  `placeholder`/commented-only bodies → force a retry.
- **Feed the real interface, not just the blob:** extract the target's **function signatures,
  constructor signature, state variables, and modifiers** (via `slither` or `forge inspect`/ABI) and
  put them in the prompt as a structured "here is exactly what you can call."
- **Type-aware harnessing:** detect `struct`/`library`/`abstract`/`interface` vs concrete `contract`.
  For a struct-based "type" (like `Book`), generate a **wrapper contract** that holds the struct in
  storage and exposes its library functions — you can't `new` a struct.
- **Assertion-mode discipline:** the harness MUST use `assert(...)` (our config is assertion mode);
  reject `echidna_*` property-style stubs.
- **Better few-shot:** replace/augment `exemplars/` with GOOD *project-mode, 0.8.x* examples that show
  real deployment + real calls (the current exemplars are 0.4.x inline).

### Track B — Interface & deployment extraction (structured grounding)
- Auto-extract, per target: constructor args + their types, dependency contracts it needs, an ABI, and
  a suggested **deployment scaffold** (deploy deps → deploy target with plausible args).
- Tools: `slither` (already installed) for the call graph / signatures; `forge inspect <C> abi`.
- Give the LLM the scaffold as a starting point so it doesn't have to guess deployment.

### Track C — Coverage-guided iterative repair (the key feedback loop)
- Today the repair loop only feeds back **compile errors** and **runtime reverts**. Add a **coverage
  feedback** step: after a harness runs, if target-coverage is low, feed the coverage report back —
  *"your harness only executed lines X; functions {A,B,C} never ran; call them / set up the state to
  reach them"* — and retry. This directly optimizes the metric during generation.
- This is likely the **highest-leverage** change: it turns the objective into the training signal for
  the loop, iteration by iteration.

### Track D — Retrieval-augmented generation (RAG)
- Build a corpus of **known-good harnesses** (Trail of Bits `building-secure-contracts` examples, our
  own CONFIRMED harnesses, curated invariants). At generation time, retrieve the most similar
  (by contract shape / bug type / imports) and include as exemplars.
- Cheap infra; big grounding win for common contract families (ERC20, vault, AMM, order-book).

### Track E — Local open-source model + fine-tuning (the user's suggestion; a *later* research track)
- **Idea:** run a local code model (Qwen2.5-Coder, CodeLlama, DeepSeek-Coder) via Ollama/vLLM and
  **fine-tune** it on `(contract + interface + coverage-feedback) → good harness` pairs.
- **Honest assessment:** this is data-hungry and infra-heavy. Do NOT start here — start with A–D,
  which (a) may be enough, and (b) **generate the training data** (every good harness A–D produce, with
  its coverage score, is a labeled example). Once there are ~hundreds–thousands of scored
  (contract → harness, coverage) pairs, fine-tuning Qwen becomes viable and can be:
  - a **cheaper** drop-in for GPT-4o (cost/latency), and/or
  - **specialized** on Solidity-harness style, potentially beating a general model on this narrow task.
- **Method when warranted:** LoRA/QLoRA fine-tune on the collected pairs; reward = target-coverage
  (can use rejection-sampling / best-of-N with coverage as the selector, then SFT on the winners; later
  RLAIF/GRPO with coverage as reward if resources allow). Machine has a Tesla T4 (small) — LoRA on a
  7B is feasible; larger needs more GPU.
- **Decision gate:** only invest here if (i) A–D plateau below target AND (ii) ≥ ~1k scored pairs exist.

### Track F — Family templates + human-in-the-loop (pragmatic backstop)
- For recognizable families (ERC20, ERC4626 vault, order-book, AMM pair), maintain **template
  harnesses** with slots the LLM fills. Accept that a tail of complex contracts needs a **human
  harness** — provide a clean "here's the scaffold, finish it" handoff. This is industry reality.

### Track G — Self-critique / multi-agent check
- A second pass where the model **critiques its own harness** before running: "does `attack()` call
  the target? is there a real `assert`? will the constructor deploy?" Reject and regenerate on failure.
- Composes with the hollow-harness gate (Track A) — cheap, catches duds pre-fuzz.

---

## 4. Iteration structure (the loop — run this repeatedly)

```
1. BASELINE: run eval_harness_gen.py on Tiers S/M/L + labeled set → scorecard_0.json
2. Pick ONE track (start A, then C, then B/D; E only past the gate)
3. IMPLEMENT it (additively; keep the inline single-file path working)
4. MEASURE: re-run eval on the SAME sets/seed → scorecard_k.json
5. VERIFY (Section 5): is the gain real, or did it game coverage?
6. GATE: if it improves the metric without regressing Tier S → keep; else revert
7. Record the delta (scorecard_k vs baseline) + a one-line rationale
8. Repeat until targets (Section 2) are met or the track plateaus
```

**Order of attack (recommended):** A (forbid hollow + interface in prompt) → C (coverage feedback) →
B (deployment scaffold) → D (RAG) → G (self-critique) → F (templates for the tail) → E (fine-tune, only
if past the gate). Re-measure after every step; stack the winners.

---

## 5. Checking / validation (don't fool yourself)

- **Coverage can be gamed.** A harness that calls every function with junk args can raise coverage
  without testing anything meaningful. So *always* pair coverage with **confirm-rate on the labeled
  known-buggy set** — real improvement means catching known bugs, not just touching lines.
- **Hollow-harness gate as a hard check:** any harness with empty/trivial `attack()` or ~0% coverage is
  auto-flagged and does NOT count as a valid STATIC_ONLY.
- **Regression guard:** Tier S coverage must stay ≥ 90% after every change.
- **Adversarial spot-check:** read 3–5 generated harnesses per iteration by hand — do they actually
  exercise the vulnerable path, or just inflate coverage?
- **Held-out set:** keep a slice of Tier L unseen during prompt/RAG tuning to check generalization
  (critical before any fine-tuning claim).
- **Reproducibility:** fixed seeds, fixed benchmark sets, scorecards checked into the repo.

---

## 6. Phased roadmap & deliverables

- **Phase 0 — Instrumentation (prereq):** `eval_harness_gen.py` + the fixed benchmark tiers +
  baseline scorecard. Hollow-harness detector wired into `agent.py`.
- **Phase 1 — Cheap wins (Tracks A, G):** interface-in-prompt, forbid placeholders, type-aware
  wrappers, self-critique. Target: hollow-rate→0, Tier L coverage first jump.
- **Phase 2 — Coverage-guided repair (Track C):** the feedback loop. Target: biggest Tier L coverage gain.
- **Phase 3 — Grounding (Tracks B, D):** deployment scaffolds + RAG. Target: hit the Tier L ≥40% goal.
- **Phase 4 — Local model / fine-tune (Track E), IF past the gate:** collect the (contract→harness,
  coverage) dataset produced by Phases 1–3, LoRA-fine-tune Qwen, compare cost/quality vs GPT-4o on the
  held-out set.
- **Ongoing — Track F templates** for whatever families remain stubborn.

**Concrete code deliverables:** an eval script; a hollow-harness gate + interface-extraction helper in
`agent.py`; a coverage-feedback repair step in `generate_one`/`generate_one_project`; a RAG exemplar
store; (later) a fine-tuning dataset + training script. Keep everything additive; the working
single-file path and the demo must never regress.

---

## 7. Risks / honest expectations
- Some complex protocol contracts will still need **human harnesses** — plan for the tail (Track F).
- **Coverage ≠ correctness** — always cross-check with confirm-rate on known bugs.
- **Fine-tuning is contingent** on having enough scored data; don't front-load it.
- The **detection side (MANDO)** and **repo-build flakiness** are *separate* problems — out of scope
  here; this plan is only about harness generation quality.

## 8. First 3 steps for Fable 5
1. Build `eval_harness_gen.py` + fix the benchmark tiers; produce **baseline scorecard**.
2. Implement the **hollow-harness gate + interface-in-prompt** (Track A); re-measure.
3. Implement **coverage-guided repair** (Track C); re-measure. Report deltas vs baseline after each.
