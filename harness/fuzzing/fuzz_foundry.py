#!/usr/bin/env python3
"""
fuzz_foundry.py  --  the REAL-WORLD path (Track B): confirm a Solodit finding by
REUSING the audit repo's own Foundry test deployment.

Why: for real protocol contracts the wall is DEPLOYMENT, not fuzzing. An LLM cannot
reconstruct a 130-line `setUp()` (proxies, roles, deps, cheatcodes) from source. But
the repo ALREADY SHIPS that setUp in its tests. So instead of writing an Echidna
harness that deploys from scratch, we:

  1. locate the repo test contract whose `setUp()` deploys / reaches the target,
  2. ask the LLM to write a Foundry INVARIANT test that `is <TestBase>` (inheriting
     the deployment for free) and asserts the finding's safety property,
  3. run `forge test` (full cheatcode support -- unlike Echidna's hevm) and parse
     the invariant result: broken invariant => CONFIRMED.

Echidna can't do this: its hevm rejects some cheatcodes (e.g. vm.createWallet) that
real setUps use. `forge test` supports them all and has a native invariant fuzzer.

Usage:
  python fuzz_foundry.py --findings-dir <tier_1_complete> --sample 6 --seed 1
  python fuzz_foundry.py --findings-dir <dir> --limit 3 --locate-only   # no API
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
import fuzz_finding   # noqa: E402  (clone_repo / find_project_root / select_findings)
import agent          # noqa: E402  (call_openai / extract_solidity / _truncate)
PLAN_FIRST = True      # lever #2: plan (state/sequence/invariant) BEFORE coding. Toggled by --no-plan

_FOUNDRY = os.path.expanduser("~/.foundry/bin")
if os.path.isdir(_FOUNDRY):
    os.environ["PATH"] = _FOUNDRY + os.pathsep + os.environ["PATH"]

_DECL_MEMBER = r"\b{c}\b\s+(?:public|internal|private)?\s*[A-Za-z_]\w*\s*;"
_CONTRACT_HDR = re.compile(r"\b(abstract\s+contract|contract)\s+(\w+)")


# --------------------------------------------------------------------- locate test base
def _contract_blocks(src):
    """Yield (kind, name, start, end) for each contract/abstract-contract body.
    Requires `is`/`{` after the name so the word 'contract' in prose isn't matched."""
    out = []
    for m in re.finditer(r"\b(abstract\s+contract|contract)\s+(\w+)(?=\s*(?:is\b|\{))", src):
        b = src.find("{", m.end())
        if b < 0:
            continue
        depth, j = 0, b
        while j < len(src):
            if src[j] == "{":
                depth += 1
            elif src[j] == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        out.append((m.group(1), m.group(2), m.start(), j))
    return out


def _target_member(body, target):
    """If the contract body declares a state var of the target's type, return its
    name (so the invariant can reference it directly)."""
    m = re.search(r"\b" + re.escape(target) + r"\s+(?:public|internal|private)?\s*(\w+)\s*;", body)
    return m.group(1) if m else None


# a real declaration: `<kind> Name is ...` or `<kind> Name {` (NOT the word
# "contract" in a comment/prose -- comments are stripped and `is`/`{` is required).
_DECL_RE = re.compile(r"\b(abstract\s+contract|contract|library|interface|struct)\s+"
                      r"(\w+)\s*(?:is\b|\{)")


def _file_types(path):
    """{type_name: kind} for every real declaration in a .sol file (comments stripped)."""
    try:
        s = agent._strip_sol_comments(open(path, errors="ignore").read())
    except OSError:
        return {}
    out = {}
    for m in _DECL_RE.finditer(s):
        out[m.group(2)] = "abstract" if m.group(1).startswith("abstract") else m.group(1)
    return out


def _inheritors(repo_dir, type_name, limit=10):
    """Concrete contracts in the repo (non-test, non-lib) that INHERIT `type_name`
    -- used to retarget an abstract/library/interface target to a deployable one."""
    out = []
    for f in glob.glob(os.path.join(repo_dir, "**", "*.sol"), recursive=True):
        if "/lib/" in f or "/node_modules/" in f or re.search(r"/tests?/", f):
            continue
        try:
            s = agent._strip_sol_comments(open(f, errors="ignore").read())
        except OSError:
            continue
        for m in re.finditer(r"\bcontract\s+(\w+)\s+is\b([^{]*)\{", s):
            if re.search(r"\b" + re.escape(type_name) + r"\b", m.group(2)):
                out.append(m.group(1))
        if len(out) >= limit:
            break
    return list(dict.fromkeys(out))


def _search_names(repo_dir, target_contract, target_file):
    """Contract names whose test base would let us REACH the target's code: the
    target itself if concrete, every concrete contract in the target's file, and
    (if the target is abstract/library/interface/struct) concrete contracts that
    inherit it. This is the retargeting that recovers untested-but-reachable targets."""
    kinds = _file_types(target_file)
    tk = kinds.get(target_contract)
    names = []
    if tk == "contract":
        names.append(target_contract)
    names += [n for n, k in kinds.items() if k == "contract" and n != target_contract]
    if tk in ("abstract", "interface", "library", "struct", None):
        names += _inheritors(repo_dir, target_contract)
    return list(dict.fromkeys(names)) or [target_contract]


def find_test_base(repo_dir, target_contract, target_file=None):
    """Best Foundry test contract to inherit so the target's code is deployed.
    Broadened: searches for the target OR any concrete contract in its file OR any
    concrete contract that inherits it (retargeting), and also matches tests that
    IMPORT the target file. Returns a dict (with `matched` = the name actually
    deployed) or None."""
    tf = target_file or ""
    names = _search_names(repo_dir, target_contract, tf) if tf else [target_contract]
    name_re = re.compile(r"\b(" + "|".join(re.escape(n) for n in names) + r")\b")
    tbase = os.path.basename(tf)
    cands = []
    for f in glob.glob(os.path.join(repo_dir, "**", "*.sol"), recursive=True):
        if "/lib/" in f or "/node_modules/" in f or not re.search(r"/tests?/", f):
            continue
        if os.path.basename(f).startswith("Mando"):   # never treat our own gen files as a base
            continue
        try:
            src = open(f, errors="ignore").read()
        except OSError:
            continue
        if "function setUp" not in src:
            continue
        imports_target = bool(tbase and tbase in src)
        if not imports_target and not name_re.search(src):
            continue
        for kind, cname, s, e in _contract_blocks(src):
            body = src[s:e]
            if "function setUp" not in body:
                continue
            hits = name_re.findall(body)
            matched = hits[0] if hits else (target_contract if imports_target else None)
            var = _target_member(body, matched) if matched else None
            # direct target match ranks highest, then imports, then a retarget hit
            direct = 1 if (matched == target_contract) else 0
            score = ((0 if kind.startswith("abstract") else 100) + (60 if var else 0)
                     + (40 * direct) + (20 if imports_target else 0) + min(len(hits), 15))
            cands.append({"file": f, "contract": cname, "abstract": kind.startswith("abstract"),
                          "target_var": var, "matched": matched or target_contract,
                          "score": score, "src": src})
    if not cands:
        return None
    best = max(cands, key=lambda c: c["score"])
    setm = re.search(r"function setUp\s*\([^)]*\)[^{]*\{", best["src"])
    setup_src = ""
    if setm:
        b = best["src"].find("{", setm.start())
        depth, j = 0, b
        while j < len(best["src"]):
            if best["src"][j] == "{":
                depth += 1
            elif best["src"][j] == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        setup_src = best["src"][setm.start():j + 1]
    # member declarations of the base (types the invariant can reach)
    members = re.findall(r"\n\s+([A-Z]\w+)\s+(?:public|internal)\s+(\w+)\s*;", best["src"])
    pm = re.search(r"pragma\s+solidity\s+([^;]+);", best["src"])
    pragma = pm.group(1).strip() if pm else "^0.8.0"
    return {"file": best["file"], "contract": best["contract"], "abstract": best["abstract"],
            "target_var": best["target_var"], "matched": best.get("matched", target_contract),
            "pragma": pragma, "setup_src": setup_src[:1600], "members": members[:30]}


