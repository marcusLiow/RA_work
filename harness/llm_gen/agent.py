#!/usr/bin/env python3
"""
agent.py  —  Phase-3 (LLM harness gen), step 2: generate + compile-check.

For each target produced by select_targets.py, ask an OpenAI model to write an
Echidna *assertion-mode* harness that triggers the suspected reentrancy, then
compile-check it with the pragma-matched solc. On a compile failure the
compiler errors are fed back to the model and it retries (default <=3).

The generated file = the target source pasted verbatim + the model's harness
contract appended, so the target can never be silently mutated and the pragma
stays correct. The harness contract is always named `EchidnaHarness` so the
downstream runner knows which `--contract` to fuzz.

PREREQS (provisioned by the user):
  * pip install openai          (into the my_mando env)
  * export OPENAI_API_KEY=...

This step DOES call the API. Results are cached by source hash; re-runs are
free unless --force or the source changed.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

BIN = os.path.dirname(sys.executable)          # my_mando/bin (has solc, solc-select)
os.environ["PATH"] = BIN + os.pathsep + os.environ.get("PATH", "")
SOLC = os.path.join(BIN, "solc")
SOLC_SELECT = os.path.join(BIN, "solc-select")
HERE = os.path.dirname(os.path.abspath(__file__))
GEN_DIR = os.path.join(HERE, "generated")
EXEMPLAR_DIR = os.path.join(HERE, "exemplars")

HARNESS_NAME = "EchidnaHarness"
PROMPT_VERSION = "v2"          # bump to invalidate cache when the prompt changes

_CONTRACT_RE = re.compile(r"\bcontract\s+([A-Za-z_]\w*)")
_FENCE_RE = re.compile(r"```(?:solidity)?\s*(.*?)```", re.DOTALL)


# ----------------------------------------------------------------------------- prompts
# Shared rules for every bug type. The per-bug strategy + exemplar are appended.
_COMMON_RULES = """\
You are a senior smart-contract security engineer who writes Echidna fuzzing
harnesses. You are given a Solidity contract that a static analyzer flagged as
vulnerable, plus the source lines it suspects.

Write ONE Solidity contract — an Echidna ASSERTION-MODE harness — that attempts
to actually trigger the bug and proves it with an `assert`.

Hard rules:
- Output ONLY Solidity source for the harness contract. No prose, no markdown.
- The harness contract MUST be named exactly `EchidnaHarness`.
- Do NOT redeclare the target contract or change the pragma; the target source
  is already present in the same file above your contract. Just reference it.
- Match the target's Solidity version syntax (these are 0.4.x): use
  `function () public payable { ... }` for the fallback (NOT `receive()`), and
  `addr.call.value(x)()` (NOT `addr.call{value:x}()`).
- The harness constructor MUST be `payable` (Echidna funds it via balanceContract;
  a non-payable constructor makes deployment revert).
- Provide a public `attack()` (or similar) entry point Echidna can call.
- A failing assertion is how Echidna reports the bug CONFIRMED, so the assertion
  must hold when the contract is SAFE and FAIL when the bug is triggered.
"""

# Per-bug: (strategy text, exemplar filename in EXEMPLAR_DIR)
STRATEGIES = {
    "reentrancy": ("""\
This is a REENTRANCY bug. Strategy:
- Deploy the target in the constructor. If it has no payable entry but needs ETH
  for the bug to fire, force-fund it via a helper that selfdestructs to it.
- Add a malicious fallback that RE-ENTERS the vulnerable function while receiving
  ETH (before the target updates its state).
- Assert an invariant a single honest actor cannot violate, e.g.
  `assert(withdrawn <= deposited)`. Reentrancy drains more => assertion fails.
""", "reentrancy.sol"),

    "access_control": ("""\
This is an ACCESS-CONTROL bug: a privileged/critical action (changing owner,
withdrawing, selfdestruct/kill, init, a setter) is callable by an UNAUTHORIZED
account because an auth check (e.g. onlyOwner) is missing or wrong. Strategy:
- The harness must be an UNPRIVILEGED attacker. Do NOT let the harness deploy the
  target directly (that would make the harness the owner and invalidate the test).
  Instead deploy the target through a small HELPER contract so the privileged role
  (owner/root/admin) belongs to the helper, and the harness is a different address.
