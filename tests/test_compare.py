"""Event matching and CSV round-trip, offline."""

from __future__ import annotations

from datetime import date

from surf_firecrawl.compare import EVENT_FIELDS, match_events, read_rows, write_rows
from surf_firecrawl.models import not_over


def _row(key, name, start, end, loc="", state="CA", grounded=""):
    return {"source_key": key, "event_name": name, "date": start, "date_end": end,
            "location": loc, "state": state, "grounded": grounded}


def test_pairs_same_event_and_reports_agreement():
    bs4 = [_row("wsa", "Stop #3, 9th Street Huntington Beach", "2027-01-02", "2027-01-03",
                "9th Street, Huntington Beach, CA")]
    fc = [_row("wsa", "9th Street, Huntington Beach", "2027-01-02", "2027-01-03",
               "9th Street, Huntington Beach, CA", grounded=True)]
    [m] = match_events(bs4, fc)
    assert m["match"] == "both" and m["same_date"] and m["same_date_end"] and m["same_state"]


def test_prefers_same_day_over_next_day_contest():
    # Two different contests on back-to-back days at the same series: the
    # Saturday event must pair with Saturday, not with Sunday's contest.
    bs4 = [_row("scholastic", "SSS Orange County MS Contest", "2026-12-12", "2026-12-12", "Salt Creek")]
    fc = [
        _row("scholastic", "San Diego High School Contest 3", "2026-12-13", "2026-12-13", "Oceanside"),
        _row("scholastic", "Orange County Middle School Contest", "2026-12-12", "2026-12-12", "Salt Creek"),
    ]
    out = match_events(bs4, fc)
    pair = next(m for m in out if m["match"] == "both")
    assert pair["fc_name"] == "Orange County Middle School Contest"
    assert [m["fc_name"] for m in out if m["match"] == "firecrawl_only"] == ["San Diego High School Contest 3"]


def test_different_sources_never_pair():
    out = match_events([_row("wsa", "Oceanside Pier", "2027-01-16", "2027-01-17")],
                       [_row("nssa", "Oceanside Pier", "2027-01-16", "2027-01-17")])
    assert sorted(m["match"] for m in out) == ["bs4_only", "firecrawl_only"]


def test_csv_round_trip(tmp_path):
    rows = [{"extractor": "bs4", "source_key": "wsa", "event_name": "X", "date": "2027-01-02",
             "date_end": "2027-01-03", "location": None, "state": "CA"}]
    write_rows(tmp_path / "e.csv", rows, EVENT_FIELDS)
    [back] = read_rows(tmp_path / "e.csv")
    assert back["event_name"] == "X" and back["location"] is None


def test_not_over_keeps_yesterday():
    today = date(2026, 12, 8)
    assert not_over("2026-12-07", today)
    assert not not_over("2026-12-06", today)
    assert not not_over(None, today)
