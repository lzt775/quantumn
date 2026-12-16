import json
import unittest

from scripts.rd_proposal_tools import collect_evidence, hypothesis_handoff, planner_prompt, prompt_evidence, query_tools, tool_catalog
from scripts.rd_trading_team import evidence_digest, record_team_event, team_context


class EvidenceHandoffTest(unittest.TestCase):
    def test_failed_and_empty_receipts_cannot_be_used_as_observations(self):
        for failure in ({"gap":"字段错误"}, {"result":{"gap":"缺失"}}, {"status":"no_match"},
                        {"status":"outside_coverage"}, {"status":"failed"}, {"rows":{}}):
            with self.subTest(failure=failure):
                entries = [dict(request={"tool":"training_bars"}, result=failure),
                           dict(request={"tool":"training_bars"}, result={"rows":{"2026-08-21":{"$close":1}}})]
                log = {}
                def choose(context):
                    key = "RD-2" if "format_correction" in context else "RD-1"
                    return json.dumps(dict(queries=[], evidence_ids=[key]))
                collect_evidence({}, choose, lambda _: self.fail(), search_log=log,
                                 initial_entries=entries, completed_batches=1)
                self.assertEqual(log["relied_on"], ["RD-2"])

    def test_outcome_fields_and_full_window_are_forwarded_to_worker(self):
        from unittest.mock import patch
        catalog = tool_catalog("SH588170", ["auctionopen"], ["2026-01-01", "2026-08-21"])
        args = dict(fields=["entryprice"])
        with patch("scripts.rd_proposal_tools.subprocess.run") as worker:
            worker.return_value.stdout = json.dumps({"rows":{"2026-08-21":{"$entryprice":1}}, "available_sessions":315})
            results = query_tools([dict(tool="auction_outcomes", arguments=a) for a in
                                  (args, dict(args, full_window=False), dict(args, full_window="false"))],
                                  catalog, provider="test", python="python", database=None, tickers=())
            sent = [json.loads(call.kwargs["input"]) for call in worker.call_args_list]
            self.assertEqual([p["full_window"] for p in sent], [True,False])
            self.assertEqual(sent[0]["fields"], ["entryprice"])
            self.assertTrue(results[1]["result"]["truncated"])
            self.assertEqual(results[2]["result"]["status"], "invalid_parameters")

    def test_partial_funddata_coverage_reaches_the_role(self):
        from quantumn.auction_role_facts import receipt_observations
        result = {"result": {"feed": "funddata", "data": {"eastmoney/nav": [
            {"date": "2026-08-20", "premium_pct": 0},
            {"date": "2026-08-19", "premium_pct": None},
        ]}}}
        observation, = receipt_observations("E-ab", {"request": {"tool": "get_research_feed"}, "result": result})
        self.assertIn("2026-08-19 至 2026-08-20", observation["text"])
        self.assertIn("premium_pct 1 条", observation["text"])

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
        handoff = dict(target="RD", text="回测事件日前后的扣费差。", evidence_ids=["E-f0"])
        snapshot = dict(status="partial", sections=[section], pending=["其他来源是否覆盖该日？"], facts=[], handoffs=[handoff])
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
            self.assertEqual(summary["handoffs"], [handoff])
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

    def test_rd_cites_a_field_and_hypothesis_receives_its_search_conclusion(self):
        key = "E-ac:after_pct"
        brief = dict(trading_team={"reports":{"research_manager_v2":"比较前后两段"},
                                   "role_deliveries":{"index":{"status":"complete","facts":[{"id":key}]}}},
                     observations=[{"request":{"tool":"auction_segments"}, "evidence_id":"E-ac",
                                    "result":{"aligned":315}}])
        log = {}
        def choose(context):
            fact = key if "format_correction" in context else "E-ac:unknown"
            return json.dumps(dict(queries=[], evidence_ids=[fact], reason="使用全体高开日的后段毛收益作对照"))
        collect_evidence(brief, choose, lambda _: self.fail("已核对的回执无需再次查询"), search_log=log)
        packet = json.loads(hypothesis_handoff(dict(brief, rd_search=log), []).splitlines()[-1])
        self.assertEqual(packet["rd_search"]["relied_on"], [key])
        self.assertEqual(packet["rd_search"]["reason"], log["reason"])

    def test_shared_daily_table_filters_high_opens_and_keeps_nulls_and_zero_prices_distinct(self):
        from scripts.rd_proposal_tools import read_evidence
        from quantumn.research_followups import evidence_brief
        rows = {f"2026-01-{i:02}": dict(entry=1+i/100, gap_pct=0 if i==1 else 1,
                                       after_pct=None if i==2 else 0) for i in range(1,26)}
        original = dict(evidence_id="E-aa", request={"tool":"auction_segments"}, result={"rows":rows})
        record = {"trading_queries":[original]}
        args = dict(evidence_id="E-aa", series="rows", fields=["entry","after_pct"], high_open_only=True,
                    start="2026-01-01", end="2026-01-23")
        first = read_evidence(args, record)
        last = read_evidence(dict(args, row_offset=first["next_row_offset"]),record)
        self.assertEqual((first["total_rows"], first["next_row_offset"], last["next_row_offset"]), (22,20,None))
        self.assertEqual(last["row_page"][-1], dict(date="2026-01-23",entry=1.23,after_pct=0))
        self.assertIsNone(first["row_page"][0]["after_pct"])
        coverage = evidence_brief(original["result"])["series"]["rows"]
        self.assertEqual(coverage["values_by_field"]["after_pct"],24)
        self.assertEqual(coverage["rows_count"],25)
        self.assertEqual(prompt_evidence([dict(request={"tool":"read_evidence"}, result=first)])[0]["result"], first)
        with self.assertRaisesRegex(ValueError, "字段"):
            read_evidence(dict(args, fields=["09:35预测"]),record)

    def test_contradict_only_unqualified_denials_of_available_series(self):
        from quantumn.research_followups import contradicted_series_claims
        records = {"E-a1":dict(request={"tool":"auction_segments"}, result={"symbol":"SH588170","rows":{
            "2026-01-02":{"entry":2.4},"2026-01-05":{"entry":2.8}}})}
        self.assertTrue(contradicted_series_claims("588170 逐日 09:35 执行价在现有回执中不存在。",records))
        for text in ("缺少覆盖完整训练期的逐日 09:35 执行价。", "没有逐日 09:35 执行价与份额配对表。",
                     "该文件没有逐日 09:35 执行价。", "515050 的逐日 09:35 执行价不存在。",
                     "日线回执没有逐日 09:35 执行价 [E-b2]。"):
            self.assertFalse(contradicted_series_claims(text,records),text)

    def test_product_fields_use_same_fund_and_observation_date_for_price_and_turnover(self):
        from quantumn.research_followups import contradicted_series_claims, evidence_brief, same_day_product_quotes

        snapshot = ("- 单位净值: 1.0185\n- 净值日期: 2026-08-20\n- 成交额: 100.0\n"
                    "- 2026-08-20: 收盘 1.019\n- 2026-08-21: 收盘 1.012")
        entries = {
            "E-aa": dict(request={"tool": "get_etf_fundamentals"},
                         result=dict(fund="588170", as_of="2026-08-21", result=snapshot)),
            "E-bb": dict(request={"tool": "get_research_feed"}, result=dict(fund="588170", result=dict(
                feed="funddata", data={"eastmoney/nav/588170": [
                    dict(date="2026-08-20", unit_nav=1.0185, premium_pct=.049)]}))),
            "E-cc": dict(request={"tool": "training_bars", "arguments": {"full_window": True}}, result=dict(
                symbol="SH588170", feature_timing="竞价快照",
                previous_sessions={"2026-08-17": "2026-08-14", "2026-08-21": "2026-08-20"},
                rows={"2026-08-17": {"$amount": 125}, "2026-08-21": {"$amount": 200}})),
        }
        quotes = same_day_product_quotes(entries)["588170"]
        self.assertEqual(quotes["latest_close"]["date"], "2026-08-21")
        self.assertEqual(quotes["latest_same_day"], dict(date="2026-08-20", close=1.019, unit_nav=1.0185,
            premium_pct=.049, close_evidence_id="E-aa", nav_evidence_id="E-bb"))
        for claim in ("8/20 的场内市价为 1.012。", "最新收盘 1.012 对单位净值 1.0185，折溢价约 -0.64%。",
                      "快照成交额 100，而 Qlib 同日成交额 200。"):
            self.assertTrue(contradicted_series_claims(claim, entries), claim)
        for claim in ("8/20 的场内市价为 1.019。", "8/21 的场内市价为 1.012。",
                      "快照成交额 100 与 Qlib 成交额 200 不能按同日比较。"):
            self.assertFalse(contradicted_series_claims(claim, entries), claim)
        retraction = "原稿“8/20 市价 1.012、净值 1.0185，折价约 -0.64%”基于错日配对，应作废，"
        self.assertFalse(contradicted_series_claims(retraction + "同日配对溢价 +0.049%。", entries))
        self.assertTrue(contradicted_series_claims(retraction + "但 8/20 的场内市价为 1.012。", entries))
        self.assertTrue(contradicted_series_claims(retraction + "但用 1.012 与 1.0185 算折价约 -0.64%。", entries))
        covering = evidence_brief(entries["E-cc"]["result"])["series"]["rows"]
        self.assertEqual(covering["prior_session_window"], ["2026-08-14", "2026-08-20"])
        self.assertTrue(contradicted_series_claims("成交额实际场内日区间为 2026-08-17 至 2026-08-20。", entries))
        self.assertFalse(contradicted_series_claims("成交额决策日区间为 2026-08-17 至 2026-08-21。", entries))

    def test_frozen_receipts_accept_optional_selections_but_preserve_scope_and_required_arguments(self):
        from copy import deepcopy
        from scripts.run_rd_quant import compatible_frozen_tools
        new = tool_catalog("SH588170", ["open","auctionopen"], ["2025-05-12","2026-08-21"])
        old = deepcopy(new)
        old["training_bars"]["arguments"] = ("fields: array of available field names, start/end: optional ISO dates. "
                                             "Returns daily values for up to 40 trailing sessions of the requested window.")
        old["read_evidence"]["arguments"]["properties"].pop("series")
        self.assertTrue(compatible_frozen_tools(old,new))
        for change in ("window","required","fields","offset"):
            altered = deepcopy(new)
            if change == "window":
                altered["auction_segments"]["window"][0] = "2025-05-13"
            elif change == "required":
                altered["training_bars"]["arguments"]["required"].append("full_window")
            elif change == "fields":
                altered["training_bars"]["arguments"]["required"].remove("fields")
            else:
                altered["read_evidence"]["arguments"]["properties"]["offset"]["minimum"] = 5
            self.assertFalse(compatible_frozen_tools(old,altered),change)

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
