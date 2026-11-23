# RD-Agent 三只 ETF 自主探索与因子复现 · Windows 使用手册

## 在网页一键研究

官方联合模式的进程调用顺序、每轮 Agent 分工、编码修正循环和 Debug 入口见[官方联合研究调度图](官方联合研究调度图.md)。

在 Quantumn 项目根目录用网页服务的 Python 环境运行 `python -m quantumn.web.app`，然后打开 [RD 实验室](http://127.0.0.1:8765/rd)。点击「开始实验」后，后台会按所选任务调用服务。

| 页面选择 | 谁提策略 | 谁运行实验 |
| --- | --- | --- |
| 官方因子与模型研究 → 联合探索（网页默认） | TradingAgents-CN 研究经理在启动时读入 Quantumn 的训练期基准摘要，提出一次可检验的假设。官方 RD 提案器可以采用、改写或另选假设。 | RD 生成代码，Qlib 使用 Quantumn 准备的行情训练、回测，官方循环给出实验反馈。 |
| 官方因子与模型研究 → RD 独立探索 | 由 RD 自主提出假设。 | 使用同一官方循环和数据，便于对照。 |
| 三只 ETF 策略探索 → 联合探索 | TradingAgents-CN 先提假设，RD 决定如何使用并登记公式。 | Quantumn 的 ETF 模拟器计算结果。勾选风险复核会在后段验证结束后再调用 TradingAgents-CN。 |
| 三只 ETF 策略探索 → RD 独立探索 | RD 自己提出假设和公式。 | 使用同一套 ETF 模拟器，可单独开启回测后风险复核。 |

以上模式均用于历史研究。完整因子实验的编号、指标和模型分支的验证范围见[项目进度](progress.md)。

网页「RD 实验室」默认打开「官方因子与模型研究 · fin_quant」。选轮数，可填写研究问题。网页启动独立进程，直接使用相邻 RD-Agent 仓库的 `QuantRDLoop`、`QUANT_PROP_SETTING` 和官方默认基础因子。提案、因子或模型编码、Qlib 运行与反馈均由该循环执行。问题通过官方研究计划的 `user_instruction` 传入。结果区显示每个实验的假设、原始指标和反馈。运行记录保存在 `outputs/rdagent_fin_quant/<编号>/`，其中 `trace/` 用于官方日志查看器，`workspaces/` 存放实验工作区。

Windows 入口读取 `configs/research.toml` 中的数据目录和版本，使用本机 Qlib 解释器生成官方所需的全量、调试两份 HDF5。首次生成的文件位于 `outputs/rdagent_inputs/`，同一行情版本后续复用，实验工作区与该目录应放在同一卷。官方训练、验证和测试区间来自 RD-Agent 自身配置。模型优先使用 RD-Agent 的 `.env`。三只 ETF 的独立研究继续使用 ETF 日线。

官方联合探索会额外调用一次 TradingAgents-CN 的 A 股研究经理。Quantumn 从配置中的基准读取训练期有效收盘，提供有效记录数和最近最多 20 个收盘间隔的收益。经理看到研究问题、可用字段和训练期摘要，验证及测试数据留给后续实验。原始提案随研究问题进入 RD 官方计划的 `user_instruction`。在运行目录的 `run.json` 中，`research_context` 是给经理的输入，`partner_proposal` 是经理的回复，`experiments` 是 RD 实际执行并记录的实验。若提案调用失败，页面显示中断阶段。

网页依赖相邻 RD-Agent 仓库中的 Windows 适配。RD 解释器需要 `tables pandarallel pyarrow`，Qlib 解释器需要 `pyqlib lightgbm tables pyarrow torch`。本地执行器用 Git for Windows 自带的 Bash 运行官方命令。可设置 `RD_AGENT_ROOT`、`RD_AGENT_PYTHON`、`RD_QLIB_PYTHON` 和 `RD_GIT_BASH` 指定非默认路径。网页默认使用 `qutumn-qlib` 执行 Qlib 实验，`rdagent-etf` 调用模型和调度研究。联合探索还需要 TradingAgents-CN 仓库中的 `cli/local_etf_research.py` 支持 `suggest_quant_research`，以及该项目的模型配置。可用 `TRADINGAGENTS_CN_ROOT` 和 `ETF_RESEARCH_PYTHON` 指定仓库和解释器。

本机 Qlib 环境使用 NumPy 1.26，Parquet 读写已配套安装 `pyarrow==19.0.1`。两个环境都需要能实际导入 PyTables。各实验在自己的工作区记录 MLflow 指标。复用 TradingAgents-CN 的聊天网关时，未指定 `EMBEDDING_MODEL` 会使用本地字符片段哈希计算知识记录的文本相似度；可在 RD-Agent 的 `.env` 中指定网关支持的向量模型以使用语义检索。该设置仅影响研发知识检索，不参与股票因子计算。

如果页面在「准备本地 Qlib 数据」阶段提示 PyTables 无法加载，PyTables 在 pip 中的包名是 `tables`。在项目根目录运行以下命令，分别为写行情的解释器和读行情的 RD 解释器安装依赖。重新提交时，完整的行情缓存可以复用。行情导出子进程失败时，可在该次运行目录的 `qlib_prepare.log` 查看原始错误。

```powershell
& D:\miniconda3\envs\qutumn-qlib\python.exe -m pip install -r requirements-qlib.txt
& D:\miniconda3\envs\rdagent-etf\python.exe -m pip install tables pyarrow pandarallel
```

选择「三只 ETF 策略探索」，填写问题并点击「开始实验」。默认探索一轮，可选最多三轮。开发期截至 2026-09-16，后段截至 2026-11-17。结果区按阶段列出基线与候选的扣费收益、回撤、费用，保留公式、评审、曲线及报告下载。选择「离线公式回放」可免费逐行校验固定因子与边界样本。

默认选择「联合探索」。每轮先由 TradingAgents-CN 研究整合员提出可检验的假设，输入包括截至开发期末的三只 ETF 价量摘要、可用变量，以及前几轮的开发期结果。摘要使用最近 20 个交易日的拆分调整涨幅、最大单日收益、上涨天数和平均成交额。原始建议及其输入保存在 `round-N/trading_idea.json`。RD 可以采纳、修改或另提策略，决定和理由随公式写入计划，页面及报告中可以对照阅读。每轮联合提案额外调用一次 TradingAgents-CN 模型。

选择「RD 独立探索」可由 RD 自己提出策略和公式，命令行参数为 `--strategy-mode independent`。两种方式都用 quantumn 的同一个 ETF 模拟器回测。两者均可单独勾选「追加回测后风险复核」（`--trading-review`），冻结开发期选择并完成后段验证后，再调用一次 TradingAgents-CN，结果写入 `trading_review.json`。复核失败时仍可打开已生成的回测。

三个仓库应使用包含以上入口的版本，位于同一父目录。网页使用自身的 quantumn 解释器回测，默认从同级环境找 `rdagent-etf` 和 `tradingagents-cn`，也可用 `RD_AGENT_PYTHON`、`ETF_RESEARCH_PYTHON` 指定解释器。模型设置沿用 TradingAgents-CN 的本地 `.env`。

## 在本机用公开行情重建

在 `E:\quantumn` 打开 PowerShell。第一步从上交所取三只 ETF 上市以来截至 2026-11-20 的不复权日线及人民币成交额，原始响应、下载时间和 SHA-256 保存在 `outputs/etf_rebuilt/2026-11-20/`。重复运行会校验已有 CSV。仓库内的已验证公式可直接离线回放。

```powershell
& E:\Miniconda3\envs\qutumn-qlib\python.exe scripts\rebuild_etf_inputs.py
& E:\Miniconda3\envs\rdagent-etf\python.exe scripts\rdagent_etf_parity.py --replay configs\etf_close_location_5.txt --as-of 2026-11-20
& E:\Miniconda3\envs\rdagent-etf\python.exe scripts\explore_etf.py --rounds 1
& E:\Miniconda3\envs\qutumn-qlib\python.exe scripts\rebuild_etf_plans.py
```

第三步使用模型网关。已有候选可改传 `--registered <计划路径>` 复算。原历史模拟器可用时仍走原入口；使用交易所重建数据时，回测会独立核算现金与成交，并对照原文档中 367 个交易日、345 笔成交、97.29% 累计净收益和 35.49% 最大回撤。最后一步生成 11 月 19、20 日的三个模拟账户，网页「策略与观点对照」将它们标为「历史重建」。历史重建只作回看，原机冻结时间和原始订单留档仍以交接包为准。

## 让 Agent 自己提出和检验假设

在本机 PowerShell 运行以下命令，控制台会询问研究问题，回车采用“同样近 20 日上涨约 8%，渐涨与跳涨该如何分配机动仓”。也可以用 `--question "你的问题"` 直接指定。PyCharm 可从 `qutumn` 新建 Python 配置，脚本选 `scripts/explore_etf.py`，解释器选 `rdagent-etf`，工作目录选项目根目录。

```powershell
cd E:\qutumn
& D:\miniconda3\envs\rdagent-etf\python.exe scripts\explore_etf.py
```

1. **提案。** fork 中的 `rdagent/app/qlib_rd_loop/etf_explore.py` 使用 RD-Agent 的假设生成器和模型网关提出可计算的减仓条件。每轮先把假设、理由、公式写入 `round-N/plan.json`，再启动模拟。最多 3 个候选，`--rounds 1` 可以只跑一轮。
2. **开发期反馈。** 回测由 `qutumn-qlib` 解释器运行，读取截至 2026-09-16 的共同交易日，核对归档日频基线的逐日账户、目标份额和模拟成交。评审根据扣费收益、最大回撤、分 ETF 盈亏、换手、费用与最差月份，选择、弃权或要求下一轮探索。新一轮能看到已完成的开发期结果。每轮通常调用 RD 两次。登记前使用合成数据检查公式语法与返回类型。提案格式或语法有误可纠正一次，评审格式有误也可纠正一次，三轮最多调用 RD 12 次。可选的 TradingAgents-CN 防御情景分析师在后段验证完成后另调用一次。
3. **历史后段检查。** 完成提案后，先冻结开发期选择，再对全部登记公式计算截至 2026-11-17 的后段。该段结果仅供人工检查。这段历史在其他研究中用过，独立前瞻效果还需新行情验证。历史实验首日按原模拟器等权建仓；后段延续各自期初的现金和份额。
4. **看产物。** 在打印的 `outputs/rdagent_exploration/<运行编号>/` 先开 `报告.md`，再看 `validation/comparison.png` 的全程净值、回撤与分界线。各阶段的 `metrics.json`、`*_account.csv`、`*_orders.csv`、`*_targets.csv` 给出逐基金指标与账本。缺乏触发或低于基线的候选同样记录。

**本轮的可探索范围。** 走日频分配规则，每只 ETF 的 10% 目标底仓、5 个百分点调仓门槛、次日开盘及费用均沿用历史基线。把“约 8%”明确为近 20 日拆分调整收益在 6%–10% 之间；命中候选条件时，相对原目标减少一半机动仓并留现金。可以用 `--gain-low` 和 `--gain-high` 事先修改区间，以小数表示。Agent 可组合日收益、人民币成交额、滞后及向后滚动统计量。公式不支持的运算记录为失败；模型提出的文字假设与实际公式需对照阅读。

**复算已登记的方案。** 使用 `--registered <原目录>\plan.json` 将原来的公式、收益区间、开发与检验分界交给模拟器，再调用模型做一次开发期评审。该模式不产生新公式；重新评审可能改变文字结论或选择。旧的 `--replay` 是下文五日已知因子对账的离线入口。

**部署。** 下文的 Windows 两个仓库及模型网关配置同样适用。自主探索另需现有 `qutumn-qlib` 环境和完整历史模拟器归档。在新机器恢复整个 `outputs/01a0d206-1797-72e3-a158-b2dea8197a7e/etf_core_cash_20261118/`，包括 `simulate.py`、`frequency/`、`history/`、`breadth/`、`allocation_signals/` 和它们的依赖文件。将 qutumn 安装在回测解释器中。解释器安装在其他位置时可指定 `--simulator-python`。此探索流程通过独立子进程调用模拟器，无需启动 WSL、Docker 服务或网页。

## 已知五日因子复现

从 `qutumn` 启动，在 Windows 的独立 Conda 环境中调用相邻 `RD-Agent` 仓库的 `FactorMultiProcessEvolvingStrategy.implement_one_task`。它接收因子定义和允许的运算，向现有 ETF 模型网关请求一个表达式。逐日计算与核对由本项目完成。此入口只研究已登记的“近五日成交额加权收盘位置”，模拟账户继续使用原策略。

## 先确认自己要运行哪一项

| 目的 | 启动方式 | 模型调用 |
|---|---|---|
| 验证这台电脑能重现已通过的结果 | 用下文的 `--replay` 命令读取已有表达式 | 0 次 |
| 让 RD-Agent 根据定义重新写公式 | 用 `--as-of` 指定行情截止日 | 正常生成 1 次 |
| 把错误的日期和数值交给 RD-Agent 再试 | 对 `status=mismatch` 的运行目录使用 `--retry-from` | 正常纠错 1 次 |

## 本机部署与换机

| 位置 | 用途 |
|---|---|
| `E:\RD-Agent` | 你的 fork 工作目录。改上游因子生成器时打开这里。当前 `origin` 指向 `lzt775/RD-Agent`，`upstream` 指向 `microsoft/RD-Agent` |
| `E:\qutumn` | 研究入口、行情读取、参考因子、差异表和运行记录。改实验口径或数据输入时打开这里 |
| `E:\TradingAgents-CN\.env` | 真实模型请求复用该文件里的网关设置。也可用下文列出的同名环境变量 |
| `D:\miniconda3\envs\rdagent-etf\python.exe` | 本实验专用解释器。上述三个项目目录无需同时启动服务 |

本机已经完成部署，直接跳到“实际运行顺序”。**新机器上**，先还原含 [研究入口](../scripts/rdagent_etf_parity.py) 的 `qutumn` 工作副本。首次克隆 RD-Agent 时使用自己的 fork，并登记官方远端：

```powershell
git clone https://github.com/lzt775/RD-Agent.git E:\RD-Agent
git -C E:\RD-Agent remote add upstream https://github.com/microsoft/RD-Agent.git
git -C E:\RD-Agent remote -v
git -C E:\RD-Agent rev-parse HEAD
```

本次验证的 RD-Agent 提交为 `484776c211e4fbbeef03e0ec00d6bbee7362a4f4`。解释器和依赖的安装命令见本文末尾。运行脚本会直接加载这个工作副本中的因子生成器，之后修改 fork 的源码，下次启动即可使用。

**行情需要单独恢复。** `qutumn` 的 Git 忽略了 `outputs/` 下的研究数据。换机复现 11 月 20 日这次实验时，按原相对路径复制以下内容：

- `outputs/01a0d206-1797-72e3-a158-b2dea8197a7e/etf_core_cash_20261118/` 下的 `history/`、`intraday/` 和 `allocation_signals/close_signal/price_audit.csv`，分别提供历史日线、11 月 18 日快照和拆分核对记录。
- `outputs/etf_forward_v1/sessions/` 中 2026-11-19、2026-11-20 的 JSON 快照，用于续接两个收盘日。
- 要回放已通过的公式，复制 `outputs/rdagent_etf/20261120T090239482124Z/`。保留同目录的 `run.json`，脚本才能继承截止日并核对输入摘要。要重做首次失败后的纠错，再复制 `20261120T090131652728Z/`。

## 实际运行顺序

以下是 2026-11-20 在 PowerShell 执行的三个步骤。命令里的时间戳指向当时的记录。以后新跑时，用控制台最后打印的新目录替换。模型每次重新生成的公式可能不同，首轮已经通过即可直接回放。

```powershell
cd E:\qutumn
& D:\miniconda3\envs\rdagent-etf\python.exe scripts\rdagent_etf_parity.py --as-of 2026-11-20
```

首轮的 `run.json` 显示 `mismatch`。把该目录作为输入，连同原公式和差异反馈给模型：

```powershell
& D:\miniconda3\envs\rdagent-etf\python.exe scripts\rdagent_etf_parity.py --retry-from outputs\rdagent_etf\20261120T090131652728Z
```

**只想亲自复现一次，从这里开始。** 运行下列命令，用已经通过的公式重新计算：

```powershell
cd E:\qutumn
& D:\miniconda3\envs\rdagent-etf\python.exe scripts\rdagent_etf_parity.py --replay outputs\rdagent_etf\20261120T090239482124Z\expression.txt
```

打开控制台打印的**新目录**。本样例的 `run.json` 应有 `mode=replay`、`status=pass`、`mismatches=0` 和 `calls=[]`。如果提示“回放输入与原记录不一致”，先核对季末前后的历史行情、拆分审计文件和上述两个收盘快照，以原记录的 `input_digest` 为准。

### 在 PyCharm 里点运行

打开 `E:\qutumn`，进入 **运行 → 编辑配置 → ＋ → Python**。可以把配置命名为“RD-Agent 因子回放”，按下表填写后点运行。

| 配置项 | 本机填写值 |
|---|---|
| 脚本路径 | `E:\qutumn\scripts\rdagent_etf_parity.py` |
| Python 解释器 | `D:\miniconda3\envs\rdagent-etf\python.exe` |
| 工作目录 | `E:\qutumn` |
| 脚本参数 | `--replay outputs\rdagent_etf\20261120T090239482124Z\expression.txt` |

想重新调用模型，复制这份配置，将脚本参数改为 `--as-of 2026-11-20`。这两种操作与上面的 PowerShell 命令共用同一入口。

代码默认读取相邻的 `E:\RD-Agent` 和 `E:\TradingAgents-CN\.env`。可通过 `--upstream` 和 `--credentials` 指定其他位置。首次生成只提交因子定义和表达式格式。使用 `--retry-from <失败运行目录>` 时，还会提交先前的公式和最多八行差异样例。需要 `ETF_LLM_BASE_URL`、`ETF_LLM_MODEL`、`ETF_LLM_API_KEY`。如果网关未提供计费金额，记录中的费用为空，实际扣款以服务商账单为准。

控制台打印本次运行目录。目录中的 `expression.txt` 保存模型原样返回的公式，`daily_parity.csv` 列出日期、ETF、成交额、参考值、生成公式值、绝对误差及边界标记，`run.json` 保存上游提交、输入摘要、耗时、用量和对账结论。用同一解释器加 `--replay <上次运行目录>\expression.txt` 可以在本机免费重算，默认采用该次运行的截止日并校验输入摘要。

## 怎么读对账表

参考值来自前瞻模拟使用的 `close_location_scores`。对每只 ETF，日收盘位置取 `(2 × 收盘 − 最高 − 最低) / (最高 − 最低)`。最高等于最低时该日位置为零，成交额仍进分母。将最近五个交易日的“位置 × 当日成交额”相加，再除以五日成交额总和。上市后前四行和五日总成交额为零的窗口保留缺失值。

对账按各基金自己的交易序列计算。拆分日使用当日同口径的场内高、低、收盘价，窗口权重使用实际人民币成交额。`split_day` 按归档的场内份额倍率生效日标记，`split_window` 包括该日和随后四行。筛选 `ticker=fixture` 可单看人工边界样本；这些行不计入三只基金的真实行情统计。参考值与候选值须同时缺失，或绝对误差不超过 `1e-12`。

Windows 入口只调用上游的单因子生成组件，使用本地受限的数值表达式执行器。微软将完整 RD-Agent 的支持平台列为 Linux。本实验验证因子复现，组合收益和仓位效果留待后续独立实验。[微软仓库与安装说明](https://github.com/microsoft/RD-Agent#-quick-start)

## 首次实测

2026-11-20 使用上游提交 `484776c211e4fbbeef03e0ec00d6bbee7362a4f4`。588170 有 395 行，588060 有 1,287 行，515050 有 1,723 行。另有八行人工边界样本。真实行情里没有最高等于最低的日线，人工样本专门覆盖该情形和五日零成交额。两次真实请求分别用时 0.986 秒和 1.355 秒，输入共 1,184 token，输出共 104 token，网关没有返回金额。

- [首次生成的逐日表](../outputs/rdagent_etf/20261120T090131652728Z/daily_parity.csv) 中三只基金的历史数值一致，但表达式在平盘日除零，导致人工样本中三个窗口的值缺失。
- [纠错后的逐日表](../outputs/rdagent_etf/20261120T090239482124Z/daily_parity.csv) 共有 3,413 行，差异行数为零。588170 的 7 月 6 日、515050 的 5 月 13 日是归档中场内份额倍率切换日。两者及其跨拆分窗口都在核验范围内。[模型生成记录](../outputs/rdagent_etf/20261120T090239482124Z/run.json)
- [离线回放记录](../outputs/rdagent_etf/20261120T090324166465Z/run.json) 复用了第二次生成的表达式，核对同一输入摘要，全程零次模型请求。

## 新机器安装 Python 依赖

如需另建同类 Windows 环境，使用 Python 3.11，新建 Conda 环境后在其中安装下列生成器和数值核对依赖。Python 的 `docker` 包用于满足上游模块导入，此入口无需运行 Docker 服务。

```powershell
conda create -n rdagent-etf python=3.11 pip
conda activate rdagent-etf
python -m pip install "pandas==2.3.3" "numpy==2.4.6" "litellm==1.110.2" pydantic-settings loguru filelock docker rich jinja2 pyyaml tiktoken scipy python-dotenv requests openai scikit-learn tqdm fuzzywuzzy fire humanize genson networkx psutil dill
```
