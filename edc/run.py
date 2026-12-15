"""Build the earnings event table, the review queue, and the summary.

Usage: python3 -m edc.run   (reads data/raw/, writes results/)
"""
import bisect
import csv
import json
import os
import statistics
from collections import Counter
from datetime import date

from .events import build_records, quarter_events
from .prices import calendar, load_returns

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
OUT = os.path.join(ROOT, "results")
WIN = 5  # trading days either side for the "biggest move" test
# Flags that need a person to look. The two "held to next morning" flags are
# systematic and handled by the EDGAR 6:00 am rule, so they are notes, not review items.
REVIEW = {"multiple_202", "earlier_202_in_window", "release_after_report", "no_202_found",
          "weekend_release", "intraday_release", "late_release_gt75d"}


def needs_review(r):
    return any(f in REVIEW for f in r["flags"].split(";"))


def load_sub(cik):
    d = os.path.join(RAW, "sub")
    main = os.path.join(d, f"CIK{cik:010d}.json")
    if not os.path.exists(main):
        return None
    sub = json.load(open(main))
    blocks = [sub["filings"]["recent"]]
    for f in sub["filings"].get("files", []):
        p = os.path.join(d, f["name"])
        if os.path.exists(p):
            blocks.append(json.load(open(p)))
    return blocks


def pct(x, n):
    return round(100.0 * x / n, 1) if n else None


def adj_abs(rets, spy, d):
    if d is None or d not in rets or d not in spy:
        return None
    return abs(rets[d] - spy[d])


