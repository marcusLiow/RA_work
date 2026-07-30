#!/usr/bin/env python3
"""rag_client.py -- retrieve vulnerability knowledge from the team's RAG service.

This replaces the project's own retrieval corpus (crytic-properties + our verified oracles), which
was A/B-tested and produced no measurable lift. The service is a separate knowledge base built by a
teammate and exposed over HTTP:

    POST {RAG_SERVICE_URL}/query  {query_text, repo_id?, n_results}  ->  {context}

Its content is DESCRIPTIVE rather than exemplar-based -- SWC registry entries, Slither detector
documentation, real audit findings, and indexed repository code. That is a different signal from
"here is a harness to copy": it supplies background on the vulnerability class rather than a
template. Whether that helps oracle generation is an empirical question, so this module is
toggleable and is expected to be measured, not assumed.

Fails soft by design: if the service is down or slow, retrieval returns "" and generation proceeds
unchanged. A knowledge lookup must never be able to break the pipeline.
"""
import json
import re
import os
import urllib.error
import urllib.request

RAG_URL = os.environ.get("RAG_SERVICE_URL", "http://localhost:8001")
# DEFAULT OFF (2026-07-30). Two controlled A/Bs measured no benefit from retrieval -- see
# RAG_INTEGRATION_REPORT.md -- while it added ~17% to every prompt (5,972 -> 6,998 chars on the
# inline system prompt). Left in place rather than deleted: the client works and the experiment is
# worth repeating once the verified-oracle corpus is large enough for same-bug-class matches.
# Opt in with MANDO_RAG=1.  (MANDO_NO_RAG is still honoured so old commands do not silently re-enable.)
ENABLED = (os.environ.get("MANDO_RAG", "") != "" and os.environ.get("MANDO_NO_RAG", "") == "")
TIMEOUT = float(os.environ.get("MANDO_RAG_TIMEOUT", "20"))
_cache = {}


def query(query_text, repo_id=None, n_results=3):
    """Raw context string from the service, or '' on any failure."""
    if not ENABLED or not query_text:
        return ""
    key = (query_text[:500], repo_id, n_results)
    if key in _cache:
        return _cache[key]
    body = json.dumps({"query_text": query_text[:6000], "repo_id": repo_id,
                       "n_results": n_results}).encode()
    req = urllib.request.Request(RAG_URL + "/query", data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            ctx = (json.load(r).get("context") or "").strip()
    except Exception:
        ctx = ""                      # service down / slow / malformed -> proceed without it
    _cache[key] = ctx
    return ctx


def health():
    try:
        with urllib.request.urlopen(RAG_URL + "/health", timeout=5) as r:
            return json.load(r).get("ok") is True
    except Exception:
        return False


# Scraped pages kept their website furniture, so the corpus contains large boilerplate chunks
# (e.g. the SWC registry's deprecation banner, ~15 KB). Because they are long and undifferentiated
# they match almost any query and then dominate the result. Filter them out here; the durable fix
# is in the corpus owner's ingestion, not in this client.
_BOILERPLATE = (
    "no longer actively maintained",
    "has not been thoroughly updated",
    "EthTrust Security Levels",
    "Editor's draft",
    "Security Verification St",
)


def _useful(chunk):
    c = chunk.strip()
    return bool(c) and not any(b in c for b in _BOILERPLATE)


def _salient(target_src, limit=12):
    """A few identifiers that characterise THIS contract -- function names, and any low-level call
    or timestamp use. Used INSTEAD of pasting the source: a long generic blob of Solidity pulls the
    embedding toward 'some smart contract' and matches the catch-all chunk (measured: source-carrying
    queries returned 1 useful / 2 junk chunks; short targeted queries returned 3 useful / 0 junk)."""
    src = target_src or ""
    names = re.findall(r"function\s+(\w+)\s*\(", src)
    hints = [h for h in ("call.value", "delegatecall", "block.timestamp", "now", "selfdestruct",
                         "tx.origin", "transfer", "send") if h in src]
    seen, out = set(), []
    for n in names + hints:
        if n not in seen:
            seen.add(n); out.append(n)
        if len(out) >= limit:
            break
    return " ".join(out)


# The service's GENERAL query hard-filters to source in (swc_registry, slither, rekt_news) --
# only 105 of 995 chunks in this snapshot, of which 68 are Slither detector docs. The other 890
# (741 repo_code + 149 audit_findings) all carry a `repo` tag and are reachable ONLY by passing
# repo_id. Sweeping these repos unlocks the AUDIT FINDINGS, which describe how real bugs actually
# work -- far closer to what oracle generation needs than a detector's description of itself.
# (The clean fix is upstream: add "audit_findings" to that $in list in rag_query.py.)
_FINDING_REPOS = ["2021-11-vader", "2025-08-gte-perps", "2025-12-panoptic",
                  "2025-02-recall", "2025-11-megapot", "2025-07-gte-clob"]


def sweep(query_text, repos=None, per_repo=2):
    """Pool results across several repo_ids so audit_findings become reachable. Repo *code* is
    era/style-mismatched for these simple contracts, but a reentrancy FINDING is instructive
    regardless of which protocol it came from."""
    seen, out = set(), []
    for rid in (repos or _FINDING_REPOS):
        for ch in (query(query_text, repo_id=rid, n_results=per_repo) or "").split("\n---\n"):
            c = ch.strip()
            key = c[:120]
            if c and key not in seen:
                seen.add(key)
                out.append(c)
    return out


def context_block(target_src, vuln_type, n_results=4, per_chunk=600, max_chunks=4):
    """Prompt section of retrieved knowledge for THIS contract + bug class, or ''.

    Query = bug class + a few salient identifiers (NOT the raw source -- see _salient).
    Chunks are filtered for boilerplate and capped INDIVIDUALLY, so one oversized chunk cannot
    consume the whole budget and hide the rest (which is what a single global truncation did)."""
    if not ENABLED:
        return ""
    q = f"{vuln_type} vulnerability solidity {_salient(target_src)}".strip()
    raw = query(q, n_results=n_results)
    chunks = [c.strip() for c in (raw or "").split("\n---\n") if _useful(c)]
    # Append swept chunks AFTER the general ones, preserving each source's own relevance order.
    # (An earlier version re-sorted by length, which silently discarded the ranking the service
    # had just computed and returned the same long chunks for every query.)
    chunks += [c for c in sweep(q) if _useful(c) and c not in chunks]
    if not chunks:
        return ""
    ctx = "\n\n---\n\n".join(c[:per_chunk] for c in chunks[:max_chunks])
    return ("\n===== RETRIEVED VULNERABILITY KNOWLEDGE (SWC entries, Slither detector notes, past "
            "audit findings, similar indexed code) =====\n"
            "Use this as BACKGROUND on how this bug class actually manifests and is exploited. It is\n"
            "reference material, NOT a template: do not copy identifiers from it, and only call\n"
            "functions that exist in YOUR target's interface.\n\n"
            f"{ctx}\n===== END RETRIEVED KNOWLEDGE =====\n")


if __name__ == "__main__":
    import sys
    print("service healthy:", health())
    if len(sys.argv) > 2:
        src = open(sys.argv[1], errors="ignore").read()
        b = context_block(src, sys.argv[2])
        print(f"\ncontext for {sys.argv[2]} ({len(b)} chars):\n{b[:1200]}")
