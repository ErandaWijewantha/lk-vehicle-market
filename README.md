# LK Vehicle Market

Tracks the Sri Lankan used-vehicle market by scraping public ads from [riyasewana.com](https://riyasewana.com)
whenever you run it, re-checking every listed ad about once a week, and browsing it all in a small web UI.

Categories: cars, suvs, vans, motorcycles, pickups. Paused for now: three-wheels, lorries, heavy-duties.
Their ads collected so far stay in the database but aren't scraped or shown; to resume one, move it from
`PAUSED` to `CATEGORIES` in [db.py](db.py) and it continues from where it stopped.

## How it works

> **Runs locally for now.** riyasewana sits behind Cloudflare, which blocks GitHub's servers (the first request was refused on
> 2026-12-08). So the scraper runs on your own PC with [run.ps1](run.ps1), at whatever times you
> run it. The GitHub schedule is switched off; see *GitHub Actions (off)* below.

Each `.\run.ps1` runs [scraper.py](scraper.py) with:

| Job | What | Budget per run |
|---|---|---|
| **fresh** | reads each category from page 1, stops at the first page with no new ads | ≤ 25 pages per category, usually 1–5 |
| **details** | opens queued ads, newest first, for specs, images, description | 600 ads |
| **sweep** (first successful run of each day) | reads all listing pages in turn, continuing from where it stopped last time (see below) | 230 pages |

Running at random times is fine: *fresh* always catches up to the last ad it knows, however long the gap.
Before each run the database is copied to `data\vehicles.backup.db`.

- **Sweep.** Reads every listing page of every category, over and over: the 5 categories have about 1,600
  pages, so at 230 pages a day each ad is seen again about once a week.
  - The **first pass** of a category is the backfill: it collects the older ads.
  - **Later passes** re-observe every listed ad: each gets a price snapshot, so the price history,
    price changes and days listed fill in for all ads, not just new ones.
  - An ad not seen during a **whole pass** (one that started at page 1) is marked *no longer listed*
    (sold or removed). If it shows up again later, the mark is cleared. An ad page that's gone (HTTP 410)
    is marked straight away.
  - The category with the fewest finished passes goes first, so every category gets its pass in turn.
    The position is saved per category and shifted by the number of new ads added on top since
    (with a 2-page overlap), so new ads pushing the list down don't make it re-read the same ads.
- **Polite pacing.** One request at a time, random 3–8 s gaps, occasional 20–60 s pauses. On HTTP 403/429,
  or 5 errors in a row, the run stops, saves its progress, and exits with code 2.
- **Unexpected pages.** A listing page without the ad list, or an ad page without details, also stops the run.
  That catches site layout changes and "verify you're human" pages served with HTTP 200, instead of saving
  empty data. Past the last page the site serves page 1 again; the scraper recognises this from the page
  number the site reports and finishes that category's pass.

## What gets stored

SQLite, `data/vehicles.db`:
- `ads`: one row per ad, holding source, source link (`url`), category, title, price, make, model, manufacture year,
  register year*, mileage, gear, fuel, engine cc, condition, location, options, description (phone numbers removed),
  first/last seen dates, `detail_status` (`pending` = details queued, `done`, or `gone` = ad page removed),
  and `delisted` (date it was found no longer listed; empty = still listed)
