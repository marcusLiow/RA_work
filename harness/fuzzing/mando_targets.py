#!/usr/bin/env python3
"""mando_targets.py -- turn MANDO's static predictions into a fuzzing work list.

This is the bridge that makes the two-stage pipeline real: MANDO (a static GNN)
flags a contract and the lines/method inside it; the fuzzer then tries to confirm
that flag DYNAMICALLY, with the negative control deciding whether a confirmation
is sound.

Inputs (produced by graph_classifier.py / run_node_inference.py, at the repo root):

  <bug>_graph_labels_contract_predictions.json
      {"0x...sol": {"fold", "true_label", "predicted_label", "confidence_buggy"}}

  <bug>_node_lines.txt
      NOT pure JSON -- human log lines precede the object, so it is parsed with
      JSONDecoder().raw_decode from the first '{'. Entries look like:
      {"source_file", "method", "node_count", "line_count", "lines", "line_spans"}

=============================================================================
LABEL DISCIPLINE -- the reason this module exists as a separate file
=============================================================================
The prediction file carries BOTH `predicted_label` (what MANDO thinks) and
`true_label` (ground truth). Selecting targets with `true_label` would mean using
the answer to ask the question, and every downstream number would be worthless.

So the two are physically separated here:
  * select_targets()  reads ONLY predicted_label. It is handed a dict whose
    true_label keys have been stripped, so it CANNOT read them even by mistake.
  * score()           is the only function that may look at true_label, and it
    runs after fuzzing, never before.
Keep that split if you extend this file.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config  # noqa: E402


def _repo_file(bug, suffix, root=None):
    return os.path.join(root or config.REPO_ROOT, f"{bug}{suffix}")


def load_predictions(bug, root=None):
    """Contract-level MANDO output. Returns the raw dict (both labels present)."""
    p = _repo_file(bug, "_graph_labels_contract_predictions.json", root)
    if not os.path.exists(p):
        raise SystemExit(f"missing prediction file: {p}\n"
                         f"produce it with graph_classifier.py --bug {bug}")
    with open(p) as fh:
        return json.load(fh)


def load_node_lines(bug, root=None):
    """Node-level MANDO output -> {source_file: [{method, lines, line_spans}, ...]}.

    The file is a log with a JSON object embedded in it, so a plain json.load
    raises "Extra data". raw_decode stops cleanly at the end of the first object.
    Missing/unparsable is not fatal: line detail is an enrichment, and the
    contract-level prediction alone is enough to fuzz.
    """
    p = _repo_file(bug, "_node_lines.txt", root)
    out = {}
    if not os.path.exists(p):
        return out
    try:
        raw = open(p, errors="ignore").read()
        i = raw.find("{")
        if i < 0:
            return out
        obj, _ = json.JSONDecoder().raw_decode(raw[i:])
    except Exception:
        return out
    for e in obj.get("vulnerability_summary", []):
        src = e.get("source_file")
        if not src:
            continue
        out.setdefault(src, []).append({
            # method arrives double-quoted from the graph, e.g. '"CashOut(uint _am)"'
            "method": (e.get("method") or "").strip('"') or None,
            "lines": e.get("lines") or [],
            "line_spans": e.get("line_spans") or [],
        })
    return out


def _corpus_index(bug, data_dir=None):
    """filename -> absolute path, for the self-contained contracts the fuzzer runs."""
    import glob
    d = os.path.join(data_dir or config.DATA_DIR, bug, "source_files")
    return {os.path.basename(f): f for f in glob.glob(os.path.join(d, "*.sol"))}


def select_targets(flagged_only, node_lines, corpus):
    """Build the work list.

    `flagged_only` MUST already be stripped of true_label (see build_worklist);
    this function is the selection step and must never see ground truth.
    """
    targets = []
    for fname, pred in sorted(flagged_only.items()):
        path = corpus.get(fname)
        detail = node_lines.get(fname, [])
        lines = sorted({ln for d in detail for ln in d["lines"]})
        methods = [d["method"] for d in detail if d["method"]]
        targets.append({
            "file": fname,
            "path": path,                       # None => flagged but not in corpus
            "confidence": pred.get("confidence_buggy"),
            "lines": lines,
            "methods": methods,
            "fuzzable": bool(path),
        })
    # highest-confidence first: if the run is cut short, the strongest claims are tested
    targets.sort(key=lambda t: (not t["fuzzable"], -(t["confidence"] or 0)))
    return targets


def build_worklist(bug, root=None, data_dir=None):
    preds = load_predictions(bug, root)
    # ---- the firewall: strip ground truth BEFORE selection can see it ----
    flagged_only = {
        k: {kk: vv for kk, vv in v.items() if kk != "true_label"}
        for k, v in preds.items()
        if v.get("predicted_label") == 1
    }
    targets = select_targets(flagged_only, load_node_lines(bug, root),
                             _corpus_index(bug, data_dir))
    return preds, targets


def score(preds, results):
    """Compare fuzzer verdicts against ground truth. ONLY place true_label is read.

    `results` maps filename -> bool (did the fuzzer confirm a bug?).
    Reports MANDO alone vs MANDO+fuzzer, which is the point of the two-stage design.
    """
    rows = [(f, preds[f].get("true_label"), conf)
            for f, conf in results.items() if f in preds]
    mando_flagged = len(rows)
    mando_right = sum(1 for _, t, _ in rows if t == 1)
    confirmed = [(f, t) for f, t, c in rows if c]
    conf_right = sum(1 for _, t in confirmed if t == 1)
    return {
        "mando_flagged": mando_flagged,
        "mando_precision": (mando_right / mando_flagged) if mando_flagged else None,
        "fuzzer_confirmed": len(confirmed),
        "fuzzer_precision": (conf_right / len(confirmed)) if confirmed else None,
        "confirmed_and_truly_buggy": conf_right,
        "confirmed_but_not_buggy": len(confirmed) - conf_right,
    }


def run_fuzzer(targets, bug, budget=45, timeout=900, model="gpt-4o", limit=None):
    """Fuzz each target with fuzz.py.

    Returns ({filename: confirmed_bool}, {filename: {class/stage metadata}}).

    Deliberately does NOT stop early on failure -- a contract the fuzzer cannot
    build is a datum about coverage, not a reason to abandon the run.
    """
    import subprocess
    import tempfile
    todo = [t for t in targets if t["fuzzable"]][:limit] if limit else \
           [t for t in targets if t["fuzzable"]]
    results, details, py = {}, {}, sys.executable
    scratch = tempfile.mkdtemp(prefix="mando_fuzz_")
    for i, t in enumerate(todo, 1):
        rep = os.path.join(scratch, t["file"].replace("/", "_") + ".json")
        cmd = [py, os.path.join(HERE, "fuzz.py"), t["path"], "--budget", str(budget),
               "--report", rep, "--vuln-type", bug, "--model", model]
        try:
            subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            r = json.load(open(rep))
            confirmed = bool(r.get("bug_found"))
            detail = f"ity={r.get('ityfuzz')} ech={r.get('echidna')}"
            # Carry the bug class through. Without it a two-stage result cannot
            # distinguish "confirmed the flagged bug" from "confirmed some other
            # defect in the same contract" -- the wrong-bug-class defect. A
            # crashed stage is likewise not a clean negative.
            extra = {k: r.get(k) for k in
                     ("confirmed_class", "confirmed_by", "class_matches_label",
                      "stages_failed", "complete")}
            if r.get("stages_failed"):
                detail += f"  STAGE_FAILED={','.join(r['stages_failed'])}"
            if r.get("class_matches_label") is False:
                detail += f"  CLASS_MISMATCH(->{r.get('confirmed_class')})"
        except Exception as e:
            confirmed, detail, extra = False, f"ERROR {str(e)[:40]}", {}
        results[t["file"]] = confirmed
        details[t["file"]] = extra
        print(f"  [{i}/{len(todo)}] {t['file'][:38]:38} "
              f"{'BUG' if confirmed else '  -'}  {detail}", flush=True)
    return results, details


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--bug", default="reentrancy",
                    help="bug type; needs <bug>_graph_labels_contract_predictions.json")
    ap.add_argument("--out", help="write the work list here as JSON")
    ap.add_argument("--limit", type=int, help="keep only the top-N by confidence")
    ap.add_argument("--fuzzable-only", action="store_true",
                    help="drop contracts MANDO flagged that are not in the corpus")
    ap.add_argument("--repo-root", help="override config.REPO_ROOT")
    ap.add_argument("--data-dir", help="override config.DATA_DIR")
    ap.add_argument("--run", action="store_true",
                    help="actually fuzz the work list and score it against ground truth")
    ap.add_argument("--budget", type=int, default=45, help="ItyFuzz seconds per contract")
    ap.add_argument("--timeout", type=int, default=900, help="hard cap per contract")
    ap.add_argument("--model", default="gpt-4o", help="oracle-generation model")
    args = ap.parse_args()

    preds, targets = build_worklist(args.bug, args.repo_root, args.data_dir)
    if args.fuzzable_only:
        targets = [t for t in targets if t["fuzzable"]]
    if args.limit:
        targets = targets[:args.limit]

    fuzzable = sum(1 for t in targets if t["fuzzable"])
    withlines = sum(1 for t in targets if t["lines"])
    print(f"bug type            : {args.bug}")
    print(f"contracts scored    : {len(preds)}")
    print(f"MANDO flags buggy   : {sum(1 for v in preds.values() if v.get('predicted_label') == 1)}")
    print(f"in work list        : {len(targets)}")
    print(f"  fuzzable (in corpus): {fuzzable}")
    print(f"  with line detail    : {withlines}")
    print()
    for t in targets[:10]:
        c = f"{t['confidence']:.2f}" if t["confidence"] is not None else " n/a"
        m = (t["methods"][0][:28] if t["methods"] else "-")
        print(f"  {t['file'][:44]:44} conf={c}  lines={len(t['lines']):3}  {m}")
    if len(targets) > 10:
        print(f"  ... and {len(targets) - 10} more")

    if args.run:
        print(f"\n=== fuzzing {sum(1 for t in targets if t['fuzzable'])} target(s) ===",
              flush=True)
        results, details = run_fuzzer(targets, args.bug, args.budget,
                                      args.timeout, args.model)
        # ---- ground truth enters HERE and nowhere earlier ----
        s = score(preds, results)
        print(f"\n{'='*58}\n  TWO-STAGE RESULT ({args.bug})\n{'='*58}")
        print(f"  MANDO flagged            : {s['mando_flagged']}")
        if s["mando_precision"] is not None:
            print(f"  MANDO precision          : {s['mando_precision']:.0%}")
        print(f"  fuzzer confirmed         : {s['fuzzer_confirmed']}")
        if s["fuzzer_precision"] is not None:
            print(f"  fuzzer precision         : {s['fuzzer_precision']:.0%}"
                  f"   ({s['confirmed_and_truly_buggy']} real,"
                  f" {s['confirmed_but_not_buggy']} false)")
        print("\n  NOTE: 'confirmed' here is the raw verdict. Run verify_confirms.py")
        print("        to force the negative control before trusting any of it.")
        for t in targets:
            t["confirmed"] = results.get(t["file"])
            t.update(details.get(t["file"]) or {})
        mism = [t["file"] for t in targets if t.get("class_matches_label") is False]
        if mism:
            print(f"\n  WARNING: {len(mism)} confirmation(s) matched a DIFFERENT bug")
            print(f"  class than the label -- these do not confirm the flagged bug:")
            for f in mism:
                print(f"    {f}")
        if args.out:
            with open(args.out, "w") as fh:
                json.dump({"bug": args.bug, "targets": targets, "score": s}, fh, indent=2)
            print(f"\n-> {args.out}")
        return

    if args.out:
        with open(args.out, "w") as fh:
            json.dump({"bug": args.bug, "targets": targets}, fh, indent=2)
        print(f"\n-> {args.out}")


if __name__ == "__main__":
    main()
