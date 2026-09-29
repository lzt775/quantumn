"""Independent binary-data spot checks and simulation quote audits."""

from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from quantumn.data.forward_returns import EvaluationQuotes
from quantumn.factors.evaluation import FactorEvaluation
from quantumn.data.scored_market import ScoredMarket


def audit_formulas(data: ScoredMarket, quotes: EvaluationQuotes, result: FactorEvaluation,
                   backtest_dir: Path, output_dir: Path) -> dict:
    """Spot-check against raw .bin fields, independent of Qlib expressions."""
    calendar = pd.DatetimeIndex(pd.read_csv(data.config.data_dir / "calendars/day.txt", header=None)[0])

    @lru_cache(maxsize=None)
    def field(symbol, name):
        raw = np.fromfile(data.config.data_dir / "features" / symbol.lower() / f"{name}.day.bin", dtype="<f4")
        full = np.full(len(calendar), np.nan)
        offset = int(raw[0])
        full[offset:offset + len(raw) - 1] = raw[1:]
        return full

    samples = []
    saved = data.scores.rename("score").reset_index()
    for year, frame in saved.groupby(saved["datetime"].dt.year):
        for row in frame.sample(min(12, len(frame)), random_state=20260929).itertuples(index=False):
            position = calendar.get_loc(row.datetime)
            close = field(row.instrument, "close")
            n = data.factor.window
            returns = close[position - n + 1:position + 1] / close[position - n:position] - 1
            if data.factor.name == "low_volatility":
                expected = -returns.std(ddof=1)
            elif data.factor.name == "short_term_reversal":
                expected = -returns.mean()
            elif data.factor.name == "volume_weighted_reversal":
                volume = field(row.instrument, "volume")
                relative = np.array([volume[p] / volume[p - 19:p + 1].mean()
                                     for p in range(position - n + 1, position + 1)])
                expected = -(returns * relative).mean()
            else:
                raise ValueError(f"audit formula unavailable: {data.factor.name}")
            samples.append({"symbol": row.instrument, "date": row.datetime, "actual": row.score,
                            "expected": expected, "absolute_error": abs(row.score - expected)})
    sample_table = pd.DataFrame(samples)
    sample_table.to_csv(output_dir / "formula_checks.csv", index=False)
    if sample_table["absolute_error"].max() > 1e-6:
        raise ValueError("raw binary formula audit failed")
    label_samples = result.observations.query("label_status == 'valid'").sample(
        min(100, len(result.observations.query("label_status == 'valid'"))), random_state=20260929)
    label_errors = []
    for row in label_samples.itertuples(index=False):
        prices = field(row.symbol, "open")
        expected = prices[calendar.get_loc(row.exit_date)] / prices[calendar.get_loc(row.entry_date)] - 1
        label_errors.append(abs(expected - row.forward_return))
        if calendar.get_loc(row.entry_date) != calendar.get_loc(row.decision_date) + 1:
            raise ValueError("label entry timing audit failed")
        if calendar.get_loc(row.exit_date) - calendar.get_loc(row.entry_date) != row.horizon:
            raise ValueError("label horizon audit failed")
    if max(label_errors, default=0) > 1e-12:
        raise ValueError("raw binary label audit failed")
    ic_errors = []
    valid_dates = result.by_date.dropna(subset=["rank_ic"]).sample(12, random_state=20260929)
    for row in valid_dates.itertuples(index=False):
        pairs = result.observations.loc[
            result.observations["decision_date"].eq(row.decision_date)
            & result.observations["horizon"].eq(row.horizon)
            & result.observations["label_status"].eq("valid")]
        ic_errors.append(abs(float(spearmanr(pairs["score"], pairs["forward_return"]).statistic) - row.rank_ic))
    if max(ic_errors, default=0) > 1e-12:
        raise ValueError("independent Spearman audit failed")

    holdings = pd.read_csv(backtest_dir / "holdings.csv", parse_dates=["date"])
    stocks = holdings.loc[holdings["symbol"].ne("CASH")].copy()
    quote_table = quotes.prices.reset_index().rename(columns={"instrument": "symbol", "datetime": "date"})
    held_quotes = stocks.merge(quote_table, on=["symbol", "date"], how="left", validate="many_to_one")
    values = held_quotes[["open", "close", "volume"]].to_numpy()
    bad = (~np.isfinite(values) | (values <= 0)).any(axis=1)
    held_quotes.loc[bad].to_csv(output_dir / "holding_quote_issues.csv", index=False)
    valid_close = np.isfinite(held_quotes["close"]) & held_quotes["close"].gt(0)
    if not np.allclose(held_quotes.loc[valid_close, "simulated_price"], held_quotes.loc[valid_close, "close"],
                       atol=1e-6, rtol=1e-6):
        raise ValueError("held valuation differs from available original close; check departed constituents")
    trades = pd.read_csv(backtest_dir / "trades.csv", parse_dates=["trade_date", "decision_date"])
    traded = trades.rename(columns={"trade_date": "date"}).merge(
        quote_table, on=["symbol", "date"], how="left", validate="many_to_one")
    trade_quotes = traded[["open", "close", "volume"]].to_numpy()
    invalid_trades = (~np.isfinite(trade_quotes) | (trade_quotes <= 0)).any(axis=1)
    if invalid_trades.any():
        raise ValueError("a simulated fill has no valid original open")
    if not np.allclose(traded["simulated_price"], traded["open"], atol=1e-6, rtol=1e-6):
        raise ValueError("simulated execution prices differ from original opens")
    positions = quotes.calendar.get_indexer(trades["trade_date"])
    decision_positions = quotes.calendar.get_indexer(trades["decision_date"])
    if not np.all(positions - decision_positions == 1):
        raise ValueError("trade timing audit failed")
    daily = pd.read_csv(backtest_dir / "daily.csv", index_col=0, parse_dates=True)
    equity = (1 + daily["return"] - daily["cost"]).cumprod()
    if not np.allclose(equity, daily["net_equity_index"], rtol=1e-12):
        raise ValueError("net compounding audit failed")
    return {"formula_samples": len(samples), "formula_max_error": float(sample_table["absolute_error"].max()),
            "label_samples": len(label_samples), "label_max_error": max(label_errors, default=0),
            "rank_ic_samples": len(ic_errors), "rank_ic_max_error": max(ic_errors, default=0),
            "filled_trades_checked": len(trades), "holding_rows_checked": len(stocks),
            "holding_rows_with_invalid_quotes": int(bad.sum()),
            "holding_dates_with_invalid_quotes": int(held_quotes.loc[bad, "date"].nunique()),
            "available_holding_closes_checked": int(valid_close.sum()),
            "net_compounding_checked": True}
