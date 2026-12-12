# para-NIChecker Experiment Evaluation Record

> **Data availability:** the benchmark programs and experiment logs referenced below live under `parallelExp/` in the internal experiment repository and are **not** included in this public snapshot. This document records the setup and result statistics for reference.

This document evaluates the experimental setup and how results are counted, based on the experiments that have **actually been executed** in this repository. Reproduction commands follow `ExpSetup.md`. The earlier five-question plan drafted for reviewer comments (detection capability, end-to-end efficiency, standard multi-core scalability, net optimization benefit, and tile/workload sensitivity as separate questions) was not executed with that numbering, so the structure below does not follow it.

The actual experiments answer four questions:

| Actual RQ | Question | Data | Main artifact |
| --- | --- | --- | --- |
| RQ1 | Under the same bounds, does para-NIChecker preserve NIChecker's detection, and how do end-to-end time, per-phase time, and memory compare? | seeded tasks on 20 programs | paper Table 4, Table 5 |
| RQ2 | With slicing turned off, how do tile size, core count, and parallel instance generation affect bug-finding? | only `module1`, `module2`, one seeded task each | paper Table 6, Table 7, Figure 8 |
| RQ3 | Do SSR and the tile filter reduce the number of instances and lower end-to-end time? | the same 20 sliced programs as RQ1 | paper Table 8 |
| RQ4 | When the target variable and pattern are not known in advance, what is the detection and time on statically enumerated candidates? | the same 20 programs, with automatically generated `mode.txt` | `parallelExp/testRealScenario/unknown_target_table*.tex` |

Differences between the paper convention and the scripts for RQ1–RQ3 are described in `ExpSetup.md`. RQ4 follows the `CmdArgs` header in each `output.log` under `parallelExp/testRealScenario/whole/`; the two launch scripts and this batch of logs are not fully consistent, and the differences are described in Section 6.

---

## 1. Method and evaluation unit

para-NIChecker checks atomicity violations in interrupt-driven programs. A verification task is a pair `(target variable, pattern)` on a program, where the pattern is `rwr`, `wwr`, `rww`, or `wrw`.

NIChecker turns one task into a single sequential verification unrolled by round bound `r`. para-NIChecker splits the same task into schedules and statement tiles under context bound `k`: each relevant concurrent flow picks one tile (`-p1`), SSR prunes schedules, the tile filter prunes tiles, and the remaining instances are handed to CBMC. In RQ1 and RQ3 instance generation is sequential; the paper's main RQ2 results and the two large programs in RQ4 use parallel generation.

The evaluation unit is the program-level result: when a program's `mode.txt` has multiple lines, one run checks them in order and then aggregates those tasks into one row. An instance is only an internal execution unit of para-NIChecker. The exception is RQ2's Figure 8, which uses per-instance backend time for a schedule simulation.

The 20 programs are ordered by `TEST_DIRS` in `realworld18dirs.sh` and aligned line by line with the parameter files:

`logger1`–`logger3`, `blink1`–`blink3`, `brake1`–`brake3`, `i2c_pca_isa_1`–`3`, `i8xx_tco_1`–`3`, `wdt_pci_1`–`3`, `Module1`, `Module2`.

The paper names `module1` / `module2` correspond to the directories `Module1` / `Module2`. The no-slice copies used by RQ2 are `parallelExp/Tworealpro/svp_real_002` (module1, 971 LOC, 3 ISRs) and `svp_real_001` (module2, 2327 LOC, 2 ISRs).

RQ1–RQ3 tasks come from hand-written seeded `mode.txt`. The 20 programs contain 42 seeded atomicity violations in total. RQ4 instead uses candidates enumerated statically, for 265 tasks in total.

---

## 2. Common environment

Paper machine: Ubuntu 20.04, 128 GB RAM, two 8-core Intel Xeon Silver 4215 @ 2.50 GHz, 16 physical cores in total.

