"""固定同一规则，分别运行 2005 与 2006；仅演示时间切分流程。"""

from datetime import datetime

import backtrader as bt

from lesson01 import BuyAndHold, FirstTrade
from lesson_config import DATA_PATH


# 课堂规则快照：查看检验段结果后，不再回头修改这些值。
FROZEN_SMA_PERIOD = 10
FROZEN_TRADE_SIZE = 2
FROZEN_CASH = 10000.0
FROZEN_COMMISSION = 0.001


class QuietFirstTrade(FirstTrade):
    def log(self, message):
        pass


def run_case(strategy_class, start, end):
    # 各时段新建独立账户，避免把研究段的持仓和现金带入检验段。
    cerebro = bt.Cerebro()
    cerebro.adddata(bt.feeds.BacktraderCSVData(
        dataname=str(DATA_PATH), fromdate=start, todate=end,
    ))
    if strategy_class is QuietFirstTrade:
        cerebro.addstrategy(
            strategy_class,
            sma_period=FROZEN_SMA_PERIOD,
            trade_size=FROZEN_TRADE_SIZE,
        )
    else:
        cerebro.addstrategy(strategy_class, trade_size=FROZEN_TRADE_SIZE)
    cerebro.broker.setcash(FROZEN_CASH)
    cerebro.broker.setcommission(commission=FROZEN_COMMISSION)
    cerebro.addanalyzer(bt.analyzers.DrawDown, _name="drawdown")
    cerebro.addanalyzer(bt.analyzers.TradeAnalyzer, _name="trades")

    strategy = cerebro.run()[0]
    final_value = cerebro.broker.getvalue()
    trades = strategy.analyzers.trades.get_analysis()
    return {
        "profit": final_value - FROZEN_CASH,
        "return_pct": (final_value / FROZEN_CASH - 1) * 100,
        "max_drawdown": strategy.analyzers.drawdown.get_analysis().max.drawdown,
        "closed": trades.get("total", {}).get("closed", 0),
    }


def main():
    periods = (
        ("2005 研究段（演示）", datetime(2005, 1, 1), datetime(2005, 12, 31)),
        ("2006 检验段（已看过，非真正未见样本）",
         datetime(2006, 1, 1), datetime(2006, 12, 31)),
    )
    print(f"锁定设置：SMA={FROZEN_SMA_PERIOD}，数量={FROZEN_TRADE_SIZE}，"
          f"初始资金={FROZEN_CASH:.0f}，每边手续费={FROZEN_COMMISSION:.1%}")
    print("两个时段分别从空仓、相同初始资金开始；均线各自在本时段预热。")
    for label, start, end in periods:
        sma = run_case(QuietFirstTrade, start, end)
        hold = run_case(BuyAndHold, start, end)
        print(f"{label}：")
        print(f"  均线 | 盈亏={sma['profit']:+.2f} 收益率={sma['return_pct']:+.2f}% "
              f"最大回撤={sma['max_drawdown']:.2f}% 完整交易={sma['closed']}")
        print(f"  持有 | 盈亏={hold['profit']:+.2f} 收益率={hold['return_pct']:+.2f}% "
              f"最大回撤={hold['max_drawdown']:.2f}% 完整交易={hold['closed']}")


if __name__ == "__main__":
    main()
