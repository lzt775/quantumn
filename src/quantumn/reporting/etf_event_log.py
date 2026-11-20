"""Auditable event observations from one research run, without market outcomes."""
from datetime import datetime


def event_log(bundle, archive_read_at, news_read_at):
    """Timestamps are observation bounds for this run, never inferred from publication."""
    entries = []
    urls = set()
    titles = set()
    cutoff = datetime.fromisoformat(bundle["as_of"])
    holdings = (bundle.get("disclosed_holdings") or {}).get("holdings", [])

    def add(item, obtained, category, source, family=""):
        published = datetime.fromisoformat(item["published"])
        if published.tzinfo is None or published > cutoff:
            return
        title = item["title"].strip()
        duplicate = (source and source in urls) or title in titles
        text = title + item.get("detail", "") + item.get("excerpt", "")
        linked = [h["name"] for h in holdings if h.get("name") and h["name"] in text]
        entries.append(dict(title=title, source=source, published=published.isoformat(),
                            obtained_by=obtained, family=family, stage=item.get("stage", ""),
                            status="重复记录" if duplicate else category, named_holdings=linked,
                            detail=item.get("detail", ""), session=item.get("session", "")))
        urls.add(source)
        titles.add(title)

    for e in bundle.get("attribution_events", []):
        stage = e["stage"]
        category = "已登记事实"
        if stage in ("媒体解读", "盘中报道"):
            category = "已知事件后续报道"
        elif stage == "盘后报道":
            category = "待核实线索"
        add(e, archive_read_at, category, e["source"], e["family"])
    for n in bundle.get("news", []):
        add(n, n.get("obtained_at", news_read_at), "待核实线索", n.get("url", ""))
    return sorted(entries, key=lambda e: e["published"])


def decision_events(rows, previous_freeze, freeze):
    """Filter each event on when it was public AND retrieved. Times are aware."""
    return [e for e in rows if previous_freeze < datetime.fromisoformat(e["published"]) <= freeze
            and datetime.fromisoformat(e["obtained_by"]) <= freeze]
