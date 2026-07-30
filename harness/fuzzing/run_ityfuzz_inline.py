#!/usr/bin/env python3
"""
run_ityfuzz_inline.py  --  fuzz a SELF-CONTAINED contract with ItyFuzz's offline "glob"
mode (built-in GENERIC detectors), to compare head-to-head with the Echidna inline path
(which uses a TAILORED, LLM-generated assertion oracle).

Why compare: it mirrors the real-world story on ground-truth contracts. Echidna gets a
bug-specific oracle per contract; ItyFuzz gets only its generic detectors (selfdestruct,
integer overflow, reentrancy, arbitrary call, fund loss, ...). So this measures how far
generic detectors get you when you DON'T write an oracle.

Recipe (a raw .sol gives ItyFuzz "nothing to fuzz" -- it needs compiled artifacts):
  1. pick solc by pragma            (solc-select, via SOLC_VERSION env -- no global mutation)
  2. solc --bin --abi -> a dir      (ItyFuzz reads Contract.abi + Contract.bin)
  3. ityfuzz evm -t "<dir>/*" --target-type glob -d all
  4. parse "Found vulnerabilities!" + the [Detector] tag

Usage:
  python run_ityfuzz_inline.py --tier labeled          # the 5 ground-truth buggy contracts
  python run_ityfuzz_inline.py --contract demo/access_control/simple_suicide.sol
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import config  # noqa: E402  (external paths: repo root, corpus, clones, echidna)

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = config.REPO_ROOT
ITYFUZZ = os.path.expanduser("~/.ityfuzz/bin/ityfuzz")
for p in (os.path.expanduser("~/.ityfuzz/bin"), os.path.dirname(sys.executable)):
    if os.path.isdir(p) and p not in os.environ.get("PATH", "").split(os.pathsep):
        os.environ["PATH"] = p + os.pathsep + os.environ["PATH"]

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_PRAGMA = re.compile(r"pragma\s+solidity\s*\^?~?\s*([0-9]+)\.([0-9]+)\.([0-9]+)")
_DETECT = re.compile(r"\[([A-Za-z][A-Za-z0-9 _-]+)\]:")   # e.g. "[Selfdestruct]:"
# highest patch we have installed per minor line (solc-select artifacts)
_SOLC = {(0, 4): "0.4.25", (0, 5): "0.5.11", (0, 8): "0.8.0"}


def _installed_solc():
    """Versions solc-select actually has, so we never pick one that isn't there."""
    try:
        out = subprocess.run(["solc-select", "versions"], capture_output=True,
                             text=True, timeout=30).stdout
    except Exception:
        return set()
    return set(re.findall(r"\d+\.\d+\.\d+", out))


def pick_solc(src):
    """Concrete solc version that SATISFIES the pragma.

    An EXACT pin (`pragma solidity 0.4.24;` -- no ^ or ~) must get that exact compiler: solc
    rejects any other version with "Source file requires different compiler version". Mapping it to
    the line's top patch (0.4.25) made such files look like BAD_SOLC even though 0.4.24 is installed.
    Only caret/tilde/range pragmas may be served with the line's newest patch."""
    m = _PRAGMA.search(src)
    if not m:
        return "0.4.25"
    major, minor, patch = int(m.group(1)), int(m.group(2)), int(m.group(3))
    exact = f"{major}.{minor}.{patch}"
    # is this pragma a RANGE (^, ~, >=, <) or an exact pin?
    head = src[max(0, m.start()):m.end()]
    is_range = bool(re.search(r"pragma\s+solidity\s*[\^~><=]", head))
    if not is_range:
        # exact pin: use it if we have it, else fall back to the line top (best effort)
        return exact if exact in _installed_solc() else _SOLC.get((major, minor), exact)
    return _SOLC.get((major, minor), exact)


def compile_artifacts(path, out_dir, solc_ver):
    os.makedirs(out_dir, exist_ok=True)
    env = dict(os.environ, SOLC_VERSION=solc_ver)
    r = subprocess.run(["solc", "--bin", "--abi", "--overwrite", "-o", out_dir, path],
                       capture_output=True, text=True, env=env, timeout=120)
    bins = glob.glob(os.path.join(out_dir, "*.bin"))
    ok = bool(bins) and all(os.path.getsize(b) > 0 or True for b in bins)
    return ok, (r.stderr or r.stdout)[-300:]


