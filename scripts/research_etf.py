"""Local ETF evidence, daily research and deep attribution. Dates use Shanghai time."""
import argparse
from contextlib import closing
from datetime import date, datetime, time, timedelta
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from uuid import uuid4
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from quantumn.data.etf_market_context import archived_market_context
from quantumn.data.etf_research import INDEX, SHANGHAI, evidence
from quantumn.data.etf_research_feeds import supplement
from quantumn.data.etf_research_facts import facts
from quantumn.reporting.etf_review import freeze_views, review_due, review_window
from quantumn.reporting.etf_research import MODES, export_run
from quantumn.reporting.etf_event_log import event_log

FEEDS = {"tencent": "腾讯行情（东财日线备用）", "eastmoney": "东方财富个股新闻", "baostock": "BaoStock 财务指标",
         "tushare": "Tushare", "finnhub": "Finnhub 海外新闻", "alpha-vantage": "Alpha Vantage 海外新闻",
         "funddata": "中证跟踪指数、天天基金净值"}

ETF_SETTINGS = (
    "ETF_LLM_BASE_URL", "ETF_LLM_MODEL", "ETF_LLM_API_KEY",
    "ETF_LLM_MAX_TOKENS", "ETF_LLM_THINKING",
    "TUSHARE_TOKEN", "FINNHUB_API_KEY", "ALPHA_VANTAGE_API_KEY",
)


