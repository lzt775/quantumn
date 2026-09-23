"""给教学行情文件做基础体检；不修改原始数据。"""

import csv
from collections import Counter
from datetime import date, timedelta
from math import isfinite
from pathlib import Path

from lesson_config import DATA_PATH, END_DATE, START_DATE


REQUIRED = ("Date", "Open", "High", "Low", "Close", "Volume", "OpenInterest")


def audit(path: Path):
    issues = []
    records = []
    with path.open(newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        if reader.fieldnames != list(REQUIRED):
            raise ValueError(f"列名或列顺序不符合预期：{reader.fieldnames}")

        for line_number, row in enumerate(reader, start=2):
            if None in row:
                issues.append(f"第 {line_number} 行：列数多于表头")
                continue
            try:
                day = date.fromisoformat(row["Date"])
                numbers = {name: float(row[name]) for name in REQUIRED[1:]}
                if not all(isfinite(value) for value in numbers.values()):
                    raise ValueError("存在非有限数值")
            except (TypeError, ValueError) as exc:
                issues.append(f"第 {line_number} 行：日期或数值无效（{exc}）")
                continue

            opening, high, low, close = (
                numbers[name] for name in ("Open", "High", "Low", "Close")
            )
            if min(opening, high, low, close) <= 0:
                issues.append(f"第 {line_number} 行：OHLC 中有非正价格")
            if high < max(opening, close, low) or low > min(opening, close):
                issues.append(f"第 {line_number} 行：最高/最低价与开盘/收盘价矛盾")
            if numbers["Volume"] < 0 or numbers["OpenInterest"] < 0:
                issues.append(f"第 {line_number} 行：成交量或持仓量为负")
            records.append((day, numbers, line_number))

    if not records:
        raise ValueError("没有可解析的行情记录")

    dates = [day for day, _, _ in records]
    duplicates = [day.isoformat() for day, count in Counter(dates).items() if count > 1]
    if duplicates:
        issues.append(f"重复日期：{', '.join(duplicates[:5])}")
    reversed_pairs = sum(current <= previous for previous, current in zip(dates, dates[1:]))
    if reversed_pairs:
        issues.append(f"日期未严格递增：{reversed_pairs} 处")

    weekday_gaps = []
    for previous, current in zip(dates, dates[1:]):
        missing = []
        day = previous + timedelta(days=1)
        while day < current:
            if day.weekday() < 5:
                missing.append(day)
            day += timedelta(days=1)
        if missing:
            weekday_gaps.append((previous, current, len(missing)))

    largest_move = None
    for (previous, old, _), (current, new, _) in zip(records, records[1:]):
        if old["Close"] > 0:
            move = new["Close"] / old["Close"] - 1
            if largest_move is None or abs(move) > abs(largest_move[2]):
                largest_move = (previous, current, move)

    selected = [record for record in records if START_DATE.date() <= record[0] <= END_DATE.date()]
    print(f"文件：{path.name}")
    print(f"总记录：{len(records)}；日期：{min(dates)} 至 {max(dates)}")
    print(f"按年记录：{dict(sorted(Counter(day.year for day in dates).items()))}")
    print(f"当前回测区间 {START_DATE.date()} 至 {END_DATE.date()}：{len(selected)} 条")
    print(f"重复日期：{len(duplicates)}；日期顺序问题：{reversed_pairs}；基础错误：{len(issues)}")
    print(f"成交量为 0：{sum(row['Volume'] == 0 for _, row, _ in records)} 条")
    print(f"持仓量为 0：{sum(row['OpenInterest'] == 0 for _, row, _ in records)} 条")
    print(f"相邻记录间隔含工作日：{len(weekday_gaps)} 处（未核对市场休市日，不能直接判为缺失）")
    if weekday_gaps:
        print("示例间隔：" + ", ".join(
            f"{left}→{right}（{count} 个工作日）"
            for left, right, count in weekday_gaps[:5]
        ))
    if largest_move:
        left, right, move = largest_move
        print(f"最大相邻收盘涨跌：{left}→{right}，{move:+.2%}（异常线索，不是错误判定）")
    for issue in issues[:10]:
        print(f"问题：{issue}")
    if len(issues) > 10:
        print(f"另有 {len(issues) - 10} 条问题未展开")


if __name__ == "__main__":
    audit(DATA_PATH)
