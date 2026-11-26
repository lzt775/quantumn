"""Run the ETF analyst tools in the Trading interpreter for both proposal agents."""
from contextlib import closing, redirect_stdout
from datetime import datetime, timedelta
import json
import os
import re
from pathlib import Path
import sqlite3
import subprocess
import sys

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
        try:
            return self.call(query)
        except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as exc:
            return {"gap": "ETF 工具调用失败", "error": type(exc).__name__}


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


def dispatch(scope, fork):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    sys.path.insert(0, str(fork))
    from dotenv import load_dotenv
    from cli.etf_graph_tools import ResearchTools
    load_dotenv(fork / ".env", encoding="utf-8-sig")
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
        props = {"symbol":{"type":"string","description":"研究范围中的证券代码，如 SH600519"},
                 "start":{"type":"string","description":"查询起始日 YYYY-MM-DD"},
                 "end":{"type":"string","description":"查询截止日 YYYY-MM-DD"}}
        for name, desc in (("stock_disclosures","按公开日期查巨潮资讯公告标题及原文链接"),
                           ("stock_news","按发布时间查询标的资讯，返回训练窗口内的新闻")):
            catalog[name] = dict(description=desc, arguments={"type":"object","properties":props,"required":["symbol"]})
        if not funds:
            catalog["stock_financials"] = dict(description="查询公司截至指定日已披露的盈利指标（BaoStock）",
                arguments={"type":"object","properties":{"symbol":props["symbol"]},"required":["symbol"]})
        return catalog
    name = query["tool"]
    args = dict(query["arguments"]) if "arguments" in query else {k:v for k,v in query.items() if k not in ("tool","fund")}
    if name in ("stock_disclosures", "stock_news", "stock_financials"):
        symbol = str(args.get("symbol", "")).upper()
        code = re.sub(r"^(?:SH|SZ|BJ)", "", symbol)
        if not re.fullmatch(r"\d{6}", code) or (code not in funds and not any(
                s == symbol or (symbol == code and s[2:] == code) for s in scope["symbols"])):
            raise ValueError("证券不在研究范围内")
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
        import akshare as ak
        end = datetime.fromisoformat(args.get("end", cutoff.date().isoformat())).date().isoformat()
        earliest = scope.get("start") or (cutoff.date() - timedelta(days=90)).isoformat()
        start = args.get("start") or max(earliest, (datetime.fromisoformat(end).date()-timedelta(days=90)).isoformat())
        start = datetime.fromisoformat(start).date().isoformat()
        if not earliest <= start <= end <= cutoff.date().isoformat():
            raise ValueError("资讯查询超出研究窗口")
        def visible(stamp):
            value = str(stamp)
            if len(value) == 10:
                return start <= value <= end and (value < cutoff.date().isoformat() or cutoff.hour == 23 and cutoff.minute == 59)
            try:
                parsed = datetime.fromisoformat(value)
            except ValueError:
                return False
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=cutoff.tzinfo)
            return start <= parsed.date().isoformat() <= end and parsed <= cutoff
        if name == "stock_disclosures":
            rows = ak.stock_zh_a_disclosure_report_cninfo(symbol=code, market="基金" if code in funds else "沪深京",
                start_date=start.replace("-",""), end_date=end.replace("-",""))
            fields = ("代码", "公告标题", "公告时间", "公告链接")
            items = [dict(zip(fields, map(str, row))) for row in rows[list(fields)].itertuples(index=False, name=None)
                     if str(row[0]).zfill(6) == code and visible(row[2])]
        else:
            rows = ak.stock_news_em(symbol=code)
            fields = ("新闻标题","发布时间","文章来源","新闻链接")
            items = [dict(zip(fields, map(str,row))) for row in rows[list(fields)].itertuples(index=False,name=None)
                     if visible(row[1])]
        return dict(symbol=code, access="回溯查询，按公开日期筛选", obtained_at=datetime.now().astimezone().isoformat(),
                    items=items[:30], gap=None if items else "该渠道未返回窗口内可核验的条目")
    nested_fund = args.pop("fund", None)
    fund = query.get("fund", nested_fund)
    if fund is None:
        fund = args.get("ticker") if args.get("ticker") in funds else funds[0] if len(funds) == 1 else None
    if fund not in funds:
        raise ValueError("请用 fund 指定本次范围中的 ETF")
    database = Path(scope["database"])
    bundle, rid = archived_bundle(database, fund, cutoff)
    def reconstruct():
        from quantumn.data.etf_research import evidence
        from quantumn.data.etf_market_context import archived_market_context
        from quantumn.data.etf_research_facts import facts
        start = (cutoff.date() - timedelta(days=90)).isoformat()
        root = Path(__file__).resolve().parents[1]
        bundle = evidence(database.parent.parent, fund, start, cutoff)
        bundle["market_context"] = archived_market_context(database.parent.parent, root / "configs/research.toml",
                                                         start, cutoff.date().isoformat())
        bundle["verified_facts"] = facts(bundle)
        return bundle
    if bundle is None:
        bundle = reconstruct()
    live = scope["live"]
    bundle["online_enabled"] = live
    if not live:
        os.environ.pop("ETF_SECTOR_CACHE", None)
    else:
        os.environ["ETF_SECTOR_CACHE"] = str(database.parent / "market_sources.sqlite3")
    data = ResearchTools(bundle).invoke("joint_research", name, args)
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
            result = {"gap": "ETF 工具参数或证据无效", "detail": str(exc)[:350]}
    print(json.dumps(result, ensure_ascii=False, default=str))
