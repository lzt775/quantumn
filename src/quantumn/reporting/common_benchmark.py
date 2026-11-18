"""Render the matched comparison using only its saved data."""

import html
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter, StrMethodFormatter
import numpy as np
import pandas as pd


LABELS = {"pool_equal": "同池等权", "low_volatility": "低波动前30只",
          "stable_strength": "稳定强势前30只", "index": "沪深300指数"}
COLORS = {"pool_equal": "#147b73", "low_volatility": "#b6641b",
          "stable_strength": "#315bc0", "index": "#576579"}
PORTFOLIOS = tuple(LABELS)[:-1]


def _figures(root: Path, metrics: pd.DataFrame, prediction: pd.DataFrame) -> list[str]:
    plt.rcParams.update({"font.sans-serif": ["Microsoft YaHei", "SimHei", "DejaVu Sans"],
                         "axes.unicode_minus": False, "axes.spines.top": False,
                         "axes.spines.right": False, "axes.titlelocation": "left"})
    daily = pd.read_csv(root / "daily_comparison.csv", parse_dates=["date"])
    fig, axes = plt.subplots(2, 1, figsize=(11.6, 7), sharex=True, layout="constrained",
                             gridspec_kw={"height_ratios": [1.6, 1]})
    for key, label in LABELS.items():
        path = daily.loc[daily.strategy.eq(key)]
        style = {"color": COLORS[key], "linestyle": "--" if key == "index" else "-", "linewidth": 1.45}
        axes[0].plot(path.date, path.equity, label=label, **style)
        axes[1].plot(path.date, path.drawdown, **style)
    axes[0].set_title("同一时间和费用假设下的账户比较", fontsize=16)
    axes[0].set_ylabel("扣费净值（起点 1）")
    axes[0].legend(ncol=4, loc="upper left", frameon=False, fontsize=9)
    axes[0].axhline(1., linewidth=.6, color="#a8aeb8")
    axes[1].set_ylabel("从历史峰值回撤")
    axes[1].yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    axes[1].set_xlim(daily.date.min() - pd.Timedelta(days=10), daily.date.max() + pd.Timedelta(days=10))
    axes[1].set_xlabel("2018—2026 已见历史；2026 截至 9 月 23 日。指数为报价参照。")
    for ax in axes:
        ax.grid(axis="y", linewidth=.55, alpha=.28)
    fig.savefig(root / "01_equity_drawdown.png", dpi=170)
    plt.close(fig)

    annual = metrics.loc[metrics.period.str.fullmatch(r"\d{4}")]
    years = sorted(annual.period.unique())
    x = np.arange(len(years))
    fig, axes = plt.subplots(2, 1, figsize=(11.6, 6.8), sharex=True, layout="constrained")
    for offset, key in enumerate(PORTFOLIOS):
        data = annual.loc[annual.strategy.eq(key)].set_index("period").reindex(years)
        style = {"width": .24, "color": COLORS[key], "label": LABELS[key]}
        axes[0].bar(x + (offset - 1) * .24, data.net_excess_vs_index * 100, **style)
        axes[1].bar(x + (offset - 1) * .24, data.total_cost / 10000, **style)
    axes[0].set_title("逐年扣费超额与模拟费用", fontsize=16)
    axes[0].set_ylabel("净收益减指数（百分点）")
    axes[0].axhline(0, color="#576579", linewidth=.75)
    axes[0].legend(ncol=3, frameon=False, loc="upper left", fontsize=9)
    axes[1].set_ylabel("实际扣费（万元）")
    axes[1].set_xticks(x, ["2026*" if y == "2026" else y for y in years])
    axes[1].set_xlabel("年度收益来自连续账户；* 只统计至 9 月 23 日。")
    for ax in axes:
        ax.grid(axis="y", linewidth=.55, alpha=.28)
    fig.savefig(root / "02_annual_excess_and_fees.png", dpi=170)
    plt.close(fig)

    execution = pd.read_csv(root / "execution_by_rebalance.csv", parse_dates=["effective_date"])
    pool = execution.loc[execution.strategy.eq("pool_equal")]
    fig, axes = plt.subplots(1, 2, figsize=(11.6, 4.6), layout="constrained")
    group_axis, fill_axis = axes
    for offset, key in enumerate(("low_volatility", "stable_strength")):
        row = prediction.loc[prediction.strategy.eq(key) & prediction.period.eq("all")].iloc[0]
        group_axis.bar(np.arange(1, 6) + (offset - .5) * .34,
                       [row[f"group_{i}_mean_return"] for i in range(1, 6)], .34,
                       color=COLORS[key], label=LABELS[key].removesuffix("前30只"))
    group_axis.set_title("因子分组：未来 20 日收益")
    group_axis.set_xticks(np.arange(1, 6), ["低分", "第2组", "第3组", "第4组", "高分"])
    group_axis.set_ylabel("未扣费的平均标签收益")
    group_axis.yaxis.set_major_formatter(PercentFormatter(1, decimals=1))
    group_axis.legend(frameon=False, fontsize=9)
    fill_axis.plot(pool.effective_date, pool.target_stock_count, color=COLORS["index"], linestyle="--",
                   label="计划买入的候选数")
    fill_axis.plot(pool.effective_date, pool.target_stocks_held, color=COLORS["pool_equal"],
                   label="调仓日收盘已持有的目标股")
    fill_axis.set_title("同池等权：计划与实际持仓")
    fill_axis.set_ylabel("股票数量")
    fill_axis.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    fill_axis.set_xlim(pool.effective_date.min() - pd.Timedelta(days=10),
                       pool.effective_date.max() + pd.Timedelta(days=10))
    fill_axis.legend(frameon=False, fontsize=9)
    for ax in axes:
        ax.grid(axis="y", linewidth=.55, alpha=.28)
    fig.savefig(root / "03_prediction_and_execution.png", dpi=170)
    plt.close(fig)
    return ["01_equity_drawdown.png", "02_annual_excess_and_fees.png", "03_prediction_and_execution.png"]


