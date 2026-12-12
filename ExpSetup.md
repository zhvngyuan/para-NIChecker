> **Note (English):** This is the original Chinese reproduction guide, kept for reference. The benchmark programs and experiment logs under `parallelExp/` are **not** included in this public snapshot, so some referenced paths/files are unavailable here. See `ExpEvaluationPlan.md` for the English setup-and-results summary.

# para-NIChecker 实验复现流程

本文档给出重新跑一遍论文实验的完整顺序。路径均相对于仓库根目录。  

复跑总顺序：

```
环境准备
  -> RQ1（20 个真实中断程序：NIChecker vs para-NIChecker，1 核 / 16 核）
  -> RQ2（无切片应力测试 + 核数仿真 + 并行实例生成）
  -> RQ3（SSR / tile filter 四组消融）
  -> 生成 LaTeX 表格
```

论文表格与仓库脚本的对应关系见第 6 节。RQ1 的分阶段开销表由 `gen_latex_table5.py` 生成（论文 Table 5）。仓库里 `parse_rq_results.py` 仍会写出内部文件 `rq2_task_comparison.csv`，那是 task 级对齐中间结果，不是论文 RQ2。

---

## 0. 环境准备

- `nichecker.py` 使用 **Python 2.7**。服务器上通常：`conda activate py27`
- `parallelExp/TestRealPro/` 与 `parallelExp/Tworealpro/CoreEvaluation/` 下的解析 / 出表脚本使用 **Python 3**
- 后端需在 `PATH` 中：`cbmc`
- SSR 为独立 Java 预处理步骤，运行 para-NIChecker 时需能调用该组件
- 端到端 wall-clock 由 `/usr/bin/time` 写入各程序 `output.log` 末尾的 `[wall_clock][time_cmd] <seconds> s`（见 `runExpScripts/lib_wall_clock.sh`）。RQ1 出表**只**认这一行，缺则 `parse_rq_results.py --strict-wall-clock` 失败
- 所有推荐批处理脚本位于 `runExpScripts/`。在仓库根目录执行，例如：

```bash
./runExpScripts/run_repeated_tables.sh
```

**论文机器（Execution Environment）：** Ubuntu 20.04，128 GB 内存，两颗 8 核 Intel Xeon Silver 4215 @ 2.50 GHz（合计 16 物理核）。

**全局约定（与论文 Section 5 一致，复跑时不要改）：**

| 项 | 设置 |
| --- | --- |
| 循环抽象 | 一律 `--LA` |
| unwind `u` | 无循环程序 1，有循环程序 2（按程序写在参数文件中，不要全局写死） |
| tile 选取 `z` | `-p1`（每个相关并发流选 1 个 tile） |
| tile filter | AFS，参数 `d = 1`（`--tileFilter`；论文 RQ3 明确使用 AFS） |
| 重复次数 | 3 次，时间取 **median** |
| 多 task 程序 | 每次 run 内先对所有 task 求和，再跨 3 次取 median |
| 内存 | 对应 run 上的峰值 max，单位 MB |
| 时间 | 除非另注，均为 wall-clock 秒 |

**20 个程序列表**由 `runExpScripts/realworld18dirs.sh` 的 `TEST_DIRS` 定义，顺序必须与参数文件行一一对应：

`logger1`–`logger3`，`blink1`–`blink3`，`brake1`–`brake3`，`i2c_pca_isa_1`–`3`，`i8xx_tco_1`–`3`，`wdt_pci_1`–`3`，`Module1`，`Module2`。

**命名对照：**

| 论文名 | 切片主实验目录（RQ1/RQ3） | 无切片应力目录（RQ2） | LOC / #ISR |
| --- | --- | --- | --- |
| `module1` | `parallelExp/TestRealPro/.../Module1/` | `parallelExp/Tworealpro/svp_real_002/` | 971 / 3 |
| `module2` | `parallelExp/TestRealPro/.../Module2/` | `parallelExp/Tworealpro/svp_real_001/` | 2327 / 2 |

**脚本内数据集开关（复跑前必须核对）：**

