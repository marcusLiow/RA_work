#!/usr/bin/env python3
"""
run_echidna_foundry.py  --  fuzz a real-world finding with ECHIDNA in `--test-mode foundry`,
REUSING the repo's own Foundry setUp() (located by fuzz_foundry.find_test_base).

Why this exists
---------------
Foundry and ItyFuzz both DEPLOY a real-world finding by re-running the repo's own test
`setUp()` in their revm-based EVM. Echidna instead runs on **hevm**, which implements only
a SUBSET of forge-std's cheatcodes. So the empirical question this tool answers is:

    of the setUp()s that forge/ItyFuzz CAN deploy, how many can Echidna's hevm ALSO run?

That matters because Echidna has one capability ItyFuzz lacks -- **custom Solidity
properties** (a real oracle). ItyFuzz only ships generic detectors (0 hits on our custom
protocol bugs). So where Echidna's hevm can stand the setUp() up, Echidna becomes the
natural *oracle engine*: it can run a bug-specific `invariant_`/assert property against the
same deployment.

How
---
Same discovery machinery as fuzz_foundry / run_ityfuzz: locate the repo test whose setUp()
reaches the target, install deps, then write a tiny `MandoEchidna` contract that inherits
that base (so setUp() runs) and carries a property. Run:

    echidna <base>/MandoEchidna.t.sol --contract MandoEchidna --test-mode foundry ...

Verdicts:
  SETUP_FAIL_CHEATCODE  setUp reverted on a cheatcode hevm doesn't implement (the wall)
  SETUP_FAIL            setUp reverted for another reason
  COMPILE_FAIL          crytic-compile/echidna couldn't build the harness
  NO_TEST_BASE / NO_SOLIDITY_TESTS / CLONE_FAIL   (upstream, same as the other tools)
  FUZZED                setUp ran, echidna fuzzed, property held  (== Echidna CAN run it)
  BUG_FOUND             a property was falsified (oracle fired)

Usage:
  python run_echidna_foundry.py --finding-file <finding.json>
  python run_echidna_foundry.py --findings-dir <dir> --sample 8 --seed 1
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config  # noqa: E402  (external paths)
import fuzz_finding       # noqa: E402
import fuzz_foundry as ff  # noqa: E402

ECHIDNA = config.ECHIDNA
# echidna shells out to `forge` (build), `crytic-compile` and `slither` -- make sure the
# foundry bin AND this interpreter's bin dir (the conda env that has crytic-compile/slither)
# are on PATH, so the tool works no matter how it's launched (e.g. by a workflow agent).
for p in (os.path.expanduser("~/.foundry/bin"), os.path.dirname(sys.executable)):
    if os.path.isdir(p) and p not in os.environ.get("PATH", "").split(os.pathsep):
        os.environ["PATH"] = p + os.pathsep + os.environ["PATH"]

# echidna text-report markers  (echidna emits ANSI colour even when piped -- strip first)
_ANSI = re.compile(r'\x1b\[[0-9;]*m')
_SETUP_FAIL = "Calling the setUp() function failed"
_HEVM_CALL = re.compile(r'HEVM::(\w+)\(')
_NOT_FOUND = "not found in given file"
# per-test result lines end with a status word, e.g.
#   "baseTokenAmount(uint256,uint256): passing"   "invariant_x: failing"   "f(): error"
# (name may be a full function signature with parens/commas -> match up to the final ': <status>')
_TEST_LINE = re.compile(r"^(.+?):\s*(passing|failing|falsified|error)\s*$", re.M)
# echidna emitted these only if it actually stood the setUp up and ran a campaign
_RAN_MARKERS = ("Test limit reached", "Unique instructions:", "Total calls:")


def _harness_src(base, import_line):
    """A minimal contract that inherits the located base (so setUp() runs) and holds a
    trivial always-true property -- for the milestone measurement of 'can hevm run this
    setUp?'.  A real oracle would replace echidna_deployed with the bug-specific property."""
    return (f"// SPDX-License-Identifier: MIT\npragma solidity {base.get('pragma', '^0.8.0')};\n"
            f"{import_line}\n"
            f"contract MandoEchidna is {base['contract']} {{\n"
            f"    function echidna_deployed() public view returns (bool) {{ return true; }}\n"
            f"}}\n")


def _classify(out):
    """Map echidna's text output to a verdict + detail."""
    out = _ANSI.sub("", out)
    if _NOT_FOUND in out or "Failed to compile" in out or ("crytic-compile" in out and "Error" in out):
        tail = next((l for l in out.splitlines() if _NOT_FOUND in l or "rror" in l), "")
        return "COMPILE_FAIL", tail[:180]
    if _SETUP_FAIL in out:
        # the unimplemented cheatcode is the last HEVM:: call before the BadCheatCode error
        calls = _HEVM_CALL.findall(out)
        if ("Cannot understand cheatcode" in out or "BadCheatCode" in out) and calls:
            return "SETUP_FAIL_CHEATCODE", f"hevm lacks cheatcode: {calls[-1]}"
        line = next((l for l in out.splitlines() if _SETUP_FAIL in l), _SETUP_FAIL)
        return "SETUP_FAIL", line.strip()[:180]
    tests = _TEST_LINE.findall(out)
    failed = [n.strip() for n, st in tests if st in ("failing", "falsified")]
    if failed:
        return "BUG_FOUND", "property falsified: " + ", ".join(dict.fromkeys(failed))
    ran = bool(tests) or any(m in out for m in _RAN_MARKERS)
    if ran:
        held = [n for n, st in tests if st == "passing"]
        return "FUZZED", f"setUp ran; echidna fuzzed ({len(held)} checks held)"
    tail = next((l for l in reversed(out.splitlines()) if l.strip()), "")
    return "NO_RUN", tail[:180]


