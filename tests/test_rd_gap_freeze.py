import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pandas as pd

from scripts.rd_gap_freeze import compute_factor


class FrozenDecisionTest(unittest.TestCase):
    def test_each_held_out_day_receives_only_available_history(self):
        dates = pd.date_range("2026-01-01", periods=4)
        idx = pd.MultiIndex.from_product([dates, ["SH588170"]], names=["datetime", "instrument"])
        with TemporaryDirectory() as temp:
            root = Path(temp)
            pd.DataFrame({"open": [10, 12, 11, 15]}, index=idx).to_hdf(root/"holdout_features.h5", key="data")
            periods = {"valid":["2026-01-01","2026-01-02"],"test":["2026-01-03","2026-01-04"]}
            (root/"etf_protocol.json").write_text(json.dumps({"periods":periods}))
            script = root/"factor.py"
            script.write_text("import pandas as pd\na = pd.read_hdf('daily_pv.h5')\n"
                              "a['last_visible_open'] = a.open.iloc[-1]\n"
                              "a.to_hdf('result.h5', key='data')\n")
            previous = Path.cwd()
            try:
                os.chdir(root)
                compute_factor(script, root)
            finally:
                os.chdir(previous)
            frame = pd.read_parquet(root/"scored.parquet")
            self.assertEqual(frame.last_visible_open.to_list(), [12, 12, 11, 15])
