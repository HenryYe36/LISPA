"""Turn `--benchmark C8` / `cbench/security_sha` / `polybench/2mm` / `M4_lz4` / a directory into a BenchSpec
(how to build, run and check the program).

GCC (flag mode "gcc", each pool flag passed as -f... or -fno-...):
  cBench   : gcc -O2 <flags> *.c -o a.out -lm      vs  gcc -O3 *.c -o a.out -lm      ; run ./__run 1
  PolyBench: gcc -O2 <flags> -I<util> -I. <util>/polybench.c <k>.c -DPOLYBENCH_TIME -o exec -lm ; run ./exec
  harness  : CCC_OPTS="-O2 <flags>" ./__compile gcc  vs  CCC_OPTS="-O3" ./__compile gcc ; run ./__run 1
LLVM (flag mode "llvm", enabled passes joined into one opt pipeline):
  per file : clang -O3 -emit-llvm -no-pie -c <inc> f.c -o f.bc ; opt -S --passes="<passes>" f.bc -o f_opt.bc ;
             llc -O3 -filetype=obj f_opt.bc -o f.o ; then clang -O3 *.o -o a.out -lm -no-pie
  baseline : clang -O3 <sources> -o a.out -lm -no-pie
Harness programs (e.g. modern_program/) also check output: ftmp_out of a tuned run must match the -O3 one,
else the configuration is invalid (speedup 0).
"""
import json
import os
import shlex
import subprocess
import time
from dataclasses import dataclass

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@dataclass
class BenchSpec:
    name: str            # canonical name, e.g. cbench/security_sha
    btype: str           # cbench | polybench | harness
    src_dir: str         # cwd of compile/run commands
    analysis_dir: str    # *.c files read by the LLM analyzer
    compile_tmpl: str    # tuned build, fields {gcc} {opt} {flags}
    run_cmd: str
    clean_cmd: str
    compiler: str = "gcc"      # gcc | llvm
    baseline_tmpl: str = ""    # -O3 build, default compile_tmpl with opt=-O3
    output_file: str = ""      # compared against the -O3 output ("" = no check)
    output_filter: str = ""    # prints a file minus run-dependent parts (timings)

    @property
    def baseline_cmd(self):
        return (self.baseline_tmpl or self.compile_tmpl).format(gcc="gcc", opt="-O3", flags="")

    @property
    def check_cmd(self):
        """Run after the timed run, not timed. Exit 0 iff the output matches the -O3 reference."""
        if not self.output_file:
            return ""
        if self.output_filter:
            f = self.output_filter
            return f"{f} {self.output_file} > _lispa_out_cmp && {f} {REF_OUTPUT} | cmp -s - _lispa_out_cmp"
        return f"cmp -s {self.output_file} {REF_OUTPUT}"

    @property
    def flag_mode(self):
        return "llvm" if self.compiler == "llvm" else "gcc"

    def slug(self):
        return self.name.replace("/", "_")

    def sanity_check(self):
        """Build with -O3 and run once, keeping the output as reference. Returns the run time."""
        cwd = self.src_dir
        _run(self.clean_cmd, cwd)
        t0 = time.time()
        _run(self.baseline_cmd, cwd, check=True)
        self.build_time = time.time() - t0
        t0 = time.time()
        _run(self.run_cmd, cwd, check=True)
        dt = time.time() - t0
        if self.output_file:
            _run(f"cp {self.output_file} {REF_OUTPUT}", cwd, check=True)
        _run(self.clean_cmd, cwd)
        print(f"[bench] {self.name}: -O3 build+run OK, run time {dt:.2f}s (dir {cwd})")
        return dt


