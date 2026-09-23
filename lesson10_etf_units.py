"""用假设价格演示中国内地 ETF 买入数量的整手约束；不连接真实行情。"""

from decimal import Decimal


INITIAL_CASH = Decimal("10000")
EXAMPLE_PRICE = Decimal("3.14")  # 假设每份 ETF 价格，非实际行情
TARGET_WEIGHT = Decimal("0.25")
BUY_LOT = 100  # 本例按沪深交易所竞价买入的 100 份整数倍演示


def main():
    target_budget = INITIAL_CASH * TARGET_WEIGHT
    lot_cost = EXAMPLE_PRICE * BUY_LOT
    lots = int(target_budget // lot_cost)
    shares = lots * BUY_LOT
    spent = EXAMPLE_PRICE * shares
    actual_weight = spent / INITIAL_CASH

    print(f"假设：账户 {INITIAL_CASH} 元，ETF 每份 {EXAMPLE_PRICE} 元，目标仓位 {TARGET_WEIGHT:.0%}")
    print(f"目标投入：{target_budget:.2f} 元；每手 {BUY_LOT} 份，约 {lot_cost:.2f} 元")
    print(f"整手买入：{lots} 手 = {shares} 份；需 {spent:.2f} 元")
    print(f"实际仓位：{actual_weight:.2%}；目标预算剩余 {target_budget - spent:.2f} 元")
    print("旧脚本的 size=2 相当于 2 个抽象单位，不能直接作为本例的 ETF 买入申报数量。")
    print("本例未计手续费、价差、价格波动或不同 ETF 的特别交易规则。")


if __name__ == "__main__":
    main()
