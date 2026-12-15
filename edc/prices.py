"""Daily close-to-close returns from cached Yahoo chart JSON."""
import json
import os
from datetime import datetime
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")


def load_returns(path):
    """Return {date: simple return} from a Yahoo v8 chart JSON file, or None."""
    if not os.path.exists(path):
        return None
    try:
        res = json.load(open(path))["chart"]["result"][0]
        ts = res["timestamp"]
        adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose")
        close = adj or res["indicators"]["quote"][0]["close"]
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    days = [datetime.fromtimestamp(t, NY).date() for t in ts]
    out, prev = {}, None
    for d, c in zip(days, close):
        if c is None:
            prev = None
            continue
        if prev is not None:
            out[d] = c / prev - 1
        prev = c
    return out


def calendar(spy_path):
    """Trading days = dates SPY has a close."""
    res = json.load(open(spy_path))["chart"]["result"][0]
    return sorted(datetime.fromtimestamp(t, NY).date() for t in res["timestamp"])
