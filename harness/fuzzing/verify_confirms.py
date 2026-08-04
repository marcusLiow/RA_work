#!/usr/bin/env python3
"""verify_confirms.py -- force the NEGATIVE CONTROL on every CONFIRMED result in a bench run.

Why this exists: the inline soundness gate is cost-aware -- `is_trivial_confirm` only verifies
confirms whose falsifying sequence is a SINGLE call, and accepts every multi-call confirm as
"trusted" WITHOUT running the control. So a bench's CONFIRMED count mixes verified results with
unverified ones. This re-checks all of them on the same footing:

    take the generated harness -> run it against an LLM-FIXED twin of the contract
      still fires  -> UNSOUND   (it fails regardless of the bug; a false positive)
      goes quiet   -> VERIFIED  (it was detecting the bug)
      won't compile/errors -> UNVERIFIED (inconclusive)

Usage: python verify_confirms.py <bench.json> [--model gpt-4o] [--out verified.json]
"""
import argparse, difflib, json, os, re, sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config  # noqa: E402  (external paths)
import agent  # noqa: E402

DATA = config.DATA_DIR
_MARK = agent._MARKER


def harness_of(gen_path):
    """Recover just the LLM's harness half from a generated combined file."""
    try:
        s = open(gen_path, errors="ignore").read()
    except OSError:
        return None
    return s.split(_MARK, 1)[1].strip() if _MARK in s else None



def _model_for_row(row, hvuln, explicit=None):
    """Which model to use for the fixed twin.

    This used to default to a hardcoded "gpt-4o", INDEPENDENTLY of whichever model
    produced the run being verified. Verifying a Claude run without passing the
    flag therefore called a different provider for every fix; with that provider's
    quota exhausted, every row returned "unverified" and the output read as a clean
    "0 verified" -- attributable to entirely the wrong cause.

    The generation step already records the model it used in the harness's
    meta.json, so read it from there. If it cannot be determined, fail loudly
    rather than guessing: a silent wrong-model run is worse than no run.
    """
    if explicit:
        return explicit
    name = row["file"]
    stem = name[:-4] if name.endswith(".sol") else name
    meta = os.path.join(agent.GEN_DIR, f"{stem}__{hvuln}.meta.json")
    try:
        m = json.load(open(meta)).get("model")
        if m:
            return m
    except Exception:
        pass
    raise SystemExit(
        f"cannot determine the model for {name}: no 'model' field in {meta}.\n"
        f"Pass --model explicitly, matching the run you are verifying.")



