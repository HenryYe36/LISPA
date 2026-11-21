"""LLM Knowledge Analyzer (paper Sec. III-A).
Stages: flag catalogue (0), Doc_Analysis (1), Program_Analysis (2), Integration (3), then the regex validator.
The catalogue groups the pool by targeted code structure and fills the "expert flag groupings" of stages 1 and 3.

Cache layout, one dir per compiler (LLM_cache/gcc12, llvm18, or gccN/llvmN for another major version):
  flag_catalogue.json                              stage 0, once per flag pool (+ flag_catalogue.raw.log)
  doc_analysis.json                                stage 1, once per manual
  programs/<bench_slug>/program_analysis.log       stage 2 output
  programs/<bench_slug>/integration.log            stage 3 raw LLM output
  programs/<bench_slug>/impactful_flags.json       validated flags + usage/timing
Existing cache files are reused, force=True regenerates.
"""
import json
import os
import re
import time

from .flags import extract_candidate_flags, validate_flags, pass_inner_name

# stage 0 prompt files, {flag_list} gets the pool
PROMPT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts")
CATALOGUE_FILE = "flag_catalogue.json"
CATALOGUE_SYSTEM = "You are a helpful assistant."   # the prompt file sets its own role

PROFILES = {
    "gcc": {
        "doc_system": ("You are a GCC manual optimization extractor specialized in identifying compiler flags "
                       "and strategies that enhance the execution speed of compiled binaries."),
        "program_system": ("You are a code optimization expert specializing in analyzing program structures that impact the "
                           "final generated files' execution speed. "),
        "integration_system": ("You are a compiler optimization expert. You will analyze code structure and select the most "
                               "impactful GCC optimization flags (about 24-26), guided by expert flag groupings and their descriptions."),
        "doc_temperature_key": "doc", "mode": "gcc",
        "catalogue_prompt": "flag_catalogue_gcc.txt", "catalogue_sep": ", ",
        "catalogue_versioned": [("onlinedocs/gcc-12.1.0/", "onlinedocs/gcc-{v}/"), ("GCC 12 ", "GCC {major} ")],
    },
    "llvm": {
        "doc_system": ("You are a LLVM manual optimization expert specialized in identifying transform passes "
                       "and strategies that enhance the execution speed of compiled binaries."),
        "program_system": ("You are a code optimization expert specializing in analyzing program structures that impact the "
                           "final generated files' execution speed. "),
        "integration_system": ("You are a compiler optimization expert. You will analyze code structure and select the most "
                               "impactful LLVM optimization passes, guided by expert passes classifications and their descriptions."),
        "doc_temperature_key": "doc", "mode": "llvm",
        "catalogue_prompt": "flag_catalogue_llvm.txt", "catalogue_sep": "\n",
        "catalogue_versioned": [("releases.llvm.org/18.1.8/", "releases.llvm.org/{v}/"), ("LLVM 18 ", "LLVM {major} ")],
    },
}


# ---------- stage 0: flag catalogue ----------
def _catalogue_prompt(flag_pool, mode="gcc", version=None):
    """Catalogue prompt with the pool filled in. version (e.g. "11.4.0") rewrites the compiler name and doc link."""
    p = PROFILES[mode]
    with open(os.path.join(PROMPT_DIR, p["catalogue_prompt"]), encoding="utf-8") as f:
        text = f.read().replace("{flag_list}", p["catalogue_sep"].join(flag_pool))
    if version:
        major = version.split(".")[0]
        for old, new in p["catalogue_versioned"]:
            text = text.replace(old, new.format(v=version, major=major))
    return text


_ASSIGN_RE = re.compile(r"^[ \t]*([A-Za-z_][A-Za-z0-9_]*)[ \t]*=[ \t]*\[(.*?)\]", re.M | re.S)
_QUOTED_RE = re.compile(r"'([^'\n]*)'|\"([^\"\n]*)\"")