# --------------------------------------------------------------------- generate invariant
_SYS = """\
You are a senior smart-contract security engineer writing a FOUNDRY test that CONFIRMS a
specific audit finding on an ALREADY-DEPLOYED system. You are given a Foundry test base
whose setUp() deploys the whole system (proxies, roles, funded actors); you INHERIT it, so
everything is deployed for you -- DO NOT redeploy anything.

Write ONE Solidity contract named `MandoInvariant is <BASE>`. Choose the form that best
captures THIS finding:

(A) TARGETED REPRODUCTION -- PREFER THIS for a DETERMINISTIC bug (one where a specific,
    short sequence of calls produces a wrong observable state; e.g. "post two orders and a
    stored pointer is wrong", "call X then Y and an accounting value is off"). Write:
        function test_repro() public { ... }
    that (1) performs the EXACT call sequence the finding describes -- reconstruct it from
    the vulnerable code excerpt + the recommendation -- using the base's HELPER FUNCTIONS
    and already-deployed members; then (2) ASSERTS the safety property that HOLDS when the
    code is correct and is BROKEN by the bug, reading real state through the listed getters.
    A failing test_ => finding CONFIRMED. This is usually MORE reliable than fuzzing because
    you place the exact sequence instead of hoping a fuzzer stumbles into it.

(B) STATEFUL INVARIANT -- use only when the bug is a property that must hold across ARBITRARY
    sequences, not one specific trace. Write `function invariant_<name>() public` asserting
    that property (Foundry fuzzes calls between checks). If helpful, add a bounded handler and
    `targetContract`/`targetSelector` it in an overridden setUp() (call `super.setUp()` first).

PROPERTY GUIDANCE (both forms): prefer a simple, robust check computable from the listed
interface -- a conservation law (sum of parts == total), an authorization check (a restricted
action must revert for a non-role caller), a monotonicity/solvency bound, a DATA-STRUCTURE
CONSISTENCY check (a stored pointer/index/length must match the structure it describes), or
"a forbidden state is never reached". Do NOT hardcode the property (`assert(!true)`) and do
NOT leave a TODO -- read the REAL state.

SOUNDNESS -- these prevent a FALSE confirmation (an oracle that "fails" for the wrong reason):
- Your assertion must be a property that PROVABLY HOLDS in correct code and is broken ONLY by
  this bug. Do NOT write a "difference" check like `assert(vulnValue != myGuessOfTheCorrectValue)`
  -- you cannot know the correct value, so that is unsound and will false-confirm. Assert a real
  invariant that must hold (an equality/bound/consistency that is true whenever the code is correct).
- ESTABLISH the exploit precondition explicitly. If the bug needs a state (paused, shutdown,
  first-depositor, empty pool, a specific role), SET IT UP with real calls -- NEVER write
  "assume the state is already set". If you cannot establish the precondition, output nothing.
  Two context blocks below tell you EXACTLY how: the ROLE / PERMISSION MAP (which actor may call a
  gated function, and to grantRole first if none holds it) and the CANONICAL SETUP (a passing test
  from this very repo showing the working funding/role/ordering choreography -- REUSE it). Most
  setup reverts (AccessControlUnauthorized, "not enough balance", disabled-phase) come from ignoring
  these -- follow them exactly.
- Order matters: perform the state-establishing calls in the correct SEQUENCE (e.g. seed while a
  phase is open, THEN advance the phase, THEN trigger). Doing them out of order silently leaves the
  precondition unmet.
- Every call BEFORE the final assertion MUST succeed. A revert means your setup is wrong; a
  reverting test is NOT a confirmation and will be rejected. Fund/authorize the actors via the
  base helpers so nothing reverts, and use the account that is actually authorized.
- PRECONDITION vs BUG check: use `require(cond)` (a plain revert) for setup preconditions and sanity
  checks -- a failed one means "state not reached", NOT the bug. Reserve `assertEq/assertTrue/assertLt`
  for the ONE final property the BUG breaks. NEVER assert a setup precondition: a failing setup assert
  is read as "bug confirmed" and produces a FALSE positive.
- Internal-function rule (read carefully -- these are DIFFERENT):
    * You CANNOT call an internal function ON THE TARGET/deployed contract instance
      (e.g. `perpManager._settle()` fails to compile -- internal is not externally callable).
    * You CAN and SHOULD call the BASE's own inherited helpers listed under HELPER FUNCTIONS,
      including `_`-prefixed ones like `_mintAndApprove(user, amount)` -- `internal` IS inherited,
      so calling them directly (no `this.`) works. Funding/approving/depositing for an actor is
      almost always done through exactly such a helper. Use them; do not hand-roll token transfers.

Hard rules:
- Output ONLY Solidity, no prose, no markdown fences.
- Start with `// SPDX-License-Identifier: MIT` and a pragma matching the project.
- Import the base with EXACTLY the import line given. Import any enum/struct/type you
  reference from the target's definitions file, or reach it through the base.
- Only call functions/members that EXIST in the base's HELPER FUNCTIONS or the target's
  CALLABLE INTERFACE shown in the task. Do NOT invent members/getters/helpers -- one wrong
  name fails the whole compile. If a value isn't exposed, derive it from a function that IS
  listed.
- A REFERENCE ORACLE (if shown) is for a DIFFERENT contract -- treat it as PATTERN ONLY. The
  target may NOT have the reference's functions (e.g. it may have no `deposit`/`mint`/`convertToShares`
  even if it looks vault-like). NEVER assume a function exists because the reference uses it; every
  function name you write MUST appear in the target's CALLABLE INTERFACE or the base's HELPERS.
- `assert(cond, "msg")` is NOT valid Solidity (assert takes ONE argument) and fails to compile.
  For the final safety check use Foundry asserts from the base: `assertTrue(cond, "msg")`,
  `assertEq(a, b, "msg")`, `assertLt/assertGe(...)`. Use `require(cond, "msg")` only for preconditions.
- Do NOT call `.safeTransfer/.safeTransferFrom` on a plain `address`; fund/move tokens through the
  base's HELPER FUNCTIONS instead (they already hold the token handles and approvals).
- A dynamic array argument (e.g. `uint256[]`) CANNOT be written as a literal `[x]` -- that is a fixed
  `uint256[1]` and fails to compile. Build it: `uint256[] memory ids = new uint256[](1); ids[0] = x;`.
- EVERY assertion message for the BUG property MUST start with `MANDO_BUG:` -- e.g.
  `assertEq(a, b, "MANDO_BUG: back-pointer not persisted")`. This tag is how the runner
  distinguishes "your oracle broke" (a real finding) from "your setup reverted". An assertion
  without it may be discarded. Do NOT put `MANDO_BUG:` on a require()/precondition message.
- "MUST REVERT" properties (the most common audit shape: a paused//unauthorized/out-of-bounds
  action that is wrongly ALLOWED). Prefer Foundry's expectRevert -- it is precise and verifiable:
      vm.prank(actor);
      vm.expectRevert();                       // or vm.expectRevert(Contract.SomeError.selector)
      target.theActionThatShouldBeRejected(args);
  On buggy code the call does NOT revert and forge reports "next call did not revert as expected"
  (a real assertion failure = the bug). On fixed code it DOES revert, so the test passes -- which is
  exactly what the soundness check needs. Equivalent low-level form when you need the boolean:
      (bool ok, ) = address(target).call(abi.encodeCall(Target.fn, (args)));
      assertFalse(ok, "MANDO_BUG: action succeeded while it must be rejected");
- If you override setUp(), call `super.setUp();` first.
"""

# Lever #2: plan-first. The diagnostic showed the model reaches the right area but picks the WRONG
# property / ORDER / mechanics. Forcing an explicit plan BEFORE code fixes that: it must name the exact
# state, the ordered legal sequence (with the authorized actor per step), the trigger, and the ONE
# invariant the bug breaks -- then implement exactly that.
_SYS_PLAN = """\
You are PLANNING (not yet writing) a Foundry test that reproduces ONE specific audit finding on an
already-deployed system. A test base's setUp() already deployed everything and funded/roled the actors.
Think carefully, then output ONLY this plan -- NO Solidity, no code fences:

VULNERABLE STATE: the exact state that must hold for THIS bug to manifest (be specific, e.g.
  "yzUSD is paused AND user1 has a resting redeem order", not "the contract is in a bad state").
SETUP SEQUENCE: the ORDERED calls to reach that state from the fresh post-setUp() state. For EACH step:
  which actor to prank (it MUST hold the required role -- consult the ROLE MAP) and the exact call with
  concrete args. Reuse the base's helper functions and the CANONICAL SETUP choreography shown to you.
  ORDER matters (e.g. seed while a phase is open, THEN advance the phase). Every step must SUCCEED.
  ACCESS CONTROL: if a call you need is gated by a role that the ROLE MAP marks as held by NO actor
  (e.g. `pause() requires PAUSE_MANAGER_ROLE <-- NO actor holds this`), you MUST add an explicit prior
  step: prank the admin (the DEFAULT_ADMIN_ROLE / ADMIN_ROLE holder) and call
  `<contract>.grantRole(THE_ROLE, actor)`, THEN prank that actor for the gated call. Never assume an
  actor can call a gated function without checking the ROLE MAP.
  RESTRICTIVE STATES LAST: a restriction like paused/shutdown/frozen/disabled usually BLOCKS the very
  funding/deposit/order-creation steps you still need (a paused vault reverts deposits with 0 max). So
  do ALL funding, deposits and order-creation while the system is OPEN, and apply the restriction LAST,
  immediately before the TRIGGER. Reason about each step's dependency before fixing the order.
TRIGGER: the single call that exercises the buggy code path.
PROPERTY: the ONE invariant that PROVABLY holds in correct code and is BROKEN only by this bug. State it
  as a concrete check on a READABLE value (name the getter/field), e.g. "assert vault.totalAssets() ==
  sumOfDeposits" or "the paused redeem call MUST revert". It must NOT be a guess of a 'correct value';
  it must be an equality/bound/consistency/expected-revert that is always true when the code is correct.
  If the bug is that a forbidden action is WRONGLY ALLOWED (paused/unauthorized/over-limit), state the
  property as an EXPECTED REVERT of that exact call -- that form is precise and machine-checkable.
  Avoid properties that need a magnitude threshold you would have to invent ("lags too much"): those
  cannot be sound. If the only property you can state needs an invented constant, say so explicitly.

Ground every step in the ACTUAL interfaces, role map, helpers, and canonical setup provided. Be concrete
and specific to THIS finding's code -- no placeholders."""


