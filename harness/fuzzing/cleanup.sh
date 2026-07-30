#!/usr/bin/env bash
# cleanup.sh -- tidy the fuzzing folder down to the working set.
#
#   ./cleanup.sh          DRY RUN (default) -- prints what it would do, changes nothing
#   ./cleanup.sh --apply  actually do it
#
# Policy: MOVE to archive/, do not delete. Several stale files are the raw evidence
# behind findings cited in Marcus_Report_week10.md, so losing them would break the
# report's audit trail. Only two genuinely worthless files are deleted outright, plus
# caches that regenerate themselves.
#
# The whole folder is ~2 MB. This is about making the working set obvious, not disk.

set -uo pipefail
cd "$(dirname "$0")" || exit 1

# guard: refuse to run anywhere but the fuzzing folder
[ -f fuzz.py ] && [ -f agent.py ] || { echo "refusing: not the fuzzing folder"; exit 1; }

APPLY=0
[ "${1:-}" = "--apply" ] && APPLY=1
if [ "$APPLY" = 0 ]; then
  echo "=== DRY RUN -- nothing will change. Re-run with --apply to execute. ==="
else
  echo "=== APPLYING ==="
fi
echo

STAMP="archive/stale-$(date +%Y%m%d)"
run() { if [ "$APPLY" = 1 ]; then "$@"; else echo "    would: $*"; fi; }

move() {  # move() <dest> <files...>
  local dest="$1"; shift
  for f in "$@"; do
    [ -e "$f" ] || continue
    run mkdir -p "$dest"
    run git mv "$f" "$dest/" 2>/dev/null || run mv "$f" "$dest/"
  done
}

# ---------------------------------------------------------------- 0. NEVER TOUCH
# Listed so the working set is reviewable at a glance, not because the script acts on them.
cat <<'KEEP'
--- KEEP: core pipeline (9) ---------------------------------------------------
  fuzz.py                  entry point / router (.sol -> inline, .json -> real-world)
  agent.py                 inline oracle generation (Claude)   [+ usage.jsonl logging]
  fuzz_dataset.py          inline Echidna driver
  run_echidna.py           Echidna runner (inline)
  run_ityfuzz_inline.py    ItyFuzz generic detectors (inline)
  fuzz_finding.py          clone repo@commit, submodules, deps (real-world)
  fuzz_foundry.py          real-world generation (inherits repo setUp())
  run_echidna_foundry.py   Echidna via Foundry
  run_ityfuzz.py           ItyFuzz on a cloned project

--- KEEP: measurement (3) -----------------------------------------------------
  verify_confirms.py       forced negative control -- the soundness gate
  simple_bench.py          inline benchmark driver
  floor_sweep.py           real-world deployability sweep (no API cost)

--- KEEP: diagnostics (2) -----------------------------------------------------
  diag_missed.py           coverage diagnosis -- produced the report's section 4 finding
  diag_capture.py          per-attempt oracle capture -- needed for the open
                           time_manipulation question (section 9.1)

--- KEEP: optional ------------------------------------------------------------
  rag_client.py            default OFF, lazily imported; RAG_INTEGRATION_REPORT.md
                           documents the negative result and needs it inspectable

--- KEEP: results CITED in the report -- deleting these breaks the audit trail --
  bench_claude.json  verified_claude.json      current Claude run (section 9)
  bench_sb6.json     verified_sb6.json         GPT-4o baseline (section 9)
  bench_levers.json  verified_levers.json      levers run (section 9 comparison table)
  diag_missed.json                             coverage finding (section 4)
  floor_sample.json  floor_sample_targets.json floor_sweep_batch1_targets.json
  usage.jsonl  usage_probe.jsonl               cost measurement
  generated/                                   23 live harnesses + meta.json proving
                                               model=claude-sonnet-5 provenance,
                                               + safe/ctrl twins evidencing section 9.1
  coverage/                                    diag_missed output backing section 4
  Marcus_Report_week10.md  RAG_INTEGRATION_REPORT.md  FUZZERS_EXPLAINED.md
KEEP
echo

# ------------------------------------------------- 1. archive: superseded RAG A/B data
echo "--- ARCHIVE: RAG A/B raw data (superseded by RAG_INTEGRATION_REPORT.md) ---"
move "$STAMP/rag-ab" \
  ab128_noRAG.json ab128_noRAG_v2.json ab128_RAG.json ab_noRAG.json \
  verified_ab128_RAG.json
echo

# --------------------------------- 2. archive: samples from the BUGGY hash(t) sampler
# These are not merely stale. Unlabelled, they invite exactly the invalid
# cross-run comparison that had to be corrected in section 9 -- the sampler
# randomised per process, so their file sets do not match anything current.
echo "--- ARCHIVE: pre-crc32 samples (INVALID for cross-run comparison) ---"
move "$STAMP/invalid-sampler-do-not-compare" \
  simple_bench.json simple_bench_rand.json bench_smartbugs.json verified_confirms.json
echo

# ------------------------------------------------- 3. archive: superseded docs / tools
echo "--- ARCHIVE: superseded docs and one-off diagnostics ---"
move "$STAMP/docs" PIPELINE_IMPROVEMENT_PLAN.md
move "$STAMP/tools" diag_negfix.py
echo

# ------------------------------------------------- 4. archive: older run artefacts
echo "--- ARCHIVE: older demo / benchmark artefacts ---"
move "$STAMP" demo benchmark
echo

# ------------------------------------------------- 5. delete: genuinely worthless
echo "--- DELETE: empty / stray artefacts ---"
# verified_ab128_noRAG.json is 2 bytes: the run whose OpenAI quota was exhausted
# mid-flight, so it contains no verifications at all.
for f in verified_ab128_noRAG.json foundry_report.json; do
  [ -e "$f" ] && run rm -f "$f"
done
[ -d solutions ] && [ -z "$(ls -A solutions 2>/dev/null)" ] && run rmdir solutions
echo

# ------------------------------------------------- 6. delete: regenerable caches
echo "--- DELETE: caches (regenerate on next run) ---"
[ -d __pycache__ ]    && run rm -rf __pycache__
[ -d crytic-export ]  && run rm -rf crytic-export
echo

if [ "$APPLY" = 0 ]; then
  echo "=== DRY RUN complete -- nothing changed. Run './cleanup.sh --apply' to execute. ==="
else
  echo "=== done. archived under $STAMP/ ==="
fi
