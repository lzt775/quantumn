"""Read training-period benchmark observations with Quantumn's Qlib interpreter."""
import json
from pathlib import Path
import sys
import tomllib


def benchmark_context(config: Path, start: str, end: str) -> dict:
    import qlib
    from qlib.data import D

    settings = tomllib.loads(config.read_text(encoding="utf-8"))
    paths = settings["paths"]
    benchmark = settings["research"]["benchmark"]
    qlib.init(provider_uri=str(config.parent.parent / paths["data_dir"]), kernels=1)
    bars = D.features([benchmark], ["$close"], start_time=start, end_time=end, freq="day")
    prices = bars["$close"].dropna().droplevel("instrument").sort_index()
    sample = prices.tail(21)
    observation = {"benchmark": benchmark, "valid_closes": len(prices), "data_release": paths.get("data_release")}
    if len(sample) >= 2 and sample.iloc[0] > 0:
        observation.update(first_close_date=str(sample.index[0].date()), last_close_date=str(sample.index[-1].date()),
                           return_intervals=len(sample) - 1, close_to_close_return=float(sample.iloc[-1] / sample.iloc[0] - 1))
    return observation


if __name__ == "__main__":
    if sys.argv[1] == "--universe":
        import qlib
        from qlib.data import D
        q = json.load(sys.stdin)
        qlib.init(provider_uri=sys.argv[2], kernels=1)
        result = dict(source="Qlib", day=q["day"], valid=0)
        if q["symbols"]:
            change = D.features(q["symbols"], ["$close/Ref($close,1)-1"], start_time=q["day"], end_time=q["day"])
            values = change.iloc[:,0].replace([float("inf"), -float("inf")], float("nan")).dropna()
            if len(values):
                result.update(valid=len(values), advancing=int((values>0).sum()), declining=int((values<0).sum()),
                              equal_weight_return=float(values.mean()))
        if not result["valid"]:
            result["gap"] = "该日无可用的股票池收益"
    elif sys.argv[1] == "--bars":
        import qlib
        from qlib.data import D
        q = json.load(sys.stdin)
        qlib.init(provider_uri=sys.argv[2], kernels=1)
        bars = D.features([q["symbol"]], ["$" + f for f in q["fields"]], start_time=q["start"], end_time=q["end"])
        rows = bars.droplevel("instrument").sort_index()
        if not q.get("full_window"):
            rows = rows.tail(40)
        rows.index = rows.index.strftime("%Y-%m-%d")
        result = dict(source="Qlib", symbol=q["symbol"], available_sessions=len(bars),
                      rows=json.loads(rows.to_json(orient="index")))
        if q.get("auction_snapshot"):
            calendar = (Path(sys.argv[2])/"calendars/day.txt").read_text().splitlines()
            previous = dict(zip(calendar[1:],calendar))
            result["previous_sessions"] = {day:previous.get(day) for day in rows.index}
    else:
        result = benchmark_context(Path(sys.argv[1]), sys.argv[2], sys.argv[3])
    print(json.dumps(result, allow_nan=False))
