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
import shutil
import subprocess
import sys
import time

BIN = os.path.dirname(sys.executable)          # my_mando/bin (has solc, solc-select)
os.environ["PATH"] = BIN + os.pathsep + os.environ.get("PATH", "")
_FOUNDRY_BIN = os.path.expanduser("~/.foundry/bin")   # forge, for project (multi-file) mode
if os.path.isdir(_FOUNDRY_BIN):
    os.environ["PATH"] = _FOUNDRY_BIN + os.pathsep + os.environ["PATH"]
SOLC = os.path.join(BIN, "solc")
SOLC_SELECT = os.path.join(BIN, "solc-select")
HERE = os.path.dirname(os.path.abspath(__file__))
GEN_DIR = os.path.join(HERE, "generated")
EXEMPLAR_DIR = os.path.join(HERE, "exemplars")

HARNESS_NAME = "EchidnaHarness"
PROMPT_VERSION = "v8"          # bump to invalidate cache when the prompt changes


_CONTRACT_RE = re.compile(r"\bcontract\s+([A-Za-z_]\w*)")
# models that reject the `temperature` parameter outright (Claude 5 family)
_NO_TEMPERATURE = set()
_FENCE_RE = re.compile(r"```(?:solidity)?\s*(.*?)```", re.DOTALL)


# ----------------------------------------------------------------------------- prompts
# Shared rules for every bug type. The per-bug strategy + exemplar are appended.
_COMMON_RULES = """\
GUARD ANY payable fallback/receive IN YOUR HARNESS. If your harness has a
`function () payable` (or `receive()`), its FIRST statement MUST be
`require(msg.sender == address(<the target contract>));`.
Echidna fuzzes YOUR harness's ABI, and its own fallback is part of that ABI. Every
sender has ether. So an unguarded fallback that updates state lets the fuzzer break
your assertion by sending ether directly -- without ever touching the target. That
oracle then fails on a CORRECT contract too and is rejected as unsound.
During a genuine reentrancy the target itself calls back, so msg.sender IS the
target and the guard does not block the exploit path.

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
- NEVER emit a placeholder. The `attack()` (or entry) function MUST make at least
  one REAL external call to the target -- no empty bodies, no commented-out calls.
  The oracle MUST read real state (never a constant `return true;`), so it can
  actually fail. A harness that deploys but exercises nothing is worthless.
- Only call functions/members that ACTUALLY EXIST in the target's interface shown
  in the task. Do NOT invent members and do NOT call internal helpers like `_mint`
  / `_transfer` / `_burn` (they are not externally callable). If the attacker needs
  a balance to begin, obtain it ONLY through the target's own PUBLIC entry point
  (a deposit/donate/buy-style function listed in the interface).
- PROVE YOUR SETUP WORKED -- end the constructor with `require(...)` checks that the
  exploit precondition ACTUALLY HOLDS. Setup code that compiles and runs can still
  achieve nothing (e.g. sending ETH to a helper that never forwards it to the target),
  and then the oracle silently holds and the bug is reported as absent. Make that
  failure LOUD instead:
      // reentrancy: there must be OTHER people's money to steal
      require(address(target).balance > deposited, "SETUP: no third-party funds");
      // access_control: the harness must NOT already be the privileged account
      require(target.owner() != address(this), "SETUP: harness is owner");
  A failing require in the CONSTRUCTOR aborts deployment, which is reported as a setup
  error and regenerated. Put these checks in the CONSTRUCTOR (a revert inside a fuzzed
  function is silently discarded by Echidna and proves nothing).
"""

# Per-bug: (strategy text, exemplar filename in EXEMPLAR_DIR)
STRATEGIES = {
    "reentrancy": ("""\
This is a REENTRANCY bug. Strategy:
- Deploy the target in the constructor. The target MUST hold MORE ETH than the
  attacker deposits -- otherwise there is nothing extra to drain and `withdrawn`
  can never exceed `deposited`. Seed OTHER victims' funds: either deploy a small
  `Victim` helper that deposits several ETH from its OWN address, or force-fund the
  target with extra ETH via a helper that `selfdestruct`s to it. THEN have the
  attacker make its own smaller deposit. (This is the single most common reason a
  reentrancy harness comes back STATIC_ONLY -- do not skip it.)
- Add a malicious fallback/receive that RE-ENTERS the vulnerable withdraw while
  receiving ETH (before the target decrements the attacker's balance). Re-enter as
  long as the target still has enough balance to pay out (`address(target).balance
  >= amount`); the extra balance is the victims' money you are draining.
- Track `deposited` (attacker's own deposit) and `withdrawn` (total received in the
  fallback) and assert `withdrawn <= deposited`. Reentrancy drains the victims too,
  so withdrawn > deposited => assertion FAILS => CONFIRMED.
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
- SPECIAL CASE -- selfdestruct / kill / suicide: the modern EVM (EIP-6780) does NOT
  delete a pre-existing contract's code, so you CANNOT detect the kill via
  `extcodesize` or `address(target) != 0` (both stay unchanged). The ONLY observable
  effect is that selfdestruct SENDS the target's ETH to the caller. So FORCE-FUND the
  target in the constructor via a helper that selfdestructs ETH into it (works even
  with no payable fallback), record the amount, then from an unprivileged caller
  invoke the kill and assert the funds were NOT drained:
      contract ForceFund { constructor(address payable t) public payable { selfdestruct(t); } }
      // harness constructor: (new ForceFund).value(5 ether)(address(uint160(address(target)))); funded = 5 ether;
      function attack() public { target.theKillFunction(); }   // unauthorized kill
      function checkFunds() public { assert(address(target).balance >= funded); }
  An unauthorized selfdestruct drains the target -> its balance drops below `funded`
  -> assertion FAILS -> CONFIRMED. (Adapt the payable-cast / constructor syntax to the
  target's Solidity version; in 0.4.x use a named constructor and `selfdestruct(t)`.)
""", "access_control.sol"),

    "arithmetic": ("""\
This is an ARITHMETIC bug: an integer overflow/underflow (pre-0.8, no SafeMath)
on a balance/counter via raw +/- with no bounds check. Strategy:
- DRIVE THE BOUNDARY EXPLICITLY -- do NOT rely on the fuzzer randomly finding the
  wrapping value. Random 256-bit search will essentially never hit an overflow of a
  MULTIPLICATION (e.g. `cnt * _value` wraps only for enormous `_value`). Call the
  vulnerable function directly with values chosen to wrap, e.g.
      uint256 HUGE = 2**255;                    // x2 overflows
      uint256 MAX  = uint256(0) - 1;            // 2**256-1 (0.4.x-safe way to write it)
      target.vulnFn(HUGE);  target.vulnFn(MAX);  target.vulnFn(MAX / 2 + 1);
  and for an array/count multiplication use a SMALL count with a HUGE per-item value
  (e.g. 2 receivers x 2**255). Also expose a fuzzable entry `attack(uint256 v)` so the
  fuzzer can still search around those seeds.
- CRITICAL: target THIS contract's ACTUAL vulnerable function and its OWN state
  variable. Read the provided source and the suspected vulnerable lines. The
  contract often has BOTH a safe function (e.g. `transfer` with a real check) AND
  the vulnerable one (often a suffix like `_intou`, or a useless check such as
  `require(bal - x >= 0)` on a uint). Call the VULNERABLE function and assert on
  ITS mapping via the matching public getter (e.g. `balances_intou14(...)`). Do
  NOT call the safe `transfer`/`balanceOf` or copy names from the example below.
- Deploy the target via a HELPER so the harness starts with NO balance, making it
  an attacker with nothing.
- The vulnerable balance mapping is usually PRIVATE (no getter), so do NOT try to
  read it. Use a GETTER-FREE oracle: capture the function's return value. Call the
  vulnerable spend/transfer from your zero balance and assert it does NOT succeed:
  `bool ok = target.transfer_intouX(addr, amt); assert(!ok);`. A 0-balance
  transfer that returns true only happens because of the underflow => CONFIRMED.
""", "arithmetic.sol"),

    "time_manipulation": ("""\
This is a TIME-MANIPULATION bug: logic depends on block.timestamp/now a miner can
nudge -- typically a value-gated game/payout that pays out when the timestamp
hits some value (e.g. `now % 15 == 0`). Echidna ADVANCES block.timestamp between
calls on its own. Strategy:
- Deploy the target. Do NOT pre-seed it via `transfer` -- the target usually has
  no payable fallback so that reverts in the constructor.
- The vulnerable function is usually PAYABLE and pays out on the timestamp
  condition. Read the EXACT required msg.value from the target (often 10 ether)
  and send that. The harness has plenty of ETH.
- Oracle: record any payout in a payable fallback (`won += msg.value`) and
  `assert(won == 0)` -- the attacker must NEVER win via the timestamp. Echidna
  warps time to the winning value, the payout fires, won != 0, assertion breaks
  => CONFIRMED. (Winning at all proves the timestamp control; profit is not
  required.)
- (If instead the time check is a simple view returning a favorable bool, just
  `assert(!target.theCheck())`.)
""", "time_manipulation.sol"),

    "unchecked_low_level_calls": ("""\
This is an UNCHECKED LOW-LEVEL CALL bug: the return value of call/send/delegatecall
is ignored, so a FAILED call is treated as success. Strategy:
- Deploy a small helper that REVERTS on receiving ETH (a payable fallback that
  reverts), and fund the target if it needs ETH to send.
- Make the target perform its unchecked call/send to that helper (the transfer
  will fail).
- Assert the target did NOT update state as if the call succeeded, e.g.
  `assert(target.credited(addressOfHelper) == 0)`. The ignored failure breaks the
  assertion => CONFIRMED.
""", "unchecked_low_level_calls.sol"),
}


