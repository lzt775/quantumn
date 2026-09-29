"""Charts and explanations for fixed-signal cost diagnostics."""

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from quantumn.reporting.factor_study import LABELS, _style


def write_report(output: Path):
    _style()
    table = pd.read_csv(output / "cost_comparison.csv", dtype={"period": str})
    fees = pd.read_csv(output / "fee_breakdown.csv")
    selection = pd.read_csv(output / "selection_comparison.csv")
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.5))
    for ax, phase, title in zip(axes, ("exploration", "holdout"), ("2018—2024 累计", "2025（已见诊断）")):
        rows = table.loc[table["phase"].eq(phase) & table["period"].eq("all")].set_index("variant").reindex(LABELS)
        y = np.arange(3)
        ax.barh(y + .16, rows["saved_path_net_return"] * 100, .3, label="原费用假设", color="#3277B3")
        ax.barh(y - .16, rows["zero_fee_replay_return"] * 100, .3, label="零费用重新模拟", color="#E07A32")
        for i, row in enumerate(rows.itertuples()):
            for offset, value in ((.16, row.saved_path_net_return), (-.16, row.zero_fee_replay_return)):
                ax.text(value * 100 + (1 if value >= 0 else -1), i + offset, f"{value:+.2%}",
                        ha="left" if value >= 0 else "right", va="center", fontsize=10,
                        bbox={"facecolor": "#FAFBFD", "edgecolor": "none", "pad": .2})
        benchmark = rows["benchmark_return"].iloc[0] * 100
        ax.axvline(benchmark, color="#757D88", linestyle="--", label=f"同期基准 {benchmark:+.2f}%")
        ax.axvline(0, color="#596373", linewidth=.8)
        ax.set_yticks(y, list(LABELS.values()))
        ax.set_title(title, loc="left")
        ax.set_xlabel("累计收益（%）")
        lower = min(rows["saved_path_net_return"].min() * 100, benchmark, 0)
        upper = max(rows["zero_fee_replay_return"].max() * 100, benchmark, 0)
        ax.set_xlim(lower - 14, upper + 14)
        ax.set_ylim(-1.15, 2.55)
        ax.legend(loc="lower left", fontsize=9)
    fig.suptitle("同样的评分和调仓日：交易费用影响有多大？", fontsize=17)
    fig.text(.08, .02, "零费用是诊断假设，不是可交易收益；重新模拟资金和持仓数量，其余规则固定。2025 已用于原检验，不能算新的预留期。", fontsize=9, color="#596373")
    fig.tight_layout(rect=(0, .07, 1, .94))
    fig.savefig(output / "cost_diagnosis.png", dpi=170)
    plt.close(fig)
    lines = ["# 原结果为何较差：固定信号诊断", "", "不更改原公式、评分、调仓日、前 10 名及执行规则。重新运行六个零费用对照；2025 已见，属于原结果诊断。", "",
             "| 时段 | 因子 | 原扣费收益 | 零费用重新模拟 | 同期基准 | 原模拟费用 |", "| --- | --- | ---: | ---: | ---: | ---: |"]
    for phase, title in (("exploration", "2018—2024"), ("holdout", "2025")):
        for row in table.loc[table["phase"].eq(phase) & table["period"].eq("all")].itertuples(index=False):
            lines.append(f"| {title} | {LABELS[row.variant]} | {row.saved_path_net_return:.2%} | {row.zero_fee_replay_return:.2%} | {row.benchmark_return:.2%} | {row.actual_cost_amount:,.2f} |")
    lines += ["", "![费用诊断](cost_diagnosis.png)", "", "`saved_path_gross_return` 仅复合原交易轨迹的扣费前日收益，与零费用重新模拟的账户不同；表中使用真正的零费用重放。收益差包含费用改变资金／股数后产生的路径影响。", "",
              "## 费用来自哪里", "", "成交金额按绝对值计算：Qlib 卖出金额是负数。基础费用为买入 0.05%、卖出 0.15%，逐单最低 5 元。其余差额来自模拟冲击费等实际记录；原始账本保留。", "",
              "| 时段 | 因子 | 买卖金额合计 | 基础费用含最低费 | 冲击费余量 |", "| --- | --- | ---: | ---: | ---: |"]
    for row in fees.itertuples(index=False):
        lines.append(f"| {row.phase} | {LABELS[row.variant]} | {row.total_traded_value:,.0f} | {row.base_commission_with_floor:,.2f} | {row.impact_residual:,.2f} |")
    lines += ["", "## 前 10 名是否比最高评分组更强", "", "只在实际调仓决策日使用原来保存的 5 日标签，对照前 10 名、最高评分组（约 60 只）和共同股票池平均；不含费用和成交限制。缺失标签仍保留计数，不能当作真实组合收益。", "",
              "| 时段 | 因子 | 前 10 名平均 5 日收益 | 最高组 | 股票池平均 | 前 10 名−最高组 | 95% 区间 | 有效目标标签 |", "| --- | --- | ---: | ---: | ---: | ---: | --- | ---: |"]
    for row in selection.loc[selection["period"].eq("all")].itertuples(index=False):
        lines.append(f"| {row.phase} | {LABELS[row.variant]} | {row.top10_mean_return:.3%} | {row.highest_group_mean_return:.3%} | {row.universe_mean_return:.3%} | {row.top10_minus_highest:.3%} | [{row.ci_low:.3%}, {row.ci_high:.3%}] | {row.valid_target_count}/{row.target_count} |")
    lines += ["", "上述差异使用 4 个调仓日期区块（约 20 个交易日）、2,000 次重采样；未对所有探索作多重比较修正。股票池等权平均与沪深 300 的指数权重不同。不能仅凭这次诊断决定提高持仓数量。", "",
              "## 仍有的限制", "", "原研究期的缺价持仓估值、统一涨跌停阈值和复权数量假设沿用。2025 原实际持仓无缺价，零费对照仍是同一模拟器的研究输出，不代表真实执行。因子原来的预测统计和研究筛选结论保持不变。", "",
              "数据：`cost_comparison.csv`、`fee_breakdown.csv`、`selection_comparison.csv`。六次重放的每日账户、成交、持仓、派生配置及调仓日标签均保存在 `replays/`。", ""]
    (output / "report.md").write_text("\n".join(lines), encoding="utf-8")
