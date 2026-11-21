#!/usr/bin/env python3
"""LISPA driver: runs the LLM analyzer (or reads its cache), builds the warm-start flag order, then runs
LISPA and the baselines for N repetitions under one time budget.

  python3 run_lispa.py --benchmark C8 --llm_config llm_config.json --time_budget 6000 --reps 5
  python3 run_lispa.py --benchmark C2 C4 C6 C12 P3 --llm_mode cache --methods lispa bounce boca rio cfsca pdcat
  python3 run_lispa.py --compiler llvm --benchmark C3 C6 P2 --llm_mode cache --methods lispa bounce comptuner boca rio
  python3 run_lispa.py --benchmark C8 --llm_config llm_config.json --regen_catalogue --reps 0
  python3 run_lispa.py --benchmark C8 --docker lispa --cpuset 0-1     # on the host: a new container per repetition

Outputs
  LLM_cache/<gcc12|llvm18>/flag_catalogue.json      flag catalogue (analyzer stage 0), shared by all programs
  LLM_cache/<gcc12|llvm18>/programs/<bench>/impactful_flags.json   validated impactful flags, token/time usage
                                                    (other GCC/LLVM major version N: LLM_cache/<gccN|llvmN>)
  results/<bench>/<method>/rep_<i>/     optimizer log (lispa.txt, bounce.txt, boca.log, rio.log, cfsca.log, pdcat.log,
                                        comptuner.log). LISPA/Bounce also write *.pkl (all evaluated configs) and
                                        flags_order.json, LISPA also llm_part.json (LLM time, calls, tokens, cost,
                                        outside the time budget)
"""
import argparse
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, REPO)

from lispa.bench import resolve_benchmark, load_registry            # noqa: E402
from lispa.flags import load_flag_pool, build_warm_start_order      # noqa: E402

HDBO_DIR = os.path.join(REPO, "HDBO_part")
BOCA = os.path.join(REPO, "baselines", "boca", "boca.py")
RIO = os.path.join(REPO, "baselines", "rio", "rio.py")
CFS_DIR = os.path.join(REPO, "baselines", "cfsca")
CT_DIR = os.path.join(REPO, "baselines", "comptuner")
PDCAT_DIR = os.path.join(REPO, "baselines", "pdcat")
ALL_METHODS = ["lispa", "bounce", "boca", "rio", "cfsca", "pdcat", "comptuner"]
GCC = "gcc"

# flag pool, manual and cache per compiler. LLM_cache/<cache> is only reused under the same major version
COMPILERS = {
    "gcc":  {"pool": "162flags.txt", "manual": os.path.join("Manual", "manual.pdf"), "cache": "gcc12",
             "major": 12, "made_for": "GCC 12.2.0",
             "methods": ["lispa", "bounce", "boca", "rio", "cfsca", "pdcat"]},
    "llvm": {"pool": "llvm18_passes.txt", "manual": os.path.join("Manual", "LLVM18_Passes.html"), "cache": "llvm18",
             "major": 18, "made_for": "LLVM 18.1.8",
             "methods": ["lispa", "bounce", "boca", "rio", "comptuner"]},
}
LLM_METHODS = ["lispa"]                         # methods that read analyzer outputs


