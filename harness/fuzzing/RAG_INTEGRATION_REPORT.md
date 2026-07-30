# Retrieval-Augmented Oracle Generation — Integration, Testing, and Results

*A complete record of two attempts to use retrieval to improve LLM-generated fuzzing oracles: what was
built, what was measured, and why both were ultimately removed. Written so the work does not have to be
repeated. All figures were measured on this machine (Intel Xeon Gold 5220R, 96 threads, 125 GB RAM,
1× Tesla T4); none is estimated.*

**Conclusion up front: neither retrieval corpus produced a measurable improvement in verified oracle
generation. Both were removed. The negative results are the useful output, and they are documented here
in enough detail to be trusted rather than re-litigated.**

---

## 1. Why retrieval was expected to help

The pipeline asks an LLM to write a *fuzzing oracle* — a property that must hold in correct code and
must fail when a specific bug fires. The measured bottleneck is not deployment or fuzzer reach but
**oracle correctness**: on ground-truth-buggy contracts, 9 of 10 misses had the fuzzer *reach* the
annotated vulnerable line at 69–100% coverage while the oracle still held, and ~41% of confirmations
were provably false (they also fired on the fixed contract).

The retrieval hypothesis was the standard one, and it is well-supported in the literature
(PropertyGPT, NDSS'25 — a vector database of 623 human-written Certora specs, 26/37 known
vulnerabilities confirmed plus 12 zero-days): **instead of asking the model to invent a property from a
blank page, retrieve a similar proven property and have it adapt one.**

Two corpora were tried, in sequence.

---

## 2. Attempt 1 — a purpose-built oracle corpus

### 2.1 What was built

| component | function |
|---|---|
| `build_oracle_corpus.py` | parsed Trail of Bits **`crytic-properties`** into structured entries |
| `oracle_corpus/corpus.json` | **231 entries** — 230 crytic + 1 of our own verified oracles |
| `oracle_rag.py` | OpenAI `text-embedding-3-small` embeddings, cosine top-*k*, disk-cached |
| wiring | a `REFERENCE ORACLE(S)` block injected into `fuzz_foundry.build_invariant_prompt`, gated at 0.45 cosine similarity, with a `--no-rag` toggle for A/B |

Corpus composition: fixed-point-math 106, ERC20 50, ERC721 38, ERC4626-vault 36, custom/data-structure 1.

### 2.2 Retrieval quality looked promising

Eyeballing retrieval before measuring outcomes showed sensible matches — notably, for a vault
inflation-attack finding the top hit was `verify_sharePriceInflationAttack` (similarity 0.54), i.e.
*exactly* the reference property for that bug class.

### 2.3 The A/B result: no lift, and one regression

Six in-corpus real-world findings, each run **both ways** (no-RAG single-shot vs RAG + best-of-3):

| finding | class | baseline | with RAG |
|---|---|---|---|
| 64874_CLOB | order-book | CONFIRMED (unverified) | **STATIC_ONLY — worse** |
| 64870_CLOB | order-book | DEPLOYED_NO_ORACLE | DEPLOYED_NO_ORACLE |
| 64851_GTELaunchpadV2Pair | token/AMM | DEPLOYED_NO_ORACLE | DEPLOYED_NO_ORACLE |
| 64868_LaunchToken | token | STATIC_ONLY | STATIC_ONLY |
| 64860_Distributor | vault | DEPLOYED_NO_ORACLE | DEPLOYED_NO_ORACLE |
| 65015_PSM | vault (redeem) | DEPLOYED_NO_ORACLE | DEPLOYED_NO_ORACLE |

**5 of 6 identical. Zero gained. One lost.**

### 2.4 Why it failed — the anchoring mechanism

The regression is diagnostic. `64874_CLOB` was handed the **verified Book H-01 oracle** as its
reference — a *back-pointer consistency* check. But 64874's bug is a different property (a tree failing
to shrink when the tail order is removed). The reference **anchored the model onto the wrong property**,
so its oracle checked the wrong thing and held. All three best-of-3 RAG candidates failed to confirm
while the single no-RAG shot succeeded — systematic, not noise.

