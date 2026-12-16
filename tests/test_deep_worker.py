"""Exercise the real API, subprocess, checkpoint and chat client against localhost."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient
from quantumn.web.app import create_app


class Endpoint(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append(body)
        call = len(self.server.requests) == 1
        message = dict(role="assistant",content="核对结束")
        if call:
            message.update(content=None,tool_calls=[dict(id="lookup",type="function",
                function=dict(name="investigate",arguments=json.dumps(dict(tool="members"))))])
        data = dict(id="fixture",object="chat.completion",created=1,model=body["model"],
                    choices=[dict(index=0,message=message,finish_reason="tool_calls" if call else "stop")],
                    usage=dict(prompt_tokens=9,completion_tokens=3,total_tokens=12))
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())


class DeepWorkerTest(TestCase):
    def test_end_to_end(self):
        server = ThreadingHTTPServer(("127.0.0.1",0),Endpoint)
        server.requests = []
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        env = dict(ETF_LLM_MODEL="local-fixture",ETF_LLM_API_KEY="fixture",
                   ETF_LLM_BASE_URL=f"http://127.0.0.1:{server.server_port}/v1",NO_PROXY="127.0.0.1,localhost")
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,env):
            root = Path(tmp)
            (root/"configs").mkdir()
            config = root/"configs/research.toml"
            config.write_bytes(Path("configs/research.toml").read_bytes())
            from quantumn.config import load_config
            data = load_config(config).data_dir
            (data/"calendars").mkdir(parents=True)
            (data/"instruments").mkdir()
            (data/"calendars/day.txt").write_text("2026-01-05\n2026-01-06\n")
            (data/"instruments/csi300.txt").write_text("SH600519 2026-01-05 2026-01-06\n")
            with TestClient(create_app(config)) as client:
                request = dict(mode="deep_research",question="核对SH000300成分",tools=["members"],
                               start="2026-01-05",end="2026-01-06")
                job = client.post("/api/research/jobs",json=request).json()
                path = "/api/investigations/"+job["investigation"]
                for _ in range(160):
                    detail = client.get(path).json()
                    if detail["status"] not in ("queued","running"):
                        break
                    time.sleep(.25)
                self.assertEqual(detail["status"],"completed",detail)
                key, = detail["result"]["receipts"]
                receipt = client.get(path+"/receipts/"+key).json()
                self.assertEqual(receipt["rows"][0]["symbol"],"SH600519")
                self.assertEqual(client.post(path+"/resume").status_code,409)
                usage = client.get("/api/usage/"+job["id"]).json()
                self.assertEqual(usage["totals"]["prompt_tokens"],18)
                self.assertEqual(usage["calls"][0]["role"],"planner")
                tools = [t["function"]["name"] for t in server.requests[0]["tools"]]
                self.assertNotIn("execute",tools)
                self.assertIn("task",tools)
                self.assertIn("write_todos",tools)
