from datetime import datetime
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.rd_trading_evidence import refresh_snapshot, snapshot
from scripts.rd_etf_tools import archived_bundle
from scripts.rd_proposal_tools import collect_evidence, parse_plan, query_tools, tool_catalog


class TradingEvidenceTest(unittest.TestCase):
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