def _format_table(metrics: pd.DataFrame, period: str) -> pd.DataFrame:
    frame = metrics.loc[metrics.period.eq(period)].set_index("strategy").reindex(LABELS)
    return pd.DataFrame({"方案": list(LABELS.values()), "累计净收益": frame.total_return.map("{:+.2%}".format).to_numpy(),
                         "最大回撤": frame.max_drawdown.map("{:.2%}".format).to_numpy(),
                         "相对指数（百分点）": frame.net_excess_vs_index.mul(100).map("{:+.2f}".format).to_numpy(),
                         "相对等权（百分点）": frame.net_excess_vs_pool.mul(100).map("{:+.2f}".format).to_numpy(),
                         "费用（元）": frame.total_cost.map(lambda v: f"{v:,.0f}" if pd.notna(v) else "—").to_numpy(),
                         "日均现金": frame.mean_cash_weight.map(lambda v: f"{v:.2%}" if pd.notna(v) else "—").to_numpy()})


def _markdown(table: pd.DataFrame) -> str:
    return "\n".join(["| " + " | ".join(table.columns) + " |", "| " + " | ".join(["---"] * len(table.columns)) + " |",
                      *("| " + " | ".join(map(str, row)) + " |" for row in table.itertuples(index=False, name=None))])


def render(root: Path) -> None:
    summary = json.loads((root / "summary.json").read_text(encoding="utf-8"))
    metrics = pd.read_csv(root / "portfolio_metrics.csv", dtype={"period": str})
    prediction = pd.read_csv(root / "prediction_metrics.csv", dtype={"period": str})
    paired = pd.read_csv(root / "paired_prediction_differences.csv", dtype={"period": str})
    figures = _figures(root, metrics, prediction)
    stats = prediction.loc[prediction.period.eq("all")].set_index("strategy")
    ic = paired.loc[paired.period.eq("all") & paired.metric.eq("rank_ic")].iloc[0]
    partial = summary["prediction"]["conditional_ic"]
    increments = pd.read_csv(root / "return_differences.csv", dtype={"period": str}).set_index("period").loc["all"]
    annual = metrics.loc[metrics.period.str.fullmatch(r"\d{4}")].pivot(index="period", columns="strategy", values="total_return")
    annual_full = annual.loc[annual.index < "2026"]
    notes = [
        f"数据快照 {summary['data_release']}，行情、标签和模拟一致截在 {summary['price_cutoff']}。"
        "这是已见历史的固定对照，新增的32个交易日没有用于收益研究。",
        f"共 {summary['decisions']} 次调仓、{summary['shared_scores']:,} 个共同候选评分，每次有效股票"
        f" {summary['minimum_common_candidates']}—{summary['maximum_common_candidates']} 只。"
        "首次交易日收盘及以后每个月末决策，次交易日模拟开盘成交。三个账户各以100万元起步，"
        "目标股票仓位均为95%，费用、100股交易单位与统一涨跌停阈值一致。2026数据为同一连续账户的年内统计。",
        f"全段收益差：同池等权减指数 {100*increments.pool_minus_index:+.2f} 个百分点；"
        f"低波动减同池等权 {100*increments.low_minus_pool:+.2f} 个百分点；"
        f"稳定强势减低波动 {100*increments.stable_minus_low:+.2f} 个百分点。"
        "这些差值会受持仓集中、交易、现金、复权和指数口径的共同影响。",
        f"稳定强势在 {len(annual_full)} 个完整年份里有 "
        f"{int(annual_full.stable_strength.gt(annual_full.low_volatility).sum())} 年扣费收益超过低波动；"
        f"两组每次入选股票平均重合 {summary['average_top_selection_overlap']:.1f} / {summary['top_n']} 只。",
        f"同池等权每次调仓的目标股票中位数为 {summary['median_pool_target_count']:g} 只，实际持有"
        f"目标股中位数为 {summary['median_pool_target_stocks_held']:g} 只。"
        "目标权重相同，实际仓位受整手、停牌、开盘偏离、费用与未完成交易影响。指数等权的理论收益与此模拟账户口径不同。",
        f"20日 Rank IC：低波动 {stats.loc['low_volatility','mean_rank_ic']:+.4f}，"
        f"稳定强势 {stats.loc['stable_strength','mean_rank_ic']:+.4f}。"
        f"同日差 {ic.mean_difference:+.4f}，95%区块区间 [{ic.ci_low:+.4f}, {ic.ci_high:+.4f}]。"
        f"控制低波动和低残差风险后的部分IC {partial['mean']:+.4f}"
        f"（[{partial['interval'][0]:+.4f}, {partial['interval'][1]:+.4f}]）。"
        "分组及前30标签均值不包含费用，也没有强制实际成交。",
        f"未来标签有效 {summary['prediction']['valid_labels']:,}/{summary['prediction']['planned_labels']:,}，"
        f"{summary['prediction']['full_prediction_dates']} 个有效20日IC日期。"
        "先形成分数和目标，再计算收益标签；无完整未来报价的标签不填补。",
        "执行核对确认账面资产与持仓、费用与实际成交一致。缺价持仓仍可能沿用已有估值，详见逐策略执行审计。"
        "沪深300使用包内 SH000300 收盘收益作为比较参照。",
    ]
    issues = "; ".join(f"{LABELS[k]} {v['held_invalid_quote_rows']}条缺价、{v['large_held_price_moves']}次大幅跳变"
                       for k, v in summary["audits"].items())
    notes.append(f"持仓检查：{issues}。异常不用于反调评分。")
    post_run = root / "post_run_audit.json"
    if post_run.is_file():
        verification = json.loads(post_run.read_text(encoding="utf-8"))
        first = verification["first_pool_rebalance"]
        lot_checked = sum(row["buy_fills"] for row in verification["all_buy_lots"].values())
        top_diff = verification["top30_minus_pool_mean_and_95pct_interval"]["stable_minus_low"]
        notes.extend([
            f"第一次等权调仓每股目标预算为 {first['budget_per_stock']:,.0f} 元，目标 {first['target_count']} 只，"
            f"买入 {first['fills']} 只。按下单量估计有 {first['below_one_lot']} 只不足一手，均未买入。"
            f"三组共 {lot_checked:,} 笔买入由原始复权因子逆算，均满足100股整手。",
            f"前30股的未扣费20日标签收益：稳定强势减低波动 {top_diff[0]*100:+.2f} 个百分点，"
            f"区间 [{top_diff[1]*100:+.2f}, {top_diff[2]*100:+.2f}]。"
            f"从原始开盘价独立核对 {verification['raw_open_label_checks']} 条标签。"
            "这项预测差与组合的回测收益差是两个指标。",
        ])
    sections = [("2018—2025", "2018-2025"), ("2026 年至 9 月 23 日", "2026"), ("全段连续账户", "all")]
    links = [("portfolio_metrics.csv", "逐年和全段收益、回撤、换手与费用"),
             ("return_differences.csv", "同池等权、低波动和稳定强势的收益差"),
             ("prediction_metrics.csv", "20日预测和分组数据"),
             ("paired_prediction_differences.csv", "同日预测差的区间"),
             ("execution_by_rebalance.csv", "各次调仓计划和实际持仓"),
             ("daily_comparison.csv", "对齐的逐日净值和费用"),
             ("summary.json", "覆盖与执行审计摘要")]
    if post_run.is_file():
        links.extend([("post_run_audit.json", "实际整手检查和原始开盘标签抽查"),
                      ("first_pool_rebalance_lot_check.csv", "首日等权逐只股票的目标与成交")])
    md = ["# 沪深300因子统一基准", "", *[f"- {note}" for note in notes]]
    parts = ["<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
             "<meta name='viewport' content='width=device-width,initial-scale=1'>"
             "<title>沪深300因子统一基准</title><style>"
             "body{font-family:Microsoft YaHei,sans-serif;color:#172539;max-width:1140px;margin:32px auto;padding:0 18px;line-height:1.65}"
             "img{max-width:100%;height:auto} h1{margin-bottom:4px}h2{margin-top:30px}"
             "tbody tr:nth-child(even){background:#f4f7fa}table{border-collapse:collapse;width:100%}"
             "th,td{padding:9px;border-bottom:1px solid #d9e1ea;text-align:right}th:first-child,td:first-child{text-align:left}"
             ".scroll{overflow:auto}.note{max-width:93ch}a{color:#2353a3}</style><body><h1>沪深300因子统一基准</h1>",
             *[f"<p class='note'>{html.escape(note)}</p>" for note in notes]]
    for title, period in sections:
        table = _format_table(metrics, period)
        md.extend(["", f"## {title}", "", _markdown(table)])
        parts.extend([f"<h2>{title}</h2><div class='scroll'>", table.to_html(index=False, border=0, escape=True), "</div>"])
    for figure, title in zip(figures, ("净值和回撤", "逐年超额和费用", "预测分组与实际持仓"), strict=True):
        md.extend(["", f"![{title}]({figure})"])
        parts.append(f"<h2>{title}</h2><img src='{figure}' alt='{title}'>")
    md.extend(["", "## 数据", "", *[f"- [{label}]({path})" for path, label in links]])
    parts.extend(["<h2>数据</h2><ul>", *[f"<li><a href='{path}'>{label}</a></li>" for path, label in links], "</ul></body></html>"])
    (root / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (root / "report.html").write_text("\n".join(parts), encoding="utf-8")
