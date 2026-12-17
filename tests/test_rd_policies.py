import json
import os
from contextlib import chdir
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from quantumn.rd_policies import fraction, register, compare_rules
from quantumn.rd_options import ResearchOptions
from scripts.rd_feature_set import research_inputs


class StrategyTest(unittest.TestCase):
    def test_timing_and_size_limits(self):
        rule = dict(threshold_bp=-10, size_pct=50, ramp_bp=100, rationale="filter")
        ask = lambda *_: json.dumps(dict(rules=[rule]))
        self.assertEqual(register("rd",True,"context",ask),[rule])
        self.assertEqual(fraction(-.001,rule),0)
        self.assertAlmostEqual(fraction(-.006,rule),.25)
        self.assertEqual(fraction(-.1,rule),.5)
        self.assertEqual(fraction(float("nan"),rule),0)
        rule["threshold_bp"] = 1
        with self.assertRaises(ValueError):
            register("rd",True,"context",ask)
        rule["size_pct"] = 101
        with self.assertRaises(ValueError):
            register("rd",False,"context",ask)
        with self.assertRaises(ValueError):
            ResearchOptions(direction="factor",sizing="rd").check_scope("fin_quant",None)

    def test_return_and_drawdown_must_both_pass(self):
        with tempfile.TemporaryDirectory() as tmp,chdir(tmp),patch.dict(os.environ, RD_ETF_PROTOCOL="plan.json",RD_LAB_ROUND="2"):
            Path("policies_2.json").write_text(json.dumps(register("compare",False,None,None)))
            def evaluate(i,rule):
                return dict(gain_pp=[-1,2,4][i],max_drawdown_pct=[5,4,6][i],portfolio_net_pct=4,cost_cny=1,triggers=3)
            report=compare_rules(dict(retain_pct=50),evaluate)
            self.assertEqual(report["selected"],1)
            self.assertEqual(json.loads(Path("strategy_choice.json").read_bytes()),report)

    def test_news_reuse_timing_and_sparse_financials(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"etf_research").mkdir()
            (root/"etf_earnings_breadth").mkdir()
            days=pd.Index(["2026-01-05","2026-01-06","2026-01-07","2026-01-08"])
            base=dict(url="a",published=days[0]+"T08:00:00+08:00",obtained_at=days[1]+"T09:25:00+08:00")
            late=dict(base,url="b",obtained_at=days[2]+"T19:00:00+08:00")
            news=[base,base,late,dict(late,url="c")]
            db=sqlite3.connect(root/"etf_research/reports.sqlite3")
            db.execute("create table etf_research(ticker,created_at,evidence)")
            db.execute("insert into etf_research values(?,?,?)",("588170",late["obtained_at"],json.dumps(dict(news=news))))
            db.commit()
            db.close()
            pd.DataFrame(dict(date=days,etf="588170",eligible=[True,False,True,True],breadth=[.2,.3,.4,.5])).to_csv(
                root/"etf_earnings_breadth/daily_signal.csv",index=False)
            frame=pd.DataFrame(index=days)
            _,audit=research_inputs(frame,"588170",days[[0,-1]],auction=True,root=root)
            self.assertEqual(frame.newscount.dropna().tolist(),[1,2])
            self.assertEqual(audit["newscount"]["first"],days[2])
            self.assertEqual(audit["profitbreadth"]["first"],days[1])
            self.assertTrue(pd.isna(frame.profitbreadth.iloc[2]))
            earlier=pd.DataFrame(index=days)
            research_inputs(earlier,"588170",days[[0,1]],auction=True,root=root)
            self.assertNotIn("newscount",earlier)
