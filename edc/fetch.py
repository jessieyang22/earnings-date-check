"""Download public inputs: SEC ticker list, SEC submissions, Yahoo daily closes.

Everything lands in data/raw/ (gitignored). Resumable: files already on disk are skipped.
Usage: python3 -m edc.fetch [N]   (N = number of companies, default 500)
"""
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
UA = "research-bot admin@example.com"  # SEC asks for a UA string; generic on purpose
START = 1669852800  # 2022-12-01 UTC
END = 1797724800    # 2026-12-20 UTC


def get(url, out, ua=UA):
    if os.path.exists(out) and os.path.getsize(out) > 0:
        return True
    tmp = out + ".part"
    r = subprocess.run(["curl", "-sf", "-m", "120", "-A", ua, "-o", tmp, url])
    if r.returncode != 0:
        if os.path.exists(tmp):
            os.remove(tmp)
        return False
    os.replace(tmp, out)
    return True


def universe(n):
    """First n unique CIKs in the SEC ticker list (ordered roughly by market cap)."""
    path = os.path.join(RAW, "company_tickers.json")
    get("https://www.sec.gov/files/company_tickers.json", path)
    rows = json.load(open(path)).values()
    seen, out = set(), []
    for r in rows:
        if r["cik_str"] in seen:
            continue
        seen.add(r["cik_str"])
        out.append({"cik": r["cik_str"], "ticker": r["ticker"], "name": r["title"]})
        if len(out) >= n:
            break
    return out


def fetch_submissions(cik):
    d = os.path.join(RAW, "sub")
    os.makedirs(d, exist_ok=True)
    main = os.path.join(d, f"CIK{cik:010d}.json")
    ok = get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", main)
    time.sleep(0.12)
    if not ok:
        return False
    sub = json.load(open(main))
    recent = sub["filings"]["recent"]
    oldest = min(recent["filingDate"]) if recent["filingDate"] else "9999"
    if oldest > "2022-10-01":
        for f in sub["filings"].get("files", []):
            if f.get("filingTo", "") < "2022-10-01":
                continue
            get(f"https://data.sec.gov/submissions/{f['name']}", os.path.join(d, f["name"]))
            time.sleep(0.12)
    return True


def fetch_prices(ticker):
    d = os.path.join(RAW, "px")
    os.makedirs(d, exist_ok=True)
    out = os.path.join(d, f"{ticker}.json")
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
           f"?period1={START}&period2={END}&interval=1d")
    ok = get(url, out, ua="Mozilla/5.0")
    time.sleep(0.3)
    return ok


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 500
    uni = universe(n)
    json.dump(uni, open(os.path.join(RAW, "universe.json"), "w"), indent=1)
    fetch_prices("SPY")
    bad_sub, bad_px = [], []
    for i, u in enumerate(uni):
        if not fetch_submissions(u["cik"]):
            bad_sub.append(u["ticker"])
        if not fetch_prices(u["ticker"]):
            bad_px.append(u["ticker"])
        if i % 50 == 0:
            print(i, u["ticker"], flush=True)
    print("submissions failed:", bad_sub)
    print("prices failed:", bad_px)


if __name__ == "__main__":
    main()
