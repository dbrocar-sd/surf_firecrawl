# Firecrawl arm of the project: guide

This folder adds a second way to collect events: **Firecrawl**, a web-scraping API that
returns clean markdown and can fill a JSON schema with an LLM. Nothing here changes the
existing crawler. `python run.py --discover` behaves exactly as before.

## What was added

| File | Purpose |
|---|---|
| `app/crawler/adapters/firecrawl_extract.py` | `FirecrawlAdapter`: same `SourceAdapter` interface as the 8 BS4 adapters, so it can be dropped into the orchestrator later. One schema + one prompt cover every source. |
| `scripts/firecrawl_compare.py` | Runs BS4 adapters and Firecrawl on the same pages, same day; writes CSVs to `data/firecrawl_runs/<date>/`. No DB writes. |
| `notebooks/firecrawl_vs_bs4.ipynb` | The analysis: coverage, agreement, hallucination check, cost, hand-labeled accuracy, charts. |
| `tests/test_adapter_firecrawl.py` | 7 offline tests (mocked API, no credits). `pytest tests/test_adapter_firecrawl.py` |

## Quick start

1. Make a free account at https://www.firecrawl.dev (1,000 credits/month, no card). Copy the key (`fc-...`).
   **Never commit the key.** It lives only in Colab Secrets or your terminal.

**Google Colab (what we used)**

2. Put the repo folder in Google Drive (My Drive).
3. In Colab, add a Secret named `FIRECRAWL_API_KEY` (key icon, left sidebar).
4. Open `notebooks/firecrawl_vs_bs4.ipynb` from Drive with Colab → Runtime → Run all.
   The first cell finds the repo, installs packages and loads the key.
   `MODE = "full"` (~75 credits) or `"trial"` (~15); `RUN_SCRAPE = False` re-analyzes saved results for free.

**Local Jupyter / terminal**

2. `pip install -r requirements.txt firecrawl-py pandas matplotlib`
3. Mac/Linux: `export FIRECRAWL_API_KEY=fc-...` · Windows: `set FIRECRAWL_API_KEY=fc-...`
4. `python scripts/firecrawl_compare.py` (add `--only wsa surfsignup_wsa nssa` for a cheap trial), then run the notebook.

## Results (run of 2026-12-07, all 7 sources)

| | BeautifulSoup adapters | Firecrawl |
|---|---|---|
| Events found | 52 | 53 (47 matched) |
| Date/state agreement on matched events | — | 100% on NSSA, USA Surfing, WSA, SurfSignup |
| Passed grounding check | — | 53 / 53 |
| Runtime | 17 s | 270 s |
| Cost per run | $0 | 70 credits |

Saved outputs: `data/firecrawl_runs/2026-12-07-full/`. Notable cases: WSL (Firecrawl 0 vs 2,
dates without years on the listing page), NSSA Hawaii "March, 2027 TBD" (Firecrawl sometimes
invents March 1; the quote check alone does not catch it).

## How the adapter works

1. POST each source URL to `https://api.firecrawl.dev/v2/scrape` asking for two formats:
   `markdown` (the page text) and `json` (with the `ExtractedPage` Pydantic schema + a prompt
   that forbids guessing years).
2. Validate every returned event: real ISO dates, end ≥ start, not already over, a real US
   state code, `is_competition = true`.
3. **Grounding check** (hallucination guard): each event must quote `evidence` from the page;
   if the quote is not in the markdown, the event is set to `needs_review`, confidence 0.4.
4. Map to the repo's `CandidateEvent`, so dedup, geocoding and the DB code all work unchanged.

To use it in the real pipeline later (agree with your partner first), add
`FirecrawlAdapter` to `ALL_ADAPTERS` in `app/crawler/adapters/__init__.py`, or
better, only for the sources where it wins the comparison.

## Credits

| Action | Credits |
|---|---|
| Scrape one page (markdown) | 1 |
| Scrape + JSON extraction | 5 (1 + 4) |
| Full comparison run (15 pages) | ~75 |

Check balance: dashboard at firecrawl.dev, or `firecrawl credit-usage` with the CLI.

## Course fit (for the slides and Q&A)

- **Lecture link:** BeautifulSoup = static HTML + your own rules; Selenium = browser for JS
  pages. Firecrawl does the browser rendering on its servers and replaces hand-written rules
  with an LLM + schema. Syllabus outcome: "integrating Python with external applications / APIs".
- **Ethics (lecture slide 7):** only public event listings are scraped, at low volume (once a
  day, 2 concurrent requests). Check each site's robots.txt and terms and say so on a slide.
- **Original contribution:** a measured A/B test with a hand-labeled ground truth, a
  hallucination guard, and a cost model, rather than "we used a tool".
- **Academic honesty:** the syllabus requires citing AI tools. Firecrawl's extraction uses an
  LLM, and this code was drafted with Claude; say so in the acknowledgments. The rubric also asks
  each partner to state their % code contribution; this arm is a clean, separable piece of it.

## Likely Q&A

- *How do you know Firecrawl didn't make events up?* Grounding check + hand-labeled sample (notebook §5, §7).
- *Why not use Firecrawl everywhere?* Cost and determinism; where a site has a JSON feed
  (WSA, Doheny `?format=json`), a 20-line parser is free, fast and exact.
- *What happens when a site redesigns?* BS4 parsers break silently (see the audit); the
  Firecrawl schema usually keeps working. That's the main argument for it.
- *Is the LLM output reproducible?* Not perfectly; raw responses are saved in `raw/` so every
  number in the slides can be traced to a saved response.
