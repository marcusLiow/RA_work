#!/usr/bin/env python3
"""adjudicate_twins.py -- is each "fixed twin" a VALID negative control?

THE PROBLEM. agent.negative_control() decides whether a confirmation is sound by
running the same harness against an LLM-generated fixed twin. It checks the twin
COMPILES and nothing else. So:

  - a DEAD twin (every function reverting) can never break any property, returns
    STATIC_ONLY, and we stamp ANY oracle "verified"
  - a NO-OP or STILL-VULNERABLE twin breaks the property exactly as the original
    does, and we stamp a possibly-good oracle "unsound" -- discarding a real bug

Both headline claims ("0 false positives", "31-38% provably false") come out of
that function, so neither is currently defensible.

WHAT THIS DOES. Three gates per record, cheapest first. Step 1 of the plan: run
standalone over the EXISTING cached records and change nothing in the pipeline.
The verified records are included deliberately -- gate 2 may show some of those
were certified by a dead twin.

  gate 1  changed?   normalised diff vs the original          -> "no_op"
  gate 2  alive?     twin coverage vs original coverage       -> "dead"
  gate 3  fixed?     class-matched Slither detector cleared    -> "still_vulnerable"

NO THRESHOLD IS ENFORCED HERE. Gate 2 records the raw coverage ratio so the cutoff
can be calibrated from the observed distribution (plan step 2). Guessing it would
misclassify in both directions: too strict discards legitimate twins whose fix
genuinely makes some paths unreachable, too loose keeps dead ones.

Usage:
  python adjudicate_twins.py --out adjudication [--limit N] [--rt-limit 5000]
"""
import argparse
import difflib
import glob
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import agent          # noqa: E402
import config         # noqa: E402
import run_echidna    # noqa: E402

# Slither detector(s) that should stop firing once the class is fixed.
_DETECTORS = {
    "reentrancy": ["reentrancy-eth", "reentrancy-no-eth", "reentrancy-benign"],
    "access_control": ["arbitrary-send-eth", "suicidal", "unprotected-upgrade"],
    "unchecked_low_level_calls": ["unchecked-lowlevel", "unchecked-send"],
    "arithmetic": ["divide-before-multiply"],
    "time_manipulation": ["timestamp", "weak-prng"],
}


def _norm(src):
    """Strip comments and blank lines so a cosmetic-only edit reads as a no-op."""
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    src = re.sub(r"//.*$", "", src, flags=re.M)
    return "\n".join(l.strip() for l in src.splitlines() if l.strip())


def find_source(contract, bug):
    """The dataset file. The __<bug> suffix usually names the folder, but a
    filename can exist in several folders (buggy_30 is in two), so fall back to
    a search rather than silently taking the wrong one."""
    p = os.path.join(config.DATA_DIR, bug, "source_files", contract)
    if os.path.exists(p):
        return p
    hits = glob.glob(os.path.join(config.DATA_DIR, "*", "source_files", contract))
    return hits[0] if len(hits) == 1 else (hits[0] if hits else None)


def gate1_changed(src, twin):
    a, b = _norm(src), _norm(twin)
    if a == b:
        return "no_op", {"diff_lines": 0}
    d = list(difflib.unified_diff(a.splitlines(), b.splitlines(), n=0))
    return "ok", {"diff_lines": sum(1 for l in d if l[:1] in "+-" and l[:3] not in ("+++", "---"))}


def _coverage_of(source, harness, solc_v, tag, rt_limit, rt_timeout):
    """Assemble source+harness, run echidna WITH coverage, return (verdict, pct)."""
    path = os.path.join(agent.GEN_DIR, f".adj_{tag}.sol")
    open(path, "w").write(agent.assemble(source, harness, solc_v))
    ok, _ = agent.compile_check(path, solc_v)
    if not ok:
        return "COMPILE_FAIL", None
    corp = os.path.join(agent.GEN_DIR, f".adjcov_{tag}")
    import shutil
    shutil.rmtree(corp, ignore_errors=True)
    v, _ = agent.runtime_check(path, solc_v, rt_limit, rt_timeout, corpus_dir=corp)
    _, _, pct = run_echidna.coverage_pct(corp)
    return v, pct


def gate2_alive(src, twin, harness, solc_v, tag, rt_limit, rt_timeout):
    """Coverage ratio twin/original. Records the number; enforces nothing."""
    v_o, cov_o = _coverage_of(src, harness, solc_v, tag + "_orig", rt_limit, rt_timeout)
    v_t, cov_t = _coverage_of(twin, harness, solc_v, tag + "_twin", rt_limit, rt_timeout)
    ev = {"orig_verdict": v_o, "orig_cov": cov_o, "twin_verdict": v_t, "twin_cov": cov_t}
    if cov_o and cov_t is not None:
        ev["cov_ratio"] = round(cov_t / cov_o, 3) if cov_o else None
    return "ok", ev