`nichecker.py` uses Python 2.7. Table-generation scripts use Python 3. The backend is `cbmc`. SSR is a separate Java preprocessing step. End-to-end time is written by `/usr/bin/time` to the `[wall_clock][time_cmd] <seconds> s` line at the end of each program's `output.log`.

Global switches for RQ1–RQ3:

| Item | Setting |
| --- | --- |
| Loop abstraction | `--LA` |
| unwind `u` | written in the parameter files: mostly 1 for loop-free programs, mostly 2 for programs with loops |
| tile selection | `-p1` |
| tile filter | `--tileFilter`, AFS, `d = 1` |
| repetitions | 3 for RQ1 and RQ3, time is the **median**. Within a run, all tasks of a program are summed first, then the median over 3 runs is taken |
| memory | peak of that run, in MB |
| time | wall-clock seconds, unless a column is defined otherwise |

The para-NIChecker RQ1 parameter file is `parallelExp/TestRealPro/Testrealpro_para_NIChecker/u_c_l_sameTile.txt` (each line `unwind contexts tile_size`). NIChecker is the sibling `Testrealpro_NIChecker/u_r.txt` (each line `unwind rounds`). Do not use the older file `u_c_l_value.txt`.

In `TEST_DIRS` order:

| Program | `u` | NIChecker `r` | para `k` | Tile size |
| --- | ---: | ---: | ---: | ---: |
| logger1–3, blink1–3 | 1 | 2 | 4 | 5 |
| brake1 | 2 | 2 | 4 | 5 |
| brake2 | 1 | 2 | 4 | 5 |
| brake3 | 2 | 2 | 4 | 5 |
| i2c_pca_isa_1 | 1 | 1 | 3 | 5 |
| i2c_pca_isa_2 | 1 | 2 | 4 | 5 |
| i2c_pca_isa_3 | 2 | 2 | 4 | 10 |
| i8xx_tco_1 | 2 | 2 | 4 | 5 |
| i8xx_tco_2, i8xx_tco_3 | 1 | 2 | 4 | 5 |
| wdt_pci_1 | 1 | 2 | 4 | 5 |
| wdt_pci_2 | 2 | 2 | 4 | 5 |
| wdt_pci_3 | 1 | 2 | 4 | 10 |
| Module1 | 2 | 1 | 3 | 50 |
| Module2 | 2 | 1 | 3 | 150 |

RQ4 reuses this table, with only Module2's tile changed to 10. See Section 6.

In the executed commands, NIChecker is run with `--PPR` (corresponding to `useLR` in `nichecker.py`), while para-NIChecker is not. The paper text says PPR is off on both sides. When reproducing, keep the scripts as they are, but this script/paper discrepancy must be stated separately.

---

## 3. RQ1: detection and end-to-end efficiency on seeded tasks

**Question:** under identical verification bounds, does para-NIChecker report the same seeded violation as NIChecker, and how much do end-to-end time, generation time, verification time, and memory differ?

**Data:** `parallelExp/TestRealPro/Testrealpro_NIChecker/<name>/` and `Testrealpro_para_NIChecker/<name>/`, with source `main.c` and seeded `mode.txt`.

**Configuration:**

- Both sides enable `--Slice` and run all instances of every task, including safe instances.
- para enables `--SSR --tileFilter --subScheduler --funcPartition -E parallel -p1 -A`, with instances generated **sequentially** (no `--parallel-generator`).
- The backend is measured at `--cores 1` and `--cores 16`. The main Table 4 time is the 16-core time; the 1-core values are from a separate `PARA_1CORE_ONLY=1` run.
- Actual commands: NIChecker is `--input <main.c> --unwind <u> --rounds <r> --LA --SVP --Slice --PPR`; para adds `--contexts <k> -l <tile> --cores 16` to the switches above.

**Statistics:**

