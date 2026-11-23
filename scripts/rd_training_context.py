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
    print(json.dumps(benchmark_context(Path(sys.argv[1]), sys.argv[2], sys.argv[3]), allow_nan=False))
