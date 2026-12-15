"""Pure logic: turn SEC filing records into one earnings event per company-quarter.

A filing record is a dict with keys form, filingDate (YYYY-MM-DD), acceptance (UTC
ISO string), items (comma string), reportDate, accession.
"""
import bisect
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
PERIODIC = {"10-Q", "10-K"}
OPEN = (9, 30)
CLOSE = (16, 0)


def to_et(acceptance):
    """SEC acceptanceDateTime is UTC ('...Z'). Return an aware ET datetime."""
    s = acceptance.replace("Z", "+00:00")
    return datetime.fromisoformat(s).astimezone(ET)


def public_et(rec):
    """When a filing became public on EDGAR.

    EDGAR gives filings accepted after 5:30 pm ET the next business day as their
    filing date and disseminates them at 6:00 am that day. So when filingDate is later
    than the acceptance date, the filing went public at 6:00 am ET on filingDate.
    """
    t = to_et(rec["acceptance"])
    fd = date.fromisoformat(rec["filingDate"])
    if fd > t.date():
        return datetime(fd.year, fd.month, fd.day, 6, 0, tzinfo=ET)
    return t


def session(ts_et):
    """pre (before 9:30 ET), intraday (9:30 to 16:00), post (16:00 or later)."""
    hm = (ts_et.hour, ts_et.minute)
    if hm < OPEN:
        return "pre"
    if hm < CLOSE:
        return "intraday"
    return "post"


def next_trading_day(d, cal, strictly_after=False):
    """First trading day >= d (or > d). cal is a sorted list of date objects."""
    i = bisect.bisect_right(cal, d) if strictly_after else bisect.bisect_left(cal, d)
    return cal[i] if i < len(cal) else None


def reaction_day(ts_et, cal):
    """First trading day whose close-to-close return can reflect the release."""
    d = ts_et.date()
    if session(ts_et) == "post":
        return next_trading_day(d, cal, strictly_after=True)
    return next_trading_day(d, cal)


def build_records(sub_jsons):
    """Flatten SEC submissions JSON blocks (recent + extra files) into records."""
    recs, seen = [], set()
    for block in sub_jsons:
        n = len(block["form"])
        for i in range(n):
            acc = block["accessionNumber"][i]
            if acc in seen:
                continue
            seen.add(acc)
            recs.append({
                "form": block["form"][i],
                "filingDate": block["filingDate"][i],
                "acceptance": block["acceptanceDateTime"][i],
                "items": block["items"][i] or "",
                "reportDate": block["reportDate"][i] or "",
                "accession": acc,
            })
    return recs


def has_202(rec):
    return rec["form"] == "8-K" and "2.02" in [x.strip() for x in rec["items"].split(",")]


def quarter_events(recs, cal, period_lo="2023-01-01", period_hi="2026-09-30"):
    """One row per original 10-Q/10-K in the period window.

    The earnings release for a report with period end P is the earliest 8-K with Item
    2.02 accepted after P and no later than 2 days after the report itself was accepted.
    """
    periodic = sorted((r for r in recs if r["form"] in PERIODIC and r["reportDate"]),
                      key=lambda r: (r["reportDate"], r["acceptance"]))
    dedup = {}
    for r in periodic:  # keep the first original report per period end
        dedup.setdefault(r["reportDate"], r)
    periodic = list(dedup.values())
    e8k = sorted((r for r in recs if has_202(r)), key=lambda r: r["acceptance"])
    rows = []
    for k, rep in enumerate(periodic):
        P = rep["reportDate"]
        if not (period_lo <= P <= period_hi):
            continue
        rep_acc = to_et(rep["acceptance"])
        rep_et = public_et(rep)
        p_date = date.fromisoformat(P)
        hi = rep_et + timedelta(days=2)
        cands = [r for r in e8k
                 if public_et(r).date() > p_date and public_et(r) <= hi]
        # do not reach past the next period's end (a release there belongs to that period)
        nxt = periodic[k + 1]["reportDate"] if k + 1 < len(periodic) else None
        if nxt:
            cands = [r for r in cands if public_et(r).date() <= date.fromisoformat(nxt)]
        row = {
            "period_end": P,
            "report_form": rep["form"],
            "report_filing_date": rep["filingDate"],
            "report_accept_et": rep_acc.strftime("%Y-%m-%d %H:%M"),
            "report_public_et": rep_et.strftime("%Y-%m-%d %H:%M"),
            "n_202": len(cands),
        }
        flags = []
        if rep_acc != rep_et:
            flags.append("report_held_to_next_morning")
        naive_report = next_trading_day(date.fromisoformat(rep["filingDate"]), cal)
        row["naive_report_day"] = naive_report.isoformat() if naive_report else ""
        if not cands:
            flags.append("no_202_found")
            row.update(session="", release_source="", release_filing_date="",
                       event_day="", naive_8k_day="", accession_202="", release_8k_accept_et="",
                       release_public_et="",
                       days_release_to_report="")
            row["flags"] = ";".join(flags)
            rows.append(row)
            continue
        # The full release is usually the last 2.02 at or before the report. Earlier
        # 2.02s in the window are pre-releases (deliveries, preliminary results).
        before = [r for r in cands if public_et(r) <= rep_et]
        rel = before[-1] if before else cands[0]
        rel_acc = to_et(rel["acceptance"])
        rel_et = public_et(rel)
        # If the 10-Q/10-K itself went public first, the numbers were out then.
        first_et = min(rel_et, rep_et)
        row["release_source"] = "8-K 2.02" if rel_et <= rep_et else row["report_form"]
        ev = reaction_day(first_et, cal)
        naive_8k = next_trading_day(date.fromisoformat(rel["filingDate"]), cal)
        if len(cands) > 1:
            flags.append("multiple_202")
        if rel_et > rep_et and reaction_day(rel_et, cal) != ev:
            flags.append("release_after_report")
        if first_et.weekday() >= 5:
            flags.append("weekend_release")
        if cands.index(rel) > 0:
            flags.append("earlier_202_in_window")
        if session(first_et) == "intraday":
            flags.append("intraday_release")
        if rel_acc != rel_et:
            flags.append("8k_held_to_next_morning")
        if (rel_et.date() - p_date).days > 75:
            flags.append("late_release_gt75d")
        row.update(
            release_public_et=first_et.strftime("%Y-%m-%d %H:%M"),
            release_8k_accept_et=rel_acc.strftime("%Y-%m-%d %H:%M"),
            session=session(first_et),
            release_filing_date=rel["filingDate"],
            event_day=ev.isoformat() if ev else "",
            naive_8k_day=naive_8k.isoformat() if naive_8k else "",
            accession_202=rel["accession"],
            days_release_to_report=(rep_et.date() - first_et.date()).days,
        )
        row["flags"] = ";".join(flags)
        rows.append(row)
    return rows
