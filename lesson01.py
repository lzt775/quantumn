"""运行均线策略，查看交易日志与回测统计。"""

import backtrader as bt

from lesson_config import (
    COMMISSION, DATA_PATH, END_DATE, SMA_PERIOD, START_DATE,
    STARTING_CASH, TRADE_SIZE,
)



class FirstTrade(bt.Strategy):
    params = dict(sma_period=SMA_PERIOD, trade_size=TRADE_SIZE)

    def __init__(self):
        self.sma = bt.ind.SMA(self.data.close, period=self.p.sma_period)
        self.pending_order = None

    def log(self, message):
        print(f"{self.data.datetime.date(0)} | {message}")

    def next(self):
        price = self.data.close[0]  # 今天的收盘价
        average = self.sma[0]       # 今天的均线值

        self.log(f"收盘价={price:.2f}，均线={average:.2f}")

        if self.pending_order is not None:
            return  # 上一笔订单尚未有最终结果，先不提交新订单

        if not self.position:
            # 空仓，并且价格高于均线：买入
            if price > average:
                self.log("价格高于均线，提交买单")
                self.pending_order = self.buy(size=self.p.trade_size)

        else:
            # 有持仓，并且价格低于均线：全部卖出
            if price < average:
                self.log("价格低于均线，提交卖单")
                self.pending_order = self.close()

    def notify_order(self, order):
        if order.status in (order.Submitted, order.Accepted, order.Partial):
            self.log(f"ORDER {order.getstatusname()} | ref={order.ref}")
            return

        if order.status == order.Completed:
            side = "BUY" if order.isbuy() else "SELL"
            self.log(
                f"FILLED {side} | price={order.executed.price:.2f} "
                f"size={abs(order.executed.size)} fee={order.executed.comm:.2f}"
            )
        elif order.status in (order.Canceled, order.Margin, order.Rejected,
                              order.Expired):
            self.log(f"ORDER FAILED | {order.getstatusname()}")

        if self.pending_order is not None and order.ref == self.pending_order.ref:
            self.pending_order = None

    def notify_trade(self, trade):
        if trade.isclosed:
            self.log(f"TRADE CLOSED | net_profit={trade.pnlcomm:.2f}")

    def stop(self):
        if self.pending_order is not None:
            side = "BUY" if self.pending_order.isbuy() else "SELL"
            self.log(
                f"END PENDING | {side} ref={self.pending_order.ref} "
                f"status={self.pending_order.getstatusname()}"
            )

class BuyAndHold(bt.Strategy):
    params = dict(trade_size=TRADE_SIZE)

    def next(self):
        # 只在第一根K线提交一次买单
        if len(self) == 1:
            self.buy(size=self.p.trade_size)

def main():
    cerebro = bt.Cerebro()
    data = bt.feeds.BacktraderCSVData(
        dataname=str(DATA_PATH),
        fromdate=START_DATE,
        todate=END_DATE,
    )

    cerebro.adddata(data)
    cerebro.addstrategy(FirstTrade)
    cerebro.broker.setcash(STARTING_CASH)
    cerebro.broker.setcommission(commission=COMMISSION)
    print(f"START | cash={STARTING_CASH:.2f} | commission={COMMISSION * 100:g}% per side")
    # 添加一个统计最大回撤的分析器
    cerebro.addanalyzer(bt.analyzers.DrawDown, _name="drawdown")
    cerebro.addanalyzer(bt.analyzers.TradeAnalyzer, _name="trades")
    # 运行回测，取出运行后的第一个策略
    results = cerebro.run()
    strategy = results[0]
    position = strategy.position
    last_price = strategy.data.close[0]

    print(f"期末持仓数量：{position.size}")

    if position.size:
        print(f"持仓平均买入价：{position.price:.2f}")
        print(f"最后一天收盘价：{last_price:.2f}")

        # 当前是只做多的示例，计算未扣手续费的浮动盈亏
        unrealized = (last_price - position.price) * position.size
        print(f"持仓浮动盈亏（未扣手续费）：{unrealized:.2f}")
    # 读取分析结果
    drawdown = strategy.analyzers.drawdown.get_analysis()
    print(f"最大回撤：{drawdown.max.drawdown:.2f}%")
    trades = strategy.analyzers.trades.get_analysis()

    # 只统计已经买入并全部卖出的完整交易
    closed = trades.get("total", {}).get("closed", 0)
    won = trades.get("won", {}).get("total", 0)
    lost = trades.get("lost", {}).get("total", 0)

    print(f"已完成交易：{closed} 次")
    print(f"盈利或持平：{won} 次")
    print(f"亏损：{lost} 次")

    if closed > 0:
        print(f"盈利或持平占比：{won / closed * 100:.2f}%")
    # 盈利或持平交易的平均净利润
    avg_win = trades.get("won", {}).get("pnl", {}).get("average", 0)

    # 亏损交易的平均净利润，通常为负数
    avg_loss = trades.get("lost", {}).get("pnl", {}).get("average", 0)

    # 所有已完成交易，扣除手续费后的净利润总和
    net_total = trades.get("pnl", {}).get("net", {}).get("total", 0)

    print(f"平均每次盈利或持平：{avg_win:.2f}")
    print(f"平均每次亏损：{avg_loss:.2f}")
    print(f"已完成交易净利润：{net_total:.2f}")

    if avg_loss < 0:
        ratio = avg_win / abs(avg_loss)
        print(f"平均盈利 / 平均亏损绝对值：{ratio:.2f}")
    final_value = cerebro.broker.getvalue()
    print(f"END | value={final_value:.2f} | profit={final_value - STARTING_CASH:.2f}")


if __name__ == "__main__":
    main()
