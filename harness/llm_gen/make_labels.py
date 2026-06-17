#!/usr/bin/env python3
"""
make_labels.py  —  generate the contract-level label file graph_classifier needs.

graph_classifier.py (Stage 1) wants a JSON list of {contract_name, targets:0|1}.
We derive it straight from the benchmark graph: each node carries a
`node_info_vulnerabilities` attribute (non-None => that node is a known
vulnerable node). A contract is labelled buggy (targets=1) if ANY of its nodes
has a non-None value, else clean (0).

No API. Writes to the origin repo root (where --label expects it).

Examples:
  python make_labels.py --bug reentrancy        # writes reentrancy_graph_labels.json
  python make_labels.py --bug access_control
"""
import argparse
import json
import os
import pickle
from collections import defaultdict

_ORIGIN = "/data/marcusliow/ge-sc-llm-origin"


def default_graph(bug):
    return os.path.join(
        _ORIGIN, "graphs/graph_detection",
        f"{bug}_tree_sitter_cfg_cg_compressed_graphs.gpickle")


def _is_vuln(val):
    """node_info_vulnerabilities is None on clean nodes; on vulnerable ones it's
    a (string-encoded) list of findings."""
    if val is None:
        return False
    s = str(val).strip()
    return s not in ("", "None", "[]", "null")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bug", default="reentrancy")
    ap.add_argument("--graph", default=None, help="graph_detection .gpickle")
    ap.add_argument("--out", default=None, help="label json (default: origin root)")
    args = ap.parse_args()

    graph_path = args.graph or default_graph(args.bug)
    out_path = args.out or os.path.join(_ORIGIN, f"{args.bug}_graph_labels.json")

    g = pickle.load(open(graph_path, "rb"))
    buggy = defaultdict(bool)        # source_file -> any vuln node?
    seen = set()
    for _, d in g.nodes(data=True):
        fn = d.get("source_file")
        if not fn:
            continue
        seen.add(fn)
        if _is_vuln(d.get("node_info_vulnerabilities")):
            buggy[fn] = True

    labels = [{"contract_name": fn, "targets": 1 if buggy[fn] else 0}
              for fn in sorted(seen)]
    json.dump(labels, open(out_path, "w"), indent=2)

    n1 = sum(1 for x in labels if x["targets"] == 1)
    print(f"Wrote {len(labels)} labels ({n1} buggy / {len(labels)-n1} clean) "
          f"to {out_path}")


if __name__ == "__main__":
    main()
