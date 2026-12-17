"""Shared point-in-time inputs for account ETF experiments."""
import pandas as pd
from quantumn.data.macro import archive


def event_features(dates, *, auction, events=None):
    """First local decision strictly after publication, never before the archived session."""
    cutoff = "09:25" if auction else "15:00"
    clock = pd.to_datetime([f"{d} {cutoff}" for d in dates]).tz_localize("Asia/Shanghai")
    categories = {"美国通胀":"uscpievent", "美国利率":"usrateevent"}
    result = pd.DataFrame(0., index=dates, columns=list(categories.values()))
    for item in archive() if events is None else events:
        field = categories.get(item["category"])
        if not field or not item.get("published") or not item.get("session"):
            continue
        published = pd.Timestamp(item["published"])
        if published.tzinfo is None or item["session"] < dates[0]:
            continue
        i = max(dates.searchsorted(item["session"]), clock.searchsorted(published, side="right"))
        if i < len(dates):
            result.at[dates[i], field] += 1
    return result


def peer_features(adjusted, ticker, *, auction):
    """Keep the actual calendar; never backfill missing peer prices."""
    prices = adjusted.drop(columns=[ticker])
    if auction:
        prices = prices.shift(1)
    result = {}
    for code, series in prices.items():
        result["peer" + code] = series
    return pd.DataFrame(result, index=adjusted.index)


def describe(frame):
    peers = [key for key in frame.columns if key.startswith("peer")]
    return dict({key: "Split-adjusted close of SH" + key[4:] +
            " at the last completed session (already aligned; use percentage changes for relative strength)."
            for key in peers},
            uscpievent="Archived US CPI announcements first observable at this decision. Zero means no archive match, not proof of no event.",
            usrateevent="Archived Fed decisions first observable at this decision. Partial archive; count, not direction. Retrospective publication alignment only.")
