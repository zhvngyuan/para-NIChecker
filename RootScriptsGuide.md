> **Note (English):** This is a Chinese reference guide for the original root-level experiment scripts. Those scripts and the `parallelExp/` data they operate on are **not** included in this public snapshot; the document is kept for provenance only.

# Root Directory `.sh` Scripts Guide

本文档汇总项目根目录下各 `.sh` 脚本的主要用途，便于快速定位实验入口与辅助脚本。

## 实验脚本

### Benchmark 批跑脚本（remarks2.1）

- `run_benchmark_basic.sh`：批量运行 remarks2.1 基准（基础配置，主要参数为 `--SVP`）。
- `run_benchmark_LA.sh`：批量运行 remarks2.1 基准（启用 `--LA`）。
- `run_benchmark_LA_PPR.sh`：批量运行 remarks2.1 基准（启用 `--LA --PPR`）。
- `run_benchmark_LA_Slicing.sh`：批量运行 remarks2.1 基准（启用 `--LA --Slice`）。
- `run_benchmark_LA_Slicing_PPR.sh`：批量运行 remarks2.1 基准（启用 `--LA --Slice --PPR`）。

### Realworld/TestRealPro 实验主流程

- `run_realworldpro_customized.sh`：按参数文件逐任务运行 realworld 任务；可根据任务复杂度触发 `--seq-only` 并生成 `swarmFileList.txt`。

### 实验辅助脚本（清理与目录列表配置）

- `clean.sh`：删除当前目录及子目录下 `slice_*.log` 日志文件。
- `benchmarkdirs.sh`：定义 remarks2.1 批跑使用的 `BENCHMARK_DIRS`（`svp_simple_*`）。
- `realworld18dirs.sh`：定义 realworld 主实验的 `TEST_DIRS`（含 logger/blink/brake/i2c/i8xx/wdt/Module）。
- `realworld18dirs_question.sh`：定义一组缩减版 `TEST_DIRS`（用于小规模验证/抽样测试）。

## 使用提示

- 多数脚本包含硬编码的 Linux 绝对路径（如 `/home/dell/...`），迁移环境前建议先统一检查路径变量。
- 部分脚本依赖在项目根目录执行（会 `source` 根目录列表文件或调用 `./nichecker.py`）。