def emit_fix(out_dir, row, hvuln, src_path, src_text, safe_src, verdict):
    """Write a VERIFIED fix as a reviewable unified diff.

    Why this exists: make_safe_variant() already generates a corrected version of
    every confirmed contract, the negative control uses it once, and then it is
    discarded into a hidden cache file. But a `verified` verdict means precisely
    that the test FAILS on the original and PASSES on this fix -- i.e. the fix is
    *machine-checked*, not merely suggested. That is worth emitting.

    Only `verified` fixes are written. On `unsound` the test fires on both
    versions, so it tells us nothing about whether the fix is correct; presenting
    such a fix as validated would be a straightforward misrepresentation.

    A unified diff, not the rewritten file: the twin is a whole-file regeneration
    and can run to tens of kilobytes, which nobody reviews. The diff shows only
    what changed.
    """
    if verdict != "verified":
        return None
    os.makedirs(out_dir, exist_ok=True)
    name = row["file"]
    stem = name[:-4] if name.endswith(".sol") else name
    path = os.path.join(out_dir, f"{stem}__{hvuln}.diff")

    diff = "".join(difflib.unified_diff(
        src_text.splitlines(keepends=True),
        safe_src.splitlines(keepends=True),
        fromfile=f"a/{name}", tofile=f"b/{name}", n=3))
    if not diff.strip():
        return None                      # twin identical to source -> nothing to suggest

    header = [
        f"# Suggested fix: {name}",
        f"#",
        f"# Vulnerability class : {hvuln}"
        + (f"   (corpus label: {row.get('type')})" if row.get("type") != hvuln else ""),
        f"# Evidence            : negative control VERIFIED -- the generated test fails",
        f"#                       on the original and passes on this fix.",
        f"# Confirmed by        : {row.get('confirmed_by') or 'echidna-oracle'}",
        f"#",
        f"# CAVEATS",
        f"#  - This is the standard mitigation for this bug class, applied by a",
        f"#    language model. It is not a bespoke analysis of this contract.",
        f"#  - 'Verified' means the test discriminates this fix from the original.",
        f"#    It does NOT prove the fix is complete, nor that the defect matches",
        f"#    the corpus label.",
        f"#  - Review before applying.",
        "", ""]
    with open(path, "w") as fh:
        fh.write("\n".join(header) + diff)
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bench")
    ap.add_argument("--model",
                    help="generation model. DEFAULT: read from the run's own "
                         "generated/<stem>__<bug>.meta.json. Only override "
                         "deliberately -- see _model_for_row()")
    ap.add_argument("--out")
    ap.add_argument("--emit-fixes", metavar="DIR", nargs="?", const="fixes",
                    help="write each VERIFIED fix as a unified diff into DIR "
                         "(default 'fixes'). Only verified fixes are emitted.")
    ap.add_argument("--rt-limit", type=int, default=50000)
    ap.add_argument("--rt-timeout", type=int, default=300)
    args = ap.parse_args()

    rows = json.load(open(args.bench))
    conf = [r for r in rows if r.get("echidna") == "CONFIRMED"]
    print(f"verifying {len(conf)} CONFIRMED result(s) from {os.path.basename(args.bench)}\n")

    out = []
    for i, r in enumerate(conf, 1):
        name, vuln = r["file"], r["type"]
        # `vuln` is the CORPUS LABEL (the folder the .sol lives in). It is NOT
        # necessarily the strategy that produced the confirming harness: bug types
        # with no entry in agent.STRATEGIES (denial_of_service, front_running) run
        # in all-strategies mode, so a denial_of_service file can be confirmed by,
        # say, an access_control oracle. Looking the harness up by the label found
        # nothing and silently skipped those rows as "unverified" -- i.e. exactly
        # the bug types that most need checking could never be checked.
        hvuln = r.get("echidna_vuln") or vuln      # the strategy that actually fired
        stem = name[:-4] if name.endswith(".sol") else name
        src_path = os.path.join(DATA, vuln, "source_files", name)   # label -> folder
        gen = os.path.join(agent.GEN_DIR, f"{stem}__{hvuln}_for_echidna.sol")
        print(f"[{i}/{len(conf)}] {vuln:26} {name[:30]:30} ...", end=" ", flush=True)

        harness = harness_of(gen)
        if not harness or not os.path.exists(src_path):
            print("SKIP (no generated harness on disk)")
            out.append({**r, "soundness": "unverified", "why": "harness/source missing"})
            continue

        src_text = open(src_path, errors="ignore").read()
        m = re.search(r"pragma\s+solidity\s*([^;]+);", src_text)
        prag = m.group(1).strip() if m else "0.4.25"
        target = {"contract": name, "source_path": src_path, "vuln_type": hvuln, "pragma": prag}
        solc_v = agent.ensure_solc(agent.pragma_to_solc(prag))

        safe = agent.make_safe_variant(target, _model_for_row(r, hvuln, args.model))
        if not safe:
            print("UNVERIFIED (could not build safe twin)")
            out.append({**r, "soundness": "unverified", "why": "safe-variant generation failed"})
            continue
        verdict = agent.negative_control(harness, safe, solc_v,
                                         f"verify_{stem}__{hvuln}",
                                         args.rt_limit, args.rt_timeout)
        fix_path = None
        if args.emit_fixes:
            fix_path = emit_fix(args.emit_fixes, r, hvuln, src_path, src_text,
                                safe, verdict)
        mark = {"verified": "VERIFIED  ✅", "unsound": "UNSOUND   ❌ (false positive)",
                "unverified": "UNVERIFIED ⚠️"}[verdict]
        if fix_path:
            mark += f"  -> {os.path.basename(fix_path)}"
        print(mark)
        out.append({**r, "soundness": verdict})

    c = Counter(o["soundness"] for o in out)
    print(f"\n{'='*58}\n  NEGATIVE-CONTROL VERIFICATION\n{'='*58}")
    print(f"  confirmations checked : {len(out)}")
    print(f"  VERIFIED (real bug)   : {c.get('verified',0)}")
    print(f"  UNSOUND (FALSE POS)   : {c.get('unsound',0)}")
    print(f"  UNVERIFIED (unknown)  : {c.get('unverified',0)}")
    byk = Counter((o["soundness"], "buggy_N" if o["file"].startswith("buggy_") else "0x scraped")
                  for o in out)
    print(f"\n  by file kind: {dict(byk)}")
    if args.out:
        json.dump(out, open(args.out, "w"), indent=2)
        print(f"\n-> {args.out}")


if __name__ == "__main__":
    main()