def parse_catalogue(text):
    """{name: [entries]} from the `name = [ ... ]` lists in an LLM answer, ignoring fences and prose."""
    text = "\n".join(ln for ln in text.splitlines() if not ln.strip().startswith("```"))
    groups = {}
    for m in _ASSIGN_RE.finditer(text):
        body = re.sub(r"#[^\n]*", "", m.group(2))
        groups.setdefault(m.group(1), []).extend((a or b).strip() for a, b in _QUOTED_RE.findall(body) if (a or b).strip())
    return groups


def _pass_name(p):
    """Strip all wrappers: 'function(loop(indvars))' gives 'indvars'."""
    q = pass_inner_name(p)
    return p if q == p else _pass_name(q)


def clean_catalogue(groups, flag_pool, mode="gcc"):
    """Returns (catalogue, dropped) without names outside the pool or repeats (first group wins)."""
    if mode == "llvm":
        known = {}
        for p in flag_pool:
            known.setdefault(p, _pass_name(p)); known.setdefault(_pass_name(p), _pass_name(p))
    else:
        known = {f: f for f in flag_pool}
    out, seen, rejected, dups = {}, set(), [], []
    for g, names in groups.items():
        keep = []
        for n in names:
            c = known.get(n)
            if c is None:
                rejected.append(n)
            elif c in seen:
                dups.append(c)
            else:
                seen.add(c); keep.append(c)
        if keep:
            out[g] = keep
    return out, {"rejected_not_in_pool": rejected, "duplicates_removed": dups,
                 "empty_groups_dropped": [g for g in groups if g not in out]}


def load_flag_catalogue(path):
    """{group: [flags]} in file order."""
    with open(path, encoding="utf-8") as f:
        return json.load(f)["groups"]


def _catalogue_flags(catalogue):
    return [f for g in catalogue.values() for f in g]


def _catalogue_text(catalogue):
    """'- <group>:\\n  [<flags>]\\n' per group, as the prompts expect."""
    return "".join(f"- {k}:\n  {list(v)}\n" for k, v in catalogue.items())


def _doc_prompt(manual_text, catalogue, mode="gcc"):
    if mode == "llvm":
        return (f"\n    This is a new manual chunk:\n    {manual_text}\n"
                f"    Step 1: Refer to the above manual chunk, extract functional descriptions for the following every pass in groups:\n"
                f"    {_catalogue_flags(catalogue)}\n"
                f"    Step 2: For each found pass, attach a short functional description focusing on how it improves execution speed.\n"
                f"    Step 3: Also scan this chunk for any other transform passes not listed above but relevant to speed optimization, and extract their descriptions.\n"
                f"    Return result as JSON:\n"
                f"    {{ \"new_descriptions\": {{ pass: description, ... }}, \"new_passes_found\": [flag, ...] }}\n")
    return (f"\nThis is a new manual chunk:\n{manual_text}\n\n"
            f"Step 1: From the above manual chunk, extract functional descriptions for any of the following flags if found:\n"
            f"{_catalogue_flags(catalogue)}\n\n"
            f"Step 2: For each found flag, attach a short functional description focusing on how it improves execution speed.\n"
            f"If a flag is not described in this chunk, ignore it for now — it may appear in future chunks.\n\n"
            f"Step 3: Also scan this chunk for any other compiler flags not listed above but relevant to speed optimization, and extract their descriptions if present. Be selective — only include flags that are genuinely impactful for execution speed (not warnings, debug, or stylistic options).\n\n"
            f"Return result as JSON:\n"
            f"{{ \"new_descriptions\": {{ flag: description, ... }}, \"new_flags_found\": [flag, ...] }}\n")


