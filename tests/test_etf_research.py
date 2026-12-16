import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
FORK = Path(os.getenv("TRADINGAGENTS_CN_ROOT", ROOT / "engines/trading"))


class ModelEndpoint(BaseHTTPRequestHandler):
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append(request["messages"])
        self.server.options.append((request["max_tokens"], request.get("thinking")))
        view = {"direction": "weaker", "hypothesis": "lag", "evidence": "dated close", "invalidation": "change"}
        answer = {"choices": [{"message": {"content": "fixture report\n**ETF_VIEW** " + json.dumps(view)}, "finish_reason": "stop"}]}
        tools = [t["function"]["name"] for t in request.get("tools", [])]
        completed = [json.loads(m["content"]) for m in request["messages"] if m["role"] == "tool"]
        requests = []
        if getattr(self.server, "exercise_tools", False) and tools:
            date_args = {"ticker": "588170", "curr_date": "2025-11-03"}
            if not completed:
                for name, query in (("lookup_news", "released"), ("lookup_market", ""), ("lookup_filing", "688001")):
                    if name in tools:
                        requests.append((name, {"query": query}))
                if "get_income_analysis" in tools:
                    requests.append(("get_income_analysis", {"ticker": "688001"}))
                    requests.append(("get_cashflow_analysis", {"ticker": "588170"}))
                if "get_etf_fundamentals" in tools:
                    requests.append(("get_etf_fundamentals", date_args))
                if "get_technical_indicators" in tools:
                    requests.append(("get_technical_indicators", {"ticker": "588170", "indicators": "close_5_sma"}))
                if "lookup_news" in tools:
                    requests.append(("get_stock_news_headlines_unified", date_args))
            elif "lookup_news" in tools and len(completed) == 2:
                import re
                match = re.search(r"news_id: ([\w-]+)", completed[-1]["result"])
                if match:
                    requests.append(("get_stock_news_details_unified", dict(date_args, news_ids=match[1])))
        if requests:
            answer["choices"] = [{"finish_reason": "tool_calls", "message": {"content": None, "tool_calls": [
                {"type": "function", "id": f"call{len(completed)}_{i}",
                 "function": {"name": name, "arguments": json.dumps(args)}} for i, (name, args) in enumerate(requests)]}}]
        elif self.server.exercise_leak and (request["messages"][-1]["role"] == "tool" or
                (self.server.repeat_leak and "工具阶段已经结束" in request["messages"][0]["content"])):
            answer["choices"][0]["message"] = {"content": "<｜｜DSML｜｜ calls>\n</｜｜DSML｜｜ calls>"}
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        if hasattr(self.server, "analyst_answer"):
            answer["choices"][0]["message"]["content"] = self.server.analyst_answer
        self.wfile.write(json.dumps(answer).encode())

    def log_message(self, *args):
        pass


