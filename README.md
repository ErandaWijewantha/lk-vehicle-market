# LK Vehicle Market

Tracks the Sri Lankan used-vehicle market by scraping public ads from [riyasewana.com](https://riyasewana.com)
whenever you run it, slowly backfilling older ads, and browsing it all in a small web UI.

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
| **backfill** (first successful run of each day) | reads older listing pages, continuing from where it stopped last time | 40 pages |

Running at random times is fine: *fresh* always catches up to the last ad it knows, however long the gap.
Price snapshots are per day, so an ad's history has a point for each day you ran it. Before each run the
database is copied to `data\vehicles.backup.db`.

- **Backfill position.** It's saved per category and shifted by the number of new ads added on top since
  the last backfill (with a 2-page overlap), so new ads pushing the list down don't make it re-read the same ads.
  It does one category at a time until that category reaches its last page.
- **Polite pacing.** One request at a time, random 3–8 s gaps, occasional 20–60 s pauses. On HTTP 403/429,
  or 5 errors in a row, the run stops, saves its progress, and exits with code 2.
- **Unexpected pages.** A listing page without the ad list, or an ad page without details, also stops the run.
  That catches site layout changes and "verify you're human" pages served with HTTP 200, instead of saving
  empty data. Past the last page the site serves page 1 again; the scraper recognises this from the page
  number the site reports and marks that category's backfill complete.

## What gets stored

SQLite, `data/vehicles.db`:
- `ads`: one row per ad, holding source, source link (`url`), category, title, price, make, model, manufacture year,
  register year*, mileage, gear, fuel, engine cc, condition, location, options, description (phone numbers removed),
  first/last seen dates, and `detail_status` (`pending` = details queued, `done`, or `gone` = ad removed)
- `snapshots`: price per ad **per scrape day**, which gives each ad a daily price history
- `images`: full-size image URLs per ad (the images themselves aren't downloaded)
- `backfill_state`: backfill position per category
- `site_totals`: the site's own ad count per category per day, used for the coverage check
- `runs`: one row per scraper run, holding start/finish time, result (finished, blocked, stopped, failed),
  new ads, ads detailed, ads removed, requests, and the run's full log

*Register year isn't a structured field on the site, so it's pulled from the description text when the seller mentions it.

**Where the database lives.** Only on your PC, in `data\vehicles.db` (not committed to git).

## Use it
```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.\run.ps1                          # scrape (takes ~45–90 min with 600 detail pages)
.venv\Scripts\python app.py        # UI at http://127.0.0.1:5000
```

**Quick test run:** `.venv\Scripts\python scraper.py --fresh --details 50 --categories cars`

## UI
- **Ads**: filter by scrape day, category, make, condition, fuel, year range, price range, and text search;
  each card links to the source ad
- **Ad page**: specs, image gallery, daily price history, and the source and source link
- **Daily stats**: coverage against the source per category, ads seen, new ads, and average price per day per
  category, plus the top makes
- **Run scraper**: *Start scrape* runs the same thing as `run.ps1` in the background, *Stop* ends it
  (progress so far is kept). Below is the history of every run (also runs started from a terminal): when,
  how long, result, what it added, and its log, which updates live while a run is going. Keep the app running
  until the scrape finishes. Don't also start `run.ps1` in a terminal at the same time.

## Tuning
In [run.ps1](run.ps1): `--details 600` (detail pages per run) and `$backfill = 40` (backfill pages per day).

## GitHub Actions (off)
[scrape.yml](.github/workflows/scrape.yml) is kept for later: it downloads the database from the `data` release,
scrapes, checks integrity and ad count, uploads it back, keeps weekly backups and a keep-alive commit.
It only works from an IP the site doesn't block, so to use it, register a
[self-hosted runner](https://docs.github.com/actions/hosting-your-own-runners) on a home PC, set
`runs-on: self-hosted`, upload your local `vehicles.db` to the `data` release, and uncomment the schedule.
