"""Append completed 588170 gap-sell paper sessions using the daily_binary archive."""
from datetime import datetime
import hashlib
import json
from pathlib import Path

import numpy as np
import requests

from track_etf_forward import CODES, LOT, PROJECT, ROOT, SHANGHAI, digest, publish, settle

DEST = PROJECT / "outputs/588170_opening_gap_20261125/forward"
ANCHOR = "2026-11-25"
SOURCE = "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData"


def read(path):
    return json.loads(path.read_bytes())


def advance(state, previous, current, first_close, next_open, trigger, fraction=1.):
    quotes = current["quotes"]
    op = np.array([quotes[c]["open"] for c in CODES])
    close = np.array([quotes[c]["close"] for c in CODES])
    last = np.array([previous["quotes"][c]["close"] for c in CODES])
    np.testing.assert_allclose(last, [quotes[c]["prior_close"] for c in CODES], rtol=0, atol=1e-7)
    weights = np.array(previous["accounts"]["daily_binary"]["plan"]["target_weight"])
    cash = state["cash"]
    overnight = np.array(state["shares"], dtype=int)
    prior_equity = cash + overnight @ last
    target = np.maximum(1, np.floor(weights*prior_equity/last/LOT).astype(int))*LOT
    normal = np.where(abs(overnight*last/prior_equity-weights)<.05, 0, target-overnight)
    cash, held, base_fill = settle(cash, overnight, normal, op)
    eq = cash + held @ op
    known_equity = eq + held[0]*(first_close-op[0])
    floor = max(np.ceil(.10*eq/op[0]/LOT), np.ceil(.10*known_equity/first_close/LOT))*LOT
    if not 0 <= fraction <= 1:
        raise ValueError("减仓比例超出竞价上限")
    qty = int(min(np.floor(.02*fraction*eq/op[0]/LOT)*LOT, overnight[0], max(0,held[0]-floor))) if trigger else 0
    mark = op.copy()
    mark[0] = next_open
    cash, held, extra = settle(cash,held,np.array([-qty,0,0]),mark)
    return dict(cash=cash,shares=held.tolist(),equity=cash+held@close,normal_fill=base_fill,
                trigger=bool(trigger),overlay_fill=extra)


def minute_prices(bars, day, quotes):
    rows={r["day"]:r for r in bars if str(r["day"]).startswith(day+" ")}
    first=rows[day+" 09:35:00"]
    second=rows[day+" 09:40:00"]
    prices=float(first["close"]),float(second["open"])
    if min(float(first["volume"]),float(second["volume"]))<=0 or not all(
        quotes["low"]<=price<=quotes["high"] for price in prices
    ):
        raise ValueError(f"{day} 分钟数据与归档行情不一致")
    return *prices,[first,second]


def main():
    DEST.mkdir(parents=True,exist_ok=True)
    sessions=ROOT/"sessions"
    anchor=sessions/(ANCHOR+".json")
    previous=read(anchor)
    names=["baseline","gap_up"]+[f"random_{n:03d}" for n in range(100)]
    freeze_path=DEST/"freeze.json"
    if not freeze_path.exists():
        if datetime.now(SHANGHAI).isoformat()>=previous["accounts"]["daily_binary"]["plan"]["execute_on"]+"T09:15:00":
            raise ValueError("已超过首日前的登记时间")
        publish(freeze_path,dict(frozen_at=datetime.now(SHANGHAI).isoformat(), anchor=ANCHOR,
                anchor_sha256=digest(anchor), script_sha256=digest(Path(__file__)), tracker_sha256=digest(PROJECT/"scripts/track_etf_forward.py"),
                cases=names,seed="588170-gap-v1",random_probability=38/96,
                rule="高开最多卖出开盘资产2%，保留10%底仓。其他日不额外交易。随机组按日期和编号预定触发。"))
    freeze=read(freeze_path)
    if (digest(anchor)!=freeze["anchor_sha256"] or digest(Path(__file__))!=freeze["script_sha256"]
            or digest(PROJECT/"scripts/track_etf_forward.py")!=freeze["tracker_sha256"]):
        raise ValueError("冻结来源或运行器发生变化")
    states={name:previous["accounts"]["daily_binary"] for name in names}
    bars=None
    parent=digest(freeze_path)
    for path in sorted(sessions.glob("????-??-??.json")):
        day=path.stem
        if day<=ANCHOR:
            continue
        current=read(path)
        if previous["accounts"]["daily_binary"]["plan"]["execute_on"]!=day or previous["recorded_at"]>=day+"T09:15:00":
            raise ValueError(f"{day} 缺少开盘前已冻结的连续计划")
        dest=DEST/(day+".json")
        if dest.exists():
            record=read(dest)
            if record["source_sha256"]!=digest(path) or record["parent_sha256"]!=parent:
                raise ValueError(f"{day} 输入或归档链变化")
            states=record["accounts"]
        else:
            if bars is None:
                response=requests.get(SOURCE,params=dict(symbol="sh588170",scale=5,ma="no",datalen=5000),timeout=20)
                response.raise_for_status()
                bars=response.json()
            q=current["quotes"]["588170"]
            first,second,evidence=minute_prices(bars,day,q)
            for name in names:
                if name.startswith("random_"):
                    token=f"{freeze['seed']}:{name}:{day}".encode()
                    trigger=int.from_bytes(hashlib.sha256(token).digest()[:8],"big")/2**64 < freeze["random_probability"]
                else:
                    trigger=name=="gap_up" and q["open"]>q["prior_close"]
                states[name]=advance(states[name],previous,current,first,second,trigger)
            baseline=current["accounts"]["daily_binary"]
            np.testing.assert_array_equal(states["baseline"]["shares"],baseline["shares"])
            np.testing.assert_allclose(states["baseline"]["equity"],baseline["equity"],atol=1e-6,rtol=0)
            publish(dest,dict(date=day,parent_sha256=parent,source_sha256=digest(path),minutes=evidence,
                             recorded_at=datetime.now(SHANGHAI).isoformat(),accounts=states))
        previous=current
        parent=digest(dest)
    print(f"起点 {ANCHOR}，最近归档 {previous['date']}，下一交易日 {previous['accounts']['daily_binary']['plan']['execute_on']}")


if __name__=="__main__":
    main()
