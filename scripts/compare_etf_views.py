"""Compare frozen ETF simulation plans with research available when each plan was recorded."""
import argparse
from contextlib import closing
from datetime import date, datetime, time, timezone
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from quantumn.reporting.etf_research import ROLES, write_text
from quantumn.reporting.etf_event_log import decision_events


def daily_event_table(outputs, day, record, database):
    freeze = datetime.fromisoformat(record["recorded_at"])
    previous = sorted(p for p in (outputs / "etf_forward_v1/sessions").glob("????-??-??.json") if p.stem < day)
    # The opening session has no earlier frozen plan. Restrict that first window to its calendar day.
    since = (datetime.fromisoformat(json.loads(previous[-1].read_bytes())["recorded_at"]) if previous
             else datetime.combine(freeze.date(), time.min, freeze.tzinfo))
    lines = ["", "## 决策时已留档的事件", "",
             f"公开时间窗口 {since.isoformat()} 至 {freeze.isoformat()}。仅列当日已完成日报或深度报告的证据；"
             "若缺少模型报告，可单列已及时保存的数据检查。点名持仓只表示文本关联。", "",
             "| ETF | 报告完成时间 | 新登记事实 | 重复或后续报道 | 待核实 | 状态 |",
             "| --- | --- | ---: | ---: | ---: | --- |"]
    detail = []
    runs = {}
    if database.is_file():
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='etf_research'").fetchone():
                for ticker, rid, created, mode, evidence in db.execute(
                    """SELECT ticker,id,created_at,mode,evidence FROM etf_research
                       WHERE substr(as_of,1,10)=? AND mode IN ('daily','deep','evidence')
                       AND created_at<=? AND as_of<=? ORDER BY (mode='evidence'),created_at DESC,id DESC""",
                    (day, freeze.isoformat(), freeze.isoformat())
                ):
                    runs.setdefault(ticker, (rid, created, mode, evidence))
    for code in record["codes"]:
        if code not in runs:
            lines.append(f"| {code} | — | — | — | — | 冻结前无当日报告或数据检查 |")
            continue
        rid, created, mode, raw = runs[code]
        evidence = json.loads(raw)
        capture = evidence.get("event_capture")
        if not capture:
            lines.append(f"| {code} | {created} | — | — | — | 旧记录缺采集时间 |")
            continue
        events = decision_events(capture["entries"], since, freeze)
        facts = sum(e["status"] == "已登记事实" for e in events)
        pending = sum(e["status"] == "待核实线索" for e in events)
        state = "已登记新事实" if facts else ("证据待核" if pending else "已取来源中无新增事实")
        if not capture["feeds"]:
            state += "，仅查本地档案"
        if mode == "evidence":
            state = "仅数据检查，" + state
        if evidence.get("gaps"):
            state += "，数据有缺口"
        path = f"reports/{day}_{code}_{mode}_{rid}/完整记录.json"
        lines.append(f"| {code} | {created} | {facts} | {len(events)-facts-pending} | {pending} | {state} |")
        detail.append(f"\n### {code}\n\n[完整记录]({path})\n")
        for e in events:
            source = f"[原文]({e['source']})" if e["source"] else "来源链接缺失"
            detail.append(f"- {e['status']} · {e['title']} · 公开于 {e['published']}，本轮最迟取得于 "
                          f"{e['obtained_by']}。点名持仓：{'、'.join(e['named_holdings']) or '未识别'}。{source}")
    return lines + detail


def compare(outputs, day):
    session = outputs / "etf_forward_v1" / "sessions" / f"{day}.json"
    reconstructed = not session.is_file()
    if reconstructed:
        session = outputs / "etf_rebuilt/plans" / f"{day}.json"
    data = json.loads(session.read_text(encoding="utf-8-sig"))
    recorded = datetime.fromisoformat(data["generated_at"] if reconstructed else data["recorded_at"])
    available_by = datetime.now(timezone.utc) if reconstructed else recorded
    database = outputs / "etf_research/reports.sqlite3"
    views = []
    if database.is_file():
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='etf_views'").fetchone():
                days = {p["signal_date"] for a in data["accounts"].values() if (p := a.get("plan"))}
                for signal_day in days:
                    rows = db.execute("""SELECT r.id,r.ticker,r.as_of,r.created_at,v.role,v.contract,v.outcome
                        FROM etf_research r JOIN etf_views v ON v.run_id=r.id
                        WHERE v.forward=1 AND substr(r.as_of,1,10)=? ORDER BY r.id,v.role""", (signal_day,))
                    views.extend(row for row in rows if datetime.fromisoformat(row[2]) <= available_by
                                 and datetime.fromisoformat(row[3]) <= available_by)
    views.sort(key=lambda row: datetime.fromisoformat(row[3]), reverse=True)
    timing = (f"历史重建于 {recorded.isoformat()}。列出本次导出时已留存的同标的、同信号日报告，原计划冻结时刻未知。"
              if reconstructed else f"计划冻结于 {recorded.isoformat()}。采用同标的、同信号日且冻结前生成的最新一份前瞻报告。")
    lines = [f"# ETF 策略与 Agent 观点对照 · {day}", "", timing +
             "策略状态和目标权重来自模拟账本；Agent 方向评价五日相对跟踪指数收益。核验结果取自本次导出时的复盘库。", "",
             "| 账户 | ETF | 信号日 → 执行日 | 策略状态 | 目标权重 | Agent 观点及核验 |",
             "|---|---|---|---:|---:|---|"]
    for account, state in data["accounts"].items():
        plan = state.get("plan")
        if not plan:
            lines.append(f"| {account} | — | 本日无新计划 | — | — | — |")
            continue
        for code, weight in zip(data["codes"], plan["target_weight"], strict=True):
            matches = [v for v in views if v[1] == code and v[2][:10] == plan["signal_date"]]
            summary = "无对应信号日的前瞻报告" if reconstructed else "冻结前无匹配的前瞻报告"
            if matches:
                entries = []
                for rid, _, _, _, role, contract, outcome in matches:
                    if rid != matches[0][0]:
                        continue
                    result = json.loads(outcome) if outcome else {}
                    excess = result.get("excess_pp")
                    score = result.get("status", "pending") + (f"（{excess:+.3f} 个百分点）" if excess is not None else "")
                    entries.append(f"{ROLES.get(role, role)} {json.loads(contract)['view']['direction']} / {score}")
                summary = "；".join(entries) + f" · {matches[0][0]}"
            lines.append(f"| {account} | {code} | {plan['signal_date']} → {plan['execute_on']} | "
                         f"{plan['state'][code]:g} | {weight:.2%} | {summary} |")
    if not reconstructed:
        lines.extend(daily_event_table(outputs, day, data, database))
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", required=True, type=date.fromisoformat, help="已冻结的模拟计划日期")
    parser.add_argument("--outputs", type=Path, default=ROOT / "outputs")
    args = parser.parse_args()
    try:
        report = compare(args.outputs, args.date.isoformat())
    except FileNotFoundError:
        parser.exit(1, "所选日期没有模拟计划。\n")
    path = args.outputs / "etf_research" / f"策略观点对照_{args.date}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    write_text(path, report)
    print(path)