def run_echidna_foundry(proj, base, test_limit, timeout, corpus=None):
    """Write the inheriting harness next to the base, pre-build, run echidna foundry mode."""
    base_dir = os.path.dirname(base["file"])
    import_line = f'import {{{base["contract"]}}} from "./{os.path.basename(base["file"])}";'
    hpath = os.path.join(base_dir, "MandoEchidna.t.sol")
    ff.scrub_generated(proj)
    for h in glob.glob(os.path.join(proj, "**", "MandoEchidna.t.sol"), recursive=True):
        try: os.remove(h)
        except OSError: pass
    open(hpath, "w").write(_harness_src(base, import_line))
    # pre-build so the crytic-compile step is a near-cache-hit
    subprocess.run(["forge", "build"], cwd=proj, capture_output=True, text=True, timeout=900)
    rel = os.path.relpath(hpath, proj)
    cmd = [ECHIDNA, rel, "--contract", "MandoEchidna", "--test-mode", "foundry",
           "--test-limit", str(test_limit), "--format", "text"]
    if corpus:
        subprocess.run(["rm", "-rf", corpus])
        cmd += ["--corpus-dir", corpus]
    try:
        r = subprocess.run(cmd, cwd=proj, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"verdict": "TIMEOUT", "detail": f"echidna hung ({timeout}s)"}
    finally:
        try: os.remove(hpath)
        except OSError: pass
    out = r.stdout + "\n" + r.stderr
    verdict, detail = _classify(out)
    res = {"verdict": verdict, "detail": detail}
    if corpus and verdict in ("FUZZED", "BUG_FOUND"):
        try:
            import run_echidna
            hit, tot, pct = run_echidna.coverage_pct(corpus)
            res["coverage"] = f"{pct:.0f}% ({hit}/{tot})"
        except Exception:
            pass
    return res


def run_one(d, info, args):
    fid = d.get("id")
    target = os.path.splitext(os.path.basename(info["path"]))[0]
    rec = {"id": fid, "repo": info["repo"], "target": target}
    repo_dir, ok, _ = fuzz_finding.clone_repo(info, args.clone_root, args.clone_timeout)
    if not ok:
        rec.update(verdict="CLONE_FAIL"); return rec
    proj, _ = ff.ensure_foundry_project(repo_dir, info["path"])
    if not proj:
        rec.update(verdict="NO_SOLIDITY_TESTS"); return rec
    base = ff.find_test_base(repo_dir, target, os.path.join(repo_dir, info["path"]))
    if not base:
        rec.update(verdict="NO_TEST_BASE"); return rec
    rec["base"] = base["contract"]
    ff.ensure_deps(repo_dir, proj, args.dep_timeout, do_install=not args.no_install)
    corpus = os.path.join(HERE, "echidna_fdry_cov", str(fid)) if args.coverage else None
    res = run_echidna_foundry(proj, base, args.test_limit, args.timeout, corpus)
    rec.update(**res)
    return rec


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--finding-file")
    ap.add_argument("--findings-dir")
    ap.add_argument("--sample", type=int)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--limit", type=int, default=8)
    ap.add_argument("--test-limit", type=int, default=20000, help="echidna test-limit")
    ap.add_argument("--timeout", type=int, default=600, help="per-finding echidna wall-clock cap")
    ap.add_argument("--coverage", action="store_true")
    ap.add_argument("--no-install", action="store_true")
    ap.add_argument("--dep-timeout", type=int, default=400)
    ap.add_argument("--clone-root", default=config.CLONE_ROOT)
    ap.add_argument("--clone-timeout", type=int, default=500)
    ap.add_argument("--out", default=os.path.join(HERE, "echidna_foundry_report"))
    args = ap.parse_args()

    if args.finding_file:
        d = json.load(open(args.finding_file))
        info = fuzz_finding.parse_source_url(d.get("source_url"))
        sel = [(args.finding_file, d, info)] if info else []
    else:
        sel = fuzz_finding.select_findings(args.findings_dir, True, args.limit, args.sample, args.seed)
    print(f"Echidna (foundry mode) on {len(sel)} finding(s), test-limit {args.test_limit}\n")
    rows = []
    for i, (_, d, info) in enumerate(sel, 1):
        print(f"[{i}/{len(sel)}] {d.get('id')} {info['repo']} ({os.path.basename(info['path'])}) ...", flush=True)
        rec = run_one(d, info, args)
        rows.append(rec)
        cov = f"  cov={rec['coverage']}" if rec.get("coverage") else ""
        print(f"  -> {rec['verdict']}  {rec.get('detail','')[:80]}{cov}")

    json.dump(rows, open(args.out + ".json", "w"), indent=2)
    from collections import Counter
    ran = sum(1 for r in rows if r.get("verdict") in ("FUZZED", "BUG_FOUND"))
    setup_fail = sum(1 for r in rows if str(r.get("verdict")).startswith("SETUP_FAIL"))
    cheat = sum(1 for r in rows if r.get("verdict") == "SETUP_FAIL_CHEATCODE")
    print("\n=== summary ===")
    print(f"  findings                      : {len(rows)}")
    print(f"  Echidna RAN the setUp (fuzzed): {ran}/{len(rows)}")
    print(f"  setUp FAILED under hevm       : {setup_fail}/{len(rows)}  (of which cheatcode-gap: {cheat})")
    print(f"  BUG_FOUND (property fired)    : {sum(1 for r in rows if r.get('verdict')=='BUG_FOUND')}")
    print(f"  verdicts                      : {dict(Counter(r.get('verdict') for r in rows))}")
    print(f"report -> {args.out}.json")


if __name__ == "__main__":
    main()