| 脚本 | 当前仓库状态 | 完整复跑需要 |
| --- | --- | --- |
| `runExpScripts/run_repeated_tables.sh` | RQ1 一键入口：3 轮 NIC + para（默认 16 核），出 Table 4/5 | 论文 Table 4 的 1-core 列还需再跑 `PARA_1CORE_ONLY=1`；参数文件用 `u_c_l_sameTile.txt`，不要用 `u_c_l_value.txt` |
| `runExpScripts/run_realworldpro_parallel_verify.sh` | 被上一脚本调用；NIChecker 命令带 `--PPR`，para 不带 | 论文正文写两端都关闭 PPR；当前脚本如此，复跑不要手改，差异见文末对照 |
| `runExpScripts/run_svp_real_*_tiles.sh` | 6 档 tile，无 `--parallel-generator`，写到 `Tworealpro/svp_real_00X/TileSize_*` | 论文 Table 6 只要 3 档，且应对 `CoreEvaluation/` 并开并行生成 |
| `runExpScripts/run_diffCore_*.sh` | 写 `*_noparaGen/`，`--parallel-generator` 被注释，tile 4 档，`CORES_LIST=(1 16)` | Table 7 顺序列可用该目录；并行列应对非 `noparaGen` 树并打开 `--parallel-generator` |

---

## 1. RQ1：检测能力与端到端效率（对比 NIChecker）

**目的：** 在相同 verification bounds 下，para-NIChecker 是否保持 NIChecker 的 bug-finding 能力，并比较端到端时间、后端验证时间与内存。  
**论文表格：**

- Table 4（caption: End-to-end comparison between NIChecker and para-NIChecker on real-world programs under 1-core and 16-core settings）
- Table 5（caption: Phase-wise breakdown of instance generation time, verification time, verification peak memory, and whole-tool-chain peak memory）

论文 RQ1 口径：两端都开 slicing、都跑完全部实例（含 safe）；para 开 SSR + tile filter；RQ1 **顺序**生成实例（不开 `--parallel-generator`）；分别测 1 核与 16 核。

### 1.1 数据集

| 项 | 路径 | 源文件 |
| --- | --- | --- |
| NIChecker | `parallelExp/TestRealPro/Testrealpro_NIChecker/<name>/` | `main.c` + `mode.txt` |
| para-NIChecker | `parallelExp/TestRealPro/Testrealpro_para_NIChecker/<name>/` | 同上 |
| 每个 verification task | 该目录 `mode.txt` 的一行 | `(target variable, pattern)` |

20 个程序共 42 个 seeded atomicity violations（Table 3 的 `#Seed bugs` 之和）。多 bug 程序按 task 分别检测，再聚合到程序级。

### 1.2 参数文件（与 Table 4 的 `u / r / k / Tile size` 对齐）

- NIChecker：`parallelExp/TestRealPro/Testrealpro_NIChecker/u_r.txt`（每行 `unwind rounds`）
- para-NIChecker：**必须**用 `parallelExp/TestRealPro/Testrealpro_para_NIChecker/u_c_l_sameTile.txt`（每行 `unwind contexts tile_size`）
- **不要用**同目录下的旧文件 `u_c_l_value.txt`（tile 与 Table 4 不一致）

按 `TEST_DIRS` 顺序：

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
| i8xx_tco_2 / i8xx_tco_3 | 1 | 2 | 4 | 5 |
| wdt_pci_1 | 1 | 2 | 4 | 5 |
| wdt_pci_2 | 2 | 2 | 4 | 5 |
| wdt_pci_3 | 1 | 2 | 4 | 10 |
| Module1（论文 module1） | 2 | 1 | 3 | 50 |
| Module2（论文 module2） | 2 | 1 | 3 | 150 |

### 1.3 一键复跑（推荐）

使用：

`runExpScripts/run_repeated_tables.sh`

每轮（`run_one_repeat.sh`）顺序为：

