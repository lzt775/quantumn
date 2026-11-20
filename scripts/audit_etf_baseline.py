"""Replay the frozen accounts and export the historical comparison curves."""
import json

import matplotlib.pyplot as plt
import pandas as pd

from track_etf_forward import ARCHIVE, FIRST, PROJECT, ROOT, build, digest, history, verified_inputs


def audit():
    freeze, calendar = verified_inputs()
    frames = history()
    previous = None
    parent = None
    rows = []
    files = sorted((ROOT / "sessions").glob("????-??-??.json"))
    if not files:
        raise ValueError("缺少冻结账户记录")
    days = [d for d in calendar if FIRST <= d <= files[-1].stem]
    if days != [p.stem for p in files]:
        raise ValueError("冻结账户记录日期不连续")
    for path in files:
        record = json.loads(path.read_bytes())
        if (record["date"] != path.stem or record["previous_sha256"] != parent
                or record["protocol_sha256"] != freeze["protocol_sha256"]):
            raise ValueError(f"账本摘要或日期不匹配 {path}")
        accounts = build(path.stem, calendar, frames, record["quotes"], previous, freeze)
        if accounts != record["accounts"]:
            raise ValueError(f"账户重放差异 {path}")
        for name, a in accounts.items():
            rows.append(dict(day=path.stem, account=name, equity=a["equity"], cash=a["cash"],
                             return_pct=100*a["net_return"], drawdown_pct=100*a["max_drawdown"],
                             commission=a["commission_total"], slippage=a["slippage_total"],
                             filled_shares=sum(abs(n) for n in a["fill"]["filled"])))
        previous, parent = record, digest(path)
    return pd.DataFrame(rows)


def main():
    replay = audit()
    out = PROJECT / "outputs/etf_baseline_audit"
    out.mkdir(exist_ok=True, parents=True)
    replay.to_csv(out / "forward_replay.csv", index=False, encoding="utf-8-sig")
    archive = ARCHIVE / "allocation_signals/trend_zone"
    records = pd.read_csv(archive / "accounts.csv", parse_dates=["date"])
    labels = {"daily_binary_0.00": "日频", "weekly_binary_0.00": "周频", "weekly_hold_0.02": "周频保持"}
    nav = records[records.scenario.isin(labels)].pivot(index="date", columns="scenario", values="equity")
    nav = nav[list(labels)].rename(columns=labels) / 100000
    if nav.isna().any().any() or nav.empty:
        raise ValueError("历史基线日期不匹配")
    dd = nav.div(nav.cummax().clip(lower=1)).sub(1).mul(100)
    plt.rcParams.update({"font.family": "Microsoft YaHei", "axes.unicode_minus": False})
    fig, (a, b) = plt.subplots(2, 1, sharex=True, figsize=(9, 5), layout="constrained")
    nav.plot(ax=a, ylabel="扣费净值", xlabel="")
    dd.plot(ax=b, legend=False, ylabel="回撤（%）", xlabel="")
    a.set_title(f"三组冻结规则的历史比较 · {nav.index[0]:%Y/%m/%d}—{nav.index[-1]:%Y/%m/%d}")
    fig.savefig(out / "historical_baselines.png", dpi=150)
    plt.close(fig)
    print(replay.to_string(index=False))


if __name__ == "__main__":
    main()
