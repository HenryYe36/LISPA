#!/usr/bin/env python3
"""Rebuild Tables II, III and IV of the paper from the raw logs in Dataset_result.

Each method ran five times (run1..run5) per program for 6000 s. A run's log gives
progress points (seconds since the run started, speedup over -O3):
  * LISPA, Bounce: .csv, one row per evaluated configuration. speedup = -fx (fx is
    minus the median speedup of its five measurements), time = time_s, when it finished.
  * PDCAT, CFSCA, CompTuner: lines "<t>: cur-best <s>, ..." / "<t>: best_seq <s>, ..."
    / "<t>: best <s>, ..." in the .txt / .log.
  * BOCA: lines "step <i>, time <t>, best_speedup <s>: ..." (plus one "init ..." line in
    Tables III and IV). time = <e> if the line ends with "end_time <e>" (Tables III
    and IV, when the step finished), else <t>.
  * RIO: lines "step <i>, time <t>, cur_sequence ..., best_speedup <b>", speedup = -b.
The .txt logs of LISPA and Bounce are not read.

Reading rules:
  * value of a run at a checkpoint (2000, 4000, 6000 s): best speedup over its points
    with time <= checkpoint, no value if there is none.
  * exception, Table II at 6000 s for LISPA and PDCAT only: the configuration (LISPA)
    or iteration (PDCAT) running at 6000 s also counts, i.e. the first point after
    6000 s is included. Everything else uses <= checkpoint.
  * run values are kept at six decimals (as written by --runs). A cell is the mean over
    the runs that have a value, printed with three decimals (round half up). The best
    cell of a program and checkpoint is the highest mean before rounding.

Usage: python3 scripts/tables.py [--table {II,III,IV}] [--data DIR]
                                 [--csv cells.csv] [--runs runs.csv]
"""
import argparse
import csv
import os
import re
import sys
from decimal import Decimal, ROUND_HALF_UP

DEFAULT_DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "Dataset_result")
CHECKPOINTS = (2000, 4000, 6000)
RUNS = range(1, 6)
NUM = r"([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)"
EIGHT = ["C3", "C10", "C14", "C16", "C17", "P2", "P6", "P10"]

# table: (folder, run file pattern, programs, [(printed name, key, in-progress at 6000 s)])
TABLES = {
    "II": ("Main-TableII", "{key}_{prog}_run{run}", [f"C{i}" for i in range(1, 21)] + [f"P{i}" for i in range(1, 11)],
           [("LISPA", "lispa", True), ("PDCAT", "pdcat", True), ("Bounce", "bounce", False),
            ("CFSCA", "cfsca", False), ("BOCA", "boca", False), ("RIO", "rio", False)]),
    "III": ("TableIII_LLVM18", "{key}-LLVM18-run{run}", EIGHT,
            [("LISPA", "lispa", False), ("Bounce", "bounce", False), ("CompTuner", "comptuner", False),
             ("BOCA", "boca", False), ("RIO", "rio", False)]),
    "IV": ("TableIV_GCC11", "{key}-GCC11-run{run}", EIGHT,
           [("LISPA", "lispa", False), ("Bounce", "bounce", False), ("CFSCA", "cfsca", False),
            ("BOCA", "boca", False), ("RIO", "rio", False)]),
}
TITLES = {"II": "Table II: GCC 12.2.0, 30 programs", "III": "Table III: LLVM 18.1.8, 8 programs",
          "IV": "Table IV: GCC 11.4.0, 8 programs"}

TIMED_LINE = re.compile(r"^(\d+(?:\.\d+)?): (?:cur-best|best_seq|best) " + NUM)
BOCA_LINE = re.compile(r"^\s*(?:step \d+|init \d+ configurations), time (\d+), best_speedup " + NUM
                       + r"(?:.*end_time (\d+))?")
RIO_LINE = re.compile(r"^\s*step \d+, time (\d+), cur_sequence \S+, best_speedup " + NUM)


def progress(base, key):
    """(time stamp, speedup) points of one run in log order, None if the file is missing."""
    path = base + (".csv" if key in ("lispa", "bounce") else ".txt" if key == "pdcat" else ".log")
    if not os.path.exists(path):
        return None
    with open(path, newline="", errors="ignore") as f:
        if key in ("lispa", "bounce"):
            return [(float(r["time_s"]), -float(r["fx"])) for r in csv.DictReader(f)]
        lines = f.readlines()
    if key == "boca":
        return [(float(m[3] or m[1]), float(m[2])) for m in map(BOCA_LINE.match, lines) if m]
    if key == "rio":
        return [(float(m[1]), -float(m[2])) for m in map(RIO_LINE.match, lines) if m]
    return [(float(m[1]), float(m[2])) for m in map(TIMED_LINE.match, lines) if m]


