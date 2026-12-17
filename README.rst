Quantumn 量化研究工作台
=======================

`进入新版代码分支 <https://github.com/lzt775/quantumn/tree/feature/qlib-integration>`__ · `查看完整指南与日频示例 <https://github.com/lzt775/quantumn/blob/feature/qlib-integration/README.md>`__

在本机用一个网页查询行情、分析事件、提出因子并回测。Quantumn 负责数据、任务调度和模拟账户，TradingAgents-CN 负责分角色调查和核对证据，RD-Agent 负责提出假设、编写因子、训练和评审。项目用于研究与历史模拟，不连接券商下单。

**新电脑只需克隆 ``feature/qlib-integration`` 一个分支。** 两个研究引擎和编译好的前端已随代码提交。默认分支 ``lzt`` 保留早期 Backtrader 教程。请在克隆时指定分支。

.. _1-安装与首次启动:

1. 安装与首次启动
-----------------

以下命令面向 Windows PowerShell。推荐 64 位 Python 3.11、Git for Windows（含 Git Bash）和系统自带的 ``tar.exe``\ 。项目声明支持 Python 3.11 和 3.12。本地工作台使用一个虚拟环境，无需分别安装两个原版项目，也无需先启动 WSL、Docker 或 MongoDB 服务。

在准备存放项目的目录打开 PowerShell。已有该分支的用户从创建虚拟环境开始，已有可用环境则跳过创建步骤。

.. code:: powershell

   git clone --branch feature/qlib-integration --single-branch https://github.com/lzt775/quantumn.git quantumn
   Set-Location .\quantumn
   git branch --show-current
   py -3.11 -m venv .venv
   & .\.venv\Scripts\python.exe -m pip install --upgrade pip
   & .\.venv\Scripts\python.exe -m pip install -r requirements-unified.txt -e .
   & .\.venv\Scripts\python.exe -m pip check
   & .\.venv\Scripts\python.exe -X utf8 scripts/check_runtime.py

看到 ``Quantumn OK``\ 、\ ``Trading OK``\ 、\ ``RD OK`` 表示三个模块都能加载。这一步不调用模型，也不验证行情覆盖、密钥额度或回测结果。后续命令均在仓库根目录执行，保留 ``engines/``\ 、\ ``scripts/`` 和 ``configs/`` 的相对位置。

.. code:: powershell

   & .\.venv\Scripts\python.exe -m quantumn.web.app --port 8874

浏览器访问 `本地工作台 <http://127.0.0.1:8874/>`__\ 。保持终端打开，按 Ctrl+C 停止服务。直接双击 HTML 无法使用后端接口。端口被占用时改成其他空闲端口，并同步修改浏览器地址。

在第二个 PowerShell 窗口检查服务。工具目录应能返回内容，研究记录允许为空。

.. code:: powershell

   Invoke-RestMethod http://127.0.0.1:8874/api/tools
   Invoke-RestMethod http://127.0.0.1:8874/api/rd/runs

**PyCharm** 打开仓库根目录，解释器选择 ``.venv\Scripts\python.exe``\ 。新建 Python 运行配置，选择模块名 ``quantumn.web.app``\ ，参数填 ``--port 8874``\ ，工作目录选仓库根目录。

.. _2-配置模型和可选数据源:

2. 配置模型和可选数据源
-----------------------

在与 ``pyproject.toml`` 同级的目录新建 UTF-8 文本文件 ``.env``\ 。确认 Windows 没有自动加上 ``.txt`` 后缀。已有文件请直接编辑，保留自己的配置。

.. code:: dotenv

   ETF_LLM_BASE_URL=https://your-provider.example/v1
   ETF_LLM_MODEL=your-model-id
   ETF_LLM_API_KEY=replace-with-your-key

   # 仅在使用对应数据源时取消注释并填写
   # TUSHARE_TOKEN=
   # FINNHUB_API_KEY=
   # ALPHA_VANTAGE_API_KEY=

- 使用服务商提供的 OpenAI 兼容基础地址及准确的模型 ID。地址是否带 ``/v1`` 以服务商为准。联合研究需要模型能处理工具调用和结构化回答。
- Tushare 用于部分国内市场数据，Finnhub 和 Alpha Vantage 可补充海外行情或资讯。密钥只开放账号有权限的接口，历史跨度和频率受套餐限制。
- 模型角色、超时和费用配置见 `models.toml <https://github.com/lzt775/quantumn/blob/feature/qlib-integration/configs/models.toml>`__\ 。首次部署可先不填 ``ETF_LLM_MAX_TOKENS``\ 。服务商仍可能限制单次输出。
- 修改后重启服务。若仍使用旧配置，检查系统和 IDE 中的同名变量，以及 RD 专用的 ``OPENAI_API_BASE``\ 、\ ``OPENAI_API_KEY``\ 、\ ``CHAT_MODEL``\ 。

