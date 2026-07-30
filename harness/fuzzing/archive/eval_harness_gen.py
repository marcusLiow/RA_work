#!/usr/bin/env python3
"""
eval_harness_gen.py  --  the harness-generation SCORECARD (plan Section 2).

Runs the CURRENT agent.py over a FIXED benchmark (benchmark/manifest.json) and
emits a JSON + Markdown scorecard. This is the ground truth every improvement is
measured against: same manifest, same seed, before/after.

It adds NO fuzzing logic -- it drives the existing modules:
    agent.generate_one / generate_one_project   (harness generation + repair)
    run_echidna.run_one (+ COVERAGE_CONFIG)      (fuzz with coverage on)
    run_echidna.coverage_pct                     (target coverage %)
    agent.hollow_harness_check                   (does-nothing detector)
    fuzz_finding.{clone_repo,find_project_root,forge_build,select_findings}  (Tier L)

Metrics per target: compiled, ran (deployed, not ERROR), verdict, target
COVERAGE %, hollow (empty/trivial harness), attempts, soundness; plus
confirm-rate on the labeled known-buggy tier.

Usage:
  python eval_harness_gen.py --tiers S,labeled                 # cheap baseline
  python eval_harness_gen.py --tiers S,M,labeled,L --tag base  # full baseline
  python eval_harness_gen.py --tiers S --dry-run               # list, no API
"""
import argparse
import glob
import json
import os
import shutil
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import agent          # noqa: E402
import run_echidna    # noqa: E402
import fuzz_dataset   # noqa: E402  (pragma/candidate_lines/discover helpers)
import fuzz_finding   # noqa: E402  (clone/build/select helpers for Tier L)

DEFAULT_MANIFEST = os.path.join(HERE, "benchmark", "manifest.json")


# --------------------------------------------------------------------- inline tiers
def eval_inline_target(t, repo_root, model, args):
    src_path = os.path.join(repo_root, t["path"])
    src = open(src_path).read()
    target = {"contract": os.path.basename(t["path"]), "source_path": src_path,
              "pragma": fuzz_dataset.detect_pragma(src),
              "candidate_lines": fuzz_dataset.candidate_lines(src),
              "vuln_type": t["vuln_type"]}
    row = {"contract": target["contract"], "path": t["path"],
           "vuln_type": t["vuln_type"], "mode": "inline"}
    if t.get("expect_confirm"):
        row["expect_confirm"] = True

    meta = agent.generate_one(target, model, args.max_repairs, args.force,
                              True, args.rt_test_limit, args.rt_timeout,
                              cov_repair=args.cov_repair, cov_threshold=args.cov_threshold)
    row["attempts"] = meta.get("attempts")
    row["soundness"] = meta.get("soundness", "-")
    row["compiled"] = bool(meta.get("compiled"))
    if not meta.get("compiled"):
        row.update(verdict="HARNESS_FAILED", ran=False, coverage=None,
                   coverage_pct=None, hollow=None, hollow_reason="",
                   detail=(meta.get("last_error") or "")[:160])
        return row

    stem = target["contract"][:-4] if target["contract"].endswith(".sol") else target["contract"]
    corp = os.path.join(HERE, "coverage", f"eval_{stem}__{t['vuln_type']}")
    shutil.rmtree(corp, ignore_errors=True)
    verdict, detail, _ = run_echidna.run_one(
        meta, run_echidna.COVERAGE_CONFIG, args.test_limit, args.timeout, corpus_dir=corp)
    # respect the soundness gate (a CONFIRMED flagged unsound is a false positive)
    if verdict == "CONFIRMED" and meta.get("soundness") == "unsound":
        verdict, detail = "STATIC_ONLY", "soundness gate: fires on a safe twin -> downgraded"
    hit, tot, pct = run_echidna.coverage_pct(corp)   # inline: whole assembled file
    harness_src = agent._existing_harness(meta["harness_file"]) or ""
    is_hollow, why = agent.hollow_harness_check(harness_src)
    row.update(verdict=verdict, ran=verdict in ("CONFIRMED", "STATIC_ONLY", "TIMEOUT"),
               coverage=f"{pct:.0f}% ({hit}/{tot})", coverage_pct=round(pct, 1),
               hollow=is_hollow, hollow_reason=why, detail=(detail or "")[:160])
    return row


