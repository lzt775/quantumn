"""Local research dashboard. Opening the page never starts a provider or model call."""
from datetime import datetime, timezone
import json
import re

from fastapi import HTTPException

from quantumn.data.etf_research import INDEX
from quantumn.data.etf_sessions import market_cache


def add_workspace(app, store, jobs, investigations):
    root = store.output_root.resolve()
    archive = root / "research_queries"

    def save_query(job_id, plan, request, result):
        archive.mkdir(exist_ok=True,parents=True)
        path = archive/(job_id+".json")
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(id=job_id,plan=plan,request=request.model_dump(mode="json"),
                                       status="completed",result=result),ensure_ascii=False,allow_nan=False),encoding="utf8")
        tmp.replace(path)
        return result

    @app.get("/api/research/archive/{job_id}")
    def archived(job_id: str):
        if not re.fullmatch("[a-f0-9]{12}",job_id):
            raise HTTPException(404,"找不到查询记录")
        path = archive/(job_id+".json")
        if not path.is_file():
            raise HTTPException(404,"找不到查询记录")
        return json.loads(path.read_bytes())

    @app.get("/api/research/market")
    def prices():
        cache = market_cache(root)
        series = {}
        for ticker, index in INDEX.items():
            nav = cache["nav"].get(ticker,{})
            rows = []
            for day, session in sorted(cache["sessions"].items()):
                quote = session.get(ticker) or {}
                if quote.get("close"):
                    rows.append(dict(date=day, close=quote["close"], amount=quote.get("amount_cny"),
                                     nav=nav.get(day,{}).get("unit_nav")))
            series[ticker] = dict(index=index, rows=rows[-30:])
        return dict(series=series,checked_at=cache.get("checked_at"),warnings=cache.get("warnings",[]))

    @app.get("/api/research/activity")
    def activity():
        rows = []
        with jobs.lock:
            current = {key:{k:v for k,v in job.items() if k in ("id","created_at","status","plan","stage","ticker","mode")}
                       for key,job in jobs.jobs.items() if job.get("plan",{}).get("engine")=="tools" or job.get("etf_task")}
        for job in current.values():
            if job.get("plan") or job["status"]!="completed":
                rows.append(dict(job,engine="tools" if job.get("plan") else "trading"))
        for path in archive.glob("*.json"):
            if path.stem in current:
                continue
            try:
                data = json.loads(path.read_bytes())
                rows.append(dict(id=path.stem,plan=data["plan"],engine="tools", status="completed",
                                 created_at=datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()))
            except (OSError, ValueError, KeyError):
                continue
        for path in investigations.root.glob("*/request.json"):
            try:
                rid = path.parent.name
                detail = investigations.detail(rid)
                rows.append(dict(id=rid, engine="deepagents",status=detail["status"],plan=detail["request"],
                                 created_at=datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()))
            except (OSError,ValueError,HTTPException):
                continue
        return sorted(rows,key=lambda r:r["created_at"],reverse=True)

    return save_query
