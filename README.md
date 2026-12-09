# Surf Firecrawl: hand-written scrapers vs. Firecrawl AI extraction

MSBA 503 final project, the Firecrawl half of our surf-competition crawler project.

**Question:** when collecting surf-contest events from 7 official websites, does Firecrawl, a scraping
API that uses an AI model to fill in a data template, collect more complete and more accurate data than the
hand-written BeautifulSoup scrapers, and what does it cost?

> **This repo is an add-on.** The code plugs into the main surf crawler project and imports
> its scrapers. To run it, copy these folders into that repo at the same paths.

## Results (run of 2026-12-07, all 7 sources)

| | BeautifulSoup scrapers | Firecrawl |
|---|---|---|
| Events found | 52 | 53 (47 matched) |
| Date and state agreement on matched events | — | 100% on NSSA, USA Surfing, WSA, SurfSignup |
| Passed the made-up-data check | — | 53 / 53 |
| Runtime | 17 s | 270 s |
| Cost per run | $0 | 70 credits |

Notable cases:
- **WSL:** Firecrawl found 0 events vs 2. The listing page shows dates without years, and the
  scraper reads each event's own page to get them.
- **NSSA Hawaii, "March, 2027 TBD":** Firecrawl sometimes invents a start date of March 1. The quote
  is real, so the made-up-data check alone does not catch it.
- **Finding new sources:** one Firecrawl search found Hawaii contest calendars the crawler never
  checks, including an official honolulu.gov permit calendar.

The analysis, tables and charts are in `notebooks/firecrawl_vs_bs4.ipynb`.

## Files

| File | Purpose |
|---|---|
| `app/crawler/adapters/firecrawl_extract.py` | `FirecrawlAdapter`: same interface as the BeautifulSoup scrapers. One template and one prompt cover every source. |
| `scripts/firecrawl_compare.py` | Runs both tools on the same pages on the same day and saves CSVs to `data/firecrawl_runs/`. |
| `notebooks/firecrawl_vs_bs4.ipynb` | The analysis: coverage, agreement, made-up-data check, cost, hand-checked accuracy, charts. |
| `tests/test_adapter_firecrawl.py` | 8 offline tests with a fake API, so no credits are used. |

## How the Firecrawl scraper works

1. Sends each source page to Firecrawl's `/v2/scrape` endpoint, asking for the page text and for JSON
   filled from a Pydantic template, with a prompt that forbids guessing years.
2. Checks every returned event: real dates, end on or after start, not already over, a real US
   state code, and an actual competition.
3. **Made-up-data check:** each event must include a quote from the page. If the quote is not in
   the page text, the event is marked `needs_review` instead of being published.
4. Converts events to the crawler's own `CandidateEvent` format, so the rest of the pipeline works unchanged.

## How to run it

1. Make a free account at https://www.firecrawl.dev (1,000 credits/month, no card) and copy the
   API key. **Never commit the key.** Keep it in Colab Secrets or your terminal.

**Google Colab (what we used)**

2. Put the main repo, with these files added, in Google Drive (My Drive).
3. In Colab, add a Secret named `FIRECRAWL_API_KEY` (key icon, left sidebar).
4. Open `notebooks/firecrawl_vs_bs4.ipynb` from Drive with Colab, then Runtime → Run all.
   - `MODE = "full"` uses about 75 credits; `"trial"` uses about 15.
   - `RUN_SCRAPE = False` re-analyzes saved results for free.

**Local Jupyter or terminal (from the main repo's folder)**

2. `pip install -r requirements.txt firecrawl-py pandas matplotlib`
3. Mac/Linux: `export FIRECRAWL_API_KEY=fc-...` · Windows: `set FIRECRAWL_API_KEY=fc-...`
4. `python scripts/firecrawl_compare.py` (add `--only wsa surfsignup_wsa nssa` for a cheap trial),
   then run the notebook.

## Acknowledgments

Firecrawl's extraction uses an AI model. This code was drafted with help from Claude (Anthropic)
and reviewed and run by the team.
