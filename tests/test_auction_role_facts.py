import unittest

from quantumn.auction_role_facts import render_report, report_conflicts, role_facts


class AuctionRoleFactsTest(unittest.TestCase):
    def setUp(self):
        stats = dict(window=["2025-05-12", "2026-08-21"], aligned=315, high_opens=121,
                     before_pct={"median": -0.1459854, "down": 67}, after_pct={"median": 0.1238646, "down": 58})
        event = dict(title="美联储议息决议", category="美国利率", published="2026-01-29T03:00:00+08:00",
                     detail="目标区间上限3.75%", source="https://www.federalreserve.gov/")
        self.facts = role_facts({
            "E-aa": {"request": {"tool": "auction_segments"}, "result": {"symbol":"SH588170", "summary": stats}},
            "E-bb": {"request": {"tool": "lookup_news", "arguments": {"event_day": "2026-02-03"}},
                     "result": {"result": {"events": [event]}}},
        })

    def test_numbers_and_event_class_come_from_receipts(self):
        draft = "参考 [E-aa:after_pct] 和 [E-bb:event1]。现有材料无法归因。"
        self.assertFalse(report_conflicts(draft, self.facts))
        report = render_report(draft, self.facts)
        for fragment in ("+0.1239%", "下跌 58 日", "美联储议息决议", "美国利率", "2026-01-29T03:00", "federalreserve.gov"):
            self.assertIn(fragment, report)

    def test_known_errors_and_unsupported_candidate_metrics(self):
        for draft in ("2/3仅1条半导体政策新闻无详情。", "59 个下跌交易日。", "交易后净收益中位数 −0.15%。",
                      "本次AUC为0.66。", "扣费后收益提升6基点。", "根据 [E-bb:event2] 作出判断。",
                      "半导体政策出台 [E-bb:event1]。"):
            with self.subTest(draft=draft):
                self.assertTrue(report_conflicts(draft, self.facts))
        for draft in ("若AUC为0.5则不采纳。", "2月3日未取得可解释分化的产业政策。", "AUC及扣费收益尚待验证。",
                      "这组持仓的平均权重为8%。", "[E-bb:event1] 无法证明半导体政策出台。"):
            self.assertFalse(report_conflicts(draft, self.facts))

    def test_match_by_period_metric_scope_and_precision_then_attach_source(self):
        for text in ("开盘至约09:35毛收益中位数 −0.15%，下跌 67/121 日。",
                     "09:35至收盘毛收益中位数约为12.39个基点。",
                     "中位数 +0.12% [E-aa:after_pct]。",
                     "588170开盘至09:35毛收益中位数−0.15%，扣费后收益仍待回测。",
                     "开盘至09:35中位数−0.15%，09:35至收盘中位数+0.12%。"):
            with self.subTest(text=text):
                self.assertFalse(report_conflicts(text, self.facts))
                self.assertIn("引用事实", render_report(text, self.facts))
        for text in ("开盘至09:35毛收益中位数 +0.12%。", "开盘至09:35下跌 67/100 日。",
                     "开盘至09:35，毛收益中位数+0.12% [E-aa:after_pct]。",
                     "评估期09:35至收盘毛收益中位数 +0.12%。", "分组后09:35至收盘毛收益中位数+0.12%。",
                     "全体高开日毛收益中位数 +0.12%。","09:35至收盘毛收益均值 +0.12%。",
                     "120个高开日，09:35至收盘毛收益中位数 +0.12%。", "515050开盘至09:35毛收益中位数 −0.15%。"):
            with self.subTest(text=text):
                self.assertTrue(report_conflicts(text, self.facts))