def _rag_context(target_src, vuln_type):
    """Retrieved vulnerability knowledge from the team RAG service (see rag_client). Optional and
    fail-soft: any problem yields '' and generation proceeds exactly as before."""
    if not target_src:
        return ""
    try:
        import rag_client
        return rag_client.context_block(target_src, vuln_type)
    except Exception:
        return ""


def build_system_prompt(vuln_type, target_src=None, exclude_file=None):
    """Common rules + the per-bug strategy + a fixed exemplar, and (when available) a SECOND
    example that is a harness we have actually NEGATIVE-CONTROL VERIFIED for this bug type.
    The fixed exemplar teaches syntax/shape; the verified one is evidence of a setup that really
    produces a falsifiable oracle, plus retrieved knowledge from the team RAG service."""
    strat, exemplar_file = STRATEGIES.get(vuln_type, STRATEGIES["reentrancy"])
    try:
        exemplar = open(os.path.join(EXEMPLAR_DIR, exemplar_file)).read()
    except OSError:
        exemplar = "// (exemplar unavailable)"
    proven = _rag_context(target_src, vuln_type)
    return (_COMMON_RULES + "\n" + strat
            + "\nA COMPLETE working example for a DIFFERENT contract follows. "
            "Mimic its structure and 0.4 syntax:\n\n" + exemplar + proven)


def _pick_focus(src, names):
    """The concrete contract most likely to be the target = the one with the
    largest body (in a flattened file the main contract dominates)."""
    best, bestlen = None, -1
    for n in dict.fromkeys(names):
        b = _decl_body(src, n)
        if b is not None and len(b) > bestlen:
            best, bestlen = n, len(b)
    return best or (names[-1] if names else None)



# --------------------------------------------------------------------- leakage
# SmartBugs-curated contracts carry the answer inline:
#     * @vulnerable_at_lines: 27
#     // <yes> <report> REENTRANCY
# Those markers exist so researchers can SCORE a run. Feeding them to the model
# that writes the test means handing over the answer key, and every detection
# number measured that way is inflated by an unknown amount.
#
# Worse for this project specifically: the thesis is "MANDO flags -> the fuzzer
# confirms". If the fuzzer is given the true line instead of MANDO's prediction,
# the two-stage architecture is not being tested at all.
#
# Stripped from the in-memory COPY only; the dataset file is never written (same
# contract as relax_pragma/assemble). Line NUMBERS are preserved -- the marker
# text is blanked in place rather than the line deleted -- so any line-based
# reasoning downstream still lines up with the original file.
_GT_MARKER_RE = re.compile(r"//\s*<yes>\s*<report>.*$", re.M)
_GT_HEADER_RE = re.compile(r"@vulnerable_at_lines\s*:.*$", re.M)

STRIP_GROUND_TRUTH = os.environ.get("MANDO_KEEP_GROUND_TRUTH", "") == ""


def strip_ground_truth(src):
    """Remove inline ground-truth annotations, preserving line count.

    Set MANDO_KEEP_GROUND_TRUTH=1 to disable (for a deliberate leak-magnitude
    experiment only -- never for a reported number).
    """
    if not STRIP_GROUND_TRUTH or not src:
        return src
    src = _GT_MARKER_RE.sub("//", src)
    src = _GT_HEADER_RE.sub("", src)
    return src


def build_user_prompt(target):
    src = strip_ground_truth(open(target["source_path"]).read())
    names = _CONTRACT_RE.findall(src)
    focus = _pick_focus(src, names)
    iface = extract_interface(src, focus)
    hint = type_aware_hint(declaration_kind(src, focus), focus) if focus else ""
    return (
        f"Target file: {target['contract']}\n"
        f"Pragma: {target['pragma']}\n"
        f"Contract names defined in the source: {names}\n"
        f"Main contract to attack: {focus}\n"
        f"Static analyzer's suspected vulnerable lines: "
        f"{target['candidate_lines']}\n\n"
        + (hint + "\n\n" if hint else "")
        + f"===== CALLABLE INTERFACE of {focus} (only call what is listed here) =====\n"
        f"{iface}\n"
        f"===== END INTERFACE =====\n\n"
        f"===== TARGET SOURCE (already in the file above your harness) =====\n"
        f"{src}\n"
        f"===== END TARGET SOURCE =====\n\n"
        f"Write the `{HARNESS_NAME}` contract now. Solidity only, no fences."
    )


# ----------------------------------------------------------------------------- llm
_OPENAI_MAX_TRIES = 4


USAGE_LOG = os.environ.get("MANDO_USAGE_LOG",
                          os.path.join(os.path.dirname(os.path.abspath(__file__)), "usage.jsonl"))


def _log_usage(model, resp):
    """Append one line per API call so run cost is recoverable afterwards.

    Nothing recorded token counts before this, so the cost of a completed
    benchmark could only be estimated from artefact sizes. Fail-soft: a
    logging problem must never abort a generation."""
    try:
        u = getattr(resp, "usage", None)
        if u is None:
            return
        with open(USAGE_LOG, "a") as fh:
            fh.write(json.dumps({
                "model": model,
                "in": getattr(u, "prompt_tokens", None),
                "out": getattr(u, "completion_tokens", None),
                "total": getattr(u, "total_tokens", None),
            }) + "\n")
    except Exception:
        pass


def call_openai(model, system, messages, temperature=0.2):
    """Call the chat API with retry/backoff on transient errors and validation
    of the response. Permanent errors (auth/bad-request) propagate immediately."""
    from openai import OpenAI
    import openai as _oa
    client = OpenAI()  # reads OPENAI_API_KEY (+ OPENAI_BASE_URL, so a Claude endpoint works too)
    msgs = [{"role": "system", "content": system}] + messages
    # Claude 5+ REJECTS `temperature` ("deprecated for this model"), while gpt-4o and Claude 4.x
    # require it for our diversity mechanism (the repair loop escalates 0.2->0.4->0.6->0.8 and
    # best-of-N varies the base temp). Send it only where it is accepted, and remember a rejection
    # so one 400 does not cost a call on every subsequent attempt.
    kwargs = {} if model in _NO_TEMPERATURE else {"temperature": temperature}
    last = None
    for t in range(1, _OPENAI_MAX_TRIES + 1):
        try:
            resp = client.chat.completions.create(model=model, messages=msgs, **kwargs)
            _log_usage(model, resp)
        except _oa.BadRequestError as e:
            if "temperature" in str(e).lower() and "deprecat" in str(e).lower():
                _NO_TEMPERATURE.add(model)          # learn it once, for the rest of the run
                kwargs = {}
                continue
            raise
        except (_oa.RateLimitError, _oa.APITimeoutError,
                _oa.APIConnectionError, _oa.InternalServerError) as e:
            last = e
            wait = 2 ** t * 5  # 10/20/40/80s
            print(f"    (OpenAI {type(e).__name__}; "
                  f"retry {t}/{_OPENAI_MAX_TRIES} in {wait}s)")
            time.sleep(wait)
            continue
        content = resp.choices[0].message.content if resp.choices else None
        if content and content.strip():
            return content
        last = ValueError("empty content")
        print(f"    (OpenAI empty response; retry {t}/{_OPENAI_MAX_TRIES})")
        time.sleep(2)
    raise RuntimeError(f"OpenAI call failed after {_OPENAI_MAX_TRIES} tries: {last}")