# --------------------------------------------------------------------- project tier (L)
def eval_project_findings(tierL, repo_root, model, args):
    findings_dir = os.path.join(repo_root, tierL["findings_dir"])
    sel = fuzz_finding.select_findings(
        findings_dir, tierL.get("one_per_repo", True), None,
        tierL.get("sample"), tierL.get("seed", 1))
    if args.limit:
        sel = sel[:args.limit]
    rows = []
    for fpath, d, info in sel:
        fid = d.get("id", os.path.basename(fpath))
        vuln = d.get("vuln_type") or tierL.get("vuln_type", "reentrancy")
        row = {"id": fid, "contract": os.path.basename(info["path"]), "repo": info["repo"],
               "path": info["path"], "vuln_type": vuln, "mode": "project",
               "compiled": False, "ran": False, "coverage": None,
               "coverage_pct": None, "hollow": None, "hollow_reason": ""}

        repo_dir, ok, detail = fuzz_finding.clone_repo(info, args.clone_root, args.clone_timeout)
        if not ok:
            row.update(verdict="CLONE_FAIL", detail=detail[:160])
            rows.append(row); print(f"  [clone FAIL] {fid} {info['repo']}"); continue
        target_abs = os.path.join(repo_dir, info["path"])
        if not os.path.exists(target_abs):
            row.update(verdict="LOCATE_FAIL", detail="target file missing")
            rows.append(row); print(f"  [locate FAIL] {fid} {info['repo']}"); continue
        proj = fuzz_finding.find_project_root(repo_dir, info["path"])
        if not proj:
            row.update(verdict="NO_FOUNDRY", detail="no foundry.toml in repo")
            rows.append(row); print(f"  [build FAIL] {fid} no foundry.toml"); continue
        for _h in glob.glob(os.path.join(proj, "**", "EchidnaHarness_gen.sol"), recursive=True):
            try:
                os.remove(_h)
            except OSError:
                pass
        ok, detail = fuzz_finding.forge_build(proj, args.build_timeout)
        if not ok:
            row.update(verdict="BUILD_FAIL",
                       detail=(detail.splitlines()[-1][:160] if detail else ""))
            rows.append(row); print(f"  [build FAIL] {fid} {info['repo']}"); continue

        target_rel = os.path.relpath(target_abs, proj)
        contract = os.path.splitext(os.path.basename(info["path"]))[0]
        lines = [n for pair in (d.get("referenced_lines") or []) for n in pair]
        target = {"contract": os.path.basename(info["path"]), "project_dir": proj,
                  "target_file": target_rel, "target_contract": contract,
                  "vuln_type": vuln, "candidate_lines": lines}
        meta = agent.generate_one_project(target, model, args.max_repairs, True,
                                          args.rt_test_limit, args.rt_timeout,
                                          cov_repair=args.cov_repair,
                                          cov_threshold=args.cov_threshold)
        row["attempts"] = meta.get("attempts")
        row["compiled"] = bool(meta.get("compiled"))
        if not meta.get("compiled"):
            row.update(verdict="HARNESS_FAILED", detail="harness did not compile")
            rows.append(row); print(f"  [harness FAIL] {fid} {info['repo']}"); continue

        corp = os.path.join(HERE, "coverage", f"eval_L_{fid}")
        shutil.rmtree(corp, ignore_errors=True)
        verdict, vdetail, _ = run_echidna.run_one(
            meta, run_echidna.COVERAGE_CONFIG, args.test_limit, args.timeout, corpus_dir=corp)
        hit, tot, pct = run_echidna.coverage_pct(corp, only_file=os.path.basename(info["path"]))
        try:
            harness_src = open(meta["harness_file"]).read()
        except OSError:
            harness_src = ""
        is_hollow, why = agent.hollow_harness_check(harness_src)
        row.update(verdict=verdict, ran=verdict in ("CONFIRMED", "STATIC_ONLY", "TIMEOUT"),
                   coverage=f"{pct:.0f}% ({hit}/{tot})", coverage_pct=round(pct, 1),
                   hollow=is_hollow, hollow_reason=why, detail=(vdetail or "")[:160])
        rows.append(row)
        print(f"  [{verdict:11s}] {fid} {info['repo']} ({contract}) "
              f"cov={row['coverage']} hollow={is_hollow}")
    return rows


