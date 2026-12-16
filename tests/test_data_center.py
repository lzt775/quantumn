import json
from unittest.mock import Mock, patch

import pytest

from quantumn.data.news_history import eastmoney_page, announcements
from quantumn.data.source_documents import read_document, register, resolve_url
from quantumn.tools.market import query


@patch("quantumn.data.news_history.requests.get")
def test_page_and_highlight_removal(get):
    row = dict(date="2026-08-01 13:54:22", code="123", title="新闻<em>标题</em>", content="摘要")
    get.return_value.text = "cb("+json.dumps(dict(code=0,result={"cmsArticleWebOld":[row]}))+")"
    rows = eastmoney_page("SH688012", 4)
    opts = json.loads(get.call_args.kwargs["params"]["param"])
    assert opts["param"]["cmsArticleWebOld"]["pageIndex"] == 4
    assert rows[0]["新闻标题"] == "新闻标题"
    assert rows[0]["date"] == "2026-08-01"


@patch("quantumn.data.news_history.requests.get")
def test_disclosure_paging_and_code(get):
    def response(code, stock):
        row = dict(art_code=code, codes=[dict(stock_code=stock)], notice_date="2026-08-01", title="公告")
        r = Mock()
        r.json.return_value = dict(data=dict(total_hits=51, list=[row]))
        return r
    get.side_effect = [response("AN123", "000001"),response("AN124", "688012")]
    rows = announcements("SH688012","2026-08-01","2026-08-31")
    assert len(rows)==1 and "AN124" in rows[0]["公告链接"]


@patch("quantumn.data.source_documents.download")
@patch("quantumn.tools.market.fetch")
def test_sources_merging_and_original_fallback(fetch, download, tmp_path):
    day = "2026-08-01"
    a = {"date":day,"公告标题":"公告","公告链接":"https://www.cninfo.com.cn/new/disclosure/detail?announcementId=123"}
    b = {"date":day,"公告标题":"中微公司:公告","公告链接":"https://data.eastmoney.com/notices/detail/688012/AN123.html"}
    fetch.side_effect = [[a],[b]]
    root = tmp_path/"qlib"
    r = query(root,"disclosures","SH688012",day,day)
    assert r["data_quality"]["corroborated_titles"] == 1 and r["count"] == 1
    assert r["followups"][0]["tool"] == "news"
    ref = r["rows"][0]["document_id"]
    download.side_effect = [TimeoutError(), ("https://pdf.dfcfw.com/pdf/H2_AN123_1.pdf", b"%PDF-test")]
    with patch("quantumn.data.source_documents.extract",return_value=["甲","乙"]):
        assert read_document(root,ref)["next_page"] == 2
    assert read_document(root,ref,2)["text"] == "乙"
    assert download.call_count == 2
    with pytest.raises(ValueError):
        read_document(root,ref,3)
    with pytest.raises(ValueError):
        read_document(root,"unknown")


@patch("quantumn.data.source_documents.download")
def test_html_receipt_and_task_boundaries(download,tmp_path):
    from quantumn.orchestration.investigator import Workspace
    from quantumn.orchestration.router import Request
    row = {"date":"2026-08-01","新闻标题":"新闻","新闻链接":"https://finance.eastmoney.com/a/123.html"}
    root = tmp_path/"qlib"
    register(root,"SH688012",[row])
    download.return_value=(row["新闻链接"],"<div id='ContentBody'>正文<script>无关</script></div>".encode())
    req = Request(question="查688012新闻",mode="deep_research",start="2026-08-01",end="2026-08-31")
    ws = Workspace(tmp_path,root,req)
    ws.register("e-a",dict(tool="news",rows=[row]))
    assert "error" in ws.read_original("e-b",row["document_id"])
    assert ws.read_original("e-a",row["document_id"])["text"]=="正文"
    assert resolve_url("https://elsewhere.invalid/a",row["date"]) is None


@patch("quantumn.runtime.model_settings",return_value={"TUSHARE_TOKEN":"fixture"})
@patch("quantumn.data.relationships.requests.post")
def test_monthly_history_cache_and_gaps(post, settings, tmp_path):
    root = tmp_path/"qlib"
    def result(items):
        r=Mock()
        r.json.return_value=dict(code=0,data=dict(fields=["index_code","con_code","trade_date","weight"],items=items))
        return r
    post.side_effect=[result([["000300.SH","600900.SH","20250131",100]]),result([])]
    packet=query(root,"weights","SH000300","2025-01-01","2025-02-28","tushare")
    assert packet["missing_months"]==["2025-02"]
    assert packet["rows"][0]["symbol"]=="SH600900"
    assert "fixture" not in json.dumps(packet)
    offline=query(root,"weights","SH000300","2025-01-01","2025-01-31","weight_archive")
    assert offline["rows"] == packet["rows"]
    assert post.call_count == 2


@patch("quantumn.runtime.model_settings",return_value={})
def test_missing_permission(settings,tmp_path):
    packet=query(tmp_path/"qlib","weights","SH000300","2025-01-01","2025-01-31","tushare")
    assert packet["status"]=="permission_denied"
    assert not packet["rows"]


@patch("quantumn.tools.market.fetch")
def test_no_artificial_event_coverage(fetch,tmp_path):
    fetch.side_effect = [TimeoutError(),[]]
    packet = query(tmp_path/"qlib","news","SH688012","2026-08-01","2026-08-31")
    assert packet["data_quality"]["failed_sources"] == ["eastmoney"]
    assert "coverage_pct" not in packet["data_quality"]
    assert packet["followups"][0]["tool"]=="disclosures"


@patch("quantumn.data.macro.fed_dates",return_value=[])
@patch("quantumn.tools.market.fetch")
def test_archive_and_yoy_have_separate_units(fetch, fed, tmp_path):
    root = tmp_path/"qlib"
    (root/"calendars").mkdir(parents=True)
    (root/"calendars/day_future.txt").write_text("2026-11-10\n2026-11-11")
    row = dict(date="2026-11-10",title="美国 2026-10 CPI")
    fetch.side_effect = [[dict(row,detail="季调环比 0.4%",source="archive")],
                         [dict(row,reference_month="2026-10",cpi_yoy_pct=None,source="eastmoney")]]
    result = query(root,"macro","SH000300","2026-11-10","2026-11-10")
    assert result["count"] == 1
    assert result["missing_yoy_months"] == ["2026-10"]
    assert result["rows"][0]["detail"] == "季调环比 0.4%"
    assert result["rows"][0]["cpi_yoy_pct"] is None


@patch("quantumn.tools.market.fetch")
def test_date_only_cpi_never_same_session(fetch,tmp_path):
    root = tmp_path/"qlib"
    (root/"calendars").mkdir(parents=True)
    (root/"calendars/day_future.txt").write_text("2026-11-10\n2026-11-11")
    fetch.return_value = [dict(date="2026-11-10",title="美国 CPI",reference_month="2026-10",
                               cpi_yoy_pct=0,source="eastmoney")]
    result = query(root,"macro","SH000300","2026-11-10","2026-11-10","eastmoney")
    assert result["rows"][0]["session"] == "2026-11-11"
    assert result["missing_yoy_months"] == []
