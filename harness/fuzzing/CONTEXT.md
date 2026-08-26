# What Claude believes about this project

Written 2026-08-04 so Marcus can correct it. Every claim is tagged:

- **[V]** verified today by reading code / running it / re-deriving from raw data
- **[B]** believed, from earlier in the session or memory, NOT re-verified
- **[?]** unknown or uncertain
- **[X]** I asserted this and it was WRONG

---

## 1. The goal

**[B]** Two-stage smart-contract vulnerability detection. Stage 1 is MANDO, a
graph neural network that flags contracts and lines as vulnerable. Stage 2 (this
work) tries to *dynamically confirm* those flags by generating an executable test
and running fuzzers against it.

**[B]** The wider target workflow you drew has 11 steps: input -> detect
(MANDO+Slither) -> analyse (RAG+Qwen) -> generate tests -> run Echidna -> fix test
bugs -> cross-check -> fix code -> re-verify -> document -> fine-tune.
My mapping: 6 done, 3 partial, 1 replaced (RAG/Qwen -> Claude, no RAG), 1 dropped
(fine-tuning).

**[V]** Slither is NOT used as a detector — only as a PATH dependency Echidna
needs. So steps 2 and 7 are half-built.

---

## 2. Where things live

**[V]** `/data/marcusliow/ge-sc-llm` — your working fork. Branch
`marcus/fuzzer-snapshot`, ~21 commits, **nothing pushed**.

**[V]** `/data/marcusliow/ge-sc-llm-origin` — the clean/canonical copy. Branch
`marcus/fuzzer-integration`, ~18 commits, **nothing pushed**. Owned by `minh` on
disk but it is YOUR private copy: minh has his own at `/data/minh/ge-sc-llm`, and
this one sits inside your home tree with its own independent `.git`.

**[V]** `/data/joeysaw/sc-agentic-audit` — Joey's RAG service. Readable by you via
the `apm-repo` group. Your own copy is `/data/marcusliow/ragsvc/`, running on
port 8001 (hers on 8000).

**[V]** `harness/fuzzing/` is the component: 5,276 lines, 14 modules + tests.

**[V]** Nothing anywhere is pushed to a remote. Single machine, no backup.

---

## 3. The data

**[V]** `experiments/ge-sc-data/source_code/` — 846 standalone `.sol`, foldered by
bug type. **128** carry inline ground truth (`// <yes> <report> X` and
`@vulnerable_at_lines`). The other 85% are folder-labelled from a static analyser,
i.e. unverified claims.

**[V]** Per type: unchecked_low_level_calls 190 (50 annotated), reentrancy 142
(31), arithmetic 120 (15), access_control 114 (17), time_manipulation 100 (5),
denial_of_service 92 (6), front_running 88 (4).

**[V]** `cleaned_buggy_curated/` = the same contracts with annotations stripped.
`buggy_curated/` = MANDO graph data (`.gpickle`), NOT contracts.

**[V]** `data_collection/batch_1_extracted_contracts/tier_1_complete/` — 80 audit
findings as JSON. 94% carry a `recommendation` (the fix), 39% a `poc`, 98%
`problem_code` and `referenced_lines`. These dedupe to **40 distinct
deployment targets** by (repo, sha, path).

**[V]** There IS a negative class: reentrancy 71 buggy / 71 clean,
access_control 56/58 by `true_label`. BUT it is confounded — clean is 100%
mainnet-scraped, buggy is 66% synthetic/curated, so style alone could separate
them.

---

## 4. The pipeline

**[V]** `fuzz.py` routes by *compiling* the input: standalone `.sol` -> inline
path; `.json` finding -> real-world path.

**[V]** Inline path: `run_ityfuzz_inline.py` (detectors, no LLM) ->
`fuzz_dataset.py` -> `agent.py` (Claude writes an Echidna harness; gates; repair
loop) -> `run_echidna.py`.