- From the harness (a non-owner), call the suspect unprotected function(s) to try
  to seize privilege or perform the privileged action.
- Assert that the privileged state could NOT be changed by the unauthorized
  caller, e.g. `assert(target.owner() == originalOwner)` or
  `assert(target.owners(address(this)) == address(0))`. If the unprotected
  function let the attacker gain privilege, the assertion fails => CONFIRMED.
""", "access_control.sol"),
}


def build_system_prompt(vuln_type):
    strat, exemplar_file = STRATEGIES.get(vuln_type, STRATEGIES["reentrancy"])
    try:
        exemplar = open(os.path.join(EXEMPLAR_DIR, exemplar_file)).read()
    except OSError:
        exemplar = "// (exemplar unavailable)"
    return (_COMMON_RULES + "\n" + strat
            + "\nA COMPLETE working example for a DIFFERENT contract follows. "
            "Mimic its structure and 0.4 syntax:\n\n" + exemplar)


def build_user_prompt(target):
    src = open(target["source_path"]).read()
    names = _CONTRACT_RE.findall(src)
    return (
        f"Target file: {target['contract']}\n"
        f"Pragma: {target['pragma']}\n"
        f"Contract names defined in the source: {names}\n"
        f"Static analyzer's suspected vulnerable lines: "
        f"{target['candidate_lines']}\n\n"
        f"===== TARGET SOURCE (already in the file above your harness) =====\n"
        f"{src}\n"
        f"===== END TARGET SOURCE =====\n\n"
        f"Write the `{HARNESS_NAME}` contract now. Solidity only, no fences."
    )


# ----------------------------------------------------------------------------- llm
def call_openai(model, system, messages):
    from openai import OpenAI
    client = OpenAI()  # reads OPENAI_API_KEY
    resp = client.chat.completions.create(
        model=model,
        temperature=0.2,
        messages=[{"role": "system", "content": system}] + messages,
    )
    return resp.choices[0].message.content


def extract_solidity(text):
    """Strip markdown fences if the model added them anyway."""
    m = _FENCE_RE.search(text)
    return (m.group(1) if m else text).strip()


# ----------------------------------------------------------------------------- solc
_FALLBACK = {"0.4": "0.4.25", "0.5": "0.5.11", "0.8": "0.8.0"}
_INSTALLED = set()


def pragma_to_solc(pragma):
    """Pick a concrete solc version that satisfies the pragma.
    - Caret/range pragma (^0.4.0, >=0.4.x): use a recent known-good version of
      that minor line (0.4.0 itself is too old to compile most 0.4 contracts).
    - Exact pin (0.4.21): use that exact version.
    """
    p = (pragma or "").strip()
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", p)
    if not m:
        return "0.4.25"
    exact = f"{m.group(1)}.{m.group(2)}.{m.group(3)}"
    minor_line = f"{m.group(1)}.{m.group(2)}"
    is_range = any(op in p for op in "^~><=")
    if is_range:
        return _FALLBACK.get(minor_line, exact)
    return exact


def ensure_solc(version):
    """Make `version` available via solc-select (install on demand, cached).
    Falls back to a known-installed version of the same minor line if the exact
    install isn't possible."""
    if version in _INSTALLED:
        return version
    listed = subprocess.run([SOLC_SELECT, "versions"],
                            capture_output=True, text=True).stdout
    if version not in listed:
        subprocess.run([SOLC_SELECT, "install", version],
                       capture_output=True, text=True)
        listed = subprocess.run([SOLC_SELECT, "versions"],
                                capture_output=True, text=True).stdout
    if version in listed:
        _INSTALLED.add(version)
        return version
    fb = _FALLBACK.get(".".join(version.split(".")[:2]), "0.4.25")
    print(f"    (solc {version} unavailable; falling back to {fb})")
    return fb


def compile_check(sol_path, solc_version):
    """Return (ok, errors_text). Uses solc-select to pin the version."""
    subprocess.run([SOLC_SELECT, "use", solc_version],
                   capture_output=True, text=True)
    proc = subprocess.run([SOLC, "--bin", sol_path],
                          capture_output=True, text=True)
    ok = proc.returncode == 0 and "Error" not in proc.stderr
    return ok, proc.stderr.strip()


