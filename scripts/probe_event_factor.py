"""Check the price inputs available for an event factor; this is not a full factor."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from uuid import uuid4

import numpy as np
import pandas as pd

from quantumn.config import load_config


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description="供应链事件因子的行情部分试算（不生成完整因子或回测）")
    parser.add_argument("--config", type=Path, default=PROJECT_ROOT / "configs" / "research.toml")
    parser.add_argument("--date", default="2026-07-30", help="反应观察日，须为本地交易日；不自动推断公告时间")
    args = parser.parse_args()
    config = load_config(args.config)

    import qlib
    from qlib.data import D

    qlib.init(provider_uri=str(config.data_dir), region="cn", kernels=1, logging_level="WARNING")
    calendar = pd.DatetimeIndex(D.calendar(freq="day"))
    reaction_date = pd.Timestamp(args.date)
    if reaction_date not in calendar:
        parser.error(f"{args.date} 不在本地交易日历中，数据截至 {calendar[-1].date()}")
    position = calendar.get_loc(reaction_date)
    if position == 0:
        parser.error("缺少观察日前一个交易日")
    previous_date = calendar[position - 1]
    next_date = calendar[position + 1] if position + 1 < len(calendar) else None

    # Freeze membership on the observation date, then load both closes for those symbols.
    instruments = D.instruments(config.universe)
    symbols = D.list_instruments(
        instruments, start_time=reaction_date, end_time=reaction_date, freq="day", as_list=True,
    )
    if not symbols:
        parser.error("观察日没有股票池成分数据")
    quotes = D.features(
        sorted(set(symbols) | {config.benchmark}), ["$close"],
        start_time=previous_date, end_time=reaction_date, freq="day",
    )
    closes = quotes.iloc[:, 0].unstack("datetime").reindex(columns=[previous_date, reaction_date])
    closes = closes.apply(pd.to_numeric, errors="coerce")
    valid = np.isfinite(closes).all(axis=1) & (closes > 0).all(axis=1)
    if config.benchmark not in closes.index or not valid.loc[config.benchmark]:
        parser.error("基准在观察日或前一交易日缺少有效收盘价")
    benchmark_return = closes.loc[config.benchmark, reaction_date] / closes.loc[config.benchmark, previous_date] - 1

    prices = closes.reindex(symbols)
    price_valid = valid.reindex(symbols, fill_value=False)
    result = prices.rename(columns={previous_date: "previous_close", reaction_date: "reaction_close"})
    result["previous_date"] = previous_date.date().isoformat()
    result["reaction_date"] = reaction_date.date().isoformat()
    result["valid_price"] = price_valid
    result["stock_return"] = (result["reaction_close"] / result["previous_close"] - 1).where(price_valid)
    result["benchmark_return"] = benchmark_return
    # This is relative to CSI300, not an industry return or a complete supply-chain signal.
    result["benchmark_relative_reaction"] = result["stock_return"] - benchmark_return
    result.index.name = "instrument"
    result = result.sort_index()

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid4().hex[:8]
    output_dir = config.output_dir / f"event_factor_probe_{run_id}"
    output_dir.mkdir(parents=True, exist_ok=False)
    result.to_csv(output_dir / "price_reaction.csv", encoding="utf-8-sig", float_format="%.12g")
    metadata = {
        "status": "price_component_only", "qlib_version": qlib.__version__,
        "data_dir": str(config.data_dir), "last_data_date": calendar[-1].date().isoformat(),
        "universe": config.universe, "membership_date": args.date, "benchmark": config.benchmark,
        "previous_date": previous_date.date().isoformat(), "reaction_date": args.date,
        "next_possible_trade_date": next_date.date().isoformat() if next_date is not None else None,
        "universe_count": len(symbols), "valid_price_count": int(price_valid.sum()),
        "missing_price_count": int((~price_valid).sum()), "benchmark_return": float(benchmark_return),
        "missing_inputs": ["public_demand_revision_events", "historical_supplier_revenue_exposure", "historical_industry_mapping_and_returns"],
        "full_factor_computed": False, "backtest_run": False,
    }
    (output_dir / "probe.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "report.md").write_text(
        "# 事件因子行情试算\n\n"
        f"观察日：{args.date}；前一交易日：{previous_date.date()}；本地数据截至：{calendar[-1].date()}。\n\n"
        f"按观察日历史成分读取 {len(symbols)} 只股票，有效价格 {int(price_valid.sum())} 只，缺价 {int((~price_valid).sum())} 只。\n\n"
        f"基准 {config.benchmark} 收益：{benchmark_return:.6%}。\n\n"
        "`price_reaction.csv` 保存原始收盘价、股票收益和相对沪深 300 的价格反应。\n\n"
        "本次没有确定客户事件或供应商名单；日期由参数指定。这是股票池的行情试算。\n\n"
        "相对沪深 300 收益不等同于行业相对收益。尚缺需求修正事件、历史供应商收入占比和行业数据，因此没有输出完整因子分数，也没有运行策略回测。\n",
        encoding="utf-8",
    )
    print(result.loc[price_valid, ["previous_close", "reaction_close", "stock_return", "benchmark_relative_reaction"]].head(5).to_string())
    print(f"\n股票池 {len(symbols)} 只；有效价格 {int(price_valid.sum())} 只；缺价 {int((~price_valid).sum())} 只。")
    print("仅完成行情部分试算；完整因子和回测尚未完成。")
    print(f"报告：{output_dir / 'report.md'}")


if __name__ == "__main__":
    main()
