# LK Vehicle Market (proof of concept)

Tracks the Sri Lankan used-vehicle market by scraping public ads from
[riyasewana.com](https://riyasewana.com) once a day and browsing them in a small web UI.

**What gets stored** (SQLite, `data/vehicles.db`):
- `ads`: one row per ad, holding source (site name), source link (`url`, the original ad), category, title, price, make, model, manufacture year, register year*, mileage,
  gear, fuel, engine cc, condition, location, options, description (phone numbers removed), and first/last seen dates
- `snapshots`: price per ad **per scrape day**, which gives each ad a daily price history
- `images`: full-size image URLs per ad (the images themselves aren't downloaded)

*Register year isn't a structured field on the site, so it's pulled from the description text when the seller mentions it.

Categories: cars, suvs, vans, motorcycles, three-wheels, pickups, lorries, heavy-duties.

## Setup
```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

## Run
```powershell
.venv\Scripts\python scraper.py --pages 3          # first 3 listing pages per category (~130 ads each)
.venv\Scripts\python app.py                        # UI at http://127.0.0.1:5000
```
Only new ads get a detail-page fetch, so repeat runs are cheap. Requests are spaced 1.5 s apart.

## Daily schedule (GitHub Actions)
`.github/workflows/daily-scrape.yml` runs the scraper at 00:00 Sri Lanka time (18:30 UTC) and commits the
updated `data/vehicles.db` back to the repo. It can also be started by hand from the repo's Actions tab.
Pull the repo and run `app.py` to browse the latest data.

## UI
- **Ads**: filter by scrape day, category, make, condition, fuel, year range, price range, and text search
- **Ad page**: specs, image gallery, daily price history, and a link to the original ad
- **Daily stats**: ads seen, new ads, and average price per day per category, plus the top makes
