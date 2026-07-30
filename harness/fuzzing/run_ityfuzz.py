#!/usr/bin/env python3
"""
run_ityfuzz.py  --  fuzz a real-world finding with ItyFuzz (setup mode), reusing the
repo's own Foundry setUp() to deploy, and compare against the Foundry invariant fuzzer.

ItyFuzz (snapshot-based, cmp/dataflow-guided, LibAFL) reaches deeper states than a
mutational fuzzer and ships built-in detectors (oracles) for common exploit classes.
We give it the SAME deployment we give Foundry -- the repo test whose setUp() stands up
the target (located by fuzz_foundry.find_test_base) -- via:

    ityfuzz evm --target-type setup --deployment-script <TestContract> \
        -d high_confidence --work-dir <wd> -- forge build

Signals parsed:
  * objectives: N  (N>0  => ItyFuzz's detectors found a vulnerability = BUG_FOUND)
  * executions / exec-per-sec  (throughput)
  * work_dir/coverage.txt      (per-contract instruction+branch coverage of the TARGET)

Usage:
  python run_ityfuzz.py --finding-file <finding.json> --budget 240
  python run_ityfuzz.py --findings-dir <dir> --sample 8 --seed 1 --budget 240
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
import fuzz_finding   # noqa: E402
import fuzz_foundry as ff  # noqa: E402

ITYFUZZ = os.path.expanduser("~/.ityfuzz/bin/ityfuzz")
for p in (os.path.expanduser("~/.foundry/bin"), os.path.expanduser("~/.ityfuzz/bin")):
    if os.path.isdir(p):
        os.environ["PATH"] = p + os.pathsep + os.environ["PATH"]

_STATS_RE = re.compile(r"corpus:\s*(\d+),\s*objectives:\s*(\d+),\s*executions:\s*(\d+),\s*exec/sec:\s*([\d.]+k?)")


def _cov_of(work_dir, target_contract):
    """Instruction-coverage % for the TARGET from coverage.txt; if the target isn't a
    named top-level entry (e.g. it's behind a proxy), fall back to the max coverage over
    app contracts (src/ or contracts/, excluding test/lib) as a 'reached app code' proxy."""
    p = os.path.join(work_dir, "coverage.txt")
    if not os.path.exists(p):
        return None
    exact, app_max, cur_target, cur_app = None, None, False, False
    for ln in open(p, errors="ignore"):
        if ln.startswith("Contract:"):
            cur_target = bool(re.search(r"[:/]" + re.escape(target_contract) + r"\(", ln))
            cur_app = (("/src/" in ln or "/contracts/" in ln or ln.startswith("Contract: src/")
                        or ln.startswith("Contract: contracts/"))
                       and "/test" not in ln and "/lib/" not in ln and "mock" not in ln.lower())
        elif "Instruction Coverage" in ln:
            m = re.search(r"\(([\d.]+)%\)", ln)
            if not m:
                continue
            v = float(m.group(1))
            if cur_target:
                exact = v if exact is None else max(exact, v)
            if cur_app:
                app_max = v if app_max is None else max(app_max, v)
    return exact if exact is not None else app_max


def run_ityfuzz(proj, deploy_contract, target_contract, work_dir, budget):
    """Run ItyFuzz setup mode for `budget` seconds. Returns dict of signals."""
    # pre-build once so the fuzz budget is pure fuzzing (ityfuzz's `-- forge build` is then a cache hit)
    subprocess.run(["forge", "build"], cwd=proj, capture_output=True, text=True, timeout=900)
    subprocess.run(["rm", "-rf", work_dir], cwd=proj)
    cmd = ["timeout", str(budget), ITYFUZZ, "evm", "--target-type", "setup",
           "--deployment-script", deploy_contract, "-d", "high_confidence",
           "--work-dir", work_dir, "--", "forge", "build"]
    try:
        r = subprocess.run(cmd, cwd=proj, capture_output=True, text=True, timeout=budget + 120)
    except subprocess.TimeoutExpired:
        return {"verdict": "TIMEOUT", "detail": "ityfuzz hung"}
    out = r.stdout + "\n" + r.stderr
    if "panicked" in out and "Stats #0" not in out:
        line = next((l for l in out.splitlines() if "panicked" in l), "")
        return {"verdict": "SETUP_FAIL", "detail": line[:160]}
    stats = list(_STATS_RE.finditer(out))
    if not stats:
        tail = next((l for l in reversed(out.splitlines()) if l.strip()), "")
        return {"verdict": "NO_RUN", "detail": tail[:160]}
    last = stats[-1]
    corpus, objectives, execs = int(last.group(1)), int(last.group(2)), int(last.group(3))
    wd = os.path.join(proj, work_dir)
    cov = _cov_of(wd, target_contract)
    verdict = "BUG_FOUND" if objectives > 0 else "FUZZED"
    return {"verdict": verdict, "objectives": objectives, "corpus": corpus,
            "executions": execs, "target_cov": cov,
            "detail": f"execs={execs} corpus={corpus} objectives={objectives} cov={cov}"}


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
    ff.scrub_generated(proj)
    res = run_ityfuzz(proj, base["contract"], target, f"work_dir_{fid}", args.budget)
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
    ap.add_argument("--budget", type=int, default=240, help="ityfuzz wall-clock seconds")
    ap.add_argument("--no-install", action="store_true")
    ap.add_argument("--dep-timeout", type=int, default=400)
    ap.add_argument("--clone-root", default=config.CLONE_ROOT)
    ap.add_argument("--clone-timeout", type=int, default=500)
    ap.add_argument("--out", default=os.path.join(HERE, "ityfuzz_report"))
    args = ap.parse_args()

    if args.finding_file:
        d = json.load(open(args.finding_file))
        info = fuzz_finding.parse_source_url(d.get("source_url"))
        sel = [(args.finding_file, d, info)] if info else []
    else:
        sel = fuzz_finding.select_findings(args.findings_dir, True, args.limit, args.sample, args.seed)
    print(f"ItyFuzz on {len(sel)} finding(s), budget {args.budget}s each\n")
    rows = []
    for i, (_, d, info) in enumerate(sel, 1):
        print(f"[{i}/{len(sel)}] {d.get('id')} {info['repo']} ({os.path.basename(info['path'])}) ...", flush=True)
        rec = run_one(d, info, args)
        rows.append(rec)
        print(f"  -> {rec['verdict']}  {rec.get('detail','')[:80]}")
    json.dump(rows, open(args.out + ".json", "w"), indent=2)
    from collections import Counter
    fuzzed = sum(1 for r in rows if r.get("verdict") in ("FUZZED", "BUG_FOUND"))
    bugs = sum(1 for r in rows if r.get("verdict") == "BUG_FOUND")
    covs = [r["target_cov"] for r in rows if r.get("target_cov") is not None]
    print("\n=== summary ===")
    print(f"  findings                 : {len(rows)}")
    print(f"  ItyFuzz deployed+fuzzed  : {fuzzed}/{len(rows)}")
    print(f"  BUG_FOUND (detector hit) : {bugs}")
    if covs:
        import statistics
        print(f"  median target coverage   : {statistics.median(covs):.1f}%  (n={len(covs)})")
    print(f"  verdicts                 : {dict(Counter(r['verdict'] for r in rows))}")
    print(f"report -> {args.out}.json")


if __name__ == "__main__":
    main()
