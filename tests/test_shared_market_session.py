from datetime import datetime
from unittest.mock import Mock, patch

import pytest

from quantumn.tools.market import TOOLS
from quantumn.tools.session import MarketSession, PUBLIC, preview, registry
from quantumn.research_followups import evidence_link, next_lead
from scripts.rd_etf_tools import ETFResearchAccess
from scripts.rd_proposal_tools import planner_prompt, prompt_evidence, query_tools, usable_receipt

START = "2026-08-01"
END = "2026-08-31"
CUTOFF = datetime.fromisoformat(END+"T23:59:59+08:00")


def sample(root, dataset, symbol, start, end, source):
    rows = [dict(date=end,close=i) for i in range(12)]
    if dataset=="holdings":
        rows = [{"date":end,"股票代码":"688012"}]
    if dataset=="news":
        rows = [{"date":end,"发布时间":end+" "+clock,"document_id":clock}
                for clock in ("00:00","09:11","09:25","09:26")]
    return dict(tool=dataset, symbol=symbol, window=[start,end], status="success",
                count=len(rows),rows=rows,attempts=[])


def test_registry_and_pagination(tmp_path):
    spec = registry()
    assert set(spec)==set(PUBLIC)
    assert set(spec["market_query"]["arguments"]["properties"]["dataset"]["enum"])==set(TOOLS)
    fetch = Mock(side_effect=sample)
    session = MarketSession(tmp_path,["588170"],START,CUTOFF,fetch=fetch)
    packet = session.search("daily","588170")
    assert session.search("daily","588170.SH") is packet
    fetch.assert_called_once()
    assert preview(preview(packet))["next_offset"]==5
    view = session.invoke("market_page",dict(receipt=packet["receipt"],offset=5,count=4))
    assert view["next_offset"]==9 and view["rows"][0]["close"]==5
    assert len(packet["rows"])==12
    assert session.search("daily","588170",source="sina")["receipt"] != packet["receipt"]
    with pytest.raises(ValueError):
        session.invoke("market_page",dict(receipt=packet["receipt"],offset=12))


def test_scope_and_auction(tmp_path):
    session = MarketSession(tmp_path,["588170"],START,CUTOFF,fetch=sample)
    with pytest.raises(ValueError):
        session.search("news","688012")
    parent = session.search("holdings","588170")
    packet = session.search("news","688012")
    assert packet["derived_from"]["receipt"]==parent["receipt"]
    with pytest.raises(ValueError):
        session.search("news","688012",event_day=END)
    with pytest.raises(ValueError):
        session.search("holdings","588170",event_day=END)
    with pytest.raises(ValueError):
        session.search("daily","588170",end="2026-09-01")
    with pytest.raises(ValueError):
        session.search("daily","588170",start="2020-01-01")
    assert session.search("daily","588170",event_day=END)["window"][1]=="2026-08-30"


def test_joint_planner_sees_same_cutoff_and_reuses_full_results(tmp_path):
    with patch.object(ETFResearchAccess,"call",return_value={}):
        access = ETFResearchAccess(None,None,tmp_path/"db",[],CUTOFF,symbols=["SH688012"],start=START)
    access.market.fetch = Mock(side_effect=sample)
    catalog = dict(access.catalog,auction_segments={})
    def run(tool,**args):
        return query_tools([dict(tool=tool,arguments=args)],catalog,provider=None,python=None,
                           database=None,tickers=[],etf_tools=access)[0]
    event = run("market_query",dataset="news",symbol="688012",end=END)
    assert event["request"]["arguments"]["event_day"]==END
    assert [r["document_id"] for r in event["result"]["rows"]]==["09:11","09:25"]
    assert not usable_receipt(run("market_original",receipt=event["result"]["receipt"],document_id="09:26"))
    result = run("market_query",dataset="daily",symbol="688012")
    digest = prompt_evidence([result])[0]["result"]
    assert digest["next_offset"]==5 and len(digest["rows"])==5
    extra = run("market_page",receipt=digest["receipt"],offset=5)
    assert len(extra["result"]["rows"])==7 and not usable_receipt(extra)
    assert evidence_link([result], extra["request"])["parent"]==result["request"]
    access.market.receipts.clear()
    access.restore([result])
    assert len(run("market_page",receipt=digest["receipt"],offset=5)["result"]["rows"])==7
    assert access.market.fetch.call_count==2


def test_offline_and_permitted_tools(tmp_path):
    session = MarketSession(tmp_path,["SH688012"],START,CUTOFF,online=False,fetch=sample)
    assert session.search("local","688012")["count"]==12
    with pytest.raises(ValueError):
        session.search("daily","688012")
    session = MarketSession(tmp_path,["SH688012"],START,CUTOFF,tools=["news"],fetch=sample)
    with pytest.raises(ValueError):
        session.search("daily","688012")


def test_legacy_issuer_receipt_and_followups(tmp_path):
    session = MarketSession(tmp_path,["SH688012"],START,CUTOFF,fetch=sample)
    result = session.attach_events("stock_news",dict(symbol="688012",cutoff=CUTOFF.isoformat(),
                                   items=[dict(document_id="doc",date=END)]))
    with patch("quantumn.tools.session.read_document",return_value={"text":"原文"}) as read:
        assert session.original(result["receipt"],"doc")["text"]=="原文"
        with pytest.raises(ValueError):
            session.original(result["receipt"],"other")
        read.assert_called_once()
    request = dict(tool="market_query",arguments=dict(dataset="news",symbol="SH688012",start=START))
    packet = dict(followups=[dict(tool="disclosures",symbol="SH688012",reason="核对公告")])
    lead = next_lead([dict(request=request,result=packet)],PUBLIC,None,"news_analyst_v2")
    assert lead["request"]["arguments"]==dict(dataset="disclosures",symbol="SH688012",start=START)


def test_planner_keeps_market_directory_when_details_do_not_fit():
    import json
    entries = [dict(request=dict(tool="market_query"), evidence_id=f"E-{i}",
                    result=dict(kind="market_query",receipt=f"e-{i}",tool=k,symbol="SH688012",
                                window=[START,END],count=1,rows=[dict(description="长资料"*3000)]))
               for i,k in enumerate(TOOLS)]
    prompt = planner_prompt(dict(tools=registry(), observations=entries), 22000)
    assert len(prompt)<=22000
    data = json.loads(prompt)
    assert len(data["observations"]) < len(TOOLS)
    assert {fields[1] for fields in data["market_receipts"].values()} == set(TOOLS)