以下检查只验证本地能读取配置，不打印密钥。模型连通性和计费需要通过真实请求确认。

.. code:: powershell

   & .\.venv\Scripts\python.exe -c "from quantumn.runtime import model_settings; model_settings(require_key=True); print('Model config OK')"

请勿提交 ``.env``\ 、私人报告或账户数据。模型调用可能产生费用并向服务商发送研究材料。RD 会在本机执行生成的研究代码，建议使用低权限账户和独立研究目录，服务仅供本机使用。

.. _3-准备研究数据:

3. 准备研究数据
---------------

首次安装日频数据
~~~~~~~~~~~~~~~~

`默认研究配置 <https://github.com/lzt775/quantumn/blob/feature/qlib-integration/configs/research.toml>`__ 使用 ``qlib_data/cn_data_2026-12-14``\ 。从\ `社区数据发布页 <https://github.com/chenditc/investment_data/releases/tag/2026-12-14>`__\ 下载 ``qlib_bin.tar.gz``\ ，或执行下列命令。解压脚本会联网获取发布清单，核对大小和 SHA256，并拒绝覆盖已安装的行情。

.. code:: powershell

   $dir = '.\qlib_data\archives\2026-12-14'
   New-Item -ItemType Directory -Force -Path $dir | Out-Null
   Invoke-WebRequest -Uri 'https://github.com/chenditc/investment_data/releases/download/2026-12-14/qlib_bin.tar.gz' -OutFile "$dir\qlib_bin.tar.gz"
   .\setup_qlib_data.ps1
   & .\.venv\Scripts\python.exe .\qlib_factor_demo.py --symbol SH600519 --start 2024-01-01 --end 2024-12-31

若已下载压缩包，只需将它放在上述目录并运行脚本。脚本下载清单时可传 ``-ProxyUrl``\ 。更换版本时用 ``-ReleaseTag`` 指定版本，同时更新研究配置中的数据目录，核对 ``calendars``\ 、\ ``instruments`` 和 ``features``\ 。选择的日期和股票池必须在本地覆盖范围内。拉取 Git 更新不会更新行情。

在线数据从哪里取
~~~~~~~~~~~~~~~~

在首页选择「数据查询」，写明交易所、代码、日期范围和字段，例如“查询 SH588170 在 2026-11-23 至 2026-11-27 的日线，列出来源和缺失日期”。注意 ``SH000001`` 是上证指数，\ ``SZ000001`` 是平安银行。

安装日频数据后可批量检查工具。下列命令会联网，\ ``--refresh`` 要求重新请求在线渠道。检查结果中的 ``count``\ 、\ ``attempts``\ 、\ ``warnings`` 和 ``data_quality``\ ，分别确认记录数、尝试过的渠道、告警与质量。样例窗口通过不代表任意历史日期都有数据。

.. code:: powershell

   & .\.venv\Scripts\python.exe -X utf8 scripts/check_market_tools.py --refresh

三只 ETF 的两种数据准备方式
~~~~~~~~~~~~~~~~~~~~~~~~~~~

**从公开行情重建日线**\ 。以下脚本从上交所获取 588170、588060、515050 日线，生成截至 2026-11-20 的固定快照。已有快照时执行校验。这个日期是脚本登记的历史截点，日常更新用后面的同步流程。

.. code:: powershell

   & .\.venv\Scripts\python.exe -X utf8 scripts/rebuild_etf_inputs.py
   Get-ChildItem .\outputs\etf_rebuilt\2026-11-20

**延续原模拟账户**\ 。先按下一节从原机器迁移文件。原账本和当时冻结的交易计划没有公开下载地址。同步脚本需要 ``outputs/etf_forward_v1/`` 下的 ``freeze.json``\ 、\ ``inputs.sha256.json``\ 、\ ``frozen_source/`` 和相应原始输入，还会校验 ``qlib_data/cn_data_2026-11-16/calendars/day_future.txt``\ 。缺旧版日历时可按上面的下载步骤把版本替换为 ``2026-11-16``\ ，下载\ `同版发布包 <https://github.com/chenditc/investment_data/releases/tag/2026-11-16>`__\ 到对应版本目录，再执行 ``.\setup_qlib_data.ps1 -ReleaseTag 2026-11-16``\ 。两版目录并存。

迁移后在项目根目录运行以下命令。第一条只核对本地冻结输入，成功后再运行第二条。同步会写入本地收盘缓存和重建计划，请先备份。

