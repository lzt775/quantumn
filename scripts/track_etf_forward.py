"""Record one closed session in the frozen, local three-ETF paper portfolio."""
import argparse
import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile

import numpy as np
import pandas as pd
import requests
from quantumn.strategies import etf_forward_v1
from quantumn.strategies.etf_forward_v1 import (
    CODES, LOT, SLIPPAGE, close_location_scores, commission, fit_buys, weekly_direction,
)

PROJECT = Path(__file__).resolve().parents[1]
ARCHIVE = PROJECT/"outputs/01a0d206-1797-72e3-a158-b2dea8197a7e/etf_core_cash_20261118"
ROOT = PROJECT/"outputs/etf_forward_v1"

SHANGHAI = timezone(timedelta(hours=8))
FIRST = "2026-11-19"
FIELDS = ["open","high","low","close","amount_cny"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def publish(path, obj):
    # Link a fully written file into place; retries cannot replace a prior order.
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False,mode="w",encoding="utf8") as tmp:
        name=tmp.name
        json.dump(obj,tmp,ensure_ascii=False,indent=2,allow_nan=False)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        os.link(name,path)
    finally:
        Path(name).unlink()


def history():
    frames={}
    for c in CODES:
        q=pd.read_csv(ARCHIVE/"history"/f"{c}_exchange.csv",index_col="date").loc[:"2026-11-17",FIELDS].copy()
        record=json.loads((ARCHIVE/"intraday"/f"tencent_{c}_101.json").read_text("utf8"))["data"]["sh"+c]
        date,op,cl,hi,lo,_=record["day"][-1]
        qt=record["qt"]["sh"+c]
        assert date=="2026-11-18" and qt[30].startswith("20261118")
        q.loc[date]=[float(v) for v in (op,hi,lo,cl,qt[35].split("/")[-1])]
        frames[c]=q
    return frames


def fetch_closed(day):
    quotes={}
    evidence={}
    for c in CODES:
        symbol="sh"+c
        tx=requests.get("https://qt.gtimg.cn/q="+symbol,timeout=12)
        sn=requests.get("https://hq.sinajs.cn/list="+symbol,headers={"Referer":"https://finance.sina.com.cn"},timeout=12)
        tx.raise_for_status()
        sn.raise_for_status()
        t=tx.content.decode("gb18030",errors="replace").split('"')[1].split("~")
        s=sn.content.decode("gb18030",errors="replace").split('"')[1].split(",")
        if t[2]!=c or t[30][:8]!=day.replace("-","") or s[30]!=day or min(t[30][8:],s[31].replace(":",""))<"150000":
            raise ValueError(f"{c} awaiting final quotes for {day}: {t[30]}, {s[30:32]}")
        a=np.array([s[i] for i in (1,4,5,3,9)],float)
        b=np.array([t[5],t[33],t[34],t[3],t[35].split("/")[-1]],float)
        np.testing.assert_allclose(a[:4],b[:4],rtol=0,atol=1e-8)
        assert 0<a[2]<=min(a[0],a[3])<=max(a[0],a[3])<=a[1] and min(a[4],b[4])>0
        quotes[c]=dict(zip(FIELDS,b.tolist()),prior_close=float(t[4]))
        evidence[c]=dict(tencent_url=tx.url,sina_url=sn.url,tencent=tx.content.decode("gb18030",errors="replace"),
                         sina=sn.content.decode("gb18030",errors="replace"),amount_gap_cny=float(a[4]-b[4]))
    return quotes,evidence


