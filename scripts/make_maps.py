"""Draw where the events from a comparison run are.

    python scripts/make_maps.py                     # uses data/firecrawl_runs/2026-12-07-full
    python scripts/make_maps.py --run data/firecrawl_runs/<name>

Writes docs/event_map.html (interactive, needs `folium`) and docs/event_map.png
(static, needs `basemap` and `basemap-data-hires`; skipped with a note if missing).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from surf_firecrawl.maps import events_on_map, interactive_map, load_venues, static_map  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", type=Path, default=ROOT / "data" / "firecrawl_runs" / "2026-12-07-full")
    ap.add_argument("--out", type=Path, default=ROOT / "docs")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    events = events_on_map(pd.read_csv(args.run / "matches.csv"), load_venues(ROOT / "data" / "venues.csv"))
    missing = events[events.lat.isna() & events.location.notna()]
    if len(missing):
        print("Locations with no venue in data/venues.csv (add a row to map them):")
        for loc in sorted(missing.location.unique()):
            print("  -", loc)

    interactive_map(events).save(args.out / "event_map.html")
    print("wrote", args.out / "event_map.html")
    try:
        print("wrote", static_map(events, args.out / "event_map.png"))
    except ImportError as e:
        print("skipped PNG:", e)


if __name__ == "__main__":
    main()