def _program_prompt(chunk, mode="gcc"):
    if mode == "llvm":
        return (f"Analyze the following code:\n{chunk}\n\n"
                "To ensure a thorough analysis, follow this step-by-step approach:\n"
                "1. Examine the code to identify speed-performance-critical structures. Identify loops, function calls, memory access patterns, controlflow, scalar, vectorization, and other structures affecting execution speed.\n"
                "2. Analyze how these structures influence execution speed. Determine potential performance bottlenecks, such as inefficient memory usage, redundant computations, or suboptimal control flows.\n"
                "3. Explain how these structures could impact the final generated  file's execution speed performance.\n"
                "4. Suggest specific LLVM compiler transform passes, refactoring strategies, or alternative implementations to improve execution speed performance.Filter out basic optimization levels."
                "5. Structure your response clearly, linking each identified issue to a concrete optimization recommendation.")
    return (f"Analyze the following code:\n{chunk}\n\n"
            "To ensure a thorough analysis, follow this step-by-step approach:\n"
            "1. Examine the code to identify speed-performance-critical structures. Identify loops, function calls, memory access patterns, and other structures affecting execution speed.\n"
            "2. Analyze how these structures influence execution speed. Determine potential performance bottlenecks, such as inefficient memory usage, redundant computations, or suboptimal control flows.\n"
            "3. Explain how these structures could impact the final generated  file's execution speed performance.\n"
            "4. Suggest specific compiler flags, refactoring strategies, or alternative implementations to improve execution speed performance.Filter out basic optimization levels: ('-O', '-O2', '-O3', '-Ofast', '-Og', '-Os', '-Oz') and only consider their included specific flags. For example, if you want to suggest '-O3',then you should consider all single flags mentioned in basic '-O3' optimization level;"
            "5. Structure your response clearly, linking each identified issue to a concrete optimization recommendation.")


def _integration_prompt(ma_chunk, pa_chunk, catalogue, mode="gcc"):
    groups = _catalogue_text(catalogue)
    if mode == "llvm":
        return ("You are given:\n"
                "1. A chunk of optimization flag descriptions from the LLVM manual (with detailed effects):\n"
                + ma_chunk +
                "\n\n2. Program structure analysis for a specific performance-critical program:\n"
                + pa_chunk +
                "\n\n3. Expert-suggested passes classifications by usages:\n" + groups + "\n"
                "Your task:\n"
                "Step 1: Identify the most impactful code structures (e.g., loops, functions, branches) based on the provided program analysis.\n"
                "Step 2: For each structure, select relevant passes from the expert groupings above.\n"
                "Step 3: Cross-check those passes with their descriptions in the manual and keep only those with significant performance impact according to the analysis.\n"
                "Step 4: If you identify additional impactful passes in the manual not in expert groupings, include them in a separate section.\n\n"
                "Constraints:\n"
                "- Justify briefly (1 sentence) why each passes is selected.\n\n"
                "Output Format:\n"
                "- Most impactful passes for execution speed:\n"
                "  [\n"
                "    {\"passes\": \"<pass name>\", \"reason\": \"...\"},\n"
                "    {\"passes\": \"<pass name>\", \"reason\": \"...\"},\n"
                "    ...\n"
                "  ]\n"
                "- Additional impactful passess found outside expert groups:\n"
                "  [\n"
                "    {\"passes\": \"<pass name>\", \"reason\": \"...\"},\n"
                "    ...\n"
                "  ]\n")
    return ("You are given:\n"
            "1. A chunk of optimization flag descriptions from the GCC manual (with detailed effects):\n"
            + ma_chunk +
            "\n\n2. Program structure analysis for a specific performance-critical program:\n"
            + pa_chunk +
            "\n\n3. Expert-suggested flag groupings by code structure:\n" + groups + "\n"
            "Your task:\n"
            "Step 1: Identify the most impactful code structures (e.g., loops, functions, branches) based on the provided program analysis.\n"
            "Step 2: For each structure, select relevant flags from the expert groupings above.\n"
            "Step 3: Cross-check those flags with their descriptions in the manual and keep only those with significant performance impact according to the analysis.\n"
            "Step 4: If you identify additional impactful flags in the manual that are NOT in the expert groupings above, include them in a separate section — at most 3 such flags, only if they have clear and direct performance impact for this specific program.\n\n"
            "Constraints:\n"
            "- For the main section (from expert groupings), be selective: aim for about 24-26 truly impactful flags. If your initial pick exceeds 26, cut it down to the top 26 by performance impact.\n"
            "- For the additional section (outside groupings), cap strictly at 3 flags. Prefer fewer (or none) if not clearly justified.\n"
            "- Justify briefly (1 sentence) why each flag is selected.\n\n"
            "Output Format:\n"
            "- Most impactful flags for execution speed:\n"
            "  [\n"
            "    {\"flag\": \"-floop-vectorize\", \"reason\": \"Loops dominate runtime and this flag enables SIMD vectorization.\"},\n"
            "    {\"flag\": \"-finline-functions\", \"reason\": \"Hot call sites benefit from inlining.\"},\n"
            "    {\"flag\": \"-ftree-loop-im\", \"reason\": \"Hoists loop-invariant work out of hot loops.\"}\n"
            "    // ... about 24-26 total\n"
            "  ]\n"
            "- Additional impactful flags found outside expert groups (max 3):\n"
            "  [\n"
            "    {\"flag\": \"-fexpensive-optimizations\", \"reason\": \"General performance boost in CPU-intensive workloads.\"}\n"
            "    // ... up to 3 total, only if clearly justified\n"
            "  ]\n")


