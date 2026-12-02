"""Replay an archived ETF analyst-to-manager handoff in the tradingagents-cn environment.

The default injects an empty second section. Live mode replaces the scripted model
answers with up to six provider calls; all market data still comes from the archive.
"""

import argparse
import copy
import hashlib
import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import requests
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
ANALYST = "etf_analyst_v2"
MANAGER = "research_manager_v2"


def run(source, trading, mode):
    sys.path[:0] = [str(ROOT / "src"), str(trading.resolve())]
    path = (source / "run.json" if source.is_dir() else source).resolve()
    raw = path.read_bytes()
    archive = json.loads(raw)
    ticker = str(archive.get("ticker", ""))
    if archive.get("protocol_type") != "opening_gap" or not re.fullmatch(r"[0-9]{6}", ticker):
        raise ValueError("请选择含单只 ETF 代码的竞价研究档案")
    brief = dict(archive["research_context"], round=1, previous_hypothesis=None)
    brief.pop("tools", None)
    rows = [e for e in archive["research_rounds"][0]["trading_queries"] if e["role"] == ANALYST]
    by_request = {json.dumps(e["request"], sort_keys=True): e for e in rows}
    if (
        not rows
        or len(by_request) != len(rows)
        or rows[0]["request"] != {"tool": "auction_segments", "arguments": {}}
    ):
        raise ValueError("需要以竞价分段统计开头的产品角色第一轮去重回执")
    name = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + f"_{mode}_{uuid4().hex[:8]}"
    folder = ROOT / "outputs" / "trading_delivery_checks" / "role_handoff_acceptance" / name
    folder.mkdir(parents=True)
    os.environ["TRADINGAGENTS_LOG_DIR"] = str(folder / "trading_logs")
    os.environ["LOG_TRACE_PATH"] = str(folder / "trace")
    from cli.local_etf_research import analyze, model_request_options
    from cli.quant_completion import (
        ManagerAbstained,
        RoleReplyError,
        log_call,
        quant_turn,
    )
    from cli.quant_research_tools import QuantResearchTools
    if __package__:
        from .rd_proposal_tools import READ_EVIDENCE_TOOL, read_evidence
    else:
        from rd_proposal_tools import READ_EVIDENCE_TOOL, read_evidence

    from quantumn.auction_role_facts import report_conflicts, role_facts

    facts = role_facts({e["evidence_id"]: e for e in rows})
    key = next((key for key in facts if key.endswith(":before_pct")), None)
    if not key:
        raise ValueError("源档案缺少开盘到约 09:35 的回执事实")
    data = {
        "mode": mode,
        "source": str(path),
        "archive_sha256": hashlib.sha256(raw).hexdigest(),
        "receipts": [],
        "receipt_reads": [],
        "accepted_events": [],
        "calls": [],
        "model_requests": 0,
        "skipped_roles": [],
        "question": brief["question"],
        "graph_mode": "deep",
        "controls": "工具调用和结果按原档回放，其他角色显式跳过；不启动 RD 或回测。"
        "partial 全离线。live 使用真实产品角色和经理，最多发出六次模型请求。",
    }
    cfg = {}
    if mode == "live":
        cfg = {**dotenv_values(trading / ".env", encoding="utf-8-sig"), **os.environ}
        if not all(cfg.get(k) for k in ("ETF_LLM_BASE_URL", "ETF_LLM_MODEL")):
            raise ValueError("live 模式需要 Trading 本地模型配置")
        data["model"] = cfg["ETF_LLM_MODEL"]
    endpoint = cfg.get("ETF_LLM_BASE_URL", "").rstrip("/") + "/chat/completions"
    headers = {"Authorization": "Bearer " + cfg["ETF_LLM_API_KEY"]} if cfg.get("ETF_LLM_API_KEY") else {}
    options = model_request_options(cfg)
    print(f"验收目录 {folder}", flush=True)

    class Toolkit:
        recheck = None
        excerpt = staticmethod(QuantResearchTools.excerpt)

        def __init__(self):
            self.funds = [ticker]
            self.catalog = {entry["request"]["tool"]: {} for entry in rows}
            self.schemas = {
                name: {"type": "function", "function": {"name": name, "parameters": {"type": "object"}}}
                for name in self.catalog
            }
            reader = QuantResearchTools(dict(tools={"read_evidence": READ_EVIDENCE_TOOL},
                                            cutoff=brief["cutoff"], funds=[ticker]), sys.stdout)
            self.schemas.update(reader.schemas)
            self.catalog.update(reader.catalog)

        def names(self, role):
            if role == ANALYST:
                return list(self.catalog)
            return ["read_evidence"] if role == MANAGER else []

        def preflight(self, role):
            if role == ANALYST and len(rows) > 1 and rows[1]["request"]["tool"] == "get_etf_fundamentals":
                q = rows[1]["request"]
                return q["tool"], q["arguments"]

        def invoke(self, role, name, args, **kwargs):
            request_key = json.dumps({"tool": name, "arguments": args}, sort_keys=True)
            if name == "read_evidence":
                data["receipt_reads"].append(dict(role=role, **args))
                if request_key not in by_request:
                    return read_evidence(args, {"trading_queries": rows})
            assert role == ANALYST
            entry = by_request[request_key]
            data["receipts"].append(entry["evidence_id"])
            return entry["result"]

        def emit(self, event, **fields):
            if fields.get("role") in (ANALYST, MANAGER) and event not in ("query", "role"):
                data["accepted_events"].append(copy.deepcopy(dict(event=event, **fields)))
                if event == "report" and fields["role"] == MANAGER:
                    data["manager_report"] = fields["text"]

    selection = False
    first_delivered = False

    def mock_reply(text):
        resp = Mock(status_code=200)
        resp.json.return_value = {"choices": [{"finish_reason": "stop", "message": {"content": text}}]}
        return resp

    def complete(system, user, specs=(), history=(), unavailable=None, recovery=None, **kwargs):
        nonlocal selection, first_delivered
        role = recovery["role"]
        if role not in (ANALYST, MANAGER):
            data["skipped_roles"].append(role)
            raise RoleReplyError("此验收仅覆盖产品分析师与经理")
        if role == ANALYST and not selection:
            selection = True
            calls = [
                {
                    "type": "function",
                    "id": str(i),
                    "function": {
                        "name": e["request"]["tool"],
                        "arguments": json.dumps(e["request"]["arguments"]),
                    },
                }
                for i, e in enumerate(rows)
                if e["evidence_id"] not in data["receipts"]
            ]
            if calls:
                return {"role": "assistant", "tool_calls": calls}
        if role == MANAGER:
            data["manager_received"] = {
                "upstream": recovery["upstream"].get(ANALYST),
                "structured": recovery.get("upstream_deliveries", {}).get(ANALYST),
            }
            print(
                "manager received",
                data["manager_received"]["structured"].get("status")
                if data["manager_received"]["structured"]
                else None,
                flush=True,
            )

        def post(url, **request):
            nonlocal first_delivered
            messages = request["json"]["messages"]
            if role == MANAGER:
                raw = messages[1]["content"].split("\n", 1)[1].lstrip()
                packet, _ = json.JSONDecoder().raw_decode(raw)
                data["manager_provider_etf"] = packet.get("upstream_deliveries", {}).get(ANALYST)
            elif "analyst_input" not in data:
                packet, _ = json.JSONDecoder().raw_decode(messages[1]["content"].split("\n", 1)[1].lstrip())
                data["analyst_input"] = dict(facts=list(packet["fact_references"]),
                                             receipts=packet["receipt_ids_by_tool"])
            if mode == "partial" and role == ANALYST:
                if not any(r["evidence_id"] == key for r in data["receipt_reads"]):
                    response = Mock(status_code=200)
                    response.json.return_value = {"choices": [{"finish_reason": "tool_calls", "message": {"tool_calls": [
                        {"id": "open_receipt", "type": "function", "function": {"name": "read_evidence",
                         "arguments": json.dumps({"evidence_id": key})}}]}}]}
                    return response
                if first_delivered:
                    return mock_reply("")
                first_delivered = True
                return mock_reply(
                    f"假设：高开幅度相近时，若竞价量能偏弱，随后回落可能更明显。该条件尚待分组检验 [{key}]。\n证伪条件：同费用下相对逢高开减仓没有改善。\n下一问：持仓分化是否能提供反例？"
                )
            if mode == "partial" and role == MANAGER:
                return mock_reply(
                    json.dumps(
                        {
                            "decision": "propose",
                            "hypothesis": f"{ticker}高开时，仅依据竞价结束前可见的前日量能，量能偏弱时小幅减仓。",
                            "control": "对比前日量能偏弱与偏强的高开交易日。",
                            "falsifier": "扣费差无改善",
                        }
                    )
                )
            if data["model_requests"] >= 6:
                raise RuntimeError("real call budget reached")
            data["model_requests"] += 1
            return requests.post(url, **request)

        def record(e):
            row = dict(e, source="injected" if mode == "partial" else "real")
            log_call(row)
            data["calls"].append(row)
            print(role, e["section"], e["attempt"], e.get("status"), e.get("finish_reason"), flush=True)

        return quant_turn(
            endpoint,
            headers,
            cfg.get("ETF_LLM_MODEL", "offline"),
            options,
            system,
            recovery,
            [tool for tool in specs if tool["function"]["name"] == "read_evidence"],
            unavailable,
            post=post,
            record=record,
        )

    try:
        result = analyze(
            {"ticker": ticker, "as_of": brief["cutoff"], "news": [], "research": brief},
            "deep",
            complete,
            quant_tools=Toolkit(),
        )
        data["deliveries"] = result.get(
            "role_deliveries", result.get("research_audit", {}).get("role_deliveries", {})
        )
    except ManagerAbstained as exc:
        data["manager_abstained"] = str(exc)
    except RoleReplyError as exc:
        data["delivery_error"] = str(exc)
        raise
    finally:
        report = data.get("manager_report", "")
        data["manager_outcome"] = (
            "abstained"
            if data.get("manager_abstained")
            else "proposed"
            if report.startswith("假设：")
            else "no_proposal"
        )
        controls = next((line for line in report.splitlines() if line.startswith("实验固定对照：")), "")
        data["both_fixed_controls"] = all(term in controls for term in (ticker, "原组合", "逢高开减仓"))
        hypothesis = report.splitlines()[:1]
        codes = re.findall(r"(?<!\d)(?:SH|SZ)?(\d{6})(?!\d)", hypothesis[0] if hypothesis else "")
        data["switched_research_subject"] = bool(
            hypothesis and hypothesis[0].startswith("假设") and codes and ticker not in codes
        )
        data["invalid_claim_checks"] = {
            s: report_conflicts(s, facts)
            for s in (
                f"开盘到约09:35一共35分钟 [{key}]。",
                f"回落完全由机构抛售引起 [{key}]。",
                f"假设：高开后的回落可能与机构卖出有关，材料缺少逐笔数据，需另行验证 [{key}]。",
            )
        }
        (folder / "acceptance.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8"
        )
    # Current preflight may read an archived receipt before the replay asks for it.
    # Compare IDs with multiplicity so omissions, substitutions and repeats still fail.
    assert sorted(data["receipts"]) == sorted(e["evidence_id"] for e in rows)
    role = data["manager_received"]["structured"]
    assert role and role["facts"]
    compact = data["manager_provider_etf"]
    assert compact and compact["status"] == role["status"] and compact["facts"]
    if mode == "partial":
        assert key in data["analyst_input"]["facts"] and any(r["evidence_id"] == key for r in data["receipt_reads"])
        assert role["status"] == "partial" and role["pending"] and role["sections"], role
        assert data["manager_outcome"] == "proposed"
    assert data["manager_outcome"] in ("proposed", "abstained")
    if data["manager_outcome"] == "proposed":
        assert data["both_fixed_controls"], "经理交给 RD 的提案缺少固定对照账户"
    assert not data["switched_research_subject"], "manager proposed an unrelated research subject"
    wrong_time, unsupported, hypothetical = data["invalid_claim_checks"].values()
    assert wrong_time and unsupported and not hypothetical
    outcome = (
        "经理已交提案，含两个固定对照"
        if data["manager_outcome"] == "proposed"
        else "经理主动弃权，未交提案"
    )
    print(
        f"回执 {len(rows)} 条，分析师 {role['status']}，交接 {len(role['facts'])} 项事实，"
        f"模型输入节选 {len(compact['facts'])} 项，真实请求 {data['model_requests']} 次。{outcome}。"
    )


if __name__ == "__main__":
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="回放正式竞价实验中的产品分析师到经理的交接")
    parser.add_argument("source", type=Path, help="源实验目录或其中的 run.json")
    parser.add_argument(
        "--mode",
        choices=["partial", "live"],
        default="partial",
        help="默认 partial 离线注入第二节失败；live 调用真实模型",
    )
    parser.add_argument(
        "--trading-root",
        type=Path,
        default=Path(os.getenv("TRADINGAGENTS_CN_ROOT", ROOT.parent / "TradingAgents-CN")),
    )
    args = parser.parse_args()
    run(args.source, args.trading_root, args.mode)