def _problem_text(finding):
    """The Solodit finding stores problem_code as a dict of code snippets."""
    pc = finding.get("problem_code")
    if isinstance(pc, str):
        return pc
    if isinstance(pc, dict):
        out = []
        for s in pc.get("snippets") or []:
            if isinstance(s, dict):
                fn = s.get("function_name", "")
                out.append((f"// {fn}\n" if fn else "") + str(s.get("code", "")))
            else:
                out.append(str(s))
        return "\n".join(out)
    return ""


def _rec_text(finding):
    r = finding.get("recommendation")
    if isinstance(r, str):
        return r
    if isinstance(r, dict):
        return str(r.get("recommendation_text", "") or "")
    return ""


def _base_helpers(base_file, limit=40):
    """Public/external helper functions the base exposes (e.g. setupOrder/setupTokens) that
    a reproduction test can call directly -- setUp() already ran, so `this.<fn>()` works.
    These are what let the LLM place the exact call sequence without re-deriving low-level args."""
    try:
        s = agent._strip_sol_comments(open(base_file, errors="ignore").read())
    except OSError:
        return "    (none found)"
    # `internal` funding/setup helpers ARE callable from a derived test (internal is inherited);
    # they are usually the ONLY sanctioned way to fund/approve/deposit for an actor, so surface them
    # alongside the public/external ones. (private is NOT inherited -> excluded.)
    _FUND = re.compile(r"mint|fund|deal|deposit|approv|setup|give|seed|credit|prank|warp|bound", re.I)
    pub, internal = [], []
    for m in re.finditer(r"function\s+(\w+)\s*\(([^)]*)\)([^{;]*)", s):
        name, params, tail = m.group(1), m.group(2).strip(), m.group(3)
        if name == "setUp" or name.startswith(("test", "invariant", "statefulFuzz")):
            continue
        vis = re.search(r"\b(public|external|internal|private)\b", tail)
        visibility = vis.group(1) if vis else "public"   # no modifier in a contract => public
        rm = re.search(r"returns\s*\(([^)]*)\)", tail)
        ret = f" returns ({rm.group(1).strip()})" if rm else ""
        sig = f"    function {name}({params}){ret};"
        if visibility in ("public", "external"):
            pub.append(sig)
        elif visibility == "internal" and _FUND.search(name):
            internal.append(sig + "   // inherited internal helper -- call directly to fund/set up actors")
    out = list(dict.fromkeys(pub))[:limit] + list(dict.fromkeys(internal))[:limit]
    return "\n".join(out) or "    (none found)"


# --- Lever #1: precondition/actor context, mined from the repo's OWN tests -------------------
# The diagnostic (2026-07-20) showed the #1 failure is the LLM not reaching the vulnerable STATE:
# wrong/unauthorized actor (missing role), or not knowing the repo's setup choreography. Both are
# already answered by the base's grantRole() calls and its passing tests -- so surface them.
_GRANT_RE = re.compile(r"\b_?grantRole\s*\(\s*([^,]+?)\s*,\s*([^)]+?)\s*\)")
_ONLYROLE_RE = re.compile(r"function\s+(\w+)\s*\([^)]*\)[^{;]*?\bonlyRole\s*\(\s*([^)]+?)\s*\)")
_ONLYMOD_RE = re.compile(r"function\s+(\w+)\s*\([^)]*\)[^{;]*?\b(only[A-Z]\w*)\b")
_FN_HEAD_RE = re.compile(r"function\s+(\w+)\s*\(")


def _brace_body(src, m):
    """Full text of a function from `function` to its matching closing brace."""
    b = src.find("{", m.end())
    if b < 0:
        return None
    depth, j = 0, b
    while j < len(src):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[m.start():j + 1]
        j += 1
    return None


def _contract_source(repo_dir, contract):
    """Full source of a deployed contract by name (so we can scan its access-control), or ''."""
    for f in glob.glob(os.path.join(repo_dir, "**", contract + ".sol"), recursive=True):
        if "/out/" in f or "/node_modules/" in f or "/lib/" in f:
            continue
        try:
            s = open(f, errors="ignore").read()
        except OSError:
            continue
        if re.search(r"\bcontract\s+" + re.escape(contract) + r"\b", s):
            return s
    return ""


def _contract_sources_deep(repo_dir, contract, depth=2, seen=None):
    """Source of `contract` PLUS its inherited parents (concatenated), so access-control declared in a
    base contract (e.g. pause() onlyRole in a parent) is visible. Bounded depth to stay cheap."""
    seen = seen if seen is not None else set()
    if not contract or contract in seen or depth < 0:
        return ""
    seen.add(contract)
    s = _contract_source(repo_dir, contract)
    if not s:
        return ""
    parts = [s]
    m = re.search(r"(?:abstract\s+)?contract\s+" + re.escape(contract) + r"\b([^{]*?)\bis\b([^{]+)\{", s)
    if m:
        for p in re.findall(r"\b([A-Z]\w+)\b", m.group(2)):
            if p not in seen:
                parts.append(_contract_sources_deep(repo_dir, p, depth - 1, seen))
    return "\n".join(parts)


_ROLE_DEF_RE = re.compile(r"bytes32\s+((?:public|private|internal)\s+)*constant\s+(\w+)\s*=\s*([^;]+);")


def _role_defs(sources):
    """role-name -> (is_public, rhs). Lets us tell the LLM HOW to reference a role: `C.ROLE()` if the
    constant is public, else inline its value (e.g. keccak256("ROLE")) -- an internal constant is NOT
    callable as a member and is the #1 grantRole compile error."""
    defs = {}
    for _, s in sources:
        for mods, name, rhs in _ROLE_DEF_RE.findall(agent._strip_sol_comments(s)):
            if name not in defs:
                defs[name] = ("public" in (mods or ""), rhs.strip())
    return defs


def _gated_fns(label, src):
    """(label.fn, requirement) for every onlyRole/only*-gated function in a contract source."""
    s = agent._strip_sol_comments(src)
    out, seen = [], set()
    for fn, role in _ONLYROLE_RE.findall(s):
        out.append((f"{label}.{fn}", role.strip().split("(")[0].split(".")[-1])); seen.add(fn)
    for fn, mod in _ONLYMOD_RE.findall(s):
        if fn not in seen and mod != "onlyRole":
            out.append((f"{label}.{fn}", mod)); seen.add(fn)
    return out


def _role_map(base_file, target_src, target_name="target", extra=None, limit=28):
    """Which test actor holds which role (from the base's grantRole calls) + which functions across the
    TARGET and the DEPLOYED contracts (extra) are role/permission-gated + the rule for satisfying them.
    `extra` = list of (contract_name, source) for the deployed contracts the repro will also drive
    (e.g. a token that must be paused) -- their gated fns are the ones most often missed."""
    try:
        bsrc = agent._strip_sol_comments(open(base_file, errors="ignore").read())
    except OSError:
        bsrc = ""
    holders = {}
    for role, actor in _GRANT_RE.findall(bsrc):
        role = role.strip().split("(")[0].split(".")[-1]
        actor = actor.strip()
        if not role or not actor or len(actor) > 44 or len(role) > 48 or "," in actor:
            continue
        holders.setdefault(actor, set()).add(role)
    gated, seen = [], set()
    for label, s in [(target_name, target_src)] + list(extra or []):
        for fn, req in _gated_fns(label, s):
            if fn not in seen:
                gated.append((fn, req)); seen.add(fn)
    if not holders and not gated:
        return ""
    lines = []
    if holders:
        lines.append("Roles granted in the base setUp() -- prank as a HOLDER to call its gated functions:")
        for actor, roles in list(holders.items())[:limit]:
            lines.append(f"    {actor} holds: {', '.join(sorted(roles))}")
    held = {r for rs in holders.values() for r in rs}
    if gated:
        lines.append("Permission-gated functions you may need (Contract.fn -> required role):")
        for fn, req in gated[:limit]:
            note = "" if (req in held or req.startswith("only")) else "  <-- NO actor holds this: grantRole it first (via admin)"
            lines.append(f"    {fn}(...) requires {req}{note}")
    # How to REFERENCE each role you must grantRole (an internal constant can't be `c.ROLE()`).
    defs = _role_defs([(target_name, target_src)] + list(extra or []))
    need_ref = [r for _, r in gated if not r.startswith("only") and r not in held]
    ref_lines = []
    for role in dict.fromkeys(need_ref):
        if role in defs:
            pub, rhs = defs[role]
            ref_lines.append(f"    {role} = {rhs[:60]}" + ("  (public: also OK as <contract>.%s())" % role
                             if pub else "  (INTERNAL: use this value literally, NOT <contract>.%s())" % role))
    if ref_lines:
        lines.append("How to reference the roles you must grant (write the value directly):")
        lines.extend(ref_lines)
    lines.append("RULE: to call a gated function, prank an actor that HOLDS the role. If NO listed actor "
                 "holds it (see the marked ones), an actor holding its admin (usually DEFAULT_ADMIN_ROLE / "
                 "the admin) must call grantRole(ROLE, actor) FIRST, then prank that actor. Reference a role "
                 "constant as shown above (public -> `c.ROLE()`; internal -> its literal value).")
    return "\n".join(lines)


