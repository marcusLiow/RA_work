#!/usr/bin/env python3
"""
fuzz_finding.py  —  best-effort: a Solodit finding -> clone its repo -> forge build
-> (optional) project-mode fuzz the flagged contract.

This is the REAL-WORLD path. A finding's extracted `.sol` is only ONE file; its
imports (sibling files + external libs) live in the original GitHub repo. So we
clone that repo (which has the whole project tree + its own remappings/submodules),
build it with forge, then run the project-mode harness agent against the flagged
contract.

It is BEST-EFFORT and logs per-step status (parse / clone / build / locate / fuzz)
so when a finding doesn't work you see exactly WHICH step failed — real audit repos
build very unevenly.

Usage:
  python fuzz_finding.py --findings-dir <tier_1_complete> --one-per-repo --limit 6 --no-fuzz
  python fuzz_finding.py --findings-dir <tier_1_complete> --limit 3 --vuln-type reentrancy
"""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config  # noqa: E402  (external paths)
_FOUNDRY = os.path.expanduser("~/.foundry/bin")
if os.path.isdir(_FOUNDRY):
    os.environ["PATH"] = _FOUNDRY + os.pathsep + os.environ["PATH"]

_URL_RE = re.compile(r"https?://github\.com/([^/]+)/([^/]+)/blob/([0-9a-fA-F]{7,})/(.+?)(?:#|$)")


def parse_source_url(u):
    m = _URL_RE.match(u or "")
    if not m:
        return None
    org, repo, sha, path = m.groups()
    return {"org": org, "repo": repo, "sha": sha, "path": path.strip(),
            "clone_url": f"https://github.com/{org}/{repo}.git"}


