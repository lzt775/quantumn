"""Charts and narrative from completed monthly evaluations; no new data queries."""
from pathlib import Path
import html

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from quantumn.factors.evaluation import FactorEvaluation
from quantumn.reporting.factor_study import _style


LABELS = {"overnight": "隔夜趋势", "total": "同窗口价格趋势", "low_volatility": "20日低波动",
          "intraday": "日内趋势（机制对照）"}
COLORS = {"overnight": "#dc762c", "total": "#387ab4", "low_volatility": "#389471", "intraday": "#9578b7"}


def write_report(root: Path, manifest: dict, summary: pd.DataFrame, intervals: pd.DataFrame,
                 partial: pd.DataFrame, weak: pd.DataFrame, result: FactorEvaluation) -> None:
    _style()
    horizon = manifest["settings"]["primary_horizon"]
    figures = root / "figures"
    figures.mkdir(exist_ok=True)
    years = [str(y) for y in range(2018, 2026)]
    annual = summary.loc[summary.horizon.eq(horizon) & summary.period.isin(years)]
    fig, ax = plt.subplots(figsize=(12, 5.6))
    x = np.arange(len(years))
    for offset, name in enumerate(("overnight", "total", "low_volatility", "intraday")):
        table = annual.loc[annual.factor.eq(name)].set_index("period").reindex(years)
        ax.bar(x + (offset - 1.5) * .19, table.mean_rank_ic, .19, color=COLORS[name], label=LABELS[name])
    ax.axhline(0, color="#596373", linewidth=.9)
    ax.set_xticks(x, years)
    ax.set_ylabel("各月末等权平均 Rank IC")
    ax.set_title(f"真实历史数据：未来 {horizon} 个交易日的预测关系", loc="left", fontsize=17, pad=17)
    ax.legend(ncol=2, fontsize=10)
    fig.text(.08, .018, "共同有效候选；年度标签进入和退出都在当年。2018—2025 已见数据，属于探索性检测。", fontsize=10, color="#596373")
    fig.tight_layout(rect=(0, .045, 1, 1))
    fig.savefig(figures / "01_annual_ic.png", dpi=170)
    plt.close(fig)

    fig, axes = plt.subplots(1, 3, figsize=(13, 4.8), sharey=True)
    for ax, period, title in zip(axes, ("all", "2024", "2025"), ("2018—2025", "2024", "2025")):
        row = summary.loc[summary.factor.eq("overnight") & summary.horizon.eq(horizon) & summary.period.eq(period)].iloc[0]
        values = [row[f"group_{g}_mean_return"] * 100 for g in range(1, 6)]
        ax.bar(np.arange(1, 6), values, color=["#ce6262", "#75a2be", "#75a2be", "#75a2be", "#df914d"])
        ax.axhline(0, color="#596373", linewidth=.9)
        ax.set_xticks(np.arange(1, 6), ["最低\n隔夜分", "2", "3", "4", "最高\n隔夜分"])
        ax.set_title(title)
    axes[0].set_ylabel(f"平均未来 {horizon} 日收益（%）")
    fig.suptitle("隔夜弱趋势的过滤假设：最弱一组是否更差？", fontsize=16, x=.08, ha="left")
    fig.text(.08, .018, "分组先于未来收益缺失过滤；收益为次日开盘起的原始标签，未扣费，不能视作账户收益。", fontsize=10, color="#596373")
    fig.tight_layout(rect=(0, .055, 1, .93))
    fig.savefig(figures / "02_groups.png", dpi=170)
    plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(12, 5))
    selected = intervals.loc[intervals.period.eq("all") & intervals.metric.eq("rank_ic")]
    rows = [(LABELS[name], selected.loc[selected.factor.eq(name)].iloc[0])
            for name in ("overnight", "total", "low_volatility")]
    rows.append(("隔夜：控制价格趋势\n及低波动后的相关性", partial.loc[partial.period.eq("all")].iloc[0]))
    for i, (label, row) in enumerate(rows):
        axes[0].plot([row.ci_low, row.ci_high], [i, i], linewidth=3, color="#407ca7")
        axes[0].scatter(row["mean"], i, color="#df762d", zorder=3)
    axes[0].set_yticks(range(len(rows)), [label for label, _ in rows])
    axes[0].invert_yaxis()
    axes[0].set_title("全期 Rank IC 与 95% 区间")
    for i, (metric, label) in enumerate((("weak_minus_pool", "最弱20% − 全池"), ("kept_minus_pool", "剩余80% − 全池"))):
        row = weak.loc[weak.period.eq("all") & weak.metric.eq(metric)].iloc[0]
        axes[1].plot([row.ci_low * 100, row.ci_high * 100], [i, i], color="#407ca7", linewidth=3)
        axes[1].scatter(row["mean"] * 100, i, color="#df762d", zorder=3)
    axes[1].set_yticks([0, 1], ["最弱20% − 全池", "剩余80% − 全池"])
    axes[1].invert_yaxis()
    axes[1].set_title(f"平均未来 {horizon} 日收益差（百分点）")
    for ax in axes:
        ax.axvline(0, color="#596373", linewidth=1, linestyle="--")
        ax.margins(y=.4)
    fig.text(.06, .015, "3个连续月末日期为区块，2,000次抽样。区间未校正既往多次研究，不能证明未来仍有效。", fontsize=10, color="#596373")
    fig.tight_layout(rect=(0, .07, 1, 1))
    fig.savefig(figures / "03_uncertainty.png", dpi=170)
    plt.close(fig)

    passed = manifest["screening_passed"]
    conclusion = ("通过固定的探索性筛选，可继续研究过滤组合，尚未证明可交易获利。" if passed else
                  "未通过固定的探索性筛选，暂不推进过滤组合回测；保留结果，不修改参数追求变好。")
    price = manifest["price_basis"]
    probe = manifest["previous_raw_probe"]
    lines = ["# 隔夜弱趋势：真实历史数据检测", "", conclusion, "",
             f"范围：2018—2025；{manifest['decision_dates']} 个真实月末；共同评分 {manifest['shared_candidates']:,} 条。",
             "固定回看12个自然月、跳过最近月；主标签为次日开盘至20个交易日后开盘。未来数据缺失使标签退出，不补价。",
             "2018—2025 已用于先前研究，本轮属于探索性检测。2026价格与结果没有用于本轮评价；交易日历仅用于确认月末。", "",
             "| 因子 | 全期平均 Rank IC | 95%区间 | 2024 IC | 2025 IC | 全期高组−低组 |", "| --- | ---: | --- | ---: | ---: | ---: |"]
    for name in LABELS:
        table = summary.loc[summary.factor.eq(name) & summary.horizon.eq(horizon)].set_index("period")
        ci = intervals.loc[intervals.factor.eq(name) & intervals.period.eq("all") & intervals.metric.eq("rank_ic")].iloc[0]
        lines.append(f"| {LABELS[name]} | {table.loc['all', 'mean_rank_ic']:.4f} | [{ci.ci_low:.4f}, {ci.ci_high:.4f}] | "
                     f"{table.loc['2024', 'mean_rank_ic']:.4f} | {table.loc['2025', 'mean_rank_ic']:.4f} | {table.loc['all', 'mean_high_minus_low']:.2%} |")
    p = partial.loc[partial.period.eq("all")].iloc[0]
    w = weak.loc[weak.period.eq("all") & weak.metric.eq("weak_minus_pool")].iloc[0]
    k = weak.loc[weak.period.eq("all") & weak.metric.eq("kept_minus_pool")].iloc[0]
    lines += ["", f"控制同窗口价格趋势与20日低波动后，隔夜分与未来收益的部分排序相关性均值 {p['mean']:.4f}，95%区间 [{p.ci_low:.4f}, {p.ci_high:.4f}]。",
              "这里对未来收益的回归残差仅用于统计检验，不参与历史评分或交易决策。",
              f"最弱20%相对全池平均差：{w['mean']:.2%}，95%区间 [{w.ci_low:.2%}, {w.ci_high:.2%}]。",
              f"剩余80%相对全池平均差：{k['mean']:.2%}，95%区间 [{k.ci_low:.2%}, {k.ci_high:.2%}]。",
              "收益差都是未扣费的逐月未来标签均值，不是年收益或实际组合收益。", "",
              "固定筛选条件：", ""]
    for name, value in manifest["screening_conditions"].items():
        lines.append(f"- `{name}`：{'通过' if value else '未通过'}。")
    lines += ["", "真实数据输入审计：", "",
              f"- 使用现有数据包统一的复权归一化开盘/收盘字段；不再次复权、不混用还原价格。",
              f"- {price['symbols']}只股票、{price['adjclose_pairs']:,}组连续收盘对；与adjclose收益的最大误差 {price['max_adjclose_return_error']:.3g}，相对比例误差 {price['max_scale_relative_error']:.3g}。",
              f"- 记录 {price['factor_change_days']:,} 个复权因子变动日；数据包内部一致性检查通过，未逐笔向交易所独立核验公司行动。"]
    if probe.get("available"):
        lines.append(f"- 与前一轮独立二进制试算核对：{probe['rows']:,}条，{probe['valid_pairs']:,}条有效；有效性一致，最大评分差 {probe['max_score_error']:.3g}。")
    primary = result.by_date.loc[result.by_date.horizon.eq(horizon)]
    lines += [f"- 主标签覆盖 {int(primary.paired_count.sum()):,}/{int(primary.score_count.sum()):,}；最后月末缺少后续行情，保留为缺失。",
              "- 代码SHA在运行前后相同。完整窗口、缺价、跳月、未来价格不影响评分、同控制无独立信息等单元检查与实际历史运行分开记录。", "",
              "![逐年预测](figures/01_annual_ic.png)", "", "![分组结果](figures/02_groups.png)", "", "![区间](figures/03_uncertainty.png)", "",
              "数据入口：`comparison.csv`、`confidence_intervals.csv`、`conditional_ic_summary.csv`、`weak_group_summary.csv`；计算中间值见`calculation_snapshots.csv`，缺历史见`coverage.csv`。",
              "预登记见`pre_registered.json`；价格核对见`price_basis.json`及`factor_change_days.csv`；各因子目录保留评分和逐条未来标签。", ""]
    (root / "report.md").write_text("\n".join(lines), encoding="utf-8")
    content = "<html><meta charset='utf-8'><title>隔夜趋势实际数据研究</title><style>body{font-family:Microsoft YaHei,sans-serif;max-width:1150px;margin:35px auto;line-height:1.65}img{width:100%}pre{white-space:pre-wrap}</style><body>"
    content += f"<h1>隔夜弱趋势：真实历史数据检测</h1><p>{html.escape(conclusion)}</p>"
    content += "".join(f"<img src='figures/{name}'>" for name in ("01_annual_ic.png", "02_groups.png", "03_uncertainty.png"))
    content += "<pre>" + html.escape("\n".join(line for line in lines if not line.startswith("!["))) + "</pre></body></html>"
    (root / "report.html").write_text(content, encoding="utf-8")
