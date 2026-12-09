"""Pair up events from two extractors and score how well they agree."""

from __future__ import annotations

import csv
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

EVENT_FIELDS = [
    "extractor", "source_key", "event_name", "date", "date_end", "location", "state",
    "status", "confidence_score", "source_url", "grounded", "evidence",
]


def _sim(a: str | None, b: str | None) -> float:
    return SequenceMatcher(None, (a or "").lower(), (b or "").lower()).ratio()


def _days_apart(a: str | None, b: str | None) -> int:
    try:
        return abs((date.fromisoformat(a) - date.fromisoformat(b)).days)
    except (TypeError, ValueError):
        return 999


def match_events(bs4: list[dict], fc: list[dict]) -> list[dict]:
    """One-to-one pairing within each source: dates within 1 day, then the best text match.

    A same-day candidate gets a bonus, so a contest is not paired with a different
    contest the next day when its true partner exists.
    """
    out: list[dict] = []
    used: set[int] = set()
    for b in bs4:
        best, best_score = None, 0.0
        for j, f in enumerate(fc):
            if j in used or f["source_key"] != b["source_key"]:
                continue
            gap = _days_apart(b["date"], f["date"])
            if gap > 1:
                continue
            text = max(_sim(b["event_name"], f["event_name"]), _sim(b["location"], f["location"]))
            score = text + (0.25 if gap == 0 else 0.0)
            if text >= 0.35 and score > best_score:
                best, best_score = j, score
        if best is not None:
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


def read_rows(path: Path) -> list[dict]:
    """Read an events CSV, turning blank cells into None like the live extractors do."""
    with path.open(encoding="utf-8") as fh:
        return [{k: (v if v != "" else None) for k, v in r.items()} for r in csv.DictReader(fh)]


def write_rows(path: Path, rows: list[dict], fields: list[str] | None = None) -> None:
    fields = fields or sorted({k for r in rows for k in r}) or ["empty"]
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