def clone_repo(info, root, timeout):
    """Clone (cached per repo@sha) + checkout the contest commit + submodules."""
    dest = os.path.join(root, f"{info['repo']}__{info['sha'][:10]}")
    if os.path.isdir(os.path.join(dest, ".git")):
        return dest, True, "cached"
    os.makedirs(root, exist_ok=True)
    r = subprocess.run(["git", "clone", "--quiet", info["clone_url"], dest],
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        return dest, False, "clone failed: " + r.stderr.strip()[-160:]
    co = subprocess.run(["git", "-C", dest, "checkout", "--quiet", info["sha"]],
                        capture_output=True, text=True, timeout=180)
    if co.returncode != 0:
        return dest, False, "checkout failed: " + co.stderr.strip()[-160:]
    subprocess.run(["git", "-C", dest, "submodule", "update", "--init", "--recursive"],
                   capture_output=True, text=True, timeout=timeout)
    return dest, True, "cloned"


def find_project_root(repo_dir, target_rel):
    """Nearest ancestor of the target file that has a foundry.toml — repos often
    put the Foundry project in a subdir (e.g. contracts/), not at the repo root.
    Falls back to the shallowest foundry.toml anywhere in the repo."""
    d = os.path.dirname(os.path.join(repo_dir, target_rel))
    root = os.path.normpath(repo_dir)
    while True:
        if os.path.exists(os.path.join(d, "foundry.toml")):
            return d
        if os.path.normpath(d) == root or os.path.dirname(d) == d:
            break
        d = os.path.dirname(d)
    cands = glob.glob(os.path.join(repo_dir, "**", "foundry.toml"), recursive=True)
    return os.path.dirname(min(cands, key=len)) if cands else None


def forge_build(proj_dir, timeout):
    try:
        r = subprocess.run(["forge", "build"], cwd=proj_dir,
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, f"forge build timed out ({timeout}s)"
    out = (r.stdout + "\n" + r.stderr).strip()
    return r.returncode == 0, out[-400:]


def select_findings(findings_dir, one_per_repo, limit, sample=None, seed=1):
    allf, seen = [], set()
    for f in sorted(glob.glob(os.path.join(findings_dir, "*.json"))):
        d = json.load(open(f))
        info = parse_source_url(d.get("source_url"))
        if not info:
            continue
        if one_per_repo:
            if info["repo"] in seen:
                continue
            seen.add(info["repo"])
        allf.append((f, d, info))
    if sample:
        import random
        return random.Random(seed).sample(allf, min(sample, len(allf)))
    return allf[:limit] if limit else allf


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--findings-dir", required=True, help="a tier_*_complete dir of finding JSONs")
    ap.add_argument("--one-per-repo", action="store_true", help="one finding per distinct repo")
    ap.add_argument("--limit", type=int, default=6)
    ap.add_argument("--sample", type=int, help="random sample of N findings across all repos")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--no-fuzz", action="store_true", help="stop after build+locate (no API)")
    ap.add_argument("--vuln-type", default="reentrancy")
    ap.add_argument("--model", default="gpt-4o")
    ap.add_argument("--clone-root", default=config.CLONE_ROOT)
    ap.add_argument("--clone-timeout", type=int, default=600)
    ap.add_argument("--build-timeout", type=int, default=900)
    ap.add_argument("--rt-test-limit", type=int, default=5000)
    ap.add_argument("--rt-timeout", type=int, default=180)
    ap.add_argument("--coverage", action="store_true",
                    help="also measure code coverage (adds a coverage %% per verdict)")
    ap.add_argument("--out", default=os.path.join(HERE, "finding_report"))
    args = ap.parse_args()

    sel = select_findings(args.findings_dir, args.one_per_repo, args.limit,
                          args.sample, args.seed)
    print(f"Selected {len(sel)} finding(s)"
          f"{' (one per repo)' if args.one_per_repo else ''}"
          f"{f' (random sample, seed {args.seed})' if args.sample else ''}"
          f"; fuzz={'no' if args.no_fuzz else 'yes'}\n")

    rows = []
    total = len(sel)
    for i, (fpath, d, info) in enumerate(sel, 1):
        fid = d.get("id", os.path.basename(fpath))
        print(f"[{i}/{total}] {fid} {info['repo']} ({os.path.basename(info['path'])}) ...",
              flush=True)
        rec = {"id": fid, "repo": info["repo"], "file": info["path"],
               "step": "parse", "status": "ok", "detail": ""}
        # clone
        rec["step"] = "clone"
        repo_dir, ok, detail = clone_repo(info, args.clone_root, args.clone_timeout)
        if not ok:
            rec["status"] = "FAIL"; rec["detail"] = detail; rows.append(rec)
            print(f"  [clone FAIL] {fid} {info['repo']}: {detail}"); continue
        # locate target + its Foundry project root (foundry.toml may be in a subdir)
        rec["step"] = "build"
        target_abs = os.path.join(repo_dir, info["path"])
        if not os.path.exists(target_abs):
            rec["status"] = "FAIL"; rec["detail"] = "target file not found at " + info["path"]
            rows.append(rec); print(f"  [locate FAIL] {fid}: {info['path']} missing"); continue
        proj = find_project_root(repo_dir, info["path"])
        if not proj:
            rec["status"] = "FAIL"; rec["detail"] = "no foundry.toml found in repo"
            rows.append(rec); print(f"  [build FAIL] {fid} {info['repo']}: no foundry.toml in repo"); continue
        # scrub any generated harness a PRIOR finding left in this shared/cached repo,
        # so its (possibly broken) file doesn't poison this finding's forge build
        for _h in glob.glob(os.path.join(proj, "**", "EchidnaHarness_gen.sol"), recursive=True):
            try:
                os.remove(_h)
            except OSError:
                pass
        ok, detail = forge_build(proj, args.build_timeout)
        if not ok:
            rec["status"] = "FAIL"; rec["detail"] = detail; rows.append(rec)
            print(f"  [build FAIL] {fid} {info['repo']}: {detail.splitlines()[-1][:120] if detail else ''}")
            continue
        target_rel = os.path.relpath(target_abs, proj)

        if args.no_fuzz:
            rec["step"] = "built"; rec["status"] = "ok"
            rows.append(rec); print(f"  [BUILT ok]   {fid} {info['repo']}  ({target_rel})"); continue

        # fuzz (project mode)
        rec["step"] = "fuzz"
        import agent, run_echidna
        contract = os.path.splitext(os.path.basename(info["path"]))[0]
        lines = [n for pair in (d.get("referenced_lines") or []) for n in pair]
        target = {"contract": os.path.basename(info["path"]), "project_dir": proj,
                  "target_file": target_rel, "target_contract": contract,
                  "vuln_type": args.vuln_type, "candidate_lines": lines}
        meta = agent.generate_one_project(target, args.model, 3, True,
                                          args.rt_test_limit, args.rt_timeout)
        if not meta.get("compiled"):
            rec["status"] = "FAIL"; rec["detail"] = "harness did not compile"
            rows.append(rec); print(f"  [fuzz FAIL]  {fid}: harness compile"); continue
        cfg, corp = run_echidna.DEFAULT_CONFIG, None
        if args.coverage:
            cfg = run_echidna.COVERAGE_CONFIG
            corp = os.path.join(HERE, "coverage", str(fid))
            shutil.rmtree(corp, ignore_errors=True)
        verdict, vdetail, _ = run_echidna.run_one(meta, cfg, 20000, 300, corpus_dir=corp)
        rec["status"] = "ok"; rec["detail"] = verdict
        if corp:   # coverage of the TARGET contract file within the project
            hit, tot, pct = run_echidna.coverage_pct(corp, only_file=os.path.basename(info["path"]))
            rec["coverage"] = f"{pct:.0f}% ({hit}/{tot})"
        rows.append(rec)
        covstr = f"  cov={rec['coverage']}" if rec.get("coverage") else ""
        print(f"  [{verdict:11s}] {fid} {info['repo']}  ({contract}){covstr}")

    # summary
    json.dump(rows, open(args.out + ".json", "w"), indent=2)
    from collections import Counter
    n = len(rows)
    built = sum(1 for r in rows if r["step"] in ("built", "fuzz"))
    harness_fail = sum(1 for r in rows if r["step"] == "fuzz" and r["status"] == "FAIL")
    verdicts = Counter(r["detail"] for r in rows if r["step"] == "fuzz" and r["status"] == "ok")
    ran = sum(verdicts.values())
    print("\n=== summary ===")
    print(f"  findings processed        : {n}")
    print(f"  repos BUILT               : {built}/{n}")
    if not args.no_fuzz:
        print(f"  harness compiled + ran    : {ran}/{built}")
        print(f"  harness FAILED to compile : {harness_fail}/{built}")
        print(f"  verdicts (of those ran)   : {dict(verdicts)}")
        print(f"  CONFIRMED bugs            : {verdicts.get('CONFIRMED', 0)}")
    print(f"report -> {args.out}.json")


if __name__ == "__main__":
    main()
