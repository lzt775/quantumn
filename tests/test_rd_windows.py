import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from scripts.rd_windows import prepare
from scripts.run_rd_quant import proposal_window


class NativeInputCacheTest(unittest.TestCase):
    def test_partner_only_receives_shared_training_dates(self):
        official = SimpleNamespace(train_start="2022-01-01", train_end="2023-12-31",
                                   valid_start="2024-01-01", test_start="2025-01-01")
        factor = SimpleNamespace(train_start="2023-01-01", train_end="2023-07-31",
                                 valid_start="2023-07-01", test_start="2024-01-01")
        self.assertEqual(proposal_window(official, factor), ["2023-01-01", "2023-06-30"])
        factor.train_start = "2024-01-01"
        with self.assertRaisesRegex(ValueError, "共同训练期"):
            proposal_window(official, factor)

    def test_cache_publishes_complete_pair_and_retries_partial_build(self):
        with TemporaryDirectory() as temp, patch.dict(os.environ):
            root = Path(temp)
            cfg = root / "configs/research.toml"
            cfg.parent.mkdir()
            cfg.write_text('[paths]\ndata_dir="bars"\noutput_dir="runs"\ndata_release="fixture"')
            calendar = root / "bars/calendars/day.txt"
            calendar.parent.mkdir(parents=True)
            calendar.write_text("2023-01-03")
            source = root / "rdagent/scenarios/qlib/experiment/factor_data_template"
            source.mkdir(parents=True)
            (source / "generate.py").touch()
            (source / "README.md").touch()
            os.environ["RD_QLIB_PYTHON"] = str(source / "generate.py")

            def build(cmd, cwd, check):
                (cwd / "daily_pv_all.h5").write_bytes(b"full")
                if builder.call_count == 1:
                    raise RuntimeError("interrupted")
                (cwd / "daily_pv_debug.h5").write_bytes(b"debug")

            with patch("scripts.rd_windows.subprocess.run", side_effect=build) as builder:
                with self.assertRaisesRegex(RuntimeError, "interrupted"):
                    prepare(root, cfg)
                path = Path(prepare(root, cfg))
                self.assertEqual(path, Path(prepare(root, cfg)))
                self.assertEqual(builder.call_count, 2)
                self.assertEqual((path / "debug/daily_pv.h5").read_bytes(), b"debug")
                self.assertEqual((path / "full/daily_pv.h5").read_bytes(), b"full")
