"""A/B test: hand-written BeautifulSoup adapters vs Firecrawl LLM extraction.

Runs both extractors against the same live source pages on the same day and
writes tidy CSVs for analysis in notebooks/firecrawl_vs_bs4.ipynb:

    data/firecrawl_runs/<YYYY-MM-DD>/
        candidates_bs4.csv        one row per event from the existing adapters
        candidates_firecrawl.csv  one row per event from Firecrawl
        pages_firecrawl.csv       one row per page: seconds, credits, errors
        timing_bs4.csv            one row per adapter: seconds, errors
        matches.csv               event pairs + field agreement + unmatched rows
        raw/                      full Firecrawl JSON responses (markdown + json)

Usage (from the repo root):
    export FIRECRAWL_API_KEY=fc-...        # Windows: set FIRECRAWL_API_KEY=fc-...
    python scripts/firecrawl_compare.py                 # all sources (~75 credits)
    python scripts/firecrawl_compare.py --only wsa nssa # a subset (5 credits/page)

Nothing is written to the database.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import sys
import time
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.crawler.adapters.base import CandidateEvent  # noqa: E402
from app.crawler.adapters.doheny_longboard import DohenyLongboardAdapter  # noqa: E402
from app.crawler.adapters.firecrawl_extract import DEFAULT_SOURCES, FirecrawlAdapter  # noqa: E402
from app.crawler.adapters.nssa import NSSAAdapter  # noqa: E402
from app.crawler.adapters.scholastic import ScholasticSurfSeriesAdapter  # noqa: E402
from app.crawler.adapters.surfwsa_signup import SurfSignupAdapter  # noqa: E402
from app.crawler.adapters.usa_surfing import USASurfingAdapter  # noqa: E402
from app.crawler.adapters.wsa import WSAAdapter  # noqa: E402
from app.crawler.adapters.wsl import WSLAdapter  # noqa: E402

# source key (shared with FirecrawlSource.key) -> hand-written adapter
BS4_ADAPTERS = {
    "usa_surfing": USASurfingAdapter,
    "wsa": WSAAdapter,
    "surfsignup_wsa": SurfSignupAdapter,
    "nssa": NSSAAdapter,
    "wsl": WSLAdapter,
    "doheny_longboard": DohenyLongboardAdapter,
    "scholastic": ScholasticSurfSeriesAdapter,
}

EVENT_FIELDS = [
    "extractor", "source_key", "event_name", "date", "date_end", "location", "state",
    "status", "confidence_score", "source_url", "grounded", "evidence",
]


def _row(extractor: str, key: str, ev: CandidateEvent) -> dict:
    meta = ev.raw_metadata or {}
    return {
        "extractor": extractor,
        "source_key": key,
        "event_name": ev.event_name,
        "date": ev.date,
        "date_end": ev.date_end,
        "location": ev.location,
        "state": ev.state,
        "status": ev.status,
        "confidence_score": ev.confidence_score,
        "source_url": ev.sources[0].url if ev.sources else "",
        "grounded": meta.get("grounded", ""),
        "evidence": meta.get("evidence", ""),
    }


async def run_bs4(keys: list[str]) -> tuple[list[dict], list[dict]]:
    rows, timing = [], []
    for key in keys:
        t0 = time.perf_counter()
        err = ""
        try:
            events = list(await BS4_ADAPTERS[key]().fetch())
        except Exception as e:  # keep going: a broken adapter is a finding
            events, err = [], str(e)[:300]
        timing.append({"source_key": key, "seconds": round(time.perf_counter() - t0, 2),
                       "n_events": len(events), "error": err})
        rows += [_row("bs4", key, ev) for ev in events]
    return rows, timing


async def run_firecrawl(keys: list[str], raw_dir: Path) -> tuple[list[dict], list[dict]]:
    sources = [s for s in DEFAULT_SOURCES if s.key in keys]
    adapter = FirecrawlAdapter(sources=sources, raw_dir=raw_dir)
    events = await adapter.fetch()
    rows = [_row("firecrawl", ev.raw_metadata["source_key"], ev) for ev in events]
    pages = [
        {"source_key": p.source.key, "url": p.source.url, "ok": p.ok,
         "seconds": round(p.seconds, 2), "credits": p.credits,
         "n_extracted": len(p.events), "n_kept": 0,
         "markdown_chars": len(p.markdown), "error": p.error or ""}
        for p in adapter.page_results
    ]
    # n_kept per page: count kept events whose listing_url is this page
    for page in pages:
        page["n_kept"] = sum(ev.raw_metadata.get("listing_url") == page["url"] for ev in events)
    return rows, pages


def _sim(a: str | None, b: str | None) -> float:
    return SequenceMatcher(None, (a or "").lower(), (b or "").lower()).ratio()


def _days_apart(a: str | None, b: str | None) -> int:
    try:
        return abs((date.fromisoformat(a) - date.fromisoformat(b)).days)
    except (TypeError, ValueError):
        return 999


def match_events(bs4: list[dict], fc: list[dict]) -> list[dict]:
    """Greedy one-to-one pairing within each source: dates within 1 day, best text match."""
    out: list[dict] = []
    used: set[int] = set()
    for b in bs4:
        best, best_score = None, 0.0
        for j, f in enumerate(fc):
            if j in used or f["source_key"] != b["source_key"]:
                continue
            if _days_apart(b["date"], f["date"]) > 1:
                continue
            score = max(_sim(b["event_name"], f["event_name"]), _sim(b["location"], f["location"]))
            if score > best_score:
                best, best_score = j, score
        if best is not None and best_score >= 0.35:
            used.add(best)
            f = fc[best]
            out.append({
                "source_key": b["source_key"], "match": "both",
                "bs4_name": b["event_name"], "fc_name": f["event_name"],
                "bs4_date": b["date"], "fc_date": f["date"],
                "bs4_date_end": b["date_end"], "fc_date_end": f["date_end"],
                "bs4_location": b["location"], "fc_location": f["location"],
                "bs4_state": b["state"], "fc_state": f["state"],
                "name_similarity": round(_sim(b["event_name"], f["event_name"]), 3),
                "location_similarity": round(_sim(b["location"], f["location"]), 3),
                "same_date": b["date"] == f["date"],
                "same_date_end": b["date_end"] == f["date_end"],
                "same_state": (b["state"] or "") == (f["state"] or ""),
                "fc_grounded": f["grounded"],
            })
        else:
            out.append({"source_key": b["source_key"], "match": "bs4_only",
                        "bs4_name": b["event_name"], "bs4_date": b["date"],
                        "bs4_date_end": b["date_end"], "bs4_location": b["location"],
                        "bs4_state": b["state"]})
    for j, f in enumerate(fc):
        if j not in used:
            out.append({"source_key": f["source_key"], "match": "firecrawl_only",
                        "fc_name": f["event_name"], "fc_date": f["date"],
                        "fc_date_end": f["date_end"], "fc_location": f["location"],
                        "fc_state": f["state"], "fc_grounded": f["grounded"]})
    return out


def _write(path: Path, rows: list[dict], fields: list[str] | None = None) -> None:
    fields = fields or sorted({k for r in rows for k in r}) or ["empty"]
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="*", choices=sorted(BS4_ADAPTERS), help="limit to these sources")
    ap.add_argument("--out", default=str(ROOT / "data" / "firecrawl_runs" / date.today().isoformat()))
    args = ap.parse_args()
    keys = args.only or list(BS4_ADAPTERS)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    n_pages = sum(s.key in keys for s in DEFAULT_SOURCES)
    print(f"Sources: {', '.join(keys)}  |  Firecrawl pages: {n_pages} (~{n_pages * 5} credits)")

    bs4_rows, bs4_timing = await run_bs4(keys)
    fc_rows, fc_pages = await run_firecrawl(keys, out / "raw")
    matches = match_events(bs4_rows, fc_rows)

    _write(out / "candidates_bs4.csv", bs4_rows, EVENT_FIELDS)
    _write(out / "candidates_firecrawl.csv", fc_rows, EVENT_FIELDS)
    _write(out / "timing_bs4.csv", bs4_timing)
    _write(out / "pages_firecrawl.csv", fc_pages)
    _write(out / "matches.csv", matches)

    both = sum(m["match"] == "both" for m in matches)
    print(f"BS4 events: {len(bs4_rows)}   Firecrawl events: {len(fc_rows)}   matched: {both}")
    print(f"Credits used: {sum(p['credits'] for p in fc_pages)}   Output: {out}")


if __name__ == "__main__":
    asyncio.run(main())
