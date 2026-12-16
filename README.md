# Qlib A 股日频研究项目

统一入口见 [统一环境与数据工具中心](docs/统一环境与数据工具中心.md)。本地 Web、Trading 研究图与 RD 研究循环共用项目内的 Python 3.11 环境。

不同角色使用的模型、超时、重试和用量查询见 [模型配置与调用追踪](docs/模型配置与调用追踪.md)。

新增可选的 Deep Agents 调研入口，使用方法见 [深度调研与任务恢复](docs/深度调研与任务恢复.md)。

本项目使用 [Microsoft Qlib](https://github.com/microsoft/qlib) 做 A 股日频数据分析、因子研究和历史模拟回测。首版研究闭环为“数据 → 动量因子 → 目标持仓 → Qlib 回测 → 报告”，不连接银河证券，也不会下单。

三只 ETF 的 PyCharm 操作步骤、数据源和报告位置见 [ETF 本地研究使用手册](docs/ETF本地分析.md)。
在 Windows 上让 RD-Agent 提出三只 ETF 的价量假设、读取扣费回测并继续探索，或复现已知因子，见 [RD-Agent 部署与运行手册](docs/RD-Agent因子复现.md)。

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

因子由 `factors/factory.py` 按配置创建；数据适配器接收因子定义，读取其 Qlib 表达式。选股、目标权重、费用和回测器不随因子变化。当前可选 `momentum`、`low_volatility`、`upper_shadow_pressure`、`short_term_reversal` 和 `volume_weighted_reversal`，窗口由 `lookback_days` 指定。因子可以声明中间计算字段及完整历史要求，供通用数据查询、体检和调试导出使用。

当前已实现内容、验证结果和待办见[项目进度](docs/progress.md)；因子提出、修改、比较与研究决定见[因子挖掘](docs/因子挖掘.md)；个人学习状态与下一课见[学习进度](docs/learning_progress.md)；整体模块关系、数据流与开发顺序见[架构设计](docs/architecture.md)。

## Python 环境

使用 Conda 管理 Python 3.11 环境，在 PyCharm 中选择该环境的解释器。以下命令均在项目根目录运行；已有 `qutumn-qlib` 环境时，只需激活，不必重新创建：

```powershell
conda activate qutumn-qlib
python -m pip install -r requirements-qlib.txt
python -m pip install -e . --no-deps
```

新电脑首次配置时，先运行 `conda create -n qutumn-qlib python=3.11`，再执行以上命令。`python -m pip` 安装到当前激活的 Conda 环境，不需要安装 uv。已验证的基础版本为 NumPy 1.26.4 和 Pandas 2.2.3；新建环境可先安装 `python -m pip install "numpy==1.26.4" "pandas==2.2.3"`，再安装 Qlib。

若本机下载依赖需要代理，按本机代理地址设置，例如：

```powershell
$env:HTTPS_PROXY = 'http://127.0.0.1:7897'
$env:HTTP_PROXY = 'http://127.0.0.1:7897'
```

## 数据

ETF 日线与分钟线取数、字段和成交量单位、跨源核对、小时聚合及 Qlib 数据恢复步骤见[行情数据获取与处理](docs/行情数据获取与处理.md)。

默认研究配置使用[社区 A 股日频数据包 2026-12-14 版](https://github.com/chenditc/investment_data/releases/tag/2026-12-14)。新电脑可按版本下载 `qlib_bin.tar.gz`（约 549 MiB），放到项目下的 `qlib_data\archives\2026-12-14\qlib_bin.tar.gz`。压缩包和解压后的数据均被 Git 忽略。

运行校验和解压脚本，默认解压到项目根目录下的 `qlib_data\cn_data_2026-12-14`。

```powershell
.\setup_qlib_data.ps1
```

脚本从同一发布版本获取校验文件，核对压缩包大小和 SHA256 后才解压。它不会覆盖已有数据。若需要代理，可加 `-ProxyUrl` 并填写本机代理地址。若 PowerShell 阻止本地脚本，可用 `powershell -ExecutionPolicy Bypass -File .\setup_qlib_data.ps1`。

默认回测、普通因子比较和本地网页复用 `configs/research.toml` 的数据路径；因子示例也从该配置读取默认数据目录。已完成的专题研究仍以其配置和报告标明的旧版数据为准。若本地的旧版目录无法读取，需要使用对应版本的压缩包另行恢复再复现。

## 因子示例

```powershell
python .\qlib_factor_demo.py
```

默认显示 `SH600000` 在 2025 年一季度的收盘价、日收益率和相对 5 日均价的偏离。可用 `--symbol`、`--start`、`--end` 和 `--data-dir` 修改参数。例如：

```powershell
python .\qlib_factor_demo.py --symbol SH600519 --start 2024-01-01 --end 2024-12-31
```

数据包由社区维护。用于正式回测前，应检查复权、停牌、退市股票和历史成分股数据。

## 运行研究闭环

在项目根目录运行：

```powershell
python -m quantumn.workflows.research --config configs/research.toml
```

默认配置用沪深 300 历史成分股，计算 20 日动量，每月收盘后选择前 10 只，下一交易日模拟开盘成交。股票目标仓位合计 95%，其余为现金。2024 年前半年为研究段，下半年为检验段；这只是流程示例，未训练或调参。

每次运行会在 `outputs/` 下生成独立目录，包含 `report.md`、`summary.json`、逐日净值 `daily.csv`、原始评分 `scores.csv`、目标仓位 `targets.csv`、模拟成交 `trades.csv` 和每日持仓 `holdings.csv`。运行前还会生成 `data_health.md` 与完整异常明细 `data_health.csv`：检查股票开收盘价、逐日基准价格、决策日因子历史和有效候选数量，以及目标股票执行日价格。基准缺价、有效候选不足会停止回测；目标执行日缺价默认也停止。跨年研究可显式设置 `[execution] missing_price_policy = "skip_missing"`，缺价订单不成交并保留警告，持仓估值另行审计。报告记录数据发布日期、配置哈希、Qlib 版本和当前 Git 提交。参数在 `configs/research.toml` 修改。

## 量能加权上影线压力因子（v2）

这个候选因子只使用现有的开盘价、最高价、最低价、收盘价和成交量，计算“上影线比例 × 当天成交量 / 20 日均量”，取最近 5 日平均值的负数。分数越高表示这种压力越小。v2 使用连续的相对成交量，缩量时也保留权重，避免把不同的缩量水平统一压成零。运行示例：

```powershell
conda activate qutumn-qlib
python scripts/run_research.py --config configs/upper_shadow_pressure.toml
```

默认需要连续 24 个交易日的有效行情；缺失、零成交量和不一致的价格范围会排除对应候选。新增的 `factor_values.csv` 保留决策日输入、中间计算值及排除标记，网页可在有此文件的结果中显示“计算过程”。公式、可复用工具及 PyCharm 逐步调试见[因子使用与调试](docs/upper_shadow_pressure.md)。

零分表示没有检测到上影线压力，不代表有上涨信号。旧版 v1 的 2024 年示例有 9 次选股出现入选边界同分；v2 结果使用新的运行目录并在 `summary.json` 的 `metadata.factor_spec.version` 标记为 `2`。同分仍会由数据体检提示。新旧实测结果和剩余限制见[因子使用与调试](docs/upper_shadow_pressure.md)。

### 检测评分是否预测后续收益

可复用保存的研究评分，检测下一交易日开盘进入、持有 1 / 5 / 20 个交易日后的排名相关性及分组收益：

```powershell
python scripts/evaluate_factor.py --run-dir outputs/csi300_upper_shadow_pressure_v2_5_20260928T082141Z_6259e722
```

`--run-dir` 换成要检测的本机研究输出目录即可；无需重跑原回测。检测报告保留未来缺价原因、同分规则及样本数量。当前 v2 的 2024 年 5 日和 20 日结果没有显示稳定的预测排序；工具说明和结果见[因子预测作用检测](docs/factor_evaluation.md)。

## 比较三种评分方案

在项目根目录运行：

```powershell
python -m quantumn.workflows.compare --config configs/compare.toml
```

`configs/compare.toml` 定义 20 日动量、60 日动量和 20 日低波动三个方案；其他参数继承 `configs/research.toml`。每个方案保留完整的单次研究输出，另在 `outputs/factor_comparison_2024_*/` 写入 `comparison.md`、`comparison.csv` 和 `comparison.json`。2024 年结果已被看过，本次比较只作探索，不能称为未见过的最终检验。低波动评分为过去 20 个日收益率的标准差取负值；要求 20 个收益率都有效。

### 固定动量和低波动基线

`configs/compare_baselines.toml` 只运行既有 20 日动量和 20 日低波动，生成评分后可分别用 `scripts/evaluate_factor.py` 检测未来收益：

```powershell
python -m quantumn.workflows.compare --config configs/compare_baselines.toml
```

2026-09-29 的本机检测已完成：2024 年低波动的平均 20 日 Rank IC 为 +0.1738，动量为 +0.0157；共同候选样本复核结论一致。低波动进入多年份研究候选，尚未证明未来有效。完整结果、前后段差异、数据覆盖和复现方法见[基线检测](docs/factor_baselines_2024.md)。

## 本地网页实验台

网页提供因子实验台和 [ETF 研究工作台](http://127.0.0.1:8765/etf)。ETF 页面可选标的、日期和数据源，运行日报、深度归因、数据检查、观点复盘、策略对照及季报提取，也可查看和下载历史报告。启动方式与操作示例见 [ETF 本地研究使用手册](docs/ETF本地分析.md)。

激活 Conda 环境后，在项目根目录安装网页依赖并启动：

```powershell
python -m pip install -e ".[web]"
python -m quantumn.web.app
```

浏览器打开 **http://127.0.0.1:8765/**。服务只监听本机地址。页面可选起止日、研究与检验分界、2–8 个因子和窗口组合，后台顺序运行并显示进度。可打开已有比较，查看净值与回撤曲线、收益/基准/回撤/换手/费用、数据警告，以及评分、目标持仓、成交、每日持仓和账户数据的分页预览与 CSV 下载。网页从 `factors/factory.py` 读取可用因子；目前包括价格动量、低波动、量能加权上影线压力、普通短期反转和量价冲击反转，每类可选 2–252 个交易日窗口。切换因子会填入默认窗口；两个反转和上影线压力默认为 5 日，量价反转与上影线的成交量参照固定为 20 日。结果保存了中间值时，可查看“计算过程”。每次网页运行保留单次研究文件，并生成一个 `outputs/web_compare_*/` 比较目录。跨年固定假设研究的完整图表保存在独立 `report.html` 中。

## 固定反转因子的跨年研究

`configs/reversal_study.toml` 比较量价反转、普通反转和低波动：每日共同候选、未来 1/5/20 日标签、每 5 个交易日调仓。2018—2024 研究结束并锁定结论之后运行 2025 预留检验，自动生成中文图表、HTML、Markdown 和数据 CSV。方法与可复用模块见[研究说明](docs/reversal_study.md)。入口是 `scripts/run_factor_study.py`，继续使用 Conda；本轮结果由 Codex 直接运行并汇报。

隔夜自然月研究已通过独立入口`scripts/run_overnight_study.py`实际完成2018—2025预测检测，配置为`configs/overnight_study.toml`。自然月边界、收益拆分、完整历史、控制项与报告分开；隔夜分有部分排序信息，固定剔除最弱20%的方案未通过筛选，暂不推进该方案回测。具体结果、模块和Debug入口见[隔夜正式研究](docs/overnight_study.md)，它尚未注册到网页因子菜单。

限定候选的市场调整强势研究入口为`scripts/run_relative_strength_study.py`，配置`configs/relative_strength_study.toml`。已完成3候选/3对照开发与锁定后的首次2026检查，复合评分保留为研究线索，未通过全部风险条件；没有把它注册成网页可交易因子。方法、计算组件、真实结果和验证范围见[平稳相对强势研究](docs/relative_strength_study.md)。

后续候选可参考已完成的[沪深300统一基准](docs/common_benchmark.md)：同池等权、20日低波动、稳定强势和指数在相同日期比较；执行入口`scripts/run_common_benchmark.py`，图表与逐年费用已保存。

页面不会请求任意 Qlib 公式；新增因子需先写入因子模块并在工厂登记。运行中的任务按顺序排队，关闭网页后服务继续运行；关闭服务后任务进度状态会清空，已经完成的报告仍在 `outputs/`。研究与检验日期可以自由选择，但若曾用某段结果挑选因子或参数，该段就不能再当作未见过的最终检验。

```powershell
python -m unittest discover -s tests -v
```

费用、涨跌停阈值和模拟成交均为研究假设；Qlib 数据中的价格、数量可能经过复权处理，`trades.csv` 的数量不是券商可直接下单的股数。接入真实账户前需要用未复权行情、实际交易规则和银河证券接口重新核对。
