"""Run the ETF analyst tools in the Trading interpreter for both proposal agents."""
from contextlib import closing, redirect_stdout
from datetime import date, datetime, time, timedelta
import json
import os
import re
from pathlib import Path
import sqlite3
import subprocess
import sys

import requests

if __package__:
    from .rd_trading_evidence import eligible_evidence, timestamp
else:
    from rd_trading_evidence import eligible_evidence, timestamp


class ETFResearchAccess:
    def __init__(self, python, fork, database, tickers, cutoff, *, live=False, symbols=(), start=None):
        self.python = python
        self.fork = fork
        self.scope = dict(database=str(database), funds=list(tickers), symbols=list(symbols),
                          start=start, cutoff=cutoff.isoformat(), live=live)
        self.catalog = self.call()
        if "gap" in self.catalog:
            raise RuntimeError("无法读取 Trading 的 ETF 研究工具目录")
        from quantumn.data.etf_sessions import CALENDAR
        from quantumn.tools.session import MarketSession, registry
        self.market = MarketSession(CALENDAR.parents[1], [*tickers,*symbols],
                                    start or (cutoff.date()-timedelta(days=90)).isoformat(),cutoff)
        self.catalog.update(registry())

    def restore(self, entries):
        """A resumed round can read the same full packets without going online again."""
        for entry in entries:
            packet = entry.get("result")
            if isinstance(packet,dict) and packet.get("receipt") and packet.get("items"):
                self.market.attach_events(entry["request"]["tool"],packet)
            if isinstance(packet,dict) and packet.get("kind")=="market_query" and packet.get("receipt"):
                if packet["cutoff"] <= self.market.cutoff.isoformat() and packet["window"][0]>=self.market.start:
                    self.market.register(packet["receipt"],packet)

    def call(self, request=None):
        env = dict(os.environ, PYTHONUTF8="1",
                   TRADINGAGENTS_LOG_DIR=str(Path(self.scope["database"]).parent / "logs"))
        proc = subprocess.run([str(self.python), str(Path(__file__).resolve()), str(self.fork)],
                              input=json.dumps(dict(self.scope, request=request)), text=True, encoding="utf-8",
                              capture_output=True, env=env, timeout=240)
        if proc.returncode:
            raise RuntimeError("ETF 工具进程启动失败，请核对 Trading 项目和解释器")
        return json.loads(proc.stdout)

    def lookup(self, query):
        from quantumn.tools.session import PUBLIC
        if query["tool"] in PUBLIC:
            try:
                return self.market.invoke(query["tool"],query.get("arguments",{}))
            except (ValueError, TypeError, KeyError) as exc:
                return dict(status="invalid_parameters",gap=str(exc))
        try:
            return self.market.attach_events(query["tool"],self.call(query))
        except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as exc:
            return {"status":"failed", "gap": "ETF 工具调用失败", "error": type(exc).__name__}


def archived_bundle(database, fund, cutoff):
    if not database.is_file():
        return None, None
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='etf_research'").fetchone():
            return None, None
        for as_at, finished, rid, _, bundle, _ in eligible_evidence(db, fund, cutoff, ("evidence", "daily", "deep")):
            visible = []
            for row in bundle.get("news", []):
                published = timestamp(row.get("published"))
                obtained = timestamp(row["obtained_at"]) if row.get("obtained_at") else finished
                if published and obtained and published <= as_at and obtained <= cutoff:
                    visible.append(row)
            bundle["news"] = visible
            return bundle, rid
    return None, None


def decision_cutoff(day, scope, cutoff):
    day = date.fromisoformat(day)
    if day > cutoff.date() or (scope.get("start") and day < date.fromisoformat(scope["start"])):
        raise ValueError("事件日超出研究窗口")
    return min(cutoff, datetime.combine(day, time(9, 25), tzinfo=cutoff.tzinfo))


