#!/usr/bin/env python3
"""
deploy_agent.py  --  trace-driven DEPLOYMENT agent for NO_TEST_BASE targets.

For real-world targets whose repo has NO reusable test setUp() (so fuzz_foundry
returns NO_TEST_BASE and deploys 0%), this agent WRITES the deployment itself and
iterates against `forge test -vvvv` execution traces until the target deploys into a
live, fuzzable state.

Why it can beat the old ~3% from-scratch loop:
  * full repo + the target's constructor/initialize signatures + dependency types,
  * SEEDED from the repo's nearest existing setUp() (its mocks / funded actors / style),
  * rich feedback: the -vvvv trace names the exact call that reverted and why,
  * iterative with best-of rollback.

Success = setUp() deploys without reverting AND Foundry open-invariant fuzzing makes
calls to the target. Quality proxy = the fuzz REVERT RATIO (low => the target is in a
meaningful, callable state; ~1.0 => deployed but unreachable shell).

Usage:
  python deploy_agent.py --finding-file <finding.json> [--attempts 5]
  python deploy_agent.py --findings-dir <dir> --sample 12 --seed 3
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
import fuzz_finding   # noqa: E402
import fuzz_foundry as ff  # noqa: E402
import agent          # noqa: E402

_FOUNDRY = os.path.expanduser("~/.foundry/bin")
if os.path.isdir(_FOUNDRY):
    os.environ["PATH"] = _FOUNDRY + os.pathsep + os.environ["PATH"]


# --------------------------------------------------------------- context extraction
def _braced(s, start):
    """The `{...}` block at/after `start` (inclusive of braces), via brace matching."""
    b = s.find("{", start)
    if b < 0:
        return ""
    depth, j = 0, b
    while j < len(s):
        if s[j] == "{":
            depth += 1
        elif s[j] == "}":
            depth -= 1
            if depth == 0:
                return s[b:j + 1]
        j += 1
    return s[b:]


def _decl_body(src, name):
    """Body of a named contract/library/interface, or the whole src if not found."""
    m = re.search(r"\b(?:abstract\s+contract|contract|library|interface)\s+"
                  + re.escape(name) + r"\b", src)
    return _braced(src, m.end()) if m else src


def nearest_base(repo_dir):
    """Any test contract with a setUp() -- to seed the repo's deployment STYLE (mocks,
    actors, helpers), even though it does not deploy the target. Prefer a concrete
    contract with a big setUp()."""
    best = None
    for f in glob.glob(os.path.join(repo_dir, "**", "*.sol"), recursive=True):
        if "/lib/" in f or "/node_modules/" in f or not re.search(r"/tests?/", f):
            continue
        try:
            src = open(f, errors="ignore").read()
        except OSError:
            continue
        if "function setUp" not in src:
            continue
        for kind, name, s, e in ff._contract_blocks(src):
            body = src[s:e]
            m = re.search(r"function setUp\s*\([^)]*\)[^{]*\{", body)
            if not m:
                continue
            setup = _braced(body, m.start())
            score = (0 if kind.startswith("abstract") else 100) + min(len(setup) // 50, 40)
            if best is None or score > best["score"]:
                pm = re.search(r"pragma\s+solidity\s+([^;]+);", src)
                members = re.findall(r"\n\s+([A-Z]\w+)\s+(?:public|internal)\s+(\w+)\s*;", src)
                best = {"file": f, "contract": name, "score": score,
                        "abstract": kind.startswith("abstract"),
                        "pragma": pm.group(1).strip() if pm else "^0.8.0",
                        "members": members[:25], "setup": setup[:1800]}
    return best


def ctor_sigs(src, contract):
    """Constructor + initialize signature(s) of the target contract (for the prompt)."""
    body = _decl_body(src, contract)
    out = []
    for pat, label in ((r"\bconstructor\s*\(([^)]*)\)", "constructor"),
                       (r"\bfunction\s+initialize\w*\s*\(([^)]*)\)", "initialize")):
        for m in re.finditer(pat, body):
            out.append(f"{label}({m.group(1).strip()})")
    return out or ["constructor()  // (none found -- likely no-arg)"]


# --------------------------------------------------------------- prompts
_SYS = """\
You are a smart-contract engineer writing a FOUNDRY test that DEPLOYS a target
contract so a fuzzer can exercise it. You are given the target's source, its
constructor/initialize signatures, and (often) an existing test from the SAME repo to
copy the deployment style, mocks and funded actors from.

MINIMIZE what you write. A repo's test base often ALREADY deploys your target (or a
system/diamond that CONTAINS it) in its own setUp(). Look at the seed base's setUp()
and members FIRST: if the target -- or a contract that owns/routes to it -- is already
a deployed member, DO NOT redeploy or redeclare anything. Just inherit the base and add
`invariant_reachable()`. Write NEW deployment code only for what the base does NOT
already provide.