```
clean（NIC 与 para 目录的 clean.sh）
  -> NIChecker（run_realworldpro_parallel_verify.sh，16 核不涉及）
  -> para-NIChecker（同上，--cores 16）
  -> count_instances.sh
  -> collect_repeat_snapshot.sh（parse_rq_results.py + SSR 指标 + extract）
  -> clean
```

实际调用的命令行（由 `run_realworldpro_parallel_verify.sh` 拼出，不要手改脚本）：

- NIChecker：`--input <main.c> --unwind <u> --rounds <r> --LA --SVP --Slice --PPR`
- para-NIChecker：`--input <main.c> --unwind <u> --LA --SVP --funcPartition -E parallel -p1 -l <tile> -A --contexts <k> --subScheduler --SSR --tileFilter --Slice --cores 16`

实例生成为顺序（不传 `--parallel-generator`）。

在仓库根目录：

```bash
conda activate py27
./runExpScripts/run_repeated_tables.sh
```

默认 `NUM_REPEATS=3`，`STRICT_WALL_CLOCK=1`，para 参数文件为 `u_c_l_sameTile.txt`。

论文 Table 4 还有 **1-core Time** 列。完整 16 核跑完后再补：

```bash
PARA_1CORE_ONLY=1 ./runExpScripts/run_repeated_tables.sh
INCLUDE_PARA_1CORE=1 SKIP_EXPERIMENTS=1 ./runExpScripts/run_repeated_tables.sh
```

| 参数 / 环境变量 | 含义 | 默认 |
| --- | --- | --- |
| `NUM_REPEATS` | 重复轮数 | `3` |
| `STRICT_WALL_CLOCK` | 缺 wall_clock 则解析失败 | `1` |
| `NIC_PARAM_FILE` | NIChecker 参数文件 | `Testrealpro_NIChecker/u_r.txt` |
| `PARA_PARAM_FILE` | para 参数文件 | `u_c_l_sameTile.txt` |
| `PARA_1CORE_ONLY=1` | 只给已有 `repeats/run_*` 补跑 `--cores 1` | 关 |
| `INCLUDE_PARA_1CORE=1` | Table 4 增加 1-core 列，并把 para Time 改名为 16-cores | 关 |
| `SKIP_EXPERIMENTS=1` | 只用已有 `run_*` 聚合出表 | 关 |
| `REFRESH_METRICS_ONLY=1` | 只重抽 `program_table_metrics.csv` 再出表 | 关 |

只跑一轮、不出 3 次 median 时，也可直接：

```bash
./runExpScripts/run_realworldpro_parallel_verify.sh NIChecker
./runExpScripts/run_realworldpro_parallel_verify.sh para-NIChecker
```

日志：各程序目录 `output.log`。解析与出表不要只跑 `parse_rq_results.py` 而跳过 `extract_program_table_metrics.py`，否则 RQ1 Time 为空。

### 1.4 静态列（不必每轮重跑）

Table 4 的 `#CS` / `#RCS` 不参与 3 次平均：

- `#CS`（切片前可见语句）：`parallelExp/TestRealPro/Testrealpro_NIChecker_noSlice/count_visible_stmt.sh` → `visible_stmt_avg.txt`
- `#RCS`（切片后）：`parallelExp/TestRealPro/Testrealpro_NIChecker/count_visible_stmt.sh` → `visible_stmt_avg.txt`

`#Seeded bugs`、`u`、`r`、`k`、Tile size、`#Vio` 取 `run_01` baseline。

### 1.5 生成 LaTeX 表

由 `run_repeated_tables.sh` 在聚合后自动调用。也可单独：

```bash
cd parallelExp/TestRealPro
python3 gen_latex_rq1.py \
  --program-metrics-csv repeats/aggregated/program_metrics_median.csv \
  --order-file Testrealpro_para_NIChecker/realworld18dirs.sh \
  --include-para-1core \
  --output repeats/final_tables/table_rq1_median.tex

python3 gen_latex_table5.py \
  --program-metrics-csv repeats/aggregated/program_metrics_median.csv \
  --order-file Testrealpro_para_NIChecker/realworld18dirs.sh \
  --output repeats/final_tables/table5_median.tex
```

