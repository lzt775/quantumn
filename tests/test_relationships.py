from unittest.mock import patch, Mock

import pytest

from quantumn.data.relationships import parse_partners, validate_weights
from quantumn.orchestration.graph import execute
from quantumn.orchestration.router import Request, plan
from quantumn.tools.market import query


def test_partners():
    html = """<title>长江电力(600900)</title><div id="provider">
      <a class="operateTab" tag="0">2025-12-31</a>
      <div class="bd"><div class="m_tab_content">
      <table><thead><tr><th>客户名称</th><th>销售额</th><th>占比</th></tr></thead><tbody>
      <tr><td>客户一</td><td>5亿</td><td>50%</td></tr>
      <tr><td>中国南方电网有限责任公司</td><td>3亿</td><td>30%</td></tr>
      </tbody></table></div></div></div>"""
    rows = parse_partners(html, "SH600900", "test")
    assert [r["identity"] for r in rows] == ["匿名", "列明名称"]
    assert rows[0]["reported_name"] == "客户一" and rows[1]["ratio_pct"] == 30
    for bad in (html.replace("30%", "60%"), html.replace('tag="0"', 'tag="1"')):
        with pytest.raises(ValueError):
            parse_partners(bad, "SH600900", "test")


def test_weights_reject_inconsistent_batches():
    first = dict(date="2025-02-28", symbol="SH600900", weight_pct=50)
    second = dict(first, symbol="SZ000001")
    validate_weights([first, second])
    for bad in (first, dict(second, weight_pct=30), dict(second, date="2025-03-31")):
        with pytest.raises(ValueError):
            validate_weights([first, bad])


@patch("quantumn.data.relationships.requests.get")
@patch("xlrd.open_workbook")
def test_archive(book, get, tmp_path):
    sheet = book.return_value.sheet_by_index.return_value
    sheet.ncols, sheet.nrows = 10, 2
    sheet.cell_value.return_value = "权重(%)weight"
    sheet.row_values.return_value = [20250331, 950125, "", "", 1, "平安银行", "",
                                     "深圳证券交易所", "", 100]
    get.return_value = Mock(content=b"snapshot")
    root = tmp_path / "qlib"
    early = query(root, "weights", "SH588170", "2025-01-01", "2025-03-30")
    assert early["status"] == "outside_coverage" and not early["rows"]
    result = query(root, "weights", "CSI950125", "2025-03-31", "2025-03-31", "weight_archive")
    assert result["rows"][0]["symbol"] == "SZ000001"
    assert result["quality"][0]["total_pct"] == 100
    get.assert_called_once()


@patch("quantumn.orchestration.graph.query")
def test_drill(fetch, tmp_path):
    req = Request(question="查588170跟踪指数成分权重及供应商", start="2025-01-01", end="2025-12-31", depth=1)
    fetch.side_effect = [dict(tool="weights", symbol="SH588170", rows=[
        dict(symbol="SH600900", date="2025-01-31", weight_pct=80),
        dict(symbol="SH688012", date="2025-02-28", weight_pct=25),
        dict(symbol="SZ000001", date="2025-02-28", weight_pct=75)]),
        dict(tool="counterparties", symbol="SZ000001", rows=[])]
    execute(tmp_path, req, plan(req), None, lambda _: None)
    assert [c.args[1:3] for c in fetch.call_args_list] == [
        ("weights", "SH588170"), ("counterparties", "SZ000001")]
    assert plan(req.model_copy(update={"question":"查588170持仓权重"}))["tools"] == ["holdings"]
