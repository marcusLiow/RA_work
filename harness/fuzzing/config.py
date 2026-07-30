"""config.py -- every path the fuzzer needs from outside its own folder, resolved once.

Before this module the paths were hardcoded to one developer's home directory
(`/data/marcusliow/...`). Copied to another checkout they kept pointing at the
original tree, so the fuzzer appeared to work while silently depending on a
directory that might not exist for anyone else -- and `ECHIDNA` in particular
pointed at a personal tool install.

Resolution order for every value: explicit env var -> auto-detect -> fallback.
REPO_ROOT is derived from this file's own location, so a checkout anywhere works
with no configuration at all.

Env overrides:
    MANDO_REPO_ROOT     repo checkout root
    MANDO_DATA          ge-sc-data source_code corpus
    MANDO_FINDINGS      Solodit findings directory
    MANDO_CLONE_ROOT    scratch dir for cloned audit repos
    ECHIDNA_BIN         echidna binary (else taken from PATH)
"""
import os
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))

# harness/fuzzing/config.py -> harness/fuzzing -> harness -> <repo root>
REPO_ROOT = os.environ.get(
    "MANDO_REPO_ROOT",
    os.path.abspath(os.path.join(HERE, os.pardir, os.pardir)),
)

# SmartBugs / ge-sc-data self-contained contracts (the inline benchmark corpus)
DATA_DIR = os.environ.get(
    "MANDO_DATA",
    os.path.join(REPO_ROOT, "experiments", "ge-sc-data", "source_code"),
)

# Solodit findings (the real-world path's input)
FINDINGS_DIR = os.environ.get(
    "MANDO_FINDINGS",
    os.path.join(REPO_ROOT, "data_collection",
                 "batch_1_extracted_contracts", "tier_1_complete"),
)


def _clone_root():
    """Scratch space for `git clone`d audit repos.

    NOT under /tmp and NOT inside the repo. These clones are large (53 repos =
    7.7 GB at time of writing) and slow to build -- one gte-perps clone with
    submodules took ~10 minutes -- so the location must be on the big volume and
    must survive. An existing populated directory wins over any new default,
    otherwise switching machines silently re-clones gigabytes.
    """
    env = os.environ.get("MANDO_CLONE_ROOT")
    if env:
        return env
    legacy = "/data/marcusliow/tmp_repos_broad"
    if os.path.isdir(legacy):
        return legacy
    # sibling of the checkout: /data/<user>/ge-sc-llm -> /data/<user>/mando_repos
    return os.path.join(os.path.dirname(REPO_ROOT), "mando_repos")


CLONE_ROOT = _clone_root()


def _find_echidna():
    """PATH first, then the historical install location, then bare name.

    Returning the bare name as a last resort keeps the failure legible: the
    subprocess call raises FileNotFoundError naming `echidna`, rather than an
    absolute path to a machine the user has never heard of.
    """
    env = os.environ.get("ECHIDNA_BIN")
    if env:
        return env
    found = shutil.which("echidna")
    if found:
        return found
    legacy = "/data/marcusliow/tools/echidna/echidna"
    if os.path.isfile(legacy) and os.access(legacy, os.X_OK):
        return legacy
    return "echidna"


ECHIDNA = _find_echidna()


def describe():
    """One-line-per-value dump, for `python config.py` and for smoke tests."""
    return "\n".join(
        f"{k:12} = {v}{'' if os.path.exists(str(v)) or k == 'ECHIDNA' else '   [MISSING]'}"
        for k, v in (
            ("REPO_ROOT", REPO_ROOT),
            ("DATA_DIR", DATA_DIR),
            ("FINDINGS_DIR", FINDINGS_DIR),
            ("CLONE_ROOT", CLONE_ROOT),
            ("ECHIDNA", ECHIDNA),
        )
    )


if __name__ == "__main__":
    print(describe())
