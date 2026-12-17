"""The dashboard reads saved experiments and validates work before queueing it."""

import csv
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from quantumn.config import load_config
from quantumn.web.app import create_app


class WebDashboardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temporary.name)
        (cls.root / "configs").mkdir()
        (cls.root / "outputs").mkdir()
        project = Path(__file__).resolve().parents[1]
        config_path = cls.root / "configs" / "research.toml"
        shutil.copy(project / "configs" / "research.toml", config_path)
        data = load_config(config_path).data_dir
        (data / "calendars").mkdir(parents=True)
        (data / "instruments").mkdir()
        (data / "calendars" / "day.txt").write_text("2024-01-02\n2024-12-31\n", encoding="utf-8")
        (data / "instruments" / "csi300.txt").write_text(
            "SH600000\t2024-01-01\t2024-12-31\n", encoding="utf-8"
        )
        shutil.copy(data / "instruments/csi300.txt", data / "instruments/all.txt")
        cls._make_artifacts()
        cls.client = TestClient(create_app(cls.root / "configs" / "research.toml"))

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    @classmethod
    def _make_artifacts(cls):
        comparison = cls.root / "outputs" / "comparison_fixture"
        comparison.mkdir()
        variants = []
        rows = []
        for name in ("momentum_20", "low_volatility_20"):
            run = cls.root / "outputs" / f"{name}_fixture"
            run.mkdir()
            config = {
                "name": name, "factor_name": name.rsplit("_", 1)[0], "lookback_days": 20,
                "start": "2024-01-01", "end": "2024-12-31", "evaluation_start": "2024-07-01",
                "universe": "csi300", "benchmark": "SH000300", "data_release": "fixture",
            }
            metrics = {
                "trading_days": 12, "total_return": 0.1, "benchmark_return": 0.05,
                "max_drawdown": -0.02, "total_turnover": 2.0, "total_cost": 100.0,
            }
            summary = {
                "config": config, "metadata": {"last_trade_date": "2024-01-17"},
                "periods": {period: metrics for period in ("all", "research", "evaluation")},
                "decision_count": 2, "filled_trade_count": 4,
                "data_health": {"warning_count": 1},
            }
            (run / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
            with (run / "daily.csv").open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(["datetime", "bench", "net_equity_index"])
                for day in range(2, 14):
                    writer.writerow([f"2024-01-{day:02d}", 0.001, 1 + day * 0.001])
            with (run / "trades.csv").open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(["trade_date", "symbol", "side"])
                for day in range(2, 6):
                    writer.writerow([f"2024-01-{day:02d}", "SH600000", "buy"])
            if name == "low_volatility_20":
                (run / "factor_values.csv").write_text(
                    "symbol,asof_date,score,valid_candidate\nSH600000,2024-01-02,-0.1,True\n"
                    "SH600001,2024-01-03,-0.2,False\n", encoding="utf-8",
                )
            variants.append({"name": name, "output_dir": str(run), "config": config})
            for period in ("all", "research", "evaluation"):
                rows.append({"variant": name, "period": period, "net_return": .1,
                             "benchmark_return": .05, "excess_return": .05,
                             "max_drawdown": -.02, "turnover": 2, "cost_amount": 100,
                             "data_warnings": 1, "trading_days": 12})
        (comparison / "comparison.json").write_text(
            json.dumps({"run_at_utc": "2024-01-18T00:00:00Z", "variants": variants}), encoding="utf-8"
        )
        with (comparison / "comparison.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    def test_frontend_and_metadata_are_available(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("研究工作台", page.text)
        self.assertIn('id="root"', page.text)
        self.assertEqual(page.text.count("<script "), 1)
        self.assertRegex(page.text, r'/assets/app\.js\?v=[a-f0-9]{12}')
        self.assertRegex(page.text, r'/assets/app\.css\?v=[a-f0-9]{12}')
        self.assertEqual(self.client.get("/assets/app.css").status_code, 200)
        self.assertEqual(self.client.get("/assets/app.js").status_code, 200)
        meta = self.client.get("/api/meta").json()
        self.assertIn("momentum", {item["name"] for item in meta["factors"]})
        self.assertIn("low_volatility", {item["name"] for item in meta["factors"]})
        pressure = next(item for item in meta["factors"] if item["name"] == "upper_shadow_pressure")
        self.assertEqual(pressure["default_window"], 5)
        self.assertEqual(meta["data_max"], "2024-12-31")

    def test_workspace_archive_after_restart(self):
        packet = dict(tool="daily", symbol="SH600519", rows=[dict(date="2024-01-02", close=10)],
                      status="success", count=1, warnings=[])
        req = dict(mode="data", question="查询SH600519日线", tools=["daily"], source="sina",
                   start="2024-01-01", end="2024-01-02")
        with patch("quantumn.orchestration.graph.query", return_value=packet) as query:
            job = self.client.post("/api/research/jobs", json=req).json()
            key = job["id"]
            for _ in range(100):
                job = self.client.get("/api/jobs/" + key).json()
                if job["status"] not in ("queued", "running"):
                    break
                time.sleep(0.02)
            self.assertEqual(job["status"], "completed", job)
            self.assertEqual(query.call_args.kwargs["source"], "sina")
        with TestClient(create_app(self.root / "configs" / "research.toml")) as client:
            saved = client.get("/api/research/archive/" + key).json()
            self.assertEqual(saved["result"]["evidence"], [packet])
            self.assertIn(key, client.get("/api/research/activity").text)

    def test_etf_evidence_job_and_report_files(self):
        self.assertIn("default_day", self.client.get("/api/etf/options").json())
        self.assertIn("588170", self.client.get("/api/etf/options").json()["tickers"])
        params = {"day": "2024-01-02", "mode": "evidence", "ticker": "588170"}
        with patch.dict(os.environ, {"ETF_RESEARCH_PYTHON": sys.executable}):
            response = self.client.post("/api/etf/jobs", json=params)
        self.assertEqual(response.status_code, 202, response.text)
        job = response.json()
        deadline = time.monotonic() + 30
        while job["status"] in {"queued", "running"} and time.monotonic() < deadline:
            time.sleep(0.1)
            job = self.client.get("/api/jobs/" + job["id"]).json()
        self.assertEqual(job["status"], "completed", job)
        rid, = job["result"]["ids"]
        reports = self.client.get("/api/etf/reports?ticker=588170").json()
        self.assertIn(rid, [r["id"] for r in reports])
        base = f"/api/etf/reports/588170/{rid}/"
        folder = self.root / "outputs" / "etf_research" / "reports" / f"2024-01-02_588170_evidence_{rid}"
        original_time = (folder / "报告.md").stat().st_mtime_ns
        self.assertIn("数据检查", self.client.get(base + "preview").text)
        self.assertIn("attachment", self.client.get(base + "markdown").headers["content-disposition"])
        self.assertEqual((folder / "报告.md").stat().st_mtime_ns, original_time)
        (folder / "完整记录.json").unlink()
        self.assertEqual(self.client.get(base + "json").json()["id"], rid)
        self.assertEqual(self.client.get(f"/api/etf/reports/515050/{rid}/preview").status_code, 404)
        self.assertEqual(self.client.post("/api/etf/jobs", json=dict(params, feeds=["finnhub"])).status_code, 400)

    def test_stop_queued_and_running_research(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            scripts = root / "scripts"
            scripts.mkdir()
            port_file = root / "port"
            child = (
                "import socket,time; from pathlib import Path; "
                "s=socket.socket(); s.bind(('127.0.0.1',0)); s.listen(); "
                f"Path({str(port_file)!r}).write_text(str(s.getsockname()[1])); time.sleep(30)"
            )
            (scripts / "rdagent_etf_parity.py").write_text(
                f"import subprocess,sys; subprocess.run([sys.executable,'-c',{child!r}])", encoding="utf-8"
            )
            with patch("quantumn.web.rd.ROOT", root), patch("quantumn.web.rd.interpreter", return_value=sys.executable):
                running = self.client.post("/api/rd/jobs", json={"mode": "replay"}).json()
                try:
                    deadline = time.monotonic() + 10
                    while not port_file.exists() and time.monotonic() < deadline:
                        time.sleep(.05)
                    port = int(port_file.read_text())
                    active_url = "/api/rd/runs/replay/" + running["run_id"]
                    directory = self.root / "outputs/rdagent_etf" / running["run_id"]
                    directory.mkdir(parents=True)
                    self.assertTrue(self.client.get(active_url).json()["can_pause"])
                    self.assertEqual(self.client.post(active_url + "/pause").json()["status"], "paused")
                    self.assertTrue(self.client.get(active_url).json()["can_resume"])
                    queued = self.client.post("/api/rd/jobs", json={"mode": "replay"}).json()
                    url = "/api/rd/runs/replay/" + queued["run_id"]
                    self.assertTrue(self.client.get(url).json()["can_stop"])
                    self.assertFalse(self.client.get(url).json()["can_pause"])
                    self.assertIn(queued["run_id"], {r["id"] for r in self.client.get("/api/rd/runs").json()})
                    cancelled = self.client.post(url + "/stop").json()
                    self.assertEqual(cancelled["status"], "cancelled")
                    self.assertNotIn("started_at", cancelled)
                finally:
                    self.client.post(f"/api/jobs/{running['id']}/stop")
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                job = self.client.get(f"/api/jobs/{running['id']}").json()
                if job["status"] == "cancelled":
                    break
                time.sleep(.05)
            self.assertEqual(job["status"], "cancelled")
            self.assertLessEqual(job["started_at"], job["finished_at"])
            with socket.socket() as probe:
                probe.settimeout(.3)
                self.assertNotEqual(probe.connect_ex(("127.0.0.1", port)), 0)
            record = self.client.get("/api/rd/runs/replay/" + running["run_id"]).json()
            self.assertEqual(record["status"], "cancelled")

    def test_stop_selected_cli_run_checks_identity(self):
        import psutil
        folder = self.root/"outputs/rdagent_fin_quant/20261125T161600Z_12345678"
        folder.mkdir(parents=True)
        (folder/"run.json").write_text('{"status":"running"}')
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            script = project/"scripts/run_rd_quant.py"
            script.parent.mkdir()
            heartbeat = folder / "heartbeat"
            worker = ("import time\nfrom pathlib import Path\n"
                      f"with Path({str(heartbeat)!r}).open('ab', buffering=0) as f:\n"
                      " while True:\n  f.write(b'.')\n  time.sleep(.02)\n")
            script.write_text(f"import subprocess,sys\nsubprocess.run([sys.executable, '-c', {worker!r}])")
            proc = subprocess.Popen([sys.executable, str(script), "--output-dir", str(folder)])
            try:
                identity = dict(pid=proc.pid, started=psutil.Process(proc.pid).create_time(), cwd=tmp)
                url = "/api/rd/runs/fin_quant/" + folder.name
                with patch("quantumn.web.rd.ROOT", project):
                    (folder/"runner.json").write_text(json.dumps({**identity, "started":0}))
                    self.assertFalse(self.client.get(url).json()["can_stop"])
                    self.assertEqual(self.client.post(url+"/stop").status_code, 409)
                    self.assertEqual(self.client.post(url+"/pause").status_code, 409)
                    (folder/"runner.json").write_text(json.dumps(identity))
                    self.assertTrue(self.client.get(url).json()["can_stop"])
                    deadline = time.monotonic() + 5
                    while not heartbeat.exists() and time.monotonic() < deadline:
                        time.sleep(.02)
                    for _ in range(2):
                        self.assertEqual(self.client.post(url+"/pause").json()["status"], "paused")
                    size = heartbeat.stat().st_size
                    time.sleep(.15)
                    self.assertEqual(heartbeat.stat().st_size, size)
                    # A new web service can reattach to the CLI run by its recorded identity.
                    other = TestClient(create_app(self.root / "configs/research.toml"))
                    self.assertTrue(other.get(url).json()["can_resume"])
                    self.assertEqual(next(r for r in other.get("/api/rd/runs").json()
                                          if r["id"] == folder.name)["status"], "paused")
                    self.assertEqual(other.post(url+"/resume").json()["status"], "running")
                    deadline = time.monotonic() + 3
                    while heartbeat.stat().st_size == size and time.monotonic() < deadline:
                        time.sleep(.02)
                    self.assertGreater(heartbeat.stat().st_size, size)
                    self.assertEqual(other.post(url+"/pause").json()["status"], "paused")
                    self.assertEqual(self.client.post(url+"/stop").json()["status"], "cancelled")
                    proc.wait(timeout=4)
                    self.assertFalse(self.client.get(url).json()["can_stop"])
                    self.assertFalse(self.client.get(url).json()["can_resume"])
            finally:
                if proc.poll() is None:
                    for child in psutil.Process(proc.pid).children(recursive=True):
                        child.kill()
                    proc.kill()
                proc.wait()

    def test_rd_partial_review_keeps_backtest_accessible(self):
        from subprocess import CompletedProcess

        self.assertEqual(self.client.get("/api/rd/runs").status_code, 200)
        self.assertEqual(self.client.post("/api/rd/jobs", json={"rounds": 4}).status_code, 422)

        def simulate(job_id, cmd, **kwargs):
            self.assertIn("--trading-review", cmd)
            directory = Path(cmd[cmd.index("--output-dir") + 1])
            directory.mkdir(parents=True)
            (directory / "run.json").write_text('{"status":"review_failed"}')
            (directory / "报告.md").write_text("量化回测已保存", encoding="utf-8")
            return CompletedProcess(cmd, 1)

        with patch("quantumn.web.rd.interpreter", return_value=sys.executable), patch("quantumn.web.service.JobManager.run_process", side_effect=simulate):
            response = self.client.post("/api/rd/jobs", json={"question": "比较减仓条件", "trading_review": True})
            self.assertEqual(response.status_code, 202)
            task = response.json()
            deadline = time.monotonic() + 5
            while task["status"] in ("queued", "running") and time.monotonic() < deadline:
                time.sleep(.05)
                task = self.client.get("/api/jobs/" + task["id"]).json()
        self.assertEqual(task["status"], "completed", task)
        base = "/api/rd/runs/explore/" + task["result"]["run_id"]
        self.assertEqual(self.client.get(base).json()["status"], "review_failed")
        self.assertIn("量化回测", self.client.get(base + "/files/report").text)
        self.assertEqual(self.client.get(base + "/files/chart").status_code, 404)
        self.assertEqual(self.client.get(base + "/files/run.json").status_code, 422)

    def test_rd_requires_trading_for_new_research(self):
        from subprocess import CompletedProcess

        self.assertEqual(self.client.post("/api/rd/jobs", json={"mode": "fin_quant", "strategy_mode": "reports"}).status_code, 422)
        self.assertIn("csi300", self.client.get("/api/rd/markets").json())
        self.assertEqual(self.client.post("/api/rd/jobs", json={"mode":"fin_quant","symbols":["SH588170"]}).status_code, 422)
        window = Mock(DEFAULT_CUTOFF="2026-09-15", DEFAULT_END="2026-10-30")
        window.account_sessions.return_value = ["2026-09-15", "2026-10-30"]
        window.validate_window.side_effect = ValueError("截止日期顺序无效")
        with patch("quantumn.web.rd.research_window", return_value=window):
            self.assertEqual(self.client.get("/api/rd/calendar").json()["sessions"][-1], "2026-10-30")
            self.assertEqual(self.client.post("/api/rd/jobs", json={"cutoff":"2026-10-30","end":"2026-09-15"}).status_code, 422)
        window.validate_window.side_effect = None
        for task in ("fin_quant", "explore"):
            self.assertEqual(self.client.post("/api/rd/jobs", json={"mode": task, "strategy_mode":"independent"}).status_code, 422)
        for payload, mode in (({"ticker":"588170","cutoff":"2026-09-15","end":"2026-10-30"}, "joint"),
                              ({"strategy_mode": "reports","report_as_of":"2026-11-20"}, "reports"),
                              ({"mode": "fin_quant"}, "joint"),
                              ({"mode": "fin_quant", "symbols":["SH600000"]}, "joint"),
                              ({"mode": "fin_quant", "ticker":"588170"}, "joint"),
                              ({"mode": "fin_quant", "ticker":"588170", "opening_gap": True, "use_history":True,
                                "training": {"direction": "factor", "trainer": "ridge"}}, "joint")):
            with self.subTest(mode=mode), patch("quantumn.web.rd.research_window", return_value=window), \
                    patch("quantumn.web.rd.interpreter", return_value=sys.executable) as lookup, \
                    patch("quantumn.web.service.JobManager.run_process", return_value=CompletedProcess([], 0)) as run:
                job = self.client.post("/api/rd/jobs", json=payload).json()
                deadline = time.monotonic() + 5
                while job["status"] in ("queued", "running") and time.monotonic() < deadline:
                    time.sleep(.02)
                    job = self.client.get("/api/jobs/" + job["id"]).json()
                self.assertEqual(job["status"], "completed")
                cmd = run.call_args.args[1]
                self.assertEqual("--opening-gap" in cmd, payload.get("opening_gap", False))
                self.assertEqual("--use-history" in cmd, payload.get("use_history", False))
                if payload.get("symbols"):
                    self.assertEqual(cmd[cmd.index("--symbols")+1], "SH600000")
                self.assertEqual(cmd[cmd.index("--strategy-mode") + 1], mode)
                for k in ("ticker", "cutoff", "end", "report_as_of"):
                    if k in payload:
                        flag = "--etf" if k == "ticker" and payload.get("mode") == "fin_quant" else "--" + k.replace("_", "-")
                        self.assertEqual(cmd[cmd.index(flag) + 1], payload[k])
                partner = mode in ("joint", "reports")
                self.assertEqual("--trading-python" in cmd, partner)
                self.assertEqual("--reports-db" in cmd, partner)
                self.assertNotIn("--trading-review", cmd)
                self.assertEqual(lookup.call_count, 2 if partner else 1)

    def test_official_rd_job_and_saved_trace(self):
        from subprocess import CompletedProcess

        delivery = {"status":"partial", "facts":[{"id":"E-aa:before_pct", "text":"样本中有 121 个高开日"}],
                    "sections":[{"kind":"hypothesis", "text":"高开缺口可能与回落有关"}],
                    "pending":["对照相近缺口的交易日"],
                    "handoffs":[{"target":"RD","text":"比较两组收益","evidence_ids":["E-aa"]}]}
        receipt = {"evidence_id":"E-aa", "request":{"tool":"get_research_feed"},
                   "result":{"result":{"feed":"funddata", "data":{"nav":[
                       {"date":"2026-08-20", "unit_nav":1.0, "premium_pct":None},
                       {"date":"2026-08-21", "unit_nav":1.1, "premium_pct":0.0}]}}}}
        def finish(job_id, cmd, **kwargs):
            self.assertTrue(cmd[1].endswith("run_rd_quant.py"))
            self.assertIn("--question=低波动因子", cmd)
            self.assertEqual(cmd[cmd.index("--rounds") + 1], "2")
            folder = Path(cmd[cmd.index("--output-dir") + 1])
            folder.mkdir(parents=True)
            (folder / "run.json").write_text(json.dumps({
                "status": "completed", "strategy_mode": "joint", "partner_proposal": {"idea": "比较低波动组"},
                "experiments": [{"hypothesis": "低波动", "decision": False}],
                "research_rounds": [
                    {"round":1, "trading_team":{"reports":{"news_analyst_v2":"第一轮旧版交稿"}}},
                    {"round":2, "trading_queries":[receipt], "trading_team":{"role_deliveries":{"market_analyst_v2":delivery}}}],
            }), encoding="utf-8")
            return CompletedProcess(cmd, 0)

        with patch("quantumn.web.rd.interpreter", return_value=sys.executable), \
                patch("quantumn.web.service.JobManager.run_process", side_effect=finish):
            job = self.client.post("/api/rd/jobs", json={"mode": "fin_quant", "question": "低波动因子", "rounds": 2}).json()
            rid = job["run_id"]
            deadline = time.monotonic() + 5
            while job["status"] in ("queued", "running") and time.monotonic() < deadline:
                time.sleep(.02)
                job = self.client.get("/api/jobs/" + job["id"]).json()
        self.assertEqual(job["status"], "completed", job)
        detail = self.client.get("/api/rd/runs/fin_quant/" + rid).json()
        self.assertEqual(detail["experiments"][0]["decision"], False)
        self.assertEqual(detail["partner_proposal"]["idea"], "比较低波动组")
        old, current = detail["research_rounds"]
        self.assertNotIn("role_deliveries", old["trading_team"])
        self.assertEqual(current["trading_team"]["role_deliveries"]["market_analyst_v2"], delivery)
        coverage = current["trading_queries"][0]["receipt_coverage"]["series"]["nav"]
        self.assertEqual(coverage["window"], ["2026-08-20","2026-08-21"])
        self.assertEqual(coverage["values_by_field"], {"unit_nav":2,"premium_pct":1})
        history = self.client.get("/api/rd/runs").json()
        self.assertEqual(next(item for item in history if item["id"] == rid)["strategy_mode"], "joint")

    def test_stage_resume_is_pinned_to_stopped_source(self):
        rid = "20251216T073417Z_aaabbbcc"
        root = self.root / "outputs/rdagent_fin_quant" / rid
        session = root / "trace/__session__/0"
        session.mkdir(parents=True)
        (session/"1_coding").write_bytes(b"checkpoint fixture")
        request = dict(mode="fin_quant",resume_from=rid,resume_stage="1_coding")
        meta = dict(status="running",research_rounds=[dict(round=1,proposal={"idea":"x"})],
                    training_effective={"trainer":"ridge"})
        (root/"run.json").write_text(json.dumps(meta))
        self.assertEqual(self.client.post("/api/rd/jobs",json=request).status_code,409)
        (root/"cancelled").touch()
        detail = self.client.get("/api/rd/runs/fin_quant/"+rid).json()
        self.assertEqual(detail["timeline"]["resume_stage"],"1_coding")
        self.assertEqual(self.client.post("/api/rd/jobs",json=dict(request,resume_stage="0_direct_exp_gen")).status_code,409)
        with patch("quantumn.web.rd.interpreter",return_value=sys.executable), \
                patch("quantumn.web.service.JobManager.run_process",return_value=subprocess.CompletedProcess([],0)) as launch:
            job = self.client.post("/api/rd/jobs",json=request).json()
            for _ in range(100):
                if self.client.get("/api/jobs/"+job["id"]).json()["status"]=="completed":
                    break
                time.sleep(.02)
            cmd = launch.call_args.args[1]
            self.assertEqual(cmd[cmd.index("--resume-stage")+1],"1_coding")
            self.assertEqual(cmd[cmd.index("--checkpoint-round")+1],"1")
            self.assertNotEqual(job["run_id"],rid)

    def test_manager_recheck_is_limited_to_interrupted_manager(self):
        rid="20261217T081426Z_6d7d3291"
        root=self.root/"outputs/rdagent_fin_quant"/rid
        root.mkdir(parents=True)
        data=dict(status="failed",protocol_type="opening_gap",review_period="valid",
                  error="Trading 研究图中断：研究经理未交付有效提案：核验失败",
                  research_rounds=[dict(trading_team=dict(earlier_reports={"research_manager_v2":"初稿"}),
                                        trading_queries=[dict(result={})])])
        (root/"run.json").write_text(json.dumps(data))
        url="/api/rd/runs/fin_quant/"+rid
        req=dict(mode="fin_quant",recheck_trading_from=rid)
        self.assertTrue(self.client.get(url).json()["can_recheck_manager"])
        self.assertEqual(self.client.post("/api/rd/jobs",json=dict(req,rounds=2)).status_code,422)
        data["research_rounds"][0]["rd_queries"]=[dict(result={})]
        (root/"run.json").write_text(json.dumps(data))
        self.assertEqual(self.client.post("/api/rd/jobs",json=req).status_code,409)

    def test_review_export_and_late_resume(self):
        rid = "20261217T080000Z_abcddcba"
        root = self.root/"outputs/rdagent_fin_quant"/rid
        session = root/"trace/__session__/0"
        session.mkdir(parents=True)
        (session/"3_feedback").write_bytes(b"RDAGENT_SIGNED_PICKLE_V1\n"+b"x"*40)
        meta=dict(status="failed",training_effective={"trainer":"ridge"},
                  research_rounds=[dict(round=1,proposal={"idea":"x"})],
                  experiments=[dict(decision=True,account={"gain_pp":1})])
        (root/"run.json").write_text(json.dumps(meta))
        url="/api/rd/runs/fin_quant/"+rid
        self.assertEqual(self.client.get(url+"/reviews/1").status_code,404)
        self.assertEqual(self.client.get(url).json()["timeline"]["resume_stage"],"3_feedback")
        (root/"reviews").mkdir()
        (root/"reviews/1.json").write_text('{"round":1}')
        meta.update(status="completed",frozen_evaluation=dict(round=1,gain_pp=-1))
        (root/"run.json").write_text(json.dumps(meta))
        item=self.client.get(url).json()["experiments"][0]
        self.assertEqual(item["holdout_status"],"扣费后落后基线")
        self.assertEqual(self.client.get(item["archive_url"]).json(),{"round":1})

    def test_resume_pins_completed_round_and_rejects_changed_settings(self):
        from subprocess import CompletedProcess
        rid = "20251124T010000Z_eeeeeeee"
        root = self.root / "outputs/rdagent_fin_quant" / rid
        root.mkdir(parents=True)
        req = dict(mode="fin_quant", resume_from=rid, rounds=2)
        self.assertEqual(self.client.post("/api/rd/jobs", json=req).status_code, 409)
        saved = root / "trace/__session__/0/4_record"
        saved.parent.mkdir(parents=True)
        saved.touch()
        self.assertEqual(self.client.post("/api/rd/jobs", json=req).status_code, 409)
        saved.write_bytes(b"complete checkpoint fixture")
        self.assertEqual(self.client.post("/api/rd/jobs", json={**req, "use_history":True}).status_code, 422)
        with patch("quantumn.web.rd.interpreter", return_value=sys.executable), \
                patch("quantumn.web.service.JobManager.run_process", return_value=CompletedProcess([],0)) as launch:
            job = self.client.post("/api/rd/jobs", json=req).json()
            for _ in range(100):
                if self.client.get("/api/jobs/" + job["id"]).json()["status"] == "completed":
                    break
                time.sleep(.02)
            cmd = launch.call_args.args[1]
            self.assertIn("--trading-python", cmd)
            self.assertEqual(cmd[cmd.index("--checkpoint-round")+1], "1")
            self.assertEqual(cmd[cmd.index("--resume-from")+1], rid)
            self.assertNotEqual(job["run_id"], rid)

    def test_resume_first_round_saved_queries(self):
        rid = "20261201T010000Z_abcdef12"
        folder = self.root / "outputs/rdagent_fin_quant" / rid
        folder.mkdir(parents=True)
        req = dict(mode="fin_quant", research_from=rid)
        self.assertEqual(self.client.post("/api/rd/jobs", json=req).status_code, 409)
        record = dict(research_signature="digest", rd_queries=[{"request": {"tool": "lookup_news"}}],
                      rd_search={"batches": 2})
        (folder / "run.json").write_text(json.dumps(dict(protocol_type="opening_gap", status="failed",
                                                        research_rounds=[record])))
        self.assertEqual(self.client.post("/api/rd/jobs", json={**req, "rounds": 5}).status_code, 422)
        with patch("quantumn.web.rd.interpreter", return_value=sys.executable), \
                patch("quantumn.web.service.JobManager.run_process", return_value=subprocess.CompletedProcess([],0)) as launch:
            job = self.client.post("/api/rd/jobs", json=req).json()
            for _ in range(100):
                if self.client.get("/api/jobs/" + job["id"]).json()["status"] == "completed":
                    break
                time.sleep(.02)
            cmd = launch.call_args.args[1]
            self.assertEqual(cmd[cmd.index("--research-from")+1], rid)
            self.assertNotEqual(job["run_id"], rid)

    def test_history_matches_scope_and_skips_inherited_rounds(self):
        from quantumn.rd_history import matching_history
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i, (ticker, horizon) in enumerate([("588170",1),("588170",3),("515050",1)]):
                folder = root / f"2026112{i}T010000Z_aaaaaaaa"
                folder.mkdir()
                meta = dict(status="completed", ticker=ticker, market=ticker, inherited_rounds=1,
                            training_effective={"horizon":horizon},
                            experiments=[{}, {"decision":False, "reason":"未改善", "metrics":"IC=-0.02"}])
                (folder / "run.json").write_text(json.dumps(meta))
            rows = matching_history(root/"20261125T000000Z_aaaa0000","588170","588170",1)
            self.assertEqual([(e["round"],e["reason"]) for e in rows], [(2,"未改善")])

    def test_official_training_request_reaches_runner(self):
        from subprocess import CompletedProcess
        options = dict(direction="factor", trainer="ridge", validation="rolling", tuning={"alpha": 0.25},
                       horizon=3, retain_pct=25, threshold_bp=-5)
        payload = dict(mode="fin_quant", ticker="588170", rounds=4, strategy_mode="joint", training=options)
        with patch("quantumn.web.rd.interpreter", return_value=sys.executable), \
                patch("quantumn.web.service.JobManager.run_process", return_value=CompletedProcess([], 0)) as run:
            response = self.client.post("/api/rd/jobs", json=payload)
            self.assertEqual(response.status_code, 202)
            job = response.json()
            for _ in range(100):
                if self.client.get("/api/jobs/" + job["id"]).json()["status"] == "completed":
                    break
                time.sleep(.02)
            cmd = run.call_args.args[1]
            settings = json.loads(cmd[cmd.index("--training-options") + 1])
            self.assertEqual(settings["tuning"]["alpha"], .25)
            self.assertEqual(settings["validation"], "rolling")
            self.assertEqual(cmd[cmd.index("--rounds") + 1], "4")
        for invalid in (dict(train_pct=80, valid_pct=20), dict(validation="rolling"),
                        dict(trainer="group", tuning={"C": 2})):
            with self.subTest(invalid=invalid):
                self.assertEqual(self.client.post("/api/rd/jobs", json={**payload, "training":invalid}).status_code, 422)

    def test_official_progress_before_results_and_after_stop(self):
        from types import SimpleNamespace
        from scripts.rd_progress import ProgressStorage

        rid = "20261124T015000Z_bbbbbbbb"
        folder = self.root / "outputs" / "rdagent_fin_quant" / rid
        folder.mkdir(parents=True)
        (folder / "run.json").write_text(json.dumps(dict(status="running", stage="RD 实验", ticker="588170", rounds=3, experiments=[])))
        store = ProgressStorage(folder)
        store.start(SimpleNamespace(record={"message": "Start Loop 0, Step 0: direct_exp_gen"}))
        store.log(SimpleNamespace(action="factor", hypothesis="成交集中", reason="测试"),
                  tag="Loop_0.direct_exp_gen.hypothesis generation.123")
        store.log([SimpleNamespace(name="集中度", description="成交额占比", factor_formulation="x/y")],
                  tag="Loop_0.direct_exp_gen.experiment generation.123")
        data = self.client.get("/api/rd/runs/fin_quant/" + rid).json()
        self.assertEqual(data["ticker"], "588170")
        by_kind = {event["kind"]:event for event in data["progress"]["events"]}
        self.assertEqual(by_kind["start"]["round"], 1)
        self.assertEqual(by_kind["proposal"]["value"]["text"], "成交集中")
        self.assertEqual(by_kind["tasks"]["value"][0]["formula"], "x/y")
        (folder / "cancelled").touch()
        stopped = self.client.get("/api/rd/runs/fin_quant/" + rid).json()
        self.assertEqual(stopped["status"], "cancelled")
        self.assertEqual(stopped["last_recorded_stage"], "RD 实验")
        self.assertEqual(stopped["progress"], data["progress"])

    def test_existing_comparison_and_preview_pagination(self):
        comparisons = self.client.get("/api/comparisons").json()
        self.assertTrue(comparisons)
        comparison = self.client.get(f"/api/comparisons/{comparisons[0]['id']}")
        self.assertEqual(comparison.status_code, 200)
        payload = comparison.json()
        self.assertGreaterEqual(len(payload["runs"]), 2)
        self.assertGreater(len(payload["runs"][0]["series"]), 10)
        run_id = payload["runs"][0]["id"]
        preview = self.client.get(f"/api/runs/{run_id}/tables/trades?limit=2&offset=1").json()
        self.assertEqual(len(preview["rows"]), 2)
        self.assertGreater(preview["total"], 2)
        self.assertIn("side", preview["columns"])
        self.assertEqual(self.client.get(f"/api/runs/{run_id}/download/trades").status_code, 200)

    def test_optional_factor_diagnostics_are_available_only_when_saved(self):
        identifier = self.client.get("/api/comparisons").json()[0]["id"]
        runs = self.client.get(f"/api/comparisons/{identifier}").json()["runs"]
        by_name = {run["summary"]["config"]["name"]: run for run in runs}
        with_values = by_name["low_volatility_20"]
        self.assertIn("factor_values", with_values["tables"])
        self.assertNotIn("factor_values", by_name["momentum_20"]["tables"])
        run_id = with_values["id"]
        preview = self.client.get(
            f"/api/runs/{run_id}/tables/factor_values?day=2024-01-03"
        ).json()
        self.assertEqual(preview["total"], 1)
        self.assertEqual(preview["rows"][0]["symbol"], "SH600001")
        self.assertEqual(self.client.get(f"/api/runs/{run_id}/download/factor_values").status_code, 200)

    def test_invalid_paths_and_input_are_rejected(self):
        self.assertEqual(self.client.get("/api/runs/does_not_exist").status_code, 404)
        self.assertEqual(self.client.get("/api/comparisons/does_not_exist").status_code, 404)
        body = {
            "start": "2024-01-01", "end": "2024-12-31", "evaluation_start": "2024-07-01",
            "variants": [{"factor": "momentum", "window": 20}, {"factor": "momentum", "window": 20}],
        }
        self.assertEqual(self.client.post("/api/jobs", json=body).status_code, 400)
        body["variants"][1] = {"factor": "unknown", "window": 20}
        self.assertEqual(self.client.post("/api/jobs", json=body).status_code, 400)
        body["variants"][1] = {"factor": "low_volatility", "window": 20}
        body["end"] = "2027-01-01"
        self.assertEqual(self.client.post("/api/jobs", json=body).status_code, 400)


if __name__ == "__main__":
    unittest.main()