def log(msg):
    print(f"[run_lispa {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def sh(cmd, cwd=None, log_path=None):
    printable = cmd if isinstance(cmd, str) else " ".join(shlex.quote(c) for c in cmd)
    log(f"$ (cd {cwd or '.'} && {printable})")
    if log_path:
        with open(log_path, "a") as lf:
            r = subprocess.run(cmd, cwd=cwd, shell=isinstance(cmd, str), stdout=lf, stderr=subprocess.STDOUT)
    else:
        r = subprocess.run(cmd, cwd=cwd, shell=isinstance(cmd, str))
    if r.returncode != 0:
        log(f"WARNING: command exited with {r.returncode}")
    return r.returncode


def _tool_output(cmd):
    """stdout+stderr of `cmd`, or None if it fails."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return (r.stdout + r.stderr) if r.returncode == 0 else None


def parse_compiler_version(compiler, text, extra=None):
    """Returns (version, description). gcc: text/extra = `gcc --version` / `gcc -dumpfullversion`, llvm: `opt --version` /
    `clang --version`. version is None if the tool is missing or not real GCC/LLVM (e.g. Apple clang as `gcc`)."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if compiler == "gcc":
        if not lines:
            return None, "unknown (no working `gcc` on PATH)"
        if "clang" in lines[0].lower():
            return None, f"not GCC: `gcc` is {lines[0]}"
        m = re.fullmatch(r"\s*(\d+(?:\.\d+)*)\s*", extra or "") or re.search(r"(\d+\.\d+(?:\.\d+)?)\s*$", lines[0]) \
            or re.search(r"(\d+\.\d+(?:\.\d+)?)", lines[0])
        return (m.group(1), f"GCC {m.group(1)}") if m else (None, f"unknown (`gcc --version`: {lines[0]})")
    m = re.search(r"LLVM version (\d+\.\d+(?:\.\d+)?)", text or "")
    if m:
        return m.group(1), f"LLVM {m.group(1)} (opt)"
    for ln in (extra or "").splitlines():
        if "clang version" in ln:
            m = re.search(r"clang version (\d+\.\d+(?:\.\d+)?)", ln)
            if "apple" in ln.lower() or not m:
                return None, f"not LLVM: `clang` is {ln.strip()}"
            return m.group(1), f"LLVM {m.group(1)} (clang)"
    return None, "unknown (no working `opt` or `clang` on PATH)"


def installed_compiler_version(compiler):
    if compiler == "gcc":
        return parse_compiler_version("gcc", _tool_output(["gcc", "--version"]), _tool_output(["gcc", "-dumpfullversion"]))
    return parse_compiler_version("llvm", _tool_output(["opt", "--version"]), _tool_output(["clang", "--version"]))


def select_llm_cache(args, comp, version_fn=installed_compiler_version):
    """Returns (cache_dir, version, mismatch). Shipped cache if the major version matches or no method needs it,
    else LLM_cache/<gccN|llvmN> (None if version unknown) with mismatch set. --llm_cache_dir wins."""
    shipped = os.path.join(REPO, "LLM_cache", comp["cache"])
    if args.llm_cache_dir:
        return os.path.abspath(args.llm_cache_dir), None, None
    if not (set(args.methods) & set(LLM_METHODS) or args.regen_catalogue):
        return shipped, None, None
    version, desc = version_fn(args.compiler)
    major = int(version.split(".")[0]) if version else None
    if major == comp["major"]:
        log(f"installed compiler: {desc}")
        return shipped, version, None
    vdir = os.path.join(REPO, "LLM_cache", f"{args.compiler}{major}") if major is not None else None
    return vdir, version, desc


def check_llm_cache_mismatch(args, comp, desc, slugs):
    """Version mismatch: go on only if the version-specific cache is complete or the analyzer can run."""
    from lispa.llm_pipeline import load_cached_impactful_flags
    rel = lambda p: os.path.relpath(p, REPO)
    shipped = os.path.join("LLM_cache", comp["cache"])
    others = [m for m in comp["methods"] if m not in LLM_METHODS]
    made = " and ".join("%s (LLM_cache/%s)" % (c["made_for"], c["cache"]) for c in COMPILERS.values())
    head = (f"The shipped analyzer outputs in LLM_cache/ were produced for {made} and are provided for reference. "
            f"The installed compiler is {desc}, so {shipped}/ is not reused")
    tail = (f"To reuse the {comp['made_for']} outputs deliberately, pass --llm_cache_dir {shipped}. Baselines that need "
            f"no analyzer output can still be run: --methods {' '.join(others)}.")
    if args.cache_dir is None:
        raise SystemExit(f"{head}, and no version-specific cache can be chosen. {tail}")
    missing = [s for s in slugs if args.llm_mode == "force" or not load_cached_impactful_flags(args.cache_dir, s)]
    if not missing and not args.regen_catalogue:
        log(f"WARNING: {head}; using the analyzer outputs made for this version in {rel(args.cache_dir)}/")
        return
    api = bool(args.llm_config) and os.path.isfile(args.llm_config) and args.llm_mode != "cache"
    if missing and not api:
        raise SystemExit(f"{head}, and {rel(args.cache_dir)}/ has no analyzer output for {' '.join(missing)}. "
                         f"Run LISPA end to end for your compiler version (configure llm_config.json and pass "
                         f"--llm_config llm_config.json, without --llm_mode cache, so the analyzer can run; outputs go "
                         f"to {rel(args.cache_dir)}/), or run the analyzer once for this version first (--reps 0). {tail}")
    if missing and not args.manual_given and not os.path.exists(os.path.join(args.cache_dir, "doc_analysis.json")):
        raise SystemExit(f"{head}. To run the analyzer for this version, supply the manual of your compiler version "
                         f"with --manual PATH ({comp['manual']} is the {comp['made_for']} manual; pass it explicitly "
                         f"to use it anyway). {tail}")
    log(f"WARNING: {head}; running the analyzer for this version, outputs in {rel(args.cache_dir)}/")


def make_analyzer(args):
    if not args.llm_config:
        raise SystemExit("--llm_config is required to run the LLM analyzer (copy llm_config.example.json)")
    from lispa.config import load_llm_config, redacted
    from lispa.llm_client import LLMClient
    from lispa.llm_pipeline import Analyzer
    cfg = load_llm_config(args.llm_config)
    log(f"LLM config: {json.dumps(redacted(cfg))}")
    client = LLMClient(cfg)
    return Analyzer(client, cfg, args.cache_dir, log=log, compiler=args.compiler, version=args.other_version), client


def run_llm_stage(args, bench, pool):
    """Validated impactful flags for `bench` (may be empty)."""
    from lispa.llm_pipeline import load_cached_impactful_flags
    slug = bench.slug()
    cached = load_cached_impactful_flags(args.cache_dir, slug)
    if cached and args.llm_mode != "force":
        log(f"impactful flags from cache ({len(cached['impactful_flags'])}): {args.cache_dir}/programs/{slug}/impactful_flags.json")
        return cached["impactful_flags"]
    if args.llm_mode == "cache":
        raise SystemExit(f"No cached analyzer output for {slug} and --llm_mode cache. Run once with --llm_config.")
    an, client = make_analyzer(args)
    t0 = time.time()
    catalogue = an.flag_catalogue(pool)         # stage 0, only rebuilt by --regen_catalogue
    doc = an.doc_analysis(args.manual, catalogue, force=False)
    prog = an.program_analysis(bench.analysis_dir, slug, force=(args.llm_mode == "force"))
    res = an.integrate(doc, prog, slug, pool, catalogue, force=(args.llm_mode == "force"))
    log(f"analyzer done in {time.time() - t0:.0f}s: {res['n_impactful']} impactful flags "
        f"({len(res['rejected_by_validator'])} rejected by validator); usage {client.usage()}")
    return res["impactful_flags"]


def llm_part_summary(args, bench):
    """LLM cost record for llm_part.json (not counted in the tuning budget)."""
    from lispa.llm_pipeline import llm_part_record
    try:
        cfg_pricing = None
        if args.llm_config:
            with open(args.llm_config) as f:
                cfg_pricing = json.load(f).get("pricing_usd_per_1m_tokens")
        rec = llm_part_record(args.cache_dir, bench.slug(), cfg_pricing)
    except Exception as e:                      # accounting never stops a run
        log(f"WARNING: could not assemble the LLM-part record: {e}")
        return None
    t = rec["program_total"]
    if t:
        cost = f", ${t['cost_usd']:.2f}" if "cost_usd" in t else ""
        log(f"LLM part (one-time, outside the tuning budget): {t['wall_clock_s'] / 60:.1f} min, {t['calls']} calls, "
            f"{t['prompt_tokens']} prompt + {t['completion_tokens']} completion tokens{cost}")
    else:
        log("LLM part: no usage was recorded for this program's analyzer outputs (imported cache)")
    return rec


def common_args(bench):
    return ["--compile_tmpl", bench.compile_tmpl, "--baseline_cmd", bench.baseline_cmd,
            "--run_cmd", bench.run_cmd, "--clean_cmd", bench.clean_cmd, "--check_cmd", bench.check_cmd]


def run_lispa_rep(args, bench, pool, impactful, out_dir, vanilla=False, llm_rec=None):
    """One LISPA rep (impactful flags first, in the head bins; warm start in main.py). vanilla=True: plain Bounce."""
    order, k = (list(pool), 0) if vanilla else build_warm_start_order(pool, impactful)
    fo = os.path.join(out_dir, "flags_order.json")
    os.makedirs(out_dir, exist_ok=True)
    if llm_rec and not vanilla:
        with open(os.path.join(out_dir, "llm_part.json"), "w") as f:
            json.dump(llm_rec, f, indent=1)
    with open(fo, "w") as f:
        json.dump({"order": order, "head_width": k, "impactful_flags": impactful, "benchmark": bench.name}, f, indent=1)
    name = "bounce" if vanilla else "lispa"
    cmd = [sys.executable, "main.py", "--src_dir", bench.src_dir, "--flags_order", fo, *common_args(bench),
           "--flag_mode", bench.flag_mode, "--time_budget", str(args.time_budget), "--n_measure", str(args.n_measure),
           "--output_dir", out_dir, "--name", name]
    if vanilla:
        cmd.append("--vanilla")
    return sh(cmd, cwd=HDBO_DIR, log_path=os.path.join(out_dir, "stdout.log"))


def run_simple_baseline(args, bench, script, out_dir, name):
    os.makedirs(out_dir, exist_ok=True)
    cmd = [sys.executable, script, "--src_dir", bench.src_dir, "--flags_file", args.flags_file, *common_args(bench),
           "--flag_mode", bench.flag_mode, "--time_budget", str(args.time_budget), "--n_measure", str(args.n_measure),
           "--log_file", os.path.join(out_dir, f"{name}.log")]
    return sh(cmd, cwd=os.path.dirname(script), log_path=os.path.join(out_dir, "stdout.log"))


def run_cfsca_rep(args, bench, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    # CFSCA picks its related flags first
    r = subprocess.run([sys.executable, "getrelated.py", "--source_path", bench.analysis_dir, "--flag_path", args.flags_file],
                       cwd=CFS_DIR, capture_output=True, text=True)
    last = [ln for ln in r.stdout.strip().splitlines() if ln.strip().startswith("[")]
    related = last[-1].strip("[] \n") if last else ""
    with open(os.path.join(out_dir, "related_flags.txt"), "w") as f:
        f.write(related + "\n")
    cmd = [sys.executable, "CFS.py", "--log_file", "cfsca.log", "--log_dir", out_dir, "--source_path", bench.src_dir,
           "--gcc_path", GCC, "--flag_path", args.flags_file, "--related_flags", related.replace(" ", ""),
           "--time_budget", str(args.time_budget), "--n_measure", str(args.n_measure),
           "--compile_tmpl", bench.compile_tmpl, "--run_cmd", bench.run_cmd, "--clean_cmd", bench.clean_cmd,
           "--check_cmd", bench.check_cmd]
    return sh(cmd, cwd=CFS_DIR, log_path=os.path.join(out_dir, "stdout.log"))


def run_comptuner_rep(args, bench, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    cmd = [sys.executable, "CompTuner.py", "--log_file", "comptuner.log", "--log_dir", out_dir,
           "--source_path", bench.src_dir, "--flag_path", args.flags_file, *common_args(bench),
           "--time_budget", str(args.time_budget), "--n_measure", str(args.n_measure)]
    return sh(cmd, cwd=CT_DIR, log_path=os.path.join(out_dir, "stdout.log"))


def run_pdcat_rep(args, bench, out_dir):
    """PDCAT uses its own sequences, constraints and flag order (tuning_flags.txt)."""
    os.makedirs(out_dir, exist_ok=True)
    cmd = [sys.executable, "PDCAT.py", "--log_file", "pdcat.log", "--log_dir", out_dir,
           "--source_path", bench.src_dir, "--gcc_path", GCC, "--flag_path", "tuning_flags.txt",
           "--sequences_path", "data.txt", "--constraints_path", "constraints.txt", "--permax", "2.5", "--permin", "0.8",
           "--time_budget", str(args.time_budget), "--n_measure", str(args.n_measure), *common_args(bench)]
    return sh(cmd, cwd=PDCAT_DIR, log_path=os.path.join(out_dir, "stdout.log"))


# --docker: a new container per repetition
def to_container(path):
    """Container path of a repo path (repo mounted at /home)."""
    rel = os.path.relpath(os.path.abspath(path), REPO)
    if rel == os.pardir or rel.startswith(os.pardir + os.sep):
        raise SystemExit(f"--docker: {path} is outside the repository, the only directory mounted in the container")
    return "/home" if rel == "." else "/home/" + rel.replace(os.sep, "/")


def child_args(args, benchmarks, rep_index=None):
    """run_lispa.py args for one container: analyzer only (rep_index None) or one rep reading the cache."""
    a = ["--benchmark", *[to_container(b) if os.path.isabs(b) else b for b in benchmarks],
         "--compiler", args.compiler, "--methods", *args.methods, "--time_budget", str(args.time_budget),
         "--reps", str(args.reps if rep_index else 0), "--n_measure", str(args.n_measure),
         "--llm_mode", "cache" if rep_index and set(args.methods) & set(LLM_METHODS) else args.llm_mode,
         "--output_dir", to_container(args.output_dir)]
    for opt, val in (("--llm_config", args.llm_config), ("--manual", args.manual_given and args.manual),
                     ("--llm_cache_dir", args.llm_cache_dir)):
        if val:
            a += [opt, to_container(val)]
    if args.regen_catalogue and not rep_index:
        a.append("--regen_catalogue")
    return a + (["--rep_index", str(rep_index)] if rep_index else [])


def docker_cmd(args, name, child):
    cmd = ["docker", "run", "--rm", "--init", "--name", name]
    if args.cpuset:
        cmd.append(f"--cpuset-cpus={args.cpuset}")
    if args.llm_config and os.path.isfile(args.llm_config):     # pass ${VAR} names only, docker reads the
        from lispa.config import _ENV_RE                         # values from the host env
        with open(args.llm_config, encoding="utf-8") as f:
            cfg = {k: v for k, v in json.load(f).items() if k != "_comment"}
        cmd += [x for v in dict.fromkeys(_ENV_RE.findall(json.dumps(cfg))) for x in ("-e", v)]
    return cmd + ["-v", f"{REPO}:/home", "-w", "/home", args.docker, "python3", "run_lispa.py", *child]


def run_container(cmd, name):
    log("$ " + " ".join(shlex.quote(c) for c in cmd))
    p = subprocess.Popen(cmd)
    try:
        return p.wait()
    except KeyboardInterrupt:
        log(f"interrupted: stopping container {name}")
        subprocess.run(["docker", "stop", "-t", "10", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        p.wait()
        raise SystemExit(130)


def run_docker(args):
    """Host side of --docker: analyzer in one container, then one fresh container per rep."""
    if not shutil.which("docker"):
        raise SystemExit("--docker: `docker` is not on PATH (or run run_lispa.py inside a container without --docker)")
    r = subprocess.run(["docker", "image", "inspect", args.docker], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"--docker: image {args.docker} not found or Docker daemon not reachable "
                         f"({(r.stderr or '').strip()[:300]}); build it with `docker build -t {args.docker} .`")
    registry = load_registry()
    slugs = [resolve_benchmark(spec, registry, compiler=args.compiler).slug() for spec in args.benchmark]
    tag = f"lispa-{os.getpid()}"
    if set(args.methods) & set(LLM_METHODS) or args.regen_catalogue:
        rc = run_container(docker_cmd(args, f"{tag}-analyzer", child_args(args, args.benchmark)), f"{tag}-analyzer")
        if rc != 0:
            raise SystemExit(f"--docker: the analyzer container exited with {rc}; no repetition was run")
    for i, spec in enumerate(args.benchmark, 1):
        for rep in range(1, args.reps + 1):
            name = f"{tag}-b{i}-rep{rep}"
            log(f"=== {spec} | rep {rep}/{args.reps} in a new container ({name})")
            rc = run_container(docker_cmd(args, name, child_args(args, [spec], rep)), name)
            if rc != 0:
                raise SystemExit(f"--docker: container {name} exited with {rc}; stopping")
            missing = [m for m in args.methods
                       if not os.path.isdir(os.path.join(args.output_dir, slugs[i - 1], m, f"rep_{rep}"))]
            if missing:
                log(f"WARNING: no output of {missing} for {spec} rep {rep}")
    log(f"done: results in {args.output_dir}/<benchmark>/<method>/rep_<i>/")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--benchmark", nargs="+", required=True,
                    help="paper ID (C1..C20, P1..P10), cbench/<name>, polybench/<name>, a key of benchmarks.json, or a directory")
    ap.add_argument("--compiler", choices=list(COMPILERS), default="gcc",
                    help="gcc: GCC 12.2.0 (or 11.4.0, depending on the image), 162 flags, baselines bounce/boca/rio/cfsca/pdcat; llvm: LLVM 18.1.8, 113 passes, cfsca -> comptuner")
    ap.add_argument("--methods", nargs="+", default=None, choices=ALL_METHODS,
                    help="optimizers to run (default: all applicable to --compiler)")
    ap.add_argument("--time_budget", type=int, default=6000, help="seconds per repetition (paper: 6000)")
    ap.add_argument("--reps", type=int, default=5, help="independent repetitions per method (paper: 5); 0 = run only the LLM analyzer")
    ap.add_argument("--n_measure", type=int, default=5, help="compile-and-run measurements per configuration, median used (paper: 5)")
    ap.add_argument("--llm_config", default=None, help="JSON with provider/model/api_key/temperatures (see llm_config.example.json)")
    ap.add_argument("--llm_mode", choices=["auto", "cache", "force"], default="auto",
                    help="auto: use LLM_cache if present else call the API; cache: never call the API; force: regenerate")
    ap.add_argument("--regen_catalogue", action="store_true",
                    help="regenerate the flag catalogue (analyzer stage 0, LLM_cache/<compiler>/flag_catalogue.json) with "
                         "the LLM once before the benchmarks; default: reuse it (shipped: the catalogue of the paper's "
                         "runs). Not implied by --llm_mode force. Cached Doc_Analysis/Integration outputs are not rebuilt")
    ap.add_argument("--output_dir", default=os.path.join(REPO, "results"))
    ap.add_argument("--manual", default=None,
                    help="compiler documentation read by Doc_Analysis when LLM_cache/<compiler>/doc_analysis.json is "
                         "absent (default: Manual/manual.pdf, the GCC 12.2.0 manual; Manual/LLVM18_Passes.html for "
                         "llvm). With another compiler version, give the manual of that version")
    ap.add_argument("--llm_cache_dir", default=None,
                    help="analyzer cache directory, used whatever compiler is installed (default: LLM_cache/gcc12 or "
                         "LLM_cache/llvm18 if the installed GCC/LLVM has that major version, else LLM_cache/<gccN|llvmN>, "
                         "filled by the analyzer); e.g. LLM_cache/gcc12 to reuse the GCC 12.2.0 outputs under GCC 11")
    ap.add_argument("--docker", nargs="?", const="lispa", default=None, metavar="IMAGE",
                    help="run from the host: the analyzer once in its own container, then every repetition (all "
                         "methods) in a new container of IMAGE (default: lispa) with the repository mounted at /home, "
                         "removed after the repetition; outputs as without --docker. Without --docker everything runs "
                         "in the current environment (e.g. inside one container)")
    ap.add_argument("--cpuset", default=None, metavar="CPUS",
                    help="with --docker: CPUs the containers may use, passed as docker run --cpuset-cpus (e.g. 0-1)")
    ap.add_argument("--rep_index", type=int, default=None, help=argparse.SUPPRESS)   # --docker: run only rep_<i>
    args = ap.parse_args()
    args.output_dir = os.path.abspath(args.output_dir)
    comp = COMPILERS[args.compiler]
    args.flags_file = os.path.join(REPO, comp["pool"])
    args.manual_given = args.manual is not None
    args.manual = os.path.abspath(args.manual) if args.manual_given else os.path.join(REPO, comp["manual"])
    if args.methods is None:
        args.methods = list(comp["methods"])
    bad = [m for m in args.methods if m not in comp["methods"]]
    if bad:
        raise SystemExit(f"methods {bad} are not applicable to --compiler {args.compiler} (available: {comp['methods']})")
    if args.cpuset and not args.docker:
        raise SystemExit("--cpuset needs --docker (inside a container, set the CPUs with docker run --cpuset-cpus)")
    if args.rep_index is not None and (args.docker or not 1 <= args.rep_index <= args.reps):
        raise SystemExit(f"--rep_index must be in 1..--reps ({args.reps}) and cannot be combined with --docker")
    if args.docker:
        return run_docker(args)
    args.cache_dir, version, mismatch = select_llm_cache(args, comp)
    args.other_version = version if mismatch else None
    registry = load_registry()
    if mismatch:
        slugs = [resolve_benchmark(spec, registry, compiler=args.compiler).slug() for spec in args.benchmark]
        check_llm_cache_mismatch(args, comp, mismatch, slugs)

    pool = load_flag_pool(args.flags_file)
    log(f"{args.compiler}: pool of {len(pool)} flags/passes from {args.flags_file}; LLM cache {args.cache_dir}")
    if args.regen_catalogue:                    # catalogue is shared by all programs
        if args.llm_mode == "cache":
            raise SystemExit("--regen_catalogue calls the LLM API and cannot be combined with --llm_mode cache")
        an, client = make_analyzer(args)
        an.flag_catalogue(pool, force=True)
        log(f"flag catalogue regenerated; usage {client.usage()}")

    for spec in args.benchmark:
        bench = resolve_benchmark(spec, registry, compiler=args.compiler)
        log(f"=== benchmark {spec} -> {bench.name} [{bench.btype}, {args.compiler}] src={bench.src_dir}")
        bench_out = os.path.join(args.output_dir, bench.slug())
        os.makedirs(bench_out, exist_ok=True)
        if args.reps > 0:
            t_ref = bench.sanity_check()
            limit = max(60, math.ceil(10 * t_ref))      # runs over 10x -O3 are killed, scored 0
            bench.run_cmd = f"timeout -k 5 {limit} {bench.run_cmd}"
            log(f"run time limit per execution: {limit}s (-O3 run: {t_ref:.2f}s)")
            climit = max(300, math.ceil(10 * bench.build_time))   # same for builds
            bench.baseline_tmpl = bench.baseline_tmpl or bench.compile_tmpl
            bench.compile_tmpl = f"timeout -k 5 {climit} bash -c {shlex.quote(bench.compile_tmpl)}"
            log(f"build time limit per configuration: {climit}s (-O3 build: {bench.build_time:.1f}s)")

        uses_llm = "lispa" in args.methods
        impactful = run_llm_stage(args, bench, pool) if uses_llm else []
        llm_rec = None
        if uses_llm:
            log(f"impactful flags ({len(impactful)}): {impactful}")
            llm_rec = llm_part_summary(args, bench)

        for rep in ([args.rep_index] if args.rep_index else range(1, args.reps + 1)):
            for m in args.methods:
                out_dir = os.path.join(bench_out, m, f"rep_{rep}")
                log(f"--- {bench.name} | {m} | rep {rep}/{args.reps} | budget {args.time_budget}s -> {out_dir}")
                if m == "lispa":
                    run_lispa_rep(args, bench, pool, impactful, out_dir, llm_rec=llm_rec)
                elif m == "bounce":
                    run_lispa_rep(args, bench, pool, [], out_dir, vanilla=True)
                elif m == "boca":
                    run_simple_baseline(args, bench, BOCA, out_dir, "boca")
                elif m == "rio":
                    run_simple_baseline(args, bench, RIO, out_dir, "rio")
                elif m == "cfsca":
                    run_cfsca_rep(args, bench, out_dir)
                elif m == "comptuner":
                    run_comptuner_rep(args, bench, out_dir)
                elif m == "pdcat":
                    run_pdcat_rep(args, bench, out_dir)
    log("done")


if __name__ == "__main__":
    main()