def extract_solidity(text):
    """Strip markdown fences if the model added them anyway."""
    m = _FENCE_RE.search(text)
    return (m.group(1) if m else text).strip()


# ----------------------------------------------------------------------------- solc
_FALLBACK = {"0.4": "0.4.25", "0.5": "0.5.11", "0.8": "0.8.0"}
_INSTALLED = set()
ECHIDNA_MIN_SOLC = (0, 4, 25)   # Echidna refuses any solc older than 0.4.25


def pragma_to_solc(pragma):
    """Pick a concrete solc version that satisfies the pragma.
    - Caret/range pragma (^0.4.0, >=0.4.x): use a recent known-good version of
      that minor line (0.4.0 itself is too old to compile most 0.4 contracts).
    - Exact pin (0.4.21): use that exact version.
    Any 0.4.x below 0.4.25 is floored to 0.4.25: it still compiles, but Echidna
    refuses to RUN solc older than 0.4.25.
    """
    p = (pragma or "").strip()
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", p)
    if not m:
        return "0.4.25"
    exact = f"{m.group(1)}.{m.group(2)}.{m.group(3)}"
    minor_line = f"{m.group(1)}.{m.group(2)}"
    is_range = any(op in p for op in "^~><=")
    chosen = _FALLBACK.get(minor_line, exact) if is_range else exact
    # Echidna can't run solc < 0.4.25; bump 0.4.x up (0.4.x stays compatible).
    if minor_line == "0.4" and tuple(int(x) for x in chosen.split(".")) < ECHIDNA_MIN_SOLC:
        return "0.4.25"
    return chosen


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


def runtime_check(sol_path, solc_version, test_limit, timeout, corpus_dir=None):
    """Run echidna briefly to confirm the harness actually DEPLOYS and RUNS
    (compiling is not enough -- many harnesses revert in their constructor).
    Returns (verdict, detail) with verdict in {CONFIRMED, STATIC_ONLY, ERROR}.
    If corpus_dir is given, runs with the coverage config so coverage can be read
    back afterwards (used by the coverage-guided repair loop, Track C).
    Reuses run_echidna's text parser so the two stay in sync."""
    import run_echidna as _re
    subprocess.run([SOLC_SELECT, "use", solc_version],
                   capture_output=True, text=True)
    config = _re.COVERAGE_CONFIG if corpus_dir else _re.DEFAULT_CONFIG
    cmd = [_re.ECHIDNA, sol_path, "--contract", HARNESS_NAME,
           "--config", config, "--format", "text",
           "--test-limit", str(test_limit)]
    if corpus_dir:
        cmd += ["--corpus-dir", corpus_dir]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return "TIMEOUT", f"echidna timed out after {timeout}s"
    return _re.classify(proc.stdout, proc.stderr)


