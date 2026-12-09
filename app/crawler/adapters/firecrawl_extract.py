"""Firecrawl LLM-extraction adapter (experimental, opt-in).

Instead of a hand-written BeautifulSoup parser per site, this adapter sends each
source page to Firecrawl's ``/v2/scrape`` endpoint with a JSON schema. Firecrawl
renders the page (JavaScript included), turns it into markdown, and an LLM fills
the schema. One schema + one short prompt covers every source.

Why it exists: the 2026-10-01 crawler audit (docs/audit/crawler-2026-10-01)
found that most field errors came from parsers breaking when a site changed its
markup or date format. This adapter is the "LLM extraction" arm of an A/B test
against the existing adapters (see scripts/firecrawl_compare.py and
notebooks/firecrawl_vs_bs4.ipynb).

Guards against the main LLM risk (made-up data):
  * every event must carry an ``evidence`` quote; we check that the quote really
    appears in the page markdown Firecrawl returned (``grounded``). Ungrounded
    events get a low confidence and ``status="needs_review"``.
  * dates must be valid ISO dates, end >= start, and the year must be present on
    the page (the prompt forbids guessing years).
  * state must be a real two-letter US code; non-competitions are dropped.

It is NOT in ``ALL_ADAPTERS``, so ``python run.py --discover`` is unchanged.
It only runs when ``FIRECRAWL_API_KEY`` is set and you call it explicitly.

Cost: Firecrawl bills 1 credit per page plus 4 for JSON mode (5 per page).
The default source list is 15 pages = about 75 credits per full run.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, Field

from .base import CandidateDivision, CandidateEvent, CandidateSource, SourceAdapter
from .wsa import is_current, pacific_today

log = logging.getLogger(__name__)

API_URL = "https://api.firecrawl.dev/v2/scrape"
CREDITS_PER_JSON_PAGE = 5  # 1 scrape + 4 JSON mode (docs.firecrawl.dev/billing)
_CONCURRENCY = 2  # free plan allows 2 concurrent requests

US_STATE_CODES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID", "IL", "IN",
    "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV",
    "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN",
    "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY", "DC", "PR",
}


# ---------------------------------------------------------------------------
# Extraction schema (what we ask the LLM to fill)
# ---------------------------------------------------------------------------
class ExtractedEvent(BaseModel):
    event_name: str = Field(description="Name of the contest exactly as the page writes it")
    start_date: str | None = Field(
        None, description="First day, YYYY-MM-DD. Null if the page does not show a year."
    )
    end_date: str | None = Field(None, description="Last day, YYYY-MM-DD. Same as start for one-day events.")
    venue: str | None = Field(None, description="Beach / break, e.g. 'Seaside Reef' or 'Oceanside Pier'")
    city: str | None = None
    state: str | None = Field(None, description="Two-letter US state code, null if not in the US")
    event_url: str | None = Field(None, description="Link to this event's own page, if the page has one")
    registration_url: str | None = None
    is_competition: bool = Field(
        description="True only for surf contests/championships, false for clinics, meetings, parties, webinars"
    )
    divisions_text: str | None = Field(None, description="Age/gender/board divisions if listed")
    evidence: str = Field(
        description="A short verbatim quote (under 25 words) copied from the page that shows the name and date"
    )


class ExtractedPage(BaseModel):
    events: list[ExtractedEvent]


PROMPT = (
    "Extract every surf competition listed on this page. Copy names, dates and places "
    "only from the page; never invent or guess. If a date has no year on the page and the "
    "page heading does not state the season year, leave start_date null. Use ISO dates "
    "(YYYY-MM-DD). For 'evidence', copy a short exact quote from the page text."
)


# ---------------------------------------------------------------------------
# Sources: the same pages the hand-written adapters read
# ---------------------------------------------------------------------------
@dataclass
class FirecrawlSource:
    key: str  # matches the BS4 adapter it is compared with
    url: str
    sanctioning_body: str | None
    organizer: str | None = None
    scope: str = "regional"


_SSS = "https://www.surfsss.org/"
DEFAULT_SOURCES: list[FirecrawlSource] = [
    FirecrawlSource("usa_surfing", "https://www.usasurfing.org/events/current", "USA Surfing", scope="national"),
    FirecrawlSource("wsa", "https://www.surfwsa.org/schedule-1", "WSA"),
    FirecrawlSource("surfsignup_wsa", "https://wsa.surfsignup.com/events", "WSA"),
    FirecrawlSource("nssa", "https://www.nssa.org/newsmanager/templates/?a=289&z=19", "NSSA", scope="national"),
    FirecrawlSource("wsl", f"https://www.worldsurfleague.com/events?year={date.today().year}&all=1", "WSL", scope="pro"),
    FirecrawlSource(
        "doheny_longboard", "https://www.dohenylongboard.org/events", None,
        organizer="Doheny Longboard Surfing Association", scope="local",
    ),
] + [
    FirecrawlSource("scholastic", _SSS + slug, "Scholastic Surf Series")
    for slug in (
        "los-angeles-santa-barbara-high-school-contests",
        "los-angeles-santa-barbara-middle-school-contests",
        "orange-county-high-school-contests",
        "orange-county-middle-school-contests",
        "san-diego-high-school-contests",
        "san-diego-middle-school-contests",
        "ventura-morro-bay-high-school-contests",
        "high-school-state-championship-information",
        "middle-school-state-championship-information",
    )
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _iso(value: str | None) -> str | None:
    if not value or not _ISO.match(value.strip()):
        return None
    try:
        return date.fromisoformat(value.strip()).isoformat()
    except ValueError:
        return None


def _norm(text: str) -> str:
    """Lower-case, strip markdown punctuation and collapse whitespace."""
    text = re.sub(r"[*_`#>\[\]\(\)|\\]", " ", text or "").lower()
    text = text.replace("–", "-").replace("—", "-").replace("&amp;", "&")
    return re.sub(r"\s+", " ", text).strip()


def _squash(text: str) -> str:
    """Letters and digits only: 'Sat, Jan 2, 20276:00 AM' -> 'satjan22027600am'."""
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def is_grounded(evidence: str, markdown: str) -> bool:
    """True when the evidence quote is really on the page.

    The LLM often stitches a quote from two lines (heading + date line, joined
    with ' - ') and tidies spacing the page markdown mangles ('20276:00 AM').
    So the quote is split into segments and each segment is compared with all
    punctuation and spaces removed; 80% of the quote (by length) must match.
    """
    ev, md = _norm(evidence), _norm(markdown)
    if not ev or not md:
        return False
    if ev in md:
        return True
    page = _squash(markdown)
    segments = [s for s in re.split(r"\s+[-|–—]\s+|;|\n|\.\.\.|…", evidence) if _squash(s)]
    total = sum(len(_squash(s)) for s in segments)
    if not segments or total < 12:
        return False
    found = sum(len(_squash(s)) for s in segments if _squash(s) in page)
    return found / total >= 0.8


def _location(ev: ExtractedEvent) -> str | None:
    parts = [p.strip() for p in (ev.venue, ev.city) if p and p.strip()]
    loc = ", ".join(dict.fromkeys(parts))
    state = (ev.state or "").upper().strip()
    if state in US_STATE_CODES:
        loc = f"{loc}, {state}" if loc else state
    return loc or None


def _divisions(text: str | None) -> list[CandidateDivision]:
    t = (text or "").lower()
    divs: list[CandidateDivision] = []
    if "longboard" in t:
        divs.append(CandidateDivision("Open", "all", "longboard"))
    if re.search(r"\b(women|girls|wahine)\b", t):
        divs.append(CandidateDivision("Open", "women", "shortboard"))
    return divs or [CandidateDivision()]


# ---------------------------------------------------------------------------
# Adapter
# ---------------------------------------------------------------------------
@dataclass
class PageResult:
    """Raw outcome of one Firecrawl call, kept for the comparison notebook."""

    source: FirecrawlSource
    ok: bool
    seconds: float
    credits: int
    events: list[ExtractedEvent] = field(default_factory=list)
    markdown: str = ""
    error: str | None = None


class FirecrawlAdapter(SourceAdapter):
    name = "firecrawl"
    discovery_tier = 1
    TIMEOUT = httpx.Timeout(150.0, connect=15.0)

    def __init__(
        self,
        sources: list[FirecrawlSource] | None = None,
        api_key: str | None = None,
        today: date | None = None,
        raw_dir: str | Path | None = None,
    ) -> None:
        self.sources = sources if sources is not None else DEFAULT_SOURCES
        self.api_key = api_key or os.environ.get("FIRECRAWL_API_KEY", "")
        self.today = today or pacific_today()
        self.raw_dir = Path(raw_dir) if raw_dir else None
        self.page_results: list[PageResult] = []

    # -- network -----------------------------------------------------------
    def _payload(self, url: str) -> dict[str, Any]:
        return {
            "url": url,
            "formats": [
                "markdown",
                {"type": "json", "schema": ExtractedPage.model_json_schema(), "prompt": PROMPT},
            ],
            "onlyMainContent": False,
            "timeout": 120000,
        }

    async def _scrape(self, client: httpx.AsyncClient, src: FirecrawlSource) -> PageResult:
        t0 = time.perf_counter()
        try:
            resp = await client.post(API_URL, json=self._payload(src.url))
            body = resp.json()
        except Exception as e:  # network / JSON errors
            return PageResult(src, False, time.perf_counter() - t0, 0, error=str(e)[:300])
        secs = time.perf_counter() - t0
        if resp.status_code != 200 or not body.get("success"):
            err = body.get("error") or f"HTTP {resp.status_code}"
            log.warning("Firecrawl %s failed: %s", src.url, err)
            return PageResult(src, False, secs, 0, error=str(err)[:300])
        data = body.get("data") or {}
        meta = data.get("metadata") or {}
        credits = int(meta.get("creditsUsed") or CREDITS_PER_JSON_PAGE)
        raw_events = (data.get("json") or {}).get("events") or []
        events: list[ExtractedEvent] = []
        for item in raw_events:
            try:
                events.append(ExtractedEvent.model_validate(item))
            except Exception as e:
                log.info("Skipping malformed item from %s: %s", src.url, e)
        result = PageResult(src, True, secs, credits, events, data.get("markdown") or "")
        self._save_raw(src, body)
        return result

    def _save_raw(self, src: FirecrawlSource, body: dict) -> None:
        if not self.raw_dir:
            return
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^a-z0-9]+", "-", src.url.lower().split("//", 1)[-1]).strip("-")[:90]
        (self.raw_dir / f"{slug}.json").write_text(json.dumps(body, indent=1), encoding="utf-8")

    async def fetch(self) -> list[CandidateEvent]:
        if not self.api_key:
            log.warning("FIRECRAWL_API_KEY not set; Firecrawl adapter skipped")
            return []
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        sem = asyncio.Semaphore(_CONCURRENCY)
        async with httpx.AsyncClient(timeout=self.TIMEOUT, headers=headers) as client:

            async def one(src: FirecrawlSource) -> PageResult:
                async with sem:
                    return await self._scrape(client, src)

            self.page_results = list(await asyncio.gather(*(one(s) for s in self.sources)))
        out: list[CandidateEvent] = []
        for page in self.page_results:
            out.extend(self.to_candidates(page))
        return out

    # -- mapping (pure, unit-tested) ----------------------------------------
    def to_candidates(self, page: PageResult) -> list[CandidateEvent]:
        out: list[CandidateEvent] = []
        seen: set[tuple] = set()
        for ev in page.events:
            if not ev.is_competition or not ev.event_name.strip():
                continue
            start = _iso(ev.start_date)
            end = _iso(ev.end_date) or start
            if not start or end < start:
                continue
            if not is_current(end, self.today):
                continue
            state = (ev.state or "").upper().strip()
            if state and state not in US_STATE_CODES:
                continue  # non-US event
            key = (ev.event_name.strip().lower(), start)
            if key in seen:
                continue
            seen.add(key)
            grounded = is_grounded(ev.evidence, page.markdown)
            url = ev.event_url if ev.event_url and ev.event_url.startswith("http") else page.source.url
            out.append(
                CandidateEvent(
                    event_name=ev.event_name.strip(),
                    sanctioning_body=page.source.sanctioning_body,
                    organizer_name=page.source.organizer or page.source.sanctioning_body,
                    date=start,
                    date_end=end,
                    location=_location(ev),
                    state=state or None,
                    registration_url=ev.registration_url,
                    event_scope=page.source.scope,
                    status="scheduled" if grounded else "needs_review",
                    discovery_tier=1,
                    confidence_score=0.75 if grounded else 0.4,
                    divisions=_divisions(ev.divisions_text),
                    sources=[CandidateSource(url=url, source_type="official")],
                    raw_metadata={
                        "extractor": "firecrawl",
                        "source_key": page.source.key,
                        "listing_url": page.source.url,
                        "evidence": ev.evidence,
                        "grounded": grounded,
                    },
                )
            )
        return out
