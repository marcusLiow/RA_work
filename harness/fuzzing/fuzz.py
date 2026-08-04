#!/usr/bin/env python3
"""
fuzz.py  --  THE single entry point for the fuzzing pipeline.

Drop a target; fuzz.py works out what it is and runs the right flow, then prints ONE
merged verdict. You don't have to know "inline vs real-world" -- the compiler decides.

    python fuzz.py Contract.sol                 # self-contained -> inline (ItyFuzz + Echidna)
    python fuzz.py 64840_PerpManager.json       # audit finding -> real-world (Foundry + ItyFuzz + Echidna)

ROUTING
    *.json  -> REAL-WORLD: clone the repo from the finding's source_url, reuse the repo's
               own setUp() to deploy, then:
                 [1] Foundry deploy-check (--floor, free)
                 [2] ORACLE PATH -- fuzz_foundry.py: repo-mined role map + setup idioms,
                     plan-first generation, best-of-N, and the NEGATIVE CONTROL that certifies
                     soundness. This is the ONLY step that can confirm the finding's own bug.
                 [3] ItyFuzz (deep reach: coverage evidence + generic detectors)
                 [4] Echidna foundry-mode (measures hevm setUp compatibility)
               A confirmation is reported as sound ONLY if the negative control verified it.
    *.sol   -> try to COMPILE it standalone:
                 compiles         -> SELF-CONTAINED  -> inline flow (ItyFuzz + Echidna)
                 missing imports  -> NOT self-contained: it can't be fuzzed from the file
                                     alone (its dependencies aren't here). Pass the finding
                                     JSON (which has the repo URL) to run the real-world flow.

The engines live in their own modules (run_ityfuzz_inline, fuzz_dataset, fuzz_foundry,
run_ityfuzz, run_echidna_foundry). This file only ROUTES and MERGES -- no fuzzing logic.
"""
import argparse
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config  # noqa: E402  (external paths)
for _p in (os.path.expanduser("~/.ityfuzz/bin"), os.path.expanduser("~/.foundry/bin"),
           os.path.dirname(sys.executable)):
    if os.path.isdir(_p) and _p not in os.environ.get("PATH", "").split(os.pathsep):
        os.environ["PATH"] = _p + os.pathsep + os.environ["PATH"]

import run_ityfuzz_inline as ity_inline   # noqa: E402  (reuse its solc picker)

PY = sys.executable
SCRATCH = os.path.join(os.environ.get("TMPDIR", "/tmp"), "fuzz_py_run")
CLONE_ROOT = config.CLONE_ROOT


# --------------------------------------------------------------------------- helpers
def _read_report(out_stem):
    try:
        return json.load(open(out_stem + ".json"))
    except Exception:
        return []


def _fresh(stem):
    """Delete any stale <stem>.json before a subprocess writes it. If that subprocess
    then fails to produce a report (no source_url, clone/build fail, timeout), there is
    NO leftover file -- so a previous finding's result can never be read as this one's."""
    try:
        os.remove(stem + ".json")
    except OSError:
        pass
    return stem


def _run(cmd):
    """Run an engine script, streaming its output; return returncode."""
    return subprocess.run(cmd).returncode


# --------------------------------------------------------------------------- detection
def detect_sol(path):
    """Classify a .sol: SELF_CONTAINED | NEEDS_REPO | BAD_SOLC | COMPILE_ERROR (+ detail).

    Check IMPORTS first (version-independent): an extracted real-world file always has
    imports whose files aren't here -> NEEDS_REPO. Only a file whose imports all resolve
    locally (or has none) is compiled to confirm SELF_CONTAINED -- this avoids
    misreading a compiler-version mismatch as a 'broken contract'."""
    src = open(path, errors="ignore").read()
    d = os.path.dirname(path)
    unresolved = []
    for imp in re.findall(r'^\s*import\s+[^;]+;', src, re.M):
        m = re.search(r'["\']([^"\']+)["\']', imp)
        if not m:
            continue
        p = m.group(1)
        if p.startswith("."):                       # relative sibling: resolvable iff present
            if not os.path.exists(os.path.normpath(os.path.join(d, p))):
                unresolved.append(p)
        else:                                        # package import (@openzeppelin/, forge-std/...)
            unresolved.append(p)
    if unresolved:
        return "NEEDS_REPO", "unresolved imports: " + ", ".join(dict.fromkeys(unresolved))[:160]

    # no imports (or all resolve locally) -> confirm it actually compiles
    ver = ity_inline.pick_solc(src)
    env = dict(os.environ, SOLC_VERSION=ver)
    try:
        r = subprocess.run(["solc", "--bin", path], capture_output=True, text=True,
                           env=env, timeout=90)
    except FileNotFoundError:
        return "BAD_SOLC", "solc not found on PATH"
    if r.returncode == 0:
        return "SELF_CONTAINED", f"compiles standalone (solc {ver})"
    err = (r.stderr or r.stdout or "")
    low = err.lower()
    if ("not installed" in low or "you can install" in low or "no version" in low
            or "different compiler version" in low):
        return "BAD_SOLC", f"needs a solc this box lacks (wants ~{ver}): {err.strip()[-100:]}"
    return "COMPILE_ERROR", err.strip()[-180:]


