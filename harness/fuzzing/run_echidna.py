#!/usr/bin/env python3
"""
run_echidna.py  —  Phase-3 (LLM harness gen), step 3: fuzz + report.

Runs Echidna (assertion mode) on each harness the agent compiled, parses the
result into one of:

  CONFIRMED   - Echidna broke an assertion => the reentrancy is exploitable
  STATIC_ONLY - Echidna hit the test limit without breaking it => MANDO's flag
                is unconfirmed (likely a false positive / not dynamically
                reachable in this harness)
  ERROR       - Echidna/crytic failed to run the harness

Then writes a combined report (MANDO confidence vs Echidna verdict) so you can
see, per contract, whether the fuzzer backed up the static prediction.

No API calls here.
"""
import argparse
import json
import os
import re
import subprocess
import sys

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import config  # noqa: E402  (external paths: repo root, corpus, clones, echidna)

BIN = os.path.dirname(sys.executable)
# Ensure solc / solc-select / crytic-compile are on PATH for echidna's children,
# even if the conda env isn't "activated" in the calling shell.
os.environ["PATH"] = BIN + os.pathsep + os.environ.get("PATH", "")
_FOUNDRY_BIN = os.path.expanduser("~/.foundry/bin")   # forge, for project (multi-file) mode
if os.path.isdir(_FOUNDRY_BIN):
    os.environ["PATH"] = _FOUNDRY_BIN + os.pathsep + os.environ["PATH"]
SOLC_SELECT = os.path.join(BIN, "solc-select")
HERE = os.path.dirname(os.path.abspath(__file__))
GEN_DIR = os.path.join(HERE, "generated")
ECHIDNA = config.ECHIDNA
DEFAULT_CONFIG = os.path.join(HERE, "echidna_config.yaml")   # self-contained in the component
COVERAGE_CONFIG = os.path.join(HERE, "echidna_config_coverage.yaml")  # same but coverage: true


_FALSIFIED_RE = re.compile(r"Test\s+(\S+?)\s+falsified!")
_CALLSEQ_RE = re.compile(r"Call sequence:\s*\n(.+?)(?:\n\s*\n|\n\[|\Z)", re.DOTALL)


def classify(out, err):
    """Classify echidna `--format text` output into (verdict, detail).

    Echidna's text output is reliable and names each test, unlike --format json
    (which emits blank-named, padded placeholder entries). We key off:
      * 'Test <fn>() falsified!'  -> an assertion broke           -> CONFIRMED
      * 'Test limit reached' / ': passing' / 'passed!'            -> STATIC_ONLY
      * neither (deploy revert, crytic error, etc.)               -> ERROR
    """
    combined = out + "\n" + err
    low = combined.lower()

    falsified = _FALSIFIED_RE.findall(combined)
    if falsified:
        # Prefer the named function(s) over echidna's generic built-in catch-all.
        named = [f for f in dict.fromkeys(falsified)
                 if not f.startswith("AssertionFailed")]
        picks = named or list(dict.fromkeys(falsified))
        detail = "falsified " + ", ".join(picks)
        m = _CALLSEQ_RE.search(combined)
        if m:
            seq = " ; ".join(l.strip() for l in m.group(1).splitlines() if l.strip())
            detail += f"  [{seq[:160]}]"
        return "CONFIRMED", detail

    if "test limit reached" in low or ": passing" in low or "passed!" in low:
        return "STATIC_ONLY", "no assertion broken (survived test limit)"

    tail = (err.strip() or out.strip()).replace("\n", " ")
    return "ERROR", tail[-220:] or "echidna produced no result"


def run_one(meta, config, test_limit, timeout, corpus_dir=None):
    contract = meta.get("harness_contract", "EchidnaHarness")
    if meta.get("mode") == "project":
        target = meta["project_dir"]   # echidna fuzzes the whole Foundry project (forge builds it)
    else:
        target = meta["harness_file"]
        solc_v = meta.get("solc", "0.4.25")
        subprocess.run([SOLC_SELECT, "use", solc_v], capture_output=True, text=True)

    cmd = [ECHIDNA, target, "--contract", contract,
           "--config", config, "--format", "text"]
    if test_limit:
        cmd += ["--test-limit", str(test_limit)]
    if corpus_dir:   # coverage: pass a coverage config (coverage: true) alongside this
        cmd += ["--corpus-dir", corpus_dir]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout)
    except subprocess.TimeoutExpired:
        return "ERROR", f"timeout after {timeout}s", ""

    verdict, detail = classify(proc.stdout, proc.stderr)
    return verdict, detail, proc.stdout[-2000:]


