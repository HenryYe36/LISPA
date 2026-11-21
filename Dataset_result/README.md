# Raw logs of Tables II–IV

This directory holds the optimizer logs behind Tables II, III and IV of the paper: the five runs per method and
program reported in the paper's tables, each with a budget of 6000 s. [`scripts/tables.py`](../scripts/tables.py) rebuilds the three tables from
these files. Program IDs (C1–C20 from cBench, P1–P10 from PolyBench) are mapped to program names in
[`benchmarks.json`](../benchmarks.json).

## Layout

| Directory | Compiler | Programs | Methods | File name |
|---|---|---|---|---|
| `Main-TableII/<method>/<ID>/` | GCC 12.2.0 | C1–C20, P1–P10 | `lispa`, `pdcat`, `bounce`, `cfsca`, `boca`, `rio` | `<method>_<ID>_run<k>.<ext>` |
| `TableIII_LLVM18/<method>/<ID>/` | LLVM 18.1.8 | C3, C10, C14, C16, C17, P2, P6, P10 | `lispa`, `bounce`, `comptuner`, `boca`, `rio` | `<method>-LLVM18-run<k>.<ext>` |
| `TableIV_GCC11/<method>/<ID>/` | GCC 11.4.0 | C3, C10, C14, C16, C17, P2, P6, P10 | `lispa`, `bounce`, `cfsca`, `boca`, `rio` | `<method>-GCC11-run<k>.<ext>` |

`k` = 1…5. The directory thus holds 900 runs for Table II and 200 runs each for Tables III and IV.

## File formats

All time stamps are seconds since the start of the search. Speedup is over `-O3` (the ratio of the execution time
under `-O3` to that under the target configuration); unless noted, it is the median of five measurements of one
configuration.

**LISPA and Bounce** (`.csv` and `.txt`, all tables). The `.csv` has one row per evaluated configuration, in
evaluation order; `fx` is minus the median speedup of the five measurements of that configuration, `time_s` the
moment that configuration finished:

```
fx,time_s
-9.141411618238930448e-01,110.89998841285706
```

The `.txt` is the optimizer log. Its progress lines (prefix `[lispa]`, `[bounce]` or, in the Bounce logs of
Table II, `[bounce-rerun]`) report each batch, with `t` equal to `time_s` of the last configuration of the batch;
the other lines are Bounce's trust-region messages. The Table II Bounce logs also record the `-O3` build and run
times, the shuffled flag order and its seed.

```
[lispa] evals=24 t=893.2s batch_speedup=[0.8167, 0.7361, 0.8804, 0.8239] best_speedup=0.9141
```

**PDCAT** (`.txt`, Table II). One line per iteration: time stamp, best speedup so far, and the best configuration
as one 0/1 entry per flag. Each speedup is the median of five paired runs of the configuration and `-O3`.

```
63: cur-best 0.8904589561103641, cur-best-seq [1, 1, 1, 1, ...]
```

**CFSCA and CompTuner** (`.log`). Lines `iteration:<i> run:<r> speedup:<s> time_opt:<t>` give the single
measurements (`time_opt` = run time of the tuned build). The progress lines carry a time stamp and the best
speedup so far: `best_seq` lines during the model-building phase, `cur-best` lines afterwards (CompTuner also has
one `best` line). In 30 CFSCA runs of Table II the model-building phase lasts the whole budget, so these logs have
only `best_seq` lines.

```
iteration:1 run:1 speedup:0.9016 time_opt:3.1686
480: best_seq 1.0016216624838734, best_per [0, 1, 0, 1, ...]
6119: cur-best 1.0230302779589482, cur-best-seq [0, 1, 1, 1, ...]
```

**BOCA** (`.log`). One line per step with the best speedup so far and the configuration of that step. In
Tables III and IV the log starts with an `init` line for the initial configurations, and each step line ends with
`end_time`, the moment the step finished.

```
 step 3, time 272, best_speedup 0.9702502834610506: cur_sequence [1, 1, 0, 1, ...]
 step 1, time 116, best_speedup 0.9991416856195287: cur_sequence [0, 0, 0, 1, ...], end_time 154
```

**RIO** (`.log`). One line per step; `cur_sequence` is minus the speedup of the configuration of that step and
`best_speedup` minus the best speedup so far.

```
 step 3, time 99, cur_sequence -0.9752483924779513, best_speedup -0.9752483924779513
```

## Reading a table cell

For each run, the value at checkpoint t (2000, 4000 and 6000 s) is the best speedup among the progress points with
time stamp ≤ t; the cell is the mean over the five runs. Progress points are the `.csv` rows for LISPA and Bounce
and the progress lines above for the other methods; for a BOCA step line in Tables III and IV the time stamp is `end_time`.
In Table II only, the 6000 s value of LISPA and PDCAT also includes the configuration (LISPA) or iteration (PDCAT)
in progress at 6000 s, i.e. the first progress point after 6000 s; Bounce, CFSCA, BOCA and RIO use ≤ t. In
Tables III and IV every method uses ≤ t. With these rules every cell of the three tables is reproduced from the
files in this directory (2700 run values for Table II, 1200 for Tables III and IV).

## Rebuilding the tables

```bash
python3 scripts/tables.py                  # Tables II, III and IV
python3 scripts/tables.py --table III      # one table: II, III or IV
python3 scripts/tables.py --csv cells.csv --runs runs.csv
```

`--data DIR` reads another directory with this layout, `--csv FILE` writes one row per table cell and `--runs FILE`
one row per run and checkpoint. The script needs only the Python standard library. It reads this layout, not the
output directory of `run_lispa.py`, whose `.csv` files hold only the `fx` column.

## What was done to the logs

- Only the five runs per method and program reported in the paper's tables are released, numbered 1 to 5.
- Console output, scheduler state and binary dumps were dropped.
- The `time_s` column of the LISPA and Bounce `.csv` files was taken from the run's own record of the finish time
  of each configuration.
- Start-up and header lines were removed from the LISPA `.txt` logs, and the container host id from the Bounce
  `.txt` logs.

## Platform

Each experiment ran in a Docker container that was restarted after each repetition (`run_lispa.py --docker` starts
a new container for each repetition); see the paper (Sec. IV) for the experimental platform. Speedups depend on the machine and its load, so a rerun will not give identical numbers.

## License

The files in this directory are released under [CC BY 4.0](../LICENSE-DATA).
