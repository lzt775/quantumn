import os
import hashlib
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from scripts.rd_windows import prepare
from scripts import rebuild_etf_inputs
from scripts.run_rd_quant import proposal_window


class NativeInputCacheTest(unittest.TestCase):
    def test_frozen_exchange_volume_is_in_shares_and_date_aligned(self):
        with TemporaryDirectory() as temp, patch.object(rebuild_etf_inputs, "SNAPSHOT", Path(temp)):
            root = Path(temp)
            path = root / "588170.json"
            raw = json.dumps({"code": "588170", "kline": [
                [20250408, .922, .958, .901, .933, 21205400, 19771532],
                [20250409, .93, .94, .92, .93, 12300, 11439],
            ]}).encode()
            path.write_bytes(raw)
            (root / "sources.json").write_text(json.dumps({"588170": {"raw_sha256": hashlib.sha256(raw).hexdigest()}}))
            volume = rebuild_etf_inputs.read_share_volume("588170", ["2025-04-09", "2025-04-08"])
            self.assertEqual(volume.tolist(), [12300, 21205400])
            with self.assertRaisesRegex(ValueError, "Missing"):
                rebuild_etf_inputs.read_share_volume("588170", ["2025-04-10"])
            path.write_bytes(raw + b" ")
            with self.assertRaisesRegex(ValueError, "changed"):
                rebuild_etf_inputs.read_share_volume("588170", ["2025-04-08"])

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

            attempts = []
            def build(cmd, capture_output, cwd=None):
                if cmd[1] == "-c":
                    return subprocess.CompletedProcess(cmd, 0)
                attempts.append(cwd)
                (cwd / "daily_pv_all.h5").write_bytes(b"full")
                if len(attempts) == 1:
                    return subprocess.CompletedProcess(cmd, 1, stderr=b"interrupted")
                (cwd / "daily_pv_debug.h5").write_bytes(b"debug")
                return subprocess.CompletedProcess(cmd, 0)

            diagnostics = root / "qlib_prepare.log"
            with patch("scripts.rd_windows.subprocess.run", return_value=subprocess.CompletedProcess([], 1, stderr=b"missing tables")):
                with self.assertRaisesRegex(ValueError, "PyTables"):
                    prepare(root, cfg, diagnostics)
            with patch("scripts.rd_windows.subprocess.run", side_effect=build):
                with self.assertRaisesRegex(ValueError, "qlib_prepare.log"):
                    prepare(root, cfg, diagnostics)
                self.assertEqual(diagnostics.read_bytes(), b"interrupted")
                path = Path(prepare(root, cfg))
                self.assertEqual(path, Path(prepare(root, cfg)))
                self.assertEqual(len(attempts), 2)
                self.assertEqual((path / "debug/daily_pv.h5").read_bytes(), b"debug")
                self.assertEqual((path / "full/daily_pv.h5").read_bytes(), b"full")
