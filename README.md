# Qlib A 股日频研究项目

本项目使用 [Microsoft Qlib](https://github.com/microsoft/qlib) 做 A 股日频数据分析、因子研究和历史模拟回测。首版研究闭环为“数据 → 动量因子 → 目标持仓 → Qlib 回测 → 报告”，不连接银河证券，也不会下单。

## 项目目录

```text
configs/                 策略和运行参数
src/quantumn/data/       数据导入与校验
src/quantumn/factors/    因子计算与评估
src/quantumn/models/     模型训练与预测
src/quantumn/strategies/ 选股规则
src/quantumn/portfolio/  组合构建与调仓
src/quantumn/backtest/   历史回测与统计
src/quantumn/risk/       风控规则
src/quantumn/execution/  模拟交易与券商执行
src/quantumn/workflows/  每日任务流程
scripts/                 命令行入口
notebooks/               研究笔记
tests/                   核心逻辑验证
qlib_data/               本地行情数据，不提交 Git
outputs/                 模型、报告和日志，不提交 Git
```

`data/`、`factors/`、`strategies/`、`portfolio/`、`risk/`、`backtest/` 和 `workflows/` 已包含首版流程；`models/` 与 `execution/` 暂为后续扩展预留。

当前已实现内容、验证结果和待办见[项目进度](docs/progress.md)；个人学习状态与下一课见[学习进度](docs/learning_progress.md)；整体模块关系、数据流与开发顺序见[架构设计](docs/architecture.md)。

## Python 环境

使用 Python 3.11，在当前项目目录创建虚拟环境；也可以选用本机已有的兼容环境。在 PyCharm 中选择对应的解释器。以下命令均在项目根目录运行：

```powershell
py -3.11 -m venv .venv
uv pip install --python .venv\Scripts\python.exe -r requirements-qlib.txt
uv pip install --python .venv\Scripts\python.exe -e . --no-deps
```

若本机下载依赖需要代理，按本机代理地址设置，例如：

```powershell
$env:HTTPS_PROXY = 'http://127.0.0.1:7897'
$env:HTTP_PROXY = 'http://127.0.0.1:7897'
```

## 数据

Qlib 官方预制数据暂时停用。本项目使用[社区 A 股日频数据包](https://github.com/chenditc/investment_data/releases/tag/2026-09-23)，固定为 `2026-09-23` 发布版。下载 `qlib_bin.tar.gz`（约 540 MiB）放在项目根目录。压缩包和解压后的数据均被 Git 忽略。

运行校验和解压脚本，默认解压到项目根目录下的 `qlib_data\cn_data`：

```powershell
.\setup_qlib_data.ps1
```

脚本从同一发布版本获取校验文件，核对压缩包大小和 SHA256 后才解压。它不会覆盖已有数据。若需要代理，可加 `-ProxyUrl` 并填写本机代理地址。若 PowerShell 阻止本地脚本，可用 `powershell -ExecutionPolicy Bypass -File .\setup_qlib_data.ps1`。

## 因子示例

```powershell
.\.venv\Scripts\python.exe .\qlib_factor_demo.py
```

默认显示 `SH600000` 在 2025 年一季度的收盘价、日收益率和相对 5 日均价的偏离。可用 `--symbol`、`--start`、`--end` 和 `--data-dir` 修改参数。例如：

```powershell
.\.venv\Scripts\python.exe .\qlib_factor_demo.py --symbol SH600519 --start 2024-01-01 --end 2024-12-31
```

数据包由社区维护。用于正式回测前，应检查复权、停牌、退市股票和历史成分股数据。

## 运行研究闭环

在项目根目录运行：

```powershell
.\.venv\Scripts\python.exe -m quantumn.workflows.research --config configs/research.toml
```

默认配置用沪深 300 历史成分股，计算 20 日动量，每月收盘后选择前 10 只，下一交易日模拟开盘成交。股票目标仓位合计 95%，其余为现金。2024 年前半年为研究段，下半年为检验段；这只是流程示例，未训练或调参。

每次运行会在 `outputs/` 下生成独立目录，包含 `report.md`、`summary.json`、逐日净值 `daily.csv`、原始评分 `scores.csv`、目标仓位 `targets.csv`、模拟成交 `trades.csv` 和每日持仓 `holdings.csv`。报告记录数据发布日期、配置哈希、Qlib 版本和当前 Git 提交。参数在 `configs/research.toml` 修改。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

费用、涨跌停阈值和模拟成交均为研究假设；Qlib 数据中的价格、数量可能经过复权处理，`trades.csv` 的数量不是券商可直接下单的股数。接入真实账户前需要用未复权行情、实际交易规则和银河证券接口重新核对。
