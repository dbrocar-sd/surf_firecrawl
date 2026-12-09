"""Venue lookup for the maps, offline."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from surf_firecrawl.maps import by_area, events_on_map, load_venues, venue_for

VENUES = load_venues(Path(__file__).resolve().parents[1] / "data" / "venues.csv")


def test_specific_venue_wins_over_town():
    assert venue_for("Huntington Beach Pier, Huntington Beach, CA", VENUES)["venue"] == "Huntington Beach Pier"
    assert venue_for("9th Street, Huntington Beach, CA", VENUES)["venue"] == "9th Street, Huntington Beach"
    assert venue_for("Oceanside Harbor South Jetty, Oceanside, CA", VENUES)["venue"] == "Oceanside South Jetty"
    assert venue_for("Oceanside, CA", VENUES)["venue"] == "Oceanside"


def test_spelling_variants_and_unknowns():
    assert venue_for("T Street San Clemente, San Clemente, CA", VENUES)["area"] == "San Clemente"
    assert venue_for("T-Street, San Clemente, CA", VENUES)["area"] == "San Clemente"
    assert venue_for(None, VENUES) is None
    assert venue_for("Somewhere Unknown, CA", VENUES) is None


def test_events_on_map_uses_the_finders_location():
    matches = pd.DataFrame([
        {"source_key": "wsa", "match": "both", "bs4_name": "A", "bs4_date": "2027-01-02",
         "bs4_location": "Oceanside Pier, CA", "fc_name": "A", "fc_date": "2027-01-02", "fc_location": None},
        {"source_key": "nssa", "match": "firecrawl_only", "bs4_name": None, "bs4_date": None,
         "bs4_location": None, "fc_name": "B", "fc_date": "2027-03-05",
         "fc_location": "Seaside Reef, Cardiff by the Sea, CA"},
        {"source_key": "usa_surfing", "match": "bs4_only", "bs4_name": "C", "bs4_date": "2027-04-01",
         "bs4_location": None, "fc_name": None, "fc_date": None, "fc_location": None},
    ])
    ev = events_on_map(matches, VENUES)
    assert list(ev.area[:2]) == ["Oceanside", "Cardiff"] and pd.isna(ev.area[2])
    areas = by_area(ev)
    assert set(areas.area) == {"Oceanside", "Cardiff"} and areas.events.sum() == 2
