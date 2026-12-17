"""Project account files into phase-specific chart data. Never infer a starting balance."""
import csv
from datetime import date
import json
from math import isfinite


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def amount(value):
    number = float(value)
    if not isfinite(number):
        raise ValueError("账本包含无效数字")
    return number


def dates(rows, start, end):
    days = [row["date"] for row in rows]
    if days != sorted(set(days)) or not days or days[0] != start or days[-1] != end:
        raise ValueError("账本日期重复、乱序或未覆盖区间首尾")
    for day in days:
        date.fromisoformat(day)


def auction(workspace, protocol, phase):
    key = "valid" if phase == "valid" else "test"
    start,end = protocol["periods"][key]
    opening = amount(protocol["validation_start_account" if key=="valid" else "start"]["equity"])
    rows = list(read_rows(workspace/"auction_daily.csv"))
    dates(rows,start,end)
    expected = protocol.get("coverage",{}).get(key,{}).get("sessions")
    if expected and expected != len(rows):
        raise ValueError("竞价日账本与交易日数不一致")
    names = ["baseline","model","all_high"]
    days = []
    for row in rows:
        orders = [amount(row[n+"_order"]) for n in names]
        days.append(dict(date=row["date"], equity=[amount(row[n]) for n in names],
                         cost=[amount(row[n+"_cost"]) for n in names], orders=orders,
                         gap=amount(row["gap"]),score=amount(row["score"]),label=amount(row["label"]),
                         signal={"True":True,"False":False}.get(row.get("model_signal")),
                         changed=orders[1]!=orders[2]))
    return dict(kind="auction", initial=[opening]*3, days=days)


def daily(workspace, protocol, phase="test"):
    candidates = sorted(workspace.glob("account_*/RD_account.csv"))
    if len(candidates)!=1:
        raise ValueError("未找到唯一一组账户文件")
    parent = candidates[0].parent
    start,end = protocol["periods"]["valid" if phase=="valid" else "test"]
    if phase=="valid":
        end = protocol["validation_end"]
        protocol = dict(protocol, cutoff=protocol["validation_cutoff"])
    initial,accounts,trades = [],[],[]
    for key in ("baseline","RD"):
        rows = list(read_rows(parent/(key+"_account.csv")))
        prior = [row for row in rows if row["date"]<=protocol["cutoff"]]
        if not prior:
            raise ValueError("缺少期初账户余额")
        initial.append(amount(prior[-1]["equity"]))
        tail = [row for row in rows if start<=row["date"]<=end]
        dates(tail,start,end)
        accounts.append(tail)
        orders = {}
        for fill in read_rows(parent/(key+"_orders.csv")):
            day = fill["execution_date"]
            if start<=day<=end:
                code = fill["etf"]
                values = orders.setdefault(day,{})
                values[code] = values.get(code,0)+amount(fill["shares"])
        trades.append(orders)
    days = []
    for pair in zip(*accounts,strict=True):
        day = pair[0]["date"]
        if pair[1]["date"]!=day:
            raise ValueError("两组账户的交易日不一致")
        fills = [book.get(day,{}) for book in trades]
        days.append(dict(date=day, equity=[amount(row["equity"]) for row in pair],
                         cost=[amount(row["fees"])+amount(row["slippage"]) for row in pair],
                         exposure=[100*(1-amount(row["cash_weight"])) for row in pair],
                         turnover=[100*amount(row["turnover"]) for row in pair],
                         trades=fills,changed=fills[0]!=fills[1]))
    return dict(kind="daily",initial=initial,days=days)


def account_details(folder, accounts, phases):
    path = folder / "etf_protocol.json"
    if not path.is_file():
        return {}
    try:
        protocol = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return {}
    result = {}
    for name in accounts:
        phase = phases.get(name,"test")
        workspace = folder/name if name=="frozen_evaluation" else folder/"workspaces"/name
        try:
            data = (auction(workspace,protocol,phase) if (workspace/"auction_daily.csv").is_file()
                    else daily(workspace,protocol,phase))
            if any(v<=0 for v in data["initial"]):
                raise ValueError("期初权益非正")
            result[name] = dict(data,phase=phase)
        except (OSError, ValueError, KeyError, TypeError, csv.Error):
            result[name] = dict(phase=phase,error="账本文件不完整、日期不匹配或缺少有效期初余额，暂不计算区间指标。")
    return result
