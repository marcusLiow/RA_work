#!/usr/bin/env python3
"""diag_missed.py -- for every MISSED file (ran cleanly, oracle held) on annotated ground truth,
determine WHY: did the fuzzer actually REACH the annotated vulnerable line?

    annotated line COVERED  + oracle held -> the fuzzer stood on the bug and the oracle
                                             did not notice it       => PROPERTY problem
    annotated line NOT covered            -> the fuzzer never drove the contract into the
                                             vulnerable state        => REACHABILITY problem

Those two need completely different fixes (better oracle generation vs better harness setup),
so this decides where to spend effort.

Usage: python diag_missed.py <bench.json> [--out diag_missed.json]
"""
import argparse, glob, json, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import agent, run_echidna as _re  # noqa: E402

DATA = "/data/marcusliow/ge-sc-llm/experiments/ge-sc-data/source_code"


def annotated_lines(path):
    """Line numbers of the vulnerable code (the marker sits ON or just above it)."""
    out = []
    for i, l in enumerate(open(path, errors="ignore").read().splitlines(), 1):
        if "<yes> <report>" in l:
            out.append(i + 1)          # the code line the marker points at
    return out


def line_hits(corpus_dir, want_lines):
    """{line: hits} for the requested lines, from the newest covered.*.lcov."""
    lcovs = glob.glob(os.path.join(corpus_dir, "covered.*.lcov"))
    if not lcovs:
        return {}
    out = {}
    for ln in open(max(lcovs, key=os.path.getmtime)):
        m = re.match(r"DA:(\d+),(\d+)", ln.strip())
        if m:
            n, h = int(m.group(1)), int(m.group(2))
            if n in want_lines:
                out[n] = max(out.get(n, 0), h)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bench")
    ap.add_argument("--out", default=os.path.join(HERE, "diag_missed.json"))
    ap.add_argument("--test-limit", type=int, default=50000)
    ap.add_argument("--timeout", type=int, default=300)
    args = ap.parse_args()

    bench = json.load(open(args.bench))
    missed = [r for r in bench if r.get("echidna") == "STATIC_ONLY"]
    print(f"diagnosing {len(missed)} MISSED file(s) -- was the annotated bug line reached?\n")

    rows = []
    for i, r in enumerate(missed, 1):
        name, vuln = r["file"], r["type"]
        stem = name[:-4] if name.endswith(".sol") else name
        src = os.path.join(DATA, vuln, "source_files", name)
        gen = os.path.join(agent.GEN_DIR, f"{stem}__{vuln}_for_echidna.sol")
        want = annotated_lines(src)
        print(f"[{i}/{len(missed)}] {vuln:18} {name[:34]:34} line{want} ...", end=" ", flush=True)
        if not os.path.exists(gen) or not want:
            print("SKIP (no generated harness / no annotation)")
            rows.append({**r, "diag": "skip"}); continue

        m = re.search(r"pragma\s+solidity\s*([^;]+);", open(src, errors="ignore").read())
        solc_v = agent.ensure_solc(agent.pragma_to_solc(m.group(1).strip() if m else "0.4.25"))
        corpus = os.path.join("/tmp/diag_missed", re.sub(r"\W+", "_", f"{vuln}_{stem}"))
        os.makedirs(corpus, exist_ok=True)
        subprocess.run([_re.ECHIDNA, gen, "--contract", agent.HARNESS_NAME,
                        "--config", _re.COVERAGE_CONFIG, "--format", "text",
                        "--test-limit", str(args.test_limit), "--corpus-dir", corpus],
                       capture_output=True, text=True, timeout=args.timeout)
        hits = line_hits(corpus, set(want))
        reached = any(h > 0 for h in hits.values())
        hit_tot = _re.coverage_pct(corpus)
        diag = "PROPERTY (reached but oracle held)" if reached else "REACHABILITY (never executed)"
        print(f"{'REACHED ' if reached else 'NOT reached'}  cov={hit_tot[2]:.0f}%  -> {diag}")
        rows.append({**r, "annotated_lines": want, "line_hits": hits,
                     "reached": reached, "file_cov_pct": round(hit_tot[2], 1),
                     "diag": "property" if reached else "reachability"})
        json.dump(rows, open(args.out, "w"), indent=2)

    from collections import Counter
    c = Counter(x.get("diag") for x in rows)
    print(f"\n{'='*66}\n  WHY THE ORACLE MISSED ({len(rows)} files)\n{'='*66}")
    print(f"  PROPERTY problem  (bug line REACHED, oracle held)  : {c.get('property',0)}")
    print(f"  REACHABILITY prob (bug line never executed)        : {c.get('reachability',0)}")
    print(f"  skipped                                            : {c.get('skip',0)}")
    byt = Counter((x['type'], x.get('diag')) for x in rows if x.get('diag') in ('property', 'reachability'))
    print(f"\n  by bug type: {dict(byt)}")
    print(f"\n-> {args.out}")


if __name__ == "__main__":
    main()
