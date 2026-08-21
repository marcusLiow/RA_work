#!/usr/bin/env python3
"""twostage_eval.py -- measure MANDO, the fuzzer, and the two together.

Answers three questions on one stratified sample:
  1. How accurate is MANDO alone?          (from its own labels; no fuzzing needed)
  2. How accurate is the fuzzer alone?     (run it, compare to ground truth)
  3. Does confirming MANDO's flags help?   (does precision rise, and what does
                                            it cost in recall?)

WHY STRATIFIED. Sampling only the annotated contracts gives all-positives, which
measures recall and nothing else. The interesting question is whether the fuzzer
can REJECT MANDO's false positives, so the sample deliberately over-weights the
cell where MANDO flags a contract that is actually clean.

LABEL DISCIPLINE. true_label is used for two things only: choosing the sample
(standard experimental design -- you cannot build a balanced test set blind) and
scoring afterwards. It never reaches the fuzzer. agent.strip_ground_truth()
independently removes the inline annotations from the source before any prompt,
so the system under test cannot see the answer by either route.

Usage:
  python twostage_eval.py --n 64 --seed 11 --model claude-sonnet-5 --out twostage
"""
import argparse
import collections
import json
import os
import random
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config  # noqa: E402

# MANDO has trained checkpoints for these two bug types only.
BUGS = ("reentrancy", "access_control")

# (mando_flags, truly_buggy) -> how many to sample. Over-weights the
# flag/clean cell because that is where the two-stage claim lives.
PLAN = {(1, 1): 20, (1, 0): 20, (0, 1): 8, (0, 0): 16}


def load_pool(repo_root=None):
    """Every in-corpus contract with a MANDO prediction and a ground-truth label."""
    import glob
    root = repo_root or config.REPO_ROOT
    pool = []
    for bug in BUGS:
        pf = os.path.join(root, f"{bug}_graph_labels_contract_predictions.json")
        if not os.path.exists(pf):
            continue
        preds = json.load(open(pf))
        corpus = {os.path.basename(f): f
                  for f in glob.glob(os.path.join(config.DATA_DIR, bug, "source_files", "*.sol"))}
        for name, v in preds.items():
            path = corpus.get(name)
            if not path:
                continue
            pool.append({"bug": bug, "file": name, "path": path,
                         "mando": v.get("predicted_label"),
                         "truth": v.get("true_label"),
                         "confidence": v.get("confidence_buggy")})
    return pool


def stratify(pool, plan, seed):
    cells = collections.defaultdict(list)
    for r in pool:
        cells[(r["mando"], r["truth"])].append(r)
    rng = random.Random(seed)
    picked, shortfall = [], {}
    for key, want in sorted(plan.items()):
        avail = sorted(cells.get(key, []), key=lambda r: r["file"])
        rng.shuffle(avail)
        take = avail[:want]
        picked += take
        if len(take) < want:
            shortfall[key] = (len(take), want)
    return picked, shortfall


def run_one(row, model, budget, timeout, scratch):
    rep = os.path.join(scratch, row["file"].replace("/", "_") + ".json")
    cmd = [sys.executable, os.path.join(HERE, "fuzz.py"), row["path"],
           "--budget", str(budget), "--report", rep,
           "--vuln-type", row["bug"], "--model", model]
    try:
        subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        r = json.load(open(rep))
    except Exception as e:
        return {"fuzzer": None, "error": str(e)[:60]}
    return {"fuzzer": bool(r.get("bug_found")),
            "echidna": r.get("echidna"), "ityfuzz": r.get("ityfuzz"),
            "confirmed_class": r.get("confirmed_class"),
            "class_matches_label": r.get("class_matches_label"),
            "stages_failed": r.get("stages_failed") or [],
            "complete": r.get("complete")}


def _prf(tp, fp, fn):
    p = tp / (tp + fp) if (tp + fp) else None
    r = tp / (tp + fn) if (tp + fn) else None
    f = (2 * p * r / (p + r)) if (p and r) else None
    return p, r, f


