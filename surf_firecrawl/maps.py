"""Put the events from a comparison run on a map.

Venue coordinates come from data/venues.csv: hand-entered, approximate (within a
few hundred meters) positions of each surf break, matched to an event's location
text by keyword. Nothing is geocoded online, so the maps are reproducible.

Two outputs:
  * an interactive map (Leaflet, via folium): one dot per venue, colored by which
    tool found its events; click a dot for the event list.
  * a static PNG (matplotlib + basemap coastlines) for the README: Southern
    California, with Florida and Hawaii insets.
"""

from __future__ import annotations

import html
from pathlib import Path

import pandas as pd

FOUND_BY = {
    "both": ("Both tools", "#2b6cb0"),
    "bs4_only": ("Hand-written scrapers only", "#dd6b20"),
    "firecrawl_only": ("Firecrawl only", "#2f855a"),
}
SOURCE_NAMES = {
    "usa_surfing": "USA Surfing", "wsa": "WSA", "surfsignup_wsa": "WSA (SurfSignup)",
    "nssa": "NSSA", "wsl": "WSL", "doheny_longboard": "Doheny Longboard",
    "scholastic": "Scholastic Surf Series",
}


def load_venues(path: str | Path) -> list[dict]:
    """Venue table, in file order (more specific keywords must come first)."""
    rows = pd.read_csv(path).to_dict("records")
    for r in rows:
        r["keywords"] = [k.strip().lower() for k in str(r["keywords"]).split("|") if k.strip()]
    return rows


def venue_for(location: str | None, venues: list[dict]) -> dict | None:
    """First venue whose keyword appears in the location text, or None."""
    text = (location or "").lower()
    if not text:
        return None
    for v in venues:
        if any(k in text for k in v["keywords"]):
            return v
    return None


def events_on_map(matches: pd.DataFrame, venues: list[dict]) -> pd.DataFrame:
    """One row per event in matches.csv, with its venue and coordinates (None if unknown)."""
    rows = []
    for m in matches.to_dict("records"):
        found = m["match"]
        prefer_fc = found == "firecrawl_only"
        name = m.get("fc_name") if prefer_fc else m.get("bs4_name")
        start = m.get("fc_date") if prefer_fc else m.get("bs4_date")
        loc = m.get("fc_location") if prefer_fc else m.get("bs4_location")
        if found == "both" and (pd.isna(loc) or not loc):
            loc = m.get("fc_location")
        loc = None if pd.isna(loc) else loc
        v = venue_for(loc, venues)
        rows.append({
            "source_key": m["source_key"], "found_by": found, "event_name": name, "date": start,
            "location": loc, "venue": v["venue"] if v else None, "area": v["area"] if v else None,
            "lat": v["lat"] if v else None, "lon": v["lon"] if v else None,
            "region": v["region"] if v else "No location given",
        })
    return pd.DataFrame(rows)


def by_area(events: pd.DataFrame) -> pd.DataFrame:
    """Event counts per town-level area and per who-found-it, placed at the area's average venue position."""
    mapped = events.dropna(subset=["lat"])
    pos = mapped.groupby("area")[["lat", "lon"]].mean()
    counts = mapped.groupby(["area", "region", "found_by"]).size().rename("events").reset_index()
    return counts.join(pos, on="area")


# ---------------------------------------------------------------------------
# Interactive map
# ---------------------------------------------------------------------------
def interactive_map(events: pd.DataFrame, title: str = "Surf contests found by each tool"):
    import folium

    # Esri basemaps: no API key, and they load when the HTML file is opened straight from disk
    # (OpenStreetMap's own tile servers refuse requests from local files).
    fmap = folium.Map(location=[33.35, -117.75], zoom_start=8, control_scale=True, tiles=None)
    esri = "https://server.arcgisonline.com/ArcGIS/rest/services/{}/MapServer/tile/{{z}}/{{y}}/{{x}}"
    folium.TileLayer(esri.format("Canvas/World_Light_Gray_Base"), name="Light gray map",
                     attr="Tiles &copy; Esri &mdash; Esri, HERE, Garmin, &copy; OpenStreetMap contributors",
                     max_zoom=16).add_to(fmap)
    folium.TileLayer(esri.format("World_Imagery"), name="Satellite",
                     attr="Tiles &copy; Esri &mdash; Source: Esri, Maxar, Earthstar Geographics", max_zoom=18,
                     show=False).add_to(fmap)
    mapped = events.dropna(subset=["lat"])
    for found, (label, color) in FOUND_BY.items():
        layer = folium.FeatureGroup(name=f"{label} ({(events.found_by == found).sum()})")
        sub = mapped[mapped.found_by == found]
        for (venue, lat, lon), grp in sub.groupby(["venue", "lat", "lon"]):
            # nudge categories apart so dots at one venue don't hide each other
            dlat = {"both": 0.0, "bs4_only": 0.012, "firecrawl_only": -0.012}[found]
            items = "".join(
                f"<li>{html.escape(str(r.event_name))} &middot; {html.escape(str(r.date))} "
                f"<span style='color:#666'>({html.escape(SOURCE_NAMES.get(r.source_key, r.source_key))})</span></li>"
                for r in grp.sort_values("date").itertuples()
            )
            popup = folium.Popup(
                f"<b>{html.escape(venue)}</b><br>{label}: {len(grp)} event(s)<ul style='padding-left:16px'>{items}</ul>",
                max_width=380,
            )
            folium.CircleMarker(
                location=[lat + dlat, lon], radius=5 + 2.2 * len(grp) ** 0.5 * 2, color="white", weight=1,
                fill=True, fill_color=color, fill_opacity=0.85, popup=popup,
                tooltip=f"{venue}: {len(grp)} ({label.lower()})",
            ).add_to(layer)
        layer.add_to(fmap)
    folium.LayerControl(collapsed=False).add_to(fmap)

    unmapped = events[events.lat.isna()]
    note = (f"{len(events)} events from the 2026-12-07 run &middot; {len(unmapped)} had no usable location "
            f"&middot; venue positions are approximate") if len(events) else ""
    fmap.get_root().html.add_child(folium.Element(
        "<div style='position:fixed;top:10px;left:50px;z-index:9999;background:white;padding:8px 12px;"
        "border-radius:6px;box-shadow:0 1px 4px rgba(0,0,0,.3);font:14px/1.35 system-ui,sans-serif'>"
        f"<b>{html.escape(title)}</b><br><span style='font-size:12px;color:#555'>{note}. "
        "Zoom out for Florida and Hawaii.</span></div>"
    ))
    return fmap


