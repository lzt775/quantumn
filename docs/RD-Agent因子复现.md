# RD-Agent 三只 ETF 自主探索与因子复现 · Windows 使用手册

## 让 Agent 自己提出和检验假设

在本机 PowerShell 运行以下命令，控制台会询问研究问题，回车采用“同样近 20 日上涨约 8%，渐涨与跳涨该如何分配机动仓”。也可以用 `--question "你的问题"` 直接指定。PyCharm 可从 `qutumn` 新建 Python 配置，脚本选 `scripts/explore_etf.py`，解释器选 `rdagent-etf`，工作目录选项目根目录。

```powershell
cd E:\qutumn
& D:\miniconda3\envs\rdagent-etf\python.exe scripts\explore_etf.py
```

1. **提案。** fork 中的 `rdagent/app/qlib_rd_loop/etf_explore.py` 使用 RD-Agent 的假设生成器和模型网关提出可计算的减仓条件。每轮先把假设、理由、公式写入 `round-N/plan.json`，再启动模拟。最多 3 个候选，`--rounds 1` 可以只跑一轮。
2. **开发期反馈。** 回测由 `qutumn-qlib` 解释器运行，读取截至 2026-09-16 的共同交易日，核对归档日频基线的逐日账户、目标份额和模拟成交。评审根据扣费收益、最大回撤、分 ETF 盈亏、换手、费用与最差月份，选择、弃权或要求下一轮探索。新一轮能看到已完成的开发期结果。完整运行最多 6 次模型调用。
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