def value_at(points, checkpoint, in_progress=False):
    """Best speedup with time stamp <= checkpoint (plus the first point after it if in_progress)."""
    if not points:
        return None
    counted = [s for t, s in points if t <= checkpoint]
    later = [s for t, s in points if t > checkpoint]
    if in_progress and later:
        counted.append(later[0])
    return max(counted) if counted else None


def build(table, data):
    """runs {(prog, method): [[v2000, v4000, v6000], ...]}, cells {(prog, method, cp): (mean or None, n_runs)}."""
    folder, name, programs, methods = TABLES[table]
    runs, cells = {}, {}
    for prog in programs:
        for method, key, in_progress in methods:
            per_run = []
            for run in RUNS:
                points = progress(os.path.join(data, folder, key, prog, name.format(key=key, prog=prog, run=run)), key)
                vals = [value_at(points, c, in_progress and c == CHECKPOINTS[-1]) for c in CHECKPOINTS]
                per_run.append([None if v is None else round(v, 6) for v in vals])
            runs[prog, method] = per_run
            for i, c in enumerate(CHECKPOINTS):
                vals = [r[i] for r in per_run if r[i] is not None]
                cells[prog, method, c] = (sum(vals) / len(vals) if vals else None, len(vals))
    return runs, cells


def three(x):
    return str(Decimal(repr(x)).quantize(Decimal("0.001"), ROUND_HALF_UP))


def best_cells(table, cells):
    _, _, programs, methods = TABLES[table]
    best = set()
    for p in programs:
        for c in CHECKPOINTS:
            means = {m: cells[p, m, c][0] for m, _, _ in methods if cells[p, m, c][0] is not None}
            if means:
                top = max(means.values())
                best.update((p, m, c) for m, v in means.items() if v == top)
    return best


def print_table(table, cells):
    _, _, programs, methods = TABLES[table]
    best, partial = best_cells(table, cells), False
    print(TITLES[table] + ", mean speedup over -O3 of five runs")
    print(f"{'Program':<9}{'Method':<11}" + "".join(f"{f'{c} s':>13}" for c in CHECKPOINTS))
    for p in programs:
        for m, _, _ in methods:
            row = f"{p:<9}{m:<11}"
            for c in CHECKPOINTS:
                v, n = cells[p, m, c]
                text = "- " if v is None else three(v) + ("*" if (p, m, c) in best else " ")
                if n < len(RUNS):
                    text, partial = text + f" ({n}/{len(RUNS)})", True
                row += f"{text:>13}"
            print(row)
        print()
    print("* = best (highest mean) for the program at that checkpoint; - = no run has a value"
          + ("; (n/5) = only n runs have a value" if partial else ""))
    print()


def write_csv(path, header, rows):
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


def fmt(v):
    return "" if v is None else f"{v:.6f}"


def main():
    parser = argparse.ArgumentParser(description="Rebuild Tables II, III and IV from the raw logs.")
    parser.add_argument("--table", type=lambda s: {"2": "II", "3": "III", "4": "IV"}.get(s, s.upper()),
                        choices=list(TABLES), help="print only this table (II, III, IV or 2, 3, 4)")
    parser.add_argument("--data", default=DEFAULT_DATA, help="path to Dataset_result (default: repository copy)")
    parser.add_argument("--csv", metavar="FILE", help="also write one row per table cell")
    parser.add_argument("--runs", metavar="FILE", help="also write one row per run and checkpoint")
    args = parser.parse_args()
    data = os.path.normpath(args.data)
    tables = [args.table] if args.table else list(TABLES)
    missing = [TABLES[t][0] for t in tables if not os.path.isdir(os.path.join(data, TABLES[t][0]))]
    if missing:
        sys.exit(f"error: {data} is not a Dataset_result directory (missing {', '.join(missing)})")
    cell_rows, run_rows = [], []
    for t in tables:
        runs, cells = build(t, data)
        print_table(t, cells)
        cell_rows += [[t, p, m, c, fmt(v), n] for (p, m, c), (v, n) in cells.items()]
        run_rows += [[t, p, m, k, c, fmt(vals[i])] for (p, m), per_run in runs.items()
                     for k, vals in zip(RUNS, per_run) for i, c in enumerate(CHECKPOINTS)]
    if args.csv:
        write_csv(args.csv, ["table", "program", "method", "checkpoint", "speedup", "runs"], cell_rows)
    if args.runs:
        write_csv(args.runs, ["table", "program", "method", "run", "checkpoint", "speedup"], run_rows)


if __name__ == "__main__":
    main()