- `snapshots`: price per ad per day it was seen (new ads, and every sweep pass), which gives each ad its price history
- `images`: full-size image URLs per ad (the images themselves aren't downloaded)
- `backfill_state`: sweep position per category: next page, finished passes, the date the current pass started
- `site_totals`: the site's own ad count per category per day, used for the coverage check
- `runs`: one row per scraper run, holding start/finish time, result (finished, blocked, stopped, failed),
  new ads, ads detailed, ads removed, requests, and the run's full log

*Register year isn't a structured field on the site, so it's pulled from the description text when the seller mentions it.

**Seller claims.** [claims.py](claims.py) reads the title and description of each ad with details and fills these
`ads` columns with what the seller *says* (not verified): `owners`, `accident_free`, `original_paint`,
`service_records`, `on_finance` (lease still to settle), `leasing_offered` (buyer can get a lease),
`documents_clear`, `urgent`, `negotiable` (also yes when the site shows no price), `seller_type` (dealer/private,
a guess from wording such as "(Pvt) Ltd" or "my car"), `colour`, `variant` ("G Grade"), `modifications`,
`sell_reason`. Empty means not mentioned, not "no". The rules are keyword patterns for English, Singlish and a few
Sinhala phrases, a first pass before any NLP. After changing them, run `python claims.py` to re-extract every ad,
and `python test_rules.py` to check the rules and the phone-number removal.

**Phone numbers** are removed from descriptions before saving, in any common format (0771234567, 077-123 4567,
070 24 70 942, (077)-5469744, +94 77 123 4567, emoji digits). Seller names aren't stored.

**Where the database lives.** Only on your PC, in `data\vehicles.db` (not committed to git).

## Use it
```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.\run.ps1                          # scrape (takes ~45–90 min with 600 detail pages)
.venv\Scripts\python app.py        # UI at http://127.0.0.1:5000
```

**Details catch-up:** `.
un.ps1 -DetailsOnly` (or *Details only* on the Run scraper page) opens every queued
ad page and nothing else, about 1 hour per 600 ads. Stop it any time; the rest stays queued.

**Quick test run:** `.venv\Scripts\python scraper.py --fresh --details 50 --categories cars`

## UI
The goal is collecting ad data for analysis later, so the home page is about the collection, not browsing.
- **Collection** (home, `/`): what to run next (today's regular scrape, a details catch-up, or nothing), headline
  numbers (ads collected against what the site lists, how many have full details, how many wait, how many are gone),
  coverage and re-scan position per category, new ads per day, how often each field is filled, the last runs, and
  the data downloads.
- **Get the data**: CSV downloads on the home page, UTF-8 so Excel shows Sinhala text: `/export/ads.csv` (one row
  per ad, all fields and seller claims, no phone numbers), `/export/prices.csv` (each price seen, per ad and day) and
  `/export/images.csv` (photo links). They include the paused categories. Or open `data\vehicles.db` with any SQLite
  tool.
- **Ads** (`/ads`): search by make, model or town (every word must match); dropdown filters apply as soon as you pick
  them; prices can be typed as `5000000`, `5,000,000`, `50 lakh` or `5m`; less-used filters (condition, fuel, seller
  claim, listing status, day seen, year) are under *More filters*. Active filters show as chips above the results:
  click one to remove it. Click anywhere on a card to open the ad.
- **Ad page**: photo gallery, price, listing status and key facts up top, then details, seller claims, days listed,
  price changes and price history, and the description.
- **Market stats**: how often each seller claim appears and its average price, ads seen, new ads, and average price
  per day per category, plus the top makes.
- **Run scraper**: start a *regular scrape* or a *details catch-up*, or stop the current run (it asks first; what
  was collected is kept). While a run is going, the page shows a progress bar and time left for detail pages and
  follows the log live, without reloading. Scrapes started here run on their own (through Windows' process service),
  so closing the page or restarting the app doesn't stop them; the page picks a running scrape up again, also one
  started from a terminal. A run whose process died is marked *interrupted*. Below is the history of every run with
  its result, what it added, and its log.

## Tuning
In [run.ps1](run.ps1): `--details 600` (detail pages per run) and `$sweep = 230` (sweep pages per day; lower
it to go easier on the site, at the cost of a longer re-check cycle).

## GitHub Actions (off)
[scrape.yml](.github/workflows/scrape.yml) is kept for later: it downloads the database from the `data` release,
scrapes, checks integrity and ad count, uploads it back, keeps weekly backups and a keep-alive commit.
It only works from an IP the site doesn't block, so to use it, register a
[self-hosted runner](https://docs.github.com/actions/hosting-your-own-runners) on a home PC, set
`runs-on: self-hosted`, upload your local `vehicles.db` to the `data` release, and uncomment the schedule.
