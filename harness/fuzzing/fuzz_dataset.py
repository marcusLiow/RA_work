#!/usr/bin/env python3
"""
fuzz_dataset.py -- location-driven entry point for the Echidna fuzzing component.

Point it at a .sol file or a folder of contracts and it runs the whole fuzzing
component end-to-end, reusing the existing modular pieces (NO new fuzzing logic,
NO MANDO dependency):

  Stage 2  generate test case   -> agent.generate_one    (bug-aware harness + repair)
  Stage 3  run with test cases  -> run_echidna.run_one    (Echidna fuzz)
  Stage 4  validate the run      -> verdict + soundness gate (computed inside agent)

The vulnerability type for each contract comes from the INPUT (not a detector),
chosen with exactly one of:
  --bug <type>       force one bug type for every contract
  --by-folder        infer the bug from the path (labeled trees, e.g. ge-sc-data:
                     <bug>/source_files/<contract>.sol)
  --labels <file>    JSON mapping {contract_filename: bug_type}  (or a list of
                     {"contract":..., "vuln_type":...})
  --all-strategies   (default) try every supported strategy on every contract

Run a new dataset by changing only the input path:
  python fuzz_dataset.py /path/to/dataset/ --all-strategies
  python fuzz_dataset.py /path/to/labeled_tree/ --by-folder
"""
import argparse
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import agent          # noqa: E402  (same-dir engine)
import run_echidna    # noqa: E402

SUPPORTED = sorted(agent.STRATEGIES)            # the bug types we can harness
_PRAGMA_RE = re.compile(r"pragma\s+solidity\s+([^;]+);")
_VLINES_RE = re.compile(r"@vulnerable_at_lines:\s*([0-9,\s]+)")


def detect_pragma(src):
    m = _PRAGMA_RE.search(src)
    return m.group(1).strip() if m else "^0.4.25"


def candidate_lines(src):
    m = _VLINES_RE.search(src)
    return [int(x) for x in re.findall(r"\d+", m.group(1))] if m else []


def discover(input_path):
    """A .sol file, or every .sol under a directory (recursive)."""
    if os.path.isfile(input_path):
        return [input_path] if input_path.endswith(".sol") else []
    out = []
    for root, _, files in os.walk(input_path):
        out += [os.path.join(root, f) for f in sorted(files) if f.endswith(".sol")]
    return sorted(out)


def bug_for_path(path):
    """--by-folder: nearest ancestor directory whose name is a supported bug."""
    parts = os.path.normpath(path).split(os.sep)
    for p in reversed(parts[:-1]):
        if p in SUPPORTED:
            return p
    return None


def resolve_bugs(path, args, labels):
    """Which bug type(s) to test this contract for, per the chosen mode."""
    if args.bug:
        return [args.bug]
    if args.labels:
        b = labels.get(os.path.basename(path))
        return [b] if b else []
    if args.by_folder:
        b = bug_for_path(path)
        return [b] if b else []
    return SUPPORTED                              # all-strategies (default)


