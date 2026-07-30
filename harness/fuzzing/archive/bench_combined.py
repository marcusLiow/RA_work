#!/usr/bin/env python3
"""
bench_combined.py -- run BOTH fuzzers (Foundry invariant + ItyFuzz setup-mode) on the
same real-world finding, reusing the repo's own setUp() for deployment, and report a
head-to-head per target.

Per finding: clone -> deps -> ensure_foundry -> find_test_base, then:
  * Foundry : inherit the base (floor) -> forge invariant fuzz -> DEPLOYS? + revert-ratio
  * ItyFuzz : setup mode on the same base -> FUZZED? + executions + target coverage + objectives

Dedups to one finding per (repo, target file) since fuzzing the same contract twice is
redundant.

Usage:
  python bench_combined.py --findings-dir <tier_1_complete> --budget 150
"""
import argparse
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fuzz_finding   # noqa: E402
import fuzz_foundry as ff  # noqa: E402
import run_ityfuzz as rif  # noqa: E402

_CR_RE = re.compile(r"runs:\s*\d+,\s*calls:\s*(\d+),\s*reverts:\s*(\d+)")


def foundry_floor(proj, base, timeout=300):
    """Inherit the located base and run Foundry's invariant fuzzer. Returns
    (deploys: bool, revert_ratio or None)."""
    import subprocess
    dst = os.path.dirname(base["file"])
    inv = os.path.join(dst, "MandoInvariant.t.sol")
    imp = f'import {{{base["contract"]}}} from "./{os.path.basename(base["file"])}";'
    open(inv, "w").write(ff._floor_src(imp, base["contract"], base.get("pragma", "^0.8.0")))
    env = dict(os.environ, FOUNDRY_INVARIANT_RUNS="64", FOUNDRY_INVARIANT_DEPTH="64",
               FOUNDRY_INVARIANT_FAIL_ON_REVERT="false")
    try:
        r = subprocess.run(["forge", "test", "--match-contract", "MandoInvariant",
                            "--no-match-path", "script/**", "-vv"],
                           cwd=proj, capture_output=True, text=True, timeout=timeout, env=env)
        out = r.stdout + "\n" + r.stderr
    except Exception:
        out = ""
    if os.path.exists(inv):
        os.remove(inv)
    deploys = bool(re.search(r"\[(PASS|FAIL)[^\]]*\]\s*invariant_\w+", out))
    m = _CR_RE.search(out)
    rr = round(int(m.group(2)) / int(m.group(1)), 2) if (m and int(m.group(1))) else None
    return deploys, rr


def run_one(d, info, args):
    fid = d.get("id")
    target = os.path.splitext(os.path.basename(info["path"]))[0]
    rec = {"id": fid, "repo": info["repo"], "target": target}
    repo_dir, ok, _ = fuzz_finding.clone_repo(info, args.clone_root, args.clone_timeout)
    if not ok:
        rec.update(status="CLONE_FAIL"); return rec
    proj, _ = ff.ensure_foundry_project(repo_dir, info["path"])
    if not proj:
        rec.update(status="NO_SOLIDITY_TESTS"); return rec
    kind = ff._file_types(os.path.join(repo_dir, info["path"])).get(target)
    base = ff.find_test_base(repo_dir, target, os.path.join(repo_dir, info["path"]))
    if not base:
        rec.update(status="NO_TEST_BASE", target_kind=kind); return rec
    rec["base"] = base["contract"]
    ff.ensure_deps(repo_dir, proj, args.dep_timeout, do_install=not args.no_install)
    ff.scrub_generated(proj)
    # Foundry
    fdep, frr = foundry_floor(proj, base)
    rec["foundry_deploys"] = fdep
    rec["foundry_revert_ratio"] = frr
    # ItyFuzz (same base)
    ff.scrub_generated(proj)
    ity = rif.run_ityfuzz(proj, base["contract"], target, f"wd_{fid}", args.budget)
    rec["ityfuzz"] = ity.get("verdict")
    rec["ityfuzz_execs"] = ity.get("executions")
    rec["ityfuzz_cov"] = ity.get("target_cov")
    rec["ityfuzz_objectives"] = ity.get("objectives")
    rec["status"] = "DONE"
    return rec


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--finding-file")
    ap.add_argument("--findings-dir")
    ap.add_argument("--budget", type=int, default=150, help="ItyFuzz seconds per target")
    ap.add_argument("--no-install", action="store_true")
    ap.add_argument("--dep-timeout", type=int, default=400)
    ap.add_argument("--clone-root", default="/data/marcusliow/tmp_repos_broad")
    ap.add_argument("--clone-timeout", type=int, default=500)
    ap.add_argument("--out", default=os.path.join(HERE, "combined_report"))
    args = ap.parse_args()

    if args.finding_file:
        d = json.load(open(args.finding_file))
        info = fuzz_finding.parse_source_url(d.get("source_url"))
        sel = [(args.finding_file, d, info)] if info else []
    else:
        # all parseable findings, deduped to one per (repo, target path)
        seen, sel = set(), []
        for f in sorted(glob.glob(os.path.join(args.findings_dir, "*.json"))):
            d = json.load(open(f))
            info = fuzz_finding.parse_source_url(d.get("source_url"))
            if not info:
                continue
            key = (info["repo"], info["path"])
            if key in seen:
                continue
            seen.add(key)
            sel.append((f, d, info))
    print(f"combined Foundry+ItyFuzz on {len(sel)} distinct target(s), ItyFuzz budget {args.budget}s\n")
    rows = []
    for i, (_, d, info) in enumerate(sel, 1):
        print(f"[{i}/{len(sel)}] {d.get('id')} {info['repo']} ({os.path.basename(info['path'])}) ...", flush=True)
        rec = run_one(d, info, args)
        rows.append(rec)
        print(f"  -> base={rec.get('base','-')} foundry_deploys={rec.get('foundry_deploys')} "
              f"ityfuzz={rec.get('ityfuzz')} cov={rec.get('ityfuzz_cov')} obj={rec.get('ityfuzz_objectives')}")
    json.dump(rows, open(args.out + ".json", "w"), indent=2)
    _summary(rows)
    print(f"report -> {args.out}.json")


def _summary(rows):
    import statistics
    n = len(rows)
    has_base = [r for r in rows if r.get("base")]
    fdep = [r for r in has_base if r.get("foundry_deploys")]
    ifuzz = [r for r in has_base if r.get("ityfuzz") in ("FUZZED", "BUG_FOUND")]
    ibug = [r for r in has_base if r.get("ityfuzz") == "BUG_FOUND"]
    covs = sorted(r["ityfuzz_cov"] for r in ifuzz if r.get("ityfuzz_cov") is not None)
    print("\n=== summary ===")
    print(f"  distinct targets           : {n}")
    print(f"  reusable test base found   : {len(has_base)}/{n}")
    print(f"  Foundry deploy+fuzz        : {len(fdep)}/{len(has_base)}")
    print(f"  ItyFuzz deploy+fuzz        : {len(ifuzz)}/{len(has_base)}")
    print(f"  ItyFuzz bugs (detectors)   : {len(ibug)}")
    if covs:
        print(f"  ItyFuzz median target cov  : {statistics.median(covs):.1f}%  (n={len(covs)})")
    from collections import Counter
    print(f"  no-base breakdown          : "
          f"{dict(Counter(r.get('status') for r in rows if not r.get('base')))}")


if __name__ == "__main__":
    main()