.. code:: powershell

   & .\.venv\Scripts\python.exe -X utf8 -c "import sys; sys.path.insert(0,'scripts'); from track_etf_forward import verified_inputs; print(verified_inputs()[1][-1])"
   & .\.venv\Scripts\python.exe -X utf8 scripts/sync_etf_data.py

同步要求日历覆盖收盘日和下一个执行日。查看终端打印的核对截止日与缺失警告。净值、指数和分钟行情各自有更新时间。原始账本无法找回时，可以做独立研究，不能把事后重建的计划当作当时的前瞻记录。详见\ `行情获取与处理 <https://github.com/lzt775/quantumn/blob/feature/qlib-integration/docs/%E8%A1%8C%E6%83%85%E6%95%B0%E6%8D%AE%E8%8E%B7%E5%8F%96%E4%B8%8E%E5%A4%84%E7%90%86.md>`__\ 和\ `竞价研究说明 <https://github.com/lzt775/quantumn/blob/feature/qlib-integration/docs/588170%E9%AB%98%E5%BC%80%E5%87%8F%E4%BB%93%E5%89%8D%E7%9E%BB%E6%A8%A1%E6%8B%9F.md>`__\ 。

换电脑继续已有研究
~~~~~~~~~~~~~~~~~~

先停止原机器的任务和服务，再通过可信渠道迁移 ``qlib_data/`` 和 ``outputs/``\ ，保持相对路径。新电脑上重新创建虚拟环境、配置密钥，不要复制旧机器的 ``.venv``\ 。如果只做通用日频研究，可以跳过原账户迁移。

竞价专项还有 ``RD_GAP_MARKET_SNAPSHOT`` 输入路径。先准备上述 2026-11-20 日线快照，再将此变量指向含上交所原始响应 ``588170.json``\ 、\ ``588060.json``\ 、\ ``515050.json`` 和新浪五分钟 ``minute.json`` 的目录。程序会核对重叠日线并检查分钟时间戳。格式见 `输入重建脚本 <https://github.com/lzt775/quantumn/blob/feature/qlib-integration/scripts/rebuild_auction_inputs.py>`__ 和 `竞价数据入口 <https://github.com/lzt775/quantumn/blob/feature/qlib-integration/scripts/rd_gap_native.py>`__\ 。普通日线文件不能直接当作该快照。没有原始档案时，建议先完成日频示例，再逐项核对专项数据。历史资讯查不到时，先检查日期覆盖和渠道回执，不能据此断言当天没有事件。

.. _4-从问题到实验结果:

4. 从问题到实验结果
-------------------

在首页输入问题，选择任务类型，打开「研究设置」确认标的、时间范围和成本后启动。首次调用建议只跑一轮，先检查数据覆盖和模型费用。

**联合实验按阶段查看。** Trading 先调查，再由 RD 补查并提出假设。点击流程节点查看角色原文和工具回执、因子公式与代码校验、训练和回测、评审与归档。某一步已经交稿不代表候选通过评审。中断前先确认有可用的检查点，恢复时以页面实际提供的阶段为准。

- **选研究范围**\ 。通用研究支持本地 Qlib 股票池或自选标的。三只 ETF 机动仓研究使用 588170、588060、515050 的账户约束。输入问题后仍要核对实际范围。
- **选训练方法**\ 。先用单一训练器建立对照。需要比较时在支持的任务中选择多个训练器，或开启「多因子组合研究」查看逐日复算、三折调参和模型融合。竞价专项默认岭回归。
- **看回测**\ 。先检查训练、验证和评估日期，再比较同基线下的扣费收益、回撤、换手和触发次数。用过的评估区间不能反复当作新样本。未通过评审的公式仍可作为研究记录。
- **核对时点**\ 。588170 高开专项在竞价结束后使用当日开盘缺口和之前完整交易日的信息，约 09:35 的成交参考价与收盘价用于事后评价。模拟规则保留 10% 底仓，单次最多减仓组合权益的 2%。这些约束仅适用于该专项。

.. _5-查找结果与排错:

5. 查找结果与排错
-----------------

RD 实验按 ``outputs/rdagent_fin_quant/<run_id>/`` 保存。先读 ``run.json`` 确认实际阶段，再查看本轮生成的文件。运行中断或评审提前结束时，后续文件可能尚未生成。

.. _6-更新与二次开发:

6. 更新与二次开发
-----------------

停止正在执行的任务，备份本地数据，确认 ``git status`` 没有待处理的代码改动。在当前研究分支执行下列命令后重新启动服务。

