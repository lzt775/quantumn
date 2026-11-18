"""Read A-share daily prices and calculate two simple factors with Qlib."""

import argparse
from pathlib import Path
import tomllib


PROJECT_ROOT = Path(__file__).resolve().parent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, help="Defaults to the data path in configs/research.toml")
    parser.add_argument("--symbol", default="SH600000")
    parser.add_argument("--start", default="2025-01-01")
    parser.add_argument("--end", default="2025-03-31")
    args = parser.parse_args()

    if args.data_dir is None:
        with (PROJECT_ROOT / "configs" / "research.toml").open("rb") as handle:
            args.data_dir = PROJECT_ROOT / tomllib.load(handle)["paths"]["data_dir"]
    data_dir = args.data_dir.expanduser().resolve()
    if not (data_dir / "calendars").is_dir() or not (data_dir / "features").is_dir():
        parser.error(
            f"未找到 Qlib 数据目录：{data_dir}。先按 README.md 下载并解压 A 股数据。"
        )

    import qlib
    from qlib.constant import REG_CN
    from qlib.data import D

    qlib.init(provider_uri=str(data_dir), region=REG_CN)
    expressions = [
        "$close",
        "$close / Ref($close, 1) - 1",
        "$close / Mean($close, 5) - 1",
    ]
    frame = D.features(
        [args.symbol],
        expressions,
        start_time=args.start,
        end_time=args.end,
        freq="day",
    )
    if frame.empty:
        parser.error(f"{args.symbol} 在 {args.start} 至 {args.end} 没有可用数据")

    frame.columns = ["close", "daily_return", "ma5_deviation"]
    print(frame.tail(10).to_string())
    print(f"\n共 {len(frame)} 行；daily_return 为日收益率，ma5_deviation 为收盘价相对 5 日均价的偏离。")


if __name__ == "__main__":
    main()
