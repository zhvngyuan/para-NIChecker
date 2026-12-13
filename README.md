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



## Citation / related work

- Base checker: NIChecker (NIChecker-2.0)
- Translator framework: CSeq-Lazy / VeriSmart (Omar Inverso et al.)
- Backend: CBMC

## License

The `Cseq/` subdirectory carries its own license files (CSeq Program Analysis Framework; see `Cseq/LICENSE`, `Cseq/LICENSE-CBMC`, `Cseq/LICENSE-pycparser`, `Cseq/LICENSE-pycparserext`). The rest of the repository does not currently declare a root-level license; add a `LICENSE` file at the repo root if you intend to distribute it.
