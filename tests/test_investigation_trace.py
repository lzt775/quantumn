import json
import unittest

from scripts.rd_proposal_tools import collect_evidence
from scripts.rd_trading_team import record_team_event


class InvestigationTrace(unittest.TestCase):
    def test_intent_is_not_a_tool_argument_or_cache_key(self):
        search = {}
        plans = []
        request = {"tool": "training_bars", "arguments": {"symbol": "A"}}
        choices = iter([{"queries": [dict(request, purpose=p) for p in ("核对价格", "同一价格")]},
                        {"queries": [], "evidence_ids": ["RD-1"], "reason": "已核对"}])

        def execute(batch):
            self.assertEqual(batch, [request])
            return [dict(request=request, result={"rows": [{"date": "2025-01-01", "close": 10}]})]

        rows = collect_evidence({}, lambda _: json.dumps(next(choices)), execute,
                                search_log=search, on_plan=lambda: plans.append(search["active_batch"]))
        self.assertEqual(plans[0]["requests"], [dict(request=request, purpose="核对价格")])
        self.assertNotIn("active_batch", search)
        self.assertEqual(rows[0]["purpose"], "核对价格")
        self.assertEqual(search["relied_on"], ["RD-1"])

    def test_shared_access_is_distinct_from_new_calls(self):
        record = {"trading_team": {}, "trading_queries": []}
        for role in ("a", "b", "b"):
            record_team_event(record, dict(type="usage", evidence_id="E-1", role=role, trigger="model"))
        self.assertEqual(len(record["trading_team"]["receipt_uses"]["E-1"]), 2)
        self.assertFalse(record["trading_queries"])
