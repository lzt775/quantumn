"""画出均线信号与随后实际成交的位置。"""

from pathlib import Path

import backtrader as bt
import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt

from lesson01 import FirstTrade
from lesson_config import (
    COMMISSION, DATA_PATH, END_DATE, SMA_PERIOD, START_DATE, STARTING_CASH,
)


class QuietFirstTrade(FirstTrade):
    def log(self, message):
        pass


class TradePointRecorder(bt.Analyzer):
    def start(self):
        self.days = []
        self.orders = []

    def next(self):
        self.days.append({
            "date": self.data.datetime.date(0),
            "close": self.data.close[0],
            "sma": self.strategy.sma[0],
        })

    def notify_order(self, order):
        if order.status == order.Completed:
            self.orders.append({
                "side": "buy" if order.isbuy() else "sell",
                "signal_date": bt.num2date(order.created.dt).date(),
                "fill_date": bt.num2date(order.executed.dt).date(),
                "fill_price": order.executed.price,
            })

    def get_analysis(self):
        return {"days": self.days, "orders": self.orders}


def run_experiment():
    cerebro = bt.Cerebro()
    cerebro.adddata(bt.feeds.BacktraderCSVData(
        dataname=str(DATA_PATH),
        fromdate=START_DATE,
        todate=END_DATE,
    ))
    cerebro.addstrategy(QuietFirstTrade)
    cerebro.broker.setcash(STARTING_CASH)
    cerebro.broker.setcommission(commission=COMMISSION)
    cerebro.addanalyzer(TradePointRecorder, _name="points")
    return cerebro.run()[0].analyzers.points.get_analysis()


def main():
    history = run_experiment()
    days = history["days"]
    orders = history["orders"]
    buy = next(order for order in orders if order["side"] == "buy")
    sell = next(order for order in orders if order["side"] == "sell"
                and order["fill_date"] > buy["fill_date"])

    dates = [day["date"] for day in days]
    start = max(0, dates.index(buy["signal_date"]) - 3)
    end = min(len(days), dates.index(sell["fill_date"]) + 4)
    window = days[start:end]
    close_by_date = {day["date"]: day["close"] for day in days}

    fig, ax = plt.subplots(figsize=(11, 5), layout="constrained")
    ax.plot([day["date"] for day in window],
            [day["close"] for day in window],
            marker="o", markersize=3, label="Close", color="#2563eb")
    ax.plot([day["date"] for day in window],
            [day["sma"] for day in window],
            label=f"{SMA_PERIOD}-day SMA", color="#d97706")

    for order, color, marker, name in [
        (buy, "#15803d", "^", "Buy"),
        (sell, "#b91c1c", "v", "Sell"),
    ]:
        signal_price = close_by_date[order["signal_date"]]
        ax.scatter(order["signal_date"], signal_price,
                   marker="o", s=110, facecolors="none", edgecolors=color,
                   linewidths=2, zorder=5, label=f"{name} signal (close)")
        ax.scatter(order["fill_date"], order["fill_price"],
                   marker=marker, s=115, color=color, zorder=6,
                   label=f"{name} filled (open)")
        print(f"{name}: signal {order['signal_date']} close {signal_price:.2f}"
              f" -> filled {order['fill_date']} at {order['fill_price']:.2f}")

    ax.set_title(f"{window[0]['date'].year} | Signal day vs. fill day")
    ax.set_xlabel("Date")
    ax.set_ylabel("Price")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
    ax.grid(alpha=0.2)
    ax.legend(ncol=3)
    output = Path(__file__).resolve().parent / "lesson03_trades.png"
    fig.savefig(output, dpi=150)
    plt.close(fig)
    print(f"Saved: {output}")


if __name__ == "__main__":
    main()
