# 隔夜弱趋势：正式计算与真实数据研究

日期：2026-09-30。已完成2018—2025实际历史数据计算、预测关系、控制项、弱组过滤诊断及中文图表；尚未做这个候选的组合回测。固定过滤假设未通过筛选，排序信息仍值得作为不同研究假设讨论。

本机[完整图表报告](../outputs/overnight_study_20260930T014746Z_f7d320b3/report.html)、[Markdown结果](../outputs/overnight_study_20260930T014746Z_f7d320b3/report.md)、[比较数据](../outputs/overnight_study_20260930T014746Z_f7d320b3/comparison.csv)、[计算快照](../outputs/overnight_study_20260930T014746Z_f7d320b3/calculation_snapshots.csv)。`outputs/`为本机运行产物，未提交Git；主要结果也记录在[因子挖掘](因子挖掘.md)。

## 固定计算与评价

在月末M评分，使用M-11至M-1的11个完整自然月。每日隔夜比值为当日开盘/上一交易日收盘，所有比值连乘减1，再除以11。`overnight_score`越高表示隔夜走势更强；`weakness_risk`是负分数，越高表示更弱。总趋势、日内趋势使用完全同一窗口；低波动使用截至决策日的20个收盘日收益标准差取负。

股票池由当时沪深300成分决定；历史和未来行情用明确代码查询，避免成分区间截断历史或替换未来样本。窗口所需O/C/V和首日前收盘必须全部有效、正且有限；没有填价。月末须有下一月交易日确认，不能把未结束的样本末尾当作月末。2026仅读取日历确认2025年末，不读取2026报价或绩效。

共同候选取历史输入有效的交集；分组先于未来标签排除。收益标签从下一交易日开盘进入，在其后20个交易日开盘退出，持有路径须有完整有效O/C/V。5日作为辅助，不凭两种跨度的结果选择最佳方案。年度统计要求进入和退出均在同年，跨年标签仍进入全段。

## 结果

| 项目 | 结果 |
| --- | ---: |
| 月末 / 当时成分候选 | 96 / 28,800 |
| 隔夜完整评分 / 共同评分 | 26,449 / 26,389 |
| 20日有效标签 / 有效IC日期 | 26,011 / 95 |
| 隔夜平均20日IC | +0.0442，区间[+0.0197,+0.0655] |
| 同窗口价格趋势 / 低波动IC | +0.0375 / +0.0632 |
| 隔夜减普通趋势IC | +0.0067，区间[-0.0287,+0.0404] |
| 控制价格趋势、低波动后的部分IC | +0.0288，区间[+0.0110,+0.0433] |
| 隔夜年度IC为正 | 6/8年；2021、2022为负 |
| 最弱20%减全池20日收益均值 | -0.283个百分点，区间[-0.702,+0.166] |
| 剩余80%减全池20日收益均值 | +0.071个百分点，区间[-0.041,+0.175] |
| 2025最弱20%减全池 | +0.284个百分点 |

IC是分数排名与后续收益排名的相关性，不是收益率。部分IC是统计关联诊断，未来收益的回归残差不参与历史评分。置信区间使用连续3个月末为区块、2,000次抽样，种子20260930；没有校正既往多次研究。2018—2025已经用于早前研究，属于探索性数据。

**未通过的条件是“最弱20%相对全池更差，区间上界小于0”。** 其余三项固定条件通过，不能因此跳过该失败条件。现阶段保留排序线索，暂停固定20%过滤组合回测，不调阈值寻找更好结果。其他排序、交互或多因子用途需要新的固定假设。

## 可复用模块