**The lesson, stated precisely:** retrieval helped only on an exact same-bug match (Book retrieving its
own oracle scored 0.69 similarity and confirmed first try). A *topically close but different* reference
— which is what cosine similarity 0.45–0.58 actually returns — does not transfer and can actively
mislead. **Text similarity is not a proxy for "same property."**

A second structural problem: **~99.6% of the corpus was generic ERC20/721/4626/math properties**, while
real audit findings are custom protocol logic. The corpus was designed to be self-growing (every
negative-control-verified oracle becomes an entry), but with 1 custom entry it had nothing relevant to
offer.

### 2.5 Outcome

Deleted: `oracle_rag.py`, `build_oracle_corpus.py`, `oracle_corpus/` (~4.3 MB). Unwired from
`fuzz_foundry.py`, `agent.py`, `diag_capture.py`.

---

## 3. Attempt 2 — the team's existing RAG service

### 3.1 What was integrated

A teammate maintains a separate RAG knowledge base served over HTTP. A client (`rag_client.py`) was
written to inject its output into **inline** oracle generation:

```
agent.build_system_prompt() → _rag_context() → rag_client.context_block()
                                → POST localhost:8001/query → prompt block
```

Design choices: **fail-soft** (service down ⇒ empty string ⇒ generation proceeds unchanged — a
knowledge lookup must never break the pipeline); **env-toggleable** (`MANDO_NO_RAG=1`) so an A/B needs
no code change; and framed in-prompt as *"reference material, NOT a template"* to guard against the
anchoring failure of Attempt 1.

Corpus (snapshot taken 2026-07-21): **995 chunks** — `repo_code` 741, `audit_findings` 149,
`slither` 68, `swc_registry` 37, spanning 12 audited repositories.

**Isolation note:** all work was done against a *copy* of the corpus and a separate service instance on
port 8001. The teammate's originals (port 8000) were never modified; only read access was used.

### 3.2 Three retrieval defects found by inspecting the actual prompt

Rather than assume the service returned useful text, the retrieved block was printed and read. It was
**almost entirely noise**. For a reentrancy contract the three returned chunks were:

| chunk | size | content |
|---|---|---|
| 1 | 15,537 chars | SWC registry **deprecation notice** ("no longer actively maintained…") |
| 2 | 321 chars | Slither documentation for **a different vulnerability** (arbitrary send) |
| 3 | 7,631 chars | the **same deprecation notice again** |

Three compounding defects — **two of them ours**:

1. **Query dilution (ours).** The query concatenated the bug type with 2,500 characters of contract
   source. Measured across four query forms on the same contract:

   | query form | useful chunks | junk chunks |
   |---|---|---|
   | bug type only | **3** | 0 |
   | bug type + descriptive phrase | **3** | 0 |
   | function signatures only | **3** | 0 |
   | **bug type + 2,500 chars source** ← as shipped | 1 | **2** |

   A long, mostly-generic blob of Solidity drags the embedding toward "some smart contract" and matches
   an undifferentiated catch-all chunk.

2. **Global truncation (ours).** The block was cut at 2,500 characters *after* concatenation, while the
   junk chunk alone was 15,537. The model therefore received **only the deprecation notice** and never
   reached the other chunks. The truncation systematically preserved the *worst* content.

3. **Corpus chunking (upstream).** Scraped SWC pages retained their website furniture, and the
   deprecation banner became a single ~15 KB chunk. A chunk that large matches almost any query. The
   durable fix belongs in ingestion, not in a client filter.

### 3.3 A fourth defect: 90% of the corpus was unreachable

The service's general query hard-filters to `source IN (swc_registry, slither, rekt_news)` — and
`rekt_news` is absent from this corpus. So the reachable pool was:

| source | chunks | reachable without `repo_id`? |
|---|---|---|
| `swc_registry` | 37 | ✅ |
| `slither` | 68 | ✅ |
| `audit_findings` | **149** | ❌ |
| `repo_code` | **741** | ❌ |

**890 of 995 chunks carry a `repo` tag and are reachable only by passing `repo_id`, which the client
never did.** Every query saw **105 chunks**, of which 68 were Slither detector documentation.

