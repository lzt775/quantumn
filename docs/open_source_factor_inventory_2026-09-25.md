# 开源因子与特征资源盘点

核实日期：2026-09-25。范围：适合个人股票量化研究的代表性资源，并非全网穷尽统计。

“可用”分为：公开公式/代码、当前环境可计算、经过样本外验证。本文只核实前两层中的指定部分，不声称因子有投资收益。

## 资源汇总

| 资源 | 数量口径 | 数据要求与接入判断 | 来源 |
| --- | --- | --- | --- |
| Qlib Alpha158 | 默认 158 个特征；9 个 K 线特征 + 4 个当日价格比值 + 29 类滚动指标 × 5 个窗口 | 开高低收、成交量、VWAP；本机已抽样计算 | [官方源码](https://github.com/microsoft/qlib/blob/main/qlib/contrib/data/loader.py) |
| Qlib Alpha360 | 6 个字段 × 60 个历史位置 = 360 维 | 开高低收、成交量、VWAP；用于模型输入，不是 360 个独立选股逻辑 | [官方源码](https://github.com/microsoft/qlib/blob/main/qlib/contrib/data/loader.py) |
| WorldQuant Alpha101 | 论文公开 101 条公式；第三方实现不保证覆盖完整 | 主要为价量，部分需要行业、市值和横截面处理；须逐项核对 | [原论文](https://arxiv.org/abs/1601.00991)、[ta_cn 社区实现](https://github.com/wukan1986/ta_cn) |
| Alpha191 | 191 条公式编号；具体实现覆盖与一致性需核对 | 价量、成交额/VWAP，部分需基准行情；移植后抽查算子语义 | [ta_cn 社区实现](https://github.com/wukan1986/ta_cn) |
| TA-Lib | 技术指标、形态及数学函数；不当作独立因子数量 | 适合补充 RSI、MACD、ATR 等，接入时转换数据格式 | [官方函数目录](https://ta-lib.org/functions/)、[代码](https://github.com/TA-Lib/ta-lib) |
| pandas-ta-classic | 当前 README 为 284 个去重指标/形态项目，包含工具与数学函数 | 与 TA-Lib 大量重复；当前项目未安装验证 | [项目](https://github.com/xgboosted/pandas-ta-classic) |
| Open Source Asset Pricing | 200+ 学术预测变量；仓库约 300 个 signal 包含对照项，不宜全算有效因子 | 主要面向美股；不少输入依赖 WRDS 等数据权限，移植 A 股要重建数据口径 | [源码和说明](https://github.com/OpenSourceAP/CrossSection)、[作者数据介绍](https://sites.google.com/site/chenandrewy/Data) |

数量不能相加为独立因子总数：同公式多周期展开、跨库重复、指标/算子/序列输入的计数方式不同。公开代码不等于原始行情和财务数据也免费；公开论文公式也不等于机构生产系统开源。Qlib 与 ta_cn 为 MIT，TA-Lib 核心为 BSD-3-Clause，OpenSourceAP 仓库标示 GPL-2.0；实际使用以选定版本 LICENSE 为准。

## 本机验证

- Qlib 版本：0.9.7；使用现有环境与 qlib_data/cn_data，没有安装新库或修改策略。
- 股票：SH600000、SH600519；查询日期：2024-06-03 至 2024-06-07，各 5 个交易日，共 10 行。
- Alpha158：158 列，全部为空的列 0 个，非有限数值单元格 0 个。
- Alpha360：360 列，全部为空的列 0 个，非有限数值单元格 0 个。
- 这是计算链路抽样验证；未覆盖整个股票池、全部年份、停牌缺失、预测力或交易收益。
- 当前项目的因子注册表已有 momentum 和 low_volatility 两项；本次没有将新特征注册为交易策略。

## 优先研究与公式口径

先从当前动量、收益率低波动出发，再研究上涨天数比例、趋势拟合程度、价量相关等特征。Alpha360 适合后续模型输入；Alpha101/191 适合作为逐条复现的扩展来源。

注意 Alpha158 的命名不能仅凭直觉解释：

- ROC20 = 20 日前收盘价 / 当前收盘价；与项目的 当前收盘价 / 20 日前收盘价 - 1 不是同一公式，排序方向也不同。
- STD20 = 20 日收盘价标准差 / 当前收盘价；不是当前项目使用的每日收益率标准差。
- BETA20 = 收盘价对时间的回归斜率 / 当前收盘价；不是相对大盘的市场 beta。
- RANK20 是当前价格在过去窗口内的时间序列排名；不是同一天所有股票的横截面排名。
- Alpha360 的 CLOSE0 等输出可能为常数/近常数，不应解释成独立预测信息。
- 特征评价要匹配实际调仓和执行时点。Qlib 默认训练标签不能未经核对就代替当前月度策略的评价目标。

以下清单直接读取本机安装版本的 loader.get_feature_config() 生成。附录是计算表达式，不含未来收益标签。


## Alpha158 完整清单（158 个）

| 编号 | 名称 | Qlib 表达式 |
| ---: | --- | --- |
| 1 | KMID | `($close-$open)/$open` |
| 2 | KLEN | `($high-$low)/$open` |
| 3 | KMID2 | `($close-$open)/($high-$low+1e-12)` |
| 4 | KUP | `($high-Greater($open, $close))/$open` |
| 5 | KUP2 | `($high-Greater($open, $close))/($high-$low+1e-12)` |
| 6 | KLOW | `(Less($open, $close)-$low)/$open` |
| 7 | KLOW2 | `(Less($open, $close)-$low)/($high-$low+1e-12)` |
| 8 | KSFT | `(2*$close-$high-$low)/$open` |
| 9 | KSFT2 | `(2*$close-$high-$low)/($high-$low+1e-12)` |
| 10 | OPEN0 | `$open/$close` |
| 11 | HIGH0 | `$high/$close` |
| 12 | LOW0 | `$low/$close` |
| 13 | VWAP0 | `$vwap/$close` |
| 14 | ROC5 | `Ref($close, 5)/$close` |
| 15 | ROC10 | `Ref($close, 10)/$close` |
| 16 | ROC20 | `Ref($close, 20)/$close` |
| 17 | ROC30 | `Ref($close, 30)/$close` |
| 18 | ROC60 | `Ref($close, 60)/$close` |
| 19 | MA5 | `Mean($close, 5)/$close` |
| 20 | MA10 | `Mean($close, 10)/$close` |
| 21 | MA20 | `Mean($close, 20)/$close` |
| 22 | MA30 | `Mean($close, 30)/$close` |
| 23 | MA60 | `Mean($close, 60)/$close` |
| 24 | STD5 | `Std($close, 5)/$close` |
| 25 | STD10 | `Std($close, 10)/$close` |
| 26 | STD20 | `Std($close, 20)/$close` |
| 27 | STD30 | `Std($close, 30)/$close` |
| 28 | STD60 | `Std($close, 60)/$close` |
| 29 | BETA5 | `Slope($close, 5)/$close` |
| 30 | BETA10 | `Slope($close, 10)/$close` |
| 31 | BETA20 | `Slope($close, 20)/$close` |
| 32 | BETA30 | `Slope($close, 30)/$close` |
| 33 | BETA60 | `Slope($close, 60)/$close` |
| 34 | RSQR5 | `Rsquare($close, 5)` |
| 35 | RSQR10 | `Rsquare($close, 10)` |
| 36 | RSQR20 | `Rsquare($close, 20)` |
| 37 | RSQR30 | `Rsquare($close, 30)` |
| 38 | RSQR60 | `Rsquare($close, 60)` |
| 39 | RESI5 | `Resi($close, 5)/$close` |
| 40 | RESI10 | `Resi($close, 10)/$close` |
| 41 | RESI20 | `Resi($close, 20)/$close` |
| 42 | RESI30 | `Resi($close, 30)/$close` |
| 43 | RESI60 | `Resi($close, 60)/$close` |
| 44 | MAX5 | `Max($high, 5)/$close` |
| 45 | MAX10 | `Max($high, 10)/$close` |
| 46 | MAX20 | `Max($high, 20)/$close` |
| 47 | MAX30 | `Max($high, 30)/$close` |
| 48 | MAX60 | `Max($high, 60)/$close` |
| 49 | MIN5 | `Min($low, 5)/$close` |
| 50 | MIN10 | `Min($low, 10)/$close` |
| 51 | MIN20 | `Min($low, 20)/$close` |
| 52 | MIN30 | `Min($low, 30)/$close` |
| 53 | MIN60 | `Min($low, 60)/$close` |
| 54 | QTLU5 | `Quantile($close, 5, 0.8)/$close` |
| 55 | QTLU10 | `Quantile($close, 10, 0.8)/$close` |
| 56 | QTLU20 | `Quantile($close, 20, 0.8)/$close` |
| 57 | QTLU30 | `Quantile($close, 30, 0.8)/$close` |
| 58 | QTLU60 | `Quantile($close, 60, 0.8)/$close` |
| 59 | QTLD5 | `Quantile($close, 5, 0.2)/$close` |
| 60 | QTLD10 | `Quantile($close, 10, 0.2)/$close` |
| 61 | QTLD20 | `Quantile($close, 20, 0.2)/$close` |
| 62 | QTLD30 | `Quantile($close, 30, 0.2)/$close` |
| 63 | QTLD60 | `Quantile($close, 60, 0.2)/$close` |
| 64 | RANK5 | `Rank($close, 5)` |
| 65 | RANK10 | `Rank($close, 10)` |
| 66 | RANK20 | `Rank($close, 20)` |
| 67 | RANK30 | `Rank($close, 30)` |
| 68 | RANK60 | `Rank($close, 60)` |
| 69 | RSV5 | `($close-Min($low, 5))/(Max($high, 5)-Min($low, 5)+1e-12)` |
| 70 | RSV10 | `($close-Min($low, 10))/(Max($high, 10)-Min($low, 10)+1e-12)` |
| 71 | RSV20 | `($close-Min($low, 20))/(Max($high, 20)-Min($low, 20)+1e-12)` |
| 72 | RSV30 | `($close-Min($low, 30))/(Max($high, 30)-Min($low, 30)+1e-12)` |
| 73 | RSV60 | `($close-Min($low, 60))/(Max($high, 60)-Min($low, 60)+1e-12)` |
| 74 | IMAX5 | `IdxMax($high, 5)/5` |
| 75 | IMAX10 | `IdxMax($high, 10)/10` |
| 76 | IMAX20 | `IdxMax($high, 20)/20` |
| 77 | IMAX30 | `IdxMax($high, 30)/30` |
| 78 | IMAX60 | `IdxMax($high, 60)/60` |
| 79 | IMIN5 | `IdxMin($low, 5)/5` |
| 80 | IMIN10 | `IdxMin($low, 10)/10` |
| 81 | IMIN20 | `IdxMin($low, 20)/20` |
| 82 | IMIN30 | `IdxMin($low, 30)/30` |
| 83 | IMIN60 | `IdxMin($low, 60)/60` |
| 84 | IMXD5 | `(IdxMax($high, 5)-IdxMin($low, 5))/5` |
| 85 | IMXD10 | `(IdxMax($high, 10)-IdxMin($low, 10))/10` |
| 86 | IMXD20 | `(IdxMax($high, 20)-IdxMin($low, 20))/20` |
| 87 | IMXD30 | `(IdxMax($high, 30)-IdxMin($low, 30))/30` |
| 88 | IMXD60 | `(IdxMax($high, 60)-IdxMin($low, 60))/60` |
| 89 | CORR5 | `Corr($close, Log($volume+1), 5)` |
| 90 | CORR10 | `Corr($close, Log($volume+1), 10)` |
| 91 | CORR20 | `Corr($close, Log($volume+1), 20)` |
| 92 | CORR30 | `Corr($close, Log($volume+1), 30)` |
| 93 | CORR60 | `Corr($close, Log($volume+1), 60)` |
| 94 | CORD5 | `Corr($close/Ref($close,1), Log($volume/Ref($volume, 1)+1), 5)` |
| 95 | CORD10 | `Corr($close/Ref($close,1), Log($volume/Ref($volume, 1)+1), 10)` |
| 96 | CORD20 | `Corr($close/Ref($close,1), Log($volume/Ref($volume, 1)+1), 20)` |
| 97 | CORD30 | `Corr($close/Ref($close,1), Log($volume/Ref($volume, 1)+1), 30)` |
| 98 | CORD60 | `Corr($close/Ref($close,1), Log($volume/Ref($volume, 1)+1), 60)` |
| 99 | CNTP5 | `Mean($close>Ref($close, 1), 5)` |
| 100 | CNTP10 | `Mean($close>Ref($close, 1), 10)` |
| 101 | CNTP20 | `Mean($close>Ref($close, 1), 20)` |
| 102 | CNTP30 | `Mean($close>Ref($close, 1), 30)` |
| 103 | CNTP60 | `Mean($close>Ref($close, 1), 60)` |
| 104 | CNTN5 | `Mean($close<Ref($close, 1), 5)` |
| 105 | CNTN10 | `Mean($close<Ref($close, 1), 10)` |
| 106 | CNTN20 | `Mean($close<Ref($close, 1), 20)` |
| 107 | CNTN30 | `Mean($close<Ref($close, 1), 30)` |
| 108 | CNTN60 | `Mean($close<Ref($close, 1), 60)` |
| 109 | CNTD5 | `Mean($close>Ref($close, 1), 5)-Mean($close<Ref($close, 1), 5)` |
| 110 | CNTD10 | `Mean($close>Ref($close, 1), 10)-Mean($close<Ref($close, 1), 10)` |
| 111 | CNTD20 | `Mean($close>Ref($close, 1), 20)-Mean($close<Ref($close, 1), 20)` |
| 112 | CNTD30 | `Mean($close>Ref($close, 1), 30)-Mean($close<Ref($close, 1), 30)` |
| 113 | CNTD60 | `Mean($close>Ref($close, 1), 60)-Mean($close<Ref($close, 1), 60)` |
| 114 | SUMP5 | `Sum(Greater($close-Ref($close, 1), 0), 5)/(Sum(Abs($close-Ref($close, 1)), 5)+1e-12)` |
| 115 | SUMP10 | `Sum(Greater($close-Ref($close, 1), 0), 10)/(Sum(Abs($close-Ref($close, 1)), 10)+1e-12)` |
| 116 | SUMP20 | `Sum(Greater($close-Ref($close, 1), 0), 20)/(Sum(Abs($close-Ref($close, 1)), 20)+1e-12)` |
| 117 | SUMP30 | `Sum(Greater($close-Ref($close, 1), 0), 30)/(Sum(Abs($close-Ref($close, 1)), 30)+1e-12)` |
| 118 | SUMP60 | `Sum(Greater($close-Ref($close, 1), 0), 60)/(Sum(Abs($close-Ref($close, 1)), 60)+1e-12)` |
| 119 | SUMN5 | `Sum(Greater(Ref($close, 1)-$close, 0), 5)/(Sum(Abs($close-Ref($close, 1)), 5)+1e-12)` |
| 120 | SUMN10 | `Sum(Greater(Ref($close, 1)-$close, 0), 10)/(Sum(Abs($close-Ref($close, 1)), 10)+1e-12)` |
| 121 | SUMN20 | `Sum(Greater(Ref($close, 1)-$close, 0), 20)/(Sum(Abs($close-Ref($close, 1)), 20)+1e-12)` |
| 122 | SUMN30 | `Sum(Greater(Ref($close, 1)-$close, 0), 30)/(Sum(Abs($close-Ref($close, 1)), 30)+1e-12)` |
| 123 | SUMN60 | `Sum(Greater(Ref($close, 1)-$close, 0), 60)/(Sum(Abs($close-Ref($close, 1)), 60)+1e-12)` |
| 124 | SUMD5 | `(Sum(Greater($close-Ref($close, 1), 0), 5)-Sum(Greater(Ref($close, 1)-$close, 0), 5))/(Sum(Abs($close-Ref($close, 1)), 5)+1e-12)` |
| 125 | SUMD10 | `(Sum(Greater($close-Ref($close, 1), 0), 10)-Sum(Greater(Ref($close, 1)-$close, 0), 10))/(Sum(Abs($close-Ref($close, 1)), 10)+1e-12)` |
| 126 | SUMD20 | `(Sum(Greater($close-Ref($close, 1), 0), 20)-Sum(Greater(Ref($close, 1)-$close, 0), 20))/(Sum(Abs($close-Ref($close, 1)), 20)+1e-12)` |
| 127 | SUMD30 | `(Sum(Greater($close-Ref($close, 1), 0), 30)-Sum(Greater(Ref($close, 1)-$close, 0), 30))/(Sum(Abs($close-Ref($close, 1)), 30)+1e-12)` |
| 128 | SUMD60 | `(Sum(Greater($close-Ref($close, 1), 0), 60)-Sum(Greater(Ref($close, 1)-$close, 0), 60))/(Sum(Abs($close-Ref($close, 1)), 60)+1e-12)` |
| 129 | VMA5 | `Mean($volume, 5)/($volume+1e-12)` |
| 130 | VMA10 | `Mean($volume, 10)/($volume+1e-12)` |
| 131 | VMA20 | `Mean($volume, 20)/($volume+1e-12)` |
| 132 | VMA30 | `Mean($volume, 30)/($volume+1e-12)` |
| 133 | VMA60 | `Mean($volume, 60)/($volume+1e-12)` |
| 134 | VSTD5 | `Std($volume, 5)/($volume+1e-12)` |
| 135 | VSTD10 | `Std($volume, 10)/($volume+1e-12)` |
| 136 | VSTD20 | `Std($volume, 20)/($volume+1e-12)` |
| 137 | VSTD30 | `Std($volume, 30)/($volume+1e-12)` |
| 138 | VSTD60 | `Std($volume, 60)/($volume+1e-12)` |
| 139 | WVMA5 | `Std(Abs($close/Ref($close, 1)-1)*$volume, 5)/(Mean(Abs($close/Ref($close, 1)-1)*$volume, 5)+1e-12)` |
| 140 | WVMA10 | `Std(Abs($close/Ref($close, 1)-1)*$volume, 10)/(Mean(Abs($close/Ref($close, 1)-1)*$volume, 10)+1e-12)` |
| 141 | WVMA20 | `Std(Abs($close/Ref($close, 1)-1)*$volume, 20)/(Mean(Abs($close/Ref($close, 1)-1)*$volume, 20)+1e-12)` |
| 142 | WVMA30 | `Std(Abs($close/Ref($close, 1)-1)*$volume, 30)/(Mean(Abs($close/Ref($close, 1)-1)*$volume, 30)+1e-12)` |
| 143 | WVMA60 | `Std(Abs($close/Ref($close, 1)-1)*$volume, 60)/(Mean(Abs($close/Ref($close, 1)-1)*$volume, 60)+1e-12)` |
| 144 | VSUMP5 | `Sum(Greater($volume-Ref($volume, 1), 0), 5)/(Sum(Abs($volume-Ref($volume, 1)), 5)+1e-12)` |
| 145 | VSUMP10 | `Sum(Greater($volume-Ref($volume, 1), 0), 10)/(Sum(Abs($volume-Ref($volume, 1)), 10)+1e-12)` |
| 146 | VSUMP20 | `Sum(Greater($volume-Ref($volume, 1), 0), 20)/(Sum(Abs($volume-Ref($volume, 1)), 20)+1e-12)` |
| 147 | VSUMP30 | `Sum(Greater($volume-Ref($volume, 1), 0), 30)/(Sum(Abs($volume-Ref($volume, 1)), 30)+1e-12)` |
| 148 | VSUMP60 | `Sum(Greater($volume-Ref($volume, 1), 0), 60)/(Sum(Abs($volume-Ref($volume, 1)), 60)+1e-12)` |
| 149 | VSUMN5 | `Sum(Greater(Ref($volume, 1)-$volume, 0), 5)/(Sum(Abs($volume-Ref($volume, 1)), 5)+1e-12)` |
| 150 | VSUMN10 | `Sum(Greater(Ref($volume, 1)-$volume, 0), 10)/(Sum(Abs($volume-Ref($volume, 1)), 10)+1e-12)` |
| 151 | VSUMN20 | `Sum(Greater(Ref($volume, 1)-$volume, 0), 20)/(Sum(Abs($volume-Ref($volume, 1)), 20)+1e-12)` |
| 152 | VSUMN30 | `Sum(Greater(Ref($volume, 1)-$volume, 0), 30)/(Sum(Abs($volume-Ref($volume, 1)), 30)+1e-12)` |
| 153 | VSUMN60 | `Sum(Greater(Ref($volume, 1)-$volume, 0), 60)/(Sum(Abs($volume-Ref($volume, 1)), 60)+1e-12)` |
| 154 | VSUMD5 | `(Sum(Greater($volume-Ref($volume, 1), 0), 5)-Sum(Greater(Ref($volume, 1)-$volume, 0), 5))/(Sum(Abs($volume-Ref($volume, 1)), 5)+1e-12)` |
| 155 | VSUMD10 | `(Sum(Greater($volume-Ref($volume, 1), 0), 10)-Sum(Greater(Ref($volume, 1)-$volume, 0), 10))/(Sum(Abs($volume-Ref($volume, 1)), 10)+1e-12)` |
| 156 | VSUMD20 | `(Sum(Greater($volume-Ref($volume, 1), 0), 20)-Sum(Greater(Ref($volume, 1)-$volume, 0), 20))/(Sum(Abs($volume-Ref($volume, 1)), 20)+1e-12)` |
| 157 | VSUMD30 | `(Sum(Greater($volume-Ref($volume, 1), 0), 30)-Sum(Greater(Ref($volume, 1)-$volume, 0), 30))/(Sum(Abs($volume-Ref($volume, 1)), 30)+1e-12)` |
| 158 | VSUMD60 | `(Sum(Greater($volume-Ref($volume, 1), 0), 60)-Sum(Greater(Ref($volume, 1)-$volume, 0), 60))/(Sum(Abs($volume-Ref($volume, 1)), 60)+1e-12)` |

## Alpha360 完整清单（360 个）

| 编号 | 名称 | Qlib 表达式 |
| ---: | --- | --- |
| 1 | CLOSE59 | `Ref($close, 59)/$close` |
| 2 | CLOSE58 | `Ref($close, 58)/$close` |
| 3 | CLOSE57 | `Ref($close, 57)/$close` |
| 4 | CLOSE56 | `Ref($close, 56)/$close` |
| 5 | CLOSE55 | `Ref($close, 55)/$close` |
| 6 | CLOSE54 | `Ref($close, 54)/$close` |
| 7 | CLOSE53 | `Ref($close, 53)/$close` |
| 8 | CLOSE52 | `Ref($close, 52)/$close` |
| 9 | CLOSE51 | `Ref($close, 51)/$close` |
| 10 | CLOSE50 | `Ref($close, 50)/$close` |
| 11 | CLOSE49 | `Ref($close, 49)/$close` |
| 12 | CLOSE48 | `Ref($close, 48)/$close` |
| 13 | CLOSE47 | `Ref($close, 47)/$close` |
| 14 | CLOSE46 | `Ref($close, 46)/$close` |
| 15 | CLOSE45 | `Ref($close, 45)/$close` |
| 16 | CLOSE44 | `Ref($close, 44)/$close` |
| 17 | CLOSE43 | `Ref($close, 43)/$close` |
| 18 | CLOSE42 | `Ref($close, 42)/$close` |
| 19 | CLOSE41 | `Ref($close, 41)/$close` |
| 20 | CLOSE40 | `Ref($close, 40)/$close` |
| 21 | CLOSE39 | `Ref($close, 39)/$close` |
| 22 | CLOSE38 | `Ref($close, 38)/$close` |
| 23 | CLOSE37 | `Ref($close, 37)/$close` |
| 24 | CLOSE36 | `Ref($close, 36)/$close` |
| 25 | CLOSE35 | `Ref($close, 35)/$close` |
| 26 | CLOSE34 | `Ref($close, 34)/$close` |
| 27 | CLOSE33 | `Ref($close, 33)/$close` |
| 28 | CLOSE32 | `Ref($close, 32)/$close` |
| 29 | CLOSE31 | `Ref($close, 31)/$close` |
| 30 | CLOSE30 | `Ref($close, 30)/$close` |
| 31 | CLOSE29 | `Ref($close, 29)/$close` |
| 32 | CLOSE28 | `Ref($close, 28)/$close` |
| 33 | CLOSE27 | `Ref($close, 27)/$close` |
| 34 | CLOSE26 | `Ref($close, 26)/$close` |
| 35 | CLOSE25 | `Ref($close, 25)/$close` |
| 36 | CLOSE24 | `Ref($close, 24)/$close` |
| 37 | CLOSE23 | `Ref($close, 23)/$close` |
| 38 | CLOSE22 | `Ref($close, 22)/$close` |
| 39 | CLOSE21 | `Ref($close, 21)/$close` |
| 40 | CLOSE20 | `Ref($close, 20)/$close` |
| 41 | CLOSE19 | `Ref($close, 19)/$close` |
| 42 | CLOSE18 | `Ref($close, 18)/$close` |
| 43 | CLOSE17 | `Ref($close, 17)/$close` |
| 44 | CLOSE16 | `Ref($close, 16)/$close` |
| 45 | CLOSE15 | `Ref($close, 15)/$close` |
| 46 | CLOSE14 | `Ref($close, 14)/$close` |
| 47 | CLOSE13 | `Ref($close, 13)/$close` |
| 48 | CLOSE12 | `Ref($close, 12)/$close` |
| 49 | CLOSE11 | `Ref($close, 11)/$close` |
| 50 | CLOSE10 | `Ref($close, 10)/$close` |
| 51 | CLOSE9 | `Ref($close, 9)/$close` |
| 52 | CLOSE8 | `Ref($close, 8)/$close` |
| 53 | CLOSE7 | `Ref($close, 7)/$close` |
| 54 | CLOSE6 | `Ref($close, 6)/$close` |
| 55 | CLOSE5 | `Ref($close, 5)/$close` |
| 56 | CLOSE4 | `Ref($close, 4)/$close` |
| 57 | CLOSE3 | `Ref($close, 3)/$close` |
| 58 | CLOSE2 | `Ref($close, 2)/$close` |
| 59 | CLOSE1 | `Ref($close, 1)/$close` |
| 60 | CLOSE0 | `$close/$close` |
| 61 | OPEN59 | `Ref($open, 59)/$close` |
| 62 | OPEN58 | `Ref($open, 58)/$close` |
| 63 | OPEN57 | `Ref($open, 57)/$close` |
| 64 | OPEN56 | `Ref($open, 56)/$close` |
| 65 | OPEN55 | `Ref($open, 55)/$close` |
| 66 | OPEN54 | `Ref($open, 54)/$close` |
| 67 | OPEN53 | `Ref($open, 53)/$close` |
| 68 | OPEN52 | `Ref($open, 52)/$close` |
| 69 | OPEN51 | `Ref($open, 51)/$close` |
| 70 | OPEN50 | `Ref($open, 50)/$close` |
| 71 | OPEN49 | `Ref($open, 49)/$close` |
| 72 | OPEN48 | `Ref($open, 48)/$close` |
| 73 | OPEN47 | `Ref($open, 47)/$close` |
| 74 | OPEN46 | `Ref($open, 46)/$close` |
| 75 | OPEN45 | `Ref($open, 45)/$close` |
| 76 | OPEN44 | `Ref($open, 44)/$close` |
| 77 | OPEN43 | `Ref($open, 43)/$close` |
| 78 | OPEN42 | `Ref($open, 42)/$close` |
| 79 | OPEN41 | `Ref($open, 41)/$close` |
| 80 | OPEN40 | `Ref($open, 40)/$close` |
| 81 | OPEN39 | `Ref($open, 39)/$close` |
| 82 | OPEN38 | `Ref($open, 38)/$close` |
| 83 | OPEN37 | `Ref($open, 37)/$close` |
| 84 | OPEN36 | `Ref($open, 36)/$close` |
| 85 | OPEN35 | `Ref($open, 35)/$close` |
| 86 | OPEN34 | `Ref($open, 34)/$close` |
| 87 | OPEN33 | `Ref($open, 33)/$close` |
| 88 | OPEN32 | `Ref($open, 32)/$close` |
| 89 | OPEN31 | `Ref($open, 31)/$close` |
| 90 | OPEN30 | `Ref($open, 30)/$close` |
| 91 | OPEN29 | `Ref($open, 29)/$close` |
| 92 | OPEN28 | `Ref($open, 28)/$close` |
| 93 | OPEN27 | `Ref($open, 27)/$close` |
| 94 | OPEN26 | `Ref($open, 26)/$close` |
| 95 | OPEN25 | `Ref($open, 25)/$close` |
| 96 | OPEN24 | `Ref($open, 24)/$close` |
| 97 | OPEN23 | `Ref($open, 23)/$close` |
| 98 | OPEN22 | `Ref($open, 22)/$close` |
| 99 | OPEN21 | `Ref($open, 21)/$close` |
| 100 | OPEN20 | `Ref($open, 20)/$close` |
| 101 | OPEN19 | `Ref($open, 19)/$close` |
| 102 | OPEN18 | `Ref($open, 18)/$close` |
| 103 | OPEN17 | `Ref($open, 17)/$close` |
| 104 | OPEN16 | `Ref($open, 16)/$close` |
| 105 | OPEN15 | `Ref($open, 15)/$close` |
| 106 | OPEN14 | `Ref($open, 14)/$close` |
| 107 | OPEN13 | `Ref($open, 13)/$close` |
| 108 | OPEN12 | `Ref($open, 12)/$close` |
| 109 | OPEN11 | `Ref($open, 11)/$close` |
| 110 | OPEN10 | `Ref($open, 10)/$close` |
| 111 | OPEN9 | `Ref($open, 9)/$close` |
| 112 | OPEN8 | `Ref($open, 8)/$close` |
| 113 | OPEN7 | `Ref($open, 7)/$close` |
| 114 | OPEN6 | `Ref($open, 6)/$close` |
| 115 | OPEN5 | `Ref($open, 5)/$close` |
| 116 | OPEN4 | `Ref($open, 4)/$close` |
| 117 | OPEN3 | `Ref($open, 3)/$close` |
| 118 | OPEN2 | `Ref($open, 2)/$close` |
| 119 | OPEN1 | `Ref($open, 1)/$close` |
| 120 | OPEN0 | `$open/$close` |
| 121 | HIGH59 | `Ref($high, 59)/$close` |
| 122 | HIGH58 | `Ref($high, 58)/$close` |
| 123 | HIGH57 | `Ref($high, 57)/$close` |
| 124 | HIGH56 | `Ref($high, 56)/$close` |
| 125 | HIGH55 | `Ref($high, 55)/$close` |
| 126 | HIGH54 | `Ref($high, 54)/$close` |
| 127 | HIGH53 | `Ref($high, 53)/$close` |
| 128 | HIGH52 | `Ref($high, 52)/$close` |
| 129 | HIGH51 | `Ref($high, 51)/$close` |
| 130 | HIGH50 | `Ref($high, 50)/$close` |
| 131 | HIGH49 | `Ref($high, 49)/$close` |
| 132 | HIGH48 | `Ref($high, 48)/$close` |
| 133 | HIGH47 | `Ref($high, 47)/$close` |
| 134 | HIGH46 | `Ref($high, 46)/$close` |
| 135 | HIGH45 | `Ref($high, 45)/$close` |
| 136 | HIGH44 | `Ref($high, 44)/$close` |
| 137 | HIGH43 | `Ref($high, 43)/$close` |
| 138 | HIGH42 | `Ref($high, 42)/$close` |
| 139 | HIGH41 | `Ref($high, 41)/$close` |
| 140 | HIGH40 | `Ref($high, 40)/$close` |
| 141 | HIGH39 | `Ref($high, 39)/$close` |
| 142 | HIGH38 | `Ref($high, 38)/$close` |
| 143 | HIGH37 | `Ref($high, 37)/$close` |
| 144 | HIGH36 | `Ref($high, 36)/$close` |
| 145 | HIGH35 | `Ref($high, 35)/$close` |
| 146 | HIGH34 | `Ref($high, 34)/$close` |
| 147 | HIGH33 | `Ref($high, 33)/$close` |
| 148 | HIGH32 | `Ref($high, 32)/$close` |
| 149 | HIGH31 | `Ref($high, 31)/$close` |
| 150 | HIGH30 | `Ref($high, 30)/$close` |
| 151 | HIGH29 | `Ref($high, 29)/$close` |
| 152 | HIGH28 | `Ref($high, 28)/$close` |
| 153 | HIGH27 | `Ref($high, 27)/$close` |
| 154 | HIGH26 | `Ref($high, 26)/$close` |
| 155 | HIGH25 | `Ref($high, 25)/$close` |
| 156 | HIGH24 | `Ref($high, 24)/$close` |
| 157 | HIGH23 | `Ref($high, 23)/$close` |
| 158 | HIGH22 | `Ref($high, 22)/$close` |
| 159 | HIGH21 | `Ref($high, 21)/$close` |
| 160 | HIGH20 | `Ref($high, 20)/$close` |
| 161 | HIGH19 | `Ref($high, 19)/$close` |
| 162 | HIGH18 | `Ref($high, 18)/$close` |
| 163 | HIGH17 | `Ref($high, 17)/$close` |
| 164 | HIGH16 | `Ref($high, 16)/$close` |
| 165 | HIGH15 | `Ref($high, 15)/$close` |
| 166 | HIGH14 | `Ref($high, 14)/$close` |
| 167 | HIGH13 | `Ref($high, 13)/$close` |
| 168 | HIGH12 | `Ref($high, 12)/$close` |
| 169 | HIGH11 | `Ref($high, 11)/$close` |
| 170 | HIGH10 | `Ref($high, 10)/$close` |
| 171 | HIGH9 | `Ref($high, 9)/$close` |
| 172 | HIGH8 | `Ref($high, 8)/$close` |
| 173 | HIGH7 | `Ref($high, 7)/$close` |
| 174 | HIGH6 | `Ref($high, 6)/$close` |
| 175 | HIGH5 | `Ref($high, 5)/$close` |
| 176 | HIGH4 | `Ref($high, 4)/$close` |
| 177 | HIGH3 | `Ref($high, 3)/$close` |
| 178 | HIGH2 | `Ref($high, 2)/$close` |
| 179 | HIGH1 | `Ref($high, 1)/$close` |
| 180 | HIGH0 | `$high/$close` |
| 181 | LOW59 | `Ref($low, 59)/$close` |
| 182 | LOW58 | `Ref($low, 58)/$close` |
| 183 | LOW57 | `Ref($low, 57)/$close` |
| 184 | LOW56 | `Ref($low, 56)/$close` |
| 185 | LOW55 | `Ref($low, 55)/$close` |
| 186 | LOW54 | `Ref($low, 54)/$close` |
| 187 | LOW53 | `Ref($low, 53)/$close` |
| 188 | LOW52 | `Ref($low, 52)/$close` |
| 189 | LOW51 | `Ref($low, 51)/$close` |
| 190 | LOW50 | `Ref($low, 50)/$close` |
| 191 | LOW49 | `Ref($low, 49)/$close` |
| 192 | LOW48 | `Ref($low, 48)/$close` |
| 193 | LOW47 | `Ref($low, 47)/$close` |
| 194 | LOW46 | `Ref($low, 46)/$close` |
| 195 | LOW45 | `Ref($low, 45)/$close` |
| 196 | LOW44 | `Ref($low, 44)/$close` |
| 197 | LOW43 | `Ref($low, 43)/$close` |
| 198 | LOW42 | `Ref($low, 42)/$close` |
| 199 | LOW41 | `Ref($low, 41)/$close` |
| 200 | LOW40 | `Ref($low, 40)/$close` |
| 201 | LOW39 | `Ref($low, 39)/$close` |
| 202 | LOW38 | `Ref($low, 38)/$close` |
| 203 | LOW37 | `Ref($low, 37)/$close` |
| 204 | LOW36 | `Ref($low, 36)/$close` |
| 205 | LOW35 | `Ref($low, 35)/$close` |
| 206 | LOW34 | `Ref($low, 34)/$close` |
| 207 | LOW33 | `Ref($low, 33)/$close` |
| 208 | LOW32 | `Ref($low, 32)/$close` |
| 209 | LOW31 | `Ref($low, 31)/$close` |
| 210 | LOW30 | `Ref($low, 30)/$close` |
| 211 | LOW29 | `Ref($low, 29)/$close` |
| 212 | LOW28 | `Ref($low, 28)/$close` |
| 213 | LOW27 | `Ref($low, 27)/$close` |
| 214 | LOW26 | `Ref($low, 26)/$close` |
| 215 | LOW25 | `Ref($low, 25)/$close` |
| 216 | LOW24 | `Ref($low, 24)/$close` |
| 217 | LOW23 | `Ref($low, 23)/$close` |
| 218 | LOW22 | `Ref($low, 22)/$close` |
| 219 | LOW21 | `Ref($low, 21)/$close` |
| 220 | LOW20 | `Ref($low, 20)/$close` |
| 221 | LOW19 | `Ref($low, 19)/$close` |
| 222 | LOW18 | `Ref($low, 18)/$close` |
| 223 | LOW17 | `Ref($low, 17)/$close` |
| 224 | LOW16 | `Ref($low, 16)/$close` |
| 225 | LOW15 | `Ref($low, 15)/$close` |
| 226 | LOW14 | `Ref($low, 14)/$close` |
| 227 | LOW13 | `Ref($low, 13)/$close` |
| 228 | LOW12 | `Ref($low, 12)/$close` |
| 229 | LOW11 | `Ref($low, 11)/$close` |
| 230 | LOW10 | `Ref($low, 10)/$close` |
| 231 | LOW9 | `Ref($low, 9)/$close` |
| 232 | LOW8 | `Ref($low, 8)/$close` |
| 233 | LOW7 | `Ref($low, 7)/$close` |
| 234 | LOW6 | `Ref($low, 6)/$close` |
| 235 | LOW5 | `Ref($low, 5)/$close` |
| 236 | LOW4 | `Ref($low, 4)/$close` |
| 237 | LOW3 | `Ref($low, 3)/$close` |
| 238 | LOW2 | `Ref($low, 2)/$close` |
| 239 | LOW1 | `Ref($low, 1)/$close` |
| 240 | LOW0 | `$low/$close` |
| 241 | VWAP59 | `Ref($vwap, 59)/$close` |
| 242 | VWAP58 | `Ref($vwap, 58)/$close` |
| 243 | VWAP57 | `Ref($vwap, 57)/$close` |
| 244 | VWAP56 | `Ref($vwap, 56)/$close` |
| 245 | VWAP55 | `Ref($vwap, 55)/$close` |
| 246 | VWAP54 | `Ref($vwap, 54)/$close` |
| 247 | VWAP53 | `Ref($vwap, 53)/$close` |
| 248 | VWAP52 | `Ref($vwap, 52)/$close` |
| 249 | VWAP51 | `Ref($vwap, 51)/$close` |
| 250 | VWAP50 | `Ref($vwap, 50)/$close` |
| 251 | VWAP49 | `Ref($vwap, 49)/$close` |
| 252 | VWAP48 | `Ref($vwap, 48)/$close` |
| 253 | VWAP47 | `Ref($vwap, 47)/$close` |
| 254 | VWAP46 | `Ref($vwap, 46)/$close` |
| 255 | VWAP45 | `Ref($vwap, 45)/$close` |
| 256 | VWAP44 | `Ref($vwap, 44)/$close` |
| 257 | VWAP43 | `Ref($vwap, 43)/$close` |
| 258 | VWAP42 | `Ref($vwap, 42)/$close` |
| 259 | VWAP41 | `Ref($vwap, 41)/$close` |
| 260 | VWAP40 | `Ref($vwap, 40)/$close` |
| 261 | VWAP39 | `Ref($vwap, 39)/$close` |
| 262 | VWAP38 | `Ref($vwap, 38)/$close` |
| 263 | VWAP37 | `Ref($vwap, 37)/$close` |
| 264 | VWAP36 | `Ref($vwap, 36)/$close` |
| 265 | VWAP35 | `Ref($vwap, 35)/$close` |
| 266 | VWAP34 | `Ref($vwap, 34)/$close` |
| 267 | VWAP33 | `Ref($vwap, 33)/$close` |
| 268 | VWAP32 | `Ref($vwap, 32)/$close` |
| 269 | VWAP31 | `Ref($vwap, 31)/$close` |
| 270 | VWAP30 | `Ref($vwap, 30)/$close` |
| 271 | VWAP29 | `Ref($vwap, 29)/$close` |
| 272 | VWAP28 | `Ref($vwap, 28)/$close` |
| 273 | VWAP27 | `Ref($vwap, 27)/$close` |
| 274 | VWAP26 | `Ref($vwap, 26)/$close` |
| 275 | VWAP25 | `Ref($vwap, 25)/$close` |
| 276 | VWAP24 | `Ref($vwap, 24)/$close` |
| 277 | VWAP23 | `Ref($vwap, 23)/$close` |
| 278 | VWAP22 | `Ref($vwap, 22)/$close` |
| 279 | VWAP21 | `Ref($vwap, 21)/$close` |
| 280 | VWAP20 | `Ref($vwap, 20)/$close` |
| 281 | VWAP19 | `Ref($vwap, 19)/$close` |
| 282 | VWAP18 | `Ref($vwap, 18)/$close` |
| 283 | VWAP17 | `Ref($vwap, 17)/$close` |
| 284 | VWAP16 | `Ref($vwap, 16)/$close` |
| 285 | VWAP15 | `Ref($vwap, 15)/$close` |
| 286 | VWAP14 | `Ref($vwap, 14)/$close` |
| 287 | VWAP13 | `Ref($vwap, 13)/$close` |
| 288 | VWAP12 | `Ref($vwap, 12)/$close` |
| 289 | VWAP11 | `Ref($vwap, 11)/$close` |
| 290 | VWAP10 | `Ref($vwap, 10)/$close` |
| 291 | VWAP9 | `Ref($vwap, 9)/$close` |
| 292 | VWAP8 | `Ref($vwap, 8)/$close` |
| 293 | VWAP7 | `Ref($vwap, 7)/$close` |
| 294 | VWAP6 | `Ref($vwap, 6)/$close` |
| 295 | VWAP5 | `Ref($vwap, 5)/$close` |
| 296 | VWAP4 | `Ref($vwap, 4)/$close` |
| 297 | VWAP3 | `Ref($vwap, 3)/$close` |
| 298 | VWAP2 | `Ref($vwap, 2)/$close` |
| 299 | VWAP1 | `Ref($vwap, 1)/$close` |
| 300 | VWAP0 | `$vwap/$close` |
| 301 | VOLUME59 | `Ref($volume, 59)/($volume+1e-12)` |
| 302 | VOLUME58 | `Ref($volume, 58)/($volume+1e-12)` |
| 303 | VOLUME57 | `Ref($volume, 57)/($volume+1e-12)` |
| 304 | VOLUME56 | `Ref($volume, 56)/($volume+1e-12)` |
| 305 | VOLUME55 | `Ref($volume, 55)/($volume+1e-12)` |
| 306 | VOLUME54 | `Ref($volume, 54)/($volume+1e-12)` |
| 307 | VOLUME53 | `Ref($volume, 53)/($volume+1e-12)` |
| 308 | VOLUME52 | `Ref($volume, 52)/($volume+1e-12)` |
| 309 | VOLUME51 | `Ref($volume, 51)/($volume+1e-12)` |
| 310 | VOLUME50 | `Ref($volume, 50)/($volume+1e-12)` |
| 311 | VOLUME49 | `Ref($volume, 49)/($volume+1e-12)` |
| 312 | VOLUME48 | `Ref($volume, 48)/($volume+1e-12)` |
| 313 | VOLUME47 | `Ref($volume, 47)/($volume+1e-12)` |
| 314 | VOLUME46 | `Ref($volume, 46)/($volume+1e-12)` |
| 315 | VOLUME45 | `Ref($volume, 45)/($volume+1e-12)` |
| 316 | VOLUME44 | `Ref($volume, 44)/($volume+1e-12)` |
| 317 | VOLUME43 | `Ref($volume, 43)/($volume+1e-12)` |
| 318 | VOLUME42 | `Ref($volume, 42)/($volume+1e-12)` |
| 319 | VOLUME41 | `Ref($volume, 41)/($volume+1e-12)` |
| 320 | VOLUME40 | `Ref($volume, 40)/($volume+1e-12)` |
| 321 | VOLUME39 | `Ref($volume, 39)/($volume+1e-12)` |
| 322 | VOLUME38 | `Ref($volume, 38)/($volume+1e-12)` |
| 323 | VOLUME37 | `Ref($volume, 37)/($volume+1e-12)` |
| 324 | VOLUME36 | `Ref($volume, 36)/($volume+1e-12)` |
| 325 | VOLUME35 | `Ref($volume, 35)/($volume+1e-12)` |
| 326 | VOLUME34 | `Ref($volume, 34)/($volume+1e-12)` |
| 327 | VOLUME33 | `Ref($volume, 33)/($volume+1e-12)` |
| 328 | VOLUME32 | `Ref($volume, 32)/($volume+1e-12)` |
| 329 | VOLUME31 | `Ref($volume, 31)/($volume+1e-12)` |
| 330 | VOLUME30 | `Ref($volume, 30)/($volume+1e-12)` |
| 331 | VOLUME29 | `Ref($volume, 29)/($volume+1e-12)` |
| 332 | VOLUME28 | `Ref($volume, 28)/($volume+1e-12)` |
| 333 | VOLUME27 | `Ref($volume, 27)/($volume+1e-12)` |
| 334 | VOLUME26 | `Ref($volume, 26)/($volume+1e-12)` |
| 335 | VOLUME25 | `Ref($volume, 25)/($volume+1e-12)` |
| 336 | VOLUME24 | `Ref($volume, 24)/($volume+1e-12)` |
| 337 | VOLUME23 | `Ref($volume, 23)/($volume+1e-12)` |
| 338 | VOLUME22 | `Ref($volume, 22)/($volume+1e-12)` |
| 339 | VOLUME21 | `Ref($volume, 21)/($volume+1e-12)` |
| 340 | VOLUME20 | `Ref($volume, 20)/($volume+1e-12)` |
| 341 | VOLUME19 | `Ref($volume, 19)/($volume+1e-12)` |
| 342 | VOLUME18 | `Ref($volume, 18)/($volume+1e-12)` |
| 343 | VOLUME17 | `Ref($volume, 17)/($volume+1e-12)` |
| 344 | VOLUME16 | `Ref($volume, 16)/($volume+1e-12)` |
| 345 | VOLUME15 | `Ref($volume, 15)/($volume+1e-12)` |
| 346 | VOLUME14 | `Ref($volume, 14)/($volume+1e-12)` |
| 347 | VOLUME13 | `Ref($volume, 13)/($volume+1e-12)` |
| 348 | VOLUME12 | `Ref($volume, 12)/($volume+1e-12)` |
| 349 | VOLUME11 | `Ref($volume, 11)/($volume+1e-12)` |
| 350 | VOLUME10 | `Ref($volume, 10)/($volume+1e-12)` |
| 351 | VOLUME9 | `Ref($volume, 9)/($volume+1e-12)` |
| 352 | VOLUME8 | `Ref($volume, 8)/($volume+1e-12)` |
| 353 | VOLUME7 | `Ref($volume, 7)/($volume+1e-12)` |
| 354 | VOLUME6 | `Ref($volume, 6)/($volume+1e-12)` |
| 355 | VOLUME5 | `Ref($volume, 5)/($volume+1e-12)` |
| 356 | VOLUME4 | `Ref($volume, 4)/($volume+1e-12)` |
| 357 | VOLUME3 | `Ref($volume, 3)/($volume+1e-12)` |
| 358 | VOLUME2 | `Ref($volume, 2)/($volume+1e-12)` |
| 359 | VOLUME1 | `Ref($volume, 1)/($volume+1e-12)` |
| 360 | VOLUME0 | `$volume/($volume+1e-12)` |
