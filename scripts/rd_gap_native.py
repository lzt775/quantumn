"""Point-in-time auction features and intraday account evaluator for RD fin_quant."""
import json
import os
from pathlib import Path
import sys
from collections import defaultdict

import numpy as np
import pandas as pd

from track_588170_gap import advance, minute_prices, read
from rd_gap_history import TIMES, historical_bars
from rd_feature_set import peer_features, research_inputs, event_features
from track_etf_forward import ARCHIVE, CODES, PROJECT, ROOT, history
from quantumn.strategies.etf_allocation import weights
from quantumn.strategies.etf_forward_v1 import close_location_scores
from quantumn.data.etf_sessions import FIRST_EXTENSION, market_cache

SYMBOL = "SH588170"
END = "2026-11-25"
# The first signal follows 21 complete daily closes (20-session trend at the previous close).
PERIODS = dict(train=["2025-05-12", "2026-08-21"], valid=["2026-08-24", "2026-09-16"],
               test=["2026-09-17", END])
DESCRIPTION = ("Each row is a snapshot just after today's auction. $gap is today's open divided by previous "
               "close minus one. $auctionopen is today's adjusted opening price. All standard fields "
               "($open, $high, $low, $close, $volume, $amount, $factor) are from the previous completed session. "
               "OHLC and share volume are already split-adjusted. Do not multiply prices by $factor again. "
               "Only these features are observable. No negative shifts or future rolling windows.")


def archived_inputs():
    frames = history()
    c = "588170"
    volume = pd.read_csv(ARCHIVE / "history/588170_exchange.csv", index_col="date").volume_lots * 100
    tick = read(ARCHIVE / "intraday/tencent_588170_101.json")["data"]["sh588170"]["day"][-1]
    assert tick[0] == "2026-11-18"
    volume.loc[tick[0]] = float(tick[5]) * 100
    for path in sorted((ROOT / "sessions").glob("*.json")):
        if path.stem > END:
            break
        s = read(path)
        for code in CODES:
            q = s["quotes"][code]
            assert np.isclose(frames[code].close.iloc[-1], q["prior_close"])
            frames[code].loc[path.stem] = [q[k] for k in frames[code]]
        volume.loc[path.stem] = float(s["sources"][c]["sina"].split('"')[1].split(",")[8])
    closes = pd.DataFrame({code: frames[code].close for code in CODES})
    audit = pd.read_csv(ARCHIVE / "allocation_signals/close_signal/price_audit.csv", dtype={"etf": str})
    mult = audit.pivot(index="date", columns="etf", values="multiplier").reindex_like(closes).ffill()
    saved = pd.read_csv(ARCHIVE / "allocation_signals/trend_zone/accounts.csv").query("scenario=='daily_binary_0.00'").set_index("date")
    start = saved.loc[[PERIODS["train"][1], PERIODS["valid"][1]]]
    directory = ARCHIVE / "intraday"
    bars = pd.read_csv(directory / "bars.csv").query("etf==588170 and source=='sina' and minutes==5")
    bars = bars.rename(columns={"time":"day","lots":"volume"}).to_dict("records")
    recent = read(PROJECT / "outputs/588170_opening_gap_20261125/recent_5min.json")
    bars.extend(row for row in recent if row["day"]>"2026-11-18 15:00:00")
    return frames, volume, mult, start, bars


def replay_reference(frames, closes, trend, ranks):
    """Extend the historical baseline with the original daily engine, separate from advance()."""
    from study_etf_trend_eligibility import run_account, verify

    opening = pd.DataFrame({code: frames[code].open for code in CODES})
    days = set(pd.read_csv(ARCHIVE / "breadth/breadth.csv").date)
    days.update(closes.loc["2026-11-17":].index)

    def policy(_, i, core):
        return weights("A", trend.iloc[i].to_numpy(), ranks.iloc[i].to_numpy(), core)

    daily, trades, _ = run_account("baseline", .10, closes, opening, closes, days, policy, band=.05)
    verify(daily, trades, closes)
    return daily.set_index("date")