def coverage_pct(corpus_dir, only_file=None):
    """Parse the newest covered.*.lcov in corpus_dir -> (hit, total, pct%).
    only_file: if given, count only source files whose path contains this string
    (use the target contract filename to get ITS coverage in a multi-file project)."""
    import glob
    lcovs = glob.glob(os.path.join(corpus_dir, "covered.*.lcov")) if corpus_dir else []
    if not lcovs:
        return (0, 0, 0.0)
    lcov = max(lcovs, key=os.path.getmtime)
    total = hit = 0
    keep = True
    for ln in open(lcov):
        if ln.startswith("SF:"):
            keep = (only_file is None) or (only_file in ln)
        elif ln.startswith("DA:") and keep:
            total += 1
            if not ln.rstrip().endswith(",0"):
                hit += 1
    return (hit, total, 100.0 * hit / total if total else 0.0)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gen-dir", default=GEN_DIR)
    ap.add_argument("--config", default=DEFAULT_CONFIG)
    ap.add_argument("--targets", default=os.path.join(HERE, "targets_reentrancy.json"))
    ap.add_argument("--test-limit", type=int, default=50000)
    ap.add_argument("--timeout", type=int, default=600, help="per-contract seconds")
    ap.add_argument("--only", help="only this contract filename")
    ap.add_argument("--out", default=os.path.join(HERE, "combined_report"))
    args = ap.parse_args()

    conf = {t["contract"]: t.get("confidence_buggy")
            for t in json.load(open(args.targets))}

    metas = []
    for fn in sorted(os.listdir(args.gen_dir)):
        if not fn.endswith(".meta.json"):
            continue
        m = json.load(open(os.path.join(args.gen_dir, fn)))
        if not m.get("compiled"):
            continue
        if args.only and m["contract"] != args.only:
            continue
        metas.append(m)

    print(f"Fuzzing {len(metas)} compiled harness(es) "
          f"(test-limit {args.test_limit}, timeout {args.timeout}s each)")
    rows = []
    for m in metas:
        name = m["contract"]
        verdict, detail, tail = run_one(m, args.config, args.test_limit, args.timeout)
        rows.append({"contract": name,
                     "mando_confidence": conf.get(name),
                     "echidna_verdict": verdict, "detail": detail})
        print(f"  {verdict:12s} {name}  ({detail})")

    json.dump(rows, open(args.out + ".json", "w"), indent=2)
    _write_md(rows, args.out + ".md")
    n_conf = sum(1 for r in rows if r["echidna_verdict"] == "CONFIRMED")
    n_static = sum(1 for r in rows if r["echidna_verdict"] == "STATIC_ONLY")
    n_err = sum(1 for r in rows if r["echidna_verdict"] == "ERROR")
    print(f"\nCONFIRMED {n_conf} | STATIC_ONLY {n_static} | ERROR {n_err}")
    print(f"Report: {args.out}.json / .md")


def _write_md(rows, path):
    icon = {"CONFIRMED": "✅ CONFIRMED  ",
            "STATIC_ONLY": "⚠️  STATIC_ONLY",
            "ERROR": "⏭️  ERROR      "}
    lines = ["# MANDO -> Echidna combined report (reentrancy, LLM harnesses)\n"]
    for r in sorted(rows, key=lambda x: (x["echidna_verdict"], x["contract"])):
        c = r["mando_confidence"]
        cstr = f"MANDO {c:.0%}" if isinstance(c, (int, float)) else "MANDO ?"
        lines.append(f"- {icon.get(r['echidna_verdict'], r['echidna_verdict'])} "
                     f"`{r['contract']}` ({cstr}) — {r['detail']}")
    open(path, "w").write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
