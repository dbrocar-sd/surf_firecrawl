# Surf Firecrawl: hand-written scrapers vs. Firecrawl AI extraction

MSBA 503 final project, the Firecrawl half of our surf-competition crawler project.

**Question:** when collecting surf-contest events from 7 official websites, does Firecrawl, a scraping
API that uses an AI model to fill in a data template, collect more complete and more accurate data than the
team's hand-written BeautifulSoup scrapers, and what does it cost?

This repo is self-contained. The hand-written scrapers live in the team's private crawler repo;
their output from the comparison run is saved in `data/`, so the full comparison can be
reviewed here without that code or an API key.

## Results (run of 2026-12-07, all 7 sources, both tools on the same day)

| | BeautifulSoup scrapers | Firecrawl |
|---|---|---|
| Events found | 52 | 53 (47 matched) |
| Date and state agreement on matched events | — | 100% on NSSA, USA Surfing, WSA, SurfSignup |
| Passed the made-up-data check | — | 53 / 53 |
| Runtime | 17 s | 270 s |
| Cost per run | $0 | 70 credits |

Notable cases:
- **WSL:** Firecrawl found 0 events vs 2. The listing page shows dates without years, and the
  hand-written scraper reads each event's own page to get them.
- **NSSA Hawaii, "March, 2027 TBD":** Firecrawl sometimes invents a start date of March 1. The quote
  is real, so the made-up-data check alone does not catch it.
- **Finding new sources:** one Firecrawl search found Hawaii contest calendars the crawler never
  checks, including an official honolulu.gov permit calendar.

Full analysis, tables and charts: [`notebooks/firecrawl_vs_bs4.ipynb`](notebooks/firecrawl_vs_bs4.ipynb).

## Where the events are

![Map of surf contests found by each tool](docs/event_map.png)

Most contests are on the Southern California coast between Huntington Beach and Oceanside, and the two
tools agree on almost all of them. The events only one tool found:
- **Hand-written scrapers only:** the WSL Pipe Masters and its trials on Oahu, and 3 Scholastic Surf Series
  contests (Oceanside, Ventura).
- **Firecrawl only:** 4 Scholastic contests (Oceanside, San Clemente), mostly the state championships split
  into separate events; the NSSA National Airshow Championships in Huntington Beach, which shares dates and
  venue with the Open Championships; and the World Surfing Games in El Salvador, outside the US.

For an interactive version (click a dot to see its events), download
[`docs/event_map.html`](docs/event_map.html) and open it in a browser. Venue positions are
hand-entered approximations in [`data/venues.csv`](data/venues.csv).

## What's in this repo

| Path | Purpose |
|---|---|
| `surf_firecrawl/extract.py` | The Firecrawl scraper: one template and one prompt cover all 7 sources, plus the date, state and made-up-data checks. |
| `surf_firecrawl/models.py` | The event format and date helpers. |
| `surf_firecrawl/compare.py` | Pairs up events from the two tools and scores agreement. |
| `scripts/run_comparison.py` | Runs Firecrawl and compares it with the hand-written scrapers' output. |
| `scripts/make_maps.py` | Draws the event maps in `docs/` from a run's results. |
| `surf_firecrawl/maps.py` | Matches event locations to venues and draws the maps. |
| `data/venues.csv` | Approximate coordinates of each surf venue, hand-entered. |
| `notebooks/firecrawl_vs_bs4.ipynb` | The analysis: coverage, agreement, made-up-data check, cost, hand-checked accuracy, charts. |
| `data/firecrawl_runs/2026-12-07-full/` | Saved results of the comparison run (CSV). |
| `tests/` | 16 offline tests with a fake API, so no credits are used. Run `pytest`. |

## How the Firecrawl scraper works

1. Sends each source page to Firecrawl's `/v2/scrape` endpoint, asking for the page text and for JSON
   filled from a Pydantic template, with a prompt that forbids guessing years.
2. Checks every returned event: real dates, end on or after start, not already over, a real US
   state code, and an actual competition.
3. **Made-up-data check:** each event must include a quote from the page. If the quote is not in
   the page text, the event is marked `needs_review` instead of being kept as confirmed.

## How to run it

**See the results (free, no account needed)**
- **Colab:** put this repo folder in Google Drive (My Drive), open
  `notebooks/firecrawl_vs_bs4.ipynb` with Colab, then Runtime → Run all.
- **Local:** `pip install -r requirements.txt`, then open the notebook in Jupyter and run all cells.

The notebook loads the saved 2026-12-07 run. Live cells are skipped without an API key.

**Run Firecrawl yourself**
1. Make a free account at https://www.firecrawl.dev (1,000 credits/month, no card) and copy the API key.
   **Never commit the key.** Keep it in Colab Secrets or your terminal.
2. Colab: add a Secret named `FIRECRAWL_API_KEY` (key icon, left sidebar).
   Local: `export FIRECRAWL_API_KEY=fc-...` (Windows: `set FIRECRAWL_API_KEY=fc-...`).
3. In the notebook, set `RUN_SCRAPE = True` (about 75 credits), or from a terminal:

   ```bash
   # compare against the saved scraper output
   python scripts/run_comparison.py --bs4-csv data/firecrawl_runs/2026-12-07-full/candidates_bs4.csv
   # with access to the team crawler repo: a fair same-day comparison
   python scripts/run_comparison.py --team-repo /path/to/team-crawler
   # cheap trial, about 15 credits
   python scripts/run_comparison.py --only wsa surfsignup_wsa nssa
   ```

Full Firecrawl responses are saved under each run's `raw/` folder for checking. They contain copies of
other websites' pages, so `.gitignore` keeps them out of this public repo.

## Acknowledgments

The contest scrapers we compared against were written by Ivona Jambrecic for the team's surf
crawler project and are not included here. Firecrawl's extraction uses an AI model. This code was
drafted with help from Claude (Anthropic) and reviewed and run by the team.
