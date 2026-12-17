import unittest

from quantumn.auction_role_facts import render_report, report_conflicts, role_facts


class AuctionRoleFactsTest(unittest.TestCase):
    def test_segment_accepts_mixed_language_statistics_only_when_correct(self):
        self.facts["E-aa:after_pct"]["mean_pct"]=.264
        sentence="after_pct 中位数 +0.124%（mean +0.264%）。"
        self.assertFalse(report_conflicts(sentence,self.facts))
        self.assertFalse(report_conflicts(sentence.replace("中位数","median"),self.facts))
        self.assertTrue(report_conflicts(sentence.replace("mean","median"),self.facts))
        self.assertTrue(report_conflicts(sentence.replace("0.264","0.364"),self.facts))
        self.assertFalse(report_conflicts("两日都低于全样本高开日 after_pct 中位数 +0.1239%。",self.facts))
        self.assertTrue(report_conflicts("两日都低于全样本高开日 after_pct 中位数 -0.1239%。",self.facts))
        contrast="触发子组 after_pct 均值/中位数/段内下跌日数对全样本同口径（均值 +0.2640%、中位数 +0.1239%、下跌 58/121，均为高开日约09:35至收盘毛收益）。"
        self.assertFalse(report_conflicts(contrast,self.facts))
        self.assertTrue(report_conflicts(contrast.replace("58/121","57/121"),self.facts))
        self.assertTrue(report_conflicts(contrast.replace("均值/中位数","均值 +0.264%/中位数"),self.facts))

    def test_matching_examples_and_explicit_pair_denominator(self):
        facts = role_facts({"E-aa":dict(request=dict(tool="auction_segments"),result=dict(summary=dict(
            window=["2025-05-12","2026-08-21"],aligned=315, high_opens=121,down_then_up_days=30,
            matched_examples={"2026-02-03":dict(gap_pct=2.17,after_pct=1.67)})))})
        self.assertFalse(report_conflicts("先跌后涨高开日 30 日（分母 121）。[E-aa:matched_examples]",facts))
        self.assertTrue(report_conflicts("先跌后涨高开日 30 日（分母 120）。",facts))
        self.assertTrue(report_conflicts("先跌后涨高开日 31 日（分母 121）。",facts))
        self.assertTrue(report_conflicts("参见 [E-bb:matched_examples]。",facts))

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

    def test_position_size_in_a_falsifier_is_not_a_realized_return(self):
        self.assertFalse(report_conflicts("触发日减仓后扣费净收益差≤0（10%底仓不变前提下）则证伪。", self.facts))
        self.assertTrue(report_conflicts("保留10%底仓后净收益率为3%。", self.facts))

    def test_subgroup_compared_with_a_measured_population_median(self):
        text = "证伪条件：减仓日的09:35至收盘收益中位数非负，或不低于全体高开日中位数 +0.124%。"
        self.assertFalse(report_conflicts(text, self.facts))
        self.assertTrue(report_conflicts(text.replace("+0.124%", "-0.124%"), self.facts))
        self.assertTrue(report_conflicts("分组后09:35至收盘收益中位数 +0.124%。", self.facts))

    def test_opening_interval_and_price_only_causal_claims(self):
        for text in ("开盘到约09:35一共35分钟。", "09:30至09:35，时长为35分钟。",
                     "回落完全由机构抛售引起 [E-aa:before_pct]。"):
            self.assertTrue(report_conflicts(text, self.facts), text)
        for text in ("开盘至约09:35共5分钟。", "开盘至约09:35的变化不代表前35分钟的收益。",
                     "回落是否完全由机构抛售引起仍待检验。", "无法判断回落的唯一原因是机构抛售。"):
            self.assertFalse(report_conflicts(text, self.facts), text)

    def test_quantities_are_checked_against_the_observed_day_or_segment(self):
        self.facts["E-aa:down_then_up_days"] = dict(kind="paired", symbol="SH588170", window=["2025-05-12","2026-08-21"],
                                                     high_opens=121, count=30)
        for text in ("先跌后涨占30/121。", "按gap>0.5%分组后能否区分09:35后收益中位数？",
                     "开盘至09:35毛收益中位数−0.146%而09:35至收盘毛收益中位数+0.124%。"):
            self.assertFalse(report_conflicts(text, self.facts), text)
        for text in ("先跌后涨占67/121。", "多数高开日都先跌后涨。", "每个高开日几乎都有一次弱向早盘。",
                     "09:35至收盘毛收益中位数高达3.2%。"):
            self.assertTrue(report_conflicts(text, self.facts), text)
        problem, = report_conflicts("开盘至09:35毛收益中位数 +0.124%。", self.facts)
        self.assertIn("「开盘至09:35毛收益中位数 +0.124%」", problem)
        self.assertIn("E-aa:before_pct", problem)

    def test_snapshot_gap_is_known_at_auction_despite_next_rows_lagged_open(self):
        for text in ("观察：E-abc 的 gap 列整体错位一日——第 T 行的 gap 对应次日开盘。", "$gap 包含 T+1 开盘信息。"):
            self.assertTrue(report_conflicts(text, self.facts), text)
        for text in ("$gap 不是次日开盘缺口。", "需要核对 gap 是否包含次日信息。",
                     "下一行的 $open 等于本日竞价开盘，所以它与本日 $auctionopen 可以数值吻合。"):
            self.assertFalse(report_conflicts(text, self.facts), text)
        self.assertFalse(report_conflicts("其他数据的 gap 列整体错位一日。", {}))

    def test_mixed_periods_and_paired_counts_from_formal_run(self):
        self.facts["E-aa:before_pct"]["mean_pct"] = -0.07438653
        self.facts["E-aa:after_pct"]["mean_pct"] = 0.26433583
        self.facts["E-aa:down_then_up_days"] = dict(kind="paired", symbol="SH588170",
            window=["2025-05-12","2026-08-21"], high_opens=121, count=30)
        facts = {k.replace("E-aa", "E-f7283c371203"): v for k, v in self.facts.items()}
        prose = ("[E-f7283c371203] 高开日 121 天中前段下跌 67 天、后段下跌 58 天、先跌后涨 30 天。"
                 "开盘至约 09:35 中位 -0.146%、均值 -0.074%（下跌 67/121），"
                 "after_pct 中位 +0.124%、均值 +0.264%、down=58/121。down_then_up_days=30。")
        matched = []
        self.assertFalse(report_conflicts(prose, facts, matched=matched))
        self.assertEqual(set(matched), {k for k in facts if "E-f7283c371203" in k})
        for old, new in (("67 天", "58 天"), ("58 天", "67 天"), ("30 天", "31 天"),
                         ("121 天", "120 天"), ("+0.264%", "+0.263%"), ("-0.146%", "+0.146%"),
                         ("58/121", "58/120"), ("down_then_up_days=30", "down_then_up_days=31")):
            with self.subTest(change=new):
                self.assertTrue(report_conflicts(prose.replace(old, new), facts))
        for text in ("after_pct 有 59 天下跌。", "before_pct 下跌 58 天。", "after_pct down=57。",
                     "31/121 天属“先跌后涨”。", "down_then_up_days/high_opens=30/122。",
                     "120 个高开日中先跌后涨 30 天。", "子样本中先跌后涨 30 天。"):
            self.assertTrue(report_conflicts(text, facts), text)
        self.assertFalse(report_conflicts("同时检验30日“先跌后涨”是否集中在特定量能分组。", facts))
        self.assertTrue(report_conflicts("after_pct 中位 +0.124% [E-f7283c371203:before_pct]。", facts))
        self.assertTrue(report_conflicts("after_pct 中位 +0.124%。", {**facts, "E-cc:after_pct": facts["E-f7283c371203:after_pct"]}))
        self.assertTrue(report_conflicts("先跌后涨 30 天。", {**facts, "E-cc:down_then_up_days": facts["E-f7283c371203:down_then_up_days"]}))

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
