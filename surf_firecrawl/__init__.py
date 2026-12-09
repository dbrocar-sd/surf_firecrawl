"""Firecrawl AI extraction for surf-contest listings, and tools to compare it with hand-written scrapers."""

from .extract import DEFAULT_SOURCES, PROMPT, ExtractedEvent, ExtractedPage, FirecrawlAdapter, FirecrawlSource
from .models import SurfEvent

__all__ = [
    "DEFAULT_SOURCES", "ExtractedEvent", "ExtractedPage", "FirecrawlAdapter",
    "FirecrawlSource", "PROMPT", "SurfEvent",
]
