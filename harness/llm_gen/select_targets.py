#!/usr/bin/env python3
"""
select_targets.py  —  Phase-3 (LLM harness gen), step 1: pick the targets.

Cross-references the two BENCHMARK reentrancy outputs and emits the set of
contracts that the LLM agent should write Echidna harnesses for:

  * graph_classifier  ->  reentrancy_graph_labels_contract_predictions.json
        (contract-level verdict: predicted_label / confidence_buggy)
  * run_node_inference -> reentrancy_node_lines.txt
        (node/line-level: which lines look vulnerable)

The "27" = contracts that BOTH tools flag as vulnerable, EXCLUDING the uniform
SolidiFI `buggy_N.sol` family (those are handled by a template, not the LLM).

This step makes NO API calls — it is fully deterministic and safe to re-run.
Output: targets_reentrancy.json  (a list of target dicts).
"""
import argparse
import json
import os
import re
from collections import defaultdict

# Defaults are derived from --bug; override any with explicit CLI flags.
_ORIGIN = "/data/marcusliow/ge-sc-llm-origin"
_SRC_ROOT = "/data/marcusliow/ge-sc-llm/experiments/ge-sc-data/source_code"


def default_predictions(bug):
    return os.path.join(_ORIGIN, f"{bug}_graph_labels_contract_predictions.json")


def default_node_lines(bug):
    return os.path.join(_ORIGIN, f"{bug}_node_lines.txt")


def default_src_dir(bug):
    return os.path.join(_SRC_ROOT, bug, "source_files")

_PRAGMA_RE = re.compile(r"pragma\s+solidity\s+([^;]+);")


def parse_node_lines(path):
    """The .txt is stdout from run_node_inference: a few header lines, then a
    JSON dict, then trailing warnings. Pull out the JSON and return
    {source_file: sorted([line, ...])}."""
    txt = open(path).read()
    start = txt.find("\n{", 0)
    if start < 0:
        raise ValueError(f"no JSON object found in {path}")
    data, _ = json.JSONDecoder().raw_decode(txt[start:].lstrip())
    lines = defaultdict(set)
    for node in data.get("vulnerable_nodes", []):
        for ln in node.get("lines", []):
            lines[node["source_file"]].add(ln)
    return {f: sorted(v) for f, v in lines.items()}


def detect_pragma(source_path):
    """Return the raw pragma expression (e.g. '^0.4.0'), or None."""
    try:
        src = open(source_path).read()
    except OSError:
        return None
    m = _PRAGMA_RE.search(src)
    return m.group(1).strip() if m else None


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bug", default="reentrancy",
                    help="bug type; derives the default input/output paths")
    ap.add_argument("--predictions", default=None,
                    help="graph_classifier contract_predictions.json")
    ap.add_argument("--node-lines", default=None,
                    help="run_node_inference stdout dump (.txt)")
    ap.add_argument("--src-dir", default=None,
                    help="dir holding the benchmark .sol source files")
    ap.add_argument("--include-solidifi", action="store_true",
                    help="also include the uniform buggy_N SolidiFI family")
    ap.add_argument("--from-predictions", action="store_true",
                    help="select ALL graph_classifier predicted-buggy contracts "
                         "(node_inference lines attached when available) instead "
                         "of requiring node_inference coverage. Use when the node "
                         "model fires on too few contracts (e.g. access_control).")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    bug = args.bug
    preds_path = args.predictions or default_predictions(bug)
    node_lines_path = args.node_lines or default_node_lines(bug)
    src_dir = args.src_dir or default_src_dir(bug)
    out_path = args.out or os.path.join(os.path.dirname(__file__),
                                        f"targets_{bug}.json")

    preds = json.load(open(preds_path))
    try:
        node_lines = parse_node_lines(node_lines_path)
    except (FileNotFoundError, ValueError):
        if not args.from_predictions:
            raise
        node_lines = {}      # node hints optional in --from-predictions mode

    # Candidate set: in --from-predictions mode use every flagged-buggy contract;
    # otherwise require node_inference coverage (both tools must agree).
    if args.from_predictions:
        candidates = sorted(n for n, p in preds.items()
                            if p.get("predicted_label") == 1)
    else:
        candidates = sorted(node_lines)

    targets = []
    skipped_missing = []
    for name in candidates:
        p = preds.get(name)
        if not p or p.get("predicted_label") != 1:
            continue  # node_inference covers it but graph_classifier didn't flag it
        if name.startswith("buggy_") and not args.include_solidifi:
            continue  # SolidiFI uniform family -> template route, not LLM
        src_path = os.path.join(src_dir, name)
        if not os.path.exists(src_path):
            skipped_missing.append(name)
            continue
        targets.append({
            "contract": name,
            "source_path": src_path,
            "pragma": detect_pragma(src_path),
            "confidence_buggy": p.get("confidence_buggy"),
            "candidate_lines": node_lines.get(name, []),
            "vuln_type": bug,
        })

    json.dump(targets, open(out_path, "w"), indent=2)
    print(f"Wrote {len(targets)} targets to {out_path}")
    if skipped_missing:
        print(f"  (skipped {len(skipped_missing)} with missing source: "
              f"{skipped_missing})")
    # quick breakdown
    fams = defaultdict(int)
    for t in targets:
        c = t["contract"]
        fams["solidifi" if c.startswith("buggy_")
             else "address" if c.startswith("0x") else "curated"] += 1
    print("  breakdown:", dict(fams))
    print("  pragmas:", sorted({t["pragma"] for t in targets}))


if __name__ == "__main__":
    main()
