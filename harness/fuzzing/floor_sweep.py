#!/usr/bin/env python3
"""floor_sweep.py -- measure DEPLOYABILITY across a batch of Solodit findings. NO API cost.

For every finding: clone repo@commit -> install deps -> locate the repo test whose setUp() reaches
the target -> write a MINIMAL inheriting invariant -> `forge test`. That answers exactly one question
per finding: **does the audited system stand up so that something could be fuzzed?**

Two things it does beyond a naive loop:
  1. SHA RECOVERY -- findings whose source_url cites a branch (`blob/main/...`) can't be pinned. If a
     SIBLING finding in the same repo pins a commit, reuse that commit (audit contests freeze code, so
     siblings share the tree). Recovers ~15 of batch_1's 19 branch-only findings.
  2. TARGET DEDUPE -- deployability is a property of (repo, commit, target file), NOT of the bug text.
     Many findings share one file (RiskEngine.sol has 7). Run each distinct target ONCE and expand the
     result back to every finding that maps to it. Same answer, a fraction of the compute.

Usage: python floor_sweep.py [--findings-dir DIR] [--out STEM] [--limit N]
"""
import argparse, json, glob, os, re, subprocess, sys, time
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fuzz_finding  # noqa: E402

PY = sys.executable
DEFAULT_DIR = ("/data/marcusliow/ge-sc-llm/data_collection/"
               "batch_1_extracted_contracts/tier_1_complete")
BRANCH_RE = re.compile(r"(https?://github\.com/[^/]+/[^/]+/blob/)([^/]+)(/.+)")


def load_findings(d):
    """Return (usable, unusable). usable rows carry repo/sha/path + how the sha was obtained."""
    raw = []
    for f in sorted(glob.glob(os.path.join(d, "*.json"))):
        try:
            raw.append((f, json.load(open(f))))
        except Exception:
            pass
    # pass 1: collect a pinned sha per repo (for recovery)
    pinned = {}
    for f, j in raw:
        info = fuzz_finding.parse_source_url(j.get("source_url") or "")
        if info:
            pinned.setdefault(info["repo"], info["sha"])
    usable, unusable = [], []
    for f, j in raw:
        fid = os.path.basename(f)[:-5]
        su = j.get("source_url") or ""
        info = fuzz_finding.parse_source_url(su)
        if info:
            usable.append({"fid": fid, "file": f, "repo": info["repo"], "sha": info["sha"],
                           "path": info["path"], "sha_src": "pinned",
                           "title": str(j.get("vulnerability_title", ""))[:70]})
            continue
        m = BRANCH_RE.match(su)
        if m:
            repo = su.split("/")[4]
            if repo in pinned:                       # recover via a sibling's commit
                new_url = m.group(1) + pinned[repo] + m.group(3)
                info2 = fuzz_finding.parse_source_url(new_url)
                if info2:
                    usable.append({"fid": fid, "file": f, "repo": info2["repo"], "sha": info2["sha"],
                                   "path": info2["path"], "sha_src": f"recovered({m.group(2)})",
                                   "title": str(j.get("vulnerability_title", ""))[:70],
                                   "rewrite_url": new_url})
                    continue
            unusable.append({"fid": fid, "reason": f"branch-only ({m.group(2)}), no sibling commit"})
        else:
            unusable.append({"fid": fid, "reason": "no parseable github source_url"})
    return usable, unusable