- One row per program. `#Seeded bugs`, `u`, `r`, `k`, tile, and `#Vio` come from `run_01`. `#CS` is the unsliced visible-statement count and `#RCS` the sliced count; these two columns are not part of the 3-run average.
- End-to-end time uses only `[wall_clock][time_cmd]`. If that line is missing, `parse_rq_results.py --strict-wall-clock` fails; "generation + backend" is never used to backfill it.
- The 3-run time is the median. The scripts also emit the mean; the paper's main table uses the median.
- `Speedup16c` = NIChecker end-to-end time / para 16-core end-to-end time.
- Table 5 generation and verification times come from the per-phase log fields; they are the sum over tasks and then the median over 3 runs, not a split of the wall-clock. The generation-column Ratio = NIChecker generation time / para generation time. The verification-column Speedup = NIChecker verification time / para verification time. Verification peak-memory Reduction = `(NIC − para) / NIC`. Toolchain overall peak memory is also reported.
- Detection uses the `#Vio` values on both sides against the seeded bug count. Table 4's setting is that both sides find the same violations on all programs.

The entry point is `runExpScripts/run_repeated_tables.sh`. Tables are written by `parallelExp/TestRealPro/gen_latex_rq1.py` and `gen_latex_table5.py` into `parallelExp/TestRealPro/repeats/final_tables/`.

The root `table_rq1.tex` is an old table: it has no `#Inst` or 1-core column and includes a Total row. The RQ4 table script only reads `u`, `r`, `k`, and tile from this old table; it is not the RQ1 median result.

---

## 4. RQ2: no-slice stress, core-count simulation, and parallel generation

**Question:** under the heavier no-slice workload, how does para-NIChecker's bug-finding time relative to NIChecker vary with tile size; estimate expected discovery time at 1–16 cores from 1-core instance times; compare sequential and 16-core parallel generation cost.

**Data:** only module1 and module2, one seeded task each. Unwind is 2 and contexts is 3, matching the same two programs in RQ1. The directory is `parallelExp/Tworealpro/CoreEvaluation/`.

**Tiles used in the paper:** module1 uses 25, 50, 200; module2 uses 40, 150, 300.

**Configuration:**

- para: `--unwind 2 --LA --SVP --funcPartition -E parallel -p1 -l <tile> -A --contexts 3 --subScheduler --SSR --tileFilter --cores 16`, **without** `--Slice`.
- The parallel-generation column of Table 6 and Table 7 additionally uses `--parallel-generator --generators 16`; logs are under `CoreEvaluation/<prog>/<prog>_<tile>/Cores_16/`.
- The sequential-generation column of Table 7 does not use `--parallel-generator`; logs are under `CoreEvaluation/<prog>_noparaGen/<prog>_<tile>/Cores_16/`.
- Figure 8 takes the same tile's `Cores_1/` logs and uses only the per-instance backend verification time.
- The NIChecker baseline is no-slice. The paper narrative uses a 12-hour timeout; the current `run_NIChecker_noSlice.sh` sets `--timelimit` to 3600 seconds. `gen_latex_stress.py` does not fill the NIChecker cells of Table 6; those come from the logs or existing paper numbers: module1 completes, module2 times out, exceeding 15 GB memory about 24 minutes after launch.
- Each para instance has a 1-hour timeout. The para Total time in Table 6 covers generation, scheduling, and parallel verification, counted up to the discovery of the **first** unsafe instance.

**Statistics:**

- Table 6 reports the 16-core stress results per program and tile. The para time is the total time before the first counterexample is found, not the time to finish all safe instances.
- Table 7 compares sequential and 16-core parallel generation time on the same tile.
- Figure 8 estimates, for each core count `c ∈ {1,…,16}`, the expected bug-finding time under parallel scheduling using all-instance permutations or 1000 Monte Carlo runs, counting only backend verification time. This is a simulation from 1-core instance times, not a per-core measured wall-clock.
- The figure script titles mention `contexts=1`. The actual commands and Table 4 use `--contexts 3`.

