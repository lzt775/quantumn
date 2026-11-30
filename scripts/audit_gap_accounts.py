"""Reconcile a completed opening-gap experiment against its frozen three-ETF ledger."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from track_588170_gap import CODES, advance


def reconcile(folder, ledger, trades):
    protocol = json.loads((folder / "etf_protocol.json").read_bytes())
    sessions = json.loads((folder / "gap_sessions.json").read_bytes())
    first, last = protocol["periods"]["test"]
    days = [day for day in sorted(sessions) if first <= day <= last]
    if days != list(ledger.index):
        raise ValueError("评估日历与成交账本不一致")
    start = protocol["start"]
    details = []
    for model in ("baseline", "all_high", "model"):
        account = start
        for day in days:
            s, row = sessions[day], ledger.loc[day]
            q = s["current"]["quotes"]["588170"]
            high = q["open"] > s.get("auction_prior_close", q["prior_close"])
            sell = high and (model == "all_high" or (model == "model" and row.score < 0))
            previous_equity = account["equity"]
            account = advance(account, s["previous"], s["current"], s["first"], s["second"], sell)
            fills = [account["normal_fill"], account["overlay_fill"]]
            cost = sum(sum(fill["fees"]) + sum(fill["slippage"]) for fill in fills)
            gross = sum(np.abs(fill["filled"]) @ fill["opening"] for fill in fills)
            order = account["overlay_fill"]["filled"][0]
            for phase, fill in zip(("normal", "overlay"), fills, strict=True):
                for index, (code, qty, price) in enumerate(zip(CODES, fill["filled"], fill["opening"], strict=True)):
                    if qty:
                        trades.append(dict(date=day, account=model, phase=phase, ticker=code,
                                           shares=qty, reference_price=price, gross_cny=abs(qty)*price,
                                           commission=fill["fees"][index], slippage=fill["slippage"][index]))
            np.testing.assert_allclose([account["equity"], cost, order],
                                       [row[model], row[model+"_cost"], row[model+"_order"]], rtol=0, atol=1e-6)
            details.append(dict(date=day, account=model, order=order, turnover=gross/previous_equity,
                                cost=cost, net_return=account["equity"]/previous_equity-1))
    daily = pd.DataFrame(details)
    accounts = {}
    for name, group in daily.groupby("account"):
        accounts[name] = dict(net_pct=100*(ledger[name].iloc[-1]/start["equity"]-1),
                              turnover_multiple=group.turnover.sum(), fees_and_slippage=group.cost.sum(),
                              actual_overlay_days=int(group.order.ne(0).sum()))
    pnl = (ledger.model-ledger.all_high).diff()
    pnl.iloc[0] = ledger.model.iloc[0]-ledger.all_high.iloc[0]
    peak = str(pnl.idxmax()) if pnl.max() > 1e-7 else None
    omission = None
    if peak:
        # Omit both realized daily return observations; later holdings follow the actual path.
        returns = daily.pivot(index="date", columns="account", values="net_return").drop(index=peak)
        cumulative = (1+returns).prod()
        omission = 100*(cumulative.model-cumulative.all_high)
    return dict(accounts=accounts, sessions=len(days), high_opens=int(ledger.gap.gt(0).sum()),
                changed_overlay_dates=ledger.index[ledger.model_order.ne(ledger.all_high_order)].tolist(),
                largest_positive_contribution_day=peak, contribution_cny=float(pnl.max()) if peak else 0.,
                gain_over_all_high_pp_excluding_that_daily_return=omission)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--trades-dir", type=Path, help="按 Qlib 工作区输出逐笔模拟成交")
    args = parser.parse_args()
    folder = args.run
    records = {}
    for path in sorted((folder/"workspaces").glob("*/auction_daily.csv")):
        ledger = pd.read_csv(path, index_col="date")
        trades = []
        records[path.parent.name] = dict(with_new_factors=(path.parent/"combined_factors_df.parquet").is_file(),
                                         **reconcile(folder, ledger, trades))
        if args.trades_dir:
            args.trades_dir.mkdir(parents=True, exist_ok=True)
            columns = ["date", "account", "phase", "ticker", "shares", "reference_price", "gross_cny", "commission", "slippage"]
            pd.DataFrame(trades, columns=columns).to_csv(args.trades_dir/f"{path.parent.name}_fills.csv", index=False)
    if not records:
        raise SystemExit("尚无已生成的竞价账户账本")
    print(json.dumps(records, ensure_ascii=False, indent=2, allow_nan=False))
