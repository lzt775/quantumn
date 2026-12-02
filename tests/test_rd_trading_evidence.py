from datetime import datetime
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from scripts.rd_trading_evidence import refresh_snapshot, snapshot
from scripts.rd_etf_tools import archived_bundle
from scripts.rd_etf_tools import decision_cutoff
from scripts.rd_proposal_tools import collect_evidence, parse_plan, planner_prompt, query_tools, tool_catalog


class TradingEvidenceTest(unittest.TestCase):
    def test_news_detail_uses_the_same_headline_receipt_and_honours_model_selection(self):
        from quantumn.research_followups import evidence_link, next_lead
        titles = "get_stock_news_headlines_unified"
        details = "get_stock_news_details_unified"
        args = dict(ticker="588060", curr_date="2025-04-21")
        parent = dict(tool=titles, arguments=args)
        text = "- [news_id: first] **披露**\n  - 明细建议: 建议查看（披露）\n- [news_id: other] **另一条**\n"
        history = [dict(request=parent, result={"result":text})]
        selected = dict(tool=details, arguments=dict(args, news_ids="other"))
        self.assertEqual(evidence_link(history, selected)["parent"], parent)
        for wrong in (dict(args, news_ids="unknown"), dict(args, curr_date="2025-04-22", news_ids="other"),
                      dict(args, fund="515050", news_ids="other")):
            with self.subTest(wrong=wrong):
                self.assertIsNone(evidence_link(history, dict(tool=details, arguments=wrong)))
        history.append(dict(request=selected, result={"result":"已展开"}))
        self.assertIsNone(next_lead(history, [details], args["ticker"], "news_analyst_v2"))

    def test_planner_bounds_both_histories_and_keeps_dated_examples(self):
        dates = {"2026-02-03": {"after_pct": 1.67}, "2026-03-10": {"after_pct": -0.41}}
        sample = dict(request=dict(tool="auction_segments"), evidence_id="E-summary",
                      result=dict(summary=dict(matched_examples=dates), padding="x" * 3000))
        rows = [dict(request=dict(tool="stock_news", arguments=dict(symbol=str(i))),
                     result=dict(source="news", items=[dict(news_id=i, title="x"*80)] * 20))
                for i in range(100)]
        context = dict(observations=[sample, *rows], prior_tool_results=rows, train=["a", "b"],
                       tools={"auction_segments": {}}, question="test", trading_team={"reports":"x"*80000})
        for limit in (22000, 13000):
            prompt = planner_prompt(context, limit)
            self.assertLessEqual(len(prompt), limit)
            data = json.loads(prompt)
            self.assertEqual(data["available_entries"], dict(observations=101, prior_tool_results=100))
            self.assertEqual(data["tools"], context["tools"])
            self.assertTrue(data["prior_tool_results"])
            saved = next(r for r in data["observations"] if r.get("evidence_id") == "E-summary")
            self.assertEqual(saved["result"]["matched_examples"], dates)
        self.assertEqual(len(context["observations"]), 101)

    def test_company_range_uses_auction_cutoff_only_in_auction_research(self):
        access = Mock(catalog={"stock_news": {}})
        req = dict(tool="stock_news", arguments=dict(symbol="688012", end="2026-02-03"))
        for auction in (True, False):
            catalog = dict(access.catalog)
            if auction:
                catalog["auction_segments"] = {}
            entry, = query_tools([req], catalog, provider=None, python=None, database=None,
                                 tickers=("588170",), etf_tools=access)
            sent = access.lookup.call_args.args[0]
            self.assertEqual(entry["request"], sent)
            self.assertEqual(sent["arguments"].get("event_day"), "2026-02-03" if auction else None)
        self.assertNotIn("event_day", req["arguments"])

    def test_explicit_day_and_issuer_denials_are_checked_against_receipts(self):
        from quantumn.research_followups import contradicted_lookups, event_receipts
        req = dict(tool="stock_disclosures", arguments=dict(symbol="688012", event_day="2026-02-03"))
        receipts = event_receipts([dict(request=req,result=dict(matched=4, source="巨潮资讯 · 公司公告"))])
        self.assertTrue(contradicted_lookups("2026-02-03的持仓/个股公告未查，两日尚无归因。",receipts))
        for claim in ("2026-02-03查到4条公告，但缺少可归因事件。","2026-02-03的688072公司公告未查。",
                      "2026-02-03其他公司的公告未查。","2026-02-03的政策公告未查。"):
            self.assertFalse(contradicted_lookups(claim,receipts))

    def test_event_day_limits_decision_time_to_auction_and_training_window(self):
        cutoff = datetime.fromisoformat("2026-08-21T23:59:59+08:00")
        scope = {"start":"2025-05-12"}
        self.assertEqual(decision_cutoff("2025-10-28",scope,cutoff).isoformat(),"2025-10-28T09:25:00+08:00")
        for day in ("2025-05-11","2026-08-22"):
            with self.assertRaises(ValueError):
                decision_cutoff(day,scope,cutoff)

    def test_rd_drills_into_dated_holding_after_early_stop_and_changes_news_source(self):
        day = "2025-10-28"
        tools = {"auction_segments", "lookup_filing", "stock_disclosures", "stock_news"}
        brief = dict(funds=["588170"], tools=tools)
        def choose(context):
            return json.dumps({"queries":[] if "prior_tool_results" in context else [{"tool":"auction_segments"}]})
        def execute(queries):
            results = []
            for q in queries:
                args = q.get("arguments", {})
                if q["tool"] == "auction_segments":
                    result = {"summary":{"matched_examples":{day:{}}}, "rows":{}}
                elif q["tool"] == "lookup_filing":
                    self.assertEqual(args["event_day"], day)
                    result = dict(event_day=day,result={"holdings":[
                        dict(code="688001",weight_pct=10,opening_gap_pct=0.1),
                        dict(code="688002",weight_pct=5,opening_gap_pct=-3)]})
                else:
                    self.assertEqual(args, {"event_day":day,"symbol":"688002"})
                    result = {"gap":"empty","status":"no_match"}
                results.append(dict(request=q,result=result))
            return results
        log = {}
        audit = collect_evidence(brief, choose, execute, search_log=log)
        self.assertEqual([r["request"]["tool"] for r in audit],
                         ["auction_segments","lookup_filing","stock_disclosures","stock_news"])
        self.assertEqual(audit[-1]["followup"]["parent"],audit[-2]["request"])
        self.assertNotIn("remaining",log)

    def test_opening_gap_summary_uses_raw_execution_prices_and_retains_dated_rows(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            provider = folder / "provider"
            (provider / "calendars").mkdir(parents=True)
            days = ["2026-07-09", "2026-07-10", "2026-07-13"]
            (provider / "calendars/day.txt").write_text("\n".join(days))
            quote = {"prior_close":1.271, "open":1.304, "close":1.397}
            session = {"current":{"quotes":{"588170":quote}}, "second":1.284}
            (folder / "gap_sessions.json").write_text(json.dumps({days[0]:session, days[2]:session}))
            catalog = tool_catalog("SH588170", ["auctionopen"], days[:2])
            requests = [{"tool":"auction_segments", "arguments":args}
                        for args in ({}, {"day":days[0]}, {"day":days[2]})]
            full, single, late = [e["result"] for e in query_tools(
                requests, catalog, provider=provider, python="", database=folder, tickers=("588170",))]
            self.assertEqual(full["summary"]["high_opens"], 1)
            self.assertEqual(full["summary"]["missing"], [days[1]])
            self.assertEqual(full["rows"], single["rows"])
            self.assertAlmostEqual(full["rows"][days[0]]["before_pct"], -1.53, places=2)
            self.assertAlmostEqual(full["summary"]["after_pct"]["mean"], 8.80, places=2)
            self.assertIn("gap", late)

    def test_opening_gap_converts_pre_split_close_to_current_units(self):
        from quantumn.auction_evidence import auction_segments

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            provider = root / "provider"
            (provider / "calendars").mkdir(parents=True)
            day = "2026-07-06"
            (provider / "calendars/day.txt").write_text(day)
            quote = dict(prior_close=3.579, open=1.212, close=1.192)
            session = dict(current={"quotes":{"588170":quote}}, auction_prior_close=1.193, second=1.198)
            (root / "gap_sessions.json").write_text(json.dumps({day:session}))
            result = auction_segments(provider, dict(symbol="SH588170", window=[day,day]))
            self.assertEqual(result["summary"]["high_opens"], 1)
            self.assertEqual(result["summary"]["down_then_up_days"], 0)
            self.assertAlmostEqual(result["rows"][day]["gap_pct"], 1.5926, places=4)
            self.assertEqual(result["rows"][day]["previous_raw_close"], 3.579)

    def test_universe_uses_members_on_requested_day_and_respects_cutoff(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "instruments").mkdir()
            (root / "instruments/csi300.txt").write_text(
                "SH600000\t2026-07-01\t2026-07-31\nSZ000001\t2026-08-01\t2026-08-31\n")
            catalog = {"research_universe": {"window": ["2026-07-01", "2026-08-21"], "market": "csi300", "custom": False}}
            queries = [{"tool": "research_universe", "arguments": {"day": d}} for d in ("2026-07-10", "2026-08-22")]
            with patch("scripts.rd_proposal_tools.subprocess.run") as worker:
                worker.return_value.stdout = '{"valid":1}'
                first, late = query_tools(queries, catalog, provider=root, python="python", database=root, tickers=())
            self.assertEqual(json.loads(worker.call_args.kwargs["input"])["symbols"], ["SH600000"])
            self.assertEqual(first["result"]["symbols"], ["SH600000"])
            self.assertIn("gap", late["result"])
            worker.assert_called_once()

    def test_invalid_plan_is_corrected_before_tools_execute(self):
        def choose(context):
            if "format_correction" in context:
                return '{"queries":[{"tool":"archived_reports"}]}'
            return '{"queries":[]}'

        def execute(queries):
            self.assertEqual(queries, [{"tool": "archived_reports"}])
            return [{"request": queries[0], "result": {}}]

        self.assertEqual(len(collect_evidence({}, choose, execute)), 1)

    def test_news_details_can_use_id_returned_by_headline_query(self):
        def choose(context):
            if "prior_tool_results" in context:
                identifier = context["prior_tool_results"][0]["result"]["news_id"]
                return json.dumps({"queries":[{"tool":"get_stock_news_details_unified", "arguments":{"news_ids":identifier}}]})
            return '{"queries":[{"tool":"get_stock_news_headlines_unified"}]}'
        def execute(queries):
            return [{"request":query, "result":{"news_id":"fixture-123"}} for query in queries]
        audit = collect_evidence({}, choose, execute)
        self.assertEqual(audit[-1]["request"]["arguments"]["news_ids"], "fixture-123")
        self.assertEqual(len(audit), 2)

    def test_overlong_plan_executes_four_fresh_queries_without_model_rewrite(self):
        queries = [{"tool":"lookup_market", "arguments":{"query":str(i)}} for i in range(7)]
        receipts = []
        def choose(context):
            self.assertNotIn("format_correction", context)
            return json.dumps({"queries": queries if len(receipts) < 2 else []})
        def execute(batch):
            return [{"request": q, "result": {}} for q in batch]
        audit = collect_evidence({}, choose, execute, on_batch=lambda n, rows: receipts.append((n, len(rows))))
        self.assertEqual(receipts, [(1, 4), (2, 3)])
        self.assertEqual([row["request"] for row in audit], queries)

    def test_rd_can_query_bars_for_a_member_it_finds_through_the_universe_tool(self):
        def choose(context):
            prior = context.get("prior_tool_results", [])
            if not prior:
                return '{"queries":[{"tool":"research_universe"}]}'
            symbol = prior[0]["result"]["symbols"][0]
            return json.dumps({"queries": [{"tool": "training_bars", "arguments": {"symbol": symbol, "fields": ["close"]}}]})

        def execute(queries):
            return [{"request": q, "result": {"symbols": ["SH600000"]} if q["tool"] == "research_universe" else {}}
                    for q in queries]

        audit = collect_evidence({}, choose, execute)
        self.assertEqual([item["request"]["tool"] for item in audit], ["research_universe", "training_bars"])
        self.assertEqual(audit[1]["request"]["arguments"]["symbol"], "SH600000")

    def test_agent_query_uses_selected_fields_and_training_dates(self):
        plan = parse_plan('计划如下\n```json\n{"queries":[{"tool":"training_bars","fields":["gap"]}]}\n```')
        catalog = tool_catalog("SH588170", ["gap", "auctionopen"], ["2026-07-07", "2026-08-21"])
        inputs = dict(provider=Path("provider"), python="python", database=Path("missing"), tickers=("588170",))
        with patch("scripts.rd_proposal_tools.subprocess.run") as run:
            run.return_value.stdout = '{"rows":{}}'
            audit = query_tools(plan + [{"tool":"training_bars", "fields":["gap"], "end":"2026-08-24"},
                                        {"tool":"training_bars", "fields":["exitprice"]}], catalog, **inputs)
            self.assertEqual(json.loads(run.call_args.kwargs["input"]),
                             dict(symbol="SH588170", fields=["gap"], start="2026-07-07", end="2026-08-21"))
            run.assert_called_once()
            self.assertIn("$auctionopen / $close - 1", audit[0]["result"]["feature_timing"])
            self.assertIn("gap", audit[1]["result"])
            self.assertIn("gap", audit[2]["result"])

    def test_report_refresh_runs_only_for_missing_closed_session(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "etf_research/reports.sqlite3"
            available = {"reports": [{"ticker":"588170"}], "missing_etfs":[]}
            with patch("scripts.rd_trading_evidence.snapshot", side_effect=[{"reports":[]}, available, available, available]) as read, \
                    patch("scripts.rd_trading_evidence.subprocess.run") as launch:
                launch.return_value.returncode = 0
                now = datetime.fromisoformat("2026-11-23T10:00:00+08:00")
                for _ in range(2):
                    refresh_snapshot(path, ("588170",), Path("python"), Path(folder), now)
                launch.assert_called_once()
                cmd = launch.call_args.args[0]
                self.assertEqual(cmd[cmd.index("--date")+1], "2026-11-20")
                self.assertEqual(read.call_args.kwargs["start"], "2026-11-20")
    def test_select_as_known_report_and_events_across_timezones(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "reports.sqlite3"
            cutoff = datetime.fromisoformat("2026-11-19T17:00:00+08:00")
            observed = "2026-11-19T15:00:00+08:00"
            self.assertEqual(snapshot(path, cutoff)["reports"], [])
            self.assertFalse(path.exists())
            fact = dict(published=observed, obtained_by="2026-11-19T08:50:00Z", source="example", status="已登记事实", title="公开文件")
            events = [fact, dict(fact, obtained_by="2026-11-19T09:00:00.000001Z"),
                      dict(fact, status="重复记录"), dict(fact, obtained_by=observed[:19])]
            db = sqlite3.connect(path)
            with db:
                db.execute("CREATE TABLE etf_research (id,as_of,created_at,ticker,mode,reports,evidence)")
                def insert(rid, created, data, mode="deep", as_of=observed):
                    db.execute("INSERT INTO etf_research VALUES (?,?,?,?,?,?,?)",
                               (rid, as_of, created, "588170", mode, '{"sector":"sector view"}', json.dumps(data)))
                insert("eligible", "2026-11-19T08:55:00Z", {"event_capture": {"entries": events}})
                insert("replay", "2026-11-19T09:00:00Z", {"replay_of": "eligible"})
                insert("late", "2026-11-19T09:00:00.000001Z", {})
                insert("future_asof", observed, {}, as_of="2026-11-19T09:00:01Z")
                insert("data_only", "2026-11-19T09:00:00Z", {"news":[
                    {"title":"可用", "published":observed},
                    {"title":"迟到", "published":observed, "obtained_at":"2026-11-19T09:01:00Z"},
                    {"title":"次日发布", "published":"2026-11-20T08:55:00Z"}]}, mode="evidence")
            db.close()
            result = snapshot(path, cutoff)
            # The native tools also accept evidence-only runs, using the same point-in-time checks.
            bundle, selected = archived_bundle(path, "588170", cutoff)
            self.assertEqual(selected, "data_only")
            self.assertEqual([r["title"] for r in bundle["news"]], ["可用"])
            self.assertEqual(archived_bundle(path, "515050", cutoff), (None, None))
            self.assertEqual([r["id"] for r in result["reports"]], ["eligible"])
            self.assertEqual([i["id"] for i in result["items"]], ["eligible/sector", "eligible/event/0"])
            self.assertEqual(result["missing_etfs"], ["588060", "515050"])
            self.assertFalse(snapshot(path, cutoff, start="2026-11-20")["items"])
