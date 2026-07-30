#!/usr/bin/env python3
"""
scan_all.py  —  run MANDO over contracts for ALL 7 vulnerability types at once.

    contracts -> build_graph -> run the 7 node checkpoints -> report
                 (per contract: which bugs are flagged + the suspect lines)

Usage:
    python scan_all.py <file.sol | dir/>  [--out report]  [--device cpu]

Note: results are provisional until the call-graph edges are added to the graph
builder (see NOTE(cg) in build_graph.py) -- the checkpoints partial-load on the
current CFG-only graphs. The runner itself doesn't change when that lands.
"""
import argparse
import json
import os
import sys
from pathlib import Path

FORK = Path(__file__).resolve().parents[2]
ORIGIN = Path("/data/marcusliow/ge-sc-llm-origin")
BUGS = ["access_control", "arithmetic", "denial_of_service", "front_running",
        "reentrancy", "time_manipulation", "unchecked_low_level_calls"]

# Import inference (origin) FIRST so `sco_models` resolves to origin's copy;
# build_graph only touches `process_graphs` (fork), so the two don't collide.
sys.path.insert(0, str(ORIGIN))
sys.path.insert(0, str(ORIGIN / "test"))
import run_node_inference as rni                       # noqa: E402

sys.path.insert(0, str(FORK / "harness" / "graph_gen"))
from build_graph import build_graph                    # noqa: E402


def _ckpt(bug):
    return ORIGIN / "checkpoints/node_detection/nodetype" / f"{bug}_tree_sitter_cfg_cg_hgt.pth"


def scan_contract(sol_path, graph_dir, device):
    """Build the graph once, then run every bug's checkpoint over it."""
    gp = graph_dir / (Path(sol_path).stem + ".gpickle")
    build_graph(sol_path, gp)

    findings = {}
    for bug in BUGS:
        ck = _ckpt(bug)
        if not ck.exists():
            findings[bug] = {"status": "no_checkpoint"}
            continue
        try:
            res = rni.run_for_graph(gp, ck, "nodetype", device)
            vnodes = res.get("vulnerable_nodes", [])
            lines = sorted({ln for n in vnodes for ln in (n.get("lines") or [])})
            findings[bug] = {
                "vulnerable": bool(vnodes),
                "flagged_nodes": res.get("vulnerable_nodes_count", len(vnodes)),
                "lines": lines,
            }
        except Exception as exc:
            findings[bug] = {"status": f"error: {type(exc).__name__}: {exc}"}
    return findings


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="a .sol file or a directory of .sol files")
    ap.add_argument("--out", default=str(FORK / "harness/graph_gen/scan_report"))
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--graph-dir", default=str(FORK / "graphs/new_contracts"))
    args = ap.parse_args()

    src = Path(args.source)
    graph_dir = Path(args.graph_dir)
    graph_dir.mkdir(parents=True, exist_ok=True)
    sols = sorted(src.rglob("*.sol")) if src.is_dir() else [src]

    print(f"Scanning {len(sols)} contract(s) for {len(BUGS)} vulnerability types...\n")
    report = {}
    for sol in sols:
        name = sol.name
        try:
            findings = scan_contract(sol, graph_dir, args.device)
        except Exception as exc:
            print(f"  [BUILD-FAIL] {name}: {type(exc).__name__}: {exc}")
            report[name] = {"status": f"build_failed: {exc}"}
            continue
        report[name] = findings
        flagged = [b for b, f in findings.items() if f.get("vulnerable")]
        print(f"  {name}: flagged {len(flagged)}/{len(BUGS)} -> {flagged}")

    json.dump(report, open(args.out + ".json", "w"), indent=2)
    _write_md(report, args.out + ".md")
    print(f"\nReport: {args.out}.json / .md")


def _write_md(report, path):
    lines = ["# MANDO scan — all vulnerability types\n",
             "_Provisional (CFG-only graphs; call edges pending)._\n"]
    for contract, findings in report.items():
        lines.append(f"## `{contract}`")
        if "status" in findings:
            lines.append(f"- {findings['status']}\n")
            continue
        for bug in BUGS:
            f = findings.get(bug, {})
            if f.get("vulnerable"):
                ls = f.get("lines") or []
                shown = ", ".join(map(str, ls[:12])) + (" …" if len(ls) > 12 else "")
                lines.append(f"- ⚠️ **{bug}** — {f['flagged_nodes']} nodes; lines: {shown}")
            elif f.get("status"):
                lines.append(f"- ⏭️ {bug} — {f['status']}")
            else:
                lines.append(f"- ✅ {bug} — clear")
        lines.append("")
    open(path, "w").write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