class LocalETFResearch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.outputs = Path(tmp.name)
        sessions = self.outputs / "etf_forward_v1/sessions"
        sessions.mkdir(parents=True)
        for day in ("2025-11-03", "2025-11-04"):
            quotes = {s: {"close": 2, "amount_cny": 9_318_852_201, "prior_close": 1.99}
                      for s in ("588170", "588060", "515050")}
            record = {"recorded_at": day + "T15:05:00+08:00", "quotes": quotes,
                      "sources": {s: {"tencent_url": "fixture"} for s in quotes}}
            (sessions / (day + ".json")).write_text(json.dumps(record))
        events = self.outputs / "etf_policy_events"
        events.mkdir()
        (events / "timeline.csv").write_text(
            "event,published,shanghai,source\nreleased,2025-11-03T09:00:00+08:00,2025-11-03,test\n"
            "future,2025-11-03T22:00:00-05:00,2025-11-04,test\n")
        funds = self.outputs / "01a0d206-1797-72e3-a158-b2dea8197a7e/etf_three_way_20261117"
        funds.mkdir(parents=True)
        def holding(published, stock):
            return {"etf": "588170", "period_end": "2025-09-30", "published_date": published,
                    "holdings": [{"stock": stock, "name": stock}]}
        (funds / "fund_holdings.json").write_text(json.dumps([
            holding("2025-10-30", "688001"), holding("2025-11-03", "688002")]))
        (funds / "company_facts.json").write_text(json.dumps({"reports": [
            {"code": "688001", "period_end": "2025-09-30", "published_date": d, "report_url": d, "facts": {}}
            for d in ("2025-10-31", "2025-11-04")]}))

    def invoke(self, mode, env=None, day="2025-11-03"):
        return subprocess.run([sys.executable, str(ROOT / "scripts/research_etf.py"), "588170",
                               "--mode", mode, "--date", day, "--outputs", str(self.outputs), "--fork", str(FORK)],
                              env=dict(os.environ, PYTHONUTF8="1", **(env or {})), capture_output=True, encoding="utf8")

    def test_point_in_time(self):
        run = self.invoke("evidence")
        self.assertEqual(run.returncode, 0, run.stderr)
        with closing(sqlite3.connect(self.outputs / "etf_research/reports.sqlite3")) as db:
            bundle = json.loads(db.execute("SELECT evidence FROM etf_research").fetchone()[0])
        self.assertEqual([q["date"] for q in bundle["prices"]], ["2025-11-03"])
        self.assertEqual(bundle["verified_facts"]["turnover_yi_cny"], {"2025-11-03": 93.19})
        self.assertEqual([r["title"] for r in bundle["news"]], ["released"])
        self.assertEqual(bundle["disclosed_holdings"]["holdings"][0]["stock"], "688001")
        self.assertEqual([r["report_url"] for r in bundle["financials"]], ["2025-10-31"])

    def test_event_publication_stages_and_contradictions(self):
        from datetime import datetime
        sys.path.insert(0, str(ROOT / "src"))
        self.addCleanup(sys.path.pop, 0)
        from quantumn.data.etf_attribution import attribution_events, attribution_conflicts
        def events(day, start="2026-10-22"):
            return attribution_events(self.outputs, "588170", start, datetime.fromisoformat(day + "+08:00"))
        early = events("2026-11-16T16:23")
        self.assertFalse(any(e["category"] == "产业政策" for e in early))
        known = events("2026-11-16T16:24")
        self.assertEqual(known[-1]["session"], "2026-11-17")
        recent = events("2026-11-19T15:00", "2026-11-19")
        self.assertEqual([e["stage"] for e in recent], ["官方公开", "媒体解读", "盘中报道"])
        self.assertTrue(recent[0]["prior_context"])
        archive = self.outputs / "etf_fomc"
        archive.mkdir()
        (archive / "cpi_yields.csv").write_text(
            "etf,us_date,month,announced_cn,decision,actual_pct,actual_source,etf_pct\n"
            "588170,2026-11-10,2026-10,2026-11-10T21:30:00+08:00,2026-11-11,0.4,source,98765\n")
        self.assertFalse(any(e["category"] == "美国通胀" for e in events("2026-11-10T21:29")))
        cpi = events("2026-11-10T21:30")[-1]
        self.assertEqual(cpi["session"], "2026-11-11")
        self.assertNotIn("98765", str(cpi))
        b = {"verified_facts": {"attribution": {"as_of_day": "2026-11-19", "close_returns_pct": {"515050": -.66}}}}
        self.assertEqual(len(attribution_conflicts("当日588060、515050等同类/相关ETF亦收红。增持只能来自持续净申购。", b)), 2)
        self.assertFalse(attribution_conflicts("11月18日515050收红。增持无法证明持续净申购。", b))
        self.assertTrue(attribution_conflicts("只能说明该ETF份额在此期间有净申购，但不能证明某几日连续净申购。", b))

    def test_strategy_comparison_excludes_replays_and_late_reports(self):
        import runpy
        compare = runpy.run_path(str(ROOT / "scripts/compare_etf_views.py"))["compare"]
        day = "2025-11-03"
        session = self.outputs / "etf_forward_v1/sessions" / f"{day}.json"
        session.write_text(json.dumps(dict(recorded_at=day+"T18:00:00+08:00", codes=["588170"],
            accounts={"daily": {"plan": dict(signal_date=day, execute_on="2025-11-04", state={"588170": 1},
                                             target_weight=[.1])}})))
        dest = self.outputs / "etf_research"
        dest.mkdir()
        with closing(sqlite3.connect(dest / "reports.sqlite3")) as db, db:
            db.execute("create table etf_research (id,ticker,as_of,created_at,mode,evidence)")
            db.execute("create table etf_views (run_id,forward,role,contract,outcome)")
            for rid, hour, forward in (("timely", "17", 1), ("late", "19", 1), ("replay", "16", 0)):
                db.execute("insert into etf_research values(?,?,?,?,?,?)", (rid, "588170", day+"T15:00:00+08:00", day+"T"+hour+":00:00+08:00", "daily", "{}"))
                db.execute("insert into etf_views values(?,?,?,?,?)", (rid, forward, "bear", '{"view":{"direction":"weaker"}}', None))
        report = compare(self.outputs, day)
        self.assertIn("timely", report)
        self.assertNotIn("late", report)
        self.assertNotIn("replay", report)
        # A recreated ledger can show later research only in the explicitly retrospective report.
        replica = self.outputs / "etf_rebuilt/plans" / session.name
        replica.parent.mkdir(parents=True)
        restored = json.loads(session.read_text())
        restored["generated_at"] = restored.pop("recorded_at")
        replica.write_text(json.dumps(restored))
        self.assertEqual(compare(self.outputs, day), report)
        session.unlink()
        retrospective = compare(self.outputs, day)
        self.assertIn("历史重建", retrospective)
        self.assertIn("late", retrospective)
        self.assertNotIn("决策时已留档的事件", retrospective)
        restored["recorded_at"] = restored.pop("generated_at")
        session.write_text(json.dumps(restored))
        # An on-time source-only run for a different ETF must be visible without inventing a model view.
        record = json.loads(session.read_text())
        record["codes"].append("515050")
        plan = record["accounts"]["daily"]["plan"]
        plan["target_weight"].append(.1)
        plan["state"]["515050"] = 0
        session.write_text(json.dumps(record))
        observed = day + "T17:05:00+08:00"
        item = dict(published=day+"T16:00:00+08:00", obtained_by=observed, title="样本订单",
                    status="已登记事实", source="https://example.com/order", named_holdings=[])
        capture = {"event_capture": {"entries": [item], "feeds": ["eastmoney"]}}
        with closing(sqlite3.connect(dest / "reports.sqlite3")) as db, db:
            db.execute("insert into etf_research values(?,?,?,?,?,?)",
                       ("source-only", "515050", observed, observed, "evidence", json.dumps(capture)))
        compared = compare(self.outputs, day)
        self.assertIn("仅数据检查，已登记新事实", compared)
        self.assertIn("样本订单", compared)

    def test_event_capture_respects_publication_and_observation(self):
        from datetime import datetime
        from quantumn.reporting.etf_event_log import decision_events, event_log
        early = "2025-11-03T15:00:00+08:00"
        freeze = "2025-11-03T16:00:00+08:00"
        late = "2025-11-03T16:01:00+08:00"
        source = {"title": "某设备公司新增订单", "published": early, "source": "source",
                  "family": "order", "stage": "公开"}
        bundle = {"as_of": freeze, "attribution_events": [source], "news": [
            dict(title=source["title"], published=early, url="source"),
            dict(title="盘前不可能知道", published=late, url="future"),
            dict(title="后来才取得", published=early, url="delayed", obtained_at=late)]}
        entries = event_log(bundle, early, freeze)
        eligible = decision_events(entries, datetime.fromisoformat(early).replace(hour=0), datetime.fromisoformat(freeze))
        self.assertEqual([r["status"] for r in eligible], ["已登记事实", "重复记录"])
        self.assertNotIn("future", {e["source"] for e in entries})

    def test_product_cache_and_dated_agent_lookup(self):
        sys.path.insert(0, str(ROOT / "src"))
        self.addCleanup(sys.path.pop, 0)
        from quantumn.data.etf_products import build_products
        from quantumn.data.etf_research import ARCHIVE
        from quantumn.data.etf_research_facts import lookup
        funds = self.outputs / ARCHIVE / "etf_three_way_20261117"
        source = funds / "fund_sources"
        source.mkdir()
        record = dict(etf="588170", period_end="2025-09-30", published_date="2025-11-03",
                      file="quarter.txt", report_url="https://example.com/quarter")
        (funds / "fund_manifest.json").write_text(json.dumps([record]))
        raw = ("基金主代码 588170  2025年9月30日\n期末基金资产净值 41,945,582,781.19\n"
               "报告期期初基金份额总额 50.00\n报告期期间基金总申购份额 20.00\n"
               "报告期期间基金总赎回份额 10.00\n报告期期间基金拆分变动份额（份额减少\n"
               "以“-”填列） 40.00\n报告期期末基金份额总额 100.00\n")
        source_file = source / record["file"]
        source_file.write_text(raw, encoding="utf8")
        cache, count = build_products(funds)
        self.assertEqual(count, 1)
        original = cache.read_bytes()
        source_file.write_text(raw.replace("100.00", "99.00"), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "未对平"):
            build_products(funds)
        self.assertEqual(cache.read_bytes(), original)
        for day, available in (("2025-11-03", False), ("2025-11-04", True)):
            run = self.invoke("evidence", day=day)
            self.assertEqual(run.returncode, 0, run.stderr)
            exported, = self.outputs.glob(f"etf_research/reports/{day}_*/完整记录.json")
            bundle = json.loads(exported.read_text(encoding="utf8"))["evidence"]
            self.assertEqual(bool(bundle["fund_products"]), available)
            self.assertEqual("基金季度产品资料\n" in exported.with_name("报告.md").read_text(encoding="utf8")
                             and "419.46 亿元" in exported.with_name("报告.md").read_text(encoding="utf8"), available)
            item = lookup(bundle, "market", "2025-09-30 季报")["quarterly_product"]
            self.assertEqual(bool(item), available)
        self.assertEqual(item["split_change"], "40.00")
        self.assertEqual(item["total_share_change"], "50.00")
        self.assertEqual(item["net_subscriptions"], "10.00")
        self.assertIsNone(item["sources"]["split_change"]["pdf_page"])
        self.assertIsNone(lookup(bundle, "market", "2025-11-03 份额")["quarterly_product"])
        self.assertIn("gap", lookup(bundle, "market", "2025-11-05 份额"))
        self.assertEqual(lookup(bundle, "market", "2025-11-04 每日份额")["fund_share"], [])
        mixed = lookup(bundle, "market", "2025-11-04 收盘和份额")
        self.assertEqual(mixed["etf_close"], 2)
        self.assertEqual(mixed["quarterly_product"], item)

    def test_market_fallback_on_http_error_or_missing_session(self):
        import requests
        sys.path.insert(0, str(ROOT / "src"))
        self.addCleanup(sys.path.pop, 0)
        from quantumn.data.etf_research_feeds import supplement

        def history(symbol, start, day, provider):
            if provider == "tencent" and symbol == "sh588170":
                response = requests.Response()
                response.status_code = 503
                raise requests.HTTPError(response=response)
            if provider == "tencent" and symbol == "sh588060":
                return [{"date": start, "close": 1.0}]
            return [{"date": start, "close": 1.0}, {"date": day, "close": 2.0}]

        bundle = dict(ticker="588170", as_of="2026-11-19T23:59:59+08:00", start="2026-11-18",
                      prices=[{"date": "2026-11-18", "close": 1.0}], news=[], gaps=[], disclosed_holdings=None)
        with patch("quantumn.data.etf_research_feeds.market_history", side_effect=history):
            supplement(bundle, ["tencent"])
        self.assertIn("HTTP 503", bundle["gaps"][0])
        self.assertEqual(bundle["market_coverage"]["sh588170"]["missing_dates"], [])
        self.assertEqual(bundle["market_coverage"]["sh588060"]["provider_rows"], {"tencent": 1, "eastmoney": 2})
        self.assertEqual(bundle["market_coverage"]["sh000300"]["provider_rows"], {"tencent": 2})

    def test_market_context_sources_and_offline_sector_cache(self):
        sys.path.insert(0, str(ROOT / "src"))
        self.addCleanup(sys.path.pop, 0)
        from quantumn.data.etf_market_context import breadth_context, index_context, sector_context
        from quantumn.data.etf_market_context import public_sector_rows
        import pandas as pd

        day = "2026-11-19"
        b = dict(start="2026-11-01", as_of=day + "T17:00:00+08:00", online_enabled=False,
                 online={"tencent/sh000300": [{"date": day, "close": 4000}, {"date": "2026-11-20", "close": 4100}]},
                 market_context={"indexes": {"sh000300": {"source": "Qlib", "rows": [{"date": "2026-11-16", "close": 4}]},
                                             "sh000905": {"source": "Qlib", "rows": [{"date": "2026-11-16", "close": 6}]}},
                                 "breadth": {"date": "2026-11-16", "above": 128, "valid": 300, "percent": 42.6667}})
        with patch("quantumn.data.etf_market_context.market_history", side_effect=AssertionError("offline")):
            raw, relative = index_context(b, 20)["indexes"]
        self.assertEqual((raw["latest_date"], raw["close"], raw["observations"]), (day, 4000, 1))
        self.assertNotIn("close", relative)
        self.assertEqual(relative["status"], "仅有较早数据")
        self.assertEqual(breadth_context(b)["latest_date"], "2026-11-16")
        self.assertIn("不代表全A", breadth_context(b)["limitation"])
        b["as_of"] = "2026-11-13T17:00:00+08:00"
        self.assertIn("gap", breadth_context(b))
        b["as_of"] = day + "T17:00:00+08:00"

        cache = self.outputs / "market_sources.sqlite3"
        with patch("quantumn.data.etf_market_context.public_sector_rows", return_value=[
            dict(date=day, open=8, high=10, low=7, close=9)]) as provider:
            live = sector_context(dict(b, online_enabled=True), "半导体", 20, cache)
            cached = sector_context(b, "半导体", 20, cache)
            absent = sector_context(b, "通信设备", 20, cache)
            earlier = sector_context(dict(b, as_of="2026-11-18T17:00:00+08:00"), "半导体", 20, cache)
        provider.assert_called_once()
        self.assertEqual(live["daily"], cached["daily"])
        self.assertIn("缓存", cached["source"])
        self.assertIn("gap", absent)
        self.assertIn("gap", earlier)
        with patch.dict(sys.modules, akshare=unittest.mock.Mock(stock_board_industry_index_ths=lambda **kw:
                pd.DataFrame([[day, 8, 10, 7, 9], ["2026-11-20", 8, 10, 7, 9]],
                             columns=["日期", "开盘价", "最高价", "最低价", "收盘价"]))):
            self.assertEqual([r["date"] for r in public_sector_rows("半导体", b["start"], day)], [day])

    def test_console_menu_exports_evidence_and_reopens_history(self):
        cmd = [sys.executable, str(ROOT / "scripts/research_etf.py"), "--outputs", str(self.outputs)]
        # Invalid mode, date and source combinations should prompt again.
        answers = "9\n3\n588170\nwrong\n2025-11-03\n\n1,2\n1\n"
        run = subprocess.run(cmd, input=answers, capture_output=True, encoding="utf8",
                             env=dict(os.environ, PYTHONUTF8="1"))
        self.assertEqual(run.returncode, 0, run.stderr)
        report, = self.outputs.glob("etf_research/reports/*/报告.md")
        data = report.with_name("完整记录.json")
        record = json.loads(data.read_text("utf-8"))
        self.assertEqual(record["mode"], "evidence")
        self.assertEqual(record["evidence"]["news"][0]["title"], "released")
        self.assertIn(str(report), run.stdout)
        original = report.read_bytes()
        report.unlink()
        history = subprocess.run(cmd, input="4\n1\n1\n", capture_output=True, encoding="utf8",
                                 env=dict(os.environ, PYTHONUTF8="1"))
        self.assertEqual(history.returncode, 0, history.stderr)
        self.assertEqual(report.read_bytes(), original)

    def test_selected_fork_env_loaded_before_validation_and_inherited(self):
        fork = self.outputs / "fork"
        (fork / "cli").mkdir(parents=True)
        (fork / ".env").write_text(
            'ETF_LLM_BASE_URL="http://localhost/v1"\nETF_LLM_MODEL=file-model\n'
            "ETF_LLM_MAX_TOKENS=8192\nETF_LLM_THINKING=disabled\n"
            "ETF_LLM_API_KEY='test-${literal}'\nTUSHARE_TOKEN=test-token\n", encoding="utf-8-sig")
        (fork / "cli/local_etf_research.py").write_text(
            "import json, os, sys\n"
            "json.load(sys.stdin)\n"
            "assert os.environ['ETF_LLM_BASE_URL'] == 'http://localhost/v1'\n"
            "assert os.environ['ETF_LLM_MODEL'] == 'shell-model'\n"
            "assert os.environ['ETF_LLM_MAX_TOKENS'] == '8192'\n"
            "assert os.environ['ETF_LLM_THINKING'] == 'disabled'\n"
            "assert os.environ['ETF_LLM_API_KEY'] == 'test-${literal}'\n"
            "assert os.environ['TUSHARE_TOKEN'] == 'test-token'\n"
            "print(json.dumps({'trader_v2':'ok','risk_manager_v2':'ok'}))\n")
        env = {k: v for k, v in os.environ.items() if not k.startswith("ETF_LLM_") and k != "TUSHARE_TOKEN"}
        env.update(ETF_LLM_MODEL="shell-model", PYTHONUTF8="1")
        run = subprocess.run([sys.executable, str(ROOT / "scripts/research_etf.py"), "588170",
                              "--mode", "daily", "--date", "2025-11-03", "--outputs", str(self.outputs),
                              "--fork", str(fork)], env=env, capture_output=True, encoding="utf8")
        self.assertEqual(run.returncode, 0, run.stderr)

    @unittest.skipUnless((FORK / "cli/local_etf_research.py").is_file(), "requires local TradingAgents-CN fork")
    def test_fork_workflows_and_missing_session(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), ModelEndpoint)
        server.calls = []
        server.options = []
        server.exercise_leak = server.repeat_leak = False
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        env = {"ETF_LLM_MODEL": "fixture", "ETF_LLM_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1",
               "ETF_LLM_API_KEY": "", "ETF_LLM_MAX_TOKENS": "8192", "ETF_LLM_THINKING": "disabled"}
        for mode, count in [("daily", 7), ("deep", 15)]:
            with self.subTest(mode=mode):
                server.calls.clear()
                run = self.invoke(mode, env)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(len(server.calls), count)
                self.assertTrue(all(o == (8192, {"type": "disabled"}) for o in server.options))
                self.assertIn("fixture report", server.calls[-1][1]["content"])
                with closing(sqlite3.connect(self.outputs / "etf_research/reports.sqlite3")) as db:
                    reports = json.loads(db.execute("SELECT reports FROM etf_research WHERE mode=?", (mode,)).fetchone()[0])
                    evidence = json.loads(db.execute("SELECT evidence FROM etf_research WHERE mode=?", (mode,)).fetchone()[0])
                from quantumn.model_gateway import usage_report
                calls = usage_report(self.outputs / "telemetry/calls.sqlite3", evidence["trace_id"])["calls"]
                self.assertEqual(len(calls), count)
                self.assertEqual({c["role"] for c in calls}, set(reports))
                self.assertEqual("bear" in reports, mode == "deep")
                self.assertEqual(len(reports), count)
                exported, = self.outputs.glob(f"etf_research/reports/*_{mode}_*/完整记录.json")
                self.assertEqual(json.loads(exported.read_text("utf-8"))["reports"], reports)
                self.assertIn("最终风险意见", exported.with_name("报告.md").read_text("utf-8"))
        server.calls.clear()
        self.assertNotEqual(self.invoke("daily", env, day="2025-11-05").returncode, 0)
        self.assertEqual(server.calls, [])
        server.exercise_tools = True
        server.exercise_leak = True
        run = subprocess.run([sys.executable, str(ROOT / "scripts/research_etf.py"), "588170", "--mode", "deep",
                              "--date", "2025-11-03", "--debate-rounds", "2", "--risk-rounds", "2",
                              "--outputs", str(self.outputs), "--fork", str(FORK)], capture_output=True, encoding="utf8",
                             env=dict(os.environ, PYTHONUTF8="1", **env))
        self.assertEqual(run.returncode, 0, run.stderr)
        with closing(sqlite3.connect(self.outputs / "etf_research/reports.sqlite3")) as db:
            bundle = json.loads(db.execute("SELECT evidence FROM etf_research ORDER BY rowid DESC LIMIT 1").fetchone()[0])
        audit = bundle["research_audit"]
        self.assertIn("news_analyst_v2",audit["coverage_warnings"])
        self.assertTrue(any("美国利率" in gap for gap in bundle["gaps"]))
        self.assertEqual([x["role"] for x in audit["debate"]], ["bull", "bear"] * 2)
        self.assertEqual([x["role"] for x in audit["risk_debate"]], ["risky", "safe_analyst_v2", "neutral"] * 2)
        self.assertEqual(audit["graph"], "TradingAgents-CN")
        tools = {r["name"]: r for r in audit["tools"].values()}
        self.assertEqual({n for n in tools if n.startswith("lookup_")}, {"lookup_market", "lookup_news", "lookup_filing"})
        self.assertIn("ETF 基本面分析数据", tools["get_etf_fundamentals"]["result"])
        self.assertIn("close_5_sma", tools["get_technical_indicators"]["result"]["requested"])
        self.assertIn("利润表分析", tools["get_income_analysis"]["result"])
        self.assertIn("持仓", tools["get_cashflow_analysis"]["result"]["gap"])
        self.assertIn({"role": "etf_analyst_v2", "trigger": "preflight"}, tools["get_etf_fundamentals"]["uses"])
        self.assertIn({"role": "etf_analyst_v2", "trigger": "model"}, tools["get_etf_fundamentals"]["uses"])
        self.assertIn("indexes", tools["get_index_data"]["result"])
        self.assertIn("basis", tools["get_market_breadth"]["result"])
        self.assertIn("gap", tools["get_sector_daily_tool"]["result"])
        detail = tools["get_stock_news_details_unified"]
        self.assertEqual(detail["origin"], "TradingAgents-CN")
        self.assertIn("released", detail["result"])
        self.assertNotIn("future", detail["result"])
        self.assertTrue(any("补查工具记录" in m[1]["content"] and "E-" in m[1]["content"] for m in server.calls))
        self.assertTrue(any(any(x["role"] == "tool" for x in m) for m in server.calls))
        self.assertTrue(any("已完成的补查结果" in m[-1]["content"] and "E-" in m[-1]["content"]
                            for m in server.calls if m[-1]["role"] == "user"))
        self.assertEqual(audit["views"]["bear"]["direction"], "weaker")
        server.repeat_leak = True
        failed = self.invoke("daily", env)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("缺少角色正文", failed.stderr)

    def test_financial_totals_by_period_and_coverage(self):
        sys.path.insert(0, str(ROOT / "src"))
        self.addCleanup(sys.path.pop, 0)
        from quantumn.data.etf_research_facts import financial_groups, contradicts_financial_totals
        stocks = [{"stock": "A", "weight_pct": 11.1}, {"stock": "B", "weight_pct": 6.6}]
        def filing(code, period, value, day):
            return dict(code=code, period_end=period, published_date=day,
                        figures={"net_profit": {"current_cny": value}, "operating_cash_flow": {"current_cny": None}})
        rows = [filing("A", "Q3", 1, "10-25"), filing("A", "Q3", -1, "10-30"),
                filing("B", "Q3", -2, "10-28"), filing("B", "Q2", 2, "08-01")]
        groups = financial_groups(stocks, rows)
        self.assertEqual(groups["Q3"], {"net_profit": {"covered": 2, "negative_codes": ["A", "B"],
                                                        "negative_weight_pct": 17.7}})
        self.assertEqual(groups["Q2"]["net_profit"]["negative_codes"], [])
        verified = {"financial_groups": {"Q3": groups["Q3"]}}
        self.assertTrue(contradicts_financial_totals("前十大中2家亏损（合计权重约19.2%）", verified))
        self.assertFalse(contradicts_financial_totals("前十大中2家亏损（合计权重约18%）", verified))

    def test_due_review_retry_and_as_of_memory(self):
        sys.path.insert(0, str(ROOT / "src"))
        self.addCleanup(sys.path.pop, 0)
        from quantumn.reporting.etf_review import freeze_views, review_due, stored_reviews
        db_path = self.outputs / "review.sqlite3"
        days = ["2025-11-04", "2025-11-05", "2025-11-06", "2025-11-07", "2025-11-10"]
        window = {"origin": "2025-11-03", "due": days[-1], "sessions": days, "start_price": 1.0,
                  "start_index": 100, "benchmark": "950125"}
        views = {"bull": {"direction": "stronger"}, "bear": {"direction": "weaker"}}
        bundle = dict(ticker="588170", review_window=window, research_audit={"views": views})
        bundle["disclosed_holdings"] = {"holdings": [{"stock": "688120"}]}
        bundle["news"] = [{"title": "半导体设备订单增长", "published": "2025-11-03T12:00:00+08:00"}]
        with closing(sqlite3.connect(db_path)) as db, db:
            freeze_views(db, "live", "2025-11-03T17:00:00+08:00", bundle)
            freeze_views(db, "backfill", "2025-11-11T17:00:00+08:00", bundle)
        observations = {"prices": [{"date": d, "close": 1 + i * .01} for i, d in enumerate(days, 1)],
                        "tracking_index": [{"date": d, "close": 100} for d in days], "ticker": "588170"}
        query = dict(ticker="588170", as_of="2025-11-07T23:59:00+08:00", gaps=[])
        reflect = lambda cases: {c["role"]: "review " + c["outcome"]["status"] for c in cases}
        with patch("quantumn.reporting.etf_review.evidence", return_value=observations) as load:
            self.assertEqual(review_due(db_path, query, self.outputs, reflect), [])
            load.assert_not_called()
            query["as_of"] = "2025-11-10T23:59:00+08:00"
            last = observations["prices"].pop()
            review_due(db_path, query, self.outputs, reflect)
            self.assertEqual(stored_reviews(db_path, "live")[0]["outcome"]["status"], "insufficient")
            observations["prices"].append(last)
            self.assertEqual(review_due(db_path, query, self.outputs, reflect), [])
            results = stored_reviews(db_path, "live")
            self.assertEqual([x["outcome"]["status"] for x in results], ["miss", "hit"])
            query["as_of"] = "2099-01-01T12:00:00+08:00"
            load.reset_mock()
            memory = review_due(db_path, query, self.outputs, reflect)
            self.assertEqual([(m["run_id"], m["role"]) for m in sorted(memory,key=lambda m:m["role"])],
                             [("live", "bear"), ("live", "bull")])
            peer = dict(query, ticker="588060", news=bundle["news"])
            self.assertEqual(review_due(db_path, peer, self.outputs), [])
            peer["disclosed_holdings"] = bundle["disclosed_holdings"]
            self.assertEqual({m["role"] for m in review_due(db_path, peer, self.outputs)}, {"bull", "bear"})
            load.assert_not_called()

    def test_fact_coverage_common_dates_and_lagged_nav(self):
        sys.path.insert(0, str(ROOT / "src"))
        self.addCleanup(sys.path.pop, 0)
        from quantumn.data.etf_research_facts import facts, lookup
        days = ["2026-11-17", "2026-11-18", "2026-11-19"]
        b = dict(ticker="588170", as_of=days[-1] + "T23:59:00+08:00", start=days[0],
                 prices=[{"date": d, "close": x} for d,x in zip(days, (0.737, 0.728, 0.714))],
                 financials=[], news=[], online={}, gaps=[], tracking_index=[{"date": days[0], "close": 100}],
                 nav=[{"date": days[0], "unit_nav": 1}], disclosed_holdings={"published_date": "2026-10-27",
                 "holdings": [{"stock": "stock1", "weight_pct": 11.1}, {"stock": "stock2", "weight_pct": 9.3}]})
        missing = facts(b)
        self.assertEqual(missing["coverage"]["tracking_index"]["missing"], days[1:])
        self.assertNotIn("matched", missing)
        with patch("quantumn.data.etf_research_facts.tracking_history",
                   return_value=[{"date": d, "close": 99} for d in days[1:]]), patch(
                "quantumn.data.etf_research_facts.nav_history", return_value=[{"date": days[1], "unit_nav": 1}]), patch(
                "quantumn.data.etf_research_facts.market_history", return_value=[{"date": days[-1], "close": 1}]):
            b["verified_facts"] = facts(b, allow_fill=True)
        f = b["verified_facts"]
        self.assertEqual(f["matched"]["to"], days[-1])
        self.assertEqual(f["coverage"]["nav"], {"latest": days[1], "missing": []})
        self.assertEqual(f["price"]["highest"], [days[0], 0.737])
        self.assertEqual(f["holdings"]["largest_weight_pct"], 11.1)
        self.assertEqual(f["holdings"]["top10_weight_pct"], 20.4)
        self.assertIn("gap", lookup(b, "market", "588170 2026-11-20"))
        self.assertEqual(lookup(b, "market", "588170 2026-11-19")["etf_close"], 0.714)
        self.assertIn("gap", lookup(b, "market", "请核对2026-11-20行情"))
