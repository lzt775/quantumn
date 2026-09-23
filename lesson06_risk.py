"""用两段虚构的三日价格，演示止损遇到跳空时的成交价。"""

from pathlib import Path

import backtrader as bt


class OneTradeWithStop(bt.Strategy):
    def __init__(self):
        self.entry_price = None
        self.stop_price = None
        self.exit_price = None

    def next(self):
        if len(self) == 1:
            self.buy(size=1)

    def notify_order(self, order):
        if order.status != order.Completed:
            return
        if order.isbuy():
            self.entry_price = order.executed.price
            self.stop_price = self.entry_price * 0.95
            self.sell(size=1, exectype=bt.Order.Stop, price=self.stop_price)
        else:
            self.exit_price = order.executed.price


def run_case(data_file):
    cerebro = bt.Cerebro()
    cerebro.adddata(bt.feeds.BacktraderCSVData(
        dataname=str(Path(__file__).resolve().parent / "datas" / data_file),
    ))
    cerebro.addstrategy(OneTradeWithStop)
    cerebro.broker.setcash(1000)
    cerebro.broker.setcommission(commission=0)
    strategy = cerebro.run()[0]
    if strategy.exit_price is None:
        raise RuntimeError("示例止损单未成交")
    return strategy, cerebro.broker.getvalue()


def main():
    cases = [
        ("No gap", "lesson06_no_gap.csv"),
        ("Gap down", "lesson06_gap_down.csv"),
    ]
    for label, data_file in cases:
        strategy, final_value = run_case(data_file)
        print(f"{label} | buy={strategy.entry_price:.2f} "
              f"stop_trigger={strategy.stop_price:.2f} "
              f"sell_filled={strategy.exit_price:.2f} "
              f"price_loss={(strategy.entry_price - strategy.exit_price):.2f} "
              f"account_value={final_value:.2f}")


if __name__ == "__main__":
    main()
