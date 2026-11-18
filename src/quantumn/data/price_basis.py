"""Audit stored price fields without rewriting quotes or inferring corporate events."""

from pathlib import Path

import numpy as np
import pandas as pd


def audit_price_basis(prices: pd.DataFrame, calendar: pd.DatetimeIndex, output_dir: Path) -> dict:
    rows, events = [], []
    for symbol, source in prices.groupby(level="instrument", sort=True):
        bars = source.droplevel("instrument").reindex(calendar)
        close, op, factor, adjclose, change = (
            bars[n].to_numpy(dtype=float) for n in ("close", "open", "factor", "adjclose", "change"))
        prior_close, prior_factor, prior_adj = (np.r_[np.nan, x[:-1]] for x in (close, factor, adjclose))
        with np.errstate(divide="ignore", invalid="ignore"):
            normalized_return = close / prior_close - 1
            adjusted_return = adjclose / prior_adj - 1
            restored_return = (close / factor) / (prior_close / prior_factor) - 1
            normalized_gap = op / prior_close - 1
            restored_gap = (op / factor) / (prior_close / prior_factor) - 1
            scale = adjclose / close
            factor_move = factor / prior_factor - 1
        valid_scale = np.isfinite(scale) & (scale > 0)
        median_scale = np.median(scale[valid_scale]) if valid_scale.any() else np.nan
        scale_error = np.abs(scale / median_scale - 1)
        paired = np.isfinite(normalized_return) & np.isfinite(adjusted_return)
        changed = np.isfinite(factor_move) & (np.abs(factor_move) > 1e-4)
        row = {"symbol": symbol, "quote_rows": len(bars), "adjclose_pairs": int(paired.sum()),
               "adjclose_close_scale": float(median_scale),
               "max_scale_relative_error": float(np.nanmax(scale_error)) if valid_scale.any() else np.nan,
               "max_adjclose_return_error": float(np.max(np.abs(
                   adjusted_return[paired] - normalized_return[paired]))) if paired.any() else np.nan,
               "factor_change_days": int(changed.sum())}
        for name, r in (("stored_close", normalized_return), ("restored_close", restored_return)):
            good = np.isfinite(r) & np.isfinite(change)
            row[f"max_change_vs_{name}_error"] = float(np.max(np.abs(change[good] - r[good]))) if good.any() else np.nan
        rows.append(row)
        for p in np.flatnonzero(changed):
            events.append({"symbol": symbol, "date": calendar[p], "factor_change": factor_move[p],
                           "stored_overnight_return": normalized_gap[p], "restored_overnight_return": restored_gap[p],
                           "stored_close_return": normalized_return[p], "restored_close_return": restored_return[p],
                           "data_change": change[p]})
    table = pd.DataFrame(rows)
    output_dir.mkdir(parents=True, exist_ok=True)
    table.to_csv(output_dir / "price_basis_by_symbol.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(events).to_csv(output_dir / "factor_change_days.csv", index=False, encoding="utf-8-sig")
    summary = {
        "symbols": len(table), "quote_rows": int(table.quote_rows.sum()),
        "adjclose_pairs": int(table.adjclose_pairs.sum()),
        "max_adjclose_return_error": float(table.max_adjclose_return_error.max()),
        "max_scale_relative_error": float(table.max_scale_relative_error.max()),
        "factor_change_days": len(events),
        "max_change_vs_stored_close_error": float(table.max_change_vs_stored_close_error.max()),
        "max_change_vs_restored_close_error": float(table.max_change_vs_restored_close_error.max()),
        "used_price_basis": "stored normalized adjusted open/close; never mix close/factor with stored open",
        "exchange_corporate_actions_independently_verified": False,
    }
    summary["adjclose_consistency_passes"] = bool(summary["max_adjclose_return_error"] < 1e-5
                                                  and summary["max_scale_relative_error"] < 1e-5)
    return summary
