#!/usr/bin/env python3
"""
scan_and_confirm.py  —  MANDO scan -> Echidna confirmation, end to end.

    .sol -> scan_all (MANDO flags all 7 bugs)
         -> for each flagged bug we have a harness strategy for:
              agent.py writes a harness -> Echidna runs it
         -> combined report: per bug, MANDO flag + Echidna verdict.

This is the "detect -> confirm" bridge. It reuses the pieces that already exist
(scan_all, agent, run_echidna) -- the only new code is the glue + report.

Caveats (reported, not hidden):
- MANDO flags are provisional until the graph builder gets call edges (build_graph
  NOTE(cg)).
- Harness strategies exist for reentrancy + access_control only; other flagged
  bugs show as `no_harness_strategy`.
- Echidna needs the contract to COMPILE and OPENAI_API_KEY must be set for the
  harness agent.

Usage:
    export OPENAI_API_KEY=...
    python scan_and_confirm.py <file.sol | dir/>  [--out report]  [--model gpt-4o]
"""
import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FORK = HERE.parents[1]
sys.path.insert(0, str(HERE))                         # scan_all, build_graph
sys.path.insert(0, str(FORK / "harness" / "llm_gen"))  # select_targets (MANDO-side helper)
sys.path.insert(0, str(FORK / "harness" / "fuzzing"))  # agent, run_echidna (the fuzzer)

import scan_all                                        # noqa: E402
import agent                                           # noqa: E402
import run_echidna                                     # noqa: E402
from select_targets import detect_pragma               # noqa: E402

CONFIRMABLE = set(agent.STRATEGIES)                    # reentrancy, access_control


def confirm_contract(sol_path, graph_dir, model, device, test_limit):
    # 1) MANDO: which bugs does it flag? (provisional -- graph-limited)
    findings = scan_all.scan_contract(sol_path, graph_dir, device)

    out = {}
    for bug, f in findings.items():
        flagged = bool(f.get("vulnerable"))
        row = {"mando_flagged": flagged}
        if not flagged:
            row["echidna"] = "—"                       # MANDO didn't flag -> nothing to confirm
        elif bug not in CONFIRMABLE:
            row["echidna"] = "no_harness_strategy"     # flagged but we can't harness it (yet)
        else:
            # 2) agent writes a harness for this contract+bug
            target = {
                "contract": Path(sol_path).name,
                "source_path": str(sol_path),
                "pragma": detect_pragma(str(sol_path)),
                "vuln_type": bug,
                "candidate_lines": f.get("lines", []),
            }
            meta = agent.generate_one(target, model, max_repairs=3, force=False,
                                      rt_check=True, rt_limit=5000, rt_timeout=180)
            if not meta.get("compiled"):
                row["echidna"] = "HARNESS_FAILED"
                row["detail"] = (meta.get("last_error") or "").strip()[:300]
            else:
                # 3) Echidna confirms (or not)
                verdict, detail, _ = run_echidna.run_one(
                    meta, run_echidna.DEFAULT_CONFIG, test_limit, 600)
                row["echidna"] = verdict
                row["detail"] = detail
        out[bug] = row
    return out


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="a .sol file or a directory of .sol files")
    ap.add_argument("--out", default=str(HERE / "scan_and_confirm_report"))
    ap.add_argument("--model", default="gpt-4o")
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--test-limit", type=int, default=50000)
    ap.add_argument("--graph-dir", default=str(FORK / "graphs/new_contracts"))
    args = ap.parse_args()

    if not os.environ.get("OPENAI_API_KEY"):
        sys.exit("OPENAI_API_KEY is not set (the harness agent needs it). "
                 "`export OPENAI_API_KEY=...` first.")

    src = Path(args.source)
    graph_dir = Path(args.graph_dir)
    graph_dir.mkdir(parents=True, exist_ok=True)
    sols = sorted(src.rglob("*.sol")) if src.is_dir() else [src]

    print(f"Scan + confirm on {len(sols)} contract(s) "
          f"(harnessable bugs: {sorted(CONFIRMABLE)})\n")
    report = {}
    for sol in sols:
        try:
            report[sol.name] = confirm_contract(sol, graph_dir, args.model,
                                                 args.device, args.test_limit)
        except Exception as exc:
            print(f"  [FAIL] {sol.name}: {type(exc).__name__}: {exc}")
            report[sol.name] = {"status": f"failed: {exc}"}
            continue
        confirmed = [b for b, r in report[sol.name].items()
                     if r.get("echidna") == "CONFIRMED"]
        print(f"  {sol.name}: CONFIRMED {confirmed or 'none'}")

    json.dump(report, open(args.out + ".json", "w"), indent=2)
    _write_md(report, args.out + ".md")
    print(f"\nReport: {args.out}.json / .md")


def _write_md(report, path):
    lines = ["# MANDO scan -> Echidna confirmation\n",
             "_Provisional: MANDO flags depend on the (current, CFG-only) graph._\n",
             f"_Harness strategies available for: {sorted(CONFIRMABLE)}._\n",
             "Legend: ✅ CONFIRMED (real exploit) · ⚠️ STATIC_ONLY (couldn't trigger) "
             "· ⏭️ no_harness_strategy · ❌ HARNESS_FAILED/ERROR\n"]
    icon = {"CONFIRMED": "✅", "STATIC_ONLY": "⚠️", "ERROR": "❌",
            "HARNESS_FAILED": "❌", "no_harness_strategy": "⏭️", "—": "·"}
    for contract, bugs in report.items():
        lines.append(f"## `{contract}`")
        if "status" in bugs:
            lines.append(f"- {bugs['status']}\n")
            continue
        for bug, r in bugs.items():
            if not r.get("mando_flagged"):
                continue                                # only show what MANDO flagged
            e = r.get("echidna", "—")
            tail = f" — {r['detail']}" if r.get("detail") else ""
            lines.append(f"- MANDO ⚠️ **{bug}** → Echidna {icon.get(e, '')} {e}{tail}")
        lines.append("")
    open(path, "w").write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
