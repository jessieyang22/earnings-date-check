from datetime import date, timedelta

from edc.events import quarter_events, reaction_day, session, to_et


def cal():
    d, out = date(2025, 1, 1), []
    while d < date(2025, 12, 31):
        if d.weekday() < 5 and d != date(2025, 7, 4):
            out.append(d)
        d += timedelta(days=1)
    return out


def rec(form, acc_utc, items="", report="", fdate=None, acc_no=None):
    return {"form": form, "acceptance": acc_utc, "items": items, "reportDate": report,
            "filingDate": fdate or acc_utc[:10], "accession": acc_no or acc_utc}


def test_utc_to_et_and_sessions():
    # 20:30 UTC in July is 16:30 EDT, after the close
    assert session(to_et("2025-07-31T20:30:00.000Z")) == "post"
    # 21:00 UTC in January is 16:00 EST, counts as after close
    assert session(to_et("2025-01-30T21:00:00.000Z")) == "post"
    assert session(to_et("2025-01-30T12:00:00.000Z")) == "pre"       # 7:00 EST
    assert session(to_et("2025-01-30T15:00:00.000Z")) == "intraday"  # 10:00 EST


def test_reaction_day_rolls_after_close_and_holidays():
    c = cal()
    assert reaction_day(to_et("2025-07-31T20:30:00.000Z"), c) == date(2025, 8, 1)
    assert reaction_day(to_et("2025-07-31T11:00:00.000Z"), c) == date(2025, 7, 31)
    # Thursday July 3 after close -> July 4 holiday -> Monday July 7
    assert reaction_day(to_et("2025-07-03T20:30:00.000Z"), c) == date(2025, 7, 7)
    # Friday after close -> Monday
    assert reaction_day(to_et("2025-08-01T21:00:00.000Z"), c) == date(2025, 8, 4)


def test_quarter_event_picks_last_202_before_report_and_flags():
    c = cal()
    recs = [
        rec("10-Q", "2025-05-02T14:00:00.000Z", report="2025-03-31"),
        rec("8-K", "2025-04-10T11:00:00.000Z", items="2.02,9.01", acc_no="pre"),
        rec("8-K", "2025-04-30T20:30:00.000Z", items="2.02,9.01", acc_no="full"),
        rec("8-K", "2025-04-20T20:30:00.000Z", items="5.02"),
        rec("8-K", "2025-03-30T20:30:00.000Z", items="2.02", acc_no="old"),  # before period end
    ]
    rows = quarter_events(recs, c, "2025-01-01", "2025-12-31")
    assert len(rows) == 1
    r = rows[0]
    assert r["accession_202"] == "full"
    assert r["n_202"] == 2
    assert "multiple_202" in r["flags"]
    assert "earlier_202_in_window" in r["flags"]
    # April 30 after close reacts May 1
    assert r["event_day"] == "2025-05-01"
    assert r["naive_report_day"] == "2025-05-02"


def test_after_close_release_naive_8k_day_is_wrong():
    c = cal()
    recs = [
        rec("10-Q", "2025-08-01T10:00:00.000Z", report="2025-06-28"),
        rec("8-K", "2025-07-31T20:30:00.000Z", items="2.02,9.01"),
    ]
    r = quarter_events(recs, c, "2025-01-01", "2025-12-31")[0]
    assert r["session"] == "post"
    assert r["event_day"] == "2025-08-01"
    assert r["naive_8k_day"] == "2025-07-31"
    assert r["flags"] == ""


def test_late_accept_gets_next_filing_date_flag():
    c = cal()
    # accepted 18:03 EDT on Aug 1 but filing date Aug 2 (after the 17:30 cutoff)
    recs = [
        rec("10-Q", "2025-08-01T22:03:00.000Z", report="2025-06-28", fdate="2025-08-04"),
        rec("8-K", "2025-07-31T20:30:00.000Z", items="2.02"),
    ]
    r = quarter_events(recs, c, "2025-01-01", "2025-12-31")[0]
    assert "report_held_to_next_morning" in r["flags"]
    assert r["report_public_et"] == "2025-08-04 06:00"


def test_8k_accepted_after_530_goes_public_next_morning():
    # PepsiCo style: 8-K accepted 18:00 ET, EDGAR filing date is the next day
    c = cal()
    recs = [
        rec("10-Q", "2025-04-23T22:01:00.000Z", report="2025-03-22", fdate="2025-04-24"),
        rec("8-K", "2025-04-23T22:05:00.000Z", items="2.02", fdate="2025-04-24"),
    ]
    r = quarter_events(recs, c, "2025-01-01", "2025-12-31")[0]
    assert r["session"] == "pre"
    assert r["release_public_et"] == "2025-04-24 06:00"
    assert r["event_day"] == "2025-04-24"
    assert r["naive_8k_day"] == "2025-04-24"
    assert "release_after_report" not in r["flags"]
    assert "8k_held_to_next_morning" in r["flags"]


def test_no_202_is_flagged():
    c = cal()
    recs = [rec("10-Q", "2025-08-01T10:00:00.000Z", report="2025-06-28")]
    r = quarter_events(recs, c, "2025-01-01", "2025-12-31")[0]
    assert r["flags"] == "no_202_found"
    assert r["event_day"] == ""


def test_release_does_not_reach_next_period():
    c = cal()
    recs = [
        rec("10-K", "2025-04-10T10:00:00.000Z", report="2024-12-31"),
        rec("10-Q", "2025-05-05T10:00:00.000Z", report="2025-03-31"),
        rec("8-K", "2025-04-02T20:30:00.000Z", items="2.02", acc_no="q1pre"),
    ]
    rows = quarter_events(recs, c, "2024-01-01", "2025-12-31")
    fy = [r for r in rows if r["period_end"] == "2024-12-31"][0]
    assert fy["n_202"] == 0


def test_report_before_8k_uses_report_time():
    # Berkshire style: 10-Q accepted 06:03 Monday, 8-K 2.02 filed that afternoon
    c = cal()
    recs = [
        rec("10-Q", "2025-08-04T10:03:00.000Z", report="2025-06-30"),
        rec("8-K", "2025-08-04T20:15:00.000Z", items="2.02"),
    ]
    r = quarter_events(recs, c, "2025-01-01", "2025-12-31")[0]
    assert r["release_source"] == "10-Q"
    assert r["session"] == "pre"
    assert r["event_day"] == "2025-08-04"
    assert "release_after_report" in r["flags"]
