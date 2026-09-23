"""用短回测观察成交、资金不足和期末待处理订单。"""

from datetime import date, datetime, time

import backtrader as bt

from lesson01 import FirstTrade
from lesson_config import COMMISSION, DATA_PATH, START_DATE, STARTING_CASH


class ShortOrderDemo(FirstTrade):
    def log(self, message):
        if message.startswith(("价格高于", "价格低于", "ORDER ", "FILLED ",
                               "END PENDING")):
            print(f"{self.data.datetime.date(0)} | {message}")


def run_case(label, cash, last_day):
    print(f"\n{label} | cash={cash:.2f} | through={last_day}")
    cerebro = bt.Cerebro()
    cerebro.adddata(bt.feeds.BacktraderCSVData(
        dataname=str(DATA_PATH),
        fromdate=START_DATE,
        todate=datetime.combine(last_day, time.max),
    ))
    cerebro.addstrategy(ShortOrderDemo)
    cerebro.broker.setcash(cash)
    cerebro.broker.setcommission(commission=COMMISSION)
    result = cerebro.run()[0]
    print(f"End: position={result.position.size}, "
          f"pending={result.pending_order is not None}")


def main():
    run_case("正常成交", STARTING_CASH, date(2005, 1, 18))
    run_case("资金不足", 1000, date(2005, 1, 20))
    run_case("没有下一根日线", STARTING_CASH, date(2005, 1, 17))


if __name__ == "__main__":
    main()
