import json
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import chdir
import unittest

import numpy as np
import pandas as pd

from scripts.rd_feature_set import peer_features, event_features
from scripts.rd_factor_lab import diagnose, publish
from quantumn.rd_options import ResearchOptions


class FactorLabTest(unittest.TestCase):
    def test_publication_at_auction_cutoff_waits_until_next_decision(self):
        days = pd.Index(["2026-01-08","2026-01-09","2026-01-12"])
        events = [dict(category="美国利率",session="2026-01-09",published="2026-01-09T09:25:00+08:00"),
                  dict(category="美国通胀",session="2026-01-12",published="2026-01-09T12:00:00+08:00")]
        result = event_features(days, auction=True, events=events)
        self.assertEqual(result.usrateevent.tolist(),[0,0,1])
        daily = event_features(days, auction=False, events=events)
        self.assertEqual(daily.usrateevent.tolist(),[0,1,0])
        self.assertEqual(daily.uscpievent.tolist(),[0,0,1])
    def test_peer_is_not_visible_until_close(self):
        frame = pd.DataFrame({"A":[1,2,3],"B":[10,12,8]})
        auction = peer_features(frame, "A", auction=True)
        self.assertTrue(pd.isna(auction.peerB[0]))
        self.assertEqual(auction.peerB[2],12)
        self.assertEqual(peer_features(frame, "A", auction=False).peerB[2],8)

    def test_flat_and_missing_factors(self):
        y = pd.Series(np.arange(30.0))
        flat,signal = diagnose(pd.DataFrame({"flat":1,"signal":y.replace(1, np.inf)}), y)
        self.assertIsNone(flat["ic"])
        self.assertEqual(flat["groups"],[])
        self.assertEqual(signal["valid"],29)
        self.assertEqual(signal["rank_ic"],1)
        self.assertEqual(sum(row["n"] for row in signal["groups"]),29)
        json.dumps([flat,signal],allow_nan=False)

    def test_compare_scope_and_validation(self):
        args = dict(direction="factor", trainer="ridge", compare=["ridge","forest"])
        ResearchOptions(**args).check_scope("fin_quant","588170")
        with self.assertRaises(ValueError):
            ResearchOptions(**args).check_scope("fin_quant",None)
        with self.assertRaises(ValueError):
            ResearchOptions(**args,validation="rolling")
        with self.assertRaises(ValueError):
            ResearchOptions(**dict(args, compare=["ridge","ridge"]))

    def test_account_comparison_rejects_misaligned_labels(self):
        plan=dict(ticker="588170",periods={"valid":["2026-01-01","2026-01-02"]})
        idx=pd.MultiIndex.from_product([pd.date_range("2026-01-01",periods=2),["SH588170"]], names=["datetime","instrument"])
        frame=pd.DataFrame(dict(actual=[.1,.2],ridge=[.09,.19],forest=[-.01,.01]),index=idx)
        label=pd.Series([.1,.2],index=plan["periods"]["valid"])
        with TemporaryDirectory() as tmp,chdir(tmp):
            frame.to_parquet("validation_predictions.parquet")
            with self.assertRaises(ValueError):
                publish(plan,-label,lambda *_:self.fail())
            publish(plan,label,lambda name,pred:{"gain_pp":1 if name=="forest" else 0})
            report=json.loads(Path("factor_lab.json").read_bytes())
            self.assertEqual(report["winner"],"ridge")
            self.assertEqual(len(report["models"]),2)
