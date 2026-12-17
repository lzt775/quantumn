"""ETF market adapter for the official RD-Agent factor and model runners."""
import json
import os
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from etf_explore_backtest import market_inputs, simulate
from rebuild_etf_inputs import read_share_volume
from rd_feature_set import peer_features, research_inputs, event_features
from quantumn.strategies.etf_research_window import account_sessions


def prepare(folder, ticker):
    sessions = account_sessions(Path(__file__).resolve().parents[1] / "outputs")
    if len(sessions) < 40:
        raise ValueError("ETF 账本不足以划分训练、验证和评估期")
    dates = sessions
    options = json.loads(os.getenv("RD_ETF_OPTIONS", "{}"))
    horizon = options.get("horizon", 1)
    a = len(dates) * options.get("train_pct", 60) // 100
    b = len(dates) * (options.get("train_pct", 60) + options.get("valid_pct", 20)) // 100
    if min(a, b-a, len(dates)-b) <= horizon+2:
        raise ValueError("所选预测期限和分割比例使训练、验证或评估区间过短")
    periods = dict(train=[dates[0], dates[a-horizon-2]], valid=[dates[a], dates[b-horizon-2]], test=[dates[b], dates[-1]])
    quotes, _, _, level, _, _ = market_inputs(dates[-1])
    q = quotes[ticker]
    adj = level[ticker] / (1000 * q.close)
    fields = {f: q[f] * adj for f in ("open", "high", "low", "close")}
    shares = q.volume_lots * 100 if "volume_lots" in q else read_share_volume(ticker, q.index)
    fields.update(volume=shares / adj, factor=adj, amount=q.amount_cny)
    frame = pd.DataFrame(fields).join(peer_features(level / 1000, ticker, auction=False)).astype("float32")
    frame = frame.join(event_features(frame.index, auction=False).astype("float32"))
    extra, coverage = research_inputs(frame, ticker, periods["train"], auction=False)
    if not frame.index.is_unique or not frame.index.is_monotonic_increasing or frame[["open","close"]].isna().any().any():
        raise ValueError("ETF 日线索引或开收盘价不完整")
    symbol = "SH" + ticker
    provider = folder / "provider"
    for sub in ("calendars", "instruments", f"features/{symbol.lower()}"):
        (provider / sub).mkdir(parents=True)
    (provider / "calendars/day.txt").write_text("\n".join(frame.index) + "\n")
    (provider / "instruments/all.txt").write_text(f"{symbol}\t{frame.index[0]}\t{frame.index[-1]}\n")
    for col in frame:
        np.r_[np.float32(0), frame[col].to_numpy()].astype("<f4").tofile(provider / f"features/{symbol.lower()}/{col}.day.bin")
    frame.columns = ["$" + c for c in frame]
    frame.index = pd.MultiIndex.from_arrays([pd.to_datetime(frame.index), [symbol] * len(frame)], names=["datetime","instrument"])
    isolate = options.get("direction") == "factor"
    if isolate:
        frame.to_hdf(folder/"holdout_features.h5", key="data")
        frame = frame.loc[:periods["valid"][1]]
    for name, data in (("full", frame), ("debug", frame.loc[:periods["train"][1]].tail(100))):
        target = folder / name
        target.mkdir()
        data.to_hdf(target / "daily_pv.h5", key="data")
        (target / "README.md").write_text("One ETF; split-adjusted OHLC and share volume, actual daily amount in CNY. Index: datetime, instrument. "+json.dumps(extra), encoding="utf-8")
    config = dict(ticker=ticker, periods=periods, cutoff=dates[b-1], end=dates[-1], candidates=[{"id":"RD"}],
                  horizon=horizon, threshold_bp=options.get("threshold_bp", 0), retain_pct=options.get("retain_pct", 50))
    config["extra_features"] = extra
    config["feature_coverage"] = coverage
    if isolate:
        config.update(evaluation_version=2, validation_cutoff=dates[a-1], validation_end=dates[b-1])
    (folder / "etf_protocol.json").write_text(json.dumps(config, indent=2), encoding="utf-8")