The existing `run_svp_real_*_tiles.sh` and `run_diffCore_*.sh` differ from the paper's Table 6/7 in the number of tile levels, output directories, and parallel-generation switches. The run that produced the paper's three tiles, wrote to `CoreEvaluation/`, and enabled parallel generation cannot be reproduced verbatim from any single current script. `answer_RQ2.py` only reads logs already placed under `CoreEvaluation/`. The extra tile level (module1's 800, module2's 1200) belongs to a different table, not Table 6.

The no-slice visible-statement counts cited in the Table 6 text use RQ1's `#CS`: 1528 for module1, 2475 for module2.

---

## 5. RQ3: SSR and tile-filter ablation

**Question:** on the same programs, tasks, and `u/k/tile` as RQ1, how do the number of instances and end-to-end time change with optimizations off, SSR only, tile filter only, and both on?

**Configuration:** all four settings use sequential generation plus `--cores 16`, all enable `--Slice`, and the time includes the optimization overhead itself. `runExpScripts/run_optAblationExp.sh` toggles `--SSR` and `--tileFilter`.

| Column | Script tag | SSR | tile filter |
| --- | --- | --- | --- |
| None | `noOpt` | off | off |
| SSR | `SSRonly` | on | off |
| TF | `tileOnly` | off | on |
| SSR + TF | `bothOpt` | on | on |

`bothOpt` matches para mode in RQ1. Repeated 3 times; the paper's main table uses the median. The entry point is `runExpScripts/run_repeated_ablation_tables.sh`.

**Statistics:**

- One row per program, reporting instance counts and end-to-end times for all four settings.
- Speedup is relative to the None column: None time / that setting's time.
- There is a Total row at the end: instance counts and times are summed separately, and the Total speedup uses the summed times.
- All four settings should detect the same 42 seeded violations; `gen_latex_ablation.py` checks this consistency.
- Paper totals: instances drop from 7152 to 442 (−93.8%), time from 2023.5 s to 446.5 s (4.5×).

Artifacts are in `parallelExp/TestRealPro/ablation/repeats/final_tables/LatexTab_cost_benefit_median.tex`.

---

## 6. RQ4: checking all candidates on unknown targets

**Question:** without specifying seeded variables in advance, when all `(variable, pattern)` pairs that static analysis deems possible atomicity violations are handed to both tools, is detection consistent, and how do end-to-end time, generation time, and verification time compare?

This question uses the same 20 programs under `parallelExp/testRealScenario/whole/`. Tasks are written by `gen_unknown_target_tasks.py` into the para directory's `mode.txt` and then copied to the NIChecker directory so both sides check the same batch.

### 6.1 How candidates are generated

Keep one file-scope variable if it satisfies all of the following:

- At least two concurrent flows access it, and among these flows there are both low-priority flows and high-priority ISRs. `main` has priority 0.
- Some low-priority flow has the two local accesses of the pattern, and some strictly higher-priority flow has the remote access.
- `++`, `--`, and compound assignment count as both read and write. Plain assignment counts as write, everything else counts as read.
- For `rwr`'s two local reads and `wrw`'s two local writes, if the access appears only once in the low-priority flow, it counts only when it lies in a loop that may repeat.
- Scalars use the variable name. A one-dimensional array is a separate target only when its index is an integer or integer macro, written as `name[index]`. Two-or-more-dimensional arrays, arrays with more than 16384 elements, and hardware mappings named `XBYTE` do not enter `mode.txt`.

Thus `#Tasks` is a syntactic candidate count, not the seeded ground truth. The current `mode.txt` totals 265 lines: 133 across the 18 small programs, 88 for Module1, 44 for Module2. The earlier seeded list is about 44 lines. The generator computes which seeded tasks were not enumerated; this difference does not enter the result tables.

### 6.2 Actual commands

`u`, `r`, and `k` are the same as RQ1. The 18 small programs use the same tile as RQ1. Module1's tile is 50. Module2's tile is **10**, not RQ1's 150.