def _repo_test_files(base_file, limit=30):
    """The base file + sibling test files under the nearest test/ dir (where the setup idioms live)."""
    d = os.path.dirname(base_file)
    root = d
    while root and os.path.basename(root) not in ("test", "tests") and os.path.dirname(root) != root:
        root = os.path.dirname(root)
    files = []
    for cand in dict.fromkeys([d, root]):
        for f in glob.glob(os.path.join(cand, "**", "*.sol"), recursive=True):
            if "/lib/" not in f and f not in files:
                files.append(f)
    files = [f for f in files if f != base_file]
    return [base_file] + files[:limit]


def _relevant_test_idiom(base_file, finding, target_contract, target_src, max_examples=1):
    """Find the PASSING test whose body best matches this finding's flow and show it as a
    copy-this-choreography example. The repo's own tests already encode how to reach each state."""
    pc = finding.get("problem_code", {})
    fn_terms = set()   # the vulnerable function names -- a test that EXERCISES these is the best recipe
    if isinstance(pc, dict):
        for s in (pc.get("snippets") or []):
            fn = str(s.get("function_name", "") or "").lower().lstrip("_")
            if len(fn) >= 4:
                fn_terms.add(fn)
    terms = {target_contract.lower()} | fn_terms
    for w in re.findall(r"[A-Za-z]{4,}", str(finding.get("vulnerability_title", "") or "")):
        terms.add(w.lower())
    terms -= {"contract", "function", "value", "using", "that", "with", "from", "when", "does",
              "incorrectly", "bypasses", "over", "estimates", "reduced", "allows", "cause"}
    best = []
    for f in _repo_test_files(base_file):
        try:
            src = agent._strip_sol_comments(open(f, errors="ignore").read())
        except OSError:
            continue
        for m in _FN_HEAD_RE.finditer(src):
            name = m.group(1)
            if not (name.startswith("test") or name.startswith("invariant")):
                continue
            body = _brace_body(src, m)
            if not body or len(body) < 60:
                continue
            bl, nl = body.lower(), name.lower()
            score = sum(bl.count(t) for t in terms)
            # a test whose NAME names the vulnerable function is the most complete recipe for it
            score += 8 * sum(1 for t in fn_terms if t in nl)
            # prefer tests that actually exercise the vulnerable function + show real setup
            score += sum(3 for t in fn_terms if t in bl)
            score += 2 * (("grantrole" in bl) + ("prank" in bl) + (target_contract.lower() in bl))
            if score > 0:
                best.append((score, f, name, body))
    best.sort(key=lambda x: -x[0])
    # de-dup identical bodies; keep the top max_examples distinct tests
    out, seenb = [], set()
    for score, f, name, body in best:
        key = body[:200]
        if key in seenb:
            continue
        seenb.add(key)
        out.append(f"----- {os.path.basename(f)}::{name}  (a PASSING test that reaches this contract's "
                   f"state -- copy its setup choreography, adapt to the finding) -----\n{body[:1600]}")
        if len(out) >= max_examples:
            break
    return "\n\n".join(out)


def _entry_interface(repo_dir, contract):
    """Callable interface of the deployed ENTRY contract (e.g. CLOB) so the test can read
    its state (getOrder/getLimit/...). The finding's target file is often a library/types
    file, so its interface is NOT what you call at runtime -- the entry contract is."""
    for f in glob.glob(os.path.join(repo_dir, "**", contract + ".sol"), recursive=True):
        if "/out/" in f or "/node_modules/" in f:
            continue
        try:
            src = open(f, errors="ignore").read()
        except OSError:
            continue
        if re.search(r"\bcontract\s+" + re.escape(contract) + r"\b", src):
            return agent.extract_interface(src, contract)
    return ""


def _importable_types(base_file, target_src, target_dir=""):
    """Import lines from the base + target files so the LLM knows WHERE each type/enum/struct
    (Side, Order, Limit, ...) is defined. Solidity imports are NOT inherited, so the harness
    must re-import every type it references -- the #1 cause of a compile fail otherwise.
    The target file's imports are RELATIVE to the target's dir; rewrite them to the remapped
    absolute path so they resolve from the test file's location too."""
    def norm(imp):
        m = re.search(r'from\s+"([^"]+)"', imp)
        if not m:
            return imp
        p = m.group(1)
        if p.startswith(".") and target_dir:
            newp = os.path.normpath(os.path.join(target_dir, p)).replace("\\", "/")
            return imp.replace(f'"{p}"', f'"{newp}"')
        return imp
    lines = []
    try:
        lines += re.findall(r"^\s*import\s+[^;]+;", open(base_file, errors="ignore").read(), re.M)
    except OSError:
        pass
    lines += [norm(l) for l in re.findall(r"^\s*import\s+[^;]+;", target_src or "", re.M)]
    out = [l.strip() for l in dict.fromkeys(lines) if "forge-std" not in l and "Test" not in l]
    return "\n".join(out[:25]) or "(see the base file's imports)"


def build_invariant_prompt(finding, target_contract, base, import_line, target_src,
                           repo_dir=None, target_rel=None):
    title = str(finding.get("vulnerability_title", "") or "")
    tdir = os.path.dirname(target_rel) if target_rel else ""
    problem = _problem_text(finding)[:1400]
    rec = _rec_text(finding)[:700]
    lines = finding.get("referenced_lines") or []
    mem = "\n".join(f"    {t} {n};" for t, n in base["members"]) or "    (see setUp below)"
    matched = base.get("matched", target_contract)
    retag = ("" if matched == target_contract else
             f" NOTE: {target_contract} is a library/abstract/struct; its code runs inside the "
             f"deployed contract `{matched}` -- drive `{matched}` to exercise it.")
    reach = ((f"The entry contract is the base member `{base['target_var']}` (type {matched})."
              if base["target_var"] else
              f"The base does not expose `{matched}` as a direct member; reach it through the deployed "
              f"system entry-point member(s) below (a getter or the manager that owns it).") + retag)
    iface = agent.extract_interface(target_src, target_contract)
    helpers = _base_helpers(base["file"])
    deployed, deployed_srcs, seen = [], [], set()
    for typ, nm in (base["members"] if repo_dir else []):
        if typ in seen or not typ[:1].isupper() or typ in ("OrderId", "Side", "MarketConfig"):
            continue
        seen.add(typ)
        ei = _entry_interface(repo_dir, typ)
        if ei:
            deployed.append(f"----- {typ} {nm}  (call as `{nm}.<fn>`) -----\n{ei}")
        csrc = _contract_sources_deep(repo_dir, typ) if repo_dir else ""
        if csrc:
            deployed_srcs.append((typ, csrc))   # feed access-control of DEPLOYED contracts (+parents) to role map
        if len(deployed) >= 4:
            break
    deployed_block = "\n".join(deployed) or "    (call the base members above; their types are contracts)"
    # RAG: retrieve the closest PROVEN oracle(s) and show them as a reference to adapt (not copy
    # blindly -- the target's own interface below is authoritative). Empty if nothing clears the bar.
    refs = ""
    refs_block = (
        "===== REFERENCE ORACLE(S) -- proven properties for SIMILAR bugs. Study the PATTERN "
        "(what state they read, what they assert) and ADAPT it to THIS finding using the exact "
        "interfaces below. Do NOT copy names/types that don't exist here. =====\n"
        f"{refs}\n===== END REFERENCE =====\n\n") if refs else ""
    # Lever #1: the #1 failure is not reaching the vulnerable STATE (wrong actor/role, or not knowing
    # the repo's setup choreography). Answer both from the base's grantRole calls + its passing tests.
    role_map = _role_map(base["file"], target_src, target_name=target_contract, extra=deployed_srcs)
    role_block = (f"===== ROLE / PERMISSION MAP (satisfy access control BEFORE the exploit) =====\n"
                  f"{role_map}\n===== END ROLE MAP =====\n\n") if role_map else ""
    idiom = _relevant_test_idiom(base["file"], finding, target_contract, target_src, max_examples=2) if repo_dir else ""
    idiom_block = (f"===== CANONICAL SETUP from the repo's OWN passing tests -- this is HOW to reach "
                   f"this contract's state (funding, roles, ordering). Reuse this choreography; it is "
                   f"proven to work against the deployed system. =====\n"
                   f"{idiom}\n===== END CANONICAL SETUP =====\n\n") if idiom else ""
    return (
        f"TARGET CONTRACT: {target_contract}\n"
        f"VULNERABILITY (from the audit finding): {title}\n"
        f"Suspected lines: {lines}\n\n"
        f"--- vulnerable code excerpt ---\n{problem}\n"
        f"--- recommended fix (tells you the intended safe behavior) ---\n{rec}\n\n"
        f"{refs_block}"
        f"INHERIT this base (its setUp already deploys everything):\n    {import_line}\n"
        f"Base contract: {base['contract']}\n"
        f"IMPORTANT -- imports are NOT inherited: you MUST re-import every type/enum/struct you use "
        f"(e.g. Side, Order, Limit) with the EXACT remapped paths below (do NOT use `./` relative "
        f"paths -- your file is in a different directory):\n{_importable_types(base['file'], target_src, tdir)}\n"
        + (f'Types DEFINED in the target file itself (e.g. structs like Limit) are imported from '
           f'"{target_rel}".\n' if target_rel else "")
        +
        f"Also: user-defined value types (e.g. an `OrderId` = `type OrderId is uint256`) usually can't "
        f"be compared with `==` directly -- unwrap them first (e.g. `a.unwrap() == b.unwrap()`).\n"
        f"{reach}\n"
        f"Base member declarations you can use:\n{mem}\n\n"
        f"{role_block}"
        f"{idiom_block}"
        f"===== BASE HELPER FUNCTIONS (setUp already ran -- call these directly, e.g. setupOrder(...)) =====\n"
        f"{helpers}\n===== END HELPERS =====\n\n"
        f"===== DEPLOYED CONTRACTS you can read/drive (real callable interfaces of the base's members) =====\n"
        f"{deployed_block}\n===== END DEPLOYED =====\n\n"
        f"===== CALLABLE INTERFACE of {target_contract} (call ONLY these; do NOT invent members) =====\n"
        f"{iface}\n"
        f"===== END INTERFACE =====\n\n"
        f"--- base setUp() (for reference; it already ran) ---\n{base['setup_src']}\n\n"
        f"--- target source (for the invariant property) ---\n{target_src[:2000]}\n\n"
        f"Write the `MandoInvariant` contract now (SPDX + pragma + the import line). "
        f"Solidity only."
    )