def main():
    os.makedirs(OUT, exist_ok=True)
    uni = json.load(open(os.path.join(RAW, "universe.json")))
    cal = calendar(os.path.join(RAW, "px", "SPY.json"))
    spy = load_returns(os.path.join(RAW, "px", "SPY.json"))
    rows, skipped = [], Counter()
    for u in uni:
        blocks = load_sub(u["cik"])
        if blocks is None:
            skipped["no_submissions"] += 1
            continue
        recs = build_records(blocks)
        if not any(r["form"] == "10-Q" for r in recs):
            skipped["no_10q_foreign_or_fund"] += 1
            continue
        qs = quarter_events(recs, cal)
        if not qs:
            skipped["no_periods_in_window"] += 1
            continue
        rets = load_returns(os.path.join(RAW, "px", f"{u['ticker']}.json"))
        for q in qs:
            q = {"ticker": u["ticker"], "cik": u["cik"], **q}
            for key in ("event_day", "naive_8k_day", "naive_report_day"):
                v = q[key]
                m = adj_abs(rets, spy, date.fromisoformat(v)) if (rets and v) else None
                q["absret_" + key] = "" if m is None else round(m, 5)
            # is the event day the biggest market-adjusted move within +-WIN trading days?
            q["event_is_max_move"] = ""
            q["max_move_day"] = ""
            if rets and q["event_day"]:
                ev = date.fromisoformat(q["event_day"])
                i = bisect.bisect_left(cal, ev)
                window = [cal[j] for j in range(max(0, i - WIN), min(len(cal), i + WIN + 1))]
                moves = [(adj_abs(rets, spy, d), d) for d in window]
                moves = [m for m in moves if m[0] is not None]
                if len(moves) == len(window):
                    best = max(moves)[1]
                    q["max_move_day"] = best.isoformat()
                    q["event_is_max_move"] = int(best == ev)
            rows.append(q)

    # price-derived returns stay out of the committed CSVs (Yahoo data is not ours to share)
    cols = [c for c in rows[0].keys() if not c.startswith("absret_")]
    with open(os.path.join(OUT, "events.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    review = [r for r in rows if needs_review(r)]
    with open(os.path.join(OUT, "review_queue.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(review)

    s = summarize(rows, uni, skipped)
    json.dump(s, open(os.path.join(OUT, "summary.json"), "w"), indent=1)
    with open(os.path.join(OUT, "run_log.txt"), "w") as f:
        for k, v in s.items():
            f.write(f"{k}: {v}\n")
    for k, v in s.items():
        print(f"{k}: {v}")


def summarize(rows, uni, skipped):
    n = len(rows)
    matched = [r for r in rows if r["event_day"]]
    m = len(matched)
    sess = Counter(r["session"] for r in matched)
    flag_counts = Counter(f for r in rows for f in r["flags"].split(";") if f)
    s = {
        "companies_in_universe": len(uni),
        "companies_used": len({r["cik"] for r in rows}),
        "skipped": dict(skipped),
        "company_quarters": n,
        "quarters_with_202_release": m,
        "pct_quarters_with_202_release": pct(m, n),
        "pct_release_pre_market": pct(sess["pre"], m),
        "pct_release_intraday": pct(sess["intraday"], m),
        "pct_release_after_close": pct(sess["post"], m),
        "pct_quarters_flagged_for_review": pct(sum(1 for r in rows if needs_review(r)), n),
        "n_quarters_flagged_for_review": sum(1 for r in rows if needs_review(r)),
        "pct_reports_held_to_next_morning": pct(
            sum(1 for r in rows if "report_held_to_next_morning" in r["flags"]), n),
        "pct_releases_8k_held_to_next_morning": pct(
            sum(1 for r in matched if "8k_held_to_next_morning" in r["flags"]), m),
        "n_quarters_multiple_202": flag_counts["multiple_202"],
        "n_quarters_no_202": flag_counts["no_202_found"],
        "flag_counts": dict(flag_counts.most_common()),
    }
    # naive proxy 1: the 10-Q/10-K filing date
    d1 = [r for r in matched if r["naive_report_day"] != r["event_day"]]
    s["pct_report_date_proxy_wrong_day"] = pct(len(d1), m)
    lags = [r["days_release_to_report"] for r in matched]
    s["median_calendar_days_release_to_report"] = statistics.median(lags)
    s["pct_report_filed_same_day_as_release"] = pct(sum(1 for x in lags if x == 0), m)
    # naive proxy 2: the 8-K filing date, ignoring the time of day
    d2 = [r for r in matched if r["naive_8k_day"] != r["event_day"]]
    s["pct_8k_date_proxy_wrong_day"] = pct(len(d2), m)
    s["pct_8k_date_proxy_wrong_day_after_close_only"] = pct(
        sum(1 for r in d2 if r["session"] == "post"), max(1, sess["post"]))
    # price check
    def cmp(sub, key):
        both = [r for r in sub if r["absret_event_day"] != "" and r["absret_" + key] != ""]
        if not both:
            return None, None, 0
        ev = statistics.median(r["absret_event_day"] for r in both)
        nv = statistics.median(r["absret_" + key] for r in both)
        return round(100 * ev, 2), round(100 * nv, 2), len(both)
    a, b, k = cmp(d2, "naive_8k_day")
    s["when_8k_proxy_differs_median_abs_move_pct_event_day"] = a
    s["when_8k_proxy_differs_median_abs_move_pct_proxy_day"] = b
    s["when_8k_proxy_differs_n_with_prices"] = k
    a, b, k = cmp(d1, "naive_report_day")
    s["when_report_proxy_differs_median_abs_move_pct_event_day"] = a
    s["when_report_proxy_differs_median_abs_move_pct_proxy_day"] = b
    s["when_report_proxy_differs_n_with_prices"] = k
    tested = [r for r in matched if r["event_is_max_move"] != ""]
    s["max_move_test_n"] = len(tested)
    s["pct_event_day_is_biggest_move_in_11_day_window"] = pct(
        sum(r["event_is_max_move"] for r in tested), len(tested))
    def hit(key):
        return pct(sum(1 for r in tested if r[key] == r["max_move_day"]), len(tested))
    s["pct_8k_proxy_day_is_biggest_move"] = hit("naive_8k_day")
    s["pct_report_proxy_day_is_biggest_move"] = hit("naive_report_day")
    # flagged vs clean: does the method do worse where the review queue fires?
    fl = [r for r in tested if needs_review(r)]
    cl = [r for r in tested if not needs_review(r)]
    s["pct_biggest_move_hit_clean_rows"] = pct(sum(r["event_is_max_move"] for r in cl), len(cl))
    s["pct_biggest_move_hit_flagged_rows"] = pct(sum(r["event_is_max_move"] for r in fl), len(fl))
    s["n_clean_rows_tested"] = len(cl)
    s["n_flagged_rows_tested"] = len(fl)
    return s


if __name__ == "__main__":
    main()
