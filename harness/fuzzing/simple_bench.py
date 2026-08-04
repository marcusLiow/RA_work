#!/usr/bin/env python3
"""simple_bench.py -- run fuzz.py over the ge-sc-data "simple" (self-contained) contracts,
N files per bug type, and report per-type results.

These are mainnet-scraped single-file contracts, so fuzz.py takes its INLINE path
(ItyFuzz generic detectors + LLM-written Echidna oracle) -- a different code path from the
real-world/finding flow.

Two of the seven bug types (denial_of_service, front_running) have NO oracle strategy in
agent.STRATEGIES, so for those we omit --vuln-type and the agent tries every strategy
(~5x the LLM work, and low expected yield -- recorded as-is rather than skipped).

Usage: python simple_bench.py [--per-type 10] [--out simple_bench] [--budget 60]
"""
import argparse, glob, json, os, re, subprocess, sys, time
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config  # noqa: E402  (external paths)
import fuzz          # noqa: E402  (detect_sol for the free pre-flight)
import agent         # noqa: E402  (STRATEGIES -> which types have an oracle)

PY = sys.executable
DATA = config.DATA_DIR
TYPES = ["access_control", "arithmetic", "reentrancy", "time_manipulation",
         "unchecked_low_level_calls", "denial_of_service", "front_running"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-type", type=int, default=10,
                    help="files per bug type; <=0 means ALL matching")
    ap.add_argument("--annotated-only", action="store_true",
                    help="only SmartBugs-curated files carrying a line-level\n                          `// <yes> <report> X` ground-truth marker (a REAL verified bug)")
    ap.add_argument("--out", default=os.path.join(HERE, "simple_bench"))
    ap.add_argument("--budget", type=int, default=60, help="ItyFuzz seconds per file")
    ap.add_argument("--timeout", type=int, default=900, help="hard cap per file")
    ap.add_argument("--types", help="comma-separated subset of bug types")
    ap.add_argument("--model", default="gpt-4o",
                    help="oracle-generation model, passed through to fuzz.py (e.g. "
                         "claude-sonnet-5 with OPENAI_BASE_URL pointed at Anthropic)")
    ap.add_argument("--seed", type=int, help="RANDOM sample with this seed instead of the first N "
                                             "(the first-N order is alphabetical by address = biased)")
    args = ap.parse_args()

    types = args.types.split(",") if args.types else TYPES
    scratch = os.path.join(os.environ.get("TMPDIR", "/tmp"), "simple_bench")
    os.makedirs(scratch, exist_ok=True)
    have_strategy = set(agent.STRATEGIES)

    rows, t0 = [], time.time()
    for t in types:
        pool = sorted(glob.glob(os.path.join(DATA, t, "source_files", "*.sol")))
        if args.annotated_only:
            # SmartBugs-curated files carry a line-level ground-truth marker on the vulnerable
            # line. Everything else in this corpus is only STATIC-ANALYSER labelled (folder name),
            # i.e. an unverified claim -- scoring against those measures agreement with a static
            # tool, not correctness.
            pool = [f for f in pool
                    if "<yes> <report>" in open(f, errors="ignore").read()]
        if args.seed is not None:
            import random, zlib
            # NOTE: must NOT use hash(t) -- Python randomises str hashing per process
            # (PYTHONHASHSEED), so the "same" --seed produced a DIFFERENT sample on every run
            # and silently invalidated before/after comparisons. crc32 is stable across processes.
            random.Random(args.seed + zlib.crc32(t.encode())).shuffle(pool)
        files = pool if args.per_type <= 0 else pool[:args.per_type]
        tag = "" if t in have_strategy else "  [NO STRATEGY -> all-strategies mode]"
        print(f"\n{'='*70}\n### {t}  ({len(files)} files){tag}\n{'='*70}", flush=True)
        for i, f in enumerate(files, 1):
            name = os.path.basename(f)
            # free pre-flight: fuzz.py would refuse a non-self-contained file anyway
            kind, detail = fuzz.detect_sol(f)
            row = {"type": t, "file": name, "detect": kind}
            # Lever 2: is this bug dynamically detectable AT ALL? Several curated files
            # illustrate a pattern but are not exploitable/observable in isolation -- counting
            # those as pipeline failures is wrong (see agent.exploitability_check).
            ex, why = agent.exploitability_check(open(f, errors="ignore").read(), t)
            row["exploitable"] = ex
            if ex != "ok":
                row["exploit_reason"] = why
            if kind != "SELF_CONTAINED":
                row.update(verdict="NOT_FUZZABLE", detail=detail[:120], secs=0)
                rows.append(row)
                print(f"  [{i}/{len(files)}] {name[:24]} -> {kind} (skipped)", flush=True)
                json.dump(rows, open(args.out + ".json", "w"), indent=2)
                continue
            rep = os.path.join(scratch, re.sub(r"\W+", "_", t + "_" + name) + ".json")
            for p in (rep,):
                try:
                    os.remove(p)
                except OSError:
                    pass
            cmd = [PY, os.path.join(HERE, "fuzz.py"), f, "--budget", str(args.budget),
                   "--report", rep, "--model", args.model]
            if t in have_strategy:
                cmd += ["--vuln-type", t]
            s = time.time()
            try:
                subprocess.run(cmd, capture_output=True, text=True, timeout=args.timeout)
            except subprocess.TimeoutExpired:
                row.update(verdict="BENCH_TIMEOUT", detail=f">{args.timeout}s",
                           secs=args.timeout)
                rows.append(row); json.dump(rows, open(args.out + ".json", "w"), indent=2)
                print(f"  [{i}/{len(files)}] {name[:24]} -> TIMEOUT", flush=True)
                continue
            secs = round(time.time() - s)
            try:
                r = json.load(open(rep))
                row.update(ityfuzz=r.get("ityfuzz"), echidna=r.get("echidna"),
                           echidna_vuln=r.get("echidna_vuln"),
                           detectors=r.get("ityfuzz_detectors") or [],
                           bug_found=bool(r.get("bug_found")),
                           verdict=("BUG_FOUND" if r.get("bug_found") else "NO_BUG"), secs=secs)
                # Forward-compatible passthrough. This used to be a hand-written
                # whitelist, so every field fuzz.py learned to emit was silently
                # dropped here -- confirmed_class, class_matches_label,
                # stages_failed and complete were all invisible in benchmark
                # output despite being written by the stage below. Copy anything
                # the report carries that we have not already mapped, rather than
                # re-listing fields each time one is added.
                _mapped = {"ityfuzz", "echidna", "echidna_vuln",
                           "ityfuzz_detectors", "bug_found", "target", "mode"}
                for _k, _v in r.items():
                    if _k not in _mapped and _k not in row:
                        row[_k] = _v
            except Exception as e:
                row.update(verdict="NO_REPORT", detail=str(e)[:80], secs=secs)
            rows.append(row)
            json.dump(rows, open(args.out + ".json", "w"), indent=2)
            if row.get("stages_failed"):
                row["verdict"] = "INCOMPLETE"      # not a clean negative (Phase 1c)
            mark = ("BUG" if row.get("bug_found")
                    else ("!!" if row.get("stages_failed") else "  -"))
            print(f"  [{i}/{len(files)}] {name[:24]} {mark}  ity={row.get('ityfuzz')} "
                  f"ech={row.get('echidna')} ({secs}s)", flush=True)

    # ---------------- report ----------------
    print(f"\n\n{'='*74}\n  SIMPLE-CONTRACT BENCH  ({round((time.time()-t0)/60)} min, "
          f"{len(rows)} files)\n{'='*74}")
    hdr = f"{'bug type':26} {'files':>5} {'fuzzable':>8} {'BUG':>4} {'ity BUG':>8} {'ech CONF':>8}"
    print(hdr); print("-" * len(hdr))
    by = defaultdict(list)
    for r in rows:
        by[r["type"]].append(r)
    for t in types:
        rs = by.get(t, [])
        fz = [r for r in rs if r["detect"] == "SELF_CONTAINED"]
        print(f"{t:26} {len(rs):5d} {len(fz):8d} "
              f"{sum(1 for r in rs if r.get('bug_found')):4d} "
              f"{sum(1 for r in rs if r.get('ityfuzz')=='BUG_FOUND'):8d} "
              f"{sum(1 for r in rs if r.get('echidna')=='CONFIRMED'):8d}"
              + ("" if t in have_strategy else "   [no strategy]"))
    print("-" * len(hdr))
    fz_all = [r for r in rows if r["detect"] == "SELF_CONTAINED"]
    print(f"{'TOTAL':26} {len(rows):5d} {len(fz_all):8d} "
          f"{sum(1 for r in rows if r.get('bug_found')):4d}")
    print(f"\ndetect breakdown : {dict(Counter(r['detect'] for r in rows))}")
    print(f"echidna verdicts : {dict(Counter(r.get('echidna') for r in fz_all))}")
    print(f"ityfuzz verdicts : {dict(Counter(r.get('ityfuzz') for r in fz_all))}")
    dets = Counter(d for r in rows for d in (r.get("detectors") or []))
    if dets:
        print(f"ityfuzz detectors: {dict(dets)}")
    print(f"\n-> {args.out}.json")


if __name__ == "__main__":
    main()
