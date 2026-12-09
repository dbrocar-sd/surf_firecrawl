"""Firecrawl extractor: mapping, guards and HTTP handling, all offline (no credits)."""

from __future__ import annotations

import asyncio
from datetime import date

import httpx

from surf_firecrawl import extract as fx
from surf_firecrawl.extract import (
    ExtractedEvent,
    FirecrawlAdapter,
    FirecrawlSource,
    PageResult,
    is_grounded,
)

TODAY = date(2026, 10, 1)
SRC = FirecrawlSource("surfsignup_wsa", "https://wsa.surfsignup.com/events", "WSA")
MARKDOWN = (
    "## Events\n\n[**9th Street, Huntington Beach** October 10 & 11, 2026]"
    "(https://wsa.surfsignup.com/event/9th-street-huntington-beach)\n\n"
    "**Oceanside Jetty** November 7 & 8, 2026\n\nClub meeting October 2, 2026"
)


def _ev(**kw) -> ExtractedEvent:
    base = dict(
        event_name="9th Street, Huntington Beach", start_date="2026-10-10", end_date="2026-10-11",
        venue="9th Street", city="Huntington Beach", state="CA",
        event_url="https://wsa.surfsignup.com/event/9th-street-huntington-beach",
        is_competition=True, evidence="9th Street, Huntington Beach October 10 & 11, 2026",
    )
    base.update(kw)
    return ExtractedEvent(**base)


def _page(*events: ExtractedEvent) -> PageResult:
    return PageResult(SRC, True, 1.0, 5, list(events), MARKDOWN)


def test_grounded_quote_matches_markdown():
    assert is_grounded("9th Street, Huntington Beach October 10 & 11, 2026", MARKDOWN)
    assert not is_grounded("Pipeline Masters December 8, 2026", MARKDOWN)


def test_grounded_tolerates_stitched_lines_and_mangled_spacing():
    # Real surfwsa.org markdown (2026-12-07): heading and date on separate lines,
    # year and time run together. Firecrawl's quote joins them with " - ".
    page = (
        "# [Stop \\#3, 9th Street Huntington Beach](https://www.surfwsa.org/schedule-1/stop-3)\n\n"
        "- Sat, Jan 2, 20276:00 AMSun, Jan 3, 20277:00 AM\n"
    )
    quote = "Stop #3, 9th Street Huntington Beach - Sat, Jan 2, 2027 6:00 AM"
    assert is_grounded(quote, page)
    assert not is_grounded("Stop #3, 9th Street Huntington Beach - Sat, Feb 20, 2027 6:00 AM", page)


def test_maps_to_surf_event():
    [c] = FirecrawlAdapter(today=TODAY).to_candidates(_page(_ev()))
    assert (c.event_name, c.start_date, c.end_date, c.state) == (
        "9th Street, Huntington Beach", "2026-10-10", "2026-10-11", "CA")
    assert c.location == "9th Street, Huntington Beach, CA"
    assert c.source_url.endswith("/9th-street-huntington-beach")
    assert c.source_key == "surfsignup_wsa" and c.sanctioning_body == "WSA"
    assert c.status == "scheduled" and c.grounded is True


def test_ungrounded_event_goes_to_review():
    [c] = FirecrawlAdapter(today=TODAY).to_candidates(
        _page(_ev(event_name="Made Up Classic", evidence="Made Up Classic at Malibu Dec 1 2026")))
    assert c.status == "needs_review" and c.confidence < 0.5


def test_guards_drop_bad_rows():
    bad = [
        _ev(is_competition=False, event_name="Club meeting"),
        _ev(start_date=None),                                  # no year on page
        _ev(start_date="2026-13-40"),                          # invalid date
        _ev(start_date="2026-10-12", end_date="2026-10-10"),   # end before start
        _ev(start_date="2026-05-01", end_date="2026-05-02"),   # already over
        _ev(state="QLD"),                                      # not a US state
    ]
    assert FirecrawlAdapter(today=TODAY).to_candidates(_page(*bad)) == []


def test_duplicates_collapse():
    cands = FirecrawlAdapter(today=TODAY).to_candidates(_page(_ev(), _ev()))
    assert len(cands) == 1


def test_no_api_key_returns_nothing(monkeypatch):
    monkeypatch.delenv("FIRECRAWL_API_KEY", raising=False)
    assert asyncio.run(FirecrawlAdapter(sources=[SRC], api_key="").fetch()) == []


def test_fetch_parses_api_response(monkeypatch):
    payload = {
        "success": True,
        "data": {
            "markdown": MARKDOWN,
            "json": {"events": [_ev().model_dump(), {"event_name": "broken row"}]},
            "metadata": {"creditsUsed": 5},
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer fc-test"
        return httpx.Response(200, json=payload)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        fx.httpx, "AsyncClient",
        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw),
    )
    adapter = FirecrawlAdapter(sources=[SRC], api_key="fc-test", today=TODAY)
    events = asyncio.run(adapter.fetch())
    assert [e.event_name for e in events] == ["9th Street, Huntington Beach"]
    assert adapter.page_results[0].credits == 5
    assert len(adapter.page_results[0].events) == 1  # malformed row skipped
