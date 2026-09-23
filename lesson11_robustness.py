"""在旧教学数据上比较相邻均线周期；不据此挑选未来最优参数。"""

from datetime import datetime

import backtrader as bt

from lesson01 import FirstTrade
from lesson_config import DATA_PATH


STARTING_CASH = 10000.0
TRADE_SIZE = 2
COMMISSION = 0.001
PERIODS = (8, 10, 12)
YEARS = (2005, 2006)


class QuietFirstTrade(FirstTrade):
    def log(self, message):
        pass


def run_case(year, period):
    cerebro = bt.Cerebro()
    cerebro.adddata(bt.feeds.BacktraderCSVData(
        dataname=str(DATA_PATH),
        fromdate=datetime(year, 1, 1),
        todate=datetime(year, 12, 31),
    ))
    cerebro.addstrategy(QuietFirstTrade, sma_period=period, trade_size=TRADE_SIZE)
    cerebro.broker.setcash(STARTING_CASH)
    cerebro.broker.setcommission(commission=COMMISSION)
    cerebro.addanalyzer(bt.analyzers.DrawDown, _name="drawdown")
    cerebro.addanalyzer(bt.analyzers.TradeAnalyzer, _name="trades")
    strategy = cerebro.run()[0]
    return {
        "profit": cerebro.broker.getvalue() - STARTING_CASH,
        "drawdown": strategy.analyzers.drawdown.get_analysis().max.drawdown,
        "closed": strategy.analyzers.trades.get_analysis().get("total", {}).get("closed", 0),
    }


def main():
    print("旧教学数据；每次独立账户，初始资金 10000，买卖每边手续费 0.1%，每次 2 单位")
    print("目的：观察参数敏感性，不挑历史最优，也不把这两个年份称为未见测试集。")
    for year in YEARS:
        print(f"{year} 年：")
        for period in PERIODS:
            result = run_case(year, period)
            print(f"  SMA {period:2d} | 盈亏={result['profit']:+8.2f} "
                  f"最大回撤={result['drawdown']:5.2f}% 完整交易={result['closed']:2d}")


if __name__ == "__main__":
    main()