Write ONE contract named `MandoDeploy` that:
- If a SEED BASE is given: `is <SeedBase>`. If its setUp() already stands up the target,
  do NOT override setUp() at all -- just add the invariant. Only if the target is NOT
  yet deployed, override setUp(), call `super.setUp();` FIRST, then deploy the target.
  Otherwise (no seed) `is Test` (forge-std) and do the whole deployment yourself.
- NEVER redeclare a state variable or function that the base already defines, and never
  shadow an inherited name -- that is a compile error. Reuse the base's members as-is.
- Deploys the target in setUp(): deploy any dependency contracts it needs FIRST (in
  order), then the target. If the target uses a proxy + `initialize(...)` pattern,
  deploy the implementation, wrap it in an ERC1967Proxy, and call initialize through
  the proxy. Use PLAUSIBLE NON-ZERO args (deploy real mock deps / ERC20 mocks rather
  than passing address(0), which usually reverts later).
- Stores the target in a public state variable so Foundry's open invariant fuzzing
  drives it.
- Has one `function invariant_reachable() public {}` (empty body is fine).

Hard rules:
- Output ONLY Solidity, no prose, no fences. SPDX + a pragma compatible with the repo.
- Import the target with the EXACTLY given import line. Only call members that EXIST.
- Do not invent contracts; if you need a mock ERC20 use `openzeppelin` ERC20Mock if
  available in the repo, else write a tiny inline mock.