# --------------------------------------------------------------------------- inline flow
def _best_echidna(rows):
    """From fuzz_dataset's per-strategy rows, pick the strongest verdict."""
    if not rows:
        return None
    order = {"CONFIRMED": 3, "STATIC_ONLY": 2}
    return max(rows, key=lambda r: order.get(r.get("verdict"), 1))


# --------------------------------------------------------------------------- bug class
# ItyFuzz reports its own detector names; the corpus uses SmartBugs class names.
# This mapping is APPROXIMATE and deliberately conservative: anything not listed
# yields None, which is reported as "unknown" rather than silently assumed to match.
_DETECTOR_CLASS = {
    "reentrancy": "reentrancy",
    "selfdestruct": "access_control",     # unprotected selfdestruct is an access-control bug
    "arbitrary_call": "access_control",
    "integer_overflow": "arithmetic",
}


def _confirmed_class(ity_rec, ech_rec):
    """Which bug class actually fired, as opposed to which one was claimed.

    Motivation: in the seven-type benchmark ItyFuzz fired three times and every
    time it was its *reentrancy* detector -- on a time_manipulation contract and
    two denial_of_service contracts, neither of which it can detect at all. A
    confirmation that reports only "a bug was found" is indistinguishable from one
    that found the bug on the label, so every per-class figure was an upper bound.
    """
    if ech_rec and ech_rec.get("verdict") == "CONFIRMED" and ech_rec.get("vuln_type"):
        return ech_rec["vuln_type"], "echidna-oracle"
    for d in (ity_rec.get("detectors") or []):
        cls = _DETECTOR_CLASS.get(d.strip().lower().replace(" ", "_"))
        if cls:
            return cls, f"ityfuzz-detector:{d}"
    if ity_rec.get("verdict") == "BUG_FOUND":
        dets = ",".join(ity_rec.get("detectors") or []) or "unnamed"
        return None, f"ityfuzz-detector:{dets}(unmapped)"
    return None, None