def prepare(folder):
    snapshot = os.getenv("RD_GAP_MARKET_SNAPSHOT")
    if snapshot:
        from rebuild_auction_inputs import load_inputs
        frames, volume, mult, start, bars = load_inputs(Path(snapshot), END, [PERIODS["train"][1], PERIODS["valid"][1]])
    else:
        frames, volume, mult, start, bars = archived_inputs()
        cache = market_cache(PROJECT / "outputs")
        for day, daily in sorted(cache["sessions"].items()):
            if day <= END:
                continue
            if day not in cache["minutes"]:
                raise ValueError(f"{day} 缺少 588170 分时数据，请重新同步收盘数据")
            for code in CODES:
                if daily[code]["prior_close"] != frames[code].close.iloc[-1]:
                    raise ValueError(f"{code} {day} 与前一交易日不连续")
                frames[code].loc[day] = [daily[code][key] for key in frames[code].columns]
            volume.loc[day] = daily["588170"]["shares"]
            bars.extend(cache["minutes"][day]["bars"])
        mult = mult.reindex(frames["588170"].index).ffill()
    end = frames["588170"].index[-1]
    if end < END:
        raise ValueError(f"竞价输入未覆盖原评估截止日 {END}")
    periods = dict(PERIODS, test=[PERIODS["test"][0], end])
    c = "588170"
    closes = pd.DataFrame({code: frames[code].close for code in CODES})
    adj = mult[c]
    quote = frames[c]
    data = quote[["open","high","low","close"]].mul(adj, axis=0)
    data = data.assign(volume=volume/adj, amount=quote.amount_cny, factor=adj).shift(1)
    data["auctionopen"] = quote.open * adj
    data["gap"] = data.auctionopen / data.close - 1
    data = data.loc[quote.index[1:]].astype("float32")
    assert np.isfinite(data.to_numpy()).all()
    data = data.join(peer_features(closes * mult, c, auction=True).astype("float32"))
    data = data.join(event_features(data.index, auction=True).astype("float32"))
    extra, coverage = research_inputs(data, c, periods["train"], auction=True)
    def account(day):
        row = start.loc[day]
        return dict(cash=row.cash, shares=[int(row["shares_"+code]) for code in CODES], equity=row.equity)
    protocol = dict(ticker=c, protocol_type="opening_gap", evaluation_version=2, periods=periods,
                    cutoff=PERIODS["valid"][1], end=end, start=account(PERIODS["valid"][1]),
                    validation_start_account=account(PERIODS["train"][1]))
    trend = ((closes*1000).round()*mult).pct_change(20).gt(0)
    ranks = close_location_scores(frames).rank(axis=1)
    reference = None if snapshot else replay_reference(frames, closes, trend, ranks)
    by_day = defaultdict(dict)
    for bar in bars:
        day, time = bar["day"].split(" ")
        if time in TIMES:
            by_day[day][time] = bar
    train_start, train_end = PERIODS["train"]
    train_days = data.loc[train_start:train_end].index
    if train_days.empty or (train_days[0], train_days[-1]) != (train_start, train_end):
        raise ValueError(f"日线未完整覆盖训练区间 {train_start} 至 {train_end}")
    missing = {d for d in train_days if len(by_day[d]) != len(TIMES)}
    if missing:
        extra = historical_bars(train_days, PROJECT / "outputs/rdagent_inputs/auction_history")
        for bar in extra:
            day, time = bar["day"].split(" ")
            if day in missing:
                by_day[day][time] = bar
    sessions = {}
    labels = pd.DataFrame(index=data.index, columns=["entryprice","exitprice"], dtype=float)
    for d in data.loc[PERIODS["train"][0]:].index:
        prev = closes.index[closes.index.get_loc(d)-1]
        q = {code: dict(frames[code].loc[d], prior_close=closes.at[prev,code]) for code in CODES}
        if len(by_day[d]) != len(TIMES):
            raise ValueError(f"{d} 缺少 588170 的 09:35 或 09:40 五分钟线")
        first, second, _ = minute_prices(by_day[d].values(),d,q[c])
        w = weights("A",trend.loc[prev].to_numpy(),ranks.loc[prev].to_numpy(),.10)
        # Convert yesterday's raw close into today's share units on a split date.
        auction_prior_close = closes.at[prev,c] * (adj.at[prev] / adj.at[d])
        sessions[d] = dict(previous={"quotes":{code:{"close":closes.at[prev,code]} for code in CODES},
                                     "accounts":{"daily_binary":{"plan":{"target_weight":w.tolist()}}}},
                           current={"quotes":q}, first=first, second=second, auction_prior_close=auction_prior_close,
                           minute_source="华尔街见闻" if d in missing else "新浪归档")
        if reference is not None and d >= FIRST_EXTENSION:
            row = reference.loc[d]
            sessions[d]["replayed_baseline"] = dict(cash=row.cash, equity=row.equity,
                                                      shares=[int(row["shares_" + code]) for code in CODES])
        labels.loc[d] = [second, quote.close[d]]
    protocol["coverage"] = {}
    for phase,(begin,stop) in periods.items():
        segment = [s for d,s in sessions.items() if begin <= d <= stop]
        protocol["coverage"][phase] = dict(sessions=len(segment),
            high_opens=sum(int(s["current"]["quotes"][c]["open"] > s["auction_prior_close"]) for s in segment),
            supplemented=sum(s["minute_source"] == "华尔街见闻" for s in segment))
    provider = folder / "provider"
    feat = provider / "features/sh588170"
    for sub in (feat,provider/"calendars",provider/"instruments"):
        sub.mkdir(parents=True)
    (provider/"calendars/day.txt").write_text("\n".join(data.index)+"\n")
    (provider/"instruments/all.txt").write_text(f"{SYMBOL}\t{data.index[0]}\t{end}\n")
    for name,values in data.join(labels).items():
        np.r_[np.float32(0),values.to_numpy(dtype="<f4")].tofile(feat / (name+".day.bin"))
    data.columns = ["$"+k for k in data]
    data.index = pd.MultiIndex.from_arrays([pd.to_datetime(data.index),[SYMBOL]*len(data)],names=["datetime","instrument"])
    data.to_hdf(folder/"holdout_features.h5", key="data")
    for name,frame in (("full",data.loc[:PERIODS["valid"][1]]),("debug",data.loc[:PERIODS["train"][1]].tail(100))):
        path=folder/name
        path.mkdir()
        frame.to_hdf(path/"daily_pv.h5",key="data")
        (path/"README.md").write_text(DESCRIPTION+" "+json.dumps(extra),encoding="utf-8")
    protocol["extra_features"] = extra
    protocol["feature_coverage"] = coverage
    for name,obj in (("etf_protocol",protocol),("gap_sessions",sessions)):
        (folder/(name+".json")).write_text(json.dumps(obj,allow_nan=False),encoding="utf-8")


