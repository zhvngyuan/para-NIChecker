# para-NIChecker

**Parallel Atomicity-Violation Checker for Nested-Interrupt Embedded C Programs**

para-NIChecker is a parallelized model checker that detects **atomicity violations** on **interrupt-driven / nested-interrupt (ISR) embedded C programs**. It extends NIChecker by parallelizing verification through function partitioning, tile-based scheduling, schedule sequence reduction (SSR), tile filtering, and multi-core instance generation/verification backed by CBMC.

## Associated paper

This repository contains the source code for para-NIChecker, the tool
described in the following paper:

**Parallel Atomicity Violation Detection in Interrupt-Driven Programs**  
Accepted for publication in *Journal of Systems and Software*.

- **Early pre-review preprint:** [Zenodo](https://doi.org/10.5281/zenodo.25142616)

**Version note:** The linked preprint is an early version prepared before
submission to JSS. The accepted manuscript incorporates peer-review
revisions and additional experiments that are not included in this preprint.

## Repository scope

This repository provides a source-only snapshot of para-NIChecker.
It does not include the benchmark programs, experiment logs, or result
data used in the paper.

Accordingly, this repository alone is not a complete replication package
for the experimental evaluation reported in the paper.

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
- [CBMC](https://github.com/diffblue/cbmc) on `PATH` (default backend)
- Java (SSR pre-processing step)

### Run a single task

From the repository root:

```bash
python2 nichecker.py \
  --input /path/to/your/program/main.c \
  --unwind 2 --LA --SVP --funcPartition -E parallel -p1 -l 50 -A \
  --contexts 3 --subScheduler --SSR --tileFilter --tileFilterMode=afs \
  --Slice --cores 16
```

Replace `/path/to/your/program/main.c` with the path to your input
program, and place the corresponding `mode.txt` in the same directory.
The input program must follow the interrupt-modeling conventions
supported by the tool.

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

Third-party components retain their respective licenses. See the
license files and notices included with those components, including
those under `Cseq/`.

No repository-wide license is currently specified for the remaining
code. Please contact the maintainers for clarification regarding
permissions not covered by the applicable third-party licenses.
