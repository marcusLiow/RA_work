#!/usr/bin/env python3
"""Diagnostic capture: for a finding, run the REAL generation+repair loop and record each attempt's
generated oracle code + forge verdict/detail (NO scrub), so we can classify WHY it fails
(exploit-path-reach vs property-expression). Writes a JSON artifact for downstream analysis.

Usage: python diag_capture.py <finding.json> <out.json>
"""
import os, sys, json
sys.path.insert(0, ".")
import fuzz_finding, fuzz_foundry as ff, agent

fpath, out = sys.argv[1], sys.argv[2]
d = json.load(open(fpath))
info = fuzz_finding.parse_source_url(d["source_url"])
repo_dir, ok, why = fuzz_finding.clone_repo(info, "/tmp/mando_finding_repos", 1800)
proj, synth = ff.ensure_foundry_project(repo_dir, info["path"])
target = os.path.splitext(os.path.basename(info["path"]))[0]
base = ff.find_test_base(repo_dir, target, os.path.join(repo_dir, info["path"]))
ff.ensure_deps(repo_dir, proj, 1200, do_install=True)
target_rel = os.path.relpath(os.path.join(repo_dir, info["path"]), proj)
src = open(os.path.join(proj, target_rel)).read()
base_dir = os.path.dirname(base["file"])
import_line = f'import {{{base["contract"]}}} from "./{os.path.basename(base["file"])}";'
inv_path = os.path.join(base_dir, "MandoInvariant.t.sol")

sim, ref = 0.0, {"name": "n/a"}
prompt = ff.build_invariant_prompt(d, target, base, import_line, src, repo_dir=proj, target_rel=target_rel)

# Run the real repair loop (max 3 attempts), capturing every attempt.
messages = [{"role": "user", "content": prompt}]
attempts = []
ff.scrub_generated(proj)
for attempt in range(1, 4):
    temp = min(0.2 + (attempt - 1) * 0.2, 0.9)
    code = agent.extract_solidity(agent.call_openai("gpt-4o", ff._SYS, messages, temperature=temp))
    open(inv_path, "w").write(code)
    verdict, detail = ff.run_forge_invariant(proj, "MandoInvariant", 900)
    attempts.append({"attempt": attempt, "temp": temp, "verdict": verdict,
                     "detail": detail[:1500], "code": code})
    print(f"  attempt {attempt}: {verdict} | {detail[:70]}", flush=True)
    if verdict in ("CONFIRMED", "STATIC_ONLY"):
        break
    # feed the same repair hint the real pipeline uses
    messages.append({"role": "assistant", "content": code})
    if verdict == "COMPILE_FAIL":
        messages.append({"role": "user", "content":
            f"That failed to compile:\n{agent._truncate(detail)}\nOnly reference members that exist. "
            f"Output the corrected `MandoInvariant` only."})
    else:
        messages.append({"role": "user", "content":
            f"{detail}. Fix the setup (valid params, authorized actor, fund via base helpers). "
            f"Output the corrected contract only."})
ff.scrub_generated(proj)

# buggy function snippets from the finding (what the oracle must break)
pc = d.get("problem_code", {})
snippets = [s.get("code", "") for s in (pc.get("snippets") or [])] if isinstance(pc, dict) else [str(pc)]

json.dump({
    "fid": d.get("id"), "title": d.get("vulnerability_title", ""),
    "recommendation": ff._rec_text(d), "target": target, "target_rel": target_rel,
    "rag_sim": round(sim, 3), "rag_ref_name": ref["name"], "rag_injected": sim >= 0.45,
    "buggy_snippets": snippets, "target_source": src,
    "attempts": attempts,
}, open(out, "w"), indent=2)
print(f"-> wrote {out} ({len(attempts)} attempts, final={attempts[-1]['verdict']})")
