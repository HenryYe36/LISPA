# LISPA: reference notes

Details left out of the [README](../README.md): installation variants, all options and output files, the shipped
analyzer outputs, the method step by step with the prompts, the measurement protocol, and the third-party
components.

## Installation

**Docker (recommended).** The [`Dockerfile`](../Dockerfile) is based on Ubuntu 22.04, builds Python 3.10.12 and
GCC 12.2.0 from source, installs LLVM 18 from apt.llvm.org and the Python packages in
[`requirements.txt`](../requirements.txt). `run_lispa.py` neither pins nor limits cores. By default it works where it is
started, e.g. in the container of the [Quick start](../README.md#quick-start), and runs the methods and repetitions one after another in that
same container, each on all cores the container may use. For stable timings, give the container dedicated idle
CPUs, for example two:

```bash
docker run --cpuset-cpus=0-1 -v "$(pwd)":/home --name lispa -dit lispa /bin/bash
```

With `--docker [IMAGE]`, `run_lispa.py` is started on the host instead and the container is restarted after each
repetition: the analyzer runs once in its own container, then every repetition (all methods) runs in a new container
of `IMAGE` (default `lispa`) with the repository mounted at `/home`, removed when the repetition ends; `--cpuset`
passes `--cpuset-cpus` to these containers. The outputs are the same as without `--docker`. The host needs only
Python 3 (standard library) and Docker with the image built. Paths given to the driver must lie inside the
repository; the API key variables named in `llm_config.json` (e.g. `${OPENAI_API_KEY}`) are passed to the containers
from the host environment by name; a container that exits with an error stops the driver, and Ctrl-C stops the
running container.

```bash
python3 run_lispa.py --benchmark C8 --time_budget 6000 --reps 5 --docker lispa --cpuset 0-1    # on the host
```

See the paper (Sec. IV) for the experimental platform.

**GCC 11.4.0.** The image holds one GCC, 12.2.0 by default, plus LLVM 18.1.8. To build it with GCC 11.4.0 instead:

```bash
docker build --build-arg GCC_VERSION=11.4.0 -t lispa-gcc11 .
```

Everything else is unchanged: run with `--compiler gcc`. All 162 flags of [`162flags.txt`](../162flags.txt) exist in
GCC 11.4.0. The shipped analyzer outputs in [`LLM_cache/gcc12`](../LLM_cache/gcc12) were produced for GCC 12.2.0 and are
used only when the installed GCC has major version 12. Under GCC 11.4.0, LISPA reads `LLM_cache/gcc11`, which the
analyzer fills, all stages including the flag catalogue; this needs `llm_config.json` (see LLM access below) and,
until `LLM_cache/gcc11/doc_analysis.json` exists, the GCC 11.4.0 manual (not shipped) given with `--manual PATH`.
Without them the driver stops with a message. `--llm_cache_dir LLM_cache/gcc12` reuses the GCC 12.2.0 outputs
deliberately. The baselines read no analyzer output and are not affected.

```bash
# analyzer for GCC 11.4.0, outputs in LLM_cache/gcc11 (GCC 11.4.0 manual saved under Manual/)
python3 run_lispa.py --benchmark C3 --llm_config llm_config.json --manual Manual/gcc-11.4.0.pdf --reps 0
# reuse the GCC 12.2.0 analyzer outputs under GCC 11.4.0
python3 run_lispa.py --benchmark C3 --llm_cache_dir LLM_cache/gcc12
```

**Without Docker.** Linux x86-64 with Python 3.10 (`pip install -r requirements.txt`), `gcc` 12.2.0, `make`, `bash`
and GNU coreutils (`timeout`) on `PATH`; `clang`, `opt` and `llc` 18 only for `--compiler llvm`.

**LLM access (optional).** The analyzer outputs of all 30 programs of the paper are shipped
(see [`LLM_cache/`](#shipped-analyzer-outputs)), so a key is needed only to analyze another program or to rerun the
analyzer:

```bash
cp llm_config.example.json llm_config.json    # git-ignored
export OPENAI_API_KEY=sk-...                  # inside the container, or pass -e OPENAI_API_KEY to docker run;
                                              # with --docker, on the host
```

`llm_config.json` selects the provider (`openai`, `azure` or `openai_compatible`), the model and endpoint (example
file: `gpt-4.1-2025-04-14` via the OpenAI API, as in the paper), the per-stage decoding temperatures (example file:
`doc` 0.3 and `program` 0.7 as in the paper, `integration` 0.7), request pacing, and the token prices used for cost
records. The analyzer calls the API through `requests`; the `openai` package is not
needed.

## Options and output files

| Option | Description | Default |
|---|---|---|
| `--benchmark` | One or more of: a paper ID (`C1`–`C20`, `P1`–`P10`), `cbench/<name>`, `polybench/<name>`, a `custom` key of [`benchmarks.json`](../benchmarks.json), or a directory with a cBench-style harness | required |
| `--compiler` | `gcc`: the 162 GCC flags in [`162flags.txt`](../162flags.txt) (GCC 12.2.0, or 11.4.0 depending on the image); `llvm`: the 113 LLVM 18.1.8 passes in [`llvm18_passes.txt`](../llvm18_passes.txt) | `gcc` |
| `--methods` | GCC: `lispa bounce boca rio cfsca pdcat`; LLVM: `lispa bounce boca rio comptuner` | all |
| `--time_budget` | Seconds per repetition | `6000` |
| `--reps` | Repetitions per method; `0` runs only the analyzer | `5` |
| `--n_measure` | Measurements per configuration (the median is used) | `5` |
| `--llm_config` | LLM provider / model / key file | none |
| `--llm_mode` | `auto`: use `LLM_cache/` if present, else call the API; `cache`: never call the API; `force`: rerun Program_Analysis and the integration stage | `auto` |
| `--regen_catalogue` | Regenerate the flag catalogue with one LLM call instead of using `LLM_cache/<compiler>/flag_catalogue.json`; needs `--llm_config` | off |
| `--output_dir` | Where results are written | `results/` |
| `--manual` | Compiler documentation read by Doc_Analysis when `LLM_cache/<compiler>/doc_analysis.json` is absent; with another compiler version, the manual of that version | `Manual/manual.pdf` (GCC 12.2.0); `Manual/LLVM18_Passes.html` for `llvm` |
| `--llm_cache_dir` | Analyzer cache directory, used whatever compiler is installed, e.g. `LLM_cache/gcc12` to reuse the GCC 12.2.0 outputs under GCC 11 | `LLM_cache/gcc12` or `LLM_cache/llvm18` if the installed GCC / LLVM has that major version, else `LLM_cache/gcc<N>` or `llvm<N>` |
| `--docker [IMAGE]` | Run from the host: the analyzer in one container, then each repetition in a new container of `IMAGE` (see [Installation](#installation)) | off; `IMAGE` = `lispa` |
| `--cpuset` | With `--docker`: CPUs the containers may use, passed as `docker run --cpuset-cpus` (e.g. `0-1`) | none |

Each repetition writes to `<output_dir>/<benchmark>/<method>/rep_<i>/`, where `<benchmark>` is the program name with
`/` replaced by `_` (e.g. `cbench_security_sha`):

| File | Content |
|---|---|
| `lispa.txt`, `bounce.txt`, `boca.log`, `rio.log`, `cfsca.log`, `pdcat.log`, `comptuner.log` | optimizer log |
| `stdout.log` | console output of the method |
| `*.csv` (LISPA, Bounce) | objective `fx = -speedup` of every evaluated configuration |
| `*.pkl` (LISPA, Bounce) | every evaluated configuration `x`, its `fx`, the low-dimensional point `x_down`, `total_time` |
| `flags_order.json` (LISPA, Bounce) | flag order and number of impactful flags |
| `llm_part.json` (LISPA) | time, calls, tokens and cost of the analyzer, when recorded |

## Shipped analyzer outputs

[`LLM_cache/`](../LLM_cache) holds analyzer outputs in the format the code reads, so that these programs run without
an API key. They were produced for GCC 12.2.0 and LLVM 18.1.8 and are provided for reference: `LLM_cache/gcc12` is
read only when the installed GCC has major version 12, `LLM_cache/llvm18` only under LLVM 18. Another compiler
version needs its own analyzer run, with outputs in `LLM_cache/gcc<N>` or `LLM_cache/llvm<N>` (see GCC 11.4.0 under
[Installation](#installation)); `--llm_cache_dir` overrides this choice.

- **GCC** ([`LLM_cache/gcc12`](../LLM_cache/gcc12)): all 30 programs, C1–C20 and P1–P10. These are the analyzer
  outputs used for the paper's GCC 12.2.0 runs; for every program, the regex validator applied to the shipped
  `integration.log` gives exactly the impactful and rejected flags in `impactful_flags.json`. Calls, tokens and
  running time were not logged with these files.
- **LLVM** ([`LLM_cache/llvm18`](../LLM_cache/llvm18)): C1–C4, C6–C8, C10, C11, C14–C17, P1–P10.
- **Flag catalogue** (`flag_catalogue.json` in both directories): generated once per compiler by a separate LLM
  prompt, it assigns flags to optimization domains (loop, branch, function, ...) and retains only flags whose
  dominant optimization effect matches one of them; used in the Doc_Analysis and integration prompts of the paper's
  runs. Four GCC entries of this catalogue (`-fversion-loops-for-strides`, `-ftoplevel-reorder`,
  `-foptimize-strlen`, `-fsigned-zeros`) are not among the 162 tuned flags; the regex validator never lets such a
  name into an impactful-flag set.

A cached output in the selected directory is reused as long as its file exists. Any other program needs
`llm_config.json` once, after which its outputs are cached too. The analyzer is stochastic: `--llm_mode force` reruns Program_Analysis and the
integration stage and gives a somewhat different impactful-flag set. `--regen_catalogue` asks the LLM for a new catalogue
(flag-catalogue prompts in [`lispa/prompts`](../lispa/prompts); all prompts are listed under [Prompts](#prompts)), keeps
the previous file as `flag_catalogue.prev.json`, and warns that the cached documentation and integration outputs were
built with the old catalogue.

## How it works

1. **LLM-based Knowledge Analyzer** ([`lispa/llm_pipeline.py`](../lispa/llm_pipeline.py)). Once per compiler, a
   separate LLM prompt generates the flag catalogue, and the CA-domain knowledge acquisition stage produces
   *Doc_Analysis*, a structured summary of what each flag optimizes according to the official compiler
   documentation. For each program, the program-customized requirement distillation stage produces
   *Program_Analysis* from the source code, split into context-bounded chunks, and the information integration and
   inference stage matches Program_Analysis against Doc_Analysis to infer the impactful flags. A deterministic regex
   validator discards flag names that are not in the tuned pool. The full prompts are listed under
   [Prompts](#prompts).
2. **Impactful-flag-based bin formation** ([`lispa/flags.py`](../lispa/flags.py),
   [`HDBO_part/bounce/gccbounce.py`](../HDBO_part/bounce/gccbounce.py)). All N impactful flags are moved to the front
   of a random flag order. The sequence is then partitioned, in that order, into bins of w = 11 flags
   (`Bounce.LISPA_BIN_WIDTH`), except that the last bin may be smaller, so the search starts from `ceil(D / 11)` bins:
   15 for GCC (D = 162) and 11 for LLVM (D = 113). The impactful flags occupy the first `ceil(N / 11)` bins, the
   *impactful-flag head bins*; the last head bin also holds other flags unless 11 divides N.
3. **Impactful-flag-based warm-starting strategy** ([`HDBO_part/main.py`](../HDBO_part/main.py)). A fraction p = 25%
   of the initial samples (`WS_ROWS` = 5 of the 20 initial points) set the head bins to 1, i.e. all their flags
   enabled, and the other bins at random; the remaining initial samples are random.
4. **Warm-starting-driven full-space optimizer** ([`HDBO_part/bounce/`](../HDBO_part/bounce)). Bounce, used as a
   multi-resolution optimizer, optimizes over the bins and splits them into smaller sub-bins step by step until,
   budget permitting, every flag is tuned individually. No flag is removed from the search space.

## Prompts

The analyzer sends four prompts, each a system message and a user message, in a GCC and an LLVM version. Only the
user messages of the flag catalogue are text files; everything else is in
[`lispa/llm_pipeline.py`](../lispa/llm_pipeline.py).

| Prompt | System message | User message | Filled in with |
|---|---|---|---|
| Flag catalogue | `CATALOGUE_SYSTEM` | [`lispa/prompts/flag_catalogue_gcc.txt`](../lispa/prompts/flag_catalogue_gcc.txt), [`flag_catalogue_llvm.txt`](../lispa/prompts/flag_catalogue_llvm.txt) | the flag pool (`{flag_list}`) |
| Doc_Analysis | `PROFILES[<compiler>]["doc_system"]` | `_doc_prompt()` | one chunk of the compiler documentation, the flags of the catalogue |
| Program_Analysis | `PROFILES[<compiler>]["program_system"]` | `_program_prompt()` | one chunk of a source file |
| Integration | `PROFILES[<compiler>]["integration_system"]` | `_integration_prompt()` | one chunk of Doc_Analysis, one chunk of Program_Analysis, the flag catalogue |

## Measurement protocol

- **Objective.** Speedup over `-O3`: the ratio of the execution time under `-O3` to that under the target
  configuration. Compilation is not timed. Each configuration is built and run `--n_measure` times, each time followed by the `-O3` build, and the
  median speedup is used. PDCAT builds the configuration and `-O3` once each, runs them `--n_measure` times in
  pairs (tuned, then `-O3`) and also uses the median speedup.
- **GCC flags.** The tuned build is `gcc -O2 <flags>`. LISPA, Bounce, CFSCA and PDCAT pass every unselected flag as
  `-fno-<flag>`; BOCA and RIO pass only the selected flags.
- **LLVM passes.** Each source file goes through `clang -O3 -emit-llvm`, `opt --passes="<selected passes>"` and
  `llc -O3`; the reference is `clang -O3`.
- **Budget.** A method starts no new step after `--time_budget` + 100 s. Initial phases always run to the end (the
  20 initial points of LISPA and Bounce, the model-building phases of CFSCA and CompTuner). LISPA and Bounce also
  stop after 1000 evaluations, and CompTuner at 6000 s whatever the budget.
- **Failures.** LISPA, Bounce, BOCA, RIO and CompTuner score a configuration 0 if its build fails or takes longer
  than max(300 s, 10 × the `-O3` build), if its binary crashes, or if a run takes longer than max(60 s, 10 × the
  `-O3` run). PDCAT scores a configuration 0 if its build fails or takes too long, as above, but does not check the
  exit status of a run; CFSCA checks neither. For harness programs, every method scores 0 when the output differs
  from that of the `-O3` build.

## Third-party components

| Component | Source | License |
|---|---|---|
| [`HDBO_part/bounce`](../HDBO_part/bounce) | Bounce (Papenmeier, Nardi and Poloczek, NeurIPS 2023), <https://github.com/LeoIV/bounce> | MIT ([`HDBO_part/LICENSE`](../HDBO_part/LICENSE)) |
| [`baselines/boca`](../baselines/boca), [`baselines/rio`](../baselines/rio) | BOCA (Chen et al., ICSE 2021) and its implementation of Random Iterative Optimization (RIO), <https://github.com/BOCA313/BOCA> | none stated upstream |
| [`baselines/cfsca`](../baselines/cfsca) | CFSCA (Zhu and Hao, ASE 2023), <https://github.com/zhumxxx/CFSCA> | none stated upstream |
| [`baselines/comptuner`](../baselines/comptuner) | CompTuner (Zhu, Hao and Chen, TOSEM 2024), <https://github.com/zhumxxx/CompTuner> | none stated upstream |
| [`baselines/pdcat`](../baselines/pdcat) | PDCAT (Zhu, Sun and Hao, FSE 2025), <https://github.com/zhumxxx/PDCAT-master> | none stated upstream |
| [`bench/cbench`](../bench/cbench) | cBench (Collective Tuning Initiative) | GPL-2.0 for the suite; each program keeps its own terms (license files and source headers in its directory) |
| [`bench/polybench`](../bench/polybench) | PolyBench/C 4.2.1-beta | Ohio State University license ([`bench/polybench/LICENSE.txt`](../bench/polybench/LICENSE.txt)) |
| [`modern_program/`](../modern_program) | Lua, SQLite, Zstandard, LZ4, BLAKE3 | see [`modern_program/README.md`](../modern_program/README.md) |
| [`Manual/`](../Manual) | excerpts of the GCC manual and of the LLVM passes documentation | GNU FDL; Apache-2.0 with LLVM exceptions |

The baselines were adapted to share LISPA's compile-and-run commands, time budget and logging.
