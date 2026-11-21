"""Flag pool, checking LLM-suggested flags against it, and LISPA's flag order."""
import random
import re

FLAG_RE = re.compile(r"-f[a-zA-Z0-9][a-zA-Z0-9_\-]*")


def load_flag_pool(path):
    """Pool in file order. GCC: '-f...' split on commas/whitespace, LLVM: passes like 'function(loop-vectorize)'
    one per line or comma-separated."""
    with open(path, "r", encoding="utf-8") as f:
        txt = f.read()
    toks = [t.strip() for t in re.split(r"[,\n]+", txt) if t.strip()]
    flags = []
    for t in toks:
        flags.extend(x for x in (t.split() if t.startswith("-") else [t]) if x)
    seen, out = set(), []
    for fl in flags:
        if fl not in seen:
            seen.add(fl); out.append(fl)
    return out


def pass_inner_name(p):
    """Strip the wrapper: 'function(loop-vectorize)' gives 'loop-vectorize'."""
    m = re.fullmatch(r"(?:module|function|cgscc|loop)\((.+)\)", p.strip())
    return m.group(1) if m else p.strip()


def extract_candidate_flags(text, mode="gcc"):
    """Flags named in the Integration output.
    GCC: -f flags in the first '-...' token of each line, -fno-* dropped. LLVM: quoted or back-ticked pass names."""
    cands = set()
    if mode == "llvm":
        for m in re.findall(r"[\"'`]([a-zA-Z][a-zA-Z0-9<>_\-]*(?:\([a-zA-Z0-9<>_\-]+\))?)[\"'`]", text):
            cands.add(m.strip())
        return sorted(cands)
    for line in text.strip().splitlines():
        m = re.search(r"-\S+", line)
        if not m:
            continue
        tok = re.sub(r"[`,:)**]+$", "", m.group(0).strip())
        for f in re.findall(r"-f[a-zA-Z0-9_-]+", tok):
            f = f.rstrip("`/'")
            if not f.startswith("-fno"):
                cands.add(f)
    return sorted(cands)


def validate_flags(candidates, pool, mode="gcc"):
    """Split candidates into (valid, invalid) by the pool. LLVM: 'gvn' maps to 'function(gvn)'."""
    if mode == "llvm":
        by_inner = {}
        for p in pool:
            by_inner.setdefault(pass_inner_name(p), p)
        pool_set = set(pool)
        valid, invalid = set(), set()
        for c in candidates:
            if c in pool_set:
                valid.add(c)
            elif pass_inner_name(c) in by_inner:
                valid.add(by_inner[pass_inner_name(c)])
            else:
                invalid.add(c)
        return sorted(valid), sorted(invalid)
    pool_set = set(pool)
    valid = sorted(f for f in candidates if f in pool_set)
    invalid = sorted(f for f in candidates if f not in pool_set)
    return valid, invalid


def build_warm_start_order(pool, impactful):
    """Returns (order, n_impactful): impactful flags first, then the rest, each shuffled."""
    rng = random.Random()
    imp = [f for f in pool if f in set(impactful)]
    rest = [f for f in pool if f not in set(impactful)]
    rng.shuffle(imp); rng.shuffle(rest)
    return imp + rest, len(imp)