# ----------------------------------------------------------------------------- runtime
_MARKER = "// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) ====="


def runtime_check(sol_path, solc_version, test_limit, timeout):
    """Run echidna briefly to confirm the harness actually DEPLOYS and RUNS
    (compiling is not enough -- many harnesses revert in their constructor).
    Returns (verdict, detail) with verdict in {CONFIRMED, STATIC_ONLY, ERROR}.
    Reuses run_echidna's JSON parser so the two stay in sync."""
    import run_echidna as _re
    subprocess.run([SOLC_SELECT, "use", solc_version],
                   capture_output=True, text=True)
    cmd = [_re.ECHIDNA, sol_path, "--contract", HARNESS_NAME,
           "--config", _re.DEFAULT_CONFIG, "--format", "text",
           "--test-limit", str(test_limit)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return "ERROR", f"echidna timed out after {timeout}s"
    return _re.classify(proc.stdout, proc.stderr)


def _runtime_feedback(detail):
    return ("That harness COMPILED but Echidna could not run it: it reverted "
            "during deploy/setup, so no fuzzing happened. This usually means the "
            "constructor/setup does not satisfy the target's preconditions (a "
            "require that fails, a prior call the target needs, or a wrong ETH "
            "value). Fix the harness so it deploys cleanly and the attack path is "
            f"reachable. Echidna error/trace:\n{detail}\n\n"
            f"Output the corrected `{HARNESS_NAME}` contract only.")


def _existing_harness(out_sol):
    """Pull just the appended harness contract out of a generated file (for
    re-seeding a repair without another full generation)."""
    try:
        txt = open(out_sol).read()
    except OSError:
        return None
    i = txt.find(_MARKER)
    return txt[i + len(_MARKER):].strip() if i >= 0 else None


# ----------------------------------------------------------------------------- agent
def assemble(target_source, harness_code):
    return (target_source.rstrip() + "\n\n"
            + _MARKER + "\n"
            + harness_code.strip() + "\n")


def source_hash(target):
    h = hashlib.sha256()
    h.update(open(target["source_path"], "rb").read())
    h.update(PROMPT_VERSION.encode())
    return h.hexdigest()[:12]


def _save(meta_path, meta):
    json.dump(meta, open(meta_path, "w"), indent=2)
    return meta


def generate_one(target, model, max_repairs, force,
                 rt_check, rt_limit, rt_timeout):
    name = target["contract"]
    stem = name[:-4] if name.endswith(".sol") else name
    out_sol = os.path.join(GEN_DIR, f"{stem}_for_echidna.sol")
    meta_path = os.path.join(GEN_DIR, f"{stem}.meta.json")
    digest = source_hash(target)

    src = open(target["source_path"]).read()
    solc_v = ensure_solc(pragma_to_solc(target["pragma"]))
    system = build_system_prompt(target.get("vuln_type", "reentrancy"))
    messages = [{"role": "user", "content": build_user_prompt(target)}]

    # ---- cache: reuse the existing harness if it still holds up ----
    if not force and os.path.exists(meta_path):
        meta = json.load(open(meta_path))
        if meta.get("hash") == digest and meta.get("compiled"):
            if not rt_check or meta.get("runtime") not in (None, "ERROR"):
                print(f"  [cache] {name} -> {os.path.basename(out_sol)}"
                      + (f" (runtime {meta['runtime']})"
                         if meta.get("runtime") else ""))
                return meta
            # compiled but runtime unknown/ERROR -> validate the existing file
            rt_v, rt_d = runtime_check(out_sol, solc_v, rt_limit, rt_timeout)
            if rt_v != "ERROR":
                meta["runtime"] = rt_v
                print(f"  [cache] {name} -> runtime OK ({rt_v}), no regen")
                return _save(meta_path, meta)
            # genuinely runtime-broken -> seed a repair from the existing harness
            prev = _existing_harness(out_sol)
            if prev:
                messages.append({"role": "assistant", "content": prev})
                messages.append({"role": "user", "content": _runtime_feedback(rt_d)})
            print(f"  [repair] {name} cached harness reverts at runtime -> fixing")

    last_err, last_compiled = "", False
    for attempt in range(1, max_repairs + 2):
        raw = call_openai(model, system, messages)
        harness = extract_solidity(raw)
        open(out_sol, "w").write(assemble(src, harness))

        ok, err = compile_check(out_sol, solc_v)
        if not ok:
            last_err, last_compiled = err, False
            print(f"  [retry] {name} attempt {attempt}: compile failed")
            messages.append({"role": "assistant", "content": harness})
            messages.append({"role": "user", "content":
                             f"That harness failed to compile with solc {solc_v}. "
                             f"Fix it. Compiler errors:\n{err}\n\n"
                             f"Output the corrected `{HARNESS_NAME}` contract only."})
            continue

        rt_v = None
        if rt_check:
            rt_v, rt_d = runtime_check(out_sol, solc_v, rt_limit, rt_timeout)
            if rt_v == "ERROR":
                last_err, last_compiled = rt_d, True
                print(f"  [retry] {name} attempt {attempt}: compiled but "
                      f"reverts at runtime")
                messages.append({"role": "assistant", "content": harness})
                messages.append({"role": "user", "content": _runtime_feedback(rt_d)})
                continue

        meta = {"contract": name, "harness_file": out_sol,
                "harness_contract": HARNESS_NAME, "solc": solc_v,
                "hash": digest, "compiled": True, "runtime": rt_v,
                "attempts": attempt, "model": model}
        tag = f" (runtime {rt_v})" if rt_v else ""
        print(f"  [ok]    {name} -> {os.path.basename(out_sol)} "
              f"(attempt {attempt}){tag}")
        return _save(meta_path, meta)

    meta = {"contract": name, "harness_file": out_sol,
            "harness_contract": HARNESS_NAME, "solc": solc_v,
            "hash": digest, "compiled": last_compiled,
            "runtime": "ERROR" if last_compiled else None,
            "attempts": max_repairs + 1, "model": model, "last_error": last_err}
    why = "compiles but reverts at runtime" if last_compiled else "does not compile"
    print(f"  [FAIL]  {name} {why} after {max_repairs + 1} attempts")
    return _save(meta_path, meta)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--targets", default=os.path.join(HERE, "targets_reentrancy.json"))
    ap.add_argument("--model", default="gpt-4o")
    ap.add_argument("--max-repairs", type=int, default=3,
                    help="repair retries after the first attempt (compile + runtime)")
    ap.add_argument("--only", help="only this contract filename (debug)")
    ap.add_argument("--limit", type=int, help="process at most N targets")
    ap.add_argument("--force", action="store_true", help="ignore cache")
    ap.add_argument("--no-runtime-check", action="store_true",
                    help="skip the in-loop echidna run (compile-only, old behavior)")
    ap.add_argument("--rt-test-limit", type=int, default=5000,
                    help="echidna test-limit for the in-loop runtime check")
    ap.add_argument("--rt-timeout", type=int, default=180,
                    help="per-contract seconds for the in-loop runtime check")
    args = ap.parse_args()

    if not os.environ.get("OPENAI_API_KEY"):
        sys.exit("OPENAI_API_KEY is not set. `export OPENAI_API_KEY=...` first.")

    targets = json.load(open(args.targets))
    if args.only:
        targets = [t for t in targets if t["contract"] == args.only]
    if args.limit:
        targets = targets[:args.limit]

    rt_check = not args.no_runtime_check
    os.makedirs(GEN_DIR, exist_ok=True)
    print(f"Generating harnesses for {len(targets)} target(s) with {args.model}"
          f"{' (+runtime check)' if rt_check else ''}")
    results = [generate_one(t, args.model, args.max_repairs, args.force,
                            rt_check, args.rt_test_limit, args.rt_timeout)
               for t in targets]
    compiled = sum(1 for r in results if r["compiled"])
    runs = sum(1 for r in results if r.get("runtime") in ("CONFIRMED", "STATIC_ONLY"))
    print(f"\nDone: {compiled}/{len(results)} compiled, "
          f"{runs}/{len(results)} run cleanly. Harnesses in {GEN_DIR}")


if __name__ == "__main__":
    main()