| 论文表 | 脚本 | 输出（论文主结果用 median） |
| --- | --- | --- |
| Table 4 | `parallelExp/TestRealPro/gen_latex_rq1.py` | `repeats/final_tables/table_rq1_median.tex` |
| Table 5 | `parallelExp/TestRealPro/gen_latex_table5.py` | `repeats/final_tables/table5_median.tex` |

旧文件 `gen_latex_rq2.py` 仍作为兼容转发（可 `import` 或直接运行，行为与 `gen_latex_table5.py` 相同）；新复跑与文档一律用新文件名。默认输出由 `table_rq2.tex` 改为 `table5.tex`，一键脚本写出 `table5_{mean,median}.tex`。

论文报告 median；脚本同时写出 `*_mean.tex`，主表不要用 mean。  
`Speedup16c` = NIChecker 端到端时间 / para 16 核端到端时间。

产物目录：

```
parallelExp/TestRealPro/repeats/
  run_01/ … run_03/     parsed_results/, ssr_metrics/, program_table_metrics.csv, para_1core/
  aggregated/           program_metrics_{mean,median}.csv
  final_tables/         table_rq1_*.tex, table5_*.tex
```

---

## 2. RQ2：更重负载下的可扩展性

**目的：** 在关闭 slicing 的应力设置下，比较 para-NIChecker 与 NIChecker；观察 tile size、额外 CPU 核、以及并行实例生成的收益。  
**论文表格 / 图：**

- Table 6（caption: Stress performance under 16 available cores）
- Table 7（caption: Comparison of sequential and parallel instance generation time. Parallel generation uses 16 cores）
- Figure 8（caption: Expected bug-finding time varying over the number of cores）

论文 RQ2 口径：只用 `module1` / `module2` 各 1 个 seeded task；unwind 与 RQ1 相同（均为 2）；PPR 关闭；para 开 SSR + tile filter、16 核；**无切片**；**并行生成实例**；NIChecker 超时 12 小时；para 每个 instance 超时 1 小时。Table 6 的 para Total time 含生成 + 调度 + 并行验证，直到发现**第一个** unsafe instance。

### 2.1 数据集与论文 tile

| 论文程序 | 仓库目录 | Tile size（Table 6/7 / Figure 8） |
| --- | --- | --- |
| module1 | `parallelExp/Tworealpro/svp_real_002/` 与 `CoreEvaluation/svp_real_002/` | 25, 50, 200 |
| module2 | `parallelExp/Tworealpro/svp_real_001/` 与 `CoreEvaluation/svp_real_001/` | 40, 150, 300 |

共同参数：`--unwind 2 --contexts 3 --LA --SVP --funcPartition -E parallel -p1 -A --subScheduler --SSR --tileFilter`，**不要**加 `--Slice`。源文件为各目录下 `svp_real_00X.c` + `mode.txt`。

出表脚本认定的目录布局（`gen_latex_stress.py` / `table_compare_paraGen.py` / `answer_RQ2.py`）：

| 用途 | 路径 |
| --- | --- |
| Table 6 para、Table 7 并行生成 | `parallelExp/Tworealpro/CoreEvaluation/<prog>/<prog>_<tile>/Cores_16/output.log` |
| Table 7 顺序生成 | `.../CoreEvaluation/<prog>_noparaGen/<prog>_<tile>/Cores_16/output.log` |
| Figure 8 仿真输入 | `.../CoreEvaluation/<prog>/<prog>_<tile>/Cores_1/`（用 1 核测得的各 instance 时间做 Monte Carlo，不是真实 1–16 核实测） |

### 2.2 Table 6：NIChecker 无切片基线

```bash
conda activate py27
./runExpScripts/run_NIChecker_noSlice.sh
```

- 程序：`parallelExp/Tworealpro/svp_real_001/svp_real_001.c`、`.../svp_real_002/svp_real_002.c`
- 命令：`--unwind 2 --rounds 1 --LA --SVP --timelimit 3600`（无 `--Slice`）
- 日志：各程序目录 `output.log`