def evaluate():
    import qlib
    from qlib.workflow import R
    qlib.init(provider_uri=os.environ["RD_QLIB_PROVIDER"],kernels=1)
    folder=Path(os.environ["RD_ETF_PROTOCOL"]).parent
    protocol=read(folder/"etf_protocol.json")
    sessions=read(folder/"gap_sessions.json")
    recs=list(R.get_exp(experiment_name=os.environ["etf_exp_name"],create=False).list_recorders().values())
    if len(recs)!=1 or recs[0].status!="FINISHED":
        raise ValueError("Missing completed Qlib recorder")
    prediction=recs[0].load_object("pred.pkl").iloc[:,0].unstack("instrument")
    assert list(prediction)==[SYMBOL]
    scores=prediction[SYMBOL]
    scores.index=pd.to_datetime(scores.index).strftime("%Y-%m-%d")
    phase = "valid" if protocol.get("evaluation_version") == 2 else "test"
    if phase == "valid":
        from quantumn.rd_policies import compare_rules
        choice = compare_rules(protocol,lambda i,rule: account_ledger(dict(protocol,rule=rule),sessions,scores,phase)[1])
        if choice and choice["selected"]:
            protocol["rule"] = choice["rows"][choice["selected"]]["rule"]
    ledger, metrics = account_ledger(protocol, sessions, scores, phase)
    from rd_factor_lab import publish
    label = pd.Series({day:s["current"]["quotes"]["588170"]["close"]/s["second"]-1
                       for day,s in sessions.items() if day <= protocol["periods"]["valid"][1]})
    publish(protocol, label, lambda name, pred: account_ledger(protocol, sessions, pred, "valid")[1], scores, metrics)
    ledger.to_csv("auction_daily.csv")
    pd.Series(metrics).to_csv("qlib_res.csv")
    ledger[["baseline","model"]].to_parquet("ret.parquet")
    if phase == "valid":
        (Path.cwd()/"validation_recorder.json").write_text(json.dumps(dict(
            experiment=recs[0].experiment_id, recorder=recs[0].id)), encoding="utf8")