"""


def build_prompt(target_contract, src, sigs, seed, import_line, seed_import, target_rel):
    seed_mem = ("\n".join(f"    {t} {n};" for t, n in seed.get("members", [])) if seed else "")
    seed_txt = ("NO existing test to seed from -- deploy from scratch (`is Test`).\n"
                if not seed else
                f"SEED BASE to inherit: `{seed['contract']}`\n    {seed_import}\n"
                f"  Base member variables ALREADY DEPLOYED (reference these, do NOT redeclare):\n"
                f"{seed_mem or '    (see setUp below)'}\n"
                f"  --- the base's setUp() (already deploys the above) ---\n{seed['setup']}\n")
    iface = agent.extract_interface(src, target_contract)
    return (
        f"TARGET to deploy: {target_contract}  (file {target_rel})\n"
        f"Constructor / initialize signatures:\n  " + "\n  ".join(sigs) + "\n\n"
        f"Import the target with EXACTLY:\n    {import_line}\n\n"
        f"{seed_txt}\n"
        f"===== CALLABLE INTERFACE of {target_contract} =====\n{iface}\n=====\n\n"
        f"===== TARGET SOURCE =====\n{src[:3000]}\n===== END =====\n\n"
        f"Write the `MandoDeploy` contract now.")


# --------------------------------------------------------------- run + parse trace
_INV_RE = re.compile(r"invariant_\w+\(\).*?runs:\s*(\d+),\s*calls:\s*(\d+),\s*reverts:\s*(\d+)")


def run_forge_trace(proj, timeout):
    env = dict(os.environ, FOUNDRY_INVARIANT_RUNS="48", FOUNDRY_INVARIANT_DEPTH="48",
               FOUNDRY_INVARIANT_FAIL_ON_REVERT="false")
    cmd = ["forge", "test", "--match-contract", "MandoDeploy",
           "--no-match-path", "script/**", "-vvvv"]
    try:
        r = subprocess.run(cmd, cwd=proj, capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return "TIMEOUT", "forge test timed out", None
    out = r.stdout + "\n" + r.stderr
    if "Compiler run failed" in out or re.search(r"Error \(\d+\)", out) or "Unable to resolve" in out:
        return "COMPILE_FAIL", out, None
    m = _INV_RE.search(out)
    if m:
        calls, reverts = int(m.group(2)), int(m.group(3))
        rr = reverts / calls if calls else 1.0
        return "DEPLOYED", f"calls={calls} reverts={reverts} revert_ratio={rr:.2f}", \
               {"calls": calls, "reverts": reverts, "revert_ratio": rr}
    # setUp reverted -- return the trace tail (the -vvvv call stack)
    tail = "\n".join(out.strip().splitlines()[-40:])
    return "SETUP_REVERT", tail, None


def _trim(s, n=1800):
    return s if len(s) <= n else s[:n] + "\n...(trimmed)"


def generate_deployment(finding, target_contract, proj, target_rel, repo_dir,
                        model="gpt-4o", attempts=5, timeout=420):
    """Trace-driven loop. Returns {verdict, detail, attempts, revert_ratio}."""
    abs_target = os.path.join(proj, target_rel)
    src = open(abs_target, errors="ignore").read()
    sigs = ctor_sigs(src, target_contract)
    seed = nearest_base(repo_dir)
    # place MandoDeploy next to the seed (imports/remappings resolve) else in test/
    if seed:
        dst_dir = os.path.dirname(seed["file"])
        seed_import = f'import {{{seed["contract"]}}} from "./{os.path.basename(seed["file"])}";'
        pragma = seed["pragma"]
    else:
        dst_dir = os.path.join(proj, "test")
        os.makedirs(dst_dir, exist_ok=True)
        seed_import = ""
        pm = re.search(r"pragma\s+solidity\s+([^;]+);", src)
        pragma = pm.group(1).strip() if pm else "^0.8.0"
    inv_path = os.path.join(dst_dir, "MandoDeploy.t.sol")
    import_line = f'import {{{target_contract}}} from "{os.path.relpath(abs_target, dst_dir)}";'
    if not seed_import:
        import_line = ('import {Test} from "forge-std/Test.sol";\n' + import_line)

    # FLOOR-FIRST (no LLM): many NO_TEST_BASE targets are diamond facets / modules that
    # the repo's nearest system/invariant test ALREADY deploys (the name-based locator
    # just couldn't see it). Inheriting that base with ZERO new code deploys+fuzzes the
    # whole system -- and avoids the shadow/redeploy errors the LLM introduces.
    if seed and not seed["abstract"]:
        floor = (f"// SPDX-License-Identifier: MIT\npragma solidity {pragma};\n{seed_import}\n"
                 f"contract MandoDeploy is {seed['contract']} {{\n"
                 f"    function invariant_reachable() public {{}}\n}}\n")
        open(inv_path, "w").write(floor)
        verdict, detail, stats = run_forge_trace(proj, timeout)
        if verdict == "DEPLOYED":
            print(f"    [floor] {target_contract}: inherited {seed['contract']} -> DEPLOYED "
                  f"(rr={stats['revert_ratio']:.2f})", flush=True)
            return {"verdict": "DEPLOYED", "attempts": 0,
                    "revert_ratio": round(stats["revert_ratio"], 2),
                    "detail": f"floor: inherited {seed['contract']} deploys+fuzzes "
                              f"(calls={stats['calls']} reverts={stats['reverts']})"}
        print(f"    [floor] {target_contract}: {verdict} -> LLM loop", flush=True)

    prompt = build_prompt(target_contract, src, sigs, seed, import_line, seed_import, target_rel)
    messages = [{"role": "user", "content": prompt}]
    best = None
    for att in range(1, attempts + 1):
        temp = min(0.2 + (att - 1) * 0.15, 0.8)
        code = agent.extract_solidity(agent.call_openai(model, _SYS, messages, temperature=temp))
        open(inv_path, "w").write(code)
        verdict, detail, stats = run_forge_trace(proj, timeout)
        if verdict == "DEPLOYED":
            if best is None or stats["revert_ratio"] < best[1]["revert_ratio"]:
                best = (code, stats)
            # good enough if the target is genuinely reachable
            if stats["revert_ratio"] < 0.7 or att == attempts:
                os.path.exists(inv_path) and open(inv_path, "w").write(best[0])
                return {"verdict": "DEPLOYED", "attempts": att,
                        "revert_ratio": round(best[1]["revert_ratio"], 2),
                        "detail": f"calls={best[1]['calls']} reverts={best[1]['reverts']}"}
            fb = (f"The target deployed but {stats['revert_ratio']:.0%} of fuzz calls revert -- it is "
                  f"barely reachable. Set up more state in setUp() (mint/approve tokens, grant roles, "
                  f"seed balances, make prerequisite calls) so its functions can actually run. Keep "
                  f"MandoDeploy compiling.")
        elif verdict == "COMPILE_FAIL":
            fb = f"That failed to compile:\n{_trim(detail)}\nFix it; only reference members that exist."
        elif verdict == "SETUP_REVERT":
            fb = (f"setUp() REVERTED during deployment. Here is the forge -vvvv trace (the last call is "
                  f"where it reverted -- read the revert reason and fix that specific call, e.g. wrong "
                  f"constructor arg, missing dependency, needs a non-zero/za valid value, or a required "
                  f"prior call/approval):\n{_trim(detail)}\nOutput the corrected MandoDeploy.")
        else:
            fb = f"forge could not run it: {_trim(detail,600)}. Fix MandoDeploy."
        print(f"    [attempt {att}] {target_contract}: {verdict}"
              + (f" (rr={stats['revert_ratio']:.2f})" if stats else ""), flush=True)
        messages.append({"role": "assistant", "content": code})
        messages.append({"role": "user", "content": fb})
    if best is not None:
        open(inv_path, "w").write(best[0])
        return {"verdict": "DEPLOYED", "attempts": attempts,
                "revert_ratio": round(best[1]["revert_ratio"], 2),
                "detail": f"calls={best[1]['calls']} reverts={best[1]['reverts']} (best)"}
    return {"verdict": "DEPLOY_FAILED", "attempts": attempts, "revert_ratio": None,
            "detail": detail[:160] if 'detail' in dir() else ""}


# --------------------------------------------------------------- one finding
def run_one(d, info, args):
    fid = d.get("id")
    target = os.path.splitext(os.path.basename(info["path"]))[0]
    rec = {"id": fid, "repo": info["repo"], "target": target}
    repo_dir, ok, _ = fuzz_finding.clone_repo(info, args.clone_root, args.clone_timeout)
    if not ok:
        rec.update(verdict="CLONE_FAIL"); return rec
    proj, synth = ff.ensure_foundry_project(repo_dir, info["path"])
    if not proj:
        rec.update(verdict="NO_SOLIDITY_TESTS"); return rec
    target_rel = os.path.relpath(os.path.join(repo_dir, info["path"]), proj)
    src = open(os.path.join(proj, target_rel), errors="ignore").read()
    kind = ff._file_types(os.path.join(proj, target_rel)).get(target)
    if kind not in ("contract", None):
        rec.update(verdict="NOT_DEPLOYABLE", detail=f"target is a {kind}"); return rec
    # only the NO_TEST_BASE case is our experiment; if a base exists, that's fuzz_foundry's job
    base = ff.find_test_base(repo_dir, target, os.path.join(repo_dir, info["path"]))
    if base and not args.force_agent:
        rec.update(verdict="HAS_TEST_BASE", detail=base["contract"]); return rec
    ff.ensure_deps(repo_dir, proj, args.dep_timeout, do_install=not args.no_install)
    ff.scrub_generated(proj)
    for h in glob.glob(os.path.join(proj, "**", "MandoDeploy.t.sol"), recursive=True):
        try:
            os.remove(h)
        except OSError:
            pass
    res = generate_deployment(d, target, proj, target_rel, repo_dir,
                              args.model, args.attempts, args.test_timeout)
    rec.update(**res)
    return rec


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--finding-file")
    ap.add_argument("--findings-dir")
    ap.add_argument("--sample", type=int)
    ap.add_argument("--seed", type=int, default=3)
    ap.add_argument("--limit", type=int, default=12)
    ap.add_argument("--model", default="gpt-4o")
    ap.add_argument("--attempts", type=int, default=5)
    ap.add_argument("--force-agent", action="store_true",
                    help="run the agent even if a test base exists (for A/B vs reuse)")
    ap.add_argument("--no-install", action="store_true")
    ap.add_argument("--dep-timeout", type=int, default=500)
    ap.add_argument("--clone-root", default="/data/marcusliow/tmp_repos_broad")
    ap.add_argument("--clone-timeout", type=int, default=500)
    ap.add_argument("--test-timeout", type=int, default=420)
    ap.add_argument("--out", default=os.path.join(HERE, "deploy_agent_report"))
    args = ap.parse_args()

    if args.finding_file:
        d = json.load(open(args.finding_file))
        info = fuzz_finding.parse_source_url(d.get("source_url"))
        sel = [(args.finding_file, d, info)] if info else []
    else:
        sel = fuzz_finding.select_findings(args.findings_dir, True, args.limit, args.sample, args.seed)
    print(f"deploy-agent on {len(sel)} finding(s)\n")
    rows = []
    for i, (_, d, info) in enumerate(sel, 1):
        print(f"[{i}/{len(sel)}] {d.get('id')} {info['repo']} "
              f"({os.path.basename(info['path'])}) ...", flush=True)
        rec = run_one(d, info, args)
        rows.append(rec)
        print(f"  -> {rec['verdict']}" + (f"  rr={rec.get('revert_ratio')}"
              if rec.get("revert_ratio") is not None else "") + f"  {rec.get('detail','')[:70]}")
    json.dump(rows, open(args.out + ".json", "w"), indent=2)
    from collections import Counter
    dep = sum(1 for r in rows if r.get("verdict") == "DEPLOYED")
    reach = sum(1 for r in rows if r.get("verdict") == "DEPLOYED"
                and (r.get("revert_ratio") or 1) < 0.7)
    cand = sum(1 for r in rows if r.get("verdict") in ("DEPLOYED", "DEPLOY_FAILED"))
    print("\n=== summary ===")
    print(f"  findings              : {len(rows)}")
    print(f"  NO_TEST_BASE candidates tried : {cand}")
    print(f"  DEPLOYED (setUp ran + fuzzed) : {dep}/{cand}")
    print(f"  REACHED (revert_ratio < .70)  : {reach}/{cand}")
    print(f"  verdicts              : {dict(Counter(r['verdict'] for r in rows))}")
    print(f"report -> {args.out}.json")


if __name__ == "__main__":
    main()