**[V]** Real-world path: `fuzz_finding.py` (clone repo@commit) ->
`fuzz_foundry.py` (test inherits the repo's own `setUp()`) -> `run_ityfuzz.py`,
`run_echidna_foundry.py`.

**[V]** The negative control is the load-bearing mechanism: a confirmation counts
only if the test FAILS on the buggy contract and PASSES on an auto-generated
fixed twin. As of today it runs unconditionally (it used to skip multi-call
confirms as "trusted", which was measurably wrong).

**[V]** `mando_targets.py` bridges MANDO -> fuzzer. Label discipline is enforced
structurally: `select_targets()` gets a dict with `true_label` stripped.

**[V]** Model is `claude-sonnet-5` via Anthropic's OpenAI-compatible endpoint.
~7.2 cents per contract (5,181 in / 3,770 out tokens per call, measured).

---

## 5. Results

### Valid

**[V]** Two-stage evaluation, 64 contracts, run TODAY after the leak was closed:
- MANDO alone (256 contracts): precision 84%, recall 94%
- Fuzzer confirms 81% of MANDO's true positives, rejects 70% of its false ones
- Projected two-stage: precision 93%, recall 76%
- The fuzzer independently found 6 of the 7 bugs MANDO missed
- All 16 Echidna confirmations passed the negative control, 0 unsound
- 5 of 64 runs did not complete and were excluded

**[V]** Real-world deployability, 40 targets: 28 BASE_DEPLOYS, 4 BASE_FAIL,
8 NEEDS_FORK_RPC (panoptic needs an archive node we do not have). So 28/40 = 70%,
or 28/32 = 88% excluding the ones we cannot run.

**[V]** Coverage diagnostic: on 10 contracts the fuzzer MISSED, it reached the
annotated vulnerable line in 9 of 10, at 68.8–100% coverage. So the bottleneck is
the property/oracle, not the fuzzer's search.

### Invalidated — do not quote

**[V]** Everything measured before today on the annotated corpus: 26%, 35%, 41%,
56% detection, and the earlier two-stage precision. All were produced with the
model being shown the answer (see §6).

**[V]** `bench_full128_INVALID_gate_signals_bug.json` — 35 of 128 runs crashed on
a bug I introduced.

**[V]** The gpt-4o vs Claude comparison — different samples (11/23 overlap), and
the arms contradict each other.

---

## 6. Defects found (and who caused them)

**[V]** **Ground-truth leak, pre-existing.** `// <yes> <report>` and
`@vulnerable_at_lines` were pasted into the prompt, and the line number was
relabelled "static analyser's suspected lines". Fixed today by
`strip_ground_truth()` (in-memory only; dataset never written).

**[V]** **Conditional negative control, pre-existing.** Multi-call confirms were
accepted untested. All 13 confirmations in one benchmark passed that shortcut and
4 were provably false. Now unconditional.

**[V]** **Crashed stage read as a clean negative, pre-existing.** `_run()` exit
codes were discarded. Now surfaced as `STAGE_FAILED` / `INCOMPLETE`.

**[V]** **Wrong bug class reported, pre-existing.** ItyFuzz's reentrancy detector
firing on a denial_of_service contract was indistinguishable from a correct hit.
Now `confirmed_class` / `class_matches_label`.

**[V]** **Field passthrough, pre-existing.** `simple_bench.py` hand-copied a
whitelist and silently dropped every new field. Fixed forward-compatibly.

**[V]** **`gate_signals` unbound — MY bug.** Introduced in the negative-control
change; crashed 27% of a 128-contract run. My first fix was incomplete; the real
one needed pre-initialising before the outer `if rt_check:`.

**[V]** **`exploitability_check` has a proven false negative.** It called
`reentrancy_insecure.sol` unexploitable and the negative control then proved the
bug real. Keep it as an annotation; never gate on it.

---

## 7. Open / unknown

**[?]** **How were MANDO's prediction files generated?** We have them for
reentrancy and access_control only, dated 13/15 June. `graph_classifier.py` does
NOT write them (it trains and reports F1). `test/run_cfg_only_all_checkpoints.py`
writes a different format. Probably a patched `graph_classifier.py`, possibly in
your uncommitted changes. **This blocks extending the two-stage test past 2 of 7
bug types.**

**[V]** MANDO HAS checkpoints and graphs for all 7 types — the models exist, only
the saved predictions are missing.

**[?]** Whether the `time_manipulation` oracles are structurally inexpressible.
The earlier claim was withdrawn (our own data contradicted it). `diag_capture.py`
was the tool to settle it and **it does not import** (IndexError at module level).

**[?]** How much the leak was actually worth. Never measured.

**[V]** `parity_wallet_bug_2.sol` carries a `<yes>` marker but `true_label=0`.
Our runs disagree with each other on it. Either a benchmark labelling error or
run-to-run variance; unresolved.

**[V]** Panoptic needs an archive-node RPC (8 of 40 real-world targets). Needs a
provider key or an explicit exclusion.

**[V]** An orphaned Echidna process (pid 2636115) has been running **21+ days**.

---

## 8. Where I have been unreliable

**[X]** "52 findings lost to cloning failures" — no, `NOT_RUN` was a
`--per-repo 2` sampling cap.

**[X]** "16 of 80 deployable" — conflated findings with distinct targets.

**[X]** "gpt-4o had 15 raw confirmations" — 10.

**[X]** "pyflakes would have caught the unbound-variable bug" — verified against a
reproduction: it does not. pylint E0606 does.

**[X]** "Just run `graph_classifier.py` five more times" — it does not write
prediction files.

**[X]** Deployability quoted variously as 20%, 38%, 57%. The measured figure on
40 targets is 70%.

Common cause: asserting from partial reads instead of verifying. Where a number
matters, it should be re-derived from the raw file, not recalled.

---

## 9. Your stated preferences

**[B]** Show plans before editing; you prefer to run commands yourself where it
matters; you push back on unverified claims (correctly).

**[B]** The deliverable is a report for your professor. `MANDO_FUZZER_REPORT.md`
(~7,200 words) plus `APPENDIX_B_component_reference.md`. Author fields are still
placeholders and the references section is explicitly unverified.