def account_ledger(protocol, sessions, scores, phase):
    from quantumn.rd_policies import fraction
    begin, end = protocol["periods"][phase]
    days = [d for d in sorted(sessions) if begin <= d <= end]
    if not days or list(scores.index) != days or not np.isfinite(scores).all():
        raise ValueError(f"{phase} 预测和评估交易日未逐日对齐")
    start = protocol["validation_start_account"] if phase == "valid" else protocol["start"]
    states={k:start for k in ("baseline","all_high","model")}
    rows=[]
    for d in days:
        s=sessions[d]
        q=s["current"]["quotes"]["588170"]
        prior = s.get("auction_prior_close", q["prior_close"])
        high=q["open"]>prior
        row=dict(date=d,score=scores[d],gap=q["open"]/prior-1,label=q["close"]/s["second"]-1)
        for key in states:
            size = fraction(scores[d],protocol["rule"]) if key=="model" and protocol.get("rule") else 1.
            trigger=high and (key=="all_high" or (key=="model" and scores[d]<0 and size>0))
            row[key+"_signal"] = bool(trigger)
            state=advance(states[key],s["previous"],s["current"],s["first"],s["second"],trigger,size)
            if key == "model":
                # Keep the counterfactual on the model's own account path.
                possible = state
                if high and not trigger:
                    possible = advance(states[key], s["previous"], s["current"], s["first"], s["second"], True)
                row["model_sellable_shares"] = -possible["overlay_fill"]["filled"][0]
            row[key]=state["equity"]
            row[key+"_order"]=state["overlay_fill"]["filled"][0]
            row[key+"_cost"]=sum(sum(state[fill][cost]) for fill in ("normal_fill","overlay_fill") for cost in ("fees","slippage"))
            states[key]=state
        rows.append(row)
    ledger=pd.DataFrame(rows).set_index("date")
    initial=start["equity"]
    net=100*(ledger[list(states)].iloc[-1]/initial-1)
    relative=np.r_[1,ledger.model/ledger.baseline]
    draw=lambda a: (a/np.maximum.accumulate(a)-1).min()
    metrics={"IC":ledger.score.corr(ledger.label),"1day.excess_return_with_cost.annualized_return":relative[-1]**(252/len(days))-1,
             "1day.excess_return_with_cost.max_drawdown":draw(relative),"portfolio_net_pct":net.model,"baseline_net_pct":net.baseline,
             "gain_pp":net.model-net.baseline,"all_high_net_pct":net.all_high,"gain_over_all_high_pp":net.model-net.all_high,
             "max_drawdown_pct":-100*draw(np.r_[initial,ledger.model]),"triggers":int(ledger.model_order.ne(0).sum()),
             "signal_days":int(ledger.model_signal.sum()), "changed_days":int(ledger.model_order.ne(0).sum()),
             "eligible_days":int(ledger.model_sellable_shares.gt(0).sum()),
             "blocked_days":int((ledger.model_signal & ledger.model_order.eq(0)).sum()),
             "cost_cny":ledger.model_cost.sum()}
    return ledger, metrics


if __name__=="__main__":
    if len(sys.argv)==3:
        prepare(Path(sys.argv[1]))
    else:
        evaluate()