def split_text_into_chunks(text, max_token_length):
    """Chunk by word count. A paragraph over the limit is cut into limit-sized pieces."""
    paras = []
    for paragraph in text.split("\n"):
        words = paragraph.split(" ")
        if len(paragraph.split()) <= max_token_length:
            paras.append(paragraph)
        else:
            for i in range(0, len(words), max_token_length):
                paras.append(" ".join(words[i:i + max_token_length]))
    chunks, cur, n = [], [], 0
    for paragraph in paras:
        L = len(paragraph.split())
        if n + L > max_token_length:
            chunks.append("\n".join(cur)); cur, n = [], 0
        cur.append(paragraph); n += L
    if cur:
        chunks.append("\n".join(cur))
    return chunks


def _read_pdf_text(path):
    try:
        from PyPDF2 import PdfReader
    except ImportError:  # newer name
        from pypdf import PdfReader
    reader = PdfReader(path)
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _read_manual(path):
    low = path.lower()
    if low.endswith(".pdf"):
        return _read_pdf_text(path)
    txt = open(path, encoding="utf-8", errors="ignore").read()
    if low.endswith((".html", ".htm")):
        from html.parser import HTMLParser

        class _T(HTMLParser):
            def __init__(self):
                super().__init__(); self.out = []; self.skip = 0
            def handle_starttag(self, tag, attrs):
                if tag in ("script", "style"): self.skip += 1
                if tag in ("p", "div", "li", "h1", "h2", "h3", "h4", "tr", "br", "dt", "dd"): self.out.append("\n")
            def handle_endtag(self, tag):
                if tag in ("script", "style"): self.skip -= 1
            def handle_data(self, d):
                if not self.skip: self.out.append(d)
        t = _T(); t.feed(txt); txt = "".join(t.out)
    return txt


