# LK Vehicle Market

Tracks the Sri Lankan used-vehicle market by scraping public ads from [riyasewana.com](https://riyasewana.com)
every 6 hours, slowly backfilling older ads, and browsing it all in a small web UI.

Categories: cars, suvs, vans, motorcycles, three-wheels, pickups, lorries, heavy-duties.

## How it works

Every 6 hours (00:00, 06:00, 12:00, 18:00 Sri Lanka time) GitHub Actions runs [scraper.py](scraper.py):

| Job | What | Budget per run |
|---|---|---|
| **fresh** | reads each category from page 1, stops at the first page with no new ads | ≤ 25 pages per category, usually 1–5 |
| **details** | opens queued ads, newest first, for specs, images, description | 600 ads |
| **backfill** (00:00 run only) | reads older listing pages, continuing from where it stopped last night | 40 pages |

- **Backfill position.** It's saved per category and shifted by the number of new ads added on top since
  the last backfill (with a 2-page overlap), so new ads pushing the list down don't make it re-read the same ads.
  It does one category at a time until that category reaches its last page.
- **Polite pacing.** One request at a time, random 3–8 s gaps, occasional 20–60 s pauses. On HTTP 403/429,
  or 5 errors in a row, the run stops, saves its progress, and the Actions run shows as failed (exit code 2).
- **Unexpected pages.** A listing page without the ad list, or an ad page without details, also stops the run.
  That catches site layout changes and "verify you're human" pages served with HTTP 200, instead of saving
  empty data. Past the last page the site serves page 1 again; the scraper recognises this from the page
  number the site reports and marks that category's backfill complete.

**Safety on GitHub:**
- **Upload check.** The database is uploaded only if it passes SQLite's integrity check and has at least as
  many ads as before the run.
- **Weekly backups.** Every midnight run saves the database it started with as `vehicles-backup-<ISO week>.db`
  in the same release, so one copy per week. The newest 4 weeks are kept.
- **Keep-alive.** GitHub disables scheduled workflows in public repos after 60 days without activity, so the
  midnight run adds an empty commit when the last commit is 30 or more days old.

## What gets stored

SQLite, `data/vehicles.db`:
- `ads`: one row per ad, holding source, source link (`url`), category, title, price, make, model, manufacture year,
  register year*, mileage, gear, fuel, engine cc, condition, location, options, description (phone numbers removed),
  first/last seen dates, and `detail_status` (`pending` = details queued, `done`, or `gone` = ad removed)
- `snapshots`: price per ad **per scrape day**, which gives each ad a daily price history
- `images`: full-size image URLs per ad (the images themselves aren't downloaded)
- `backfill_state`: backfill position per category
- `site_totals`: the site's own ad count per category per day, used for the coverage check

*Register year isn't a structured field on the site, so it's pulled from the description text when the seller mentions it.

**Where the database lives.** It's attached to the GitHub release [`data`](../../releases/tag/data) and replaced after
every run. It isn't committed to git, so the repo doesn't grow with every run.

## Use it locally
```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.\get_db.ps1                       # download the latest database from the release
.venv\Scripts\python app.py        # UI at http://127.0.0.1:5000
```

**Manual scrape for testing** (this changes only your local copy):
```powershell
.venv\Scripts\python scraper.py --fresh --details 50 --categories cars
```

**Manual run on GitHub.** On the Actions tab, open *Scrape* and click *Run workflow*. You can set the backfill pages for that run.

## UI
- **Ads**: filter by scrape day, category, make, condition, fuel, year range, price range, and text search;
  each card links to the source ad
- **Ad page**: specs, image gallery, daily price history, and the source and source link
- **Daily stats**: coverage against the source per category, ads seen, new ads, and average price per day per
  category, plus the top makes

## Tuning
Set these in [`.github/workflows/scrape.yml`](.github/workflows/scrape.yml):
- `DETAILS_PER_RUN`: detail pages opened per run
- `BACKFILL_PAGES_NIGHTLY`: backfill listing pages per night
- the `cron` lines: run times
