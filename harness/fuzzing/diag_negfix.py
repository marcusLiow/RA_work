#!/usr/bin/env python3
"""Diagnose the negative-control fix compilation for a finding: generate the fix, apply it to the
target, forge build, and show the fix + the compile error. Usage: python diag_negfix.py <finding.json>"""
import os, sys, json, subprocess
sys.path.insert(0, ".")
import fuzz_finding, fuzz_foundry as ff

d = json.load(open(sys.argv[1]))
info = fuzz_finding.parse_source_url(d["source_url"])
repo_dir, _, _ = fuzz_finding.clone_repo(info, "/tmp/mando_finding_repos", 1800)
proj, _ = ff.ensure_foundry_project(repo_dir, info["path"])
target_rel = os.path.relpath(os.path.join(repo_dir, info["path"]), proj)
tpath = os.path.join(proj, target_rel)
original = open(tpath).read()

import difflib
prev_err = None
FBIN = os.path.expanduser("~/.foundry/bin")
for attempt in range(1, 4):
    fixed, note = ff._generate_fix(d, original, target_rel, "gpt-4o", prev_error=prev_err)
    print(f"\n===== fix attempt {attempt} (note: {note}) =====")
    if fixed is None:
        print("NO FIX PRODUCED"); break
    diff = "\n".join(difflib.unified_diff(original.splitlines(), fixed.splitlines(), "buggy", "fixed", lineterm="", n=1))
    print("DIFF:\n" + diff[:1200])
    open(tpath, "w").write(fixed)
    try:
        r = subprocess.run(["forge", "build", "--skip", "test"], cwd=proj, capture_output=True, text=True,
                           timeout=400, env={**os.environ, "PATH": FBIN + ":" + os.environ["PATH"]})
    finally:
        open(tpath, "w").write(original)
    if r.returncode == 0:
        print(">>> FIX COMPILES ✅"); break
    err = (r.stdout + r.stderr)
    print(">>> COMPILE FAIL:\n" + err[-700:])
    prev_err = err
