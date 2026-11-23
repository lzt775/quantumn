"""Reconstruct the documented ETF daily ledger from exchange bars and verify its cash flows."""
import numpy as np
import pandas as pd

from rebuild_etf_inputs import multiplier
from track_etf_forward import settle
from quantumn.strategies.etf_forward_v1 import CODES, LOT, SLIPPAGE

INITIAL_CASH = 100_000.
FIRST = "2025-05-16"


def run_daily(scenario, opening, closing, policy):
    cash = INITIAL_CASH
    shares = np.zeros(len(CODES), dtype=int)
    mult = pd.DataFrame({c: multiplier(closing.index, c) for c in CODES}).to_numpy()
    opens, closes = opening.to_numpy(), closing.to_numpy()
    accounts, orders, targets = [], [], []
    for i in range(closing.index.get_loc(FIRST), len(closing)):
        day, yesterday = closing.index[i], closing.index[i-1]
        op = opens[i]
        first = day == FIRST
        ratio = mult[i] // mult[i-1]
        if first:
            weight = np.full(len(CODES), 1 / len(CODES))
            requested = (weight * INITIAL_CASH / op / LOT).astype(int) * LOT
        else:
            weight = policy(None, i-1, .10)
            equity = cash + shares @ closes[i-1]
            ideal = np.maximum(1, np.floor(weight * equity / closes[i-1] / LOT)).astype(int) * LOT
            requested = np.where(abs(shares * closes[i-1] / equity - weight) < .05, 0, ideal - shares)
        shares = shares * ratio
        requested = requested * ratio
        opening_equity = cash + shares @ op
        old_cash, old_shares = cash, shares.copy()
        cash, shares, fill = settle(cash, shares, requested, op)
        filled = np.array(fill["filled"])
        price = op * (1 + np.sign(filled) * SLIPPAGE)
        fees = np.array(fill["fees"])
        np.testing.assert_allclose(cash, old_cash - filled @ price - fees.sum(), atol=1e-7, rtol=0)
        np.testing.assert_array_equal(shares, old_shares + filled)
        for j, code in enumerate(CODES):
            base = dict(scenario=scenario, signal_date=yesterday if not first else day, execution_date=day, etf=code)
            targets.append(dict(**base, initial=first, target_weight=weight[j], request_shares=requested[j]))
            if filled[j]:
                orders.append(dict(**base, shares=filled[j], raw_open=op[j], fill_price=price[j],
                                   commission=fees[j], slippage=fill["slippage"][j]))
        equity = cash + shares @ closes[i]
        accounts.append(dict(date=day, scenario=scenario, cash=cash, equity=equity, cash_weight=cash/equity,
                             fees=fees.sum(), slippage=sum(fill["slippage"]), turnover=abs(filled) @ op / opening_equity,
                             **{"shares_" + c: int(n) for c, n in zip(CODES, shares)}))
    return tuple(map(pd.DataFrame, (accounts, orders, targets)))