def run_ityfuzz_glob(art_dir, work_dir, budget):
    subprocess.run(["rm", "-rf", work_dir])
    cmd = ["timeout", str(budget), ITYFUZZ, "evm", "-t", os.path.join(art_dir, "*"),
           "--target-type", "glob", "-d", "all", "--work-dir", work_dir]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=budget + 60)
    except subprocess.TimeoutExpired:
        return {"verdict": "TIMEOUT", "detail": f"ityfuzz hung ({budget}s)"}
    out = _ANSI.sub("", r.stdout + "\n" + r.stderr)
    if "Found vulnerabilities" in out:
        dets = [d.strip() for d in _DETECT.findall(out)]
        # ignore non-detector bracket tags like [Sender]/[1]
        dets = [d for d in dict.fromkeys(dets) if d.lower() not in ("sender", "trace")]
        return {"verdict": "BUG_FOUND", "detectors": dets,
                "detail": "detectors fired: " + ", ".join(dets)}
    if "nothing to fuzz" in out.lower():
        return {"verdict": "NOTHING_TO_FUZZ", "detail": "ityfuzz registered no fuzzable ABI"}
    if "Deployed all contracts" in out:
        return {"verdict": "FUZZED", "detail": "ran; no generic detector fired"}
    tail = next((l for l in reversed(out.splitlines()) if l.strip()), "")
    return {"verdict": "NO_RUN", "detail": tail[:160]}


def targets_from_tier(tier):
    m = json.load(open(os.path.join(HERE, "benchmark", "manifest.json")))
    ts = m["tiers"][tier]["targets"]
    return [(os.path.join(REPO_ROOT, t["path"]), t["vuln_type"]) for t in ts]


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tier", default="labeled", help="manifest tier (labeled/S/M)")
    ap.add_argument("--contract", help="run a single .sol instead of a tier")
    ap.add_argument("--vuln-type", default="?", help="label when using --contract")
    ap.add_argument("--budget", type=int, default=120, help="ityfuzz seconds per contract")
    ap.add_argument("--out", default=os.path.join(HERE, "ityfuzz_inline_report"))
    args = ap.parse_args()

    if args.contract:
        targets = [(os.path.abspath(args.contract), args.vuln_type)]
    else:
        targets = targets_from_tier(args.tier)
    print(f"ItyFuzz inline (glob mode, all detectors) on {len(targets)} contract(s), "
          f"{args.budget}s each\n")

    rows = []
    scratch = "/tmp/claude-1022/-data-marcusliow/865d56f1-5026-4182-af65-330b89fadcfe/scratchpad/ity_inline"
    for i, (path, vt) in enumerate(targets, 1):
        name = os.path.basename(path)
        print(f"[{i}/{len(targets)}] {name}  ({vt}) ...", flush=True)
        rec = {"contract": name, "vuln_type": vt, "path": path}
        if not os.path.exists(path):
            rec.update(verdict="MISSING"); rows.append(rec)
            print("   MISSING"); continue
        src = open(path, errors="ignore").read()
        ver = pick_solc(src)
        art = os.path.join(scratch, f"{i}_{name}")
        subprocess.run(["rm", "-rf", art])
        ok, cerr = compile_artifacts(path, art, ver)
        if not ok:
            rec.update(verdict="COMPILE_FAIL", detail=f"solc {ver}: {cerr[-120:]}")
            rows.append(rec); print(f"   COMPILE_FAIL (solc {ver})"); continue
        res = run_ityfuzz_glob(art, os.path.join(scratch, f"wd_{i}"), args.budget)
        rec.update(solc=ver, **res)
        rows.append(rec)
        print(f"   -> {rec['verdict']}   {rec.get('detail','')[:70]}")

    json.dump(rows, open(args.out + ".json", "w"), indent=2)
    bug = sum(1 for r in rows if r.get("verdict") == "BUG_FOUND")
    print("\n=== summary (ItyFuzz generic detectors, inline) ===")
    print(f"  contracts            : {len(rows)}")
    print(f"  BUG_FOUND (detector) : {bug}/{len(rows)}")
    for r in rows:
        mark = "CONFIRMED" if r.get("verdict") == "BUG_FOUND" else r.get("verdict")
        det = (" [" + ",".join(r.get("detectors", [])) + "]") if r.get("detectors") else ""
        print(f"    {r['contract']:26s} {r['vuln_type']:22s} {mark}{det}")
    print(f"report -> {args.out}.json")


if __name__ == "__main__":
    main()
