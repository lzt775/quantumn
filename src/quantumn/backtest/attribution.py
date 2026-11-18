"""Reconcile saved simulation profit to stock valuations, trades and fees."""
from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class ProfitAttribution:
    stocks: pd.DataFrame
    daily: pd.DataFrame


def attribute_profit(holdings: pd.DataFrame, trades: pd.DataFrame,
                     daily: pd.DataFrame, initial_cash: float) -> ProfitAttribution:
    """Book profit = ending value - beginning value - signed filled value.

    This explains the simulator's recorded valuation, including any carried
    quotes. It does not replace missing market data or certify those prices.
    Input must cover the entire account history from its initial cash balance.
    """
    dates = pd.DatetimeIndex(daily.index)
    if dates.empty or not dates.is_unique or not dates.is_monotonic_increasing or initial_cash <= 0:
        raise ValueError('invalid account history')
    held = holdings.copy()
    fills = trades.copy()
    held['date'] = pd.to_datetime(held['date'])
    fills['trade_date'] = pd.to_datetime(fills['trade_date'])
    if held.duplicated(['date', 'symbol']).any():
        raise ValueError('duplicate holding valuation')
    if not held.date.isin(dates).all() or not fills.trade_date.isin(dates).all():
        raise ValueError('holding or trade outside daily history')
    if (not np.isfinite(held.market_value.to_numpy()).all() or
        not np.isfinite(fills[['trade_value','cost']].to_numpy()).all() or
        not np.isfinite(daily[['account','cost_amount']].to_numpy()).all()):
        raise ValueError('recorded book values must be finite')
    if not pd.DatetimeIndex(held.loc[held.symbol.eq('CASH'),'date']).sort_values().equals(dates):
        raise ValueError('each account day must contain a cash valuation')
    if not fills.side.isin(['buy', 'sell']).all():
        raise ValueError('unknown trade side')
    if ((fills.side.eq('buy') & fills.trade_value.lt(0)) |
        (fills.side.eq('sell') & fills.trade_value.gt(0))).any():
        raise ValueError('trade value sign disagrees with side')
    symbols = sorted(set(held.loc[held.symbol.ne('CASH'), 'symbol']) | set(fills.symbol))
    values = held.loc[held.symbol.ne('CASH')].pivot(index='date', columns='symbol', values='market_value')
    # Absent stock position means zero ownership; this is not quote filling.
    values = values.reindex(index=dates, columns=symbols).fillna(0.)
    transactions = fills.pivot_table(index='trade_date', columns='symbol', values='trade_value', aggfunc='sum')
    transactions = transactions.reindex(index=dates, columns=symbols).fillna(0.)
    beginning = values.shift(1, fill_value=0.)
    pnl = values - beginning - transactions
    account = daily['account']
    previous_account = account.shift(1, fill_value=initial_cash)
    fees = fills.groupby('trade_date')['cost'].sum().reindex(dates, fill_value=0.)
    account_profit = account - previous_account
    stock_profit = pnl.sum(axis=1)
    holdings_value = held.groupby('date')['market_value'].sum().reindex(dates)
    if not np.allclose(holdings_value, account, rtol=1e-10, atol=1e-5):
        raise ValueError('holdings do not reconcile to account value')
    if not np.allclose(fees, daily.cost_amount, rtol=1e-10, atol=1e-5):
        raise ValueError('filled fees do not reconcile to daily fees')
    if not np.allclose(stock_profit - fees, account_profit, rtol=1e-9, atol=1e-5):
        raise ValueError('stock profit minus fees does not reconcile to account change')
    result = pd.DataFrame({'account': account, 'previous_account': previous_account,
                           'stock_profit': stock_profit, 'fees': fees,
                           'net_profit': account_profit,
                           'reconciliation_error': stock_profit - fees - account_profit})
    long = pd.concat({'beginning_value': beginning.stack(), 'ending_value': values.stack(),
                      'trade_value': transactions.stack(), 'profit': pnl.stack()}, axis=1)
    long.index.names = ['date', 'symbol']
    long['return_contribution'] = long.profit / previous_account.reindex(long.index.get_level_values('date')).to_numpy()
    long = long.loc[long[['beginning_value', 'ending_value', 'trade_value']].abs().sum(axis=1).gt(0)].reset_index()
    return ProfitAttribution(long, result)