def add_opening_gaps(holdings, day):
    """Rank research leads using only the event open and the preceding close."""
    import math
    import tomllib
    from quantumn.data.binary_quotes import read_binary_slice
    root = Path(__file__).resolve().parents[1]
    directory = root / tomllib.loads((root / "configs/research.toml").read_text("utf8"))["paths"]["data_dir"]
    calendar = directory / "calendars/day.txt"
    days = calendar.read_text().split() if calendar.is_file() else []
    if day not in days or days.index(day) == 0:
        return
    i = days.index(day)
    for row in holdings:
        code = row["code"]
        symbol = ("sh" if code.startswith("6") else "bj" if code.startswith(("4","8","92")) else "sz") + code
        try:
            opening = read_binary_slice(directory, symbol, "open", i, i+1)[0]
            close = read_binary_slice(directory, symbol, "close", i-1, i)[0]
        except (OSError, ValueError):
            continue
        if min(close, opening) > 0 and math.isfinite(close) and math.isfinite(opening):
            row["opening_gap_pct"] = round(float(100 * (opening / close - 1)), 4)


def dispatch(scope, fork):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    sys.path.insert(0, str(fork))
    from dotenv import load_dotenv
    from cli.etf_graph_tools import ResearchTools
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", encoding="utf-8-sig")
    cutoff = datetime.fromisoformat(scope["cutoff"])
    query = scope["request"]
    funds = scope["funds"]
    if query is None:
        catalog = {}
        if funds:
            toolkit = ResearchTools({"as_of": scope["cutoff"]})
            catalog = {name: dict(description=toolkit.schemas[name]["function"]["description"],
                                 arguments=toolkit.schemas[name]["function"]["parameters"], fund=funds)
                       for name in toolkit.names("joint_research")}
            for spec in catalog.values():
                properties = spec["arguments"].get("properties", {})
                for field in ("curr_date", "end_date", "trade_date"):
                    if field in properties:
                        properties[field] = dict(properties[field],
                            description="传入时须与证据包的冻结日期一致。按历史事件日查新闻请用 lookup_news 的 event_day。")
            catalog["lookup_filing"]["arguments"]["properties"]["event_day"] = dict(type="string",
                description="历史事件日 YYYY-MM-DD。按当天09:25可见的持仓、财报和成分股开盘缺口查询。")
            catalog["lookup_news"]["arguments"]["properties"]["event_day"] = dict(type="string",
                description="按历史事件日09:25筛选最近两周已公开的归档事件")
            for name in ("get_market_breadth", "get_index_data"):
                props = catalog[name]["arguments"]["properties"]
                lookback = props.setdefault("lookback_days", dict(type="integer", minimum=1, maximum=365))
                lookback["description"] = "最多读取多少条截止日前的日观测。广度来自沪深300成分股，指数按各代码分表。"
        props = {"symbol":{"type":"string","description":"研究范围中的证券代码，如 SH600519"},
                 "start":{"type":"string","description":"查询起始日 YYYY-MM-DD"},
                 "end":{"type":"string","description":"查询截止日 YYYY-MM-DD，使用 event_day 时不得晚于该事件日"}}
        for name, desc in (("stock_disclosures","按公开日期查公告标题及链接，基金查天天基金，股票查巨潮资讯"),
                           ("stock_news","按发布时间查询标的资讯，返回训练窗口内的新闻")):
            catalog[name] = dict(description=desc, arguments={"type":"object","properties":props,"required":["symbol"]})
        props["event_day"] = dict(type="string", description="按此日09:25核对资讯和当时已公开的持仓")
        if not funds:
            catalog["stock_financials"] = dict(description="查询公司截至指定日已披露的盈利指标（BaoStock）",
                arguments={"type":"object","properties":{"symbol":props["symbol"]},"required":["symbol"]})
        return catalog
    name = query["tool"]
    args = dict(query["arguments"]) if "arguments" in query else {k:v for k,v in query.items() if k not in ("tool","fund")}
    event_day = args.pop("event_day", None)
    if event_day is not None:
        if name not in ("lookup_filing", "lookup_news", "stock_disclosures", "stock_news"):
            raise ValueError("该工具不支持竞价事件日")
        cutoff = decision_cutoff(event_day, scope, cutoff)
    if name in ("stock_disclosures", "stock_news", "stock_financials"):
        symbol = str(args.get("symbol", "")).upper()
        code = re.sub(r"^(?:SH|SZ|BJ)", "", symbol)
        if not re.fullmatch(r"\d{6}", code):
            raise ValueError("证券不在研究范围内")
        holding_published = None
        if code not in funds and not any(s == symbol or (symbol == code and s[2:] == code) for s in scope["symbols"]):
            from quantumn.data.etf_research import evidence
            holding_cutoff = cutoff
            if not event_day and args.get("end"):
                holding_cutoff = decision_cutoff(args["end"], scope, cutoff)
            for fund in funds:
                holding = evidence(Path(scope["database"]).parent.parent, fund, holding_cutoff.date().isoformat(),
                                   holding_cutoff).get("disclosed_holdings") or {}
                if any(h["stock"] == code for h in holding.get("holdings", [])):
                    holding_published = holding["published_date"]
                    break
            if holding_published is None:
                raise ValueError("证券不在研究范围或已披露的 ETF 持仓内")
        if name == "stock_financials":
            import baostock as bs
            from quantumn.data.etf_research_feeds import latest_profit_report
            listed = next((s for s in scope["symbols"] if s[2:] == code), None)
            if not listed or listed[:2] not in ("SH","SZ"):
                return {"gap":"BaoStock 财报仅覆盖沪深股票"}
            if bs.login().error_code != "0":
                return {"gap":"BaoStock 登录失败"}
            try:
                row = latest_profit_report(bs, listed[:2].lower()+"."+code, cutoff)
            finally:
                bs.logout()
            return dict(source="BaoStock", symbol=listed, obtained_at=datetime.now().astimezone().isoformat(),
                        access="按披露日回溯查询", result=row, gap=None if row else "没有查询到当时已披露的财报")
        from quantumn.data.market_worker import issuer_frame
        end = datetime.fromisoformat(args.get("end", cutoff.date().isoformat())).date().isoformat()
        earliest = scope.get("start") or (cutoff.date() - timedelta(days=90)).isoformat()
        default_start = max(earliest, (cutoff.date()-timedelta(days=14)).isoformat()) if event_day else earliest
        start = args.get("start") or default_start
        start = datetime.fromisoformat(start).date().isoformat()
        if not earliest <= start <= end <= cutoff.date().isoformat():
            raise ValueError("资讯查询超出研究窗口")
        # The disclosed portfolio selects the issuer as of the decision date.
        # Earlier public announcements by that issuer are available on that date too.
        def visible(stamp):
            value = str(stamp)
            if len(value) == 10 or (name == "stock_disclosures" and value[10:] in (" 00:00:00","T00:00:00")):
                return start <= value[:10] <= end and (value[:10] < cutoff.date().isoformat() or cutoff.hour == 23 and cutoff.minute == 59)
            try:
                parsed = datetime.fromisoformat(value)
            except ValueError:
                return False
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=cutoff.tzinfo)
            return start <= parsed.date().isoformat() <= end and parsed <= cutoff
        if (name=="stock_disclosures" and code in funds) or code.startswith(("60","68","00","30")):
            from quantumn.tools.market import query as market_query
            from quantumn.data.etf_sessions import CALENDAR
            listed = ("SH" if code.startswith(("5","60","68")) else "SZ")+code
            tool = "news" if name=="stock_news" else "fund_announcements" if code in funds else "disclosures"
            packet = market_query(CALENDAR.parents[1],tool,listed,start,end)
            items = []
            for row in packet["rows"]:
                stamp = row.get("发布时间",row["date"])
                if visible(row["date"] if stamp[11:16]=="00:00" else stamp):
                    items.append(row)
            status = packet["status"]
            if not items and status in ("success","partial"):
                status = "no_match"
            return dict(symbol=code,window=[start,end],matched=len(items),event_day=event_day,
                        cutoff=cutoff.isoformat(),holdings_published=holding_published,
                        source={"news":"东方财富与新浪个股资讯","disclosures":"巨潮与东方财富公司公告",
                                "fund_announcements":"天天基金 · 基金公告"}[tool],obtained_at=packet["obtained_at"],
                        followups=packet["followups"],
                        access="按公开日期回建，时刻不明时按日终处理",items=items,status=status,
                        channels={a["source"]:a["status"] for a in packet["attempts"]},
                        gap=None if items else "指定时点无可核对的记录，不能据此断言没有事件")
        if name == "stock_disclosures":
            rows = issuer_frame("disclosures", code, start, end)
            fields = ("代码", "公告标题", "公告时间", "公告链接")
            items = [dict(zip(fields, map(str, row))) for row in rows[list(fields)].itertuples(index=False, name=None)
                     if str(row[0]).zfill(6) == code and visible(row[2])]
        else:
            rows = issuer_frame("news", code, start, end)
            fields = ("新闻标题","发布时间","文章来源","新闻链接")
            items = [dict(zip(fields, map(str,row))) for row in rows[list(fields)].itertuples(index=False,name=None)
                     if visible(row[1])]
        if name == "stock_disclosures":
            items.sort(key=lambda item:item["公告时间"], reverse=True)
        result = dict(symbol=code, window=[start,end], matched=len(items), event_day=event_day, cutoff=cutoff.isoformat(),
                      holdings_published=holding_published,
                      source="巨潮资讯 · 公司公告" if name == "stock_disclosures" else "东方财富 · 近期个股新闻",
                      access="回溯查询，按公开日期筛选", obtained_at=datetime.now().astimezone().isoformat(),
                      items=items, gap=None if items else "该渠道未返回窗口内可核验的条目")
        if name == "stock_news":
            dates = sorted(str(d)[:10] for d in rows["发布时间"])
            result.update(returned=len(dates), source_window=[dates[0],dates[-1]] if dates else [])
            if dates and dates[0] > end:
                result["gap"] = "该接口返回的近期新闻全部晚于查询窗口"
                result["status"] = "outside_coverage"
        result.setdefault("status", "found" if items else "no_match")
        return result
    nested_fund = args.pop("fund", None)
    fund = query.get("fund", nested_fund)
    if fund is None:
        fund = args.get("ticker") if args.get("ticker") in funds else funds[0] if len(funds) == 1 else None
    if fund not in funds:
        raise ValueError("请用 fund 指定本次范围中的 ETF")
    database = Path(scope["database"])
    if event_day and name in ("lookup_filing", "lookup_news"):
        from quantumn.data.etf_research import evidence
        from quantumn.data.etf_research_facts import lookup
        start = max(scope.get("start") or "0001-01-01", (cutoff.date()-timedelta(days=14)).isoformat())
        dated = evidence(database.parent.parent, fund, start, cutoff)
        data = lookup(dated, name.removeprefix("lookup_"), args["query"])
        if isinstance(data, dict) and "holdings" in data:
            if cutoff.time() >= time(9,25):
                add_opening_gaps(data["holdings"], event_day)
            data["opening_basis"] = "本地 Qlib 复权开盘/前收；缺行情留空。权重为已披露权重。"
        if name == "lookup_filing":
            present = data.get("holdings") if isinstance(data,dict) else data
        else:
            present = data.get("events") or data.get("candidates") or data.get("candidate_news")
        return dict(tool=name, fund=fund, cutoff=cutoff.isoformat(), event_day=event_day,
                    status="found" if present else "no_match", access="按事件日竞价时点回建", result=data)
    bundle, rid = archived_bundle(database, fund, cutoff)
    def reconstruct():
        from quantumn.data.etf_research import evidence
        from quantumn.data.etf_market_context import archived_market_context
        from quantumn.data.etf_research_facts import facts
        start = scope.get("start") or (cutoff.date() - timedelta(days=90)).isoformat()
        root = Path(__file__).resolve().parents[1]
        bundle = evidence(database.parent.parent, fund, start, cutoff)
        bundle["market_context"] = archived_market_context(database.parent.parent, root / "configs/research.toml",
                                                         start, cutoff.date().isoformat())
        bundle["verified_facts"] = facts(bundle)
        return bundle
    if bundle is None:
        bundle = reconstruct()
    elif (bundle["as_of"][:10] != cutoff.date().isoformat() or
          (scope.get("start") and bundle.get("start") != scope["start"])):
        # A report from an earlier close cannot supply today's quote or define the query window.
        archived = bundle
        bundle, rid = reconstruct(), None
        seen = {(r["title"], r["published"]) for r in bundle["news"]}
        for row in archived.get("news", []):
            key = row["title"], row["published"]
            if key not in seen and bundle["start"] <= timestamp(row["published"]).astimezone(cutoff.tzinfo).date().isoformat():
                bundle["news"].append(row)
                seen.add(key)
    live = scope["live"]
    bundle["online_enabled"] = live
    if not live:
        os.environ.pop("ETF_SECTOR_CACHE", None)
    else:
        os.environ["ETF_SECTOR_CACHE"] = str(database.parent / "market_sources.sqlite3")
    data = ResearchTools(bundle).invoke("joint_research", name, args)
    if name == "get_market_breadth" and "lookback_days" in args:
        from quantumn.data.etf_market_context import archived_breadth_series, BREADTH_BASIS
        start = scope.get("start") or bundle["start"]
        source, series = archived_breadth_series(database.parent.parent, start, cutoff.date().isoformat(),
            config=Path(__file__).resolve().parents[1] / "configs/research.toml", limit=args["lookback_days"])
        return dict(tool=name, fund=fund, cutoff=scope["cutoff"], obtained_at=datetime.now().astimezone().isoformat(),
                    access="按交易日回建广度序列，非当时实取", result=dict(data, daily=series[-args["lookback_days"]:],
                    daily_source=source, daily_basis=BREADTH_BASIS,
                    daily_window=[start, cutoff.date().isoformat()]))
    if name == "get_sector_daily_tool" and not live and cutoff.hour >= 15 and isinstance(data, dict) and data.get("gap"):
        from quantumn.data.etf_market_context import sector_context
        history = sector_context(dict(bundle, online_enabled=True), args["sector_name"],
                                 args.get("lookback_days", 20), database.parent / "market_sources.sqlite3")
        return dict(tool=name, fund=fund, cutoff=scope["cutoff"], obtained_at=datetime.now().astimezone().isoformat(),
                    access="按行业行情日期回溯，非当时实取", result=history)
    if (name == "get_research_feed" and not live and isinstance(data, dict) and data.get("gap")
            and cutoff.hour >= 15):
        # These feeds apply the publication/trading cutoff inside supplement(). Record a
        # later retrieval separately from evidence actually held at the historical cutoff.
        from quantumn.data.etf_research_feeds import feed_result
        historical = reconstruct() if rid else bundle
        data = feed_result(dict(historical, online_enabled=True), args)
        return dict(tool=name, fund=fund, cutoff=scope["cutoff"], obtained_at=datetime.now().astimezone().isoformat(),
                    access="按公开日期在线回溯，非当时实取", result=data)
    return dict(tool=name, fund=fund, report_id=rid, as_of=bundle["as_of"], cutoff=scope["cutoff"],
                access="在线补查及归档" if live else "截止前的归档" if rid else "按公开日期回建，非当时实取", result=data)


if __name__ == "__main__":
    with redirect_stdout(sys.stderr):
        try:
            result = dispatch(json.load(sys.stdin), Path(sys.argv[1]).resolve())
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            result = {"status":"failed", "gap": "ETF 工具参数或证据无效", "detail": str(exc)[:350]}
        except requests.RequestException as exc:
            result = {"status":"failed", "gap":"行情或资讯渠道请求失败", "error":type(exc).__name__}
    print(json.dumps(result, ensure_ascii=False, default=str))
