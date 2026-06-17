#!/usr/bin/env python3
"""
claude_validate.py  —  use Claude as an INDEPENDENT second opinion on MANDO.

For each benchmark contract we send the raw Solidity to Claude (blind: it is NOT
told MANDO's answer) and ask whether the contract is vulnerable to a given bug
type. We then line Claude's verdict up against:
  * MANDO's prediction  (from <bug>_graph_labels_contract_predictions.json)
  * the ground-truth label (true_label in that same file)

and report accuracy / agreement. The point: MANDO reads a typed GRAPH of the
code; Claude reads the actual SOURCE and reasons semantically -- two very
different methods, so agreement is strong evidence and disagreement flags the
interesting cases.

PREREQS (user):  pip install anthropic   +   export ANTHROPIC_API_KEY=...

Structured output is obtained via tool-use (Claude must call `report_verdict`),
so parsing is exact, not regex-on-prose. Results cached by source hash.
"""
import argparse
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(HERE, "cache")
_ORIGIN = "/data/marcusliow/ge-sc-llm-origin"
_SRC_ROOT = "/data/marcusliow/ge-sc-llm/experiments/ge-sc-data/source_code"
PROMPT_VERSION = "v1"

# Short definitions so Claude judges the SAME bug MANDO was trained on.
BUG_DEFS = {
    "reentrancy":
        "Reentrancy: the contract makes an external call (e.g. .call.value/.send/"
        ".transfer or a call into an unknown address) BEFORE updating its own "
        "state, so the callee can re-enter and repeat the action (e.g. drain "
        "funds).",
    "access_control":
        "Access control: a privileged/critical action (changing owner, "
        "withdrawing funds, selfdestruct/kill, init, a sensitive setter) can be "
        "called by an UNAUTHORIZED account because an auth check (onlyOwner etc.) "
        "is missing or wrong.",
    "arithmetic":
        "Arithmetic: an integer overflow/underflow (pre-0.8, no SafeMath) lets a "
        "balance or counter wrap around to a wrong value.",
    "denial_of_service":
        "Denial of service: an attacker can make a function permanently fail or "
        "lock funds (e.g. unbounded loop, revert in a loop, reliance on an "
        "external call that can be forced to fail).",
    "front_running":
        "Front-running: the outcome depends on transaction ordering an attacker "
        "can exploit by observing the mempool.",
    "time_manipulation":
        "Time manipulation: logic depends on block.timestamp/now in a way a miner "
        "can influence.",
    "unchecked_low_level_calls":
        "Unchecked low-level call: the return value of call/send/delegatecall is "
        "not checked, so a failed call is silently ignored.",
}


def default_predictions(bug):
    return os.path.join(_ORIGIN, f"{bug}_graph_labels_contract_predictions.json")


def default_src_dir(bug):
    return os.path.join(_SRC_ROOT, bug, "source_files")


# ----------------------------------------------------------------------------- prompt
def verdict_tool(bug):
    return {
        "name": "report_verdict",
        "description": f"Report whether the contract is vulnerable to {bug}.",
        "input_schema": {
            "type": "object",
            "properties": {
                "vulnerable": {"type": "boolean",
                               "description": f"true iff the contract has a {bug} vulnerability"},
                "confidence": {"type": "number",
                               "description": "0.0-1.0 confidence that it IS vulnerable"},
                "vulnerable_lines": {"type": "array", "items": {"type": "integer"},
                                     "description": "1-based line numbers of the bug, if any"},
                "reasoning": {"type": "string",
                              "description": "one or two sentences citing the specific code"},
            },
            "required": ["vulnerable", "confidence", "reasoning"],
        },
    }


def system_prompt(bug):
    return (
        "You are a meticulous smart-contract security auditor. You will be given "
        "the full source of one Solidity contract. Decide whether it contains the "
        f"following vulnerability.\n\n{BUG_DEFS.get(bug, bug)}\n\n"
        "Judge ONLY this vulnerability type. Be precise and avoid over-flagging: "
        "say vulnerable only if the specific flaw is actually present and "
        "reachable. Report your verdict by calling the report_verdict tool."
    )