def run_inline(path, args):
    name = os.path.basename(path)
    print(f"\n=== INLINE flow: {name} (self-contained) ===")

    # 1) ItyFuzz -- free, no oracle, no API
    print("[1/2] ItyFuzz  (generic detectors, free) ...", flush=True)
    ity_stem = _fresh(os.path.join(SCRATCH, "ity"))
    stages_failed = []
    if _run([PY, os.path.join(HERE, "run_ityfuzz_inline.py"), "--contract", path,
             "--vuln-type", args.vuln_type or "?", "--budget", str(args.budget),
             "--out", ity_stem]) != 0:
        stages_failed.append("ityfuzz")
    ity = _read_report(ity_stem)
    ity_rec = ity[0] if ity else {}

    # 2) Echidna -- tailored LLM oracle (needs the API)
    ech_rec = None
    if args.no_echidna:
        print("[2/2] Echidna  skipped (--no-echidna)")
    elif not os.environ.get("OPENAI_API_KEY"):
        print("[2/2] Echidna  skipped (OPENAI_API_KEY not set)")
    else:
        print("[2/2] Echidna  (LLM tailored oracle) ...", flush=True)
        ech_stem = _fresh(os.path.join(SCRATCH, "ech"))
        cmd = [PY, os.path.join(HERE, "fuzz_dataset.py"), path, "--out", ech_stem,
               "--model", args.model]          # was missing: inline silently used gpt-4o
        cmd += (["--bug", args.vuln_type] if args.vuln_type else ["--all-strategies"])
        if args.coverage:
            cmd += ["--coverage"]
        if _run(cmd) != 0:
            stages_failed.append("echidna")
        ech_rec = _best_echidna(_read_report(ech_stem))

    _verdict_inline(name, ity_rec, ech_rec, stages_failed)

    if args.report:
        _cc, _by = _confirmed_class(ity_rec, ech_rec)
        rec = {
            "target": name, "mode": "inline",
            "ityfuzz": ity_rec.get("verdict"),
            "ityfuzz_detectors": ity_rec.get("detectors", []),
            "echidna": (ech_rec or {}).get("verdict"),
            "echidna_vuln": (ech_rec or {}).get("vuln_type"),
            "coverage": (ech_rec or {}).get("coverage"),
            "bug_found": (ity_rec.get("verdict") == "BUG_FOUND"
                         or (ech_rec or {}).get("verdict") == "CONFIRMED"),
            # 1b -- WHICH class fired, not merely that something did
            "confirmed_class": _cc,
            "confirmed_by": _by,
            "claimed_class": args.vuln_type,
            "class_matches_label": (None if (_cc is None or not args.vuln_type)
                                    else _cc == args.vuln_type),
            # 1c -- a crashed stage must not read as a clean negative
            "stages_failed": stages_failed,
            "complete": not stages_failed,
        }
        json.dump(rec, open(args.report, "w"), indent=2)


def _verdict_inline(name, ity_rec, ech_rec, stages_failed=()):
    ity_v = ity_rec.get("verdict", "—")
    ity_extra = (" [" + ",".join(ity_rec.get("detectors", [])) + "]") if ity_rec.get("detectors") else ""
    ech_v = ech_rec.get("verdict", "— (not run)") if ech_rec else "— (not run)"
    ech_extra = f" ({ech_rec.get('vuln_type')})" if ech_rec and ech_rec.get("verdict") == "CONFIRMED" else ""
    ech_cov = f"  cov={ech_rec.get('coverage')}" if ech_rec and ech_rec.get("coverage") else ""

    found_by = []
    if ity_v == "BUG_FOUND":
        found_by.append("ItyFuzz")
    if ech_v == "CONFIRMED":
        found_by.append("Echidna")

    print(f"\n{'='*52}\n  RESULT: {name}\n{'-'*52}")
    print(f"  ItyFuzz : {ity_v}{ity_extra}")
    print(f"  Echidna : {ech_v}{ech_extra}{ech_cov}")
    cc, by = _confirmed_class(ity_rec, ech_rec)
    print(f"{'-'*52}")
    if stages_failed:
        # A stage that died must never be reported as "ran and found nothing".
        # This has misled three times, once printing BUG FOUND while the
        # generation stage was returning HTTP 404.
        print(f"  STAGE FAILED : {', '.join(stages_failed)} exited non-zero")
    if found_by:
        cls = f"  [{cc}]" if cc else "  [class unknown]"
        print(f"  VERDICT : BUG FOUND  (by {' + '.join(found_by)}){cls}")
        if by:
            print(f"            confirmed by: {by}")
    elif stages_failed:
        print(f"  VERDICT : INCOMPLETE - a stage crashed; this is NOT a clean negative")
    else:
        print(f"  VERDICT : - fuzzed, no bug confirmed "
              f"(ItyFuzz saw no generic bug; Echidna's oracle held/failed)")
    print("="*52)