# Accept a targeted reproduction test_ as an oracle too (a deterministic bug is often
# best confirmed by placing the exact sequence, not by hoping a fuzzer stumbles into it).
# Capture the FAIL reason too, so a reproduction test that REVERTS (auth error, bad args,
# failed setup) is not mistaken for a broken oracle.
_FAIL_RE = re.compile(r"\[FAIL:?\s*([^\]]*)\]\s*(invariant_\w+|statefulFuzz_\w+|test_\w+)")
_PASS_RE = re.compile(r"\[PASS\]\s*(invariant_\w+|statefulFuzz_\w+|test_\w+)")
# A genuine oracle break is an ASSERTION failure. A plain revert in a test_ means its setup
# failed, NOT that the finding's bug fired -- that was the #1 false-positive source.
_ASSERTION_HINT = re.compile(r"assertion failed|panic:\s*assertion|\(0x01\)|!=|==|expected", re.I)


def ensure_deps(repo_dir, proj, timeout=600, do_install=True):
    """Best-effort: fetch the repo's dependencies so its Foundry tests compile.
    Real audit repos declare deps three different ways -- handle all:
      * git submodules (lib/forge-std, lib/openzeppelin-contracts, ...) -> submodule update
      * npm/pnpm/yarn (remappings point at node_modules/@openzeppelin/...) -> package install
      * soldeer ([dependencies] in foundry.toml / soldeer.lock)          -> forge soldeer install
    This is the single biggest recoverer of BASE_FAIL cases (missing-dep compile errors)."""
    if not do_install:
        return "skipped"
    done = []
    # 1) git submodules. --force is essential: a PARTIAL clone (e.g. a prior submodule fetch that
    # timed out) leaves submodules at the wrong commit or with an empty working tree, and a plain
    # `submodule update` will NOT repair that -- it silently leaves the tree broken and the project
    # fails to compile ("Source lib/<dep>/... not found"). --force re-checks-out and re-fetches.
    r = subprocess.run(["git", "submodule", "update", "--init", "--force", "--recursive"],
                       cwd=repo_dir, capture_output=True, text=True, timeout=timeout)
    if r.returncode == 0:
        done.append("submodules")
    else:
        done.append("submodules:partial")
    # 2) node deps -- install where package.json lives (project dir first, then repo root)
    for base in dict.fromkeys([proj, repo_dir]):
        pj = os.path.join(base, "package.json")
        if not os.path.exists(pj) or os.path.isdir(os.path.join(base, "node_modules")):
            continue
        if os.path.exists(os.path.join(base, "pnpm-lock.yaml")):
            # --shamefully-hoist -> flat node_modules so `@openzeppelin/=node_modules/...`
            # remappings resolve (pnpm's default symlink layout breaks them).
            cmd, tag = ["pnpm", "install", "--ignore-scripts", "--no-frozen-lockfile",
                        "--shamefully-hoist"], "pnpm"
        else:  # package-lock.json, yarn.lock, or bare package.json -> npm resolves from package.json
            cmd, tag = ["npm", "install", "--ignore-scripts", "--no-audit", "--no-fund"], "npm"
        try:
            ri = subprocess.run(cmd, cwd=base, capture_output=True, text=True, timeout=timeout)
            done.append(tag + ("" if ri.returncode == 0 else ":partial"))
        except subprocess.TimeoutExpired:
            done.append(tag + ":timeout")
        break
    # 3) soldeer
    ft = os.path.join(proj, "foundry.toml")
    has_soldeer = os.path.exists(os.path.join(proj, "soldeer.lock")) or (
        os.path.exists(ft) and re.search(r"^\[dependencies\]", open(ft).read(), re.M))
    if has_soldeer:
        try:
            subprocess.run(["forge", "soldeer", "install"], cwd=proj,
                           capture_output=True, text=True, timeout=timeout)
            done.append("soldeer")
        except subprocess.TimeoutExpired:
            done.append("soldeer:timeout")
    # 4) clear a stale forge cache (some repos error with "Run forge clean to continue")
    try:
        subprocess.run(["forge", "clean"], cwd=proj, capture_output=True, text=True, timeout=120)
        done.append("clean")
    except subprocess.TimeoutExpired:
        pass
    return ",".join(done) or "none"


def scrub_generated(proj):
    """Remove leftover generated files that would poison a whole-project compile."""
    for pat in ("EchidnaHarness_gen.sol", "MandoInvariant.t.sol"):
        for h in glob.glob(os.path.join(proj, "**", pat), recursive=True):
            if "/out/" in h:
                continue
            try:
                os.remove(h)
            except OSError:
                pass


def ensure_foundry_project(repo_dir, target_rel):
    """Return (proj_root, synthesized). If the repo already has a foundry.toml, use it.
    Otherwise, if the repo ships SOLIDITY tests (dapptools / plain forge repos without a
    foundry.toml), synthesize a minimal one so the inheritance path applies. Pure
    Hardhat/Truffle repos (JS/TS tests only) return (None, False) -- their deployment
    lives in JavaScript and cannot be inherited into a Solidity harness."""
    proj = fuzz_finding.find_project_root(repo_dir, target_rel)
    if proj:
        return proj, False
    has_sol_tests = False
    for f in glob.glob(os.path.join(repo_dir, "**", "*.sol"), recursive=True):
        if "/lib/" in f or "/node_modules/" in f:
            continue
        if f.endswith(".t.sol") or (re.search(r"/tests?/", f) and
                                    "function setUp" in open(f, errors="ignore").read()):
            has_sol_tests = True
            break
    if not has_sol_tests:
        return None, False   # no Solidity tests -> genuinely out of scope (Hardhat/Truffle)
    srcdir = next((d for d in ("src", "contracts") if os.path.isdir(os.path.join(repo_dir, d))), "src")
    testdir = next((d for d in ("test", "tests", "src") if os.path.isdir(os.path.join(repo_dir, d))), "test")
    open(os.path.join(repo_dir, "foundry.toml"), "w").write(
        f"[profile.default]\nsrc = '{srcdir}'\ntest = '{testdir}'\n"
        f"libs = ['lib', 'node_modules']\nauto_detect_remappings = true\n")
    return repo_dir, True


def declared_tests(path):
    """The test/invariant function names OUR generated file declares.

    A1 (soundness, critical): `MandoInvariant is <RepoTestBase>` means `forge test
    --match-contract MandoInvariant` ALSO runs every test the base declares (83+ on some repos).
    _FAIL_RE/_PASS_RE scan the whole output, so an INHERITED test that fails on the buggy source
    and passes on the fixed source would be read as our oracle firing AND as neg-control VERIFIED
    -- a fully false proof with an oracle that asserts nothing. Attribution must therefore be
    restricted to the functions we actually wrote."""
    try:
        src = agent._strip_sol_comments(open(path, errors="ignore").read())
    except OSError:
        return []
    return list(dict.fromkeys(
        re.findall(r"function\s+((?:test|invariant|statefulFuzz)\w*)\s*\(", src)))