def user_prompt(contract, source):
    numbered = "\n".join(f"{i+1:4d}  {ln}"
                         for i, ln in enumerate(source.splitlines()))
    return (f"Contract file: {contract}\n\n```solidity\n{numbered}\n```\n\n"
            "Call report_verdict with your assessment.")


# ----------------------------------------------------------------------------- claude
def call_claude(model, system, user, tool):
    from anthropic import Anthropic
    client = Anthropic()  # reads ANTHROPIC_API_KEY
    resp = client.messages.create(
        model=model,
        max_tokens=1024,
        system=system,
        tools=[tool],
        tool_choice={"type": "tool", "name": tool["name"]},
        messages=[{"role": "user", "content": user}],
    )
    for block in resp.content:
        if block.type == "tool_use":
            return block.input
    raise RuntimeError("Claude returned no tool_use block")


def source_hash(src_path, bug, model):
    h = hashlib.sha256()
    h.update(open(src_path, "rb").read())
    h.update(f"{bug}|{model}|{PROMPT_VERSION}".encode())
    return h.hexdigest()[:12]


def validate_one(contract, src_path, bug, model, force):
    cache_dir = os.path.join(CACHE_DIR, bug)
    os.makedirs(cache_dir, exist_ok=True)
    cache_path = os.path.join(cache_dir, contract + ".json")
    digest = source_hash(src_path, bug, model)

    if not force and os.path.exists(cache_path):
        cached = json.load(open(cache_path))
        if cached.get("hash") == digest:
            return cached, True

    source = open(src_path).read()
    verdict = call_claude(model, system_prompt(bug),
                          user_prompt(contract, source), verdict_tool(bug))
    rec = {"contract": contract, "hash": digest, "model": model,
           "claude_vulnerable": bool(verdict.get("vulnerable")),
           "claude_confidence": verdict.get("confidence"),
           "claude_lines": verdict.get("vulnerable_lines", []),
           "claude_reasoning": verdict.get("reasoning", "")}
    json.dump(rec, open(cache_path, "w"), indent=2)
    return rec, False


# ----------------------------------------------------------------------------- metrics
def prf(tp, fp, fn):
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return prec, rec, f1


def confusion(rows, key):
    """key: 'mando' or 'claude'. Buggy class = 1/True. Returns (tp,fp,tn,fn)."""
    tp = fp = tn = fn = 0
    for r in rows:
        t = r["true_label"]
        p = r["mando_pred"] if key == "mando" else (1 if r["claude_vulnerable"] else 0)
        if t == 1 and p == 1: tp += 1
        elif t == 0 and p == 1: fp += 1
        elif t == 0 and p == 0: tn += 1
        else: fn += 1
    return tp, fp, tn, fn


# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bug", default="reentrancy")
    ap.add_argument("--model", default="claude-sonnet-4-6",
                    help="e.g. claude-sonnet-4-6 (default) or claude-opus-4-8")
    ap.add_argument("--predictions", default=None)
    ap.add_argument("--src-dir", default=None)
    ap.add_argument("--only", help="only this contract filename")
    ap.add_argument("--limit", type=int, help="process at most N contracts")
    ap.add_argument("--force", action="store_true", help="ignore cache")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("ANTHROPIC_API_KEY is not set. `export ANTHROPIC_API_KEY=...` first.")

    bug = args.bug
    preds_path = args.predictions or default_predictions(bug)
    src_dir = args.src_dir or default_src_dir(bug)
    out_path = args.out or os.path.join(HERE, f"validation_{bug}")

    preds = json.load(open(preds_path))
    items = sorted(preds.items())
    if args.only:
        items = [(k, v) for k, v in items if k == args.only]
    if args.limit:
        items = items[:args.limit]

    print(f"Validating {len(items)} {bug} contracts with {args.model}")
    rows, n_cached, n_err = [], 0, 0
    for name, p in items:
        src_path = os.path.join(src_dir, name)
        if not os.path.exists(src_path):
            continue
        try:
            rec, cached = validate_one(name, src_path, bug, args.model, args.force)
        except Exception as e:                       # noqa: keep going on one failure
            n_err += 1
            print(f"  [err]  {name}: {e}")
            continue
        n_cached += cached
        row = {"contract": name,
               "true_label": p.get("true_label"),
               "mando_pred": p.get("predicted_label"),
               "mando_conf": p.get("confidence_buggy"),
               "claude_vulnerable": rec["claude_vulnerable"],
               "claude_confidence": rec["claude_confidence"],
               "claude_reasoning": rec["claude_reasoning"]}
        rows.append(row)
        agree = (row["mando_pred"] == (1 if row["claude_vulnerable"] else 0))
        tag = "cache" if cached else "  ok "
        print(f"  [{tag}] {name:48s} truth={row['true_label']} "
              f"mando={row['mando_pred']} claude={int(row['claude_vulnerable'])}"
              f"{'' if agree else '   <-- disagree'}")

    _report(rows, bug, args.model, out_path)
    print(f"\nProcessed {len(rows)} ({n_cached} cached, {n_err} errors). "
          f"Report: {out_path}.json / .md")


def _report(rows, bug, model, out_path):
    json.dump(rows, open(out_path + ".json", "w"), indent=2)
    have_truth = [r for r in rows if r["true_label"] in (0, 1)]

    m_tp, m_fp, m_tn, m_fn = confusion(have_truth, "mando")
    c_tp, c_fp, c_tn, c_fn = confusion(have_truth, "claude")
    mp, mr, mf = prf(m_tp, m_fp, m_fn)
    cp, cr, cf = prf(c_tp, c_fp, c_fn)
    agree = sum(1 for r in rows
                if r["mando_pred"] == (1 if r["claude_vulnerable"] else 0))
    # where MANDO is wrong vs truth, does Claude agree with truth?
    mando_wrong = [r for r in have_truth
                   if r["mando_pred"] != r["true_label"]]
    claude_fixes = sum(1 for r in mando_wrong
                       if (1 if r["claude_vulnerable"] else 0) == r["true_label"])

    L = [f"# Claude validation of MANDO — {bug}  (model: {model})\n",
         f"- contracts: {len(rows)}  (with ground truth: {len(have_truth)})",
         f"- Claude vs MANDO agreement: {agree}/{len(rows)} "
         f"({100*agree/len(rows):.0f}%)\n",
         "## Accuracy vs ground truth (buggy class)",
         f"- MANDO : P={mp:.2f} R={mr:.2f} F1={mf:.2f}  "
         f"(TP{m_tp} FP{m_fp} TN{m_tn} FN{m_fn})",
         f"- Claude: P={cp:.2f} R={cr:.2f} F1={cf:.2f}  "
         f"(TP{c_tp} FP{c_fp} TN{c_tn} FN{c_fn})\n",
         f"## Where MANDO disagrees with truth ({len(mando_wrong)} contracts)",
         f"- Claude sides with truth on {claude_fixes}/{len(mando_wrong)} of them "
         f"(higher = Claude is a useful filter)\n",
         "## Disagreements (MANDO vs Claude)"]
    for r in rows:
        cp_ = 1 if r["claude_vulnerable"] else 0
        if r["mando_pred"] != cp_:
            L.append(f"- `{r['contract']}` truth={r['true_label']} "
                     f"mando={r['mando_pred']} claude={cp_} — {r['claude_reasoning']}")
    open(out_path + ".md", "w").write("\n".join(L) + "\n")


if __name__ == "__main__":
    main()
