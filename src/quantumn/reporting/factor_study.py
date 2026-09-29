"""Render completed fixed-hypothesis studies from saved results only."""

from __future__ import annotations

import html
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import font_manager
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


LABELS = {"volume_reversal_5": "量价反转（新因子）", "simple_reversal_5": "普通短期反转", "low_volatility_20": "低波动"}
COLORS = {"volume_reversal_5": "#E07A32", "simple_reversal_5": "#3277B3", "low_volatility_20": "#32946B"}


def _style():
    font_path = Path("C:/Windows/Fonts/msyh.ttc")
    if font_path.exists():
        font_manager.fontManager.addfont(str(font_path))
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=str(font_path)).get_name()
    plt.rcParams.update({"axes.unicode_minus": False, "font.size": 11, "axes.spines.top": False,
                         "axes.spines.right": False, "axes.grid": True, "grid.alpha": .18,
                         "figure.facecolor": "#FAFBFD", "axes.facecolor": "#FAFBFD"})


def _tables(root):
    return tuple(pd.read_csv(root / name, dtype={"period": str}) for name in ("predictive.csv", "portfolio.csv", "increment.csv"))


def write_study_report(root: Path) -> None:
    _style()
    ep, eb, ei = _tables(root / "exploration")
    hp, hb, hi = _tables(root / "holdout")
    locked = json.loads((root / "exploration_locked.json").read_text(encoding="utf-8"))
    registered = json.loads((root / "pre_registered.json").read_text(encoding="utf-8"))
    horizon = registered["settings"]["primary_horizon"]
    figures = root / "figures"
    figures.mkdir(exist_ok=True)
    annual = pd.concat([ep.query("horizon == @horizon"), hp.query("horizon == @horizon")])
    years = [str(y) for y in range(2018, 2026)]
    fig, axes = plt.subplots(2, 1, figsize=(12, 8), sharex=True)
    x = np.arange(len(years))
    for offset, (variant, label) in enumerate(LABELS.items()):
        data = annual.loc[annual["variant"].eq(variant) & annual["period"].isin(years)].set_index("period").reindex(years)
        for ax, metric, scale in ((axes[0], "mean_rank_ic", 1), (axes[1], "mean_high_minus_low", 100)):
            ax.bar(x + (offset - 1) * .23, data[metric] * scale, .23, label=label, color=COLORS[variant])
    axes[0].set_title(f"固定公式的逐年预测检测：未来 {horizon} 个交易日", fontsize=17, loc="left", pad=15)
    axes[0].set_ylabel("平均 Rank IC")
    axes[1].set_ylabel("最高组 − 最低组（百分点）")
    for ax in axes:
        ax.axhline(0, color="#596373", linewidth=.9)
        ax.axvspan(6.5, 7.5, color="#DCE6F5", alpha=.5)
        ax.set_xlim(-.6, 7.6)
    axes[0].legend(ncol=3, loc="upper left", fontsize=10)
    axes[1].set_xticks(x, [*years[:-1], "2025\n预留检验"])
    fig.text(.08, .02, "各因子使用同日共同候选；年度收益标签完整落在当年。IC > 0 表示高分与后续上涨有关。分组差未扣费。", fontsize=10, color="#596373")
    fig.tight_layout(rect=(0, .04, 1, 1))
    fig.savefig(figures / "01_predictive.png", dpi=170)
    plt.close(fig)

    fig, axes = plt.subplots(2, 2, figsize=(14, 8), gridspec_kw={"height_ratios": [2, 1]})
    for column, period in enumerate(("exploration", "holdout")):
        for variant, label in LABELS.items():
            daily = pd.read_csv(root / period / "backtests" / variant / "daily.csv", index_col=0, parse_dates=True)
            start = daily.index[0] - pd.Timedelta(days=1)
            equity = pd.concat([pd.Series([1.], index=[start]), daily["net_equity_index"]])
            axes[0, column].plot(equity, label=label, color=COLORS[variant], linewidth=1.5)
            axes[1, column].plot(equity / equity.cummax() * 100 - 100, color=COLORS[variant], linewidth=1.1)
        benchmark = pd.concat([pd.Series([1.], index=[start]), (1 + daily["bench"]).cumprod()])
        axes[0, column].plot(benchmark, label="沪深 300 基准", color="#757D88", linewidth=1.5, linestyle="--")
        axes[0, column].set_title("2018—2024 连续账户" if column == 0 else "2025 预留检验（重新从 1 开始）", loc="left", fontsize=15)
        axes[0, column].set_ylabel("扣费净值（起点 = 1）")
        axes[1, column].set_ylabel("回撤（%）")
        axes[0, column].legend(fontsize=9)
        axes[1, column].axhline(0, linewidth=.7, color="#596373")
    fig.suptitle("同一交易假设下的模拟表现：每 5 个交易日调仓，前 10 名等权", fontsize=17, x=.07, ha="left")
    fig.text(.07, .02, "含当前配置费用；初始资金 100 万、95% 股票仓位。缺价及统一涨跌停规则属于模拟限制。图中各时段长度不同。", fontsize=10, color="#596373")
    fig.autofmt_xdate(rotation=25)
    fig.tight_layout(rect=(0, .04, 1, .94))
    fig.savefig(figures / "02_equity.png", dpi=170)
    plt.close(fig)

    fig, axes = plt.subplots(1, 3, figsize=(14, 5), sharey=True)
    for ax, table, period, title in zip(axes, (ep, ep, hp), ("research", "evaluation", "all"),
                                      ("2018—2023", "2024（已见探索）", "2025（预留检验）")):
        for variant, label in LABELS.items():
            row = table.loc[table["variant"].eq(variant) & table["period"].eq(period) & table["horizon"].eq(horizon)].iloc[0]
            ax.plot(np.arange(1, 6), [row[f"group_{g}_mean_return"] * 100 for g in range(1, 6)],
                    marker="o", label=label, color=COLORS[variant])
        ax.set_title(title)
        ax.set_xticks(range(1, 6))
        ax.set_xlabel("评分组：1 最低 → 5 最高")
        ax.axhline(0, color="#596373", linewidth=.8)
    axes[0].set_ylabel("平均 5 日持有期收益（%）")
    axes[0].legend(fontsize=9)
    fig.suptitle("分组是否递增：比单看前 10 名赚了多少更能检查排序方向", fontsize=16)
    fig.text(.08, .025, "下一交易日开盘进入，5 个交易日后开盘观察；日期等权，未扣费；标签缺失不改决策日分组。", fontsize=10, color="#596373")
    fig.tight_layout(rect=(0, .07, 1, .93))
    fig.savefig(figures / "03_groups.png", dpi=170)
    plt.close(fig)

    selected = pd.concat([ei.loc[ei["period"].isin(["research", "evaluation"])], hi.loc[hi["period"].eq("all")]])
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8))
    for ax, metric, scale, title in zip(axes, ("rank_ic", "high_minus_low"), (1, 100),
                                      ("Rank IC 的增量", "高低组收益差的增量（百分点）")):
        rows = selected.query("metric == @metric")
        mean = rows["mean_difference"].to_numpy() * scale
        low = rows["ci_low"].to_numpy() * scale
        high = rows["ci_high"].to_numpy() * scale
        ax.errorbar(mean, np.arange(3), xerr=np.stack([mean - low, high - mean]), fmt="o", capsize=5, color=COLORS["volume_reversal_5"])
        ax.set_yticks(range(3), ["2018—2023", "2024 已见", "2025 预留"])
        ax.axvline(0, color="#596373", linestyle="--")
        ax.set_title(title)
    fig.suptitle("加入成交量是否有帮助：量价反转 − 普通反转", fontsize=17)
    fig.text(.08, .02, "误差线：20 日移动区块、2,000 次重采样的 95% 区间；同日配对。跨过 0 表示增量方向仍不确定。", fontsize=10, color="#596373")
    fig.tight_layout(rect=(0, .07, 1, .92))
    fig.savefig(figures / "04_increment.png", dpi=170)
    plt.close(fig)

    rows = []
    for period_label, predictive, portfolio, period in (("2018-2023", ep, eb, "research"),
                                                       ("2024 已见", ep, eb, "evaluation"),
                                                       ("2025 预留", hp, hb, "all")):
        for variant, label in LABELS.items():
            p = predictive.query("variant == @variant and period == @period and horizon == @horizon").iloc[0]
            b = portfolio.query("variant == @variant and period == @period").iloc[0]
            rows.append({"period": period_label, "variant": variant, "label": label,
                         "rank_ic_5": p.mean_rank_ic, "spread_5": p.mean_high_minus_low,
                         "net_return": b.total_return, "benchmark_return": b.benchmark_return,
                         "max_drawdown": b.max_drawdown, "cost": b.total_cost,
                         "label_coverage": p.label_coverage, "ic_dates": int(p.ic_dates)})
    highlights = pd.DataFrame(rows)
    highlights.to_csv(root / "highlights.csv", index=False, encoding="utf-8-sig")
    holdout_increment = hi.query("period == 'all'").set_index("metric")
    final = {"research_rule_passed": locked["candidate_passes_research_rule"],
             "holdout_ic_increment": float(holdout_increment.loc["rank_ic", "mean_difference"]),
             "holdout_ic_increment_ci": [float(holdout_increment.loc["rank_ic", c]) for c in ("ci_low", "ci_high")],
             "holdout_spread_increment": float(holdout_increment.loc["high_minus_low", "mean_difference"]),
             "decision": "继续研究，尚未证明实盘有效" if locked["candidate_passes_research_rule"] and holdout_increment.loc["rank_ic", "ci_low"] > 0
                         else "本轮不将量价加权升级为主因子；保留固定实验结果"}
    (root / "conclusion.json").write_text(json.dumps(final, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# 量价反转跨年比较与 2025 预留检验", "", f"**结论：{final['decision']}。**", "",
             "本轮固定公式、5 日主要标签、1/20 日辅助标签。未按结果更改公式、窗口、方向、调仓频率或费用。",
             "2025 经用户确认未用于策略选择；先保存 `exploration_locked.json`，再运行 2025。2024 是已见探索，不能称为未见检验。",
             "三者每天使用共同的有效股票／日期评分；前 10 名、等权 9.5%、留 5% 现金，每 5 个交易日收盘决定、下一交易日模拟开盘执行。",
             "2018—2024 为连续资金账户；2025 从 100 万重新开始。年度标签从进入到退出均在同年，年末缺少未来行情的标签不作零收益。", "",
             "## 核心数据", "", "Rank IC 是评分与未来收益的排名相关性，正数表示排序方向符合假设。高低组差是未扣费的 5 日平均持有期差，不是可交易多空收益。", "",
             "| 时段 | 方案 | 5 日 Rank IC | 高低组差 | 扣费累计收益 | 沪深 300 | 最大回撤 |", "| --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    for row in highlights.itertuples(index=False):
        lines.append(f"| {row.period} | {row.label} | {row.rank_ic_5:+.4f} | {row.spread_5 * 100:+.2f} 个百分点 | {row.net_return:.2%} | {row.benchmark_return:.2%} | {row.max_drawdown:.2%} |")
    lines += ["", "2018—2023 收益是六年累计，不能与一年收益直接比较；详细年化和逐年数据见 CSV。", "", "## 成交量的增量", "",
              "比较同日的量价反转减普通反转。20 日移动区块、2,000 次固定随机种子重采样，处理部分日期依赖；95% 区间未校正此前所有探索和多重比较。", "",
              "| 时段 | IC 增量 | 95% 区间 | 高低组差增量 | 95% 区间（百分点） |", "| --- | ---: | --- | ---: | --- |"]
    for title, table, period in (("2018—2023", ei, "research"), ("2024 已见", ei, "evaluation"), ("2025 预留", hi, "all")):
        inc = table.query("period == @period").set_index("metric")
        a, b = inc.loc["rank_ic"], inc.loc["high_minus_low"]
        lines.append(f"| {title} | {a.mean_difference:+.4f} | [{a.ci_low:+.4f}, {a.ci_high:+.4f}] | {b.mean_difference * 100:+.2f} 个百分点 | [{b.ci_low * 100:+.2f}, {b.ci_high * 100:+.2f}] |")
    lines += ["", f"按预先记录的规则，2018—2023 增量 IC 为正的年份：{locked['positive_increment_ic_years']}/6；研究筛选{'通过' if locked['candidate_passes_research_rule'] else '未通过'}。",
              "没有用次日行情或未来收益筛选共同候选。缺失标签只影响评估；交易中缺失执行价格保留为警告，由模拟器决定是否成交。", "",
              "## 图表", ""]
    for filename, title in (("01_predictive.png", "逐年预测作用"), ("02_equity.png", "扣费净值与回撤"),
                            ("03_groups.png", "五组平均持有期收益"), ("04_increment.png", "成交量增量与不确定性")):
        lines += [f"### {title}", "", f"![{title}](figures/{filename})", ""]
    lines += ["## 数据与模拟审计", "", "原始二进制独立重算评分和收益标签；使用 SciPy 独立检查 Rank IC；核对全部模拟成交的次日时序和原始开盘价，以及扣费净值复合。", "",
              "| 时段 | 方案 | 公式抽查 | 最大误差 | 成交核对 | 无效行情持仓股票日 | 涉及交易日 |", "| --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    for title, period in (("2018—2024", "exploration"), ("2025", "holdout")):
        summary = json.loads((root / period / "summary.json").read_text(encoding="utf-8"))
        for name, run in summary["runs"].items():
            audit = run["audit"]
            lines.append(f"| {title} | {LABELS[name]} | {audit['formula_samples']} | {audit['formula_max_error']:.2g} | {audit['filled_trades_checked']} | {audit['holding_rows_with_invalid_quotes']} | {audit['holding_dates_with_invalid_quotes']} |")
    lines += ["", "持仓遇到缺失原始行情时，Qlib 可能沿用已存价格估值；相关行保留在各 `audits/*/holding_quote_issues.csv`。缺价原因未全部溯源，不能自动认定停牌。受影响的回测收益和回撤属于有缺价假设的模拟结果。",
              "统一 9.5% 涨跌停阈值、复权价格、100 股单位及示例费用仍未完全对应各股票真实交易规则；本轮未完成实盘、券商下单或真实订单验证。", "",
              "## 文件", "", "- `pre_registered.json`：运行前固定的公式、研究规则、配置和源码哈希。",
              "- `exploration_locked.json`：打开 2025 前锁定的结论和指标文件哈希。",
              "- `highlights.csv`：本报告核心数据；`conclusion.json`：结论。",
              "- `exploration/`、`holdout/`：预测统计 `predictive.csv`、持仓收益 `portfolio.csv`、增量 `increment.csv`、评分相关 `factor_overlap.csv`。",
              "- 各 `signals/`：每日评分、原生评分、计算快照及标签评估；各 `backtests/`：目标、成交、持仓、净值和数据体检。",
              "- `audits/`：独立公式抽查和原始行情缺失持仓明细。", ""]
    (root / "report.md").write_text("\n".join(lines), encoding="utf-8")
    sections = "".join(f'<section><h2>{html.escape(title)}</h2><img src="figures/{filename}" alt="{html.escape(title)}"></section>'
                       for filename, title in (("01_predictive.png", "逐年预测作用"), ("02_equity.png", "扣费净值与回撤"),
                                               ("03_groups.png", "五组收益"), ("04_increment.png", "成交量增量")))
    display = highlights.copy()
    for col in ("spread_5", "net_return", "benchmark_return", "max_drawdown", "label_coverage"):
        display[col] = display[col].map(lambda v: f"{v:.2%}")
    display["rank_ic_5"] = display["rank_ic_5"].map(lambda v: f"{v:+.4f}")
    display = display.drop(columns=["variant", "cost"])
    display.columns = ["时段", "方案", "5日 IC", "高低组差", "扣费累计收益", "沪深300", "回撤", "标签覆盖", "IC日期"]
    page = f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>量价反转研究报告</title>
    <style>body{{font-family:"Microsoft YaHei",sans-serif;max-width:1280px;margin:32px auto;padding:0 24px;background:#fafbfd;color:#243247}}h1{{font-size:28px}}h2{{font-size:21px}}img{{width:100%;height:auto}}section{{margin:36px 0}}table{{border-collapse:collapse;width:100%;font-size:13px}}th,td{{padding:9px;border-bottom:1px solid #dce3ec;text-align:right}}th:first-child,td:first-child{{text-align:left}}.note{{padding:16px;background:#e8eef7;border-radius:8px}}a{{color:#3277b3}}</style>
    <h1>量价反转跨年研究 + 2025 预留检验</h1><p class="note"><b>{html.escape(final['decision'])}</b><br>公式固定、共同候选、每天评分、每5个交易日调仓。2025结果在研究结论锁定之后查看。</p>
    {display.to_html(index=False, border=0)}<p>2018—2023 为六年累计收益。高低组差未扣费，属于预测统计。缺价及真实交易规则限制详见完整报告。</p>{sections}
    <p><a href="report.md">完整报告与审计说明</a> · <a href="highlights.csv">下载核心数据</a></p></html>'''
    (root / "report.html").write_text(page, encoding="utf-8")