| 模块 | 职责 |
| --- | --- |
| [`data/calendar_windows.py`](../src/quantumn/data/calendar_windows.py) | 确认真实月末、精确自然月边界、前缀窗口聚合。 |
| [`data/return_components.py`](../src/quantumn/data/return_components.py) | 用统一价口径拆分隔夜、日内、总收益并生成有效性掩码。 |
| [`data/quote_history.py`](../src/quantumn/data/quote_history.py) | 当前历史成分与明确股票全历史分开读取。 |
| [`factors/monthly_trend.py`](../src/quantumn/factors/monthly_trend.py) | 独立参数结构、完整历史检查、评分和中间值。 |
| [`data/price_basis.py`](../src/quantumn/data/price_basis.py) | 存储收盘与adjclose、factor、change的内部口径审计。 |
| [`factors/incremental.py`](../src/quantumn/factors/incremental.py) | 条件排序相关性、原分组弱端与保留组诊断。 |
| [`workflows/overnight_study.py`](../src/quantumn/workflows/overnight_study.py) | 配置、预登记、共享候选/标签、评价协调与产物保存。 |
| [`reporting/overnight_study.py`](../src/quantumn/reporting/overnight_study.py) | 从已经计算的结果生成图表和说明，无行情查询。 |

复用既有`forward_returns`、`evaluation`、`study_statistics`及`write_evaluation`。通用评价报告兼容`lookback_months`，与日频`lookback_days`分开。候选当前有独立研究入口，未登记到工厂或网页，不自动用于选股交易。

## 价格核对与验证范围

553只股票、1,096,355组连续收盘对，存储归一化收盘与`adjclose`收益最大误差3.87e-7、比例误差1.15e-7。`change`对应还原收盘收益，最大误差2.09e-7；不能与复权收盘收益混用。本轮使用现有统一复权开盘/收盘，没有再次复权。记录的271,738个`factor`变动股票日含小幅变动及可能舍入影响，不代表相同数量的分红、拆股。没有逐笔独立核验交易所公司行动，也不宣称论文股息处理已精确复现。

进一步检查复权因子变动日，发现SH600745在2025-10-14、SZ302132在2025-02-24的存储收盘收益约+93.50%、+488.51%，还原收盘收益分别约-9.99%、-1.52%。这些极端变动尚未独立核验；不能单凭`adjclose`一致就认定真实。逐条检查本次有效长窗口评分和主跨度持有标签：这两个事件进入的有效评分、20日收益路径均为0，因此不影响本轮主结果。审计标记不是用未来信息选择股票，也未改写原评分或结果，详见[极端价格影响检查](../outputs/overnight_study_20260930T014746Z_f7d320b3/extreme_price_review.json)。

- 7,200条旧二进制试算与正式模块核对，6,988条有效，最大评分误差7.39e-16。
- 原始二进制独立直接乘积核对96条评分，最大误差3.42e-16；直接开盘比值及缺价状态核对115条标签，其中95条有效、10条未来日历不足、10条行情缺失，最大有效标签误差9.71e-17。
- 保存4,426个实际输入文件SHA；这是运行后输入记录，不声称已经检查运行前后每个文件不变。实际运行源码SHA在前后相同。
- 新增5个计算测试方法通过，既有6个评价回归方法通过；参数化子用例属于对应方法，未另算数量。
- 真实历史研究已完成，未进行这个候选的账户模拟、真实下单或券商业务验证。

原始审计：[价格口径](../outputs/overnight_study_20260930T014746Z_f7d320b3/price_basis.json)、[独立数据抽查](../outputs/overnight_study_20260930T014746Z_f7d320b3/actual_data_checks.json)、[完整历史覆盖](../outputs/overnight_study_20260930T014746Z_f7d320b3/coverage.csv)、[预登记](../outputs/overnight_study_20260930T014746Z_f7d320b3/pre_registered.json)。

## 小白Debug入口

结果已经生成，用户无需自己运行。希望跟代码学习时，PyCharm用现有Conda解释器，脚本设为`E:/qutumn/scripts/run_overnight_study.py`，参数为`--config configs/overnight_study.toml`，工作目录为`E:/qutumn`。

按顺序在`read_monthly_history`返回后查看`history.decisions`和`history.candidates`；在`calculate_monthly_trends`查看一个股票的`first/stop`边界、`complete_counts`及`overnight_log_return`；评分输出看`calculated.values`，未来标签看`labels`，结果看`results['overnight'].by_date`。分数和未来标签分开，可直观看到历史输入不使用后续价格。

复现当前固定实验：

```powershell
conda activate qutumn-qlib
python scripts/run_overnight_study.py --config configs/overnight_study.toml
```

每次写入新目录，保留已有结果。公式、窗口或用法变更都构成另一项研究，需要新的假设记录与数据使用说明。