论文写 NIChecker 12 小时超时；当前脚本 `--timelimit` 为 **3600 秒**。`gen_latex_stress.py` **不会**自动填 Table 6 的 NIChecker 单元格，需从上述日志（或论文已报数字）手工补入：module1 跑完；module2 为 T.O.，启动约 24 分钟后内存超过 15 GB。

### 2.3 Table 6 / 7：para-NIChecker（并行生成 vs 顺序生成）

论文需要两套 16 核 para 日志，tile 各 3 档：

1. **并行生成**（Table 6 主结果 + Table 7 Parallel 列）：`--parallel-generator --generators 16 --cores 16`，写到 `CoreEvaluation/svp_real_00X/`
2. **顺序生成**（Table 7 Sequential 列）：不传 `--parallel-generator`，写到 `CoreEvaluation/svp_real_00X_noparaGen/`

当前仓库**没有**一条脚本同时满足「论文 3 档 tile + 写入 CoreEvaluation + 打开并行生成」。现有入口与论文需求的差异：

| 脚本 | 实际行为 | 与论文 Table 6/7 |
| --- | --- | --- |
| `runExpScripts/run_svp_real_001_tiles.sh` | module2；tile `1200 600 300 150 75 40`；无并行生成；写 `Tworealpro/svp_real_001/TileSize_*` | tile 为超集；目录不是 CoreEvaluation；未开并行生成 |
| `runExpScripts/run_svp_real_002_tiles.sh` | module1；tile `800 400 200 100 50 25`；同上 | 同上 |
| `runExpScripts/run_diffCore_001.sh` | module2，写 `svp_real_001_noparaGen/`；tile `1200 300 150 40`；`--parallel-generator` **已注释**；`CORES_LIST=(1 16)` | 顺序生成目录可用，但多一档 1200；并行生成未开 |
| `runExpScripts/run_diffCore_002.sh` | module1，写 `svp_real_002_noparaGen/`；tile `800 200 50 25`；同样注释并行生成 | 多一档 800 |

若只复用现有脚本：`run_diffCore_*.sh` 可覆盖 Table 7 的顺序列以及 Figure 8 所需的 `Cores_1`（但在 `*_noparaGen` 树下，且 tile 多一档）。Table 6/7 的并行列需要在对应 `nichecker.py` 调用上增加 `--parallel-generator --generators 16`，并把结果放到非 `noparaGen` 的 `CoreEvaluation/svp_real_00X/<prog>_<tile>/Cores_16/`。`run_diffCore_*.sh` 里这两行已写好但被注释，按论文复跑时应打开它们，并只保留论文 3 档 tile（不要改 `nichecker.py` 实现）。

para 命令骨架（与 `run_diffCore_*.sh` 一致）：

```text
--input <c> --unwind 2 --LA --SVP --funcPartition -E parallel -p1 -l <tile> -A
--contexts 3 --subScheduler --SSR --tileFilter --cores 16
# 并行生成时再加： --parallel-generator --generators 16
```

### 2.4 Figure 8：按核数的期望 bug-finding 时间

论文对每个 `c ∈ {1,…,16}` 用全部 instance 排列或 1000 次 Monte Carlo，估计并行调度下的期望发现时间；只计入后端验证时间。输入必须是 **Cores_1** 日志里各 instance 的验证时间。

出图 / 出表一键：

```bash
python3 parallelExp/Tworealpro/CoreEvaluation/answer_RQ2.py
```

默认步骤：`analyze`（读 `Cores_1`）→ `plot`（Figure 8）→ `latex`（读 `Cores_16` 写 Table 6 骨架）。

```bash
python3 parallelExp/Tworealpro/CoreEvaluation/answer_RQ2.py --steps analyze,plot,latex
python3 parallelExp/Tworealpro/CoreEvaluation/table_compare_paraGen.py
```

