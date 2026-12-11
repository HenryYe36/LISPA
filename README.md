# LISPA: LLM-Informed Soft Prior for Full-Space Compiler Autotuning

This repository contains the implementation, experimental data, and reproduction scripts for **LISPA**, accepted at ICSE 2027.

LISPA combines LLM-derived compiler knowledge with high-dimensional Bayesian optimization to efficiently tune compiler configurations. Unlike conventional prune-then-explore approaches, LISPA uses program-specific impactful flags as a **soft prior** without permanently excluding any flag from the search space.

The framework consists of three components:
1. **LLM-based Knowledge Analyzer:** Identifies potentially impactful flags using compiler documentation and program source code.
2. **Soft-prior construction:** Uses the identified flags for bin formation and warm-starting.
3. **Full-space optimizer:** Performs coarse-to-fine Bayesian optimization with progressive bin refinement.

The repository includes the implementation of LISPA and its baselines, cached LLM analyzer outputs, and experimental logs for reproducing the main evaluation tables.


## Contents

- **Code**: LISPA and one driver, [`run_lispa.py`](run_lispa.py), that also runs the baselines (Bounce, BOCA, RIO,
  CFSCA, PDCAT, and CompTuner for LLVM).
- **Data**: the raw logs behind Tables II, III and IV, in [`Dataset_result/`](Dataset_result), with a script that
  rebuilds the three tables from them.
- **Analyzer outputs**: the impactful flags of all 30 programs for GCC 12.2.0 and for LLVM 18.1.8, in
  [`LLM_cache/`](LLM_cache), so the experiments run without an API key.

Raw logs of the other experiments (Tables V and VI, Sec. VI-C) are not part of this release.

## Quick start

Requirements: Docker on an x86-64 host. Step 4 needs only Python 3.

```bash
# 1. Build the image (Ubuntu 22.04, GCC 12.2.0, LLVM 18, Python 3.10) and start a container
docker build -t lispa .
docker run -v "$(pwd)":/home --name lispa -dit lispa /bin/bash
docker exec -it lispa /bin/bash
cd /home

# 2. Smoke test (no API key): LISPA on C4 with a 60 s budget
python3 run_lispa.py --benchmark C4 --llm_mode cache --methods lispa --time_budget 60 --reps 1 --n_measure 1 --output_dir results_smoke

# 3. Paper setting for one program: LISPA and all baselines, 5 repetitions x 6000 s
python3 run_lispa.py --benchmark C8

# 4. Rebuild Tables II, III and IV from the released logs
python3 scripts/tables.py
```

## Usage

```bash
# Selected programs and methods
python3 run_lispa.py --benchmark C2 C4 P3 --methods lispa bounce boca rio

# LLVM 18.1.8 (113 passes; baselines: bounce, boca, rio, comptuner)
python3 run_lispa.py --compiler llvm --benchmark C3 P2

# From the host: every repetition in a new container, pinned to two CPUs
python3 run_lispa.py --benchmark C8 --docker lispa --cpuset 0-1

# Rerun the program analysis instead of using the shipped outputs (needs an API key, see below)
python3 run_lispa.py --benchmark C8 --llm_config llm_config.json --llm_mode force
```

| Option | Description | Default |
|---|---|---|
| `--benchmark` | Paper IDs (`C1`–`C20`, `P1`–`P10`), `cbench/<name>`, `polybench/<name>`, or a directory with your own program | required |
| `--compiler` | `gcc` or `llvm` | `gcc` |
| `--methods` | GCC: `lispa bounce boca rio cfsca pdcat`; LLVM: `lispa bounce boca rio comptuner` | all |
| `--time_budget` | Seconds per repetition | `6000` |
| `--reps` | Repetitions per method; `0` runs only the analyzer | `5` |
| `--n_measure` | Measurements per configuration (the median is used) | `5` |
| `--llm_mode` | `auto`: shipped or cached analyzer output if present, else call the API; `cache`: never call the API; `force`: rerun Program_Analysis and the integration stage | `auto` |
| `--docker [IMAGE]`, `--cpuset CPUS` | Start the driver on the host; each repetition runs in a new container of `IMAGE` on the given CPUs | off |
| `--output_dir` | Where results are written | `results/` |

