# earnings-date-check

An earnings-date pipeline built only from SEC EDGAR timestamps. For 358 large US companies it finds the earnings release behind every 10-Q and 10-K from 2023 to 2026, works out when it actually went public and which trading day could react to it, and sends the ambiguous quarters to a short review queue. Then it checks the answer against daily stock moves and compares it with two shortcuts people often use for "earnings date."

It is an independent side project built as a small proxy for a problem [sieve](https://usesieve.com) names in its launch post. It is not affiliated with sieve. Public data only, no paid APIs, no logins.

## What sieve does

sieve (YC Spring 2025, New York City) cleans and extracts data for hedge funds and investment firms. Per its YC page and launch post, a client replaces a manual review step in a data pipeline with one API call (or Excel). AI finds the source documents and pulls the data, then expert reviewers check each data point before it is returned. The launch post calls even earnings dates "a known hard problem" in finance. Its site describes AI extraction, human expert review, and consensus validation delivered by API, CSV, or Excel.

Sources: [ycombinator.com/companies/sieveai](https://www.ycombinator.com/companies/sieveai), [the YC launch post](https://www.ycombinator.com/launches/NY1-sieve-helps-hedge-funds-extract-and-clean-data-from-any-source-directly-into-their-existing-tools), and [usesieve.com](https://usesieve.com).

## The problem

An event study, an earnings-drift signal, or a backtest that avoids trading into a print all need one thing per company-quarter, the first trading day whose close could reflect the numbers. Two shortcuts are common because they are easy to pull.

1. Use the 10-Q or 10-K filing date. The release usually comes earlier, often the evening before or a few days before.
2. Use the filing date of the earnings 8-K (Item 2.02, "Results of Operations"). That is the right day for a release before the open. For a release after the close the market reacts the next trading day.

There are also timing details that are easy to miss. EDGAR timestamps are UTC. A filing accepted after 5:30 pm ET gets the next business day as its filing date and goes public at 6:00 am that day, so its raw acceptance time looks like an after-close release when it really hit before the open. Some companies file several Item 2.02 8-Ks in one quarter (production updates, preliminary results). Berkshire posts results on a Saturday and files the 10-Q Monday morning, hours before its 8-K.

## What I built

A Python package in `edc/`.

1. **Fetch** (`fetch.py`). The SEC ticker list, then the submissions JSON from `data.sec.gov` for the first 500 unique CIKs (the list is ordered roughly by market cap), including older pages when the recent block does not reach 2022. Daily closes from Yahoo's public chart endpoint, used only for the price check and never committed. Cached in `data/raw/` (gitignored).
2. **Events** (`events.py`). For each original 10-Q or 10-K with a period end from 2023-01-01 to 2026-09-30:
   - Candidate releases are Item 2.02 8-Ks that went public after the period end, no later than 2 days after the report, and not past the next period end.
   - The release is the last candidate at or before the report (earlier ones are usually pre-releases). If the report itself went public first, the report time is used.
   - Public time is the EDGAR acceptance time in ET, or 6:00 am on the filing date when EDGAR held the filing overnight.
   - Session is pre-market (before 9:30), intraday, or after close (4:00 pm or later). The reaction day is that day for pre-market and intraday, and the next trading day for after close. Trading days come from SPY's daily history, so holidays are handled.
3. **Review flags.** Multiple 2.02 filings in the window, an earlier 2.02 than the one picked, a release that only appeared after the report, intraday or weekend timing, no 2.02 at all, or a release more than 75 days after period end. Rows with any of these go to `results/review_queue.csv`. The overnight-hold flags are notes, not review items, because the 6:00 am rule handles them.
4. **Price check** (`run.py`). For each quarter, the day with the biggest market-adjusted move (stock return minus SPY return, absolute value) in the 11 trading days centered on my event day. A good date should land on that day far more often than the 1 in 11 a random day would.

## How to run

```bash
python3 -m pytest -q tests     # unit tests on synthetic filings, plus the README number check
python3 -m edc.fetch 500       # resumable, about 40 minutes at SEC's rate limit
python3 -m edc.run             # reads data/raw/, writes results/
```

`run.sh` does all three. Python 3.10+, pandas is not needed.

## Results

Universe of 500 CIKs, 358 used. The other 142 file 20-F or 40-F (foreign issuers) or no 10-Q at all. All numbers below come from `results/summary.json`, and `tests/test_readme_numbers.py` fails if this README drifts from that file.

<!-- findings:start -->
- **The 8-K filing date is the wrong reaction day for 42.3% of company-quarters.** That is every release after the close (100.0% of them), which is 42.2% of all releases. Pre-market releases are 55.6% and intraday ones 2.2%.
- **The 10-Q or 10-K filing date is wrong for 55.0%.** The report comes a median of 1 calendar day after the release, and only 41.1% of reports go public the same day as the release.
- **The price check backs the EDGAR timing.** My event day is the biggest market-adjusted move in its 11-day window 54.8% of the time. The 8-K-date shortcut hits 32.0% and the report-date shortcut 26.6%. Where the 8-K shortcut picks a different day, the median move on my day is 4.25% against 1.11% on the shortcut day (2206 quarters with prices).
- **The overnight hold matters for timing labels.** 12.7% of 10-Qs and 10-Ks and 2.3% of earnings 8-Ks were accepted after 5:30 pm and went public at 6:00 am the next day.
- **The review queue is small.** 391 quarters (7.5%) need a person. Most are companies that file several Item 2.02 8-Ks a quarter (258 quarters), like energy producers and Tesla. The price check hits 47.6% on flagged rows and 55.4% on clean rows, so the queue does catch the harder cases.
- **Coverage.** 5221 of 5236 company-quarters (99.7%) have an Item 2.02 release. The 15 without one go to review.
<!-- findings:end -->

### Headline numbers

<!-- headline:start -->
| key | value |
|---|---|
| `companies_used` | 358 |
| `company_quarters` | 5236 |
| `quarters_with_202_release` | 5221 |
| `pct_quarters_with_202_release` | 99.7 |
| `pct_release_pre_market` | 55.6 |
| `pct_release_intraday` | 2.2 |
| `pct_release_after_close` | 42.2 |
| `pct_8k_date_proxy_wrong_day` | 42.3 |
| `pct_8k_date_proxy_wrong_day_after_close_only` | 100.0 |
| `pct_report_date_proxy_wrong_day` | 55.0 |
| `median_calendar_days_release_to_report` | 1 |
| `pct_report_filed_same_day_as_release` | 41.1 |
| `pct_event_day_is_biggest_move_in_11_day_window` | 54.8 |
| `pct_8k_proxy_day_is_biggest_move` | 32.0 |
| `pct_report_proxy_day_is_biggest_move` | 26.6 |
| `when_8k_proxy_differs_median_abs_move_pct_event_day` | 4.25 |
| `when_8k_proxy_differs_median_abs_move_pct_proxy_day` | 1.11 |
| `when_8k_proxy_differs_n_with_prices` | 2206 |
| `pct_reports_held_to_next_morning` | 12.7 |
| `pct_releases_8k_held_to_next_morning` | 2.3 |
| `n_quarters_flagged_for_review` | 391 |
| `n_quarters_multiple_202` | 258 |
| `n_quarters_no_202` | 15 |
| `pct_quarters_flagged_for_review` | 7.5 |
| `pct_biggest_move_hit_flagged_rows` | 47.6 |
| `pct_biggest_move_hit_clean_rows` | 55.4 |
<!-- headline:end -->

### Files

- `results/events.csv` has one row per company-quarter with acceptance and public times in ET, session, event day, both shortcut days, the accession number of the 8-K used, flags, and the biggest-move day. Price returns are left out on purpose.
- `results/review_queue.csv` holds the flagged rows.
- `results/summary.json` and `results/run_log.txt` hold the summary.

## How it could plug in

A pipeline like sieve's could use this as a cheap first pass. EDGAR timestamps settle most quarters, and the people only see the roughly 1 in 13 that are ambiguous. The same rule set also works as a check on any vendor or hand-collected earnings-date file. Join on ticker and period, and any row where the vendor's day differs from the EDGAR event day is worth a look.

## Limits

- The 8-K acceptance time is a proxy for the press release. Most companies file within minutes of the wire, but some file later in the day. When a company files hours after a pre-market release, my day is still right, and the session label can be off.
- Companies that skip the 8-K and release through their website or a call (Berkshire is the clearest case) depend on the 10-Q time. Berkshire's Saturday release lands on Monday either way.
- Large caps only. Smaller companies probably file later and less consistently, so the review share is likely higher there.
- The universe is today's ticker list, so it has survivorship bias. Companies that delisted between 2023 and 2026 are missing.
- The price check uses close-to-close returns and an 11-day window, so other news in the window counts against every method equally.
- Price data comes from Yahoo's public endpoint and stays local. SEC data is public domain.
