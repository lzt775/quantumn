"""Diagnose five-session outcomes after a negative 20-session trend in 588060."""
import matplotlib
import numpy as np
import pandas as pd

from quantumn.strategies.etf_forward_v1 import close_location_scores
from study_etf_trend_eligibility import CORE, HISTORY, OUT as PRIOR

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ETF = "588060"
OUT = PRIOR / ETF
PEERS = ["588170", "515050"]


def observations():
    plans = pd.read_csv(PRIOR / "targets.csv", dtype={"etf": str})
    baseline = plans.loc[(plans.scenario == "A") & ~plans.initial]
    trend = baseline.pivot(index="signal_date", columns="etf", values="trend_pct")
    own = baseline.loc[baseline.etf == ETF].set_index("signal_date").sort_index()
    prices = pd.read_csv(HISTORY / f"{ETF}_exchange.csv", index_col="date")
    audit = pd.read_csv(CORE / "allocation_signals/close_signal/price_audit.csv", dtype={"etf": str})
    audit = audit.loc[audit.etf == ETF].set_index("date")
    prices = prices.loc[audit.index]
    assert prices.index.is_unique and prices.index.is_monotonic_increasing
    np.testing.assert_allclose(prices.close, audit.close)
    dates = prices.index.to_series()
    frame = own[["execution_date", "target_weight", "filled_shares", "trend_pct"]].copy()
    assert frame.execution_date.equals(dates.shift(-1).loc[own.index].rename("execution_date"))
    adjusted_close = prices.close * audit.multiplier
    adjusted_open = prices.open * audit.multiplier
    np.testing.assert_allclose(trend[ETF], adjusted_close.pct_change(20).loc[own.index] * 100, atol=1e-10)
    frame["close_location_5d"] = close_location_scores({ETF: prices})[ETF]
    frame["peers_positive"] = trend[PEERS].gt(0).sum(axis=1)
    for peer in PEERS:
        frame[f"trend_pct_{peer}"] = trend[peer]
    frame["mark_date"] = dates.shift(-5)
    frame["forward_pct"] = (adjusted_close.shift(-5) / adjusted_open.shift(-1) - 1) * 100
    assert frame[["trend_pct", "close_location_5d"]].notna().all().all() and trend.notna().all().all()
    # A zero return is outside the strictly negative population.
    weak = frame.trend_pct < 0
    frame["weak_episode"] = (weak & ~weak.shift(fill_value=False)).cumsum()
    frame = frame.loc[weak].copy()
    frame["close_zone"] = np.where(frame.close_location_5d > 0, "偏高", "偏低或持平")
    return frame


def nonoverlapping(frame):
    chosen = []
    last_mark = ""
    for row in frame.sort_index().itertuples():
        if row.execution_date > last_mark:
            chosen.append(row.Index)
            last_mark = row.mark_date
    return frame.loc[chosen]


def describe(group):
    returns = group.forward_pct
    return dict(n=len(group), episodes=group.weak_episode.nunique(), down=int(returns.lt(0).sum()),
                down_pct=returns.lt(0).mean() * 100, mean_pct=returns.mean(),
                median_pct=returns.median(), baseline_sales=int(group.filled_shares.lt(0).sum()))


def main():
    weak = observations()
    valid = weak.dropna(subset=["forward_pct", "mark_date"])
    groups = {"全部弱势日": valid, "原规则有减仓": valid.loc[valid.filled_shares < 0],
              "原规则未减仓": valid.loc[valid.filled_shares >= 0]}
    labels = []
    for peers in range(3):
        groups[f"另两只中 {peers} 只上涨"] = valid.loc[valid.peers_positive == peers]
        for zone in ("偏低或持平", "偏高"):
            label = f"{peers} 只上涨 · 收盘{zone}"
            groups[label] = valid.loc[(valid.peers_positive == peers) & (valid.close_zone == zone)]
            labels.append(label)
    assert sum(len(groups[label]) for label in labels) == len(valid)
    for peer in PEERS:
        groups[f"仅 {peer} 上涨"] = valid.loc[(valid.peers_positive == 1) & (valid[f"trend_pct_{peer}"] > 0)]
    # Reconcile independent price labels against the previous study's signed fill P&L.
    fills = pd.read_csv(PRIOR / "trade_windows.csv", dtype={"etf": str})
    fills = fills.loc[(fills.scenario == "A") & (fills.etf == ETF) & (fills.horizon == "5日")].set_index("signal")
    filled = valid.loc[valid.filled_shares != 0]
    observed = fills.loc[filled.index]
    assert observed.end.tolist() == filled.mark_date.tolist()
    implied_pnl = filled.filled_shares * observed.open * filled.forward_pct / 100 - observed.slippage - observed.commission
    np.testing.assert_allclose(implied_pnl, observed.marginal_cny, atol=1e-7, rtol=0)
    rows = []
    for label, group in groups.items():
        windows = nonoverlapping(group)
        assert all(windows.execution_date.iloc[1:].to_numpy() > windows.mark_date.iloc[:-1].to_numpy())
        for scope, subset in [
            ("全样本", group), ("无重叠窗口", windows),
            ("截至2026-09-16", group.loc[group.mark_date <= "2026-09-16"]),
            ("2026-09-16收盘后决策（含当日）", group.loc[group.index >= "2026-09-16"]),
        ]:
            rows.append(dict(group=label, scope=scope, **describe(subset)))
    summary = pd.DataFrame(rows)
    OUT.mkdir(parents=True, exist_ok=True)
    weak.to_csv(OUT / "weak_days.csv", encoding="utf-8-sig")
    summary.to_csv(OUT / "groups.csv", index=False, encoding="utf-8-sig")
    plt.rcParams.update({"font.family": "Microsoft YaHei", "axes.unicode_minus": False})
    fig, ax = plt.subplots(figsize=(9.4, 4.9), layout="constrained")
    y = np.arange(len(labels))
    for scope, color, offset in [("全样本", "#006b76", -.13), ("无重叠窗口", "#b76419", .13)]:
        sample = summary.loc[summary.scope == scope].set_index("group").loc[labels]
        ax.scatter(sample.down_pct, y + offset, c=color, label=scope, s=42, zorder=3)
        for pos, row in zip(y + offset, sample.itertuples()):
            if row.n:
                ax.annotate(f"{row.down}/{row.n}", (row.down_pct, pos), xytext=(6, 0),
                            textcoords="offset points", va="center", fontsize=9, color=color)
    ax.set_yticks(y, labels)
    ax.invert_yaxis()
    ax.axvline(50, color="#999999", linestyle="--", lw=1)
    ax.set(xlim=(-2, 112), xticks=range(0, 101, 20), xlabel="随后 5 日下跌比例（%） · 标注为下跌次数 / 有效次数",
           title="588060 近 20 日下跌时，哪种情形随后继续跌？")
    ax.legend(loc="lower right", frameon=False)
    fig.savefig(OUT / "five_day_declines.png", dpi=155)
    plt.close(fig)
    print(f"Weak days: {len(weak)}; complete: {len(valid)}; episodes: {weak.weak_episode.nunique()}")
    print(summary.round(2).to_string(index=False))


if __name__ == "__main__":
    main()
