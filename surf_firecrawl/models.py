"""Plain data types and date helpers used by the Firecrawl extractor.

Self-contained on purpose: this repo does not include the team's crawler code.
`SurfEvent.to_crawler_event()` converts to the crawler's own event type when this
package is used inside that repo.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")


def today_pacific() -> date:
    """Contest calendars are West Coast, so 'today' means today in California."""
    return datetime.now(PACIFIC).date()


def not_over(last_day: str | None, today: date) -> bool:
    """An event still counts if its last day is today or yesterday or later."""
    if not last_day:
        return False
    return last_day >= (today - timedelta(days=1)).isoformat()


@dataclass
class SurfEvent:
    """One surf contest as the Firecrawl extractor reports it."""

    event_name: str
    start_date: str  # YYYY-MM-DD
    end_date: str
    source_url: str
    listing_url: str
    source_key: str
    sanctioning_body: str | None = None
    organizer: str | None = None
    location: str | None = None
    state: str | None = None
    registration_url: str | None = None
    scope: str = "regional"
    divisions: list[str] = field(default_factory=list)
    status: str = "scheduled"
    confidence: float = 0.75
    grounded: bool = True
    evidence: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_crawler_event(self):
        """Convert to the team crawler's CandidateEvent (only works inside that repo)."""
        from app.crawler.adapters.base import CandidateDivision, CandidateEvent, CandidateSource

        disc = {"longboard": "longboard"}
        divs = [CandidateDivision(discipline=disc.get(d, "shortboard"),
                                  gender="women" if d == "women" else "all") for d in self.divisions]
        return CandidateEvent(
            event_name=self.event_name, sanctioning_body=self.sanctioning_body,
            organizer_name=self.organizer, date=self.start_date, date_end=self.end_date,
            location=self.location, state=self.state, registration_url=self.registration_url,
            event_scope=self.scope, status=self.status, confidence_score=self.confidence,
            divisions=divs or [CandidateDivision()],
            sources=[CandidateSource(url=self.source_url, source_type="official")],
            raw_metadata={"extractor": "firecrawl", "source_key": self.source_key,
                          "listing_url": self.listing_url, "grounded": self.grounded,
                          "evidence": self.evidence},
        )
