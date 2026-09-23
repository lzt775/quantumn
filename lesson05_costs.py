"""固定策略与数据，只改变手续费和滑点，比较回测结果。"""

import backtrader as bt

from lesson01 import FirstTrade
from lesson_config import (
    COMMISSION, DATA_PATH, END_DATE, START_DATE, STARTING_CASH,
)


class QuietFirstTrade(FirstTrade):
    def log(self, message):
        pass


class CostRecorder(bt.Analyzer):
    def start(self):
        self.fees = 0.0
        self.fills = 0
        self.failures = 0
        self.first_buy_price = None
        self.order_dates = []

    def notify_order(self, order):
        if order.status == order.Completed:
            self.fills += 1
            self.fees += order.executed.comm
            self.order_dates.append((
                order.isbuy(),
                bt.num2date(order.created.dt).date(),
                bt.num2date(order.executed.dt).date(),
            ))
            if order.isbuy() and self.first_buy_price is None:
                self.first_buy_price = order.executed.price
        elif order.status in (order.Canceled, order.Margin, order.Rejected,
                              order.Expired):
            self.failures += 1

    def get_analysis(self):
        return {
            "fees": self.fees,
            "fills": self.fills,
            "failures": self.failures,
            "first_buy_price": self.first_buy_price,
            "order_dates": self.order_dates,
        }


def run_case(commission, slippage):
    cerebro = bt.Cerebro()
    cerebro.adddata(bt.feeds.BacktraderCSVData(
        dataname=str(DATA_PATH),
        fromdate=START_DATE,
        todate=END_DATE,
    ))
    cerebro.addstrategy(QuietFirstTrade)
    cerebro.broker.setcash(STARTING_CASH)
    cerebro.broker.setcommission(commission=commission)
    cerebro.broker.set_slippage_perc(
        perc=slippage, slip_open=True, slip_match=True, slip_out=False,
    )
    cerebro.addanalyzer(bt.analyzers.DrawDown, _name="drawdown")
    cerebro.addanalyzer(bt.analyzers.TradeAnalyzer, _name="trades")
    cerebro.addanalyzer(CostRecorder, _name="costs")
    strategy = cerebro.run()[0]
    trades = strategy.analyzers.trades.get_analysis()
    return {
        "profit": cerebro.broker.getvalue() - STARTING_CASH,
        "max_drawdown": strategy.analyzers.drawdown.get_analysis().max.drawdown,
        "closed": trades.get("total", {}).get("closed", 0),
        **strategy.analyzers.costs.get_analysis(),
    }


def main():
    cases = [
        ("No costs", 0.0, 0.0),
        ("Commission only", COMMISSION, 0.0),
        ("Commission + slippage", COMMISSION, 0.001),
    ]
    baseline_dates = None
    for label, commission, slippage in cases:
        result = run_case(commission, slippage)
        if baseline_dates is None:
            baseline_dates = result["order_dates"]
        print(f"{label} | commission={commission * 100:.1f}% "
              f"slippage={slippage * 100:.1f}% | "
              f"profit={result['profit']:.2f} "
              f"max_drawdown={result['max_drawdown']:.2f}% "
              f"closed={result['closed']} fills={result['fills']} "
              f"fees={result['fees']:.2f} failures={result['failures']} "
              f"first_buy={result['first_buy_price']:.2f} "
              f"same_order_dates={result['order_dates'] == baseline_dates}")


if __name__ == "__main__":
    main()
