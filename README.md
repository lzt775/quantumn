# Quantumn 量化研究工作台

在本机用一个网页查询行情、分析事件、提出因子并回测。Quantumn 负责数据、任务调度和模拟账户，TradingAgents-CN 负责分角色调查和核对证据，RD-Agent 负责提出假设、编写因子、训练和评审。项目用于研究与历史模拟，不连接券商下单。

**新电脑只需克隆 `feature/qlib-integration` 一个分支。** 两个研究引擎和编译好的前端已随代码提交。默认分支 `lzt` 保留早期 Backtrader 教程。请在克隆时指定分支。

| 想做什么 | 需要另外准备什么 |
| --- | --- |
| 打开工作台、检查工具和研究记录接口 | 安装 Python 依赖即可。新机器的研究记录为空 |
| 跑日频因子、命令行历史回测 | 本地 Qlib 数据包。固定公式示例无需模型密钥 |
| 让分析师查资料、生成报告或让 RD 探索 | 可用的模型端点和密钥、任务所需的数据源。部分渠道另需授权 |
| 复现原三只 ETF 账户、588170 竞价研究 | 对应的账户历史、分钟行情和市场快照。只下载日线无法还原 09:35 成交价 |
| 修改网页并重新打包 | Node.js 和 npm。只使用网页可跳过 |

## 1. 安装与首次启动

以下命令面向 Windows PowerShell。推荐 64 位 Python 3.11、Git for Windows（含 Git Bash）和系统自带的 `tar.exe`。项目声明支持 Python 3.11 和 3.12。本地工作台使用一个虚拟环境，无需分别安装两个原版项目，也无需先启动 WSL、Docker 或 MongoDB 服务。

在准备存放项目的目录打开 PowerShell。已有该分支的用户从创建虚拟环境开始，已有可用环境则跳过创建步骤。

```powershell
git clone --branch feature/qlib-integration --single-branch https://github.com/lzt775/quantumn.git quantumn
Set-Location .\quantumn
git branch --show-current
py -3.11 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements-unified.txt -e .
& .\.venv\Scripts\python.exe -m pip check
& .\.venv\Scripts\python.exe -X utf8 scripts/check_runtime.py
```

看到 `Quantumn OK`、`Trading OK`、`RD OK` 表示三个模块都能加载。这一步不调用模型，也不验证行情覆盖、密钥额度或回测结果。后续命令均在仓库根目录执行，保留 `engines/`、`scripts/` 和 `configs/` 的相对位置。

```powershell
& .\.venv\Scripts\python.exe -m quantumn.web.app --port 8874
```