# --------------------------------------------------------------------- scoring / output
def summarize(tier_name, desc, rows):
    n = len(rows)
    compiled = sum(1 for r in rows if r.get("compiled"))
    ran = sum(1 for r in rows if r.get("ran"))
    covs = [r["coverage_pct"] for r in rows if r.get("coverage_pct") is not None]
    hollow = sum(1 for r in rows if r.get("hollow"))
    conf = sum(1 for r in rows if r.get("verdict") == "CONFIRMED")
    agg = {"tier": tier_name, "desc": desc, "n": n,
           "compiled": compiled, "ran": ran,
           "median_cov": round(statistics.median(covs), 1) if covs else None,
           "mean_cov": round(statistics.mean(covs), 1) if covs else None,
           "hollow": hollow, "confirmed": conf}
    exp = [r for r in rows if r.get("expect_confirm")]
    if exp:
        agg["confirm_rate"] = f"{sum(1 for r in exp if r.get('verdict') == 'CONFIRMED')}/{len(exp)}"
    return agg


def write_scorecard(out, model, per_tier, all_rows):
    payload = {"model": model, "tiers": per_tier, "rows": all_rows}
    json.dump(payload, open(out + ".json", "w"), indent=2)

    L = [f"# Harness-generation scorecard  (model: {model})\n"]
    L.append("Primary metric = **target coverage %**; cross-check = **confirm-rate** on the labeled "
             "known-buggy tier. `hollow` = compiled+deployed but exercises nothing.\n")
    L.append("| tier | n | compiled | ran | median cov | mean cov | hollow | confirmed | confirm-rate |")
    L.append("|------|---|----------|-----|-----------|----------|--------|-----------|--------------|")
    for a in per_tier:
        L.append(f"| {a['tier']} | {a['n']} | {a['compiled']}/{a['n']} | {a['ran']}/{a['n']} | "
                 f"{a['median_cov'] if a['median_cov'] is not None else '-'}% | "
                 f"{a['mean_cov'] if a['mean_cov'] is not None else '-'}% | "
                 f"{a['hollow']}/{a['ran']} | {a['confirmed']} | {a.get('confirm_rate', '-')} |")
    L.append("\n## Per-target detail\n")
    for a in per_tier:
        L.append(f"\n### Tier {a['tier']} — {a['desc']}")
        for r in [x for x in all_rows if x.get("_tier") == a["tier"]]:
            cov = r.get("coverage") or "-"
            hol = " HOLLOW" if r.get("hollow") else ""
            name = r.get("contract", r.get("id", "?"))
            L.append(f"- `{name}` [{r['vuln_type']}] -> **{r.get('verdict')}** "
                     f"cov={cov} attempts={r.get('attempts', '-')}{hol}"
                     + (f" — {r['hollow_reason']}" if r.get("hollow") else "")
                     + (f"  ({r.get('detail')})" if r.get("detail") else ""))
    open(out + ".md", "w").write("\n".join(L) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--manifest", default=DEFAULT_MANIFEST)
    ap.add_argument("--tiers", default="S,M,labeled,L",
                    help="comma list of tiers to run (default all)")
    ap.add_argument("--out", default=os.path.join(HERE, "benchmark", "scorecard"))
    ap.add_argument("--tag", default="", help="suffix for the scorecard filename")
    ap.add_argument("--model", default="gpt-4o")
    ap.add_argument("--max-repairs", type=int, default=3)
    ap.add_argument("--force", action="store_true", help="ignore the harness cache (regenerate)")
    ap.add_argument("--limit", type=int, help="cap targets per tier (quick runs)")
    ap.add_argument("--test-limit", type=int, default=20000, help="echidna test-limit (final coverage run)")
    ap.add_argument("--timeout", type=int, default=240, help="per-harness seconds (final run)")
    ap.add_argument("--rt-test-limit", type=int, default=3000, help="in-loop runtime-check test-limit")
    ap.add_argument("--rt-timeout", type=int, default=150)
    ap.add_argument("--cov-repair", action="store_true",
                    help="Track C: on a low-coverage STATIC_ONLY, feed the uncovered "
                         "functions back to the model and retry")
    ap.add_argument("--cov-threshold", type=int, default=50,
                    help="coverage %% below which --cov-repair triggers a retry")
    ap.add_argument("--clone-root", default="/tmp/mando_finding_repos")
    ap.add_argument("--clone-timeout", type=int, default=600)
    ap.add_argument("--build-timeout", type=int, default=900)
    ap.add_argument("--dry-run", action="store_true", help="list targets, no API / no fuzzing")
    args = ap.parse_args()

    man = json.load(open(args.manifest))
    repo_root = man["repo_root"]
    want = [x.strip() for x in args.tiers.split(",") if x.strip()]

    if args.dry_run:
        for name in want:
            tier = man["tiers"].get(name)
            if not tier:
                print(f"[skip] unknown tier {name}"); continue
            print(f"\n=== Tier {name} ({tier['mode']}) — {tier['desc']} ===")
            if tier["mode"] == "inline":
                for t in (tier["targets"][:args.limit] if args.limit else tier["targets"]):
                    exists = os.path.exists(os.path.join(repo_root, t["path"]))
                    print(f"  [{'ok ' if exists else 'MISS'}] {t['vuln_type']:26s} {t['path']}")
            else:
                fd = os.path.join(repo_root, tier["findings_dir"])
                sel = fuzz_finding.select_findings(fd, tier.get("one_per_repo", True),
                                                   None, tier.get("sample"), tier.get("seed", 1))
                for _, d, info in (sel[:args.limit] if args.limit else sel):
                    print(f"  clone {info['repo']:22s} {info['path']}")
        print("\n(--dry-run: no API calls, no fuzzing)")
        return

    if not os.environ.get("OPENAI_API_KEY"):
        sys.exit("OPENAI_API_KEY is not set. `export OPENAI_API_KEY=...` first.")
    os.makedirs(agent.GEN_DIR, exist_ok=True)

    per_tier, all_rows = [], []
    for name in want:
        tier = man["tiers"].get(name)
        if not tier:
            print(f"[skip] unknown tier {name}"); continue
        print(f"\n=== Tier {name} ({tier['mode']}) — {tier['desc']} ===")
        if tier["mode"] == "inline":
            tgts = tier["targets"][:args.limit] if args.limit else tier["targets"]
            rows = []
            for i, t in enumerate(tgts, 1):
                print(f"  [{i}/{len(tgts)}] {os.path.basename(t['path'])} [{t['vuln_type']}] ...",
                      flush=True)
                if not os.path.exists(os.path.join(repo_root, t["path"])):
                    print(f"  [MISS] {t['path']} — skipped"); continue
                r = eval_inline_target(t, repo_root, args.model, args)
                r["_tier"] = name
                rows.append(r)
                print(f"  [{r.get('verdict'):13s}] {r['contract']} [{r['vuln_type']}] "
                      f"cov={r.get('coverage') or '-'} hollow={r.get('hollow')}")
        else:
            rows = eval_project_findings(tier, repo_root, args.model, args)
            for r in rows:
                r["_tier"] = name
        all_rows += rows
        agg = summarize(name, tier["desc"], rows)
        per_tier.append(agg)
        print(f"  -> tier {name}: median_cov={agg['median_cov']}% "
              f"hollow={agg['hollow']}/{agg['ran']} confirmed={agg['confirmed']}"
              + (f" confirm-rate={agg['confirm_rate']}" if 'confirm_rate' in agg else ""))

    out = args.out + (f"_{args.tag}" if args.tag else "")
    write_scorecard(out, args.model, per_tier, all_rows)
    print("\n=== SCORECARD ===")
    for a in per_tier:
        print(f"  Tier {a['tier']:7s} n={a['n']:2d} compiled={a['compiled']}/{a['n']} "
              f"ran={a['ran']}/{a['n']} median_cov={a['median_cov']}% "
              f"hollow={a['hollow']}/{a['ran']} confirmed={a['confirmed']}"
              + (f" confirm-rate={a['confirm_rate']}" if 'confirm_rate' in a else ""))
    print(f"\nWrote {out}.json / {out}.md")


if __name__ == "__main__":
    main()