def evaluate():
    import qlib
    from qlib.workflow import R
    qlib.init(provider_uri=os.environ["RD_QLIB_PROVIDER"], kernels=1)
    plan = json.loads(Path(os.environ["RD_ETF_PROTOCOL"]).read_bytes())
    experiment = R.get_exp(experiment_name=os.environ["etf_exp_name"], create=False)
    recorders = list(experiment.list_recorders().values())
    if len(recorders) != 1 or recorders[0].status != "FINISHED":
        raise ValueError("ETF 实验未产生唯一的已完成预测")
    scores = recorders[0].load_object("pred.pkl").iloc[:, 0].unstack("instrument")
    valid = plan.get("evaluation_version") == 2
    if valid:
        Path("validation_recorder.json").write_text(json.dumps(dict(
            experiment=recorders[0].experiment_id, recorder=recorders[0].id)), encoding="utf8")
    if valid:
        from quantumn.rd_policies import compare_rules
        def replay(i, rule):
            return account_metrics(dict(plan,rule=rule),scores,Path(f"rule_{os.environ['etf_exp_name']}_{i}"),True,False)
        choice = compare_rules(plan, replay)
        if choice and choice["selected"]:
            plan["rule"] = choice["rows"][choice["selected"]]["rule"]
    account_metrics(plan, scores, Path("account_" + os.environ["etf_exp_name"]), valid)


def account_metrics(plan, scores, dest, valid, publish=True):
    scores = scores.copy()
    scores.columns = [str(c).upper().removeprefix("SH") for c in scores.columns]
    scores.index = pd.to_datetime(scores.index).strftime("%Y-%m-%d")
    ticker = plan["ticker"]
    calendar = Path(os.environ["RD_ETF_PROTOCOL"]).parent / "provider/calendars/day.txt"
    begin, end = plan["periods"]["valid" if valid else "test"]
    if valid:
        plan = dict(plan, cutoff=plan["validation_cutoff"], end=plan["validation_end"])
    expected = [day for day in calendar.read_text().splitlines() if begin <= day <= end]
    if not expected or list(scores) != [ticker] or list(scores.index) != expected or not np.isfinite(scores[ticker]).all():
        raise ValueError(f"{ticker} 预测未完整对齐评估期 {begin} 至 {end}，请检查缺失日期和非有限分数")
    orders=scores.copy()
    if Path("study.json").exists() and Path("combined_factors_df.parquet").exists():
        names=json.loads(Path("study.json").read_bytes())["selected"]["names"]
        candidate=pd.read_parquet("combined_factors_df.parquet")["feature"].xs("SH"+ticker,level="instrument")
        candidate.index=pd.to_datetime(candidate.index).strftime("%Y-%m-%d")
        orders.loc[~np.isfinite(candidate[names].reindex(scores.index)).all(axis=1),ticker]=np.nan
    base, rd = simulate(plan, dest, "validation", predictions=orders)
    accounts = [pd.read_csv(dest / f"{key}_account.csv", index_col="date").equity for key in ("baseline","RD")]
    relative = (accounts[1] / accounts[0]).loc[plan["cutoff"]:]
    excess = relative.pct_change().dropna()
    quotes, _, _, level, _, _ = market_inputs(plan["end"])
    adjusted_open = quotes[ticker].open * level[ticker] / quotes[ticker].close
    label = adjusted_open.shift(-1-plan.get("horizon", 1))/adjusted_open.shift(-1)-1
    ic = scores[ticker].corr(label.reindex(scores.index)) if scores[ticker].nunique() > 1 else np.nan
    metrics = {"IC":ic, "1day.excess_return_with_cost.annualized_return":relative.iloc[-1] ** (252/len(excess))-1,
               "1day.excess_return_with_cost.max_drawdown":float((relative/relative.cummax()-1).min()),
               "portfolio_net_pct":rd["net_pct"], "baseline_net_pct":base["net_pct"], "gain_pp":rd["gain_pp"],
               "max_drawdown_pct":rd["max_drawdown_pct"], "triggers":rd["triggers"][ticker], "cost_cny":rd["cost_cny"]}
    metrics["changed_days"] = rd["changed_days"]
    if publish:
        from rd_factor_lab import publish as publish_lab
        def compare(name, pred):
            return account_metrics(plan, pred.to_frame(ticker), dest / name, True, publish=False)
        publish_lab(plan, label, compare, scores[ticker], metrics)
        pd.Series(metrics).to_csv("qlib_res.csv")
        pd.concat(accounts, axis=1, keys=["baseline","candidate"]).to_parquet("ret.parquet")
    return metrics


if __name__ == "__main__":
    if len(sys.argv) == 3:
        prepare(Path(sys.argv[1]), sys.argv[2])
    else:
        evaluate()