.. code:: powershell

   git pull --ff-only origin feature/qlib-integration
   & .\.venv\Scripts\python.exe -m pip install -r requirements-unified.txt -e .
   & .\.venv\Scripts\python.exe -X utf8 scripts/check_runtime.py

修改 React、TypeScript 或样式时使用 Node.js 22 和 npm。构建产物发布到 ``src/quantumn/web/static/``\ ，随前端源码一同提交。

.. code:: powershell

   Push-Location frontend
   npm ci
   npm run build
   npm test
   Pop-Location

后端测试在仓库根目录运行。涉及历史档案的测试需先准备本地数据。

.. code:: powershell

   $env:PYTHONPATH = "src;scripts;tests"
   & .\.venv\Scripts\python.exe -X utf8 -m pytest tests -q

进一步阅读
~~~~~~~~~~

- `统一环境与数据工具中心 <https://github.com/lzt775/quantumn/blob/feature/qlib-integration/docs/%E7%BB%9F%E4%B8%80%E7%8E%AF%E5%A2%83%E4%B8%8E%E6%95%B0%E6%8D%AE%E5%B7%A5%E5%85%B7%E4%B8%AD%E5%BF%83.md>`__ · `模型配置与调用追踪 <https://github.com/lzt775/quantumn/blob/feature/qlib-integration/docs/%E6%A8%A1%E5%9E%8B%E9%85%8D%E7%BD%AE%E4%B8%8E%E8%B0%83%E7%94%A8%E8%BF%BD%E8%B8%AA.md>`__
- `深度调研与任务恢复 <https://github.com/lzt775/quantumn/blob/feature/qlib-integration/docs/%E6%B7%B1%E5%BA%A6%E8%B0%83%E7%A0%94%E4%B8%8E%E4%BB%BB%E5%8A%A1%E6%81%A2%E5%A4%8D.md>`__ · `并行研究与流程导航 <https://github.com/lzt775/quantumn/blob/feature/qlib-integration/docs/%E7%AC%AC%E4%B9%9D%E9%98%B6%E6%AE%B5%E5%B9%B6%E8%A1%8C%E7%A0%94%E7%A9%B6%E4%B8%8E%E6%B5%81%E7%A8%8B%E5%AF%BC%E8%88%AA.md>`__
- `多因子组合研究 <https://github.com/lzt775/quantumn/blob/feature/qlib-integration/docs/%E5%A4%9A%E5%9B%A0%E5%AD%90%E7%BB%84%E5%90%88%E7%A0%94%E7%A9%B6.md>`__ · `ETF 因子检验与训练器对照 <https://github.com/lzt775/quantumn/blob/feature/qlib-integration/docs/ETF%E5%9B%A0%E5%AD%90%E6%A3%80%E9%AA%8C%E4%B8%8E%E8%AE%AD%E7%BB%83%E5%99%A8%E5%AF%B9%E7%85%A7.md>`__ · `研究评审归档与断点恢复 <https://github.com/lzt775/quantumn/blob/feature/qlib-integration/docs/%E7%A0%94%E7%A9%B6%E8%AF%84%E5%AE%A1%E5%BD%92%E6%A1%A3%E4%B8%8E%E6%96%AD%E7%82%B9%E6%81%A2%E5%A4%8D.md>`__
- `引擎来源 <https://github.com/lzt775/quantumn/blob/feature/qlib-integration/engines/README.md>`__ · `Trading 许可 <https://github.com/lzt775/quantumn/blob/feature/qlib-integration/engines/trading/LICENSE>`__ · `RD 许可 <https://github.com/lzt775/quantumn/blob/feature/qlib-integration/engines/rd/LICENSE>`__

----

backtrader
==========

.. image:: https://img.shields.io/pypi/v/backtrader.svg
   :alt: PyPi Version
   :scale: 100%
   :target: https://pypi.python.org/pypi/backtrader/

..  .. image:: https://img.shields.io/pypi/dm/backtrader.svg
       :alt: PyPi Monthly Donwloads
       :scale: 100%
       :target: https://pypi.python.org/pypi/backtrader/

.. image:: https://img.shields.io/pypi/l/backtrader.svg
   :alt: License
   :scale: 100%
   :target: https://github.com/backtrader/backtrader/blob/master/LICENSE
.. image:: https://travis-ci.org/backtrader/backtrader.png?branch=master
   :alt: Travis-ci Build Status
   :scale: 100%
   :target: https://travis-ci.org/backtrader/backtrader
.. image:: https://img.shields.io/pypi/pyversions/backtrader.svg
   :alt: Python versions
   :scale: 100%
   :target: https://pypi.python.org/pypi/backtrader/

