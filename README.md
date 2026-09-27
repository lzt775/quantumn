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

因子由 `factors/factory.py` 按配置创建；数据适配器接收因子定义，读取其 Qlib 表达式。选股、目标权重、费用和回测器不随因子变化。当前可选 `momentum` 和 `low_volatility`，窗口由 `lookback_days` 指定。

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

每次运行会在 `outputs/` 下生成独立目录，包含 `report.md`、`summary.json`、逐日净值 `daily.csv`、原始评分 `scores.csv`、目标仓位 `targets.csv`、模拟成交 `trades.csv` 和每日持仓 `holdings.csv`。运行前还会生成 `data_health.md` 与完整异常明细 `data_health.csv`：检查股票开收盘价、逐日基准价格、决策日因子历史和有效候选数量，以及目标股票执行日价格。基准缺价、有效候选不足或目标股票执行日缺价时会停止回测，体检文件仍保留在该次输出目录；其他异常写入报告供核对。报告记录数据发布日期、配置哈希、Qlib 版本和当前 Git 提交。参数在 `configs/research.toml` 修改。

## 比较三种评分方案

在项目根目录运行：

```powershell
.\.venv\Scripts\python.exe -m quantumn.workflows.compare --config configs/compare.toml
```

`configs/compare.toml` 定义 20 日动量、60 日动量和 20 日低波动三个方案；其他参数继承 `configs/research.toml`。每个方案保留完整的单次研究输出，另在 `outputs/factor_comparison_2024_*/` 写入 `comparison.md`、`comparison.csv` 和 `comparison.json`。2024 年结果已被看过，本次比较只作探索，不能称为未见过的最终检验。低波动评分为过去 20 个日收益率的标准差取负值；要求 20 个收益率都有效。

## 本地网页实验台

在项目根目录安装网页依赖并启动：

```powershell
uv pip install --python .venv\Scripts\python.exe -e ".[web]"
.\.venv\Scripts\python.exe -m quantumn.web.app
```

浏览器打开 **http://127.0.0.1:8765/**。服务只监听本机地址。页面可选起止日、研究与检验分界、2–8 个因子和窗口组合，后台顺序运行并显示进度。可打开已有比较，查看净值与回撤曲线、收益/基准/回撤/换手/费用、数据警告，以及评分、目标持仓、成交、每日持仓和账户数据的分页预览与 CSV 下载。网页从 `factors/factory.py` 读取可用因子；目前有价格动量和低波动两类，每类可选 2–252 个交易日窗口。每次网页运行会保留原有单次研究文件，并生成一个 `outputs/web_compare_*/` 比较目录。

页面不会请求任意 Qlib 公式；新增因子需先写入因子模块并在工厂登记。运行中的任务按顺序排队，关闭网页后服务继续运行；关闭服务后任务进度状态会清空，已经完成的报告仍在 `outputs/`。研究与检验日期可以自由选择，但若曾用某段结果挑选因子或参数，该段就不能再当作未见过的最终检验。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

费用、涨跌停阈值和模拟成交均为研究假设；Qlib 数据中的价格、数量可能经过复权处理，`trades.csv` 的数量不是券商可直接下单的股数。接入真实账户前需要用未复权行情、实际交易规则和银河证券接口重新核对。