# --------------------------------------------------------------------------- real-world flow
def run_realworld(json_path, args):
    fid = os.path.basename(json_path)
    print(f"\n=== REAL-WORLD flow: {fid} ===")

    # 1) deploy check (free, no API)
    print("[1/3] Foundry deploy check (--floor) ...", flush=True)
    fl_stem = _fresh(os.path.join(SCRATCH, "floor"))
    _run([PY, os.path.join(HERE, "fuzz_foundry.py"), "--finding-file", json_path,
          "--floor", "--clone-root", args.clone_root, "--out", fl_stem])
    fl = _read_report(fl_stem)
    flrec = fl[0] if fl else {}
    if flrec.get("verdict") != "BASE_DEPLOYS":
        print(f"\n{'='*52}\n  RESULT: {fid}\n{'-'*52}")
        if not fl:
            # NO report at all: the deploy check never ran (no source_url, clone/build failed).
            # Distinct from BASE_FAIL, which means it ran and the setUp() did not stand up.
            print("  Deploy check produced NO result -- could not locate/clone the repo.")
            print("  (finding has no source_url, or the clone/build failed; see the log above.)")
        else:
            print(f"  Does NOT deploy: {flrec.get('verdict', 'FAILED')} "
                  f"({flrec.get('detail', '')[:60]})")
        print("  Nothing to fuzz -- stopping. (See RESULTS_trackB.md for why ~60% stop here.)")
        print("="*52)
        return
    print("  -> deploys ✅  running the oracle path + both real-world engines.")

    # 2) THE ORACLE PATH -- the only step that can confirm THIS finding's bug.
    # fuzz_foundry.py WITHOUT --floor: repo-mined role map + setup idioms (lever 1), plan-first
    # generation (lever 2), best-of-N, and the NEGATIVE CONTROL that certifies soundness.
    # (ItyFuzz ships only generic detectors; run_echidna_foundry writes an always-true placeholder
    # property -- neither can confirm a custom protocol bug, so neither may be the only step run.)
    orc_rec = {}
    if args.no_oracle:
        print("[2/4] Oracle path SKIPPED (--no-oracle) -- no confirmation is possible.", flush=True)
    else:
        print(f"[2/4] Oracle path  (levers + best-of-{args.best_of} + negative control) ...",
              flush=True)
        orc_stem = _fresh(os.path.join(SCRATCH, "rw_oracle"))
        cmd = [PY, os.path.join(HERE, "fuzz_foundry.py"), "--finding-file", json_path,
               "--best-of", str(args.best_of), "--model", args.model,
               "--clone-root", args.clone_root, "--out", orc_stem]
        if args.no_rag:
            cmd.append("--no-rag")
        if args.no_plan:
            cmd.append("--no-plan")
        _run(cmd)
        orc_rec = (_read_report(orc_stem) or [{}])[0]

    # 3) ItyFuzz setup mode (deep reach -- coverage evidence, generic detectors)
    print("[3/4] ItyFuzz  (setup mode, deep) ...", flush=True)
    ity_stem = _fresh(os.path.join(SCRATCH, "rw_ity"))
    _run([PY, os.path.join(HERE, "run_ityfuzz.py"), "--finding-file", json_path,
          "--budget", str(args.rw_budget), "--clone-root", args.clone_root, "--out", ity_stem])
    ity_rec = (_read_report(ity_stem) or [{}])[0]

    # 4) Echidna foundry-mode (measures whether hevm can run this setUp)
    print("[4/4] Echidna  (foundry-mode: can hevm run this setUp?) ...", flush=True)
    ech_stem = _fresh(os.path.join(SCRATCH, "rw_ech"))
    _run([PY, os.path.join(HERE, "run_echidna_foundry.py"), "--finding-file", json_path,
          "--clone-root", args.clone_root, "--out", ech_stem])
    ech_rec = (_read_report(ech_stem) or [{}])[0]

    _verdict_realworld(fid, orc_rec, ity_rec, ech_rec, args)


def _neg_control_tag(detail):
    """Pull the negative-control outcome out of fuzz_foundry's detail string."""
    if "neg-control:" not in (detail or ""):
        return ""
    return detail.split("neg-control:", 1)[1].strip()