That fully explains the observed behaviour: we kept receiving detector docs because they were *almost
the entire reachable pool*. It was not bad luck or bad queries — there was nothing else to return.

### 3.4 Fixes applied

| fix | effect |
|---|---|
| query = bug type + salient identifiers (not raw source) | boilerplate eliminated |
| per-chunk truncation (600 chars × 4) instead of global 2,500 | one oversized chunk can no longer crowd out the rest |
| boilerplate filter | drops known page furniture |
| `sweep()` across the 6 repos holding audit findings | unlocked the 890 hidden chunks |

*A fifth defect was introduced and fixed during this work:* an interim version re-sorted chunks by
length, which discarded the relevance ranking the service had just computed and returned the same long
chunks for every query. Removed.

**Post-fix retrieval quality, by inspection: 1 of 4 on-target.** Only `time_manipulation` received
genuinely relevant content ("dangerous use of `block.timestamp`", "bad PRNG using `block.timestamp` as
randomness" — correct for a contract computing `uint(sha3(block.timestamp)) % 2`). Reentrancy,
arithmetic and access-control retrievals were off-target.

### 3.5 The A/B result: no measurable effect

**Design:** all **128** SmartBugs-annotated ground-truth files (every one containing a human-verified,
line-annotated vulnerability), run twice — `MANDO_NO_RAG=1` vs RAG on — with the **negative control
forced on every confirmation**, using deterministic sampling.

| | Arm A (RAG off) | Arm B (RAG on) |
|---|---|---|
| CONFIRMED | 34 | 31 |
| **STATIC_ONLY (misses)** | **65** | **65** |
| ERROR | 15 | 12 |
| HARNESS_FAILED | 13 | 14 |
| **verified** (negative control) | *not obtained — see §3.6* | **10** |
| **false positives** | — | **13 (41%)** |
| UNVERIFIED | — | 9 |

Agreement analysis:

```
confirmed in BOTH arms : 25
only WITHOUT RAG       :  9
only WITH RAG          :  7
agreement              : 61%
```

Per bug class (fuzzable classes only): access_control 2→4, reentrancy 10→11, time_manipulation 3→4,
arithmetic 10→8. **Net 25 → 27 on 68 files** — up in three classes, down in one, within noise.

**Three reasons this is read as no effect:**

1. **Misses are identical (65 = 65).** If retrieval improved oracle quality, misses should convert into
   confirmations. Not one did. This is the strongest single signal.
2. **Flips cancel.** 16 files change verdict, but 9 lost against 7 gained — the signature of added
   *variance*, not added *capability*.
3. **Raw confirmations did not increase** (34 → 31, marginally fewer).

### 3.6 Threats to validity — stated plainly

- **Arm A's verified count was never obtained.** `verify_confirms.py` reads harnesses from
  `generated/`, and Arm B's run overwrote Arm A's. A regeneration was attempted; partway through it the
  **OpenAI account exhausted its quota** (`429 insufficient_quota`), so every LLM call failed and all
  128 rows returned with no Echidna result. The conclusion rests on Arm A's *raw* counts plus Arm B's
  verified counts.
- **A reproducibility bug was found and fixed mid-experiment.** The sampler seeded its shuffle with
  `random.Random(seed + hash(t) % 1000)`; Python randomises string hashing per process, so the "same"
  seed produced a *different* sample on every run (an earlier 23-file before/after had only 7 of 23
  files in common and was discarded). Fixed with `zlib.crc32`. Verified stable across processes.
- **ItyFuzz budget was 30 s** in this run (vs 45–60 s elsewhere) to make 256 runs tractable. This
  depresses absolute numbers in *both* arms equally — acceptable for a comparison, but these figures are
  not comparable to other benchmarks in this project.
- **60 of the 128 files are in bug classes that cannot be confirmed by fuzzing at all**
  (`unchecked_low_level_calls` 50, denial_of_service 6, front_running 4). They are `STATIC_ONLY` in both
  arms and serve only as a control.
- **n is small per class** (5–31 files).

### 3.7 Cost

| | |
|---|---|
| API cost | **+256 tokens on every call (+17%** of the inline system prompt: 5,972 → 6,998 chars) |
| infrastructure | 7 local HTTP calls per generation attempt (free, adds latency) |
| measured benefit | **none** |

---

## 4. What was learned that is worth keeping

1. **Retrieval only transfers on a same-property match.** Cosine similarity of 0.45–0.58 between a
   query and a *different* bug's oracle is enough to mislead the model but not to help it. Attempt 1's
   single regression is the cleanest evidence.
2. **Inspect what the model actually receives before measuring outcomes.** Had the Attempt-2 A/B been
   run as originally shipped, it would have concluded "the team's knowledge base does not help oracle
   generation," when what was actually being measured was *our own query construction*. Three of the
   five defects were introduced by us.
3. **Descriptive knowledge is the wrong shape for this task.** The corpus contains SWC prose, Slither
   detector documentation and audit findings — explanations of what a bug *is* and how a static tool
   *detects* it. The measured failure is mechanical: a harness that makes the attacker the only
   depositor, so `withdrawn <= deposited` is unfalsifiable. Prose about reentrancy does not fix a
   constructor-funding bug.
4. **Retrieval quality is dominated by corpus reachability, not by the retriever.** 90% of the corpus
   was unreachable through the API path in use. No amount of query tuning would have surfaced it.
5. **`STATIC_ONLY` is the metric that reveals whether an intervention works.** Confirmations move
   around on their own (61% agreement between arms with identical inputs). Misses converting into
   confirmations is what a real improvement looks like.

## 5. What the literature suggested, and where our result diverges

PropertyGPT's success (26/37 vulnerabilities) came from **623 human-written Certora specifications** —
formal properties, in a prover language, at scale. Our corpora were structurally different: 231 generic
Solidity properties for standard token types, and 995 chunks of prose documentation. The *technique*
(retrieve-and-transfer) may well be sound; what we could not supply is a corpus of **verified properties
for custom protocol logic**, which is exactly the class of bug real audit findings describe.

This suggests the honest reading is **not** "retrieval does not work for oracle generation" but
**"retrieval does not work without a corpus of proven properties for the target bug class,"** and we do
not have one. The self-growing design (add every negative-control-verified oracle) remains the only
credible route to building one, and at ~10 verified oracles it is far too small to help.

## 6. Recommendation

**Remove the retrieval integration.** It costs +17% tokens per call and has produced no measurable
benefit across two independent corpora and two controlled A/Bs.

**Revisit only when both conditions hold:**
1. the verified-oracle corpus reaches a scale where same-bug-class matches are likely (order hundreds,
   not tens), and
2. the funnel identifies *which* property classes fail, so retrieval can be targeted rather than
   applied uniformly.

**Higher-value alternatives identified while doing this work** (both larger than any retrieval effect
measured here):

- **Version-conditioned prompting.** 49.6% of Solidity compilation failures are compiler-version /
  type-system issues. Published evidence: injecting version documentation into the prompt moved a 7B
  model from 54.16% to 91.47% on repairing 0.4→0.8 breaking changes — a **+37-point swing**, landing
  within 3.2 points of GPT-4o. Our corpus is predominantly 0.4.x/0.5.x. This is a prompt change, is
  model-independent, and would apply to every generation call.
- **Repository context.** On SolBench, moving from zero context to 4k of repository context moved
  compile/pass from 38.88/38.95 to 88.87/89.20.

Both act on the *same* mechanism retrieval was meant to exploit — giving the model relevant grounding —
but target the failure mode that is actually measured to dominate.

---

*Artefacts retained for reference: `rag_client.py` (client, pre-deletion), `ab128_noRAG.json`,
`ab128_RAG.json`, `verified_ab128_RAG.json` (A/B raw and verified results). Attempt 1's corpus and
retriever were deleted; its A/B outcome is recorded in `ORACLE_BUILD_NOTES.md`. Pipeline entry point
`fuzz.py`; inline generation `agent.py`; real-world generation `fuzz_foundry.py`; forced verification
`verify_confirms.py`.*
