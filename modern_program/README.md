# modern_program/ — five recent real-world C programs

Five actively maintained, real-world C programs (2024–2025 releases), each with a deterministic workload that runs for
a few seconds at `-O3`. Every program follows the cBench harness contract (`src/Makefile.gcc` reading `CCC_OPTS`,
`__compile`, `__run <dataset>`, `_ccc_info_datasets`, `_readme`), so the whole pipeline runs on them unchanged:

```
python3 run_lispa.py --benchmark M4_lz4 --llm_config llm_config.json --time_budget 6000 --reps 5
```

| ID | Program | Version | Domain | Upstream | License | SLOC (`.c`+`.h`) |
|---|---|---|---|---|---|---:|
| M1 | Lua interpreter | 5.4.7 (2024-06) | language runtime | https://www.lua.org/ftp/lua-5.4.7.tar.gz | MIT | 29,375 |
| M2 | SQLite + `speedtest1` | 3.49.1 amalgamation (2025-02) | embedded database | https://sqlite.org/2025/sqlite-amalgamation-3490100.zip ; `test/speedtest1.c` @ `version-3.49.1` | public domain | 278,766 |
| M3 | Zstandard | 1.5.7 (2025-02), single-file amalgamation | compression | https://github.com/facebook/zstd/releases/tag/v1.5.7 | BSD-3 / GPLv2 | 52,866 |
| M4 | LZ4 | 1.10.0 (2024-07) | compression | https://github.com/lz4/lz4/releases/tag/v1.10.0 | BSD-2 | 10,632 |
| M5 | BLAKE3 (portable C) | 1.8.2 (2025-03) | cryptographic hash | https://github.com/BLAKE3-team/BLAKE3/releases/tag/1.8.2 | CC0-1.0 / Apache-2.0 | 1,577 |

`_downloads/SHA256SUMS.txt` lists the SHA-256 of the upstream archives the sources were taken from.

## Layout

```
modern_program/
├── data/
│   ├── corpus.txt        # Project Gutenberg #2600 (War and Peace, public domain), 3.36 MB: input of M3/M4/M5
│   └── bench.lua         # deterministic Lua workload (fib / n-body / spectral-norm / string / sort), arg = repetitions
├── M1_lua/src/           # lua-5.4.7/src without luac.c (second main); lua.c is the driver
├── M2_sqlite/src/        # sqlite3.c sqlite3.h sqlite3ext.h + speedtest1.c (the official SQLite performance workload)
├── M3_zstd/src/          # zstd.c (amalgamation, legacy formats excluded) + zstd.h zstd_errors.h zdict.h + driver.c
├── M4_lz4/src/           # lz4.c lz4hc.c lz4frame.c xxhash.c (+ headers) + driver.c
└── M5_blake3/src/        # blake3.c blake3_dispatch.c blake3_portable.c (+ headers) + driver.c
```

Each `src/` contains `Makefile.gcc` (and a copy named `Makefile`), `__compile [gcc]`, `__run 1`, `_ccc_info_datasets`
(dataset 1) and `_readme`. Manual build and run:

```sh
cd modern_program/M3_zstd/src
CCC_OPTS="-O2 -fno-tree-vectorize ..." ./__compile gcc
./__run 1                                                 # writes ftmp_out
```

## Notes

* Per-program compile flags are in `EXTRA_CFLAGS` of `Makefile.gcc` (SQLite feature macros, BLAKE3 `-DBLAKE3_NO_*`,
  Lua `-DLUA_USE_POSIX`); they are not among the tuned flags. Link libraries: M1 `-lm -ldl`, M2 `-lm -ldl -lpthread`.
* SIMD dispatch is compiled out in M5, so every speedup comes from the tuned flags.
* The outputs are deterministic (checksums, digests, SQL results) and the compressors verify the round trip;
  `run_lispa.py` compares `ftmp_out` of every tuned build with the -O3 output. M2 runs `speedtest1 --verify`, which
  prints a hash of the query results; `speedtest1` also prints the time of every test, so M2's `src/_output_filter`
  removes those times before the comparison.
* Workload size: `LOOPS` in `driver.c` (M3 = 3, M4 = 40, M5 = 220), `--size 80` in M2's `_ccc_info_datasets`,
  the repetition argument `3` in M1's.