def _verdict_realworld(fid, orc_rec, ity_rec, ech_rec, args=None):
    orc_v = orc_rec.get("verdict", "— (skipped)")
    neg = _neg_control_tag(orc_rec.get("detail", ""))
    ity_v = ity_rec.get("verdict", "—")
    ity_cov = f"  cov={ity_rec.get('target_cov')}%" if ity_rec.get("target_cov") is not None else ""
    ech_v = ech_rec.get("verdict", "—")

    print(f"\n{'='*58}\n  RESULT: {fid}\n{'-'*58}")
    print(f"  Deployed    : ✅")
    print(f"  ORACLE      : {orc_v}" + (f"   [neg-control: {neg}]" if neg else ""))
    print(f"  ItyFuzz     : {ity_v}{ity_cov}")
    print(f"  Echidna     : {ech_v}   (hevm setUp compatibility)")
    print(f"{'-'*58}")

    # The ONLY trustworthy confirmation is an oracle CONFIRMED that the negative control verified.
    if orc_v == "CONFIRMED" and neg.startswith("VERIFIED"):
        print("  VERDICT     : ✅ BUG CONFIRMED -- negative-control VERIFIED sound")
    elif orc_v == "CONFIRMED":
        print("  VERDICT     : ⚠️  BUG REPRODUCED but NOT verified sound")
        print(f"                (negative control inconclusive: {neg or 'n/a'})")
        print("                Treat as a lead, not proof -- needs human review.")
    elif ity_v == "BUG_FOUND" or ech_v == "BUG_FOUND":
        print("  VERDICT     : ⚠️  a GENERIC detector fired (not the audit finding's bug)")
    elif orc_v == "DEPLOYED_NO_ORACLE":
        print("  VERDICT     : deployed + fuzzed; could not express this bug as an oracle")
    else:
        print("  VERDICT     : deployed + fuzzed, no bug confirmed")
    print("="*58)


# --------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", help="a .sol file (inline) or a finding .json (real-world)")
    ap.add_argument("--vuln-type", help="force one bug type for the Echidna oracle "
                    "(default: try all). One of: access_control, arithmetic, reentrancy, "
                    "time_manipulation, unchecked_low_level_calls")
    ap.add_argument("--no-echidna", action="store_true",
                    help="inline: run only the free ItyFuzz pass (skip the LLM/Echidna step)")
    ap.add_argument("--budget", type=int, default=90, help="inline ItyFuzz seconds (default 90)")
    ap.add_argument("--rw-budget", type=int, default=240,
                    help="real-world ItyFuzz seconds (default 240)")
    ap.add_argument("--clone-root", default=CLONE_ROOT, help="where real-world repos are cached")
    # ---- real-world ORACLE path (the only step that can confirm the finding's own bug) ----
    ap.add_argument("--best-of", type=int, default=3,
                    help="real-world: independent oracle candidates to generate; stops at the first "
                         "negative-control-VERIFIED one (default 3)")
    ap.add_argument("--model", default="gpt-4o",
                    help="model for oracle generation (BOTH paths: inline Echidna harness "
                         "and real-world invariant). Accepts any model the configured "
                         "endpoint serves, e.g. claude-sonnet-5 with OPENAI_BASE_URL set.")
    ap.add_argument("--no-oracle", action="store_true",
                    help="real-world: skip the LLM oracle path (deploy + generic engines only -- "
                         "NOTE: no confirmation of the finding's bug is then possible)")
    ap.add_argument("--no-rag", action="store_true",
                    help="real-world: disable RAG reference retrieval in oracle generation")
    ap.add_argument("--no-plan", action="store_true",
                    help="real-world: disable plan-first oracle generation")
    ap.add_argument("--coverage", action="store_true",
                    help="inline: measure Echidna line-coverage of the target")
    ap.add_argument("--report", help="write the merged result as JSON to this path")
    args = ap.parse_args()

    target = os.path.abspath(args.target)
    if not os.path.exists(target):
        sys.exit(f"no such file: {target}")
    os.makedirs(SCRATCH, exist_ok=True)

    # ---- route ----
    if target.endswith(".json"):
        run_realworld(target, args)
        return
    if not target.endswith(".sol"):
        sys.exit("target must be a .sol file or a finding .json")

    kind, detail = detect_sol(target)
    print(f"detect: {os.path.basename(target)} -> {kind}  ({detail})")
    if kind == "SELF_CONTAINED":
        run_inline(target, args)
    elif kind == "NEEDS_REPO":
        print(f"\n{'='*52}")
        print(f"  {os.path.basename(target)} is NOT self-contained.")
        print(f"  {detail}")
        print("  It can't be fuzzed from this file alone -- its dependencies aren't here.")
        print("  Fuzz it via the real-world flow instead: pass the finding JSON that has")
        print("  the repo's source_url, e.g.:  python fuzz.py <finding>.json")
        print("="*52)
    elif kind == "BAD_SOLC":
        sys.exit(f"cannot compile: {detail}  (install the solc version, then retry)")
    else:
        sys.exit(f"contract has a compile error (not a missing import): {detail}")


if __name__ == "__main__":
    main()
