import json
import unittest

from scripts.rd_proposal_tools import collect_evidence, hypothesis_handoff, planner_prompt, prompt_evidence, query_tools, tool_catalog
from scripts.rd_trading_team import evidence_digest, record_team_event, team_context


class EvidenceHandoffTest(unittest.TestCase):
    def test_query_and_delivery_snapshots_reach_rd_with_separate_meanings(self):
        team = {"reports": {"research_manager_v2": "检验高开差异"}, "research_audit": {"roles": [], "tool_limits": {}}}
        record = dict(trading_team=team, trading_queries=[])
        receipt = dict(role="news", evidence_id="E-f0", request={"tool":"stock_news"},
                       result=dict(source="归档", matched=0, window=["2026-01-01","2026-01-12"]))
        record_team_event(record, dict(type="query", entry=receipt))
        live = team["role_deliveries"]["news"]
        self.assertEqual(live["status"], "in_progress")
        self.assertIn("命中条数 0", live["facts"][0]["text"])
        self.assertEqual(record["trading_queries"], [receipt])
        section = {"kind":"opinion", "text":"本次检索不足以解释回落。", "evidence_ids":["E-f0"]}
        snapshot = dict(status="partial", sections=[section], pending=["其他来源是否覆盖该日？"], facts=[])
        for _ in range(2):
            record_team_event(record, dict(type="delivery", role="news", delivery=snapshot))
        self.assertEqual(len(live["facts"]), 1)
        self.assertEqual(live["sections"], [section])
        brief = {"trading_team":team_context(team), "observations":evidence_digest([receipt])}
        for packet in (planner_prompt(brief,13000), hypothesis_handoff(brief,[]).splitlines()[-1]):
            summary = json.loads(packet)["role_deliveries"]["news"]
            self.assertEqual(summary["status"], "partial")
            self.assertEqual(summary["sections"][0], section)
            self.assertEqual(summary["pending"], snapshot["pending"])
            self.assertEqual(summary["fact_ids"], ["E-f0"])

    def test_agents_can_page_round_receipts_and_rd_can_reuse_them_without_fetching(self):
        original = {"article": "开头" + "甲乙" * 950 + "结尾", "source": "fixture"}
        record = dict(trading_queries=[dict(request={"tool":"stock_news"}, evidence_id="E-ac", result=original)],
                      rd_queries=[dict(request={"tool":"research_universe"}, result={"members": 42})])
        catalog = tool_catalog("fixture", ["close"], ["2025-01-01","2025-01-31"])
        def page(key, offset=0):
            entry, = query_tools([dict(tool="read_evidence", arguments=dict(evidence_id=key, offset=offset))],
                catalog, provider=None, python=None, database=None, tickers=(), round_record=record)
            return entry
        first = page("E-ac")
        second = page("E-ac", first["result"]["next_offset"])
        self.assertEqual(json.loads(first["result"]["receipt_page"] + second["result"]["receipt_page"]), original)
        self.assertIsNone(second["result"]["next_offset"])
        self.assertEqual(json.loads(page("RD-1")["result"]["receipt_page"]), {"members": 42})
        for key, offset in (("unknown", 0), ("E-ac:after_pct", 0), ("E-ac", -1), ("E-ac", 99999)):
            self.assertIn("gap", page(key, offset)["result"])
        report = json.loads(planner_prompt({"prior_tool_results":prompt_evidence([first])}, 13000))
        self.assertEqual(report["prior_tool_results"][0]["result"]["receipt_page"], first["result"]["receipt_page"])
        brief = {"observations":evidence_digest(record["trading_queries"]), "tools":catalog}
        log = {}
        found = collect_evidence(brief, lambda ctx: '{"queries":[],"evidence_ids":["E-ac"],"reason":"公告已核对"}',
                                 lambda _: self.fail("不应查询数据源"), search_log=log)
        self.assertEqual(found, [])
        self.assertEqual((log["batches"],log["available_evidence"]), (0, ["E-ac"]))
        self.assertEqual((log["relied_on"], log["reason"]), (["E-ac"], "公告已核对"))

    def test_hypothesis_handoff_indexes_unique_receipts_and_preserves_original_reports(self):
        issuer = {"request": {"tool": "stock_disclosures"}, "result": {"matched": 1, "items": [
            {"title": "回购结果", "published": "2026-01-29", "url": "https://example.org/123"}]}}
        original_reports = {"research_manager_v2": "经理意见" * 4000, "news_analyst_v2": "新闻分析" * 4000}
        brief = {"observations": evidence_digest([dict(issuer, evidence_id="E-fixture", role="news_analyst_v2")]),
                 "trading_team": {"reports": original_reports}, "question": "哪个交易日值得核查？"}
        text = hypothesis_handoff(brief, [issuer])
        packet = json.loads(text.splitlines()[-1])
        self.assertEqual(packet["receipt_index"], {"RD": ["RD-1"], "Trading": ["E-fixture"]})
        receipts = packet["prior_tool_results"] + packet["observations"]
        self.assertEqual(len(receipts), 1)
        self.assertEqual(receipts[0]["also_observed"], ["E-fixture"])
        self.assertEqual(receipts[0]["result"]["items"][0]["title"], "回购结果")
        self.assertIn("news_analyst_v2", packet["role_reports"])
        self.assertEqual(original_reports["news_analyst_v2"], "新闻分析" * 4000)
        self.assertLess(len(text), 24000)

    def test_disclosure_and_event_citations_survive_both_planning_paths(self):
        url = "https://example.org/disclosure/123"
        archive = [
            ("stock_disclosures", {"source": "巨潮资讯", "matched": 4, "items": [
                {"代码": "688072", "公告标题": "减持结果", "公告时间": "2026-01-28", "公告链接": url}] * 4}),
            ("lookup_news", {"result": {"events": [dict(title="美联储议息决议", family="FOMC",
                category="美国利率", published="2026-01-29T03:00:00+08:00", detail="利率不变", source=url)]}}),
            ("auction_segments", {"source": "gap_sessions.json", "summary": {
                "basis": "两段毛收益，单位%", "high_opens": 121,
                "before_pct": {"median": -0.1460, "down": 67}, "after_pct": {"median": 0.1239, "down": 58}}})
        ]
        entries = [dict(request={"tool": name}, result=result, evidence_id=f"E-{i}", role="news")
                   for i, (name, result) in enumerate(archive)]
        for key, make_entries in (("observations", evidence_digest), ("prior_tool_results", prompt_evidence)):
            context = {key: make_entries(entries), "trading_proposal": "经理提案" * 6000}
            for budget in (22000, 13000):
                prompt = planner_prompt(context, budget)
                self.assertLessEqual(len(prompt), budget)
                receipts = {r["request"]["tool"]: r["result"] for r in json.loads(prompt)[key]}
                self.assertEqual(receipts["stock_disclosures"]["items"][0],
                                 dict(code="688072", title="减持结果", published="2026-01-28", url=url))
                self.assertEqual(receipts["lookup_news"]["events"], archive[1][1]["result"]["events"])
                self.assertEqual(receipts["auction_segments"]["after_pct"], dict(median=0.1239, down=58))
                self.assertEqual(receipts["auction_segments"]["basis"], "两段毛收益，单位%")
            self.assertLess(len(planner_prompt(context, 13000)), len(planner_prompt(context, 22000)))

    def test_resumed_batches_do_not_repeat_queries_or_count_stop_as_execution(self):
        old = {"request": {"tool": "example", "arguments": {"i": 1}}, "result": {"id": 1}}
        new = {"tool": "example", "arguments": {"i": 2}}
        def choose(context):
            self.assertIn(old["result"], [r["result"] for r in context["prior_tool_results"]])
            return json.dumps({"queries": [old["request"], new]})
        def execute(queries):
            self.assertEqual(queries, [new])
            return [{"request": new, "result": {"id": 2}}]
        saved, log = [], {}
        result = collect_evidence({}, choose, execute, initial_entries=[old], completed_batches=1,
                                  search_log=log, on_batch=lambda n, rows: saved.append(n))
        self.assertEqual(saved, [2])
        self.assertEqual(result[0], old)
        self.assertEqual(log["batches"], 2)
        self.assertEqual(log["planning_batches"], 3)
        def unexpected(*args):
            self.fail("completed research should make no further calls")
        self.assertEqual(collect_evidence({}, unexpected, unexpected, initial_entries=result,
                                          completed_batches=2, search_log=log), result)
        final = {}
        entries = [{"request": {"tool": str(i)}, "result": {}} for i in range(6)]
        self.assertEqual(collect_evidence({}, unexpected, unexpected, initial_entries=entries,
                                          completed_batches=6, search_log=final), entries)
        self.assertEqual(final["batches"], 6)
