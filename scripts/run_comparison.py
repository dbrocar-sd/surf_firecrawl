"""A/B test: hand-written BeautifulSoup scrapers vs Firecrawl AI extraction.

Runs Firecrawl on the 7 contest sources and compares it with the hand-written
scrapers' output, writing CSVs for notebooks/firecrawl_vs_bs4.ipynb:

    data/firecrawl_runs/<name>/
        candidates_bs4.csv        events from the hand-written scrapers
        candidates_firecrawl.csv  events from Firecrawl
        pages_firecrawl.csv       one row per page: seconds, credits, errors
        timing_bs4.csv            one row per scraper (only when they ran live)
        matches.csv               event pairs + field agreement + unmatched rows
        raw/                      full Firecrawl responses (page text + JSON)

The hand-written scrapers are in the team's private crawler repo, not here. Pick one:
    --team-repo PATH   run them live from a local copy of that repo (fair, same-day test)
    --bs4-csv PATH     reuse a saved candidates_bs4.csv (e.g. from the included 2026-12-07 run)
    neither            Firecrawl only

Usage (from this repo's folder):
    export FIRECRAWL_API_KEY=fc-...        # Windows: set FIRECRAWL_API_KEY=fc-...
    python scripts/run_comparison.py --bs4-csv data/firecrawl_runs/2026-12-07-full/candidates_bs4.csv
    python scripts/run_comparison.py --only wsa nssa     # a subset (5 credits per page)
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from surf_firecrawl.compare import EVENT_FIELDS, match_events, read_rows, write_rows  # noqa: E402
from surf_firecrawl.extract import DEFAULT_SOURCES, FirecrawlAdapter  # noqa: E402

SOURCE_KEYS = sorted({s.key for s in DEFAULT_SOURCES})

# source key -> (module, class) in the team's private crawler repo
TEAM_SCRAPERS = {
    "usa_surfing": ("usa_surfing", "USASurfingAdapter"),
    "wsa": ("wsa", "WSAAdapter"),
    "surfsignup_wsa": ("surfwsa_signup", "SurfSignupAdapter"),
    "nssa": ("nssa", "NSSAAdapter"),
    "wsl": ("wsl", "WSLAdapter"),
    "doheny_longboard": ("doheny_longboard", "DohenyLongboardAdapter"),
    "scholastic": ("scholastic", "ScholasticSurfSeriesAdapter"),
}


def _fc_row(ev) -> dict:
    return {
        "extractor": "firecrawl", "source_key": ev.source_key, "event_name": ev.event_name,
        "date": ev.start_date, "date_end": ev.end_date, "location": ev.location, "state": ev.state,
        "status": ev.status, "confidence_score": ev.confidence, "source_url": ev.source_url,
        "grounded": ev.grounded, "evidence": ev.evidence,
    }


async def run_team_scrapers(team_repo: Path, keys: list[str]) -> tuple[list[dict], list[dict]]:
    import importlib

    sys.path.insert(0, str(team_repo.resolve()))
    rows, timing = [], []
    for key in keys:
        mod_name, cls_name = TEAM_SCRAPERS[key]
        t0, err, events = time.perf_counter(), "", []
        try:
            mod = importlib.import_module(f"app.crawler.adapters.{mod_name}")
            events = list(await getattr(mod, cls_name)().fetch())
        except Exception as e:  # a broken scraper is a finding, keep going
            err = str(e)[:300]
        timing.append({"source_key": key, "seconds": round(time.perf_counter() - t0, 2),
                       "n_events": len(events), "error": err})
        for ev in events:
            rows.append({
                "extractor": "bs4", "source_key": key, "event_name": ev.event_name,
                "date": ev.date, "date_end": ev.date_end, "location": ev.location, "state": ev.state,
                "status": ev.status, "confidence_score": ev.confidence_score,
                "source_url": ev.sources[0].url if ev.sources else "", "grounded": "", "evidence": "",
            })
    return rows, timing


async def run_firecrawl(keys: list[str], raw_dir: Path) -> tuple[list[dict], list[dict]]:
    adapter = FirecrawlAdapter(sources=[s for s in DEFAULT_SOURCES if s.key in keys], raw_dir=raw_dir)
    events = await adapter.fetch()
    pages = []
    for p in adapter.page_results:
        pages.append({
            "source_key": p.source.key, "url": p.source.url, "ok": p.ok,
            "seconds": round(p.seconds, 2), "credits": p.credits, "n_extracted": len(p.events),
            "n_kept": sum(ev.listing_url == p.source.url for ev in events),
            "markdown_chars": len(p.markdown), "error": p.error or "",
        })
    return [_fc_row(ev) for ev in events], pages


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="*", choices=SOURCE_KEYS, help="limit to these sources")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--team-repo", type=Path, help="local copy of the team crawler repo")
    group.add_argument("--bs4-csv", type=Path, help="saved candidates_bs4.csv to compare against")
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "firecrawl_runs" / date.today().isoformat())
    args = ap.parse_args()

    keys = args.only or SOURCE_KEYS
    args.out.mkdir(parents=True, exist_ok=True)
    n_pages = sum(s.key in keys for s in DEFAULT_SOURCES)
    print(f"Sources: {', '.join(keys)}  |  Firecrawl pages: {n_pages} (~{n_pages * 5} credits)")

    bs4_rows, bs4_timing, bs4_note = [], [], "none (Firecrawl only)"
    if args.team_repo:
        bs4_rows, bs4_timing = await run_team_scrapers(args.team_repo, keys)
        bs4_note = f"live from {args.team_repo}"
    elif args.bs4_csv:
        bs4_rows = [r for r in read_rows(args.bs4_csv) if r["source_key"] in keys]
        bs4_note = f"saved file {args.bs4_csv} (not the same day as this Firecrawl run)"

    fc_rows, fc_pages = await run_firecrawl(keys, args.out / "raw")
    matches = match_events(bs4_rows, fc_rows)

    write_rows(args.out / "candidates_bs4.csv", bs4_rows, EVENT_FIELDS)
    write_rows(args.out / "candidates_firecrawl.csv", fc_rows, EVENT_FIELDS)
    write_rows(args.out / "pages_firecrawl.csv", fc_pages)
    write_rows(args.out / "matches.csv", matches)
    if bs4_timing:
        write_rows(args.out / "timing_bs4.csv", bs4_timing)

    both = sum(m["match"] == "both" for m in matches)
    print(f"BS4 events: {len(bs4_rows)} ({bs4_note})")
    print(f"Firecrawl events: {len(fc_rows)}   matched: {both}")
    print(f"Credits used: {sum(p['credits'] for p in fc_pages)}   Output: {args.out}")


if __name__ == "__main__":
    asyncio.run(main())