# A2: classify a [FAIL: <reason>] as a genuine ORACLE ASSERTION vs a REVERT.
# Do NOT infer from prose shape (measured: bare-string reverts like `[FAIL: Only admin]` are
# indistinguishable from assertion messages, and forge sometimes emits an EMPTY reason). Instead
# recognise (a) our OWN sentinel, which _SYS requires in every oracle assertion message, and
# (b) forge's own fixed assertion phrasings. Anything else is treated as a revert => NOT a
# confirmation. This fails SAFE: an unrecognised assertion is demoted to a lead, never promoted.
BUG_SENTINEL = "MANDO_BUG"
_FORGE_ASSERT_RE = re.compile(
    r"assertion failed|panic:\s*assertion|\(0x01\)|did not revert as expected|"
    r"call did not revert|log\s*!=\s*expected|expected .* to be",
    re.I)
_REVERT_RE = re.compile(r"EvmError|panic:\s*(?!assertion)|revert:|"
                        r"^[A-Z]\w*\((?![\s\S]*assert)", re.I)


def _fail_kind(reason):
    """'assertion' (our oracle broke) | 'revert' (setup failed / unrelated) for a FAIL reason."""
    r = (reason or "").strip()
    if BUG_SENTINEL in r:
        return "assertion"
    if _FORGE_ASSERT_RE.search(r):
        return "assertion"
    return "revert"          # includes the empty-reason case -- conservative on purpose