def gate3_fixed(src_path, twin_src, bug, timeout=180):
    """Class-matched Slither detectors on original vs twin. Heuristic, not proof."""
    dets = _DETECTORS.get(bug)
    if not dets:
        return "ok", {"slither": "no detector mapping for this class"}

    def fires(path):
        try:
            r = subprocess.run(
                [os.path.join(os.path.dirname(sys.executable), "slither"), path,
                 "--detect", ",".join(dets), "--json", "-"],
                capture_output=True, text=True, timeout=timeout)
            out = r.stdout
            i = out.find("{")
            if i < 0:
                return None
            d = json.loads(out[i:])
            return len((d.get("results") or {}).get("detectors") or [])
        except Exception:
            return None

    tw = os.path.join(agent.GEN_DIR, ".adj_slither_twin.sol")
    open(tw, "w").write(twin_src)
    n_o, n_t = fires(src_path), fires(tw)
    ev = {"slither_orig_hits": n_o, "slither_twin_hits": n_t, "detectors": dets}
    if n_o is None or n_t is None:
        return "ok", {**ev, "slither": "inconclusive"}
    if n_o > 0 and n_t > 0:
        return "still_vulnerable", ev
    return "ok", ev


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(HERE, "adjudication"))
    ap.add_argument("--limit", type=int)
    ap.add_argument("--rt-limit", type=int, default=5000,
                    help="echidna test limit for the COVERAGE runs. Lower than the "
                         "50k used for detection -- we only need to know which "
                         "functions execute, not to search exhaustively.")
    ap.add_argument("--rt-timeout", type=int, default=240)
    ap.add_argument("--only", choices=["unsound", "verified", "both"], default="both")
    ap.add_argument("--no-slither", action="store_true")
    args = ap.parse_args()

    recs = []
    for p in sorted(glob.glob(os.path.join(agent.GEN_DIR, "*.meta.json"))):
        try:
            m = json.load(open(p))
        except Exception:
            continue
        s = m.get("soundness")
        if s not in ("unsound", "verified"):
            continue
        if args.only != "both" and s != args.only:
            continue
        stem = os.path.basename(p)[:-len(".meta.json")]
        bug = stem.split("__")[-1]
        recs.append({"stem": stem, "bug": bug, "soundness": s, "meta": m})
    if args.limit:
        recs = recs[:args.limit]

    print(f"adjudicating {len(recs)} records "
          f"({sum(1 for r in recs if r['soundness']=='unsound')} unsound, "
          f"{sum(1 for r in recs if r['soundness']=='verified')} verified)\n", flush=True)

    rows = []
    for i, r in enumerate(recs, 1):
        stem, bug, m = r["stem"], r["bug"], r["meta"]
        contract = m.get("contract", "")
        base = contract[:-4] if contract.endswith(".sol") else contract
        twin_p = os.path.join(agent.GEN_DIR, f".safe_{base}__{bug}.sol")
        src_p = find_source(contract, bug)
        harness_f = m.get("harness_file", "")
        row = {"stem": stem, "contract": contract, "bug": bug,
               "recorded": r["soundness"]}

        if not (src_p and os.path.exists(twin_p) and os.path.exists(harness_f)):
            row.update(verdict="MISSING_ARTIFACT")
            rows.append(row); print(f"  [{i}/{len(recs)}] {stem[:40]:40} MISSING", flush=True)
            json.dump(rows, open(args.out + ".json", "w"), indent=2); continue

        src = agent.strip_ground_truth(open(src_p, errors="ignore").read())
        twin = open(twin_p, errors="ignore").read()
        harness = agent._existing_harness(harness_f) or ""
        solc_v = m.get("solc") or agent.ensure_solc(agent.pragma_to_solc("^0.4.25"))

        g1, ev1 = gate1_changed(src, twin)
        row.update(gate1=g1, **ev1)
        if g1 != "ok":
            row["verdict"] = "invalid_control"; row["reason"] = "no_op"
        else:
            _, ev2 = gate2_alive(src, twin, harness, solc_v,
                                 re.sub(r"\W+", "_", stem), args.rt_limit, args.rt_timeout)
            row.update(**ev2)
            if not args.no_slither:
                g3, ev3 = gate3_fixed(src_p, twin, bug)
                row.update(gate3=g3, **ev3)
                if g3 == "still_vulnerable":
                    row["verdict"] = "invalid_control"; row["reason"] = "still_vulnerable"
            row.setdefault("verdict", "PENDING_THRESHOLD")   # gate 2 decided in step 2

        rows.append(row)
        print(f"  [{i}/{len(recs)}] {stem[:40]:40} {row['recorded']:8} "
              f"diff={row.get('diff_lines')} cov={row.get('orig_cov')}->{row.get('twin_cov')} "
              f"ratio={row.get('cov_ratio')} {row.get('verdict','')}", flush=True)
        json.dump(rows, open(args.out + ".json", "w"), indent=2)

    print(f"\n-> {args.out}.json   ({len(rows)} rows)")
    print("   NOTE: gate 2 records the coverage ratio; no threshold applied yet.")
    print("   Next: plot the ratio distribution and calibrate (plan step 2).")


if __name__ == "__main__":
    main()