def build_targets(files, args, labels):
    targets = []
    for path in files:
        # LEAK B: candidate_lines() parses `@vulnerable_at_lines`, which is the
        # dataset's GROUND-TRUTH annotation -- and the prompt then presents it as
        # "Static analyzer's suspected vulnerable lines". That is the answer key
        # wearing a static-analyser label. Strip before deriving anything from the
        # source, so candidate_lines comes back empty unless a real predictor
        # supplies it (fuzz_finding.py passes the finding's referenced_lines; a
        # MANDO-driven run should pass MANDO's predicted lines).
        src = agent.strip_ground_truth(open(path).read())
        base = {"contract": os.path.basename(path), "source_path": path,
                "pragma": detect_pragma(src), "candidate_lines": candidate_lines(src)}
        bugs = resolve_bugs(path, args, labels)
        if not bugs:
            print(f"  [skip] {base['contract']}: no bug type resolved")
            continue
        for b in bugs:
            t = dict(base)
            t["vuln_type"] = b
            targets.append(t)
    return targets


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", help="a .sol file or a directory of .sol files")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--bug", choices=SUPPORTED, help="force one bug type for all")
    mode.add_argument("--by-folder", action="store_true",
                      help="infer bug from the path (labeled tree, e.g. ge-sc-data)")
    mode.add_argument("--labels", help="JSON file: {contract_filename: bug_type}")
    mode.add_argument("--all-strategies", action="store_true",
                      help="(default) try every supported strategy per contract")
    ap.add_argument("--out", help="report path prefix (default <input>_fuzz_report)")
    ap.add_argument("--model", default="gpt-4o")
    ap.add_argument("--max-repairs", type=int, default=3)
    ap.add_argument("--force", action="store_true", help="ignore the harness cache")
    ap.add_argument("--test-limit", type=int, default=50000,
                    help="echidna test-limit for the final fuzz")
    ap.add_argument("--rt-test-limit", type=int, default=5000,
                    help="echidna test-limit for the in-loop runtime check")
    ap.add_argument("--rt-timeout", type=int, default=180)
    ap.add_argument("--timeout", type=int, default=600,
                    help="per-harness seconds for the final fuzz")
    ap.add_argument("--config", default=run_echidna.DEFAULT_CONFIG,
                    help="echidna config yaml (portability knob)")
    ap.add_argument("--limit", type=int, help="process at most N (contract,bug) targets")
    ap.add_argument("--dry-run", action="store_true",
                    help="resolve + print targets and exit (no API, no fuzzing)")
    ap.add_argument("--coverage", action="store_true",
                    help="also measure code coverage (adds a coverage %% per verdict)")
    args = ap.parse_args()

    labels = {}
    if args.labels:
        raw = json.load(open(args.labels))
        labels = (raw if isinstance(raw, dict)
                  else {d["contract"]: d["vuln_type"] for d in raw})

    files = discover(args.input)
    if not files:
        sys.exit(f"No .sol files found at {args.input}")
    targets = build_targets(files, args, labels)
    if args.limit:
        targets = targets[:args.limit]
    if not targets:
        sys.exit("No targets resolved (check your --bug/--by-folder/--labels mode).")

    mode_name = ("bug=" + args.bug if args.bug else "labels" if args.labels
                 else "by-folder" if args.by_folder else "all-strategies")
    print(f"{len(files)} contract(s) -> {len(targets)} (contract,bug) target(s) "
          f"[mode: {mode_name}]")

    if args.dry_run:
        print("\n--dry-run: targets that WOULD be fuzzed --")
        for t in targets:
            print(f"  {t['vuln_type']:26s} {t['contract']:30s} "
                  f"pragma={t['pragma']:10s} lines={t['candidate_lines']}")
        print(f"\n(no API calls made; {len(targets)} gpt-4o generations would run)")
        return

    if not os.environ.get("OPENAI_API_KEY"):
        sys.exit("OPENAI_API_KEY is not set. `export OPENAI_API_KEY=...` first.")
    os.makedirs(agent.GEN_DIR, exist_ok=True)
    print(f"Generating + fuzzing with {args.model} "
          f"(final test-limit {args.test_limit})\n")

    rows = []
    for i, t in enumerate(targets, 1):
        print(f"[{i}/{len(targets)}] {t['contract']} [{t['vuln_type']}] ...", flush=True)
        meta = agent.generate_one(t, args.model, args.max_repairs, args.force,
                                  True, args.rt_test_limit, args.rt_timeout)
        row = {"contract": t["contract"], "vuln_type": t["vuln_type"],
               "compiled": bool(meta.get("compiled")),
               "soundness": meta.get("soundness", "-"),
               "attempts": meta.get("attempts")}
        if not meta.get("compiled"):
            row["verdict"] = "HARNESS_FAILED"
            row["detail"] = (meta.get("last_error") or "")[:200]
        else:
            cfg, corp = args.config, None
            if args.coverage:
                cfg = run_echidna.COVERAGE_CONFIG
                stem = t["contract"][:-4] if t["contract"].endswith(".sol") else t["contract"]
                corp = os.path.join(HERE, "coverage", f"{stem}__{t['vuln_type']}")
                shutil.rmtree(corp, ignore_errors=True)
            verdict, detail, _ = run_echidna.run_one(
                meta, cfg, args.test_limit, args.timeout, corpus_dir=corp)
            # Respect the soundness gate: a CONFIRMED that the gate already flagged
            # as unsound (the oracle fires on a SAFE twin too = false positive) must
            # NOT be resurrected by this higher-limit re-fuzz.
            if verdict == "CONFIRMED" and meta.get("soundness") == "unsound":
                verdict = "STATIC_ONLY"
                detail = ("soundness gate: oracle also fires on a safe twin "
                          "(false positive) -> downgraded")
            row["verdict"] = verdict
            row["detail"] = detail
            if corp:
                hit, tot, pct = run_echidna.coverage_pct(corp)
                row["coverage"] = f"{pct:.0f}% ({hit}/{tot})"
        rows.append(row)
        cov = f"  cov={row['coverage']}" if row.get("coverage") else ""
        print(f"  {row['verdict']:14s} {row['contract']} [{row['vuln_type']}]{cov}")

    out = args.out or (os.path.normpath(args.input).rstrip(os.sep) + "_fuzz_report")
    _write(rows, out, mode_name)
    _summary(rows)
    print(f"\nReport: {out}.json / {out}.md")


def _write(rows, out, mode_name):
    json.dump(rows, open(out + ".json", "w"), indent=2)
    icon = {"CONFIRMED": "[CONFIRMED] ", "STATIC_ONLY": "[STATIC_ONLY]",
            "TIMEOUT": "[TIMEOUT]   ", "ERROR": "[ERROR]     ",
            "HARNESS_FAILED": "[FAILED]    "}
    lines = [f"# Echidna fuzzing report (mode: {mode_name})\n"]
    for r in sorted(rows, key=lambda x: (x["verdict"], x["contract"])):
        cov = f", cov: {r['coverage']}" if r.get("coverage") else ""
        lines.append(f"- {icon.get(r['verdict'], r['verdict'])} "
                     f"`{r['contract']}` [{r['vuln_type']}] "
                     f"(sound: {r['soundness']}, attempts: {r['attempts']}{cov}) "
                     f"-- {r.get('detail', '')}")
    open(out + ".md", "w").write("\n".join(lines) + "\n")


def _summary(rows):
    n = len(rows)
    comp = sum(1 for r in rows if r["compiled"])
    ran = sum(1 for r in rows if r["verdict"] in ("CONFIRMED", "STATIC_ONLY"))
    conf = sum(1 for r in rows if r["verdict"] == "CONFIRMED")
    print("\n=== summary ===")
    print(f"targets             : {n}")
    print(f"compile-success     : {comp}/{n}")
    print(f"ran (not failed)    : {ran}/{n}")
    print(f"CONFIRMED           : {conf}")
    pcts = [float(re.match(r"([\d.]+)%", r["coverage"]).group(1))
            for r in rows if r.get("coverage") and re.match(r"([\d.]+)%", r["coverage"])]
    if pcts:
        print(f"avg coverage        : {sum(pcts)/len(pcts):.0f}%  (over {len(pcts)} runs)")


if __name__ == "__main__":
    main()
