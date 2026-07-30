#!/usr/bin/env python3
"""
build_graph.py  —  turn a Solidity file into the graph MANDO reads.

    new .sol  ->  tree-sitter graph (networkx)  ->  .gpickle

This is the front-end of the new-contract pipeline. Everything downstream
(load checkpoint -> predict vulnerable nodes) just consumes the graph this
produces, so the rest of the pipeline doesn't change when the graph builder is
upgraded.

Usage:
    python build_graph.py <file.sol | dir/>  [--out-dir DIR]
"""
import argparse
import os
import sys
from pathlib import Path

_FORK = Path(__file__).resolve().parents[2]   # /data/marcusliow/ge-sc-llm
_SETUP_DONE = False


def _setup_parser():
    """Make the tree-sitter Solidity grammar importable and built (idempotent)."""
    global _SETUP_DONE
    if _SETUP_DONE:
        return
    if str(_FORK) not in sys.path:
        sys.path.insert(0, str(_FORK))

    # The parser resolves its grammars via app/sco/.../vendor. Point that at the
    # real in-repo grammars (the committed symlink targets another user's home,
    # which isn't readable here).
    real = _FORK / "process_graphs/tree_sitter_codeviews/vendor"
    expected = _FORK / "app/sco/process_graphs/tree_sitter_codeviews/vendor"
    expected.parent.mkdir(parents=True, exist_ok=True)
    if expected.is_symlink() and not os.path.exists(os.path.realpath(expected)):
        os.unlink(expected)                      # drop the dead cross-user symlink
    if not os.path.lexists(expected):
        expected.symlink_to(real)

    build_dir = _FORK / "graphs/testing/tree_sitter_build"
    build_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("TREE_SITTER_LIB_DIR", str(build_dir))

    from process_graphs.tree_sitter_codeviews.tree_parser.custom_parser import (
        _initialize_languages,
    )
    _initialize_languages()
    _SETUP_DONE = True


def build_graph(sol_path, out_path=None):
    """Solidity file -> MANDO-readable networkx graph (saved as .gpickle if out_path)."""
    _setup_parser()
    import networkx as nx
    from process_graphs.tree_sitter_codeviews.control_flow_graph_tree_sitter_generator import (
        tree_sitter_generate_cfg,
    )

    name = Path(sol_path).name
    src = Path(sol_path).read_text(encoding="utf-8", errors="ignore")
    graph = tree_sitter_generate_cfg(
        src, ori_name=name, src_language="solidity", CFG_output=None
    )

    # NOTE(cg): the call-graph edges (internal_call/external_call) get attached
    # here once the CG generator is available. CFG_solidity already computes the
    # calls (call_expressions / function_calls) but doesn't add them as edges yet,
    # so until then the checkpoint loads partially. Downstream is unaffected.

    if out_path:
        nx.write_gpickle(graph, str(out_path))
    return graph


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("source", help="a .sol file or a directory of .sol files")
    ap.add_argument("--out-dir", default=str(_FORK / "graphs/new_contracts"))
    args = ap.parse_args()

    src = Path(args.source)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sols = sorted(src.rglob("*.sol")) if src.is_dir() else [src]

    print(f"Building graphs for {len(sols)} contract(s) -> {out_dir}")
    ok = 0
    for sol in sols:
        out = out_dir / (sol.stem + ".gpickle")
        try:
            g = build_graph(sol, out)
            print(f"  [ok]  {sol.name}: {g.number_of_nodes()} nodes, "
                  f"{g.number_of_edges()} edges -> {out.name}")
            ok += 1
        except Exception as exc:                  # keep going across a batch
            print(f"  [err] {sol.name}: {type(exc).__name__}: {exc}")
    print(f"Done: {ok}/{len(sols)} graphs built in {out_dir}")


if __name__ == "__main__":
    main()
