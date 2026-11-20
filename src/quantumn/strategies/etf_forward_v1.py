"""Signal and execution rules used by the three-ETF forward experiment."""
import numpy as np
import pandas as pd

CODES = ("588170", "588060", "515050")
LOT = 100
SLIPPAGE = 0.0002
COMMISSION = 0.0003


def weekly_direction(returns, width):
    positive = returns.gt(0).astype(float)
    state = positive.where(returns.abs() >= width)
    state.iloc[0] = positive.iloc[0]
    return state.ffill()


def close_location_scores(quotes):
    pressure = {}
    for code, quote in quotes.items():
        spread = quote.high - quote.low
        location = ((2 * quote.close - quote.high - quote.low) / spread.where(spread > 0)).where(spread > 0, 0)
        amount = quote.amount_cny
        pressure[code] = (location * amount).rolling(5).sum() / amount.rolling(5).sum()
    return pd.DataFrame(pressure)


def commission(notional):
    return np.where(notional > 0, np.maximum(5., notional * COMMISSION), 0.)


def fit_buys(request, prices, cash):
    """Scale buy lots to available cash, including per-order minimum fees."""
    def cost(lots):
        value = lots * LOT * prices
        return (value + commission(value)).sum()

    if cost(request) <= cash:
        return request
    low, high = 0., 1.
    for _ in range(40):
        midpoint = (low + high) / 2
        if cost(np.floor(request * midpoint)) <= cash:
            low = midpoint
        else:
            high = midpoint
    result = np.floor(request * low).astype(int)
    for index in np.argsort(-(request * low - result), kind="stable"):
        if result[index] < request[index]:
            candidate = result.copy()
            candidate[index] += 1
            if cost(candidate) <= cash:
                result = candidate
    return result
