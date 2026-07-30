# The Three Fuzzers, Explained Simply

We use three fuzzing tools — **Echidna**, **Foundry**, and **ItyFuzz**. People often ask
"which is best?" The honest answer: **they do different jobs and work best together.** This
doc explains the difference in plain language.

---

## First: what is "fuzzing"?

Fuzzing = **throwing thousands of random inputs at a contract to see if anything breaks.**
Like mashing every button on a machine to find the combination that makes it malfunction.

But before you can fuzz a contract, it has to be **deployed** — actually built and running,
not just sitting as source code. (You can't test-drive a car that's still a pile of parts.)
Deployment turns out to be the hard part, and it's the key to understanding the three tools.

---

## An analogy: crash-testing a car

| step | what it means for contracts | which tool |
|---|---|---|
| **Assemble the car** so it can be driven | **Deploy** the contract with all its dependencies | **Foundry** |
| **A specific safety test**: "the airbag must fire in any front crash" | A **custom rule** you write for the exact bug | **Echidna** |
| **An automatic stress-tester** that drives every which way, watching for common failures (fire, wheels falling off) | **Built-in detectors** for common bug types | **ItyFuzz** |

A **toy car** snaps together in one step (a simple contract deploys trivially).
A **real car** has thousands of parts (a real contract needs proxies, tokens, permissions,
funding…) — assembling it is 90% of the work. Foundry's trick: **reuse the manufacturer's own
assembly instructions** (the project's existing test `setUp()`) instead of guessing them.

---

## The three tools side by side

| | **Echidna** | **Foundry** | **ItyFuzz** |
|---|---|---|---|
| **Best at** | Precise, custom bug checks | **Deploying** real contracts | Reaching **deep** code + free generic checks |
| **Needs a rule written?** | ✅ Yes (the LLM writes it) | ✅ Yes (for custom bugs) | ❌ No — has built-in detectors |
| **Finds custom bugs?** | ✅ Yes, if the rule is good | ✅ Yes, with a rule | ⚠️ Only generic types (reentrancy, selfdestruct, fund-loss…) |
| **Works on simple contracts?** | ✅ Great | ✅ (overkill) | ✅ Great, zero setup |
| **Works on real-world contracts?** | ⚠️ Often can't run their setup* | ✅ Best at it | ✅ Rides on Foundry's deployment |
| **Main weakness** | Needs a well-written rule | Fuzzes shallowly | Labels bugs by *symptom*, misses bugs with no visible symptom |

\* *Echidna runs on a different engine (hevm) that doesn't support some of the setup commands
real projects use — so about half of real-world contracts fail to even start under Echidna.*

---

## The one big idea: they STACK, they don't compete

Think of it as a pipeline, not a contest:

```
   ┌─────────────────────────────────────────────────────────────┐
   │  1. DEPLOY it        →   2. REACH the bug   →   3. DETECT it  │
   │     (Foundry)             (ItyFuzz goes deep)   (a bug rule)  │
   └─────────────────────────────────────────────────────────────┘
```

- **Foundry** is the foundation — it gets the contract *running*. The other two build on top of it.
- **ItyFuzz** is the deepest-reaching engine — great at getting *to* the buggy code.
- **Echidna** is the sharpest detector — it can carry a precise, custom "this must never happen" rule.

None of them replaces the others. Foundry can't reach deep; ItyFuzz can't check custom rules;
Echidna often can't deploy real contracts. Used together, each covers the others' blind spots.

---

## What we actually measured

**On simple contracts (5 known-buggy test cases):**
- Echidna caught **4 of 5**. ItyFuzz caught **4 of 5** — but *different* ones.
- **Together they caught all 5.** ItyFuzz found a reentrancy bug Echidna's rule fumbled;
  Echidna found an arithmetic overflow ItyFuzz's detectors ignored.
- ItyFuzz's catch: **free** (no rule to write). Its miss: it ignored a pure math bug (no visible
  symptom) and mislabeled a timestamp bug as "reentrancy" (it saw the *effect*, not the *cause*).

**On real-world contracts:**
- **Foundry deploys the most** (~38% of findings) — it's the robust workhorse for getting
  things running.
- **ItyFuzz reaches the deepest** (57–100% of the target code) on the ones that deploy.
- **Echidna can run about half** of the setups Foundry can (the other half use commands its
  engine doesn't support) — but it's the only one that can carry a *custom* bug rule.
- **Confirmed custom bugs so far: 0** — because nobody has written the custom rules yet. That's
  the missing piece, and Echidna (or Foundry) is how we'd supply it.

---

## Which one should I use?

- **Simple, standalone `.sol` file?** → Run **ItyFuzz** first (it's free and needs no rule),
  then **Echidna** for anything ItyFuzz's generic detectors miss.
- **Real-world contract from an audit repo?** → **Foundry** to get it deployed, then **ItyFuzz**
  to fuzz deep. Add **Echidna** with a custom rule if the bug is specific and its engine can run
  the setup.
- **Rule of thumb:** *ItyFuzz for free/generic, Echidna for precise/custom, Foundry for
  deploying the hard stuff.*

**In practice you don't choose — one command does all of it:**
```bash
python fuzz.py <your_contract.sol>            # simple .sol → inline (ItyFuzz + Echidna)
python fuzz.py <finding.json>                 # real-world audit finding → deploy + fuzz
python fuzz.py <contract.sol> --no-echidna    # free ItyFuzz only (no API key needed)
python fuzz.py --help                         # all options
```
`fuzz.py` detects whether the contract is simple or real-world and runs the right engines
automatically. That's the whole pipeline — everything else is just the engines it drives.

---

*The detailed benchmark write-ups (the numbers behind this) live in `archive/`:
`RESULTS_ityfuzz_inline.md`, `RESULTS_ityfuzz.md`, `RESULTS_echidna_foundry.md`,
`RESULTS_trackB.md`, and the technical `OVERVIEW.md`. You don't need them for day-to-day use.*
