"""记录每天的账户资产，对比两套策略。运行后在脚本旁生成图片。"""

from pathlib import Path

import backtrader as bt
import matplotlib

matplotlib.use("Agg")  # 保存图片，不依赖弹出窗口
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

from lesson01 import FirstTrade, BuyAndHold
from lesson_config import COMMISSION, DATA_PATH, END_DATE, START_DATE, STARTING_CASH


class EquityRecorder(bt.Analyzer):
    """记录账户每天的总资产。"""

    def start(self):
        self.dates = []
        self.values = []

    def next(self):
        self.dates.append(self.strategy.data.datetime.date(0))
        self.values.append(self.strategy.broker.getvalue())

    def get_analysis(self):
        return {"dates": self.dates, "values": self.values}


def run_strategy(strategy_class):
    # 每个策略单独创建账户，资金和数据设置相同。
    cerebro = bt.Cerebro()
    cerebro.adddata(bt.feeds.BacktraderCSVData(
        dataname=str(DATA_PATH),
        fromdate=START_DATE,
        todate=END_DATE,
    ))
    cerebro.addstrategy(strategy_class)
    cerebro.broker.setcash(STARTING_CASH)
    cerebro.broker.setcommission(commission=COMMISSION)
    cerebro.addanalyzer(EquityRecorder, _name="equity")
    result = cerebro.run()[0]
    return result.analyzers.equity.get_analysis()


def main():
    fig, (equity_ax, drawdown_ax) = plt.subplots(
        2, 1, figsize=(11, 7), sharex=True,
        gridspec_kw={"height_ratios": [2, 1]}, layout="constrained",
    )
    for strategy_class, label, color in [
        (FirstTrade, "SMA strategy", "#2563eb"),
        (BuyAndHold, "Buy and hold", "#d97706"),
    ]:
        history = run_strategy(strategy_class)
        peak = STARTING_CASH
        drawdowns = []
        for value in history["values"]:
            peak = max(peak, value)
            drawdowns.append((peak - value) / peak * 100)
        equity_ax.plot(history["dates"], history["values"], label=label, color=color)
        drawdown_ax.plot(history["dates"], drawdowns, label=label, color=color)
        print(f"{label}: final={history['values'][-1]:.2f}, "
              f"max_drawdown={max(drawdowns):.2f}%, days={len(history['dates'])}")

    equity_ax.axhline(STARTING_CASH, color="gray", linestyle="--", linewidth=1,
                      label="Starting capital")
    years = (str(START_DATE.year) if START_DATE.year == END_DATE.year
             else f"{START_DATE.year}-{END_DATE.year}")
    equity_ax.set_title(f"{years} | Account equity comparison")
    equity_ax.set_ylabel("Account value")
    equity_ax.legend()
    drawdown_ax.set_ylabel("Drawdown (%)")
    drawdown_ax.set_xlabel("Date")
    drawdown_ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
    for ax in (equity_ax, drawdown_ax):
        ax.grid(alpha=0.2)
    output = Path(__file__).resolve().parent / "lesson02_equity.png"
    fig.savefig(output, dpi=150)
    plt.close(fig)
    print(f"Saved: {output}")


if __name__ == "__main__":
    main()