def save(path, bundle, mode, model, reports):
    path.parent.mkdir(parents=True, exist_ok=True)
    run_id = uuid4().hex
    with closing(sqlite3.connect(path, timeout=30)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS etf_research (
            id TEXT PRIMARY KEY, created_at TEXT, ticker TEXT, as_of TEXT, mode TEXT,
            model TEXT, evidence TEXT, reports TEXT)""")
        created = datetime.now(SHANGHAI).isoformat()
        db.execute("INSERT INTO etf_research VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   (run_id, created, bundle["ticker"], bundle["as_of"], mode, model,
                    json.dumps(bundle, ensure_ascii=False), json.dumps(reports, ensure_ascii=False)))
        freeze_views(db, run_id, created, bundle)
    return run_id


def prior_brief(database, ticker, day, cutoff):
    if not database.is_file():
        return None
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("""SELECT id, as_of, reports FROM etf_research WHERE ticker=?
            AND mode='daily' AND as_of < ? AND created_at <= ?
            ORDER BY as_of DESC, created_at DESC LIMIT 1""", (ticker, day, cutoff)).fetchone()
    if row:
        return {"run_id": row[0], "as_of": row[1], "brief": json.loads(row[2])["trader_v2"]}
    return None


def prompt(label, default=""):
    suffix = f" [回车选 {default}]" if default else ""
    text = input(f"{label}{suffix} > ").strip()
    if text.lower() == "q":
        raise SystemExit(0)
    return text or default


def choose(label, options, default="1", multiple=False):
    print(f"\n{label}")
    keys = list(options)
    for n, key in enumerate(keys, 1):
        print(f"  {n}. {options[key]}")
    while True:
        value = prompt("输入编号，可用逗号多选" if multiple else "输入编号", default)
        tokens = value.replace("，", ",").replace(",", " ").split()
        selected = []
        for token in tokens:
            if token in options:
                selected.append(token)
            elif token in map(str, range(1, len(keys) + 1)):
                selected.append(keys[int(token) - 1])
            else:
                break
        else:
            if selected and (multiple or len(selected) == 1):
                return list(dict.fromkeys(selected)) if multiple else selected[0]
        print("请选择列表中的编号。")


def select_date(label, default, latest):
    while True:
        try:
            value = date.fromisoformat(prompt(label, default.isoformat()))
            if value <= latest:
                return value
        except ValueError:
            pass
        print(f"请输入 YYYY-MM-DD 格式的日期，最晚可选 {latest}。")


def positive_rounds(value):
    if not value.isascii() or not value.isdigit() or int(value) < 1:
        raise argparse.ArgumentTypeError("轮数应为正整数")
    return int(value)


def select_rounds(label):
    while True:
        try:
            return positive_rounds(prompt(label, "1"))
        except argparse.ArgumentTypeError as exc:
            print(exc)


def console_menu(args, database):
    print("ETF 研究 · 直接回车采用方括号里的默认值，输入 q 退出。")
    mode = choose("做哪种研究？", {**MODES, "history": "查看并导出历史结果", "review": "核验到期观点并生成复盘"})
    args.ticker = choose("选择 ETF", {code: f"{code}（跟踪指数 {index}）" for code, index in INDEX.items()})
    if mode == "history":
        rows = []
        if database.is_file():
            with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                rows = db.execute("SELECT id,as_of,mode,created_at FROM etf_research WHERE ticker=? "
                                  "ORDER BY created_at DESC LIMIT 30", (args.ticker,)).fetchall()
        if not rows:
            print("这只 ETF 暂无研究记录。")
            return False
        args.export = choose("选择最近的记录", {rid: f"{day[:10]} {MODES[m]}（生成于 {created[:19]}）"
                                                for rid, day, m, created in rows})
        return True
    args.mode = mode
    now = datetime.now(SHANGHAI)
    latest = now.date() - timedelta(days=int(now.time() < time(15)))
    sessions = sorted((args.outputs / "etf_forward_v1/sessions").glob("????-??-??.json"), reverse=True)
    last = next((p.stem for p in sessions if p.stem <= latest.isoformat()), latest.isoformat())
    args.date = select_date("分析截至哪一天？默认采用最近本地收盘记录（如有）", date.fromisoformat(last), latest)
    if mode == "review":
        args.feed = choose("复盘行情来源", {"local": "只读本地", "online": "本地和公开ETF、指数行情"}, "2")
        args.feed = ["tencent", "funddata"] if args.feed == "online" else []
        return True
    args.start = select_date("从哪一天开始观察？", args.date - timedelta(days=28 if mode == "deep" else 7), args.date)
    if mode == "deep":
        args.debate_rounds = select_rounds("多空研究辩论轮数（每轮两次发言）")
        args.risk_rounds = select_rounds("三方风险讨论轮数（每轮三次发言）")
    while True:
        feeds = choose("选择数据源，本地归档始终读取", {"local": "仅本地归档", **FEEDS}, "2,3,4,8", multiple=True)
        if "local" not in feeds or len(feeds) == 1:
            args.feed = [f for f in feeds if f != "local"]
            break
        print("选“仅本地归档”时，请只输入 1。")
    if set(args.feed) & {"finnhub", "alpha-vantage"}:
        while not args.overseas:
            args.overseas = prompt("输入海外公司代码，例如 NVDA，多个用空格或逗号分隔").upper().replace("，", " ").replace(",", " ").split()
    print(f"\n开始{MODES[mode]}：{args.ticker}，{args.start} 至 {args.date}。", flush=True)
    return True


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("ticker", nargs="?", choices=INDEX)
    p.add_argument("--date", type=date.fromisoformat)
    p.add_argument("--start", type=date.fromisoformat)
    p.add_argument("--mode", choices=(*MODES, "review"), default="daily")
    p.add_argument("--debate-rounds", type=positive_rounds, default=1)
    p.add_argument("--risk-rounds", type=positive_rounds, default=1)
    p.add_argument("--feed", action="append", choices=FEEDS, default=[])
    p.add_argument("--overseas", action="append", default=[], help="related overseas company symbol, e.g. NVDA")
    p.add_argument("--outputs", type=Path, default=ROOT / "outputs")
    p.add_argument("--fork", type=Path, default=Path(os.getenv("TRADINGAGENTS_CN_ROOT", ROOT.parent / "TradingAgents-CN")))
    history = p.add_mutually_exclusive_group()
    history.add_argument("--show", metavar="RUN_ID", help="display a stored run for this ticker")
    history.add_argument("--export", metavar="RUN_ID", help="write Markdown and JSON for a stored run")
    args = p.parse_args()
    database = args.outputs / "etf_research/reports.sqlite3"
    if args.ticker is None:
        if args.export or args.show or args.date or args.start or args.feed or args.overseas or args.mode != "daily":
            p.error("使用命令行研究参数时需提供 ETF 代码")
        try:
            if not console_menu(args, database):
                return
        except (EOFError, KeyboardInterrupt):
            print("\n已退出菜单。")
            return
    if args.export:
        if not database.is_file():
            p.error("尚无本地报告库")
        try:
            report, data = export_run(database, args.ticker, args.export)
        except ValueError as exc:
            p.error(str(exc))
        print(f"报告文件：{report}\n完整记录：{data}")
        return
    if args.show:
        if not database.is_file():
            p.error("尚无本地报告库")
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            row = db.execute("SELECT evidence,reports FROM etf_research WHERE id=? AND ticker=?",
                             (args.show, args.ticker)).fetchone()
        if not row:
            p.error("未找到记录")
        print(json.dumps([json.loads(v) for v in row], ensure_ascii=False, indent=2))
        return
    if not args.date:
        p.error("需要 --date")
    now = datetime.now(SHANGHAI)
    cutoff = min(datetime.combine(args.date, time.max, SHANGHAI), now)
    if args.date > now.date() or cutoff.time() < time(15):
        p.error("请选择已收盘的日期")
    start = args.start or args.date - timedelta(days=7 if args.mode != "deep" else 28)
    if start > args.date:
        p.error("开始日期晚于分析日期")
    if set(args.feed) & {"finnhub", "alpha-vantage"} and not args.overseas:
        p.error("海外新闻渠道需要 --overseas 指定产业链公司")
    runner = args.fork / "cli/local_etf_research.py"
    env_path = args.fork / ".env"
    settings = dotenv_values(env_path, encoding="utf-8-sig", interpolate=False)
    for name in ETF_SETTINGS:
        if settings.get(name):
            os.environ.setdefault(name, settings[name])
    model = ""
    if args.mode in ("daily", "deep") or (args.mode == "review" and os.getenv("ETF_LLM_MODEL") and os.getenv("ETF_LLM_BASE_URL")):
        if not runner.is_file():
            p.error("找不到 fork 的 cli/local_etf_research.py，请指定 --fork")
        model = os.getenv("ETF_LLM_MODEL")
        if not model or not os.getenv("ETF_LLM_BASE_URL"):
            p.error(f"请在 {env_path} 或 PowerShell 中设置 ETF_LLM_MODEL 和 ETF_LLM_BASE_URL")
    def run_agents(request):
        env = os.environ.copy()
        env["ETF_SECTOR_CACHE"] = str((args.outputs / "etf_research/market_sources.sqlite3").resolve())
        env.setdefault("TRADINGAGENTS_LOG_DIR", str((args.outputs / "etf_research/logs").resolve()))
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(ROOT / "src"), env.get("PYTHONPATH")]))
        python = os.getenv("ETF_RESEARCH_PYTHON", sys.executable)
        if python == sys.executable:
            from importlib.util import find_spec
            sibling = Path(sys.prefix).parent / "tradingagents-cn" / ("python.exe" if os.name == "nt" else "bin/python")
            if find_spec("langgraph") is None and sibling.is_file():
                python = str(sibling)
        result = subprocess.run([python, str(runner)], input=json.dumps(request), env=env,
                                stdout=subprocess.PIPE, encoding="utf-8", check=True)
        return json.loads(result.stdout)

    reflector = (lambda cases: run_agents({"action": "reflect", "cases": cases})) if model else None
    if args.mode == "review":
        task = {"ticker": args.ticker, "as_of": cutoff.isoformat(), "gaps": [], "online_enabled": bool(args.feed)}
        review_due(database, task, args.outputs, reflector)
        if database.is_file():
            with closing(sqlite3.connect(database)) as db:
                exists = db.execute("SELECT 1 FROM sqlite_master WHERE name='etf_views'").fetchone()
                ids = db.execute("SELECT DISTINCT run_id FROM etf_views WHERE ticker=? AND due<=?",
                                 (args.ticker, args.date.isoformat())).fetchall() if exists else []
            for (rid,) in ids:
                report, _ = export_run(database, args.ticker, rid)
                print(f"复盘记录 {rid}：{report}")
            if not ids:
                print("截至所选日期尚无已到期的登记观点。")
        else:
            print("尚无研究记录。")
        for gap in task["gaps"]:
            print(gap)
        return
    bundle = evidence(args.outputs, args.ticker, start.isoformat(), cutoff)
    bundle["market_context"] = archived_market_context(args.outputs, ROOT / "configs/research.toml", start.isoformat(), args.date.isoformat())
    archive_read_at = datetime.now(SHANGHAI).isoformat()
    supplement(bundle, args.feed, args.overseas)
    news_read_at = datetime.now(SHANGHAI).isoformat()
    bundle["event_capture"] = dict(archive_read_at=archive_read_at, news_read_at=news_read_at,
                                   feeds=list(args.feed), entries=event_log(bundle, archive_read_at, news_read_at))
    bundle["online_enabled"] = bool(args.feed)
    bundle["verified_facts"] = facts(bundle, allow_fill=bool(args.feed))
    bundle["gaps"].extend(note for note in bundle["verified_facts"]["coverage_notes"] if note not in bundle["gaps"])
    dates = [q["date"] for q in bundle["prices"]]
    for provider in ("tencent", "eastmoney"):
        dates.extend(r["date"] for r in bundle["online"].get(f"{provider}/sh{args.ticker}", []))
    for quote in bundle["online"].get("tushare/fund_daily", []):
        dates.append(datetime.strptime(quote["trade_date"], "%Y%m%d").date().isoformat())
    if args.date.isoformat() not in dates:
        bundle["gaps"].append("缺分析日收盘价；已有行情最新日期 " + max(dates, default="无"))
        if args.mode != "evidence":
            p.error(bundle["gaps"][-1])
    for label in ("tracking_index", "nav", "financials", "news"):
        if not bundle[label]:
            bundle["gaps"].append(label + "：本地材料为空，参照在线来源覆盖情况")
    reports = {}
    bundle["role_memory"] = review_due(database, bundle, args.outputs, reflector)
    if model:
        bundle["previous_daily_brief"] = prior_brief(database, args.ticker, args.date.isoformat(), cutoff.isoformat())
        bundle["review_window"] = review_window(bundle, ROOT / "qlib_data/cn_data_2026-11-16/calendars/day_future.txt")
        # Store every observation locally. Keep the model's existing bounded news context.
        model_bundle = {key: value for key, value in bundle.items() if key != "event_capture"}
        model_bundle["event_status"] = [
            {k: e[k] for k in ("family", "title", "stage", "status", "published", "source")}
            for e in bundle["event_capture"]["entries"] if e["family"]
        ]
        result = run_agents({"bundle": model_bundle, "mode": args.mode,
                             "debate_rounds": args.debate_rounds, "risk_rounds": args.risk_rounds})
        if "research_audit" in result:
            bundle["research_audit"] = result["research_audit"]
            reports = result["reports"]
        else:
            reports = result
    run_id = save(database, bundle, args.mode, model, reports)
    print(f"{args.mode} {args.ticker} {args.date} 记录 {run_id}\n{database}")
    for gap in bundle["gaps"]:
        print(gap)
    if reports:
        print(reports["trader_v2"], reports["risk_manager_v2"], sep="\n\n")
    try:
        report, data = export_run(database, args.ticker, run_id)
    except OSError as exc:
        p.exit(1, f"记录已保存。文件导出失败（{exc}），可用历史结果菜单重新导出。\n")
    print(f"报告文件：{report}\n完整记录：{data}")


if __name__ == "__main__":
    main()