def settle(cash,shares,request,opening):
    sells=np.minimum(request,0)
    assert (shares+sells>=0).all()
    sale=-sells*opening*(1-SLIPPAGE)
    available=cash+(sale-commission(sale)).sum()
    buys=fit_buys(np.maximum(request,0)//LOT,opening*(1+SLIPPAGE),available)*LOT
    purchase=buys*opening*(1+SLIPPAGE)
    fees=commission(purchase)+commission(sale)
    fill=buys+sells
    cash=float(available-(purchase+commission(purchase)).sum())
    impact=np.abs(fill)*opening*SLIPPAGE
    assert cash>=-1e-6
    end=shares+fill
    np.testing.assert_allclose(cash+end@opening+fees.sum()+impact.sum(),
                               available-(sale-commission(sale)).sum()+shares@opening,rtol=0,atol=1e-6)
    return cash,end,dict(filled=fill.tolist(),opening=opening.tolist(),fees=fees.tolist(),slippage=impact.tolist())


def build(day,calendar,frames,quotes,prev,freeze):
    loc=calendar.index(day)
    next_day=calendar[loc+1]
    for c,q in frames.items():
        if not np.isclose(q.close.iloc[-1],quotes[c]["prior_close"],rtol=0,atol=1e-7):
            raise ValueError(f"{c} investigate reference price / corporate action before recording")
        q.loc[day]=[quotes[c][f] for f in FIELDS]
    close=pd.DataFrame({c:q.close for c,q in frames.items()}).dropna()
    op=np.array([quotes[c]["open"] for c in CODES])
    price=close.loc[day].to_numpy()
    pressure=close_location_scores(frames)
    # For the weekly state, replay from the exact archived decisions until 11-13.
    historical=pd.read_csv(ARCHIVE/"allocation_signals/trend_zone/targets.csv")
    weekly=historical.query("scenario=='weekly_hold_0.02' and initial==False").signal_date.unique().tolist()
    weekly+= [d for i,d in enumerate(calendar[:-1]) if FIRST<=d<=day and
              pd.Timestamp(d).to_period("W-FRI")!=pd.Timestamp(calendar[i+1]).to_period("W-FRI")]
    audit=pd.read_csv(ARCHIVE/"allocation_signals/close_signal/price_audit.csv")
    levels=close.copy()
    for c in CODES:
        mult=audit[audit.etf.astype(str)==c].set_index("date").multiplier
        levels[c]=(close[c]*1000).round()*mult.reindex(close.index).ffill()
    returns=levels.pct_change(20,fill_method=None)
    states=weekly_direction(returns.loc[sorted(set(weekly))],.02)
    results={}
    for key in freeze["cases"]:
        last=prev["accounts"][key] if prev else {}
        shares=np.array(last.get("shares",freeze["opening_shares"]),dtype=int)
        cash=float(last.get("cash",freeze["start_equity"]))
        pending=last.get("plan")
        if pending:
            assert pending["execute_on"]==day
            assert prev["recorded_at"]<day+"T09:15:00"
        cash,shares,fill=settle(cash,shares,np.array(pending["request_shares"] if pending else [0,0,0]),op)
        equity=float(cash+shares@price)
        plan=None
        if key=="daily_binary" or day in weekly or not prev:
            signal_day=day if key=="daily_binary" else max(weekly)
            change=returns.loc[signal_day]
            state=(states.loc[signal_day] if key=="weekly_hold" else change.gt(0).astype(float))
            rank=pressure.loc[signal_day,list(CODES)].rank()
            base=np.full(3,.10+.70*state.sum()/9)
            weights=.10+(base.sum()-.30)*rank.to_numpy()/rank.sum()
            current=shares*price/equity
            target=np.maximum(1,np.floor(weights*equity/price/LOT)).astype(int)*LOT
            target=np.where(abs(current-weights)<.05,shares,target)
            plan=dict(signal_date=signal_day,execute_on=next_day,trend_return=change.to_dict(),
                      state=state.to_dict(),score=pressure.loc[signal_day,list(CODES)].to_dict(),
                      target_weight=weights.tolist(),request_shares=(target-shares).tolist())
        fee_total=last.get("commission_total",0.)+sum(fill["fees"])
        impact_total=last.get("slippage_total",0.)+sum(fill["slippage"])
        peak=max(last.get("peak_equity",freeze["start_equity"]),equity)
        results[key]=dict(cash=cash,shares=shares.tolist(),equity=equity,fill=fill,plan=plan,
                          peak_equity=peak,max_drawdown=max(last.get("max_drawdown",0.),1-equity/peak),
                          net_return=equity/freeze["start_equity"]-1,commission_total=fee_total,
                          slippage_total=impact_total)
    return results


def verified_inputs():
    freeze=json.loads((ROOT/"freeze.json").read_text("utf-8-sig"))
    if digest(PROJECT/"docs/三只ETF前瞻跟踪.md") != freeze["protocol_sha256"]:
        raise ValueError("Frozen protocol changed")
    hashes=json.loads((ROOT/"inputs.sha256.json").read_text("utf-8-sig"))
    for relative,expected in hashes.items():
        original = ROOT/"frozen_source/track_etf_forward.py" if relative == "scripts/track_etf_forward.py" else PROJECT/relative
        if digest(original)!=expected:
            raise ValueError(f"Frozen forward input changed: {relative}")
    runtime=json.loads((PROJECT/"configs/etf_forward_v1_runtime.json").read_text("utf8"))
    for path in (Path(__file__), Path(etf_forward_v1.__file__)):
        if digest(path) != runtime[path.name]:
            raise ValueError(f"Migrated forward implementation changed: {path}")
    cal=(PROJECT/"qlib_data/cn_data_2026-11-16/calendars/day_future.txt").read_text().split()
    return freeze, cal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-opening", action="store_true", help="Replay the archived opening session offline")
    args = parser.parse_args()
    freeze, cal = verified_inputs()
    folder=ROOT/"sessions"
    if args.verify_opening:
        record=json.loads((folder/(FIRST+".json")).read_text("utf8"))
        replay=build(FIRST,cal,history(),record["quotes"],None,freeze)
        if replay != record["accounts"]:
            raise ValueError("Opening account replay differs from the original")
        print(f"{FIRST}: all {len(replay)} accounts match the frozen record")
        return
    now=datetime.now(SHANGHAI)
    day=now.date().isoformat()
    folder.mkdir(exist_ok=True)
    path=folder/(day+".json")
    if path.exists():
        print(f"Already recorded: {path}")
        return
    previous=None
    frames=history()
    parent_hash=None
    for date in [d for d in cal if FIRST<=d<day]:
        record=folder/(date+".json")
        previous=json.loads(record.read_text("utf8"))
        assert previous["date"]==date and previous["protocol_sha256"]==freeze["protocol_sha256"]
        assert previous["previous_sha256"]==parent_hash
        parent_hash=digest(record)
        for c in CODES:
            frames[c].loc[date]=[previous["quotes"][c][f] for f in FIELDS]
    if day not in cal or now.strftime("%H:%M")<"15:00":
        print("No closed session to record",day)
        return
    quotes,evidence=fetch_closed(day)
    accounts=build(day,cal,frames,quotes,previous,freeze)
    publish(path,dict(date=day,recorded_at=datetime.now(SHANGHAI).isoformat(),codes=list(CODES),quotes=quotes,
                      sources=evidence,accounts=accounts,protocol_sha256=freeze["protocol_sha256"],
                      tracker_sha256=digest(Path(__file__)),strategy_sha256=digest(Path(etf_forward_v1.__file__)),
                      previous_sha256=parent_hash))
    print(path)


if __name__=="__main__":
    main()