| 产物 | 路径 |
| --- | --- |
| Figure 8（module1） | `CoreEvaluation/bug_finding_time_curves_module1.png` |
| Figure 8（module2） | `CoreEvaluation/bug_finding_time_curves_module2.png` |
| Table 6 骨架 | `CoreEvaluation/table_stress.tex` |
| Table 7 | `CoreEvaluation/table_compare_paraGen.tex` |

`answer_RQ2.py` 图标题里写着 `contexts=1`；实际跑法与 Table 4 均为 `--contexts 3`。出图时不要把标题里的 `contexts=1` 当成真实实验参数。

另有 `gen_latex_stress_tilesize4.py` / `answer_RQ2_tilesize4.py`，tile 为 25/50/200/**800** 与 40/150/300/**1200**，**不是**论文 Table 6。

### 2.5 `#CS`（无切片）

Table 6 叙述里用到的可见语句数来自 RQ1 的 `#CS` 文件：`Testrealpro_NIChecker_noSlice/visible_stmt_avg.txt`（module1=1528，module2=2475，与 Table 4 一致）。

---

## 3. RQ3：SSR 与 tile filtering 的消融

**目的：** 比较无优化、仅 SSR、仅 tile filter、两者都开，对实例数与端到端时间的影响。  
**论文表格：** Table 8（caption: Cost-benefit analysis of SSR and tile filtering. All four configurations detect the same 42 seeded atomicity violations）

论文 RQ3 口径：与 RQ1 相同的 20 个切片程序、相同 task 与 `u/k/tile`；tile filter 用 AFS、`d=1`；四组都是**顺序生成** + **16 核**后端验证；时间含优化开销。

### 3.1 四组配置

由 `runExpScripts/run_optAblationExp.sh` 切换 `--SSR` / `--tileFilter`（其余选项与 RQ1 para 相同，含 `--Slice`、`--cores 16`，无 `--parallel-generator`）：

| 论文列 | 脚本 tag | `--SSR` | `--tileFilter` |
| --- | --- | --- | --- |
| None | `noOpt` | 否 | 否 |
| SSR | `SSRonly` | 是 | 否 |
| TF | `tileOnly` | 否 | 是 |
| SSR + TF | `bothOpt` | 是 | 是 |

`bothOpt` 等同 RQ1 的 para 模式。参数文件同样用 `u_c_l_sameTile.txt`。

### 3.2 一键复跑（推荐）

```bash
conda activate py27
./runExpScripts/run_repeated_ablation_tables.sh
```

默认 3 轮。每轮调用 `run_one_ablation_repeat.sh` → `run_optAblationExp.sh`（四组依次跑完并 snapshot）。

| 环境变量 | 含义 | 默认 |
| --- | --- | --- |
| `NUM_REPEATS` | 轮数 | `3` |
| `PARA_PARAM_FILE` | `unwind contexts l` | `u_c_l_sameTile.txt` |
| `PARA_CORES` | 后端核数 | `16` |
| `RUN_CONFIGS` | 逗号分隔子集，如 `noOpt,bothOpt` | 四组全跑 |
| `SKIP_EXPERIMENTS=1` | 只用已有 `ablation/repeats/run_*` 出表 | 关 |
| `STRICT_WALL_CLOCK` | 同 RQ1 | `1` |

只跑一轮（无 3 次 median）：

```bash
./runExpScripts/run_optAblationExp.sh
```

归档：

```
parallelExp/TestRealPro/ablation/repeats/
  run_01/noOpt|SSRonly|tileOnly|bothOpt/
  aggregated/
  final_tables/LatexTab_cost_benefit_{mean,median}.tex
```

### 3.3 生成 LaTeX 表

由 `run_repeated_ablation_tables.sh` 调用 `gen_latex_ablation.py`。论文主表用 median：

```bash
python3 parallelExp/TestRealPro/gen_latex_ablation.py \
  --aggregated-root parallelExp/TestRealPro/ablation/repeats/aggregated \
  --stat median \
  --repeats-dir parallelExp/TestRealPro/ablation/repeats \
  --order-file parallelExp/TestRealPro/Testrealpro_para_NIChecker/realworld18dirs.sh \
  --output parallelExp/TestRealPro/ablation/repeats/final_tables/LatexTab_cost_benefit_median.tex
```

Speedup 相对 None 列。论文合计：实例 7152 → 442（降 93.8%），时间 2023.5 s → 446.5 s（4.5X）。

---

## 4. 非论文主表（不要当作 Table 3–8）

下列内容仍在仓库中，**不对应**当前手稿主表，复跑论文时跳过。

| 脚本 / 目录 | 说明 |
| --- | --- |
| `parallelExp/remarks2.1/` | RaceBench 简单用例。论文 5.1 考虑过但未用作主评估 |
| `genLatexTab_SSRfilter.sh` | RQ1 流水线会附带生成 SSR/tile 削减表，不是论文 Table 8 |

更细的 RQ1 重复实验依赖见 `parallelExp/TestRealPro/docs/repeat_experiment_deps.md`。旧手工笔记见 `OldExpNote.md`。

---

## 5. 解析口径（RQ1 / RQ3）

`parallelExp/TestRealPro/parse_rq_results.py` 按 `program::target_var::pattern` 对齐 NIC 与 para：

- 端到端时间：只读 `[wall_clock][time_cmd]`，不做 gen+backend 回退
- Table 5 的 Generation / Verification 来自日志分阶段字段，不是 wall-clock 的拆分替代
- 内存：验证峰值与工具链总体峰值分开报（对应 Table 5 后两块）

单次解析示例：

```bash
python3 parallelExp/TestRealPro/parse_rq_results.py \
  --nic-root parallelExp/TestRealPro/Testrealpro_NIChecker \
  --para-root parallelExp/TestRealPro/Testrealpro_para_NIChecker \
  --out-dir parallelExp/TestRealPro/parsed_results \
  --strict-wall-clock
```

推荐仍走 `collect_repeat_snapshot.sh` / 消融 snapshot，以保证 `program_table_metrics.csv` 与 SSR 指标齐全。

---

## 6. 论文表格脚本对照

| 实验 | 论文表 / 图 | 生成脚本 | 输出 |
| --- | --- | --- | --- |
| 静态描述 | Table 3（20 个程序特征） | 无 | 手稿表格，不由本仓库生成 |
| RQ1 | Table 4 | `parallelExp/TestRealPro/gen_latex_rq1.py` | `repeats/final_tables/table_rq1_median.tex` |
| RQ1 | Table 5 | `parallelExp/TestRealPro/gen_latex_table5.py` | `repeats/final_tables/table5_median.tex` |
| RQ2 | Table 6 | `parallelExp/Tworealpro/CoreEvaluation/gen_latex_stress.py`（经 `answer_RQ2.py`） | `CoreEvaluation/table_stress.tex`（NIChecker 格需手工补） |
| RQ2 | Table 7 | `parallelExp/Tworealpro/CoreEvaluation/table_compare_paraGen.py` | `CoreEvaluation/table_compare_paraGen.tex` |
| RQ2 | Figure 8 | `plot_bug_finding_time.py`（经 `answer_RQ2.py`） | `bug_finding_time_curves_module{1,2}.png` |
| RQ3 | Table 8 | `parallelExp/TestRealPro/gen_latex_ablation.py` | `ablation/repeats/final_tables/LatexTab_cost_benefit_median.tex` |

命令汇总（均在对应实验跑完、且 wall_clock / CoreEvaluation 日志齐备之后；在仓库根目录）：

```bash
# RQ1 Table 4 + Table 5（已有 repeats/ 时）
INCLUDE_PARA_1CORE=1 SKIP_EXPERIMENTS=1 ./runExpScripts/run_repeated_tables.sh

# RQ2 Table 6 骨架 + Figure 8
python3 parallelExp/Tworealpro/CoreEvaluation/answer_RQ2.py

# RQ2 Table 7
python3 parallelExp/Tworealpro/CoreEvaluation/table_compare_paraGen.py

# RQ3 Table 8（已有 ablation/repeats/ 时）
SKIP_EXPERIMENTS=1 ./runExpScripts/run_repeated_ablation_tables.sh
```