浏览器访问 [本地工作台](http://127.0.0.1:8874/)。保持终端打开，按 Ctrl+C 停止服务。直接双击 HTML 无法使用后端接口。端口被占用时改成其他空闲端口，并同步修改浏览器地址。

在第二个 PowerShell 窗口检查服务。工具目录应能返回内容，研究记录允许为空。

```powershell
Invoke-RestMethod http://127.0.0.1:8874/api/tools
Invoke-RestMethod http://127.0.0.1:8874/api/rd/runs
```

**PyCharm** 打开仓库根目录，解释器选择 `.venv\Scripts\python.exe`。新建 Python 运行配置，选择模块名 `quantumn.web.app`，参数填 `--port 8874`，工作目录选仓库根目录。

## 2. 配置模型和可选数据源

在与 `pyproject.toml` 同级的目录新建 UTF-8 文本文件 `.env`。确认 Windows 没有自动加上 `.txt` 后缀。已有文件请直接编辑，保留自己的配置。

```dotenv
ETF_LLM_BASE_URL=https://your-provider.example/v1
ETF_LLM_MODEL=your-model-id
ETF_LLM_API_KEY=replace-with-your-key

# 仅在使用对应数据源时取消注释并填写
# TUSHARE_TOKEN=
# FINNHUB_API_KEY=
# ALPHA_VANTAGE_API_KEY=
```

- 使用服务商提供的 OpenAI 兼容基础地址及准确的模型 ID。地址是否带 `/v1` 以服务商为准。联合研究需要模型能处理工具调用和结构化回答。
- Tushare 用于部分国内市场数据，Finnhub 和 Alpha Vantage 可补充海外行情或资讯。密钥只开放账号有权限的接口，历史跨度和频率受套餐限制。
- 模型角色、超时和费用配置见 [models.toml](configs/models.toml)。首次部署可先不填 `ETF_LLM_MAX_TOKENS`。服务商仍可能限制单次输出。
- 修改后重启服务。若仍使用旧配置，检查系统和 IDE 中的同名变量，以及 RD 专用的 `OPENAI_API_BASE`、`OPENAI_API_KEY`、`CHAT_MODEL`。

以下检查只验证本地能读取配置，不打印密钥。模型连通性和计费需要通过真实请求确认。

```powershell
& .\.venv\Scripts\python.exe -c "from quantumn.runtime import model_settings; model_settings(require_key=True); print('Model config OK')"
```

请勿提交 `.env`、私人报告或账户数据。模型调用可能产生费用并向服务商发送研究材料。RD 会在本机执行生成的研究代码，建议使用低权限账户和独立研究目录，服务仅供本机使用。

## 3. 准备研究数据

### 首次安装日频数据

[默认研究配置](configs/research.toml) 使用 `qlib_data/cn_data_2026-12-14`。从[社区数据发布页](https://github.com/chenditc/investment_data/releases/tag/2026-12-14)下载 `qlib_bin.tar.gz`，或执行下列命令。解压脚本会联网获取发布清单，核对大小和 SHA256，并拒绝覆盖已安装的行情。

```powershell
$dir = '.\qlib_data\archives\2026-12-14'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
Invoke-WebRequest -Uri 'https://github.com/chenditc/investment_data/releases/download/2026-12-14/qlib_bin.tar.gz' -OutFile "$dir\qlib_bin.tar.gz"
.\setup_qlib_data.ps1
& .\.venv\Scripts\python.exe .\qlib_factor_demo.py --symbol SH600519 --start 2024-01-01 --end 2024-12-31
```

若已下载压缩包，只需将它放在上述目录并运行脚本。脚本下载清单时可传 `-ProxyUrl`。更换版本时用 `-ReleaseTag` 指定版本，同时更新研究配置中的数据目录，核对 `calendars`、`instruments` 和 `features`。选择的日期和股票池必须在本地覆盖范围内。拉取 Git 更新不会更新行情。

### 在线数据从哪里取

在首页选择「数据查询」，写明交易所、代码、日期范围和字段，例如“查询 SH588170 在 2026-11-23 至 2026-11-27 的日线，列出来源和缺失日期”。注意 `SH000001` 是上证指数，`SZ000001` 是平安银行。

| 数据 | 获取方法 | 如何确认可用 |
| --- | --- | --- |
| 股票和 ETF 场内日线 | 在线日线自动查询腾讯、新浪、东方财富。选本地数据时读取上一步安装的 Qlib | 检查首末日期、复权口径、成交量单位。在线不复权价格不能直接拼接 Qlib 价格 |
| 指数成分和权重 | 查询时写明指数、历史截止日以及要成分还是权重，例如 `SH000300`。本地股票池来自 `instruments/` | 核对生效日期，不能用今天的名单替代历史成分 |
| ETF 净值、持仓、份额 | 分别查询基金净值、季度持仓和份额。净值可与天天基金对照，拆分以交易所或基金管理人公告核对 | 看净值归属日、持仓报告期和披露日期。缺逐日份额时不能由持仓增加推断净申购 |
| 财报、公告与新闻 | 用成分股代码查利润表、资产负债表、现金流和公告，另查基金公告和新闻。必要时填入有对应权限的渠道密钥 | 核对公告原文、首次公开时间和实际获取时间，近期新闻接口可能查不到历史窗口 |
| 588170 五分钟行情 | 收盘同步读取新浪，历史训练窗口由 [分钟补查脚本](scripts/rd_gap_history.py) 在需要时读取缓存或向华尔街见闻分页请求 | 核对 09:35、09:40 时间戳，数据源返回的实际跨度可能短于请求范围 |

安装日频数据后可批量检查工具。下列命令会联网，`--refresh` 要求重新请求在线渠道。检查结果中的 `count`、`attempts`、`warnings` 和 `data_quality`，分别确认记录数、尝试过的渠道、告警与质量。样例窗口通过不代表任意历史日期都有数据。

```powershell
& .\.venv\Scripts\python.exe -X utf8 scripts/check_market_tools.py --refresh
```

### 三只 ETF 的两种数据准备方式

**从公开行情重建日线**。以下脚本从上交所获取 588170、588060、515050 日线，生成截至 2026-11-20 的固定快照。已有快照时执行校验。这个日期是脚本登记的历史截点，日常更新用后面的同步流程。

```powershell
& .\.venv\Scripts\python.exe -X utf8 scripts/rebuild_etf_inputs.py
Get-ChildItem .\outputs\etf_rebuilt\2026-11-20
```

**延续原模拟账户**。先按下一节从原机器迁移文件。原账本和当时冻结的交易计划没有公开下载地址。同步脚本需要 `outputs/etf_forward_v1/` 下的 `freeze.json`、`inputs.sha256.json`、`frozen_source/` 和相应原始输入，还会校验 `qlib_data/cn_data_2026-11-16/calendars/day_future.txt`。缺旧版日历时可按上面的下载步骤把版本替换为 `2026-11-16`，下载[同版发布包](https://github.com/chenditc/investment_data/releases/tag/2026-11-16)到对应版本目录，再执行 `.\setup_qlib_data.ps1 -ReleaseTag 2026-11-16`。两版目录并存。

迁移后在项目根目录运行以下命令。第一条只核对本地冻结输入，成功后再运行第二条。同步会写入本地收盘缓存和重建计划，请先备份。

```powershell
& .\.venv\Scripts\python.exe -X utf8 -c "import sys; sys.path.insert(0,'scripts'); from track_etf_forward import verified_inputs; print(verified_inputs()[1][-1])"
& .\.venv\Scripts\python.exe -X utf8 scripts/sync_etf_data.py
```

同步要求日历覆盖收盘日和下一个执行日。查看终端打印的核对截止日与缺失警告。净值、指数和分钟行情各自有更新时间。原始账本无法找回时，可以做独立研究，不能把事后重建的计划当作当时的前瞻记录。详见[行情获取与处理](docs/行情数据获取与处理.md)和[竞价研究说明](docs/588170高开减仓前瞻模拟.md)。

### 换电脑继续已有研究

先停止原机器的任务和服务，再通过可信渠道迁移 `qlib_data/` 和 `outputs/`，保持相对路径。新电脑上重新创建虚拟环境、配置密钥，不要复制旧机器的 `.venv`。如果只做通用日频研究，可以跳过原账户迁移。

| 本地路径 | 用途 |
| --- | --- |
| `outputs/01a0d206-1797-72e3-a158-b2dea8197a7e/etf_core_cash_20261118/` | 原账户基线、历史价格、日内行情等 |
| `outputs/etf_forward_v1/`、`outputs/etf_market/closed.json` | 后续模拟交易日与收盘数据 |
| `outputs/588170_opening_gap_20261125/recent_5min.json`、`outputs/rdagent_inputs/auction_history/` | 竞价研究的分钟行情和历史补充 |
| `outputs/etf_research/` | 已保存报告、市场数据缓存和本地数据库 |
| `outputs/rdagent_fin_quant/` | RD 实验记录、工作区和检查点 |

竞价专项还有 `RD_GAP_MARKET_SNAPSHOT` 输入路径。先准备上述 2026-11-20 日线快照，再将此变量指向含上交所原始响应 `588170.json`、`588060.json`、`515050.json` 和新浪五分钟 `minute.json` 的目录。程序会核对重叠日线并检查分钟时间戳。格式见 [输入重建脚本](scripts/rebuild_auction_inputs.py) 和 [竞价数据入口](scripts/rd_gap_native.py)。普通日线文件不能直接当作该快照。没有原始档案时，建议先完成日频示例，再逐项核对专项数据。历史资讯查不到时，先检查日期覆盖和渠道回执，不能据此断言当天没有事件。

## 4. 从问题到实验结果

在首页输入问题，选择任务类型，打开「研究设置」确认标的、时间范围和成本后启动。首次调用建议只跑一轮，先检查数据覆盖和模型费用。

| 首页选项 | 示例与使用场景 |
| --- | --- |
| 自动识别 | 先输入问题，再确认系统选择的任务和研究范围 |
| 数据查询 | “查询 588170 最近交易日的价格和数据日期。”先核对来源与更新时间 |
| 行情分析 | “解释 588170 最近的下跌，分开列出持仓、行业和宏观证据。”查看各角色依据与缺口 |
| 深度调研 | “追溯半导体设备政策首次公开时间，对比相关公司公告。”检查原文、日期和反例 |
| 因子实验 | “在沪深 300 里，近 20 日涨幅相近时，连续上涨与集中跳涨对未来 5 日收益有何区别？”在设置里确认股票池与预测期 |

**联合实验按阶段查看。** Trading 先调查，再由 RD 补查并提出假设。点击流程节点查看角色原文和工具回执、因子公式与代码校验、训练和回测、评审与归档。某一步已经交稿不代表候选通过评审。中断前先确认有可用的检查点，恢复时以页面实际提供的阶段为准。

- **选研究范围**。通用研究支持本地 Qlib 股票池或自选标的。三只 ETF 机动仓研究使用 588170、588060、515050 的账户约束。输入问题后仍要核对实际范围。
- **选训练方法**。先用单一训练器建立对照。需要比较时在支持的任务中选择多个训练器，或开启「多因子组合研究」查看逐日复算、三折调参和模型融合。竞价专项默认岭回归。
- **看回测**。先检查训练、验证和评估日期，再比较同基线下的扣费收益、回撤、换手和触发次数。用过的评估区间不能反复当作新样本。未通过评审的公式仍可作为研究记录。
- **核对时点**。588170 高开专项在竞价结束后使用当日开盘缺口和之前完整交易日的信息，约 09:35 的成交参考价与收盘价用于事后评价。模拟规则保留 10% 底仓，单次最多减仓组合权益的 2%。这些约束仅适用于该专项。

## 5. 查找结果与排错

RD 实验按 `outputs/rdagent_fin_quant/<run_id>/` 保存。先读 `run.json` 确认实际阶段，再查看本轮生成的文件。运行中断或评审提前结束时，后续文件可能尚未生成。

| 要查什么 | 位置 |
| --- | --- |
| 第 1 轮公式核验和研究评审 | `formula_checks/1.json`、`reviews/1.json` |
| 多因子训练结果、冻结后的评估 | `workspaces/` 下的 `factor_lab.json`、`frozen_evaluation/results.json` |
| ETF 分析报告和完整记录 | `outputs/etf_research/reports/` 下的 `报告.md` 与 `完整记录.json` |
| 模型请求、耗时与计费追踪 | `outputs/telemetry/calls.sqlite3` |

| 现象 | 优先检查 |
| --- | --- |
| 只有 Backtrader 教程 | 运行 `git branch --show-current`，确认克隆的是 `feature/qlib-integration` |
| 找不到模块或引擎 | 使用同一 `.venv` 重新安装统一依赖。清理指向旧目录的 `TRADINGAGENTS_CN_ROOT`、`RD_AGENT_ROOT` 和旧 Python 路径覆盖 |
| RD 找不到 Bash | 检查 Git for Windows 和 `RD_GIT_BASH` 是否指向可用的 `bash.exe` |
| 网页空白或没有样式 | 通过本机 HTTP 地址进入，确认服务终端仍在运行，更新后强制刷新 |
| Qlib 数据准备失败 | 对照配置核对交易日历、股票池、数据目录版本。竞价专项另查分钟档案 |
| 模型拒绝请求或角色未交稿 | 看调用记录中的状态码、模型 ID、输出终止原因和工具回执，区分权限、限额、超时和证据缺失 |

## 6. 更新与二次开发

停止正在执行的任务，备份本地数据，确认 `git status` 没有待处理的代码改动。在当前研究分支执行下列命令后重新启动服务。

```powershell
git pull --ff-only origin feature/qlib-integration
& .\.venv\Scripts\python.exe -m pip install -r requirements-unified.txt -e .
& .\.venv\Scripts\python.exe -X utf8 scripts/check_runtime.py
```

修改 React、TypeScript 或样式时使用 Node.js 22 和 npm。构建产物发布到 `src/quantumn/web/static/`，随前端源码一同提交。

```powershell
Push-Location frontend
npm ci
npm run build
npm test
Pop-Location
```

后端测试在仓库根目录运行。涉及历史档案的测试需先准备本地数据。

```powershell
$env:PYTHONPATH = "src;scripts;tests"
& .\.venv\Scripts\python.exe -X utf8 -m pytest tests -q
```

### 进一步阅读

- [统一环境与数据工具中心](docs/统一环境与数据工具中心.md) · [模型配置与调用追踪](docs/模型配置与调用追踪.md)
- [深度调研与任务恢复](docs/深度调研与任务恢复.md) · [并行研究与流程导航](docs/第九阶段并行研究与流程导航.md)
- [多因子组合研究](docs/多因子组合研究.md) · [ETF 因子检验与训练器对照](docs/ETF因子检验与训练器对照.md) · [研究评审归档与断点恢复](docs/研究评审归档与断点恢复.md)
- [引擎来源](engines/README.md) · [Trading 许可](engines/trading/LICENSE) · [RD 许可](engines/rd/LICENSE)

## 7. Qlib 日频命令行示例

以下示例使用当前虚拟环境。已有研究报告中的历史路径需替换为本机实际生成的目录。

### 因子示例

```powershell
& .\.venv\Scripts\python.exe .\qlib_factor_demo.py
```

默认显示 `SH600000` 在 2025 年一季度的收盘价、日收益率和相对 5 日均价的偏离。可用 `--symbol`、`--start`、`--end` 和 `--data-dir` 修改参数。例如：

```powershell
& .\.venv\Scripts\python.exe .\qlib_factor_demo.py --symbol SH600519 --start 2024-01-01 --end 2024-12-31
```

数据包由社区维护。用于正式回测前，应检查复权、停牌、退市股票和历史成分股数据。

### 运行研究闭环

在项目根目录运行：

```powershell
& .\.venv\Scripts\python.exe -m quantumn.workflows.research --config configs/research.toml
```

默认配置用沪深 300 历史成分股，计算 20 日动量，每月收盘后选择前 10 只，下一交易日模拟开盘成交。股票目标仓位合计 95%，其余为现金。2024 年前半年为研究段，下半年为检验段；这只是流程示例，未训练或调参。

每次运行会在 `outputs/` 下生成独立目录，包含 `report.md`、`summary.json`、逐日净值 `daily.csv`、原始评分 `scores.csv`、目标仓位 `targets.csv`、模拟成交 `trades.csv` 和每日持仓 `holdings.csv`。运行前还会生成 `data_health.md` 与完整异常明细 `data_health.csv`：检查股票开收盘价、逐日基准价格、决策日因子历史和有效候选数量，以及目标股票执行日价格。基准缺价、有效候选不足会停止回测；目标执行日缺价默认也停止。跨年研究可显式设置 `[execution] missing_price_policy = "skip_missing"`，缺价订单不成交并保留警告，持仓估值另行审计。报告记录数据发布日期、配置哈希、Qlib 版本和当前 Git 提交。参数在 `configs/research.toml` 修改。

### 量能加权上影线压力因子（v2）

这个候选因子只使用现有的开盘价、最高价、最低价、收盘价和成交量，计算“上影线比例 × 当天成交量 / 20 日均量”，取最近 5 日平均值的负数。分数越高表示这种压力越小。v2 使用连续的相对成交量，缩量时也保留权重，避免把不同的缩量水平统一压成零。运行示例：

```powershell
conda activate qutumn-qlib
& .\.venv\Scripts\python.exe scripts/run_research.py --config configs/upper_shadow_pressure.toml
```

默认需要连续 24 个交易日的有效行情；缺失、零成交量和不一致的价格范围会排除对应候选。新增的 `factor_values.csv` 保留决策日输入、中间计算值及排除标记，网页可在有此文件的结果中显示“计算过程”。公式、可复用工具及 PyCharm 逐步调试见[因子使用与调试](docs/upper_shadow_pressure.md)。

零分表示没有检测到上影线压力，不代表有上涨信号。旧版 v1 的 2024 年示例有 9 次选股出现入选边界同分；v2 结果使用新的运行目录并在 `summary.json` 的 `metadata.factor_spec.version` 标记为 `2`。同分仍会由数据体检提示。新旧实测结果和剩余限制见[因子使用与调试](docs/upper_shadow_pressure.md)。

#### 检测评分是否预测后续收益

可复用保存的研究评分，检测下一交易日开盘进入、持有 1 / 5 / 20 个交易日后的排名相关性及分组收益：

```powershell
& .\.venv\Scripts\python.exe scripts/evaluate_factor.py --run-dir outputs/csi300_upper_shadow_pressure_v2_5_20260928T082141Z_6259e722
```

`--run-dir` 换成要检测的本机研究输出目录即可；无需重跑原回测。检测报告保留未来缺价原因、同分规则及样本数量。当前 v2 的 2024 年 5 日和 20 日结果没有显示稳定的预测排序；工具说明和结果见[因子预测作用检测](docs/factor_evaluation.md)。

### 比较三种评分方案

在项目根目录运行：

```powershell
& .\.venv\Scripts\python.exe -m quantumn.workflows.compare --config configs/compare.toml
```

`configs/compare.toml` 定义 20 日动量、60 日动量和 20 日低波动三个方案；其他参数继承 `configs/research.toml`。每个方案保留完整的单次研究输出，另在 `outputs/factor_comparison_2024_*/` 写入 `comparison.md`、`comparison.csv` 和 `comparison.json`。2024 年结果已被看过，本次比较只作探索，不能称为未见过的最终检验。低波动评分为过去 20 个日收益率的标准差取负值；要求 20 个收益率都有效。

#### 固定动量和低波动基线

`configs/compare_baselines.toml` 只运行既有 20 日动量和 20 日低波动，生成评分后可分别用 `scripts/evaluate_factor.py` 检测未来收益：

```powershell
& .\.venv\Scripts\python.exe -m quantumn.workflows.compare --config configs/compare_baselines.toml
```

2026-09-29 的本机检测已完成：2024 年低波动的平均 20 日 Rank IC 为 +0.1738，动量为 +0.0157；共同候选样本复核结论一致。低波动进入多年份研究候选，尚未证明未来有效。完整结果、前后段差异、数据覆盖和复现方法见[基线检测](docs/factor_baselines_2024.md)。

### 固定反转因子的跨年研究

`configs/reversal_study.toml` 比较量价反转、普通反转和低波动：每日共同候选、未来 1/5/20 日标签、每 5 个交易日调仓。2018—2024 研究结束并锁定结论之后运行 2025 预留检验，自动生成中文图表、HTML、Markdown 和数据 CSV。方法与可复用模块见[研究说明](docs/reversal_study.md)。入口是 `scripts/run_factor_study.py`。

隔夜自然月研究已通过独立入口`scripts/run_overnight_study.py`实际完成2018—2025预测检测，配置为`configs/overnight_study.toml`。自然月边界、收益拆分、完整历史、控制项与报告分开；隔夜分有部分排序信息，固定剔除最弱20%的方案未通过筛选，暂不推进该方案回测。具体结果、模块和Debug入口见[隔夜正式研究](docs/overnight_study.md)，它尚未注册到网页因子菜单。

限定候选的市场调整强势研究入口为`scripts/run_relative_strength_study.py`，配置`configs/relative_strength_study.toml`。已完成3候选/3对照开发与锁定后的首次2026检查，复合评分保留为研究线索，未通过全部风险条件；没有把它注册成网页可交易因子。方法、计算组件、真实结果和验证范围见[平稳相对强势研究](docs/relative_strength_study.md)。

后续候选可参考已完成的[沪深300统一基准](docs/common_benchmark.md)：同池等权、20日低波动、稳定强势和指数在相同日期比较；执行入口`scripts/run_common_benchmark.py`，图表与逐年费用已保存。