The commands in the logs fall into two classes.

The 18 small programs match `run_unknown_target_tasks.sh`:

- NIChecker: `--unwind <u> --rounds <r> --LA --SVP --Slice --PPR`
- para: `--unwind <u> --LA --SVP --funcPartition -E parallel -p1 -l <tile> -A --contexts <k> --subScheduler --SSR --tileFilter --Slice --cores 16`
- sequential generation, no `--exit-on-error`

Module1 and Module2 para logs are a different set:

- the same bounds, SSR, tile filter, slicing, and 16-core backend
- additionally `--exit-on-error --parallel-generator --generators 16`
- Module1 uses `-l 50`, Module2 uses `-l 10`

`--exit-on-error` stops the rest of a task's instances once an instance returns a counterexample. The 18 small programs do not use this switch and still run the rest of a task's instances after finding a counterexample.

`run_unknown_target_para.sh` hard-codes tile 50 for all programs and always enables early-stop and parallel generation. It does not describe this batch of logs. NIChecker's outer command has no `--cores`; the cseq command line shows a default `--cores 4`, and the verification flag remains sequential with one feeder per task.

RQ4 runs a single pass, with no 3-run repetition and no median.

### 6.3 How results are counted

`parallelExp/testRealScenario/summarize_table.sh` only reads existing logs and writes three tables:

| File | Content |
| --- | --- |
| `unknown_target_table.tex` | `#Tasks`, unsafe / safe / timeout on both sides, end-to-end time, generation time, verification time |
| `unknown_target_table_e2e.tex` | drops generation and verification time |
| `unknown_target_table_params.tex` | adds `u`, `r`, `k`, tile; drops generation time; prints speedup as `1.4X` |

The unit is still the program: one process runs all of a program's tasks in `mode.txt` order. The tables have no total row, median, or geometric mean. `u/r/k/tile` are read from the repository-root old `table_rq1.tex`, then Module2's tile is forced to 10; this column is not parsed from `CmdArgs`.

**Task count.** `#Tasks` is the number of lines in the para-side `mode.txt` that are non-comment and have at least three columns.

**Verdict.** Logs are split into task blocks by `SVPCheck var:`.

- NIChecker: an `UNSAFE` or `FALSE` in a block means unsafe. A `TIMEOUT`, or an `UNKNOWN` whose block `feeder` is ≥ 1750 s, means timeout. Remaining `SAFE` / `TRUE` means safe. The 1750 s line is the cutoff for the backend's ~1800 s limit. On Module2 these `UNKNOWN` feeders are about 1801 s.
- para: `, FALSE,` in a block means unsafe; `, TIMEOUT,` means timeout. No `FALSE`, `TIMEOUT`, or `UNKNOWN` but a `, TRUE,` or `TRUE, <seconds> s` means safe.

The three counts are mutually exclusive. Except for Module2, `unsafe + safe = #Tasks` on both sides. Module2 has 44 tasks: both sides have 4 unsafe; NIChecker has 18 safe plus 22 timeout; para finishes those 22, giving 40 safe and 0 timeout. The unsafe counts agree row by row across the 20 programs, totalling 64. This is the number of tasks on which both sides' log verdicts agree, not a recall against the 42 seeded bugs.

**Time.** Reported to one decimal.

- End-to-end time is the last `[wall_clock][time_cmd]` of the whole process, covering all of the program's tasks.
- Generation time is the sum of each task's `generate instance time`.
- Verification time is summed over tasks. For unsafe tasks use `Found time − generate instance time`. `Found time` is when the first counterexample completes in the parallel pool, so this column is the verification time before the first counterexample is found. For safe tasks use that task's `[task_time] elapsed − generate instance time`. NIChecker prefers `feeder`, falling back to the `time:` on the result line when there is no feeder. The timeout's ~1800 s is included in NIChecker verification time.
- Speedup = NIChecker time / para time. The generation-time column is named Ratio with the same formula.