**Yahoo API Note**:

  [2018-11-16] After some testing it would seem that data downloads can be
  again relied upon over the web interface (or API ``v7``)

**Tickets**

  The ticket system is (was, actually) more often than not abused to ask for
  advice about samples.

For **feedback/questions/...** use the `Community <https://community.backtrader.com>`_

Here a snippet of a Simple Moving Average CrossOver. It can be done in several
different ways. Use the docs (and examples) Luke!
::

  from datetime import datetime
  import backtrader as bt

  class SmaCross(bt.SignalStrategy):
      def __init__(self):
          sma1, sma2 = bt.ind.SMA(period=10), bt.ind.SMA(period=30)
          crossover = bt.ind.CrossOver(sma1, sma2)
          self.signal_add(bt.SIGNAL_LONG, crossover)

  cerebro = bt.Cerebro()
  cerebro.addstrategy(SmaCross)

  data0 = bt.feeds.YahooFinanceData(dataname='MSFT', fromdate=datetime(2011, 1, 1),
                                    todate=datetime(2012, 12, 31))
  cerebro.adddata(data0)

  cerebro.run()
  cerebro.plot()

Including a full featured chart. Give it a try! This is included in the samples
as ``sigsmacross/sigsmacross2.py``. Along it is ``sigsmacross.py`` which can be
parametrized from the command line.

Features:
=========

Live Trading and backtesting platform written in Python.

  - Live Data Feed and Trading with

    - Interactive Brokers (needs ``IbPy`` and benefits greatly from an
      installed ``pytz``)
    - *Visual Chart* (needs a fork of ``comtypes`` until a pull request is
      integrated in the release and benefits from ``pytz``)
    - *Oanda* (needs ``oandapy``) (REST API Only - v20 did not support
      streaming when implemented)

  - Data feeds from csv/files, online sources or from *pandas* and *blaze*
  - Filters for datas, like breaking a daily bar into chunks to simulate
    intraday or working with Renko bricks
  - Multiple data feeds and multiple strategies supported
  - Multiple timeframes at once
  - Integrated Resampling and Replaying
  - Step by Step backtesting or at once (except in the evaluation of the Strategy)
  - Integrated battery of indicators
  - *TA-Lib* indicator support (needs python *ta-lib* / check the docs)
  - Easy development of custom indicators
  - Analyzers (for example: TimeReturn, Sharpe Ratio, SQN) and ``pyfolio``
    integration (**deprecated**)
  - Flexible definition of commission schemes
  - Integrated broker simulation with *Market*, *Close*, *Limit*, *Stop*,
    *StopLimit*, *StopTrail*, *StopTrailLimit*and *OCO* orders, bracket order,
    slippage, volume filling strategies and continuous cash adjustmet for
    future-like instruments
  - Sizers for automated staking
  - Cheat-on-Close and Cheat-on-Open modes
  - Schedulers
  - Trading Calendars
  - Plotting (requires matplotlib)

Documentation
=============

The blog:

  - `Blog <http://www.backtrader.com/blog>`_

Read the full documentation at:

  - `Documentation <http://www.backtrader.com/docu>`_

List of built-in Indicators (122)

  - `Indicators Reference <http://www.backtrader.com/docu/indautoref.html>`_

Python 2/3 Support
==================

  - Python >= ``3.2``

  - It also works with ``pypy`` and ``pypy3`` (no plotting - ``matplotlib`` is
    not supported under *pypy*)

Installation
============

``backtrader`` is self-contained with no external dependencies (except if you
want to plot)

From *pypi*:

  - ``pip install backtrader``

  - ``pip install backtrader[plotting]``

    If ``matplotlib`` is not installed and you wish to do some plotting

.. note:: The minimum matplotlib version is ``1.4.1``

An example for *IB* Data Feeds/Trading:

  - ``IbPy`` doesn't seem to be in PyPi. Do either::

      pip install git+https://github.com/blampe/IbPy.git

    or (if ``git`` is not available in your system)::

      pip install https://github.com/blampe/IbPy/archive/master.zip

For other functionalities like: ``Visual Chart``, ``Oanda``, ``TA-Lib``, check
the dependencies in the documentation.

From source:

  - Place the *backtrader* directory found in the sources inside your project

Version numbering
=================

X.Y.Z.I

  - X: Major version number. Should stay stable unless something big is changed
    like an overhaul to use ``numpy``
  - Y: Minor version number. To be changed upon adding a complete new feature or
    (god forbids) an incompatible API change.
  - Z: Revision version number. To be changed for documentation updates, small
    changes, small bug fixes
  - I: Number of Indicators already built into the platform