def run_forge_invariant(proj, contract, timeout=900, only_tests=None):
    """Compile + run the invariant contract in ONE `forge test` (only builds what the
    matched test needs, and skips script/ which is often broken in audit repos).
    `only_tests`: the function names WE declared (see declared_tests) -- FAIL/PASS lines for any
    other (inherited) test are ignored for verdict purposes.
    Returns (verdict, detail): COMPILE_FAIL / CONFIRMED / STATIC_ONLY / ERROR / TIMEOUT."""
    # fail_on_revert=false: a fuzzed call that reverts is NOT a bug -- only a broken
    # assert() counts. Keeps the floor robust and makes a CONFIRMED mean the oracle
    # actually failed (not that some unrelated call reverted).
    env = dict(os.environ, FOUNDRY_INVARIANT_RUNS="64", FOUNDRY_INVARIANT_DEPTH="64",
               FOUNDRY_INVARIANT_FAIL_ON_REVERT="false")
    cmd = ["forge", "test", "--match-contract", contract,
           "--no-match-path", "script/**", "-vv"]
    # Narrow execution to our own functions when we know them. NOTE: forge matches the test
    # SIGNATURE, so the pattern must allow the '(' -- an anchored '^name$' matches NOTHING
    # (measured) and would silently zero-match every run.
    if only_tests:
        cmd += ["--match-test", "^(" + "|".join(re.escape(t) for t in only_tests) + r")\("]
    try:
        r = subprocess.run(cmd, cwd=proj, capture_output=True, text=True,
                           timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return "TIMEOUT", f"forge test timed out ({timeout}s)"
    out = r.stdout + "\n" + r.stderr
    if "Compiler run failed" in out or re.search(r"Error \(\d+\)", out) \
            or "Unable to resolve imports" in out:
        return "COMPILE_FAIL", out
    # A zero-match means our function names are wrong -- repairable, NOT infrastructure.
    if only_tests and re.search(r"No tests (?:found|match)", out, re.I):
        return "ERROR", ("no test matched our generated function name(s): "
                         + ", ".join(only_tests))
    owned = set(only_tests or [])

    def mine(fn):
        return (fn in owned) if owned else True     # no list -> legacy behaviour

    # SOUNDNESS GATE: a confirmation requires OUR function to fail on an ASSERTION.
    real_fails, reverted, foreign = [], [], []
    for reason, fn in _FAIL_RE.findall(out):
        if not mine(fn):
            foreign.append(fn)                     # inherited base test -- never our verdict
            continue
        if _fail_kind(reason) == "assertion":
            real_fails.append(fn)
        else:
            reverted.append((fn, reason.strip()))
    if real_fails:
        return "CONFIRMED", "oracle assertion broke: " + ", ".join(dict.fromkeys(real_fails))
    if reverted:
        fn, reason = reverted[0]
        return "ERROR", f"reproduction REVERTED (setup failed, not the bug): {reason[:90]}"
    passes = [p for p in _PASS_RE.findall(out) if mine(p)]
    if passes:
        note = f" (ignored {len(set(foreign))} inherited failure(s))" if foreign else ""
        return "STATIC_ONLY", (f"oracle held (no assertion broke): "
                               f"{', '.join(dict.fromkeys(passes))[:80]}{note}")
    if foreign:
        # our function neither passed nor failed, but inherited tests did something
        return "ERROR", (f"our test did not run; {len(set(foreign))} inherited test(s) failed "
                         f"(e.g. {foreign[0]})")
    tail = (out.strip().splitlines() or ["no output"])[-1]
    return "ERROR", tail[:200]


def _floor_src(import_line, base_contract, pragma="^0.8.0"):
    return (f"// SPDX-License-Identifier: MIT\npragma solidity {pragma};\n{import_line}\n"
            f"contract MandoInvariant is {base_contract} {{\n"
            f"    function invariant_system_deployed() public {{ assert(true); }}\n}}\n")


# The negative control must apply the finding's fix to the target file. A full-file rewrite
# TRUNCATES on large contracts (gpt-4o output cap) -> "too short" -> we could never verify a
# confirmation on a big file (e.g. CLOB.sol @ 992 lines). So the PRIMARY path asks for a minimal
# search/replace PATCH (tiny output, size-independent); full-file rewrite is only a fallback.
_SYS_FIX_PATCH = """\
You apply an audit fix to a Solidity file by emitting MINIMAL search/replace edit block(s).
Do NOT output the whole file. Output ONE OR MORE blocks in EXACTLY this format (nothing else):
%%%OLD%%%
<lines copied VERBATIM from the file -- exact indentation/spacing -- long enough to occur ONCE>
%%%NEW%%%
<the replacement lines>
%%%END%%%
Rules:
- Copy the OLD text CHARACTER-FOR-CHARACTER from the file (include enough surrounding context that
  it appears EXACTLY ONCE). If it doesn't match verbatim, the patch is rejected.
- Make the MINIMAL edit that implements the recommendation; change nothing else.
- To DELETE code, leave the %%%NEW%%% section empty. Output ONLY edit blocks -- no prose, no fences."""

_SYS_FIX_FULL = """\
You are fixing a Solidity contract per an audit recommendation. Output the FULL corrected
source file -- byte-for-byte identical to the input EXCEPT the minimal edit that fixes the
described bug. Do NOT refactor or change anything else. Output ONLY Solidity, no prose, no fences."""

_EDIT_RE = re.compile(r"%%%OLD%%%\n(.*?)\n?%%%NEW%%%\n(.*?)\n?%%%END%%%", re.S)


def _apply_patch(original, patch_text):
    """Apply %%%OLD%%%/%%%NEW%%%/%%%END%%% edit blocks by EXACT, unique substring replacement.
    Returns (new_source | None, note). None => could not apply safely (no change written)."""
    edits = _EDIT_RE.findall(patch_text or "")
    if not edits:
        return None, "no edit blocks parsed"
    out, applied = original, 0
    for old, new in edits:
        old_s = old.strip("\n")
        if not old_s.strip():
            continue
        cnt = out.count(old_s)
        if cnt == 1:
            out = out.replace(old_s, new.strip("\n"))
            applied += 1
        elif cnt == 0:
            return None, f"OLD block not found verbatim ({old_s.strip()[:40]!r})"
        else:
            return None, f"OLD block ambiguous, {cnt}x ({old_s.strip()[:40]!r})"
    if applied == 0 or out == original:
        return None, "patch produced no change"
    return out, f"{applied} edit(s)"


def _generate_fix(finding, original, target_rel, model, prev_error=None):
    """Produce the FIXED source (fix applied). Try a minimal patch first (works at any file size);
    fall back to a full-file rewrite for small files. `prev_error` = the compile error from a previous
    fix attempt, fed back so the model corrects it. Returns (fixed_source | None, note)."""
    ctx = (f"VULNERABILITY: {finding.get('vulnerability_title', '')}\n"
           f"VULNERABLE CODE:\n{_problem_text(finding)[:1200]}\n"
           f"RECOMMENDATION:\n{_rec_text(finding)[:1000]}\n\n"
           "IMPORTANT: use ONLY identifiers/functions that ALREADY EXIST in the file below. Do NOT "
           "invent helpers (e.g. do not call a canRedeem()/whenNotPaused()/_check() that isn't "
           "defined). If the recommendation implies a check, implement it INLINE with existing state, "
           "getters, or a plain require(...) condition. If a getter you need is NOT declared on a "
           "field's INTERFACE type (e.g. an `IERC4626` field has no `paused()`), do NOT call it on that "
           "field -- either use a member that IS declared, or make the SMALLEST change that fixes the "
           "described bug using only what compiles. Correctness of compilation is required.\n"
           + (f"YOUR PREVIOUS FIX FAILED TO COMPILE -- correct exactly this:\n{agent._truncate(prev_error)}\n\n"
              if prev_error else "\n")
           + f"--- FILE ({target_rel}) ---\n{original}\n\n")
    try:
        patch = agent.call_openai(model, _SYS_FIX_PATCH,
                                  [{"role": "user", "content": ctx + "Output ONLY the edit block(s)."}],
                                  temperature=0.1)
    except Exception as e:
        return None, f"fix-gen error: {str(e)[:60]}"
    fixed, note = _apply_patch(original, patch)
    if fixed is not None:
        return fixed, "patch " + note
    # Fallback: full-file rewrite -- only viable when the file is small enough to re-emit intact.
    try:
        full = agent.extract_solidity(agent.call_openai(model, _SYS_FIX_FULL,
                               [{"role": "user", "content": ctx + "Output the full corrected file only."}],
                               temperature=0.1))
    except Exception as e:
        return None, f"patch failed ({note}); full-file error: {str(e)[:40]}"
    if full and len(full) >= len(original) * 0.8 and full.strip() != original.strip():
        return full, "full-file rewrite"
    return None, f"fix not applied (patch: {note}; full-file: too short/identical)"


def _negative_control(finding, proj, target_rel, model, timeout, fix_repairs=3, only_tests=None):
    """SOUNDNESS gate: a real oracle FAILS on the buggy code and PASSES on the FIXED code.
    Apply the finding's recommended fix to the target contract, re-run the (already-written)
    oracle, then restore the original. If the fix doesn't COMPILE, feed the error back and retry
    (the model often adds one bogus identifier -- a repair loop recovers it). Returns (sound|None, note):
      True  -> oracle no longer confirms on the fixed code  => the confirmation is REAL
      False -> oracle STILL confirms after the fix           => spurious (fails regardless of bug)
      None  -> inconclusive (fix wouldn't apply/compile)     => cannot verify."""
    tpath = os.path.join(proj, target_rel)
    try:
        original = open(tpath).read()
    except OSError:
        return None, "target file unreadable"
    v, note, prev_err = None, "", None
    for fix_attempt in range(1, fix_repairs + 2):
        fixed, note = _generate_fix(finding, original, target_rel, model, prev_error=prev_err)
        if fixed is None:
            return None, note
        open(tpath, "w").write(fixed)
        try:
            # MUST use the SAME attribution filter as the buggy run, or the fixed run could be
            # judged on a different (inherited) test than the one that "confirmed".
            v, detail = run_forge_invariant(proj, "MandoInvariant", timeout,
                                            only_tests=only_tests)
        finally:
            open(tpath, "w").write(original)   # ALWAYS restore the real contract
        if v == "COMPILE_FAIL" and fix_attempt <= fix_repairs:
            prev_err = detail
            print(f"    [neg-control] fix attempt {fix_attempt} did not compile; retrying")
            continue
        break
    if v == "CONFIRMED":
        return False, "oracle STILL fails on the fixed contract (fails regardless of the bug)"
    if v == "STATIC_ONLY":
        return True, f"oracle fails on buggy code, holds on fixed code [{note}]"
    return None, f"inconclusive (fixed-version verdict: {v}; {note})"


# The model keeps emitting the invalid 2-arg `assert(cond, "msg")` despite the prompt rule -- fix it
# deterministically in the generated code (assertTrue is available via the forge Test base).
_ASSERT2_RE = re.compile(r'\bassert\s*\(\s*(.+?)\s*,\s*("(?:[^"\\]|\\.)*")\s*\)')


def _sanitize_solidity(code):
    return _ASSERT2_RE.sub(r'assertTrue(\1, \2)', code or "")


def _generate_one_candidate(finding, target_contract, base, proj, target_rel, model,
                            import_line, src, inv_path, max_repairs, timeout, base_temp=0.2):
    """One independent oracle candidate: a fresh prompt + its own compile/revert repair loop.
    Returns (result_or_None, cls, last_detail) where cls in
    {'verified','unverified','rejected','static','no_oracle'}. For 'no_oracle' the result is None
    (the candidate exhausted repairs without a usable oracle -> caller falls back to the floor)."""
    prompt = build_invariant_prompt(finding, target_contract, base, import_line, src,
                                    repo_dir=proj, target_rel=target_rel)
    # Lever #2: plan first (state -> ordered sequence -> trigger -> the exact invariant), THEN code
    # from the plan. Fixes the "reached the area but asserted the wrong thing / wrong order" failures.
    if PLAN_FIRST:
        try:
            plan = agent.call_openai(model, _SYS_PLAN, [{"role": "user", "content":
                        prompt + "\n\nProduce the PLAN now (no Solidity)."}], temperature=base_temp)
            messages = [
                {"role": "user", "content": prompt},
                {"role": "assistant", "content": "PLAN:\n" + plan},
                {"role": "user", "content":
                 "Now implement EXACTLY this plan as the `MandoInvariant` contract: the setup sequence "
                 "in order with the stated actors, the trigger, and the PROPERTY as the final "
                 "assertion (require() for the setup steps, assert only the bug property). Solidity only."},
            ]
        except Exception:
            messages = [{"role": "user", "content": prompt}]   # degrade to single-shot
    else:
        messages = [{"role": "user", "content": prompt}]
    last = ""
    for attempt in range(1, max_repairs + 2):
        temp = min(base_temp + (attempt - 1) * 0.2, 0.9)
        code = _sanitize_solidity(agent.extract_solidity(agent.call_openai(model, _SYS, messages, temperature=temp)))
        open(inv_path, "w").write(code)
        # A1: only OUR declared functions may decide the verdict (see declared_tests).
        owned = declared_tests(inv_path)
        verdict, detail = run_forge_invariant(proj, "MandoInvariant", timeout, only_tests=owned)
        if verdict == "COMPILE_FAIL" and attempt <= max_repairs:
            last = detail
            print(f"    [retry] MandoInvariant attempt {attempt}: compile failed")
            messages.append({"role": "assistant", "content": code})
            messages.append({"role": "user", "content":
                             f"That failed to compile:\n{agent._truncate(detail)}\n"
                             f"Only reference members that exist. Output the corrected "
                             f"`MandoInvariant` only."})
            continue
        if verdict == "ERROR" and attempt <= max_repairs:
            last = detail
            print(f"    [retry] MandoInvariant attempt {attempt}: {detail[:70]}")
            messages.append({"role": "assistant", "content": code})
            hint = (f"{detail}. A REVERT means your SETUP is wrong (not the bug). Fix it: use VALID "
                    f"parameters -- a price that is a MULTIPLE OF THE TICK SIZE, an amount above the "
                    f"minimum, a real token -- and act from an AUTHORIZED account (the base's users[] "
                    f"or its helper functions). If the revert is a MAX/limit/`Paused`/`Disabled` error on a "
                    f"funding/deposit/order step, you likely applied a RESTRICTIVE state too early: move the "
                    f"pause/shutdown/freeze to the END (right before the trigger) and do all funding, "
                    f"deposits and order-creation while the system is still OPEN. Every call BEFORE the "
                    f"final assert must succeed."
                    if "REVERT" in detail.upper() else
                    f"The oracle did not run: {detail}. Ensure MandoInvariant inherits the base, calls "
                    f"super.setUp() if it overrides setUp, and defines a test_repro/invariant_ function.")
            messages.append({"role": "user", "content": hint + " Output the corrected contract only."})
            continue
        if verdict == "STATIC_ONLY":
            return {"compiled": True, "verdict": verdict, "detail": detail, "attempts": attempt}, "static", last
        if verdict == "CONFIRMED":
            # NEGATIVE CONTROL: a real oracle must PASS once the bug is fixed. Verify before trusting.
            sound, note = _negative_control(finding, proj, target_rel, model, timeout,
                                            only_tests=owned)
            if sound is False:
                print(f"    [neg-control] REJECTED: {note}")
                return ({"compiled": True, "verdict": "DEPLOYED_NO_ORACLE",
                         "detail": "confirmation REJECTED by negative control: " + note,
                         "attempts": attempt}, "rejected", last)
            tag = "VERIFIED sound" if sound else f"unverified ({note})"
            print(f"    [neg-control] {tag}")
            return ({"compiled": True, "verdict": "CONFIRMED",
                     "detail": detail + f" | neg-control: {tag}", "attempts": attempt},
                    "verified" if sound else "unverified", last)
        # fell through on last attempt with COMPILE_FAIL/ERROR
        last = detail
        break
    return None, "no_oracle", last


def generate_and_run(finding, target_contract, base, proj, target_rel, model,
                     max_repairs, timeout, floor_only=False, best_of=1):
    """LLM writes an invariant inheriting `base` (placed NEXT TO the base so its
    imports/remappings resolve), compiled+run via forge test with a repair loop.
    floor_only: skip the LLM and just test base inheritability (no API).
    best_of>1: generate N independent candidates and STOP at the first negative-control-VERIFIED
    one (the free verifier makes this cheap); otherwise return the best-ranked fallback."""
    src = open(os.path.join(proj, target_rel)).read()
    base_dir = os.path.dirname(base["file"])
    import_line = f'import {{{base["contract"]}}} from "./{os.path.basename(base["file"])}";'
    inv_path = os.path.join(base_dir, "MandoInvariant.t.sol")
    scrub_generated(proj)

    if floor_only:
        open(inv_path, "w").write(_floor_src(import_line, base["contract"], base.get("pragma","^0.8.0")))
        # judge deployability on OUR floor function only -- an inherited base test failing says
        # nothing about whether the setUp() stood the system up.
        verdict, detail = run_forge_invariant(proj, "MandoInvariant", timeout,
                                              only_tests=declared_tests(inv_path))
        os.remove(inv_path) if os.path.exists(inv_path) else None
        ok = verdict in ("STATIC_ONLY", "CONFIRMED")
        return {"compiled": ok, "verdict": "BASE_DEPLOYS" if ok else "BASE_FAIL",
                "detail": detail if ok else detail[:200], "attempts": 0}

    # A real (verified) confirmation is the goal; rank the rest so N candidates keep the best fallback.
    _RANK = {"verified": 5, "unverified": 4, "static": 2, "rejected": 1, "no_oracle": 0}
    best, last = None, ""
    for cand in range(1, max(1, best_of) + 1):
        if best_of > 1:
            print(f"  [best-of-{best_of}] candidate {cand}/{best_of}", flush=True)
        scrub_generated(proj)   # fresh slate per candidate
        r, cls, last_c = _generate_one_candidate(
            finding, target_contract, base, proj, target_rel, model, import_line, src, inv_path,
            max_repairs, timeout, base_temp=min(0.2 + (cand - 1) * 0.3, 0.8))
        last = last_c or last
        if cls == "verified":
            return r            # best possible -- stop early, don't waste the remaining candidates
        if best is None or _RANK[cls] > best[0]:
            best = (_RANK[cls], r)

    if best and best[1] is not None:
        return best[1]          # best fallback (unverified confirm / static / rejected note)

    # No candidate produced a usable oracle -> floor: does the base at least deploy+fuzz?
    open(inv_path, "w").write(_floor_src(import_line, base["contract"], base.get("pragma","^0.8.0")))
    verdict, _ = run_forge_invariant(proj, "MandoInvariant", timeout,
                                     only_tests=declared_tests(inv_path))
    if verdict in ("STATIC_ONLY", "CONFIRMED"):
        return {"compiled": True, "verdict": "DEPLOYED_NO_ORACLE",
                "detail": "base deploys+fuzzes; bug-specific oracle failed", "attempts": max_repairs + 1}
    return {"compiled": False, "verdict": "HARNESS_FAILED", "detail": last[:200],
            "attempts": max_repairs + 1}


# --------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--findings-dir")
    ap.add_argument("--finding-file", help="run on exactly one finding JSON (bypasses sampling)")
    ap.add_argument("--sample", type=int)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--limit", type=int, default=6)
    ap.add_argument("--one-per-repo", action="store_true", default=True)
    ap.add_argument("--locate-only", action="store_true", help="static locate, no API/forge")
    ap.add_argument("--floor", action="store_true",
                    help="test base inheritability only (minimal invariant, NO API)")
    ap.add_argument("--no-install", action="store_true",
                    help="skip dependency auto-install (submodules/npm/pnpm/soldeer)")
    ap.add_argument("--dep-timeout", type=int, default=600, help="per-repo dep-install timeout")
    ap.add_argument("--model", default="gpt-4o")
    ap.add_argument("--no-rag", action="store_true",
                    help="disable RAG reference-oracle retrieval (for A/B baseline)")
    ap.add_argument("--no-plan", action="store_true",
                    help="disable lever #2 plan-first generation (for A/B baseline)")
    ap.add_argument("--best-of", type=int, default=1,
                    help="generate N independent oracle candidates, keep the first neg-control-verified one")
    ap.add_argument("--max-repairs", type=int, default=3)
    ap.add_argument("--clone-root", default="/tmp/mando_finding_repos")
    ap.add_argument("--clone-timeout", type=int, default=600)
    ap.add_argument("--test-timeout", type=int, default=900)
    ap.add_argument("--out", default=os.path.join(HERE, "foundry_report"))
    args = ap.parse_args()
    global PLAN_FIRST
    PLAN_FIRST = not args.no_plan

    if args.finding_file:
        d = json.load(open(args.finding_file))
        info = fuzz_finding.parse_source_url(d.get("source_url"))
        sel = [(args.finding_file, d, info)] if info else []
        if not sel:
            print("finding has no parseable github source_url"); return
    else:
        sel = fuzz_finding.select_findings(args.findings_dir, args.one_per_repo, args.limit,
                                           args.sample, args.seed)
    print(f"Selected {len(sel)} finding(s); locate-only={args.locate_only}\n")
    rows = []
    for i, (fpath, d, info) in enumerate(sel, 1):
        fid = d.get("id", os.path.basename(fpath))
        target = os.path.splitext(os.path.basename(info["path"]))[0]
        print(f"[{i}/{len(sel)}] {fid} {info['repo']} ({target}) ...", flush=True)
        rec = {"id": fid, "repo": info["repo"], "target": target}
        repo_dir, ok, _ = fuzz_finding.clone_repo(info, args.clone_root, args.clone_timeout)
        if not ok:
            rec.update(step="clone", verdict="CLONE_FAIL"); rows.append(rec)
            print(f"  [clone FAIL] {fid} {info['repo']}"); continue
        proj, synth = ensure_foundry_project(repo_dir, info["path"])
        if not proj:
            rec.update(step="build", verdict="NO_SOLIDITY_TESTS",
                       detail="Hardhat/Truffle repo (JS/TS tests) -- no Solidity setUp to inherit")
            rows.append(rec); print(f"  [no sol tests] {fid} {info['repo']}"); continue
        if synth:
            print(f"  [synth] {fid}: wrote foundry.toml (Solidity-test repo w/o one)", flush=True)
        base = find_test_base(repo_dir, target, os.path.join(repo_dir, info["path"]))
        if not base:
            rec.update(step="locate", verdict="NO_TEST_BASE",
                       detail="no repo test with setUp() reaches the target")
            rows.append(rec); print(f"  [no base]    {fid} {target}: no reusable test base"); continue
        rec.update(base_file=os.path.relpath(base["file"], repo_dir),
                   base_contract=base["contract"], target_var=base["target_var"],
                   matched=base.get("matched"), base_abstract=base["abstract"])
        retag = "" if base.get("matched") in (target, None) else f" [retargeted->{base['matched']}]"
        if args.locate_only:
            rec["verdict"] = "LOCATED"; rows.append(rec)
            print(f"  [located]    {fid} {target} -> {base['contract']} "
                  f"({rec['base_file']}) var={base['target_var']}{retag}"); continue
        deps = ensure_deps(repo_dir, proj, args.dep_timeout, do_install=not args.no_install)
        print(f"  [deps] {fid}: {deps}", flush=True)
        target_rel = os.path.relpath(os.path.join(repo_dir, info["path"]), proj)
        res = generate_and_run(d, target, base, proj, target_rel, args.model,
                               args.max_repairs, args.test_timeout, floor_only=args.floor,
                               best_of=args.best_of)
        rec.update(step="floor" if args.floor else "fuzz", **res)
        rows.append(rec)
        print(f"  [{res['verdict']:14s}] {fid} {target} via {base['contract']} "
              f"(attempts {res['attempts']}) -- {res.get('detail','')[:80]}")

    json.dump(rows, open(args.out + ".json", "w"), indent=2)
    from collections import Counter
    located = sum(1 for r in rows if r.get("base_contract"))
    verdicts = Counter(r.get("verdict") for r in rows)
    deployed = sum(1 for r in rows if r.get("verdict") in
                   ("CONFIRMED", "STATIC_ONLY", "DEPLOYED_NO_ORACLE", "BASE_DEPLOYS"))
    print("\n=== summary ===")
    print(f"  findings                 : {len(rows)}")
    print(f"  reusable test base found : {located}/{len(rows)}")
    print(f"  DEPLOYED + fuzzed        : {deployed}/{len(rows)}   (old Echidna path: ~1/6)")
    print(f"  CONFIRMED (real oracle)  : {verdicts.get('CONFIRMED', 0)}")
    print(f"  verdicts                 : {dict(verdicts)}")
    print(f"report -> {args.out}.json")


if __name__ == "__main__":
    main()