End-to-end time covers generation, SSR, tile filter, instrumentation, and verification. It is close to "generation column + verification column" but is not one field split into two. The 18 small programs have no early-stop: an unsafe task's verification column stops at the first counterexample, but end-to-end time still covers the task's remaining instances. Module1 and Module2 enable early-stop, so an unsafe task's end-to-end time also stops at the first counterexample. Safe tasks run all instances under both settings.

In the current tables, the 18 small programs' end-to-end time totals 681.0 s for NIChecker and 837.9 s for para. Their generation Ratio is 0.4–0.9 and verification speedup about 0.8–1.5×. Module1's para end-to-end time is 9345.5 s, of which generation is 9135.1 s and verification is 148.4 s against NIChecker's 1484.3 s (10.0×); end-to-end speedup is 0.5. Module2's end-to-end speedup is 2.4 and its verification speedup is 61.7; the NIChecker row includes 22 timeouts of about 1800 s each.

These numbers are not directly comparable with RQ1. RQ1 uses seeded tasks, a 3-run median, Module2 tile 150, and finishes all instances of every task. RQ4's Module1/Module2 also use parallel generation and early-stop.

---

## 7. Statistical comparison across the four questions

| Item | RQ1 | RQ2 | RQ3 | RQ4 |
| --- | --- | --- | --- | --- |
| Programs | 20 | module1, module2 | 20 | 20 |
| Tasks | seeded, 42 violations total | one seeded task each | same as RQ1 | static candidates, 265 total |
| Slicing | on | off | on | on |
| Optimizations | SSR + tile filter | SSR + tile filter | four-setting ablation | SSR + tile filter |
| Instance generation | sequential | paper main result 16-way parallel; Table 7 also sequential | sequential | small programs sequential; Module1/Module2 16-way parallel |
| Counterexample found | finish the rest of the task | Table 6 counts to the first unsafe instance | same as RQ1 | small programs finish; Module1/Module2 early-stop |
| Cores | para 1 and 16 | measured 16; Figure 8 simulates 1–16 from 1-core instance times | 16 | para 16 |
| Repetitions | 3-run median | paper table is from corresponding logs, not a 3-run median pipeline | 3-run median | 1 pass |
| Main time | program-level wall-clock | total before first counterexample; Figure 8 backend only | program-level wall-clock, incl. optimization overhead | program-level wall-clock; unsafe-task verification counts to first counterexample |
| Detection | `#Vio` vs seeded count | whether the bug is found under the stress setting | all four should report 42 | unsafe / safe / timeout log counts |

---

## 8. Artifact locations

| Experiment | Generator | Output |
| --- | --- | --- |
| RQ1 Table 4 | `parallelExp/TestRealPro/gen_latex_rq1.py` | `repeats/final_tables/table_rq1_median.tex` |
| RQ1 Table 5 | `parallelExp/TestRealPro/gen_latex_table5.py` | `repeats/final_tables/table5_median.tex` |
| RQ2 Table 6, Figure 8 | `parallelExp/Tworealpro/CoreEvaluation/answer_RQ2.py` | `CoreEvaluation/table_stress.tex`, `bug_finding_time_curves_module{1,2}.png` |
| RQ2 Table 7 | `parallelExp/Tworealpro/CoreEvaluation/table_compare_paraGen.py` | `CoreEvaluation/table_compare_paraGen.tex` |
| RQ3 Table 8 | `parallelExp/TestRealPro/gen_latex_ablation.py` | `ablation/repeats/final_tables/LatexTab_cost_benefit_median.tex` |
| RQ4 | `parallelExp/testRealScenario/summarize_table.sh` | `unknown_target_table.tex`, `unknown_target_table_e2e.tex`, `unknown_target_table_params.tex` |

The RaceBench small examples under `parallelExp/remarks2.1/` and the reduction table from `genLatexTab_SSRfilter.sh` do not correspond to the main tables of the four questions above.