# ---------------------------------------------------------------------------
# Static image
# ---------------------------------------------------------------------------
def static_map(events: pd.DataFrame, out_png: str | Path, title: str = "Surf contests found by each tool, 2026-12-07 run"):
    """PNG with a Southern California panel and Florida / Hawaii insets. Needs `basemap` and `basemap-data-hires`."""
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    try:
        from mpl_toolkits.basemap import Basemap
    except ImportError as e:  # pragma: no cover - optional dependency
        raise ImportError("The static map needs: pip install basemap basemap-data-hires") from e

    counts = by_area(events)
    fig = plt.figure(figsize=(11, 8.2), dpi=150)
    main = fig.add_axes([0.03, 0.08, 0.66, 0.82])
    fl_ax = fig.add_axes([0.71, 0.50, 0.27, 0.36])
    hi_ax = fig.add_axes([0.71, 0.10, 0.27, 0.30])

    def draw(ax, box, res, offset, label_venues, label_size):
        m = Basemap(llcrnrlon=box[0], llcrnrlat=box[1], urcrnrlon=box[2], urcrnrlat=box[3],
                    resolution=res, projection="merc", ax=ax)
        m.drawmapboundary(fill_color="#eaf2f8")
        m.fillcontinents(color="#f7f5ef", lake_color="#eaf2f8")
        m.drawcoastlines(linewidth=0.5, color="#8a8a8a")
        m.drawstates(linewidth=0.4, color="#b5b5b5")
        sub = counts[(counts.lon.between(box[0], box[2])) & (counts.lat.between(box[1], box[3]))]
        for found, (_, color) in FOUND_BY.items():
            s = sub[sub.found_by == found]
            if s.empty:
                continue
            dx = {"both": 0.0, "bs4_only": offset, "firecrawl_only": -offset}[found]
            x, y = m((s.lon + dx).values, s.lat.values)
            ax.scatter(x, y, s=28 + 26 * s.events, c=color, edgecolors="white", linewidths=0.8, zorder=5, alpha=0.9)
        if label_venues:
            tot = sub.groupby(["area", "lat", "lon"]).events.sum().reset_index()
            for r in tot.itertuples():
                x, y = m(r.lon + offset * 3, r.lat)
                ax.annotate(f"{r.area} ({r.events})", (x, y), fontsize=label_size, color="#222",
                            va="center", zorder=6)
        return m

    draw(main, (-119.9, 32.6, -116.6, 34.55), "h", 0.035, True, 8)
    main.set_title("Southern California", fontsize=10, loc="left")
    draw(fl_ax, (-82.0, 28.6, -80.3, 30.7), "h", 0.03, True, 7)
    fl_ax.set_title("Florida", fontsize=9, loc="left")
    draw(hi_ax, (-160.4, 18.8, -154.7, 22.3), "i", 0.08, True, 7)
    hi_ax.set_title("Hawaii", fontsize=9, loc="left")

    n_unmapped = int(events.lat.isna().sum())
    n_outside = int((events.region == "Outside US").sum())
    handles = [Line2D([0], [0], marker="o", ls="", markersize=9, markerfacecolor=c, markeredgecolor="white",
                      label=f"{lab} ({(events.found_by == k).sum()})") for k, (lab, c) in FOUND_BY.items()]
    main.legend(handles=handles, loc="lower left", fontsize=8, frameon=True, title="Found by", title_fontsize=8)
    fig.suptitle(title, fontsize=13, x=0.03, ha="left", y=0.97)
    fig.text(0.03, 0.035,
             f"{len(events)} events, grouped by town. Dot size = number of events; numbers in brackets are town totals. "
             f"Not shown: {n_unmapped} with no location, {n_outside} outside the US (El Salvador). "
             "Venue positions are approximate.",
             fontsize=7.5, color="#555")
    fig.savefig(out_png, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return Path(out_png)
