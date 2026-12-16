import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from quantumn.model_gateway import acting_as, chat_post, policy, usage_report


class GatewayTest(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Path(directory.name)/"calls.sqlite3"
        self.config = self.db.with_suffix(".toml")
        self.config.write_text("""
[trading]
timeout = 12
retries = 1
[trading.roles.news]
model = "fixture"
temperature = 0.1
[prices.fixture]
input = 1
output = 3
[rd.roles.coding]
model = "openai/test"
timeout = 15
""")
        override = patch.dict(os.environ, QUANTUMN_RUN_ID="trial", QUANTUMN_TRACE_DB=str(self.db),
                              QUANTUMN_MODELS_CONFIG=str(self.config))
        override.start()
        self.addCleanup(override.stop)

    @patch("quantumn.model_gateway.time.sleep")
    @patch("quantumn.model_gateway.requests.post")
    def test_retry_and_cost(self, post, sleep):
        reply = Mock(status_code=200,ok=True)
        reply.json.return_value = dict(choices=[dict(finish_reason="stop")],
                                       usage=dict(prompt_tokens=10,completion_tokens=2))
        post.side_effect = [Mock(ok=False,status_code=429),reply]
        chat_post("trading","news","test",json={"model":"original","messages":["private"]},
                  headers={"Authorization":"secret"})
        self.assertEqual(post.call_args.kwargs["timeout"],(10,12))
        self.assertEqual(post.call_args.kwargs["json"]["model"],"fixture")
        report = usage_report(self.db,"trial")
        self.assertEqual(report["count"],2)
        self.assertEqual(report["totals"]["estimated_usd"],16/1e6)
        self.assertEqual(report["totals"]["estimated_usd_missing"],1)
        self.assertNotIn("secret",json.dumps(report))
        self.assertNotIn("private",json.dumps(report))
        self.assertEqual(usage_report(self.db,"other")["count"],0)
        self.assertNotIn("model",policy("trading","index"))

    def test_rd_model(self):
        root = Path(__file__).resolve().parents[1]
        with patch("sys.path",[str(root/"engines/rd"),*__import__("sys").path]), patch.dict(
                os.environ,LITELLM_LOCAL_MODEL_COST_MAP="True"):
            from rdagent.oai.backend import litellm as rd
        backend = object.__new__(rd.LiteLLMAPIBackend)
        reply = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="test"),finish_reason="stop")],
                                usage=SimpleNamespace(prompt_tokens=5,completion_tokens=1))
        with acting_as("Loop_0.coding"), patch.object(rd,"completion",return_value=reply) as post, \
             patch.object(rd.LITELLM_SETTINGS,"chat_stream",False), \
             patch.object(rd,"completion_cost",return_value=0),patch.object(rd,"token_counter",return_value=1), \
             patch.object(rd,"logger") as logger:
            logger._tag = ""
            content,_ = backend._create_chat_completion_inner_function([dict(role="user",content="test")])
        self.assertEqual(content,"test")
        self.assertEqual(post.call_args.kwargs["model"],"openai/test")
        self.assertEqual(post.call_args.kwargs["timeout"],15)
        report = usage_report(self.db,"trial")
        self.assertEqual(report["totals"]["prompt_tokens"],5)
        self.assertIsNone(report["totals"]["estimated_usd"])
