import io
import json
import sys
import pytest
from quantumn.orchestration.professional import assess, specialist_lead, primary_query, repeated_sections
from quantumn.orchestration.registry import deep_specialists
from pathlib import Path
from unittest.mock import Mock
from quantumn.tools.session import registry

TRADING = Path(__file__).resolve().parents[1]/"engines/trading"
with pytest.MonkeyPatch.context() as imports:
    imports.syspath_prepend(str(TRADING))
    from cli.local_etf_research import analyze
    from cli.quant_research_tools import QuantResearchTools
    from cli.quant_completion import quant_turn, packet_for_role, RoleReplyError

def graph(fund, invalid=False, on_call=None):
    code="588170" if fund else "SH688012"
    end="2026-08-31"
    scope=dict(ticker=code,as_of=end+"T23:59:59+08:00",news=[],research={"question":"研究量价变化能否预测波动"})
    catalog=registry()
    if not fund:
        catalog.update(research_universe=dict(custom=True),training_bars=dict(fields=["close"],optional_symbol=dict(examples=[code])))
    tools=QuantResearchTools(dict(funds=[code] if fund else [],train=["2026-08-01",end],tools=catalog,cutoff=scope["as_of"]),io.StringIO())
    def invoke(role,name,args,**kwargs):
        return dict(kind='market_query',dataset_title='行情',receipt="e-01",count=1,tool=name,rows=[dict(date=end,close=3.2)],status='success')
    tools.invoke=invoke
    def complete(system,user,*,recovery,specs=(),**kw):
        role=recovery['role']
        if on_call:
            on_call(role)
        key=next(iter(recovery["shared_queries"]))
        text=f"观察：材料中可以确认收盘价。依据 [{key}]"
        if role=="research_manager_v2":
            if invalid:
                key="E-ffffffffffff"
            text=json.dumps(dict(decision="propose",hypothesis="用历史波动预测未来回报",control="固定仓位",falsifier="扣费收益不改善",evidence_ids=[key]),ensure_ascii=False)
        post=Mock()
        post.return_value.status_code=200
        post.return_value.json.return_value=dict(choices=[dict(finish_reason="stop",message=dict(content=text))])
        return quant_turn("url",{},"model",{},system,recovery,specs,post=post,record=lambda x:None)
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(TRADING))
        result=analyze(scope,"deep",complete,quant_tools=tools)
    return result


@pytest.mark.parametrize("fund,expected", [(True,15),(False,14)])
@pytest.mark.parametrize("workers", [1,3])
def test_graph_roles(fund, expected, workers, monkeypatch):
    monkeypatch.setenv("QUANTUMN_ANALYST_WORKERS", str(workers))
    result = graph(fund)
    deliveries = result["role_deliveries"]
    assert len(deliveries)==expected
    assert all(d["assessment"]["state"]=="linked" for d in deliveries.values())
    assert deliveries["research_manager_v2"]["sections"][0]["evidence_ids"]
    assert deliveries["bear"]["assessment"]["repeated_with"]
    assert len(deep_specialists())==7


def test_analysts_overlap_and_debate_waits(monkeypatch):
    from threading import Barrier, Lock
    gate = Barrier(2, timeout=10)
    seen = set()
    lock = Lock()

    def on_call(role):
        with lock:
            first_pair = len(seen)<2 and role not in seen
            if role == "bull":
                assert len(seen) >= 7
            seen.add(role)
        if first_pair:
            gate.wait()

    monkeypatch.setenv("QUANTUMN_ANALYST_WORKERS", "2")
    graph(True, on_call=on_call)
    assert "bull" in seen


def test_unknown_manager_reference_is_reviewed_and_rejected():
    with pytest.raises(RoleReplyError,match="无对应回执"):
        graph(True,invalid=True)


def test_explicit_reads_reach_model_intact():
    original = {"text":"开头"+"完整材料"*2100+"末尾"}
    page = {"rows":[dict(date="2026-08-01",title="公告"*900)]}
    packet = packet_for_role(dict(role="news_analyst_v2", evidence=[
        dict(tool="market_original",id="E-doc",result=original),
        dict(tool="market_page",id="E-page",result=page)]))
    assert [r["result"] for r in packet["recent_role_queries"]]==[page,original]


def test_delivery_quality_is_distinct_from_status():
    delivery = dict(status="complete",sections=[dict(evidence_ids=[])],pending=[])
    assert assess(delivery,{})["state"]=="unlinked"
    delivery["sections"][0]["evidence_ids"]=["E-x"]
    for name,result,expected in [
            ("market_query",dict(rows=[],gap="无记录"),"coverage_only"),
            ("market_page",dict(rows=[dict(close=1)]),"page_only"),
            ("market_query",dict(rows=[dict(close=1)]),"linked")]:
        assert assess(delivery,{"E-x":dict(name=name,result=result)})["state"]==expected


def test_relevant_title_can_trigger_a_single_document_read():
    role = "news_analyst_v2"
    evidence = dict(name="stock_news", roles=[role],request=dict(tool="stock_news"),
                    result=dict(receipt="abc",items=[
                        {"公告标题":"业绩预告","date":"2026-08-02","document_id":"wanted"},
                        {"公告标题":"更换地址","date":"2026-08-05","document_id":"other"}]))
    records = {"E-a":evidence}
    lead = specialist_lead(role,records,"业绩预告能否提供线索",["market_original"])
    assert lead["request"]["arguments"]["document_id"]=="wanted"
    records["E-b"]=dict(name="market_original",roles=[role])
    assert specialist_lead(role,records,"业绩预告",["market_original"]) is None


def test_shared_reference_with_different_prose_is_not_a_repeat():
    def delivery(text):
        return dict(sections=[dict(kind="observation",text=text+" [E-same]")])
    assert repeated_sections(delivery("需核对成交时点"),{"bull":delivery("需核对价格口径")}) == []


def test_specialists_select_data_only_for_explicit_single_stock():
    examples = ["SZ000001"]
    catalog = dict(registry(),research_universe=dict(custom=True),
                   training_bars=dict(optional_symbol=dict(examples=examples)))
    def select(role):
        return primary_query(role,catalog,[],["2026-08-01","2026-08-31"])
    assert select("news_analyst_v2")[1]["dataset"]=="disclosures"
    assert select("market_analyst_v2")[1]["dataset"]=="daily"
    assert select("sector")[1]["dataset"]=="industry"
    assert select("fundamentals_analyst_v2")[1]["dataset"]=="income"
    examples.append("SH600519")
    assert select("sector") is None
