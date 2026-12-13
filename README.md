# para-NIChecker

**Parallel Atomicity-Violation Checker for Nested-Interrupt Embedded C Programs**

para-NIChecker is a parallelized model checker that detects **atomicity violations** on **interrupt-driven / nested-interrupt (ISR) embedded C programs**. It extends NIChecker by parallelizing verification through function partitioning, tile-based scheduling, schedule-space reduction (SSR), tile filtering, and multi-core instance generation/verification backed by CBMC.

> **Note on this repository:** this is a source-only snapshot. The benchmark programs, experiment logs and result data under `parallelExp/` are **not** included here. Example paths below (e.g. `parallelExp/...`) refer to the internal experiment environment — substitute your own program and `mode.txt` when you run the tool.

## Problem it solves

Interrupt-driven embedded software is prone to subtle concurrency bugs where a high-priority interrupt preempts a low-priority thread between two accesses to a shared variable, breaking atomicity. para-NIChecker checks a verification **task** = `(target variable, pattern)`, where `pattern ∈ {rwr, wwr, rww, wrw}`. Tasks are declared in a `mode.txt` file, one per line:

```
<type> <target_variable> <pattern>
```

e.g.

```
int case_global_var2 rwr
```

Given a bounded program (loop unwind `u`, context bound `k`), para-NIChecker:

1. Translates interrupt functions into pthread-based multi-threaded C (NIChecker/CSeq translator).
2. Partitions functions and slices statements (`--funcPartition`, `--Slice`, `--LA`).
3. Generates context-bounded schedule tiles — each concurrent flow picks one tile (`-l` tile size, `-p` tiles per flow).
4. Runs SSR (schedule-space reduction, Java preprocessing) and tile filtering (`--SSR`, `--tileFilter`, AFS/BFS) to prune tiles.
5. Generates and verifies each tile instance with CBMC, in parallel across cores (`--cores`, `--parallel-generator --generators`).

## Key features

- Parallel multi-core verification (`--cores`, `--parallel-generator --generators`)
- Scheduling bounds: round/unwind (`--unwind`), ISR contexts (`--contexts`)
- Loop abstraction (`--LA`)
- Function partitioning in VeriSmart style (`--funcPartition`)
- Program slicing (`--Slice`)
- Schedule-space reduction SSR (`--SSR`, `--subScheduler`)
- Tile selection & tile filter (`-l`, `-p`, `--tileFilter`, `--tileFilterMode=afs|bfs`)
- Seeded / static-target verification (`--SVP`, `mode.txt`)
- Early stop (`--exit-on-error`), per-instance timeout (`--timelimit`)
- Backend: CBMC (configurable via `--backend`)

## Quick start

### Requirements

- Python 2.7 (`nichecker.py`)
- Python 3 (analysis / table-generation scripts under `parallelExp/`)
- [CBMC](https://github.com/diffblue/cbmc) on `PATH` (default backend)
- Java (SSR pre-processing step)

### Run a single task

From the repository root:

```bash
python2 nichecker.py \
  --input parallelExp/TestRealPro/Testrealpro_para_NIChecker/Module1/main.c \
  --unwind 2 --LA --SVP --funcPartition -E parallel -p1 -l 50 -A \
  --contexts 3 --subScheduler --SSR --tileFilter --tileFilterMode=afs \
  --Slice --cores 16
```

`mode.txt` must sit next to `main.c` and declare one `(variable, pattern)` task per line. Results are written to the program directory (`output.log`), ending with a wall-clock line:

```
[wall_clock][time_cmd] <seconds> s
```

## Project layout

| Path | Purpose |
|---|---|
| `nichecker.py` | Main entry point (NIChecker-2.0, Python 2.7) |
| `dataType.py` | Data types (ISR priority info) |
| `verismart.py` | VeriSmart swarm-verification framework |
| `Cseq/` | C-to-sequence translator framework (translator, scheduler, CBMC backend) |
| `parallelExp/TestRealPro/Testrealpro_para_NIChecker/` | RQ1/RQ3 sliced real-world benchmarks (20 programs, seeded `mode.txt`) |
| `parallelExp/TestRealPro/Testrealpro_NIChecker/` | NIChecker counterpart of the same 20 programs |
| `parallelExp/Tworealpro/CoreEvaluation/` | RQ2 stress + core-scaling experiments (module1/module2) |
| `parallelExp/testRealScenario/` | RQ4 unknown-target (static candidate) experiments |
| `runExpScripts/` | Top-level one-click experiment shells (`run_repeated_tables.sh`, etc.) |

## Experiments reproduced in this repo

The repository reproduces four research questions from the associated paper (setup details and result statistics are recorded in `ExpEvaluationPlan.md`):

| RQ | Question | Programs | Paper output |
|---|---|---|---|
| RQ1 | Detection capability & end-to-end efficiency vs NIChecker (same bounds) | 20 programs, 42 seeded violations | Table 4 / Table 5 |
| RQ2 | No-slice stress test, core scaling, parallel instance generation | module1, module2 | Table 6 / Table 7 / Figure 8 |
| RQ3 | SSR & tile-filter ablation | 20 programs | Table 8 |
| RQ4 | Unknown-target (statically enumerated candidates) check | 20 programs, 265 tasks | `unknown_target_table.tex` |

## Running the paper experiments

```bash
conda activate py27                    # nichecker.py needs Python 2.7
./runExpScripts/run_repeated_tables.sh                    # RQ1 -> Table 4 / Table 5
./runExpScripts/run_repeated_ablation_tables.sh           # RQ3 -> Table 8
python3 parallelExp/Tworealpro/CoreEvaluation/answer_RQ2.py   # RQ2 -> Table 6/7, Figure 8
```

See `ExpEvaluationPlan.md` for the setup record, parameter files (`u_c_l_sameTile.txt` vs `u_r.txt`), and the reference environment (Ubuntu 20.04, 16 cores, 128 GB RAM used in the paper).

## Citation / related work

- Base checker: NIChecker (NIChecker-2.0)
- Translator framework: CSeq-Lazy / VeriSmart (Omar Inverso et al.)
- Backend: CBMC

## License

The `Cseq/` subdirectory carries its own license files (CSeq Program Analysis Framework; see `Cseq/LICENSE`, `Cseq/LICENSE-CBMC`, `Cseq/LICENSE-pycparser`, `Cseq/LICENSE-pycparserext`). The rest of the repository does not currently declare a root-level license; add a `LICENSE` file at the repo root if you intend to distribute it.