def _runtime_feedback(detail):
    setup_hint = ""
    if "SETUP:" in (detail or ""):
        # our own constructor precondition tripped -- the setup silently achieved nothing
        setup_hint = (
            "\nIMPORTANT: the failing require is one of YOUR OWN `SETUP:` preconditions. The "
            "harness compiled and ran, but the state it was supposed to build was NEVER actually "
            "established -- e.g. ETH was sent to a helper contract that never forwarded it into "
            "the target, or a deposit call moved internal token balances rather than real ETH. "
            "Do not weaken or delete the require: fix the SETUP so the precondition genuinely "
            "holds. Verify the money/authority actually lands where you need it (check the "
            "target's own deposit entry point in the interface above, and use `.value(...)` on "
            "the call that credits the target).\n")
    return ("That harness COMPILED but Echidna could not run it: it reverted "
            "during deploy/setup, so no fuzzing happened. This usually means the "
            "constructor/setup does not satisfy the target's preconditions (a "
            "require that fails, a prior call the target needs, or a wrong ETH "
            "value). Fix the harness so it deploys cleanly and the attack path is "
            f"reachable.{setup_hint} Echidna error/trace:\n{detail}\n\n"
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


# ------------------------------------------------------- hollow-harness detector
# A harness can COMPILE and DEPLOY yet exercise NOTHING (empty attack(), an
# always-true invariant, a commented-out call). That yields a misleading
# STATIC_ONLY at ~0% coverage -- a "no bug found" that tested nothing. This is a
# static detector for that failure mode. It is a MEASUREMENT helper for now
# (used by the eval scorecard); it can later be promoted to a generation gate
# that forces a retry (plan Track A). It is intentionally CONSERVATIVE -- it only
# flags clear duds, to keep false positives ~0 on real harnesses.
_PLACEHOLDER_RE = re.compile(r"placeholder|your\s+(?:attack|exploit)\s+here|\bTODO\b", re.I)


def _strip_sol_comments(code):
    code = re.sub(r"/\*.*?\*/", "", code, flags=re.DOTALL)
    code = re.sub(r"//[^\n]*", "", code)
    return code


def _named_fn_bodies(code):
    """(name, body) for each `function NAME(...) ... { ... }` via brace matching."""
    out = []
    for m in re.finditer(r"function\s+(\w+)\s*\(", code):
        name = m.group(1)
        b = code.find("{", m.end())
        if b < 0:
            continue
        depth, j = 0, b
        while j < len(code):
            if code[j] == "{":
                depth += 1
            elif code[j] == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        out.append((name, code[b + 1:j]))
    return out


def _body_is_empty(body):
    """True if the body has no executable statement (no call, assignment, or
    value-return) -- i.e. only whitespace and/or comments were stripped away."""
    b = body.strip()
    if not b:
        return True
    return (not re.search(r"[\w\])]\s*\(", b) and "=" not in b
            and not re.search(r"\breturn\b\s+\S", b))


def hollow_harness_check(harness_src):
    """Return (is_hollow: bool, reason: str) for a generated harness's OWN source
    (pass just the harness contract, not the assembled target+harness file)."""
    if not harness_src or not harness_src.strip():
        return True, "empty harness source"
    code = _strip_sol_comments(harness_src)
    fns = _named_fn_bodies(code)
    action = [(n, b) for n, b in fns
              if n.lower().startswith(("attack", "exploit", "test", "run", "go"))]
    oracle = [(n, b) for n, b in fns if n.lower().startswith("echidna")]

    # H1: an explicit action entry point exists but every one is empty -> nothing
    # is ever called (the classic commented-out `// target.vulnFn();` stub).
    if action and all(_body_is_empty(b) for _, b in action):
        why = "all action entry points empty"
        if _PLACEHOLDER_RE.search(harness_src):
            why += " (placeholder/commented-out body)"
        return True, why

    # H2: no functional oracle -- no `assert(` anywhere AND either no property
    # function at all, or every echidna_ property is a literal `return true/false`
    # that reads no state (so it can never fail no matter what the fuzzer does).
    has_assert = re.search(r"\bassert\s*\(", code) is not None
    trivial_oracle = bool(oracle) and all(
        re.fullmatch(r"\s*return\s+(?:true|false)\s*;\s*", b) for _, b in oracle)
    if not has_assert and (trivial_oracle or not oracle):
        detail = "trivial echidna_ property" if oracle else "no property fn"
        return True, f"no functional oracle (no assert; {detail})"

    return False, ""


# --------------------------------------------------- falsifiability gate (measured 2026-07-28)
# A harness can compile, deploy, drive the target and still be USELESS because its assertion is
# mathematically unfalsifiable in the world the constructor built. Measured on SmartBugs ground
# truth: 9 of 10 misses had the fuzzer REACH the annotated bug line (69-100% coverage) and the
# oracle still held. The dominant concrete cause for reentrancy: the attacker is the ONLY depositor,
# so `withdrawn <= deposited` can never break -- there is no third-party money to steal. _COMMON_RULES
# already tells the model to seed victim funds; it ignores it. Enforce in code, not in prose (same
# lesson as the assert() sanitiser and the duplicate-pragma stripper).
_VICTIM_FUND_RE = re.compile(
    r"new\s+\w*(?:victim|helper|funder|forcefund|seed)\w*"        # deploys a victim/funder helper
    r"|selfdestruct\s*\("                                          # force-funds the target
    r"|\.value\s*\(\s*[^)]*\)\s*\(\s*\)\s*;\s*//\s*victim",        # explicit victim-funded call
    re.I)
_ONLY_DEPOSITOR_HINT = re.compile(r"\bdeposited\s*=", re.I)


def unfalsifiable_check(harness_src, vuln_type):
    """(is_unfalsifiable, reason) -- can this oracle EVER fail given how the harness sets up?

    Only claims a problem for shapes we have measured; silent for everything else."""
    if not harness_src or vuln_type != "reentrancy":
        return False, ""
    code = _strip_sol_comments(harness_src)
    # the classic drain oracle: withdrawn <= deposited  (or total/balance variants)
    drain_oracle = re.search(r"assert\s*\(\s*\w*(?:withdraw|received|got|total)\w*\s*<=?\s*"
                             r"\w*(?:deposit|sent|paid|funded)\w*", code, re.I)
    if not drain_oracle:
        return False, ""
    # ...is anyone OTHER than the attacker putting money in?
    if _VICTIM_FUND_RE.search(code):
        return False, ""
    return True, ("the attacker is the only depositor, so the target never holds more than the "
                  "attacker put in -- `withdrawn <= deposited` cannot be broken by any call "
                  "sequence, no matter how well the re-entrancy works")


def _unfalsifiable_feedback(why):
    return ("That harness compiles and re-enters, but its ASSERTION CAN NEVER FAIL: " + why + ".\n"
            "Reentrancy steals OTHER people's money, so the target MUST hold more ETH than the "
            "attacker deposited BEFORE the attack. Fix the constructor to seed third-party funds, "
            "e.g.\n"
            "    contract Victim { function Victim(address t) public payable "
            "{ Target(t).deposit.value(msg.value)(); } }\n"
            "    // harness ctor: (new Victim).value(5 ether)(address(target));   // victim money\n"
            "    target.deposit.value(1 ether)();  deposited = 1 ether;           // attacker\n"
            "or force-fund the target with a helper that `selfdestruct`s ETH into it when it has no "
            "payable deposit entry point. Also re-enter while the target can still PAY "
            "(`address(target).balance >= amountBeingWithdrawn`), not while it merely holds your own "
            "deposit.\n\n"
            f"Output the corrected `{HARNESS_NAME}` contract only.")


# ------------------------------------------------ exploitability pre-filter (measured 2026-07-28)
# Several curated benchmark contracts illustrate a vulnerability PATTERN for a human reader but are
# not dynamically exploitable in isolation. Counting those as pipeline failures is wrong, and tuning
# against them is worse. Measured examples:
#   reentrancy_cross_function.sol -- private balances, NO deposit fn and NO payable fallback, so
#     userBalances[x] is permanently 0 and withdrawBalance() always sends 0. Untriggerable.
#   integer_overflow_1.sol        -- `uint private sellerBalance` with no getter; the file even ships
#     the intended assertion COMMENTED OUT. The overflow happens but is unobservable externally.
#   mycontract.sol                -- guarded by `tx.origin`, which Echidna cannot forge.
_PAYABLE_RE = re.compile(r"function[^{;]*\bpayable\b|\bfunction\s*\(\s*\)\s*[^{;]*payable")
_DEPOSIT_RE = re.compile(r"function\s+(deposit|buy|donate|fund|invest|stake|play|bet|mint|add)\b", re.I)
_VALUE_BUGS = {"reentrancy"}



def _payable_fallback_bodies(code):
    """Bodies of every payable fallback/receive, by BRACE MATCHING.

    A regex like `\\{(.*?)\\n    \\}` looks reasonable and is wrong: an empty
    single-line body `{}` has no newline-indented closing brace, so the match runs
    past it and swallows the following contract. That produced a false positive on
    our own reentrancy exemplar. Count braces instead.
    """
    out = []
    for m in re.finditer(r"function\s*(?:\(\s*\)|receive\s*\(\s*\))[^{;]*payable[^{;]*\{", code):
        i = m.end() - 1           # at the opening brace
        depth, j = 0, i
        while j < len(code):
            if code[j] == "{":
                depth += 1
            elif code[j] == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        out.append(code[i + 1:j])
    return out


def contaminated_check(harness_src):
    """(is_contaminated, reason) -- can the FUZZER move the state this oracle
    asserts on, without going through the target?

    Echidna fuzzes the harness's own ABI, and ABI.hs PREPENDS the fallback
    pseudo-signature to the callable set, so `function () payable` on the harness
    is a legitimate fuzz target. Every sender is funded (balanceAddr) and maxValue
    defaults to 100 ETH, so the fuzzer can send ether straight to the harness. If
    the fallback then mutates state that an assertion reads, the assertion breaks
    for free -- and breaks on a CORRECTLY FIXED contract too, so the negative
    control rejects what may have been a real detection.

    Measured on 97 generated harnesses: 22 of 39 that failed the negative control
    had this shape, versus 7 of 58 that passed (Fisher exact p=0.000004, OR 9.4).
    Patching the guard in and re-running recovered the detection in every case
    tested.

    This is the counterpart to unfalsifiable_check(): that one rejects an oracle
    that can NEVER fire; this one rejects an oracle that fires TOO EASILY.

    Deliberately conservative -- only flags a payable fallback/receive that writes
    storage with no msg.sender comparison and no require(). Silent otherwise.
    """
    if not harness_src:
        return False, ""
    code = _strip_sol_comments(harness_src)
    for body in _payable_fallback_bodies(code):
        mutates = re.search(r"\b\w+\s*(\+=|-=|=(?!=))", body)
        guarded = ("msg.sender ==" in body) or ("require(" in body)
        if mutates and not guarded:
            return True, ("payable fallback mutates harness state with no "
                          "`require(msg.sender == address(<target>))` guard, so the "
                          "fuzzer can trip the oracle by sending ether directly")
    return False, ""


def _contaminated_feedback(why):
    return (f"Your harness is FALSIFIABLE WITHOUT THE BUG: {why}.\n"
            "Echidna fuzzes your harness's own ABI, including its fallback, and every "
            "sender has ether. Add `require(msg.sender == address(<target>));` as the "
            "FIRST statement of the payable fallback, so only ether sent BY THE TARGET "
            "is counted. During a real reentrancy the target is the caller, so this does "
            "not block the exploit. Regenerate the harness with that guard.")


def exploitability_check(target_src, vuln_type, annotated_lines=None):
    """(status, reason). status: 'ok' | 'not_exploitable' | 'not_observable' | 'not_fuzzable'.

    Conservative on purpose -- only reports a blocker for shapes we have measured. A false
    'ok' merely means we try and possibly miss; a false blocker would hide a real capability."""
    src = _strip_sol_comments(target_src or "")

    # (1) tx.origin-guarded: Echidna fuzzes from fixed senders and cannot forge tx.origin.
    if re.search(r"\btx\.origin\b", src):
        return "not_fuzzable", ("guarded by tx.origin; exploiting it needs a privileged victim to "
                                "call an attacker contract -- Echidna cannot forge tx.origin")

    # (2) VALUE-based bug with no way for ETH to enter -> the vulnerable path can never carry funds.
    if vuln_type in _VALUE_BUGS and not (_PAYABLE_RE.search(src) or _DEPOSIT_RE.search(src)):
        return "not_exploitable", ("no payable function and no deposit-style entry point, so the "
                                   "contract can never hold user funds; the drain path always "
                                   "moves 0 and cannot be exploited")

    # (3) the mutated state is PRIVATE with no getter -> nothing external can observe the bug.
    privs = re.findall(r"\b(?:uint\d*|int\d*|mapping\s*\([^)]*\))\s+private\s+(\w+)", src)
    if privs:
        observable = False
        for v in privs:
            # Observable only if the value actually LEAVES the contract: an explicit
            # `return <v>`, an event carrying it, or a public twin. A function that merely
            # declares `returns (bool)` and mentions the variable is NOT a getter -- e.g.
            # `function add(uint value) returns (bool) { sellerBalance += value; }` returns
            # nothing at all, so the mutated state stays invisible.
            if re.search(rf"\breturn\s+[^;]*\b{v}\b", src) \
               or re.search(rf"\b(?:emit\s+)?\w+\s*\([^)]*\b{v}\b[^)]*\)\s*;", src) and \
                    re.search(rf"\bevent\s+\w+", src) \
               or re.search(rf"\b\w+\s+public\s+{v}\b", src):
                observable = True
                break
        if not observable and len(privs) == len(set(privs)):
            return "not_observable", (f"the mutated state ({', '.join(privs[:3])}) is private with "
                                      f"no getter/return/event, so no external harness can assert "
                                      f"on it")
    return "ok", ""


def _hollow_feedback(why):
    return ("That harness COMPILES but exercises NOTHING (" + why + "). A harness "
            "that deploys but never drives the target is useless -- it always reports "
            "'no bug' no matter what. Fix it: the entry point (attack/test) MUST make "
            "at least one REAL external call to the target contract, and the oracle "
            "MUST be an `assert(...)` (or an echidna_ property) that reads real state "
            "so it can actually FAIL when the bug fires. No empty bodies, no "
            "commented-out calls, no `return true;` placeholders.\n\n"
            f"Output the corrected `{HARNESS_NAME}` contract only.")


# ----------------------------------------------- interface & type extraction (Track A)
# Give the model the target's REAL callable surface (signatures + public getters +
# the declaration kind) instead of only a source blob, so it stops inventing members
# that don't exist and knows a struct/library can't be `new`'d.
_KIND_RE_TMPL = r"\b(abstract\s+contract|contract|library|interface|struct)\s+{}\b"


def declaration_kind(src, name):
    """'contract' | 'library' | 'interface' | 'abstract' | 'struct' | None."""
    if not name:
        return None
    m = re.search(_KIND_RE_TMPL.format(re.escape(name)), src)
    if not m:
        return None
    k = m.group(1)
    return "abstract" if k.startswith("abstract") else k


def _decl_body(src, name):
    """The `{...}` body of a named contract/library/interface via brace matching."""
    m = re.search(r"\b(?:abstract\s+contract|contract|library|interface)\s+"
                  + re.escape(name) + r"\b", src)
    if not m:
        return None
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
                break
        j += 1
    return src[b + 1:j]


def extract_interface(src, focus=None, max_fns=40):
    """Compact 'here is exactly what you can call' block for the prompt: the focus
    contract's constructor + public/external function signatures + public state
    getters. Regex-based (robust across solc versions); approximate but informative."""
    body = _decl_body(src, focus) if focus else None
    if body is None:
        body = src
    lines = []
    ctor = re.search(r"\bconstructor\s*\(([^)]*)\)([^{;]*)", body)
    if ctor:
        lines.append(f"constructor({ctor.group(1).strip()}) {ctor.group(2).strip()}".strip())
    elif focus:
        # 0.4.x style constructor = a function named like the contract
        old = re.search(r"\bfunction\s+" + re.escape(focus) + r"\s*\(([^)]*)\)([^{;]*)", body)
        if old:
            lines.append(f"constructor/{focus}({old.group(1).strip()}) {old.group(2).strip()}".strip())
    seen = set()
    for m in re.finditer(r"\bfunction\s+(\w+)\s*\(([^)]*)\)([^{;]*)", body):
        name, params, tail = m.group(1), m.group(2).strip(), " ".join(m.group(3).split())
        if name in seen:
            continue
        seen.add(name)
        # only surface functions a harness can call from outside
        if re.search(r"\b(private|internal)\b", tail):
            continue
        lines.append(f"function {name}({params}) {tail}".strip())
        if len(lines) >= max_fns:
            lines.append("... (more functions omitted)")
            break
    getters = []
    for m in re.finditer(r"\b(uint\d*|int\d*|address|bool|bytes\d*|string|"
                         r"mapping\s*\([^;{}]*?\))\s+public\s+"
                         r"(?:constant\s+|immutable\s+)?(\w+)", body):
        getters.append(f"{m.group(2)}  // public {m.group(1)} -> getter {m.group(2)}(...)")
    out = "\n".join(lines) if lines else "(no public functions parsed)"
    if getters:
        out += "\nPublic state (auto-getters):\n" + "\n".join(getters[:20])
    return out


def _target_fn_lines(src):
    """{function_name: set(1-indexed line numbers of its body)} via brace matching."""
    out = {}
    for m in re.finditer(r"\bfunction\s+(\w+)\s*\(", src):
        name = m.group(1)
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
        s = src.count("\n", 0, b) + 1
        e = src.count("\n", 0, j) + 1
        out.setdefault(name, set()).update(range(s, e + 1))
    return out


def coverage_gap(corpus_dir, only_file, target_src):
    """(pct, [uncovered_fn_names]) for the target. A function is 'uncovered' if it
    has executable lines in the report but NONE of them were hit. Drives Track C."""
    import glob
    lcovs = glob.glob(os.path.join(corpus_dir, "covered.*.lcov")) if corpus_dir else []
    if not lcovs:
        return (0.0, [])
    lcov = max(lcovs, key=os.path.getmtime)
    hit, total, keep = set(), set(), True
    for ln in open(lcov):
        if ln.startswith("SF:"):
            keep = (only_file is None) or (only_file in ln)
        elif ln.startswith("DA:") and keep:
            parts = ln[3:].strip().split(",")
            if len(parts) < 2:
                continue
            try:
                n = int(parts[0])
            except ValueError:
                continue
            total.add(n)
            if parts[1].strip() != "0":
                hit.add(n)
    pct = 100.0 * len(hit) / len(total) if total else 0.0
    uncovered = [name for name, lines in _target_fn_lines(target_src).items()
                 if (lines & total) and not (lines & hit)]
    return (pct, uncovered)


def _coverage_feedback(pct, uncovered_fns):
    fns = ", ".join(uncovered_fns[:12]) if uncovered_fns else "the vulnerable code path"
    return (f"That harness runs but only exercised {pct:.0f}% of the target -- it is "
            f"NOT reaching the vulnerable logic, so a 'no bug' result is untrustworthy. "
            f"These target functions were NEVER executed: {fns}. Rewrite the harness to "
            f"CALL them and set up whatever state they require (deposits, approvals, "
            f"roles, prior calls, the right msg.value) so the fuzzer can reach the bug. "
            f"Keep a real assert-based oracle.\n\n"
            f"Output the corrected `{HARNESS_NAME}` contract only.")


def type_aware_hint(kind, name):
    """Guidance when the 'target' is not a plain deployable contract."""
    if kind == "struct":
        return (f"IMPORTANT: `{name}` is a STRUCT, not a contract -- you CANNOT `new "
                f"{name}`. Write a wrapper contract that declares a `{name}` in storage "
                f"and calls the library/free functions that operate on it (find the "
                f"library that `using ... for {name}` or takes `{name}` as a parameter), "
                f"then assert on the resulting state.")
    if kind == "library":
        return (f"IMPORTANT: `{name}` is a LIBRARY -- you CANNOT deploy it. Call its "
                f"functions as `{name}.fn(...)` (or `using {name} for T`) on state your "
                f"wrapper owns, and assert on that state.")
    if kind in ("interface", "abstract"):
        return (f"IMPORTANT: `{name}` is an {kind} type -- you CANNOT deploy it directly. "
                f"Deploy the concrete contract that implements/uses it, or a minimal "
                f"implementation, then drive it.")
    return ""


# ----------------------------------------------------------------------------- agent
def _truncate(text, max_lines=12, max_chars=1500):
    """Trim long compiler output before feeding it back to the LLM."""
    out = "\n".join((text or "").splitlines()[:max_lines])
    return out[:max_chars] + ("\n... (truncated)" if len(out) > max_chars else "")


_PRAGMA_LINE = re.compile(r"^([ \t]*pragma\s+solidity\s*)([^;]+)(;)", re.M)


def relax_pragma(src, solc_v):
    """Make the file's pragma ACCEPT the compiler we are going to use.

    Echidna refuses to run solc < 0.4.25, so pragma_to_solc floors old 0.4.x contracts up to
    0.4.25. But a file pinned `pragma solidity 0.4.24;` is then rejected outright --
    "Source file requires different compiler version" -- so the target never compiles, every
    repair attempt fails identically, and the run is misreported as HARNESS_FAILED even though
    the contract is fine (it compiles cleanly under 0.4.24, and 0.4.24 -> 0.4.25 is a patch bump).

    We only ever RELAX (exact pin -> caret on the compiler we use); we never change the language
    version line to a different minor, and we leave range pragmas alone."""
    m = _PRAGMA_LINE.search(src or "")
    if not m or not solc_v:
        return src, None
    want = m.group(2).strip()
    if re.search(r"[\^~><=]", want):
        return src, None                       # already a range -> nothing to relax
    try:
        pin = tuple(int(x) for x in want.split("."))
        use = tuple(int(x) for x in solc_v.split("."))
    except ValueError:
        return src, None
    if pin == use or pin[:2] != use[:2]:
        return src, None                       # same version, or different minor line -> don't touch
    return (_PRAGMA_LINE.sub(rf"\1^{solc_v}\3", src, count=1),
            f"{want} -> ^{solc_v}")


def assemble(target_source, harness_code, solc_v=None):
    """Target source + generated harness in ONE file. If the target is pinned to a compiler we
    cannot use (see relax_pragma), relax the pragma in THIS COMBINED COPY only -- the dataset
    file on disk is never modified.

    The harness must NOT carry its own pragma: a single combined file needs exactly one, at the
    top. The model is told this but frequently copies the target's pinned pragma anyway, which
    re-introduces the very version conflict relax_pragma just removed (a SECOND
    "Source file requires different compiler version" further down the file). Strip it here rather
    than relying on the prompt -- same reasoning as the assert() sanitiser."""
    src = target_source
    if solc_v:
        src, note = relax_pragma(src, solc_v)
        if note:
            print(f"  [pragma] relaxed {note} (Echidna needs >= {ECHIDNA_MIN_SOLC[0]}."
                  f"{ECHIDNA_MIN_SOLC[1]}.{ECHIDNA_MIN_SOLC[2]}); dataset file untouched")
    h = _PRAGMA_LINE.sub(r"// [pragma removed -- file already declares one]", harness_code.strip())
    # a stray SPDX in the appended half is also a duplicate; keep the target's
    h = re.sub(r"^\s*//\s*SPDX-License-Identifier:.*$", "", h, flags=re.M).strip()
    return (src.rstrip() + "\n\n"
            + _MARKER + "\n"
            + h + "\n")


def source_hash(target):
    h = hashlib.sha256()
    h.update(open(target["source_path"], "rb").read())
    h.update(PROMPT_VERSION.encode())
    h.update(target.get("vuln_type", "reentrancy").encode())   # bug type is part of identity
    return h.hexdigest()[:12]


def _save(meta_path, meta):
    json.dump(meta, open(meta_path, "w"), indent=2)
    return meta


# ------------------------------------------------------- soundness (negative control)
_SAFE_FIX = {
    "arithmetic": "Add overflow/underflow protection to every +/-/* on state "
                  "(SafeMath-style checked arithmetic or explicit bounds) so no "
                  "operation can wrap.",
    "reentrancy": "Apply checks-effects-interactions (update state BEFORE any "
                  "external call) and/or add a reentrancy-guard mutex modifier.",
    "access_control": "Add the missing authorization check (e.g. an onlyOwner "
                      "modifier / require(msg.sender == owner)) to every "
                      "privileged function.",
    "time_manipulation": "Remove security-relevant reliance on block.timestamp/now "
                         "so the outcome cannot be forced by a miner-chosen time.",
    "unchecked_low_level_calls": "Check the return value of every low-level "
                                 "call/send/delegatecall and revert on failure.",
}


def is_trivial_confirm(detail):
    """A CONFIRMED whose falsifying sequence is a SINGLE call is *suspect* (the
    shape of an always-false oracle); multi-call confirms needed the fuzzer to
    search, so we trust them. Returns True if the confirm should be verified."""
    m = re.search(r"\[(.*)\]", detail or "", re.DOTALL)
    if not m:
        return True                        # unparseable -> verify to be safe
    seq = m.group(1).strip()
    return (seq.count(";") + 1 if seq else 0) <= 1


def make_safe_variant(target, model):
    """LLM-generate a FIXED twin of the contract (standard mitigation for this
    bug, signatures unchanged). Cached per (contract, vuln_type). -> src or None."""
    vuln = target.get("vuln_type", "reentrancy")
    name = target["contract"]
    stem = name[:-4] if name.endswith(".sol") else name
    cache = os.path.join(GEN_DIR, f".safe_{stem}__{vuln}.sol")
    if os.path.exists(cache):
        return open(cache).read()
    fix = _SAFE_FIX.get(vuln, _SAFE_FIX["reentrancy"])
    sys_p = ("You are a Solidity security engineer. Output a FIXED version of the "
             "given contract that removes the stated vulnerability and changes "
             "NOTHING else. Keep every contract name, function name, signature and "
             "visibility IDENTICAL so an existing test harness still compiles. "
             "Solidity only, no fences, no commentary.")
    usr_p = (f"Vulnerability to remove: {vuln}.\nApply this fix: {fix}\n\n"
             f"Contract:\n{strip_ground_truth(open(target['source_path']).read())}\n\n"
             "Output the full corrected contract.")
    try:
        safe = extract_solidity(
            call_openai(model, sys_p, [{"role": "user", "content": usr_p}]))
    except Exception:
        return None
    open(cache, "w").write(safe)
    return safe


def negative_control(harness_code, safe_src, solc_v, tag, rt_limit, rt_timeout):
    """Run the SAME harness against the safe twin.
    -> 'verified' (quiet on safe), 'unsound' (still confirms), 'unverified'."""
    if not harness_code:
        return "unverified"
    ctrl = os.path.join(GEN_DIR, f".ctrl_{tag}_for_echidna.sol")
    open(ctrl, "w").write(assemble(safe_src, harness_code, solc_v))
    ok, _ = compile_check(ctrl, solc_v)
    if not ok:
        return "unverified"                # safe twin changed the interface
    rt_v, _ = runtime_check(ctrl, solc_v, rt_limit, rt_timeout)
    if rt_v == "CONFIRMED":
        return "unsound"
    if rt_v == "STATIC_ONLY":
        return "verified"
    return "unverified"                    # ERROR on the control -> inconclusive


def soundness_gate(target, harness_code, solc_v, rt_v, rt_d, model,
                   tag, rt_limit, rt_timeout):
    """Validate a CONFIRMED via the negative control. Non-CONFIRMED passes through.
    Returns (final_verdict, soundness).

    EVERY confirmation pays for the negative control -- there is no fast path.

    This used to skip the control for multi-call confirms on the theory that a
    multi-step exploit sequence is unlikely to be reached by accident, so such a
    confirmation could be "trusted". That theory was measured and is wrong: all 13
    raw confirmations in the main benchmark passed this shortcut, and forcing the
    control on every one of them found 4 provably unsound. The saving was ~7 cents
    per confirmation; the cost was that the pipeline's own soundness field could
    not be believed, and `verify_confirms.py` had to re-do the work afterwards.

    `is_trivial_confirm` is retained: a single-call falsifying sequence is still a
    useful *signal* (it is the shape of an always-false oracle), so it is recorded
    on the result rather than used to skip verification."""
    if rt_v != "CONFIRMED":
        return rt_v, "n/a", {}
    label = f"{target['contract']}/{target.get('vuln_type', 'reentrancy')}"
    # informational only -- never used to skip the control (see docstring)
    signals = {"single_call_confirm": is_trivial_confirm(rt_d)}
    safe = make_safe_variant(target, model)
    if not safe:
        return rt_v, "unverified", signals
    verdict = negative_control(harness_code, safe, solc_v, tag, rt_limit, rt_timeout)
    if verdict == "unsound":
        print(f"  [unsound] {label}: oracle confirms on a SAFE version too "
              f"-> downgrade to STATIC_ONLY")
        return "STATIC_ONLY", "unsound", signals
    print(f"  [sound]   {label}: negative control -> {verdict}")
    return rt_v, verdict, signals


def generate_one(target, model, max_repairs, force,
                 rt_check, rt_limit, rt_timeout,
                 cov_repair=False, cov_threshold=50):
    name = target["contract"]
    stem = name[:-4] if name.endswith(".sol") else name
    vuln = target.get("vuln_type", "reentrancy")
    out_sol = os.path.join(GEN_DIR, f"{stem}__{vuln}_for_echidna.sol")
    meta_path = os.path.join(GEN_DIR, f"{stem}__{vuln}.meta.json")
    digest = source_hash(target)

    src = open(target["source_path"]).read()
    solc_v = ensure_solc(pragma_to_solc(target["pragma"]))
    system = build_system_prompt(target.get("vuln_type", "reentrancy"),
                                 target_src=src, exclude_file=name)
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
                if rt_v == "CONFIRMED":
                    rt_v, meta["soundness"], _sig = soundness_gate(
                        target, _existing_harness(out_sol) or "", solc_v, rt_v, rt_d,
                        model, f"{stem}__{vuln}", rt_limit, rt_timeout)
                    meta.update(_sig)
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
    best_static = None   # best compiling+running STATIC_ONLY seen (Track C rollback)
    for attempt in range(1, max_repairs + 2):
        temp = min(0.2 + (attempt - 1) * 0.2, 0.8)   # 0.2 -> 0.4 -> 0.6 -> 0.8
        raw = call_openai(model, system, messages, temperature=temp)
        harness = extract_solidity(raw)
        open(out_sol, "w").write(assemble(src, harness, solc_v))

        ok, err = compile_check(out_sol, solc_v)
        if not ok:
            last_err, last_compiled = err, False
            print(f"  [retry] {name} attempt {attempt}: compile failed")
            messages.append({"role": "assistant", "content": harness})
            messages.append({"role": "user", "content":
                             f"That harness failed to compile with solc {solc_v}. "
                             f"Fix it. Compiler errors:\n{_truncate(err)}\n\n"
                             f"Output the corrected `{HARNESS_NAME}` contract only."})
            continue

        # hollow gate: reject a harness that deploys but exercises nothing (Track A)
        harness_hollow, hollow_why = hollow_harness_check(harness)
        if harness_hollow and attempt <= max_repairs:
            last_err, last_compiled = "hollow: " + hollow_why, True
            print(f"  [retry] {name} attempt {attempt}: hollow harness ({hollow_why})")
            messages.append({"role": "assistant", "content": harness})
            messages.append({"role": "user", "content": _hollow_feedback(hollow_why)})
            continue

        # falsifiability gate: reject an oracle that CANNOT fail given this setup.
        # (Measured: the single largest miss bucket -- fuzzer reaches the bug, oracle is dead.)
        unfals, unfals_why = unfalsifiable_check(harness, target.get("vuln_type", "reentrancy"))
        if unfals and attempt <= max_repairs:
            last_err, last_compiled = "unfalsifiable: " + unfals_why, True
            print(f"  [retry] {name} attempt {attempt}: oracle can never fail "
                  f"(no third-party funds to drain)")
            messages.append({"role": "assistant", "content": harness})
            messages.append({"role": "user", "content": _unfalsifiable_feedback(unfals_why)})
            continue

        # contamination gate: reject an oracle the FUZZER can trip without the bug.
        # The mirror of the check above -- that one rejects an oracle that can never
        # fire, this one rejects one that fires for free. Echidna fuzzes the harness's
        # own ABI (fallback included) and funds every sender, so an unguarded payable
        # fallback that mutates state lets the fuzzer break the assertion directly.
        # The oracle then also breaks on a CORRECTLY FIXED contract and the negative
        # control discards what may have been a real detection.
        contam, contam_why = contaminated_check(harness)
        if contam and attempt <= max_repairs:
            last_err, last_compiled = "contaminated: " + contam_why, True
            print(f"  [retry] {name} attempt {attempt}: oracle is falsifiable "
                  f"without the bug (unguarded payable fallback)")
            messages.append({"role": "assistant", "content": harness})
            messages.append({"role": "user", "content": _contaminated_feedback(contam_why)})
            continue

        rt_v = None
        # BOTH must be pre-initialised: if rt_check is False the whole block below
        # is skipped, and the meta dict at the end dereferences **gate_signals
        # unconditionally. Pre-setting only 'soundness' (as this did) left
        # gate_signals unbound on that path -- pylint E0606 caught what my first
        # fix missed, because that fix only patched the inner STATIC_ONLY branch.
        soundness, gate_signals = "n/a", {}
        if rt_check:
            corp = None
            if cov_repair:
                corp = os.path.join(GEN_DIR, f".cov_{stem}__{vuln}")
                shutil.rmtree(corp, ignore_errors=True)
            rt_v, rt_d = runtime_check(out_sol, solc_v, rt_limit, rt_timeout,
                                       corpus_dir=corp)
            if rt_v == "ERROR":
                last_err, last_compiled = rt_d, True
                print(f"  [retry] {name} attempt {attempt}: compiled but "
                      f"reverts at runtime")
                messages.append({"role": "assistant", "content": harness})
                messages.append({"role": "user", "content": _runtime_feedback(rt_d)})
                continue
            if rt_v == "STATIC_ONLY":
                # coverage-guided repair (Track C): a STATIC_ONLY that barely touched
                # the target is untrustworthy -- feed the uncovered functions back and
                # retry, BUT remember the best working harness so a retry can never
                # leave us worse off (rollback).
                pct, unc = coverage_gap(corp, None, src) if cov_repair else (None, [])
                if best_static is None or (pct or 0.0) >= best_static["cov"]:
                    best_static = {"harness": harness, "cov": pct or 0.0,
                                   "hollow": harness_hollow}
                if (cov_repair and pct is not None and pct < cov_threshold
                        and attempt <= max_repairs):
                    last_err, last_compiled = f"low coverage {pct:.0f}%", True
                    print(f"  [retry] {name} attempt {attempt}: low coverage "
                          f"{pct:.0f}% (<{cov_threshold}) -> feeding gap")
                    messages.append({"role": "assistant", "content": harness})
                    messages.append({"role": "user",
                                     "content": _coverage_feedback(pct, unc)})
                    continue
                # accept the best working harness seen (may be an earlier attempt)
                if best_static["harness"] != harness:
                    harness, harness_hollow = best_static["harness"], best_static["hollow"]
                    open(out_sol, "w").write(assemble(src, harness, solc_v))
                soundness, gate_signals = "n/a", {}
            else:
                # soundness gate: a CONFIRMED must survive the negative control
                rt_v, soundness, gate_signals = soundness_gate(
                    target, harness, solc_v, rt_v, rt_d, model,
                    f"{stem}__{vuln}", rt_limit, rt_timeout)

        meta = {"contract": name, "harness_file": out_sol,
                "harness_contract": HARNESS_NAME, "solc": solc_v,
                "hash": digest, "compiled": True, "runtime": rt_v,
                "soundness": soundness, **gate_signals, "hollow": harness_hollow,
                "attempts": attempt, "model": model}
        tag = f" (runtime {rt_v})" if rt_v else ""
        print(f"  [ok]    {name} -> {os.path.basename(out_sol)} "
              f"(attempt {attempt}){tag}")
        return _save(meta_path, meta)

    # rollback: if a coverage/other retry broke the harness but an EARLIER attempt
    # produced a working STATIC_ONLY, keep that instead of reporting a failure.
    if best_static is not None:
        open(out_sol, "w").write(assemble(src, best_static["harness"], solc_v))
        meta = {"contract": name, "harness_file": out_sol,
                "harness_contract": HARNESS_NAME, "solc": solc_v,
                "hash": digest, "compiled": True, "runtime": "STATIC_ONLY",
                "soundness": "n/a", "hollow": best_static["hollow"],
                "attempts": max_repairs + 1, "model": model,
                "note": "rolled back to best working harness"}
        print(f"  [ok]    {name} -> kept best working harness "
              f"(cov {best_static['cov']:.0f}%) after retries")
        return _save(meta_path, meta)

    meta = {"contract": name, "harness_file": out_sol,
            "harness_contract": HARNESS_NAME, "solc": solc_v,
            "hash": digest, "compiled": last_compiled,
            "runtime": "ERROR" if last_compiled else None,
            "attempts": max_repairs + 1, "model": model, "last_error": last_err}
    why = "compiles but reverts at runtime" if last_compiled else "does not compile"
    print(f"  [FAIL]  {name} {why} after {max_repairs + 1} attempts")
    return _save(meta_path, meta)


# ===========================================================================
# PROJECT MODE — for real-world MULTI-FILE contracts (imports/deps).
# The inline single-file path above is unchanged. Here the harness is written
# as its OWN file that IMPORTS the target, and the whole Foundry project is
# compiled (forge) + fuzzed (echidna on the project dir). No inlining, no solc-
# select (forge manages solc). NOTE: the soundness gate is not run in project
# mode yet (marked soundness="n/a-project"); that's a planned follow-up.
# ===========================================================================
_COMMON_RULES_PROJECT = """\
You are a senior smart-contract security engineer who writes Echidna fuzzing
harnesses. You are given a Solidity contract from a multi-file Foundry project
that a static analyzer flagged as vulnerable.

Write ONE Solidity contract — an Echidna ASSERTION-MODE harness — that tries to
trigger the bug and proves it with an `assert`.

Hard rules:
- Output ONLY Solidity source. No prose, no markdown fences.
- The harness contract MUST be named exactly `EchidnaHarness`.
- This is a modern (>=0.8) project. Use 0.8 syntax: `receive() external payable {}`,
  `addr.call{value: x}("")`, explicit visibility.
- DO NOT paste or redeclare the target. IMPORT it using EXACTLY the import line
  given in the task below, then deploy/use it.
- Begin the file with `// SPDX-License-Identifier: MIT` and a pragma compatible
  with the target, then the import line.
- The harness constructor SHOULD be `payable`.
- Provide a public `attack()`-style entry point Echidna can call, plus an assertion
  that HOLDS when the contract is safe and FAILS when the bug is triggered.
- NEVER emit a placeholder. `attack()` MUST make at least one REAL external call to
  the target -- no empty bodies, no commented-out calls, no constant `return true;`
  oracle. A harness that deploys but exercises nothing is worthless.
- Only call functions/members that ACTUALLY EXIST in the target's interface shown
  below. Do not invent members.
"""


def build_project_system_prompt(vuln_type):
    strat = STRATEGIES.get(vuln_type, STRATEGIES["reentrancy"])[0]
    return _COMMON_RULES_PROJECT + "\n" + strat


def build_project_user_prompt(target, src, import_line):
    names = _CONTRACT_RE.findall(src)
    tc = target.get("target_contract")
    kind = declaration_kind(src, tc)
    hint = type_aware_hint(kind, tc)
    iface = extract_interface(src, tc if kind in (None, "contract", "abstract", "interface") else None)
    return (
        f"Target file: {target['target_file']}\n"
        f"Target contract to attack: {tc}  (declared as: {kind or 'contract'})\n"
        f"Contract names in the file: {names}\n"
        f"Suspected vulnerable lines: {target.get('candidate_lines', [])}\n\n"
        + (hint + "\n\n" if hint else "")
        + f"Import the target with EXACTLY this line (do not alter the path):\n"
        f"    {import_line}\n\n"
        f"===== CALLABLE INTERFACE of {tc} (only call what is listed here) =====\n"
        f"{iface}\n"
        f"===== END INTERFACE =====\n\n"
        f"===== TARGET SOURCE (for reference; it lives in a separate file you import) =====\n"
        f"{src}\n"
        f"===== END TARGET SOURCE =====\n\n"
        f"Write the `{HARNESS_NAME}` contract now (SPDX + pragma + the import line). "
        f"Solidity only, no fences."
    )


def compile_check_project(project_dir):
    """Compile the whole Foundry project via forge. Returns (ok, output)."""
    proc = subprocess.run(["forge", "build"], cwd=project_dir,
                          capture_output=True, text=True)
    out = (proc.stdout + "\n" + proc.stderr).strip()
    return proc.returncode == 0, out


def runtime_check_project(project_dir, contract, test_limit, timeout, corpus_dir=None):
    """Run echidna against the project dir (crytic-compile drives forge).
    If corpus_dir is given, uses the coverage config so coverage can be read back."""
    import run_echidna as _re
    config = _re.COVERAGE_CONFIG if corpus_dir else _re.DEFAULT_CONFIG
    cmd = [_re.ECHIDNA, project_dir, "--contract", contract,
           "--config", config, "--test-limit", str(test_limit), "--format", "text"]
    if corpus_dir:
        cmd += ["--corpus-dir", corpus_dir]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return "TIMEOUT", f"echidna timed out after {timeout}s"
    return _re.classify(proc.stdout, proc.stderr)


def generate_one_project(target, model, max_repairs, rt_check, rt_limit, rt_timeout,
                         cov_repair=False, cov_threshold=50):
    """Project-mode counterpart of generate_one for multi-file contracts.
    target needs: contract, project_dir, target_file (rel to project_dir),
    target_contract, vuln_type, (optional) pragma, candidate_lines."""
    os.makedirs(GEN_DIR, exist_ok=True)
    name = target["contract"]
    stem = name[:-4] if name.endswith(".sol") else name
    vuln = target.get("vuln_type", "reentrancy")
    project_dir = target["project_dir"]
    target_file = target["target_file"]                 # e.g. src/perps/Market.sol
    meta_path = os.path.join(GEN_DIR, f"{stem}__{vuln}.meta.json")

    abs_target = os.path.join(project_dir, target_file)
    src = open(abs_target).read()
    found = _CONTRACT_RE.findall(src)
    tcontract = target.get("target_contract") or (found[0] if found else "Target")
    # harness lives next to the target -> simple sibling import
    harness_path = os.path.join(os.path.dirname(abs_target), "EchidnaHarness_gen.sol")
    import_line = f'import {{{tcontract}}} from "./{os.path.basename(target_file)}";'

    system = build_project_system_prompt(vuln)
    messages = [{"role": "user",
                 "content": build_project_user_prompt(target, src, import_line)}]

    last_err, last_compiled = "", False
    for attempt in range(1, max_repairs + 2):
        temp = min(0.2 + (attempt - 1) * 0.2, 0.8)
        harness = extract_solidity(call_openai(model, system, messages, temperature=temp))
        open(harness_path, "w").write(harness)

        ok, err = compile_check_project(project_dir)
        if not ok:
            last_err, last_compiled = err, False
            print(f"  [retry] {name} attempt {attempt}: project compile failed")
            messages.append({"role": "assistant", "content": harness})
            messages.append({"role": "user", "content":
                             f"That harness failed `forge build`. Fix it. Errors:\n"
                             f"{_truncate(err)}\n\nOutput the corrected "
                             f"`{HARNESS_NAME}` contract only (SPDX + pragma + import)."})
            continue

        # hollow gate: reject a harness that compiles but exercises nothing (Track A)
        harness_hollow, hollow_why = hollow_harness_check(harness)
        if harness_hollow and attempt <= max_repairs:
            last_err, last_compiled = "hollow: " + hollow_why, True
            print(f"  [retry] {name} attempt {attempt}: hollow harness ({hollow_why})")
            messages.append({"role": "assistant", "content": harness})
            messages.append({"role": "user", "content": _hollow_feedback(hollow_why)})
            continue

        rt_v = None
        if rt_check:
            corp = None
            if cov_repair:
                corp = os.path.join(GEN_DIR, f".cov_{stem}__{vuln}")
                shutil.rmtree(corp, ignore_errors=True)
            rt_v, rt_d = runtime_check_project(project_dir, HARNESS_NAME, rt_limit,
                                               rt_timeout, corpus_dir=corp)
            if rt_v == "ERROR":
                last_err, last_compiled = rt_d, True
                print(f"  [retry] {name} attempt {attempt}: compiled but reverts at runtime")
                messages.append({"role": "assistant", "content": harness})
                messages.append({"role": "user", "content": _runtime_feedback(rt_d)})
                continue
            # coverage-guided repair (Track C): STATIC_ONLY + low target coverage -> retry
            if (cov_repair and rt_v == "STATIC_ONLY" and attempt <= max_repairs):
                pct, unc = coverage_gap(corp, os.path.basename(target_file), src)
                if pct < cov_threshold:
                    last_err, last_compiled = f"low coverage {pct:.0f}%", True
                    print(f"  [retry] {name} attempt {attempt}: low coverage "
                          f"{pct:.0f}% (<{cov_threshold}) -> feeding gap")
                    messages.append({"role": "assistant", "content": harness})
                    messages.append({"role": "user",
                                     "content": _coverage_feedback(pct, unc)})
                    continue

        meta = {"contract": name, "mode": "project", "project_dir": project_dir,
                "harness_file": harness_path, "harness_contract": HARNESS_NAME,
                "compiled": True, "runtime": rt_v, "soundness": "n/a-project",
                "hollow": harness_hollow,
                "attempts": attempt, "model": model, "vuln_type": vuln}
        print(f"  [ok]    {name} -> project harness (attempt {attempt})"
              + (f" (runtime {rt_v})" if rt_v else ""))
        return _save(meta_path, meta)

    meta = {"contract": name, "mode": "project", "project_dir": project_dir,
            "harness_file": harness_path, "harness_contract": HARNESS_NAME,
            "compiled": last_compiled, "runtime": "ERROR" if last_compiled else None,
            "attempts": max_repairs + 1, "model": model, "vuln_type": vuln,
            "soundness": "n/a-project", "last_error": last_err}
    why = "compiles but reverts at runtime" if last_compiled else "does not compile"
    print(f"  [FAIL]  {name} (project) {why} after {max_repairs + 1} attempts")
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