class Analyzer:
    def __init__(self, client, cfg, cache_dir, log=print, compiler="gcc", version=None):
        self.client = client
        self.version = version              # set only if it differs from the version the prompts name
        self.temps = cfg["temperature"]
        self.cache_dir = cache_dir          # e.g. LLM_cache/gcc12
        self.log = log
        self.profile = PROFILES[compiler]
        self.mode = self.profile["mode"]
        os.makedirs(cache_dir, exist_ok=True)

    # ---------- stage 0: flag catalogue ----------
    def flag_catalogue(self, flag_pool, force=False):
        """{group: [flags]}: one LLM call grouping the pool by targeted code structure."""
        out = os.path.join(self.cache_dir, CATALOGUE_FILE)
        if os.path.exists(out) and not force:
            self.log(f"[llm] flag catalogue cache hit: {out}")
            return load_flag_catalogue(out)
        t0 = time.time(); u0 = dict(self.client.usage())
        prompt_file = os.path.join(PROMPT_DIR, self.profile["catalogue_prompt"])
        self.log(f"[llm] flag catalogue: {len(flag_pool)} flags/passes, prompt {prompt_file}")
        # same temperature as Doc_Analysis, both read the docs
        resp = self.client.chat(CATALOGUE_SYSTEM, _catalogue_prompt(flag_pool, self.mode, self.version), self.temps["doc"])
        raw_out = out.replace(".json", ".raw.log")
        with open(raw_out, "w", encoding="utf-8") as f:
            f.write(resp + "\n")
        groups, dropped = clean_catalogue(parse_catalogue(resp), flag_pool, self.mode)
        if not groups:
            raise RuntimeError(f"no `name = [...]` flag groups found in the catalogue answer ({raw_out}); "
                               f"{out} left unchanged")
        prev = None
        if os.path.exists(out):
            prev = out.replace(".json", ".prev.json")
            os.replace(out, prev)
        payload = {"groups": groups,
                   "_meta": _meta(self.client, u0, t0, prompt_file, flag_pool_size=len(flag_pool),
                                  n_groups=len(groups), n_entries=len(_catalogue_flags(groups)), **dropped)}
        with open(out, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
        self.log(f"[llm] flag catalogue: {len(groups)} groups, {payload['_meta']['n_entries']} entries -> {out}; "
                 f"{len(dropped['rejected_not_in_pool'])} names not in the pool rejected: {dropped['rejected_not_in_pool']}")
        self._warn_stale(out, prev)
        return groups

    def _warn_stale(self, out, prev):
        """Warn that cached outputs built on the old catalogue are still used."""
        doc = os.path.join(self.cache_dir, "doc_analysis.json")
        pdir = os.path.join(self.cache_dir, "programs")
        n_prog = sum(os.path.exists(os.path.join(pdir, s, "impactful_flags.json"))
                     for s in (os.listdir(pdir) if os.path.isdir(pdir) else []))
        stale = ([f"{doc} (Doc_Analysis)"] if os.path.exists(doc) else []) + \
                ([f"Integration outputs of {n_prog} program(s) under {pdir}"] if n_prog else [])
        if not stale:
            return
        self.log(f"WARNING: flag catalogue regenerated -> {out}" + (f" (previous one kept as {prev})" if prev else "")
                 + ". Cached outputs built with the previous catalogue are stale but still reused on a cache hit: "
                 + "; ".join(stale) + ". To rebuild them with the new catalogue, move doc_analysis.json away and "
                 "rerun with --llm_mode force.")

    # ---------- stage 1: Doc_Analysis ----------
    def doc_analysis(self, manual_path, catalogue, force=False):
        out = os.path.join(self.cache_dir, "doc_analysis.json")
        if os.path.exists(out) and not force:
            self.log(f"[llm] Doc_Analysis cache hit: {out}")
            return out
        os.makedirs(os.path.dirname(out), exist_ok=True)
        t0 = time.time(); u0 = dict(self.client.usage())
        text = _read_manual(manual_path)
        chunks = split_text_into_chunks(text, 4000)
        descriptions, new_flags, raw = {}, set(), []
        for i, ch in enumerate(chunks, 1):
            self.log(f"[llm] Doc_Analysis chunk {i}/{len(chunks)}")
            resp = self.client.chat(self.profile["doc_system"], _doc_prompt(ch, catalogue, self.mode), self.temps["doc"])
            raw.append(resp)
            js = _try_json(resp)
            if isinstance(js, dict):
                descriptions.update(js.get("new_descriptions", {}) or {})
                new_flags.update(js.get("new_flags_found", []) or js.get("new_passes_found", []) or [])
        payload = {"all_flag_descriptions": descriptions, "new_flags_found": sorted(new_flags),
                   "_meta": _meta(self.client, u0, t0, manual_path)}
        with open(out, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        with open(out.replace(".json", ".raw.log"), "w", encoding="utf-8") as f:
            f.write("\n\n".join(raw))
        return out

    # ---------- stage 2: Program_Analysis ----------
    def program_analysis(self, analysis_dir, bench_slug, force=False):
        pdir = os.path.join(self.cache_dir, "programs", bench_slug)
        out = os.path.join(pdir, "program_analysis.log")
        if os.path.exists(out) and not force:
            self.log(f"[llm] Program_Analysis cache hit: {out}")
            return out
        os.makedirs(pdir, exist_ok=True)
        t0 = time.time(); u0 = dict(self.client.usage())
        combined = []
        files = sorted(fn for fn in os.listdir(analysis_dir) if fn.endswith(".c"))
        for fn in files:
            with open(os.path.join(analysis_dir, fn), "r", encoding="utf-8", errors="ignore") as f:
                code = f.read()
            chunks = split_text_into_chunks(code, 1500)
            results = []
            for i, ch in enumerate(chunks, 1):
                self.log(f"[llm] Program_Analysis {fn} chunk {i}/{len(chunks)}")
                results.append(self.client.chat(self.profile["program_system"], _program_prompt(ch, self.mode), self.temps["program"]))
            combined.append(f"Analysis for {fn}:\n{results}\n")
        with open(out, "w", encoding="utf-8") as f:
            f.write("\n\n".join(combined) + "\n")
        with open(os.path.join(pdir, "program_analysis.meta.json"), "w") as f:
            json.dump(_meta(self.client, u0, t0, analysis_dir, n_files=len(files)), f, indent=2)
        return out

    # ---------- stage 3: Integration, then validator ----------
    def integrate(self, doc_json, program_log, bench_slug, flag_pool, catalogue, force=False):
        pdir = os.path.join(self.cache_dir, "programs", bench_slug)
        out = os.path.join(pdir, "impactful_flags.json")
        raw_out = os.path.join(pdir, "integration.log")
        if os.path.exists(out) and not force:
            self.log(f"[llm] Integration cache hit: {out}")
            with open(out) as f:
                return json.load(f)
        os.makedirs(pdir, exist_ok=True)
        t0 = time.time(); u0 = dict(self.client.usage())
        ma_text = open(doc_json, encoding="utf-8").read()
        pa_text = open(program_log, encoding="utf-8").read()
        ma_chunks = split_text_into_chunks(ma_text, 2000)
        pa_chunks = split_text_into_chunks(pa_text, 2000)
        raw = []
        for i, ma in enumerate(ma_chunks, 1):
            for j, pa in enumerate(pa_chunks, 1):
                self.log(f"[llm] Integration MA {i}/{len(ma_chunks)} x PA {j}/{len(pa_chunks)}")
                raw.append(self.client.chat(self.profile["integration_system"], _integration_prompt(ma, pa, catalogue, self.mode), self.temps["integration"]))
        raw_text = "\n".join(raw)
        with open(raw_out, "w", encoding="utf-8") as f:
            f.write(raw_text + "\n")
        candidates = extract_candidate_flags(raw_text, self.mode)
        valid, invalid = validate_flags(candidates, flag_pool, self.mode)
        payload = {"benchmark": bench_slug, "impactful_flags": valid, "n_impactful": len(valid),
                   "rejected_by_validator": invalid, "n_candidates": len(candidates),
                   "_meta": _meta(self.client, u0, t0, program_log)}
        with open(out, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
        return payload


def _meta(client, u0, t0, source, **extra):
    u1 = client.usage()
    m = {"source": str(source), "wall_clock_s": round(time.time() - t0, 1),
         "calls": u1["calls"] - u0["calls"],
         "prompt_tokens": u1["prompt_tokens"] - u0["prompt_tokens"],
         "completion_tokens": u1["completion_tokens"] - u0["completion_tokens"],
         "api_time_s": round(u1["api_time_s"] - u0["api_time_s"], 1),
         "wait_s": round(u1["wait_s"] - u0["wait_s"], 1),
         "model": client.model, "provider": client.provider, "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")}
    m.update(extra)
    return m


def _try_json(text):
    """JSON object from a Doc_Analysis answer, fences and prose allowed. None if absent."""
    s = text.strip()
    if "```" in s:
        parts = s.split("```")
        for p in parts:
            p = p.strip()
            if p.startswith("json"):
                p = p[4:].strip()
            if p.startswith("{"):
                s = p; break
    start, end = s.find("{"), s.rfind("}")
    if start == -1 or end == -1:
        return None
    try:
        return json.loads(s[start:end + 1])
    except json.JSONDecodeError:
        return None


def load_cached_impactful_flags(cache_dir, bench_slug):
    p = os.path.join(cache_dir, "programs", bench_slug, "impactful_flags.json")
    if os.path.exists(p):
        with open(p) as f:
            return json.load(f)
    return None


# ---- LLM cost accounting, kept out of the tuning budget ----
# USD per 1M tokens, fallback if llm_config.json has no "pricing_usd_per_1m_tokens"
DEFAULT_PRICING = {"gpt-4.1": {"prompt": 2.0, "completion": 8.0}}
_STAGE_KEYS = ("wall_clock_s", "api_time_s", "wait_s", "calls", "prompt_tokens", "completion_tokens", "model", "timestamp")


def _pricing(model, cfg_pricing=None):
    if cfg_pricing:
        return {"prompt": float(cfg_pricing["prompt"]), "completion": float(cfg_pricing["completion"])}
    for name, p in DEFAULT_PRICING.items():
        if str(model or "").startswith(name):
            return dict(p)
    return None


def _stage_record(path, key=None):
    if not os.path.exists(path):
        return {"recorded": False, "reason": "not run"}
    with open(path) as f:
        m = json.load(f)
    m = m.get(key, {}) if key else m
    if "calls" not in m:
        return {"recorded": False, "reason": m.get("source", "no usage metadata")}
    return {"recorded": True, **{k: m[k] for k in _STAGE_KEYS if k in m}}


def llm_part_record(cache_dir, bench_slug, cfg_pricing=None):
    """Time, calls, tokens and cost per analyzer stage for one program, from the cache metadata.
    Catalogue and Doc_Analysis are shared by all programs, so they are listed but left out of the program total."""
    pdir = os.path.join(cache_dir, "programs", bench_slug)
    stages = {"flag_catalogue": _stage_record(os.path.join(cache_dir, CATALOGUE_FILE), "_meta"),
              "doc_analysis": _stage_record(os.path.join(cache_dir, "doc_analysis.json"), "_meta"),
              "program_analysis": _stage_record(os.path.join(pdir, "program_analysis.meta.json")),
              "integration": _stage_record(os.path.join(pdir, "impactful_flags.json"), "_meta")}
    model = next((st.get("model") for st in stages.values() if st.get("model")), None)
    pricing = _pricing(model, cfg_pricing)
    for st in stages.values():
        if st.get("recorded") and pricing:
            st["cost_usd"] = round(st["prompt_tokens"] / 1e6 * pricing["prompt"]
                                   + st["completion_tokens"] / 1e6 * pricing["completion"], 4)
    per_prog = [stages["program_analysis"], stages["integration"]]
    total = None
    if all(st.get("recorded") for st in per_prog):
        total = {k: round(sum(st.get(k) or 0 for st in per_prog), 4)
                 for k in ("wall_clock_s", "api_time_s", "wait_s", "calls", "prompt_tokens", "completion_tokens", "cost_usd")
                 if any(k in st for st in per_prog)}
    return {"benchmark": bench_slug, "model": model, "pricing_usd_per_1m_tokens": pricing,
            "note": "one-time LLM Knowledge Analyzer run for this program, reused by every repetition; "
                    "not part of the tuning time budget. The flag catalogue and Doc_Analysis are shared by all "
                    "programs of the compiler.",
            "program_total": total, "stages": stages}