def run_floor(row, scratch, clone_root, timeout):
    """Run fuzz_foundry --floor for one target. Returns (verdict, detail, secs)."""
    fpath = row["file"]
    if "rewrite_url" in row:      # write a temp finding with the recovered commit
        j = json.load(open(row["file"]))
        j["source_url"] = row["rewrite_url"]
        fpath = os.path.join(scratch, row["fid"] + "__recovered.json")
        json.dump(j, open(fpath, "w"))
    stem = os.path.join(scratch, "floor_" + re.sub(r"\W+", "_", row["fid"]))
    for ext in (".json",):
        try:
            os.remove(stem + ext)
        except OSError:
            pass
    t0 = time.time()
    try:
        subprocess.run([PY, os.path.join(HERE, "fuzz_foundry.py"), "--finding-file", fpath,
                        "--floor", "--clone-root", clone_root, "--out", stem,
                        "--clone-timeout", "1800", "--dep-timeout", "1200",
                        "--test-timeout", "600"],
                       capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return "SWEEP_TIMEOUT", f">{timeout}s", round(time.time() - t0)
    dt = round(time.time() - t0)
    try:
        r = json.load(open(stem + ".json"))[0]
        return r.get("verdict", "?"), str(r.get("detail", ""))[:150], dt
    except Exception:
        return "NO_REPORT", "no report produced (clone/build/locate failed)", dt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--findings-dir", default=DEFAULT_DIR)
    ap.add_argument("--out", default=os.path.join(HERE, "floor_sweep_batch1"))
    ap.add_argument("--limit", type=int, help="cap total targets (takes them in group order -- "
                                              "BIASED toward one repo; prefer --per-repo)")
    ap.add_argument("--per-repo", type=int,
                    help="sample at most N distinct targets PER REPO (balanced sample: gives "
                         "deployability signal for every repo instead of N targets from one repo)")
    ap.add_argument("--clone-root", default="/data/marcusliow/tmp_repos_broad")
    ap.add_argument("--per-target-timeout", type=int, default=2400)
    args = ap.parse_args()

    scratch = os.path.join(os.environ.get("TMPDIR", "/tmp"), "floor_sweep")
    os.makedirs(scratch, exist_ok=True)

    usable, unusable = load_findings(args.findings_dir)
    # dedupe: deployability depends on (repo, sha, path) only
    groups = defaultdict(list)
    for r in usable:
        groups[(r["repo"], r["sha"], r["path"])].append(r)
    keys = list(groups)
    if args.per_repo:                      # balanced: up to N targets from EACH repo
        seen, picked = defaultdict(int), []
        for k in keys:
            if seen[k[0]] < args.per_repo:
                seen[k[0]] += 1
                picked.append(k)
        keys = picked
    if args.limit:
        keys = keys[:args.limit]
    print(f"findings: {len(usable)} usable ({sum(1 for r in usable if r['sha_src']!='pinned')} via "
          f"sha-recovery) + {len(unusable)} unusable")
    print(f"distinct targets to test: {len(keys)}  (dedupe saves "
          f"{len(usable)-len(keys)} redundant runs)\n", flush=True)

    results, t_start = {}, time.time()
    for i, k in enumerate(keys, 1):
        rep, sha, path = k
        rows = groups[k]
        print(f"[{i}/{len(keys)}] {rep}@{sha[:8]} {path}  ({len(rows)} finding(s)) ...",
              end=" ", flush=True)
        v, d, secs = run_floor(rows[0], scratch, args.clone_root, args.per_target_timeout)
        results[k] = {"verdict": v, "detail": d, "secs": secs}
        print(f"{v} ({secs}s)", flush=True)
        json.dump({"|".join(kk): vv for kk, vv in results.items()},
                  open(args.out + "_targets.json", "w"), indent=2)

    # expand back to per-finding rows
    rows_out = []
    for k, rs in groups.items():
        res = results.get(k)
        for r in rs:
            rows_out.append({**{x: r[x] for x in ("fid", "repo", "sha", "path", "sha_src", "title")},
                             "verdict": (res or {}).get("verdict", "NOT_RUN"),
                             "detail": (res or {}).get("detail", "")})
    for u in unusable:
        rows_out.append({"fid": u["fid"], "verdict": "NOT_FUZZABLE", "detail": u["reason"]})
    json.dump(rows_out, open(args.out + ".json", "w"), indent=2)

    # summary
    from collections import Counter
    c = Counter(r["verdict"] for r in rows_out)
    print(f"\n=== FLOOR SWEEP SUMMARY ({round((time.time()-t_start)/60)} min) ===")
    print(f"  findings total : {len(rows_out)}")
    for v, n in c.most_common():
        print(f"    {v:20} {n:3d}  ({100*n/len(rows_out):.0f}%)")
    dep = c.get("BASE_DEPLOYS", 0)
    print(f"  DEPLOYABLE     : {dep}/{len(rows_out)} findings = {100*dep/max(1,len(rows_out)):.0f}%")
    print(f"  -> {args.out}.json")


if __name__ == "__main__":
    main()