def _run(cmd, cwd, check=False):
    r = subprocess.run(cmd, shell=True, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if check and r.returncode != 0:
        raise RuntimeError(f"command failed in {cwd}: {cmd}\n{r.stderr.decode(errors='ignore')[-2000:]}")
    return r.returncode


def load_registry(path=None):
    path = path or os.path.join(REPO_ROOT, "benchmarks.json")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


LLVM_CLEAN = "rm -rf *.o *.I *.s *.bc *.ll *_opt.bc a.out exec"
REF_OUTPUT = "_lispa_ref_output"


def _llvm_pipeline(files_expr, inc, out, libs=""):
    """clang -emit-llvm, opt, llc per file, then link. {flags} is the pass pipeline."""
    # doubled braces: the template goes through str.format
    return ('for f in ' + files_expr + '; do n=$(basename "${{f%.c}}"); '
            'clang -O3 -emit-llvm -no-pie ' + inc + ' -c "$f" -o "$n.bc" && '
            'opt -S --passes="{flags}" "$n.bc" -o "${{n}}_opt.bc" && '
            'llc -O3 -filetype=obj "${{n}}_opt.bc" -o "$n.o"; done; '
            'clang -O3 *.o -o ' + out + ' -lm ' + libs + ' -no-pie')


def resolve_benchmark(spec, registry=None, compiler="gcc"):
    """spec: alias (C8), cbench/<name>, polybench/<name>, custom key, or a directory."""
    reg = registry or load_registry()
    d = reg.get("defaults", {})
    cbench_root = os.path.join(REPO_ROOT, d.get("cbench_root", "bench/cbench"))
    polybench_root = os.path.join(REPO_ROOT, d.get("polybench_root", "bench/polybench"))

    spec = reg.get("aliases", {}).get(spec, spec)
    custom = reg.get("custom", {})
    if spec in custom and isinstance(custom[spec], dict):
        entry = custom[spec]
        dir_ = entry["dir"] if os.path.isabs(entry["dir"]) else os.path.join(REPO_ROOT, entry["dir"])
        return _harness_spec(spec, dir_, entry, compiler)

    if spec.startswith("cbench/"):
        name = spec.split("/", 1)[1]
        src = os.path.join(cbench_root, name, "src")
        if not os.path.isdir(src):
            raise FileNotFoundError(f"cBench program not found: {src}")
        if compiler == "llvm":
            return BenchSpec(name=spec, btype="cbench", src_dir=src, analysis_dir=src, compiler="llvm",
                             compile_tmpl=_llvm_pipeline("$(ls *.c | grep -v '^\\._')", "-I./", "a.out"),
                             baseline_tmpl="clang -O3 *.c -o a.out -I./ -lm -no-pie",
                             run_cmd="./__run 1", clean_cmd=LLVM_CLEAN)
        return BenchSpec(name=spec, btype="cbench", src_dir=src, analysis_dir=src,
                         compile_tmpl="{gcc} {opt} {flags} *.c -o a.out -lm",
                         run_cmd="./__run 1", clean_cmd="rm -rf *.o *.I *.s a.out")

    if spec.startswith("polybench/"):
        name = spec.split("/", 1)[1]
        kdir = os.path.join(polybench_root, name)
        util = os.path.join(polybench_root, "utilities")
        if not os.path.isfile(os.path.join(kdir, f"{name}.c")):
            raise FileNotFoundError(f"PolyBench kernel not found: {kdir}/{name}.c")
        srcs = shlex.quote(os.path.join(util, "polybench.c")) + f" {name}.c"
        inc = "-I " + shlex.quote(util) + " -I . -DPOLYBENCH_TIME"
        if compiler == "llvm":
            return BenchSpec(name=spec, btype="polybench", src_dir=kdir, analysis_dir=kdir, compiler="llvm",
                             compile_tmpl=_llvm_pipeline(srcs, inc, "exec"),
                             baseline_tmpl=f"clang -O3 {inc} {srcs} -o exec -lm -no-pie",
                             run_cmd="./exec", clean_cmd=LLVM_CLEAN)
        return BenchSpec(name=spec, btype="polybench", src_dir=kdir, analysis_dir=kdir,
                         compile_tmpl=f"{{gcc}} {{opt}} {{flags}} {inc} {srcs} -o exec -lm",
                         run_cmd="./exec", clean_cmd="rm -rf *.o exec")

    # directory: harness (src/Makefile.gcc, __compile, __run) or a bare cBench src dir
    p = spec if os.path.isabs(spec) else os.path.join(REPO_ROOT, spec)
    if os.path.isdir(p):
        return _harness_spec(os.path.basename(p.rstrip("/")), p, {}, compiler)
    raise ValueError(f"Cannot resolve benchmark '{spec}'. Use an alias (C1..P10), cbench/<n>, polybench/<n>, "
                     f"a key from benchmarks.json 'custom', or a directory.")


def _makefile_vars(src):
    """EXTRA_CFLAGS / EXTRA_LIBS of a harness Makefile.gcc."""
    vals = {"EXTRA_CFLAGS": "", "EXTRA_LIBS": ""}
    mk = os.path.join(src, "Makefile.gcc")
    if os.path.isfile(mk):
        for ln in open(mk, encoding="utf-8", errors="ignore"):
            for k in vals:
                if ln.strip().startswith(k + " ="):
                    vals[k] = ln.split("=", 1)[1].strip()
    return vals


def _harness_spec(name, dir_, entry, compiler="gcc"):
    src = os.path.join(dir_, "src") if os.path.isdir(os.path.join(dir_, "src")) else dir_
    if not os.path.isfile(os.path.join(src, "__compile")):
        raise FileNotFoundError(f"harness benchmark needs {src}/__compile (cBench-style)")
    ff = os.path.join(src, "_output_filter")   # optional, e.g. strips speedtest1 timings (M2)
    flt = open(ff).read().strip() if os.path.isfile(ff) else ""
    if compiler == "llvm":
        v = _makefile_vars(src)
        inc = "-I./ " + v["EXTRA_CFLAGS"]
        return BenchSpec(name=name, btype="harness", src_dir=src, analysis_dir=src, compiler="llvm",
                         compile_tmpl=_llvm_pipeline("$(ls *.c | grep -v '^\\._')", inc, "a.out", libs=v["EXTRA_LIBS"]),
                         baseline_tmpl=f"clang -O3 {inc} *.c -o a.out -lm {v['EXTRA_LIBS']} -no-pie",
                         run_cmd=entry.get("run_cmd", "./__run 1"), clean_cmd=LLVM_CLEAN,
                         output_file="ftmp_out", output_filter=flt)
    return BenchSpec(name=name, btype="harness", src_dir=src, analysis_dir=src,
                     compile_tmpl='make -s clean >/dev/null 2>&1; CCC_OPTS="{opt} {flags}" ./__compile gcc',
                     run_cmd=entry.get("run_cmd", "./__run 1"),
                     clean_cmd="make -s clean >/dev/null 2>&1; rm -f *.o a.out",
                     output_file="ftmp_out", output_filter=flt)