Results go to `<output_dir>/<benchmark>/<method>/rep_<i>/`. `python3 run_lispa.py --help` lists all options;
[`docs/DETAILS.md`](docs/DETAILS.md#options-and-output-files) describes them and the output files.

**API key.** Only needed to analyze a program without shipped outputs or to rerun the analyzer:

```bash
cp llm_config.example.json llm_config.json    # git-ignored; gpt-4.1-2025-04-14 via the OpenAI API, as in the paper
export OPENAI_API_KEY=sk-...
```

**GCC 11.4.0.** `docker build --build-arg GCC_VERSION=11.4.0 -t lispa-gcc11 .` builds the image with GCC 11.4.0
instead of 12.2.0. The shipped analyzer outputs are for GCC 12.2.0, so LISPA then needs its own analyzer run; see
[Installation](docs/DETAILS.md#installation), also for running without Docker.

## Reproducing the paper's tables

| | Command | Cost |
|---|---|---|
| Tables II–IV from the released logs | `python3 scripts/tables.py` (`--table II\|III\|IV` for one table) | seconds |
| Table II from scratch, one program | `python3 run_lispa.py --benchmark <ID> --docker lispa` | ≈ 51 hours (6 methods × 5 repetitions × 6000 s) |
| Table III from scratch, one program | `python3 run_lispa.py --compiler llvm --benchmark <ID> --docker lispa` | ≈ 42 hours (5 methods × 5 repetitions × 6000 s) |

The tables report the speedup over `-O3` (execution time under `-O3` divided by that under the tuned
configuration) at 2000, 4000 and 6000 s, as the mean of five runs.
[`Dataset_result/README.md`](Dataset_result/README.md) describes the logs and how a table cell is read from them.
A run from scratch gives different numbers: timings depend on the machine and its load, and the optimizers are
randomized. See the paper (Sec. IV) for the experimental platform.

## How it works

1. **LLM-based Knowledge Analyzer** ([`lispa/llm_pipeline.py`](lispa/llm_pipeline.py)). Summarizes what each flag optimizes from the compiler documentation (*Doc_Analysis*, once per compiler), analyzes the program source (*Program_Analysis*), and matches the two to infer the impactful flags. A regex validator drops flag names outside the tuned pool.
2. **Impactful-flag-based bin formation** ([`lispa/flags.py`](lispa/flags.py),[`HDBO_part/bounce/gccbounce.py`](HDBO_part/bounce/gccbounce.py)). The impactful flags are moved to the front of a random flag order, which is cut into bins of 11 flags. The leading bins, which hold the impactful flags, are the *impactful-flag head bins*.
3. **Warm-starting strategy** ([`HDBO_part/main.py`](HDBO_part/main.py)). 25% of the initial samples (5 of 20) enable all flags of the head bins.
4. **Full-space optimizer** ([`HDBO_part/bounce/`](HDBO_part/bounce)). Bounce optimizes over the bins and splits them step by step until, budget permitting, every flag is tuned individually.

**Prompts.** The Doc_Analysis, Program_Analysis and integration prompts are in
[`lispa/llm_pipeline.py`](lispa/llm_pipeline.py) (`_doc_prompt`, `_program_prompt`, `_integration_prompt`, system
messages in `PROFILES`); the flag-catalogue prompts are in [`lispa/prompts/`](lispa/prompts). A table is in
[`docs/DETAILS.md`](docs/DETAILS.md#prompts), together with the [measurement protocol](docs/DETAILS.md#measurement-protocol).

## Repository structure

```
.
├── run_lispa.py              driver: analyzer, LISPA and baselines
├── lispa/                    LLM-based Knowledge Analyzer and its prompts, regex validator, compile/run protocol
├── HDBO_part/                Bounce with LISPA's bin formation and warm-starting
├── baselines/                boca/, rio/, cfsca/, pdcat/, comptuner/
├── scripts/tables.py         rebuilds Tables II, III and IV from Dataset_result/
├── Dataset_result/           raw logs of Tables II, III and IV (see its README)
├── LLM_cache/                shipped analyzer outputs (gcc12/, llvm18/)
├── Manual/                   compiler documentation read by the analyzer
├── bench/                    cBench and PolyBench sources
├── modern_program/           five recent programs with a cBench-style harness (see its README)
├── benchmarks.json           benchmark registry (paper IDs, your own programs)
├── 162flags.txt, llvm18_passes.txt     the tuned GCC flags and LLVM passes
├── docs/DETAILS.md           installation variants, all options, prompts, measurement protocol
└── Dockerfile, requirements.txt, llm_config.example.json
```

## Adding your own program

1. Create `<dir>/src/` with a cBench-style harness: `__compile` (builds with the flags in `CCC_OPTS`), `__run 1` (runs the workload and writes the program output to `ftmp_out`) and a `Makefile` with a `clean` target. [`modern_program/M4_lz4/src`](modern_program/M4_lz4/src) is a small template.
2. Pass the directory to `--benchmark`, or register it under `"custom"` in [`benchmarks.json`](benchmarks.json). The analyzer then needs an API key once; its output is cached.

## Citation

```bibtex
@inproceedings{ye2027lispa,
  title     = {{LISPA}: {LLM}-Informed Soft Prior for Full-Space Compiler Autotuning},
  author    = {Ye, Tingyu and Ha, Huong and Zhang, Hongyu and Zhang, Xiuzhen},
  booktitle = {Proceedings of the IEEE/ACM International Conference on Software Engineering (ICSE)},
  year      = {2027}
}
```

## License and acknowledgements

The code written for LISPA is released under the [MIT License](LICENSE); the data in
[`Dataset_result/`](Dataset_result) and [`LLM_cache/`](LLM_cache) under [CC BY 4.0](LICENSE-DATA).

This repository includes third-party code that remains under the terms of its authors: [Bounce](https://github.com/LeoIV/bounce), [BOCA](https://github.com/BOCA313/BOCA) (with its RIO implementation), [CFSCA](https://github.com/zhumxxx/CFSCA), [CompTuner](https://github.com/zhumxxx/CompTuner), [PDCAT](https://github.com/zhumxxx/PDCAT-master), cBench and PolyBench/C. Sources and licenses are listed in [`docs/DETAILS.md`](docs/DETAILS.md#third-party-components).
