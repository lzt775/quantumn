from datetime import datetime
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.rd_trading_evidence import refresh_snapshot, snapshot


class TradingEvidenceTest(unittest.TestCase):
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
                insert("data_only", "2026-11-19T09:00:00Z", {}, mode="evidence")
            db.close()
            result = snapshot(path, cutoff)
            self.assertEqual([r["id"] for r in result["reports"]], ["eligible"])
            self.assertEqual([i["id"] for i in result["items"]], ["eligible/sector", "eligible/event/0"])
            self.assertEqual(result["missing_etfs"], ["588060", "515050"])
            self.assertFalse(snapshot(path, cutoff, start="2026-11-20")["items"])