def score(rows):
    """MANDO alone, fuzzer alone, and the two in series."""
    out = {}
    # --- MANDO alone
    tp = sum(1 for r in rows if r["mando"] == 1 and r["truth"] == 1)
    fp = sum(1 for r in rows if r["mando"] == 1 and r["truth"] == 0)
    fn = sum(1 for r in rows if r["mando"] == 0 and r["truth"] == 1)
    tn = sum(1 for r in rows if r["mando"] == 0 and r["truth"] == 0)
    p, rc, f1 = _prf(tp, fp, fn)
    out["mando"] = {"tp": tp, "fp": fp, "fn": fn, "tn": tn,
                    "precision": p, "recall": rc, "f1": f1}
    # --- fuzzer alone (over rows where it actually completed)
    ok = [r for r in rows if r.get("fuzzer") is not None and not r.get("stages_failed")]
    tp2 = sum(1 for r in ok if r["fuzzer"] and r["truth"] == 1)
    fp2 = sum(1 for r in ok if r["fuzzer"] and r["truth"] == 0)
    fn2 = sum(1 for r in ok if not r["fuzzer"] and r["truth"] == 1)
    tn2 = sum(1 for r in ok if not r["fuzzer"] and r["truth"] == 0)
    p2, r2, f2 = _prf(tp2, fp2, fn2)
    out["fuzzer"] = {"n": len(ok), "tp": tp2, "fp": fp2, "fn": fn2, "tn": tn2,
                     "precision": p2, "recall": r2, "f1": f2}
    # --- two-stage: MANDO flags, fuzzer must confirm
    two = [r for r in ok if r["mando"] == 1]
    tp3 = sum(1 for r in two if r["fuzzer"] and r["truth"] == 1)
    fp3 = sum(1 for r in two if r["fuzzer"] and r["truth"] == 0)
    # a bug MANDO flagged but the fuzzer did not confirm is a two-stage miss,
    # as is anything MANDO never flagged
    fn3 = (sum(1 for r in two if not r["fuzzer"] and r["truth"] == 1)
           + sum(1 for r in ok if r["mando"] == 0 and r["truth"] == 1))
    p3, r3, f3 = _prf(tp3, fp3, fn3)
    out["two_stage"] = {"n_flagged": len(two), "tp": tp3, "fp": fp3, "fn": fn3,
                        "precision": p3, "recall": r3, "f1": f3}
    # what the fuzzer did to MANDO's false positives -- the core claim
    mando_fps = [r for r in ok if r["mando"] == 1 and r["truth"] == 0]
    out["fp_rejection"] = {
        "mando_false_positives": len(mando_fps),
        "rejected_by_fuzzer": sum(1 for r in mando_fps if not r["fuzzer"]),
    }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=64, help="informational; PLAN sets the cells")
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--model", default="gpt-4o")
    ap.add_argument("--budget", type=int, default=30)
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--out", default=os.path.join(HERE, "twostage"))
    ap.add_argument("--preds-root",
                    help="directory holding <bug>_graph_labels_contract_predictions.json. "
                         "MANDO's outputs live where MANDO was run, which is not "
                         "necessarily this checkout; default config.REPO_ROOT")
    ap.add_argument("--dry-run", action="store_true", help="show the sample, fuzz nothing")
    args = ap.parse_args()

    pool = load_pool(args.preds_root)
    rows, short = stratify(pool, PLAN, args.seed)
    print(f"pool: {len(pool)} contracts with a MANDO prediction and a label")
    print(f"sample: {len(rows)}")
    for k, v in sorted(collections.Counter((r["mando"], r["truth"]) for r in rows).items()):
        lbl = f"MANDO={'flag ' if k[0]==1 else 'clean'} truth={'buggy' if k[1]==1 else 'clean'}"
        print(f"   {lbl:34} {v}")
    for k, (got, want) in short.items():
        print(f"   ! shortfall in cell {k}: only {got} of {want} available")
    if args.dry_run:
        return

    scratch = tempfile.mkdtemp(prefix="twostage_")
    print(f"\nfuzzing {len(rows)} contracts (model={args.model})\n", flush=True)
    for i, r in enumerate(rows, 1):
        r.update(run_one(r, args.model, args.budget, args.timeout, scratch))
        mark = "BUG" if r.get("fuzzer") else ("!!" if r.get("stages_failed") else "  -")
        print(f"  [{i}/{len(rows)}] {r['file'][:34]:34} mando={r['mando']} truth={r['truth']} "
              f"{mark}  ech={r.get('echidna')}", flush=True)
        json.dump(rows, open(args.out + ".json", "w"), indent=2)

    s = score(rows)
    json.dump({"sample": rows, "score": s}, open(args.out + ".json", "w"), indent=2)
    pct = lambda x: "n/a" if x is None else f"{x:.0%}"
    print(f"\n{'='*64}\n  TWO-STAGE EVALUATION\n{'='*64}")
    for name in ("mando", "fuzzer", "two_stage"):
        d = s[name]
        print(f"  {name.upper():12} precision={pct(d['precision']):>5}  "
              f"recall={pct(d['recall']):>5}  "
              f"f1={'n/a' if d['f1'] is None else format(d['f1'],'.2f')}   "
              f"tp={d['tp']} fp={d['fp']} fn={d['fn']}")
    fr = s["fp_rejection"]
    print(f"\n  MANDO false positives in sample : {fr['mando_false_positives']}")
    print(f"  correctly REJECTED by the fuzzer: {fr['rejected_by_fuzzer']}")
    print("\n  NOTE: 'fuzzer' rows include ItyFuzz detector hits, which need no oracle.")
    print("        Run verify_confirms.py to force the negative control before")
    print("        treating any confirmation as sound.")
    print(f"\n-> {args.out}.json")


if __name__ == "__main__":
    main()
