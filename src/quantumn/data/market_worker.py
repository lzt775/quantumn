"""AKShare adapter. Executed by the configured Trading interpreter, without a model."""
from contextlib import redirect_stdout
import json
import sys


def issuer_frame(tool, code, start, end):
    import akshare as ak

    if tool == "news":
        return ak.stock_news_em(symbol=code)
    if tool == "disclosures":
        return ak.stock_zh_a_disclosure_report_cninfo(
            symbol=code, market="沪深京", start_date=start.replace("-", ""), end_date=end.replace("-", ""))
    raise ValueError(tool)


def fetch(tool, symbol, start, end):
    import akshare as ak

    code = symbol[2:]
    if tool in ("news", "disclosures"):
        return issuer_frame(tool, code, start, end)
    if tool == "holdings":
        return ak.fund_portfolio_hold_em(symbol=code, date=start[:4])
    if tool == "us_daily":
        return ak.stock_us_hist_sina(symbol=symbol,period="daily",adjust="")
    if tool == "business":
        return ak.stock_zygc_em(symbol=symbol)
    if tool == "industry":
        from datetime import date
        return ak.stock_industry_change_cninfo(symbol=code,start_date="19900101",
                                               end_date=date.today().strftime("%Y%m%d"))
    statement = {"income": "利润表", "balance": "资产负债表", "cashflow": "现金流量表"}[tool]
    return ak.stock_financial_report_sina(symbol=symbol.lower(), indicator=statement)


if __name__ == "__main__":
    with redirect_stdout(sys.stderr):
        frame = fetch(*sys.argv[1:])
        result = frame.to_json(orient="records", date_format="iso", force_ascii=False)
    print(result)
