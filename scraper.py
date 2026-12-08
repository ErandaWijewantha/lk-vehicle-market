"""Scraper for riyasewana.com vehicle ads. Three jobs, each with its own request budget:

  --fresh          new ads: read each category from page 1 and stop at the first page
                   with no new (non-promoted) ads.
  --sweep N        rolling pass over all listing pages: read N pages, continuing where the
                   last run stopped (position is corrected for ads added on top since). The
                   first pass collects older ads (backfill); later passes re-observe every
                   listed ad, and ads missing for a whole pass are marked delisted.
  --details N      open up to N queued ads (newest first) for specs, images, description.

Every ad seen on a listing page gets today's price recorded (one snapshot per ad per day).
Requests are one at a time with random 3-8 s gaps and occasional longer pauses. On 403/429
or repeated errors the run stops, keeping everything saved so far, and exits with code 2.

Usage:  python scraper.py --fresh --details 600 [--sweep 230]
"""
import argparse
import os
import datetime as dt
import logging
import random
import re
import sys
import time

import requests
from bs4 import BeautifulSoup

import claims
from db import CATEGORIES, connect

BASE = "https://riyasewana.com"
PER_PAGE = 44
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                         "lk-vehicle-market personal research scraper"}
# Sri Lankan phone numbers: 0 or +94, then 9 digits with any single space, dash or dot between them
# (0771234567, 077-123 4567, 070 24 70 942, (077)-5469744, +94 77 123 4567). Keycap emoji digits are plain digits first.
PHONE_RE = re.compile(r"(?<!\d)\(?(?:\+?94|0)(?:[\s.\-()]{0,2}\d){9}(?!\d)")


def strip_phones(text):
    return PHONE_RE.sub("[phone removed]", re.sub("[️⃣]", "", text))

log = logging.getLogger("scraper")


class Blocked(Exception):
    """The site is refusing us (403/429) or keeps failing: stop for this run."""


class Fetcher:
    def __init__(self, min_delay, max_delay):
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.min_delay, self.max_delay = min_delay, max_delay
        self.requests = 0
        self.failures = 0

    def get(self, url):
        """Returns parsed HTML, or None if the page no longer exists (404)."""
        time.sleep(random.uniform(self.min_delay, self.max_delay))
        if random.random() < 1 / 40:  # an occasional longer break
            time.sleep(random.uniform(20, 60) * self.max_delay / 8)
        self.requests += 1
        try:
            r = self.session.get(url, timeout=30)
        except requests.RequestException as e:
            return self._fail(url, e)
        if r.status_code in (403, 429):
            raise Blocked(f"HTTP {r.status_code} on {url}")
        if r.status_code in (404, 410):
            return None
        if r.status_code >= 400:
            return self._fail(url, f"HTTP {r.status_code}")
        self.failures = 0
        return BeautifulSoup(r.text, "html.parser")

    def _fail(self, url, err):
        self.failures += 1
        if self.failures >= 5:
            raise Blocked(f"5 failures in a row, last: {err}")
        raise RuntimeError(f"{url}: {err}")


# ---------- parsing ----------

def to_int(text):
    digits = re.sub(r"[^\d]", "", text or "")
    return int(digits) if digits else None


def abs_url(u):
    return "https:" + u if u and u.startswith("//") else u


def text_of(card, sel):
    el = card.select_one(sel)
    return el.get_text(" ", strip=True) if el else None


def parse_listing(soup, category):
    for card in soup.select("li.v-card"):
        a = card.select_one(".v-card-title a")
        m = re.search(r"-(\d+)$", a["href"]) if a else None
        if not m:
            continue
        img = card.select_one(".v-card-img img")
        meta = [p.strip() for p in (text_of(card, ".v-card-meta") or "").split("·")]
        km = next((p for p in meta if p.endswith("km")), None)
        yield {
            "ad_id": "riya-" + m.group(1),
            "url": abs_url(a["href"]),
            "category": category,
            "title": a.get_text(strip=True),
            "price": to_int(text_of(card, ".v-card-price")),
            "manufacture_year": to_int(text_of(card, ".v-card-year")),
            "location": meta[0] if meta and meta[0] and not meta[0].endswith("km") else None,
            "mileage_km": to_int(km),
            "thumbnail": abs_url(img["src"]) if img else None,
            "promoted": "promoted" in (card.get("class") or []),
        }


def listing_ads(soup, category, page):
    """Ads on a listing page, or None when `page` is past the last page.

    Past the last page the site quietly serves page 1 again, so we compare the page number
    it says it served. A page without the ad list (layout change, or a "verify you're human"
    page sent with HTTP 200) raises Blocked instead of being mistaken for "no more ads".
    """
    if soup.select_one("ul.v-list") is None:
        raise Blocked(f"unexpected page for {category} p{page}: no ad list (layout change or block page?)")
    cur = soup.select_one(".pagination a.current")
    served = int(cur.get_text(strip=True)) if cur and cur.get_text(strip=True).isdigit() else 1
    if served != page:
        return None
    ads = list(parse_listing(soup, category))
    if not ads:
        raise Blocked(f"unexpected page for {category} p{page}: ad list is empty (layout change?)")
    return ads


def site_total(soup):
    meta = soup.find("meta", attrs={"name": "description"})
    m = re.search(r"([\d,]+)\s+ads", meta.get("content", "")) if meta else None
    return to_int(m.group(1)) if m else None


def parse_detail(soup):
    rows = {lbl.get_text(strip=True): lbl.find_next_sibling("span").get_text(strip=True)
            for lbl in soup.select(".detail-row .detail-label")
            if lbl.find_next_sibling("span")}
    if not rows:  # don't mark an ad "done" with empty data
        raise Blocked("unexpected ad page: no detail rows (layout change or block page?)")
    desc = ""
    for card in soup.select(".more-card"):
        t = card.select_one(".more-card-title")
        body = card.select_one(".more-card-body")
        if t and body and "Details" in t.get_text():
            desc = body.get_text("\n", strip=True)
    desc = strip_phones(desc)  # don't store sellers' numbers
    reg = (re.search(r"\breg\w*\W{0,15}((?:19|20)\d{2})\b", desc, re.I)
           or re.search(r"\b((?:19|20)\d{2})\W{0,3}reg", desc, re.I))
    imgs = sorted({abs_url(i) for i in re.findall(r'"((?:https:)?//riyasewana\.com/uploads/[^"]+\.jpg)"', str(soup))})
    return {
        "location": rows.get("Location"),
        "manufacture_year": to_int(rows.get("Year")),
        "mileage_km": to_int(rows.get("Mileage")),
        "make": rows.get("Make"),
        "model": rows.get("Model"),
        "gear": rows.get("Gear"),
        "fuel": rows.get("Fuel Type"),
        "engine_cc": to_int(rows.get("Engine (cc)")),
        "condition": rows.get("Condition"),
        "ad_date": rows.get("Ad Date"),
        "register_year": int(reg.group(1)) if reg else None,  # best effort, free text only
        "options": ", ".join(c.get_text(strip=True) for c in soup.select(".option-chip")),
        "description": desc,
        "images": imgs,
    }


# ---------- storage ----------

def save_listing_ad(con, ad, today):
    """Insert or update an ad seen on a listing page; returns True if it was new."""
    is_new = con.execute("SELECT 1 FROM ads WHERE ad_id=?", (ad["ad_id"],)).fetchone() is None
    con.execute(
        """INSERT INTO ads (ad_id, source, category, url, title, price, manufacture_year, location,
                           mileage_km, thumbnail, first_seen, last_seen)
           VALUES (:ad_id, 'riyasewana', :category, :url, :title, :price, :manufacture_year, :location,
                   :mileage_km, :thumbnail, :today, :today)
           ON CONFLICT(ad_id) DO UPDATE SET price=excluded.price, last_seen=excluded.last_seen, delisted=NULL,
                title=excluded.title, location=COALESCE(location, excluded.location),
                mileage_km=COALESCE(mileage_km, excluded.mileage_km)""",
        {**ad, "today": today})
    con.execute("INSERT OR REPLACE INTO snapshots VALUES (?, ?, ?)", (ad["ad_id"], today, ad["price"]))
    return is_new


def save_detail(con, ad_id, d):
    imgs = d.pop("images")
    sets = ", ".join(f"{k}=COALESCE(:{k}, {k})" for k in d)
    con.execute(f"UPDATE ads SET {sets}, detail_status='done' WHERE ad_id=:ad_id", {**d, "ad_id": ad_id})
    con.executemany("INSERT OR IGNORE INTO images VALUES (?, ?)", [(ad_id, u) for u in imgs])


def state(con, cat):
    con.execute("INSERT OR IGNORE INTO backfill_state (category) VALUES (?)", (cat,))
    return con.execute("SELECT * FROM backfill_state WHERE category=?", (cat,)).fetchone()


def page_url(cat, page):
    return f"{BASE}/search/{cat}" + (f"?page={page}" if page > 1 else "")


# ---------- jobs ----------

def job_fresh(con, f, categories, max_pages, today):
    for cat in categories:
        new_regular = 0
        for page in range(1, max_pages + 1):
            try:
                soup = f.get(page_url(cat, page))
            except RuntimeError as e:
                log.warning("fresh %s: %s", cat, e)
                break
            if soup is None:
                break
            ads = listing_ads(soup, cat, page)
            if ads is None:  # past the last page
                break
            if page == 1:
                con.execute("INSERT OR REPLACE INTO site_totals VALUES (?, ?, ?)", (today, cat, site_total(soup)))
            new_here = sum(save_listing_ad(con, ad, today) and not ad["promoted"] for ad in ads)
            new_regular += new_here
            con.commit()
            log.info("fresh %s p%d: %d new", cat, page, new_here)
            if new_here == 0:  # reached ads we already know
                break
        state(con, cat)
        con.execute("UPDATE backfill_state SET shift_ads = shift_ads + ? WHERE category=?", (new_regular, cat))
        con.commit()
        log.info("fresh %s: %d new ads, %d pages read", cat, new_regular, page)


def job_sweep(con, f, categories, budget, today):
    """Reads every listing page of each category, over and over, a budget of pages per run.

    The first pass is the backfill (collects older ads). Every later pass re-observes all listed ads:
    a price snapshot for each, and ads not seen during a whole pass are marked delisted (sold or removed).
    Categories with the fewest finished passes go first, so every category gets a full pass in turn.
    """
    for cat in categories:
        state(con, cat)
    for cat in sorted(categories, key=lambda c: state(con, c)["cycle"]):
        if budget <= 0:
            break
        st = state(con, cat)
        # new ads pushed everything down since last time; step back 2 pages as overlap
        page = 1 if st["next_page"] == 1 else max(1, st["next_page"] + st["shift_ads"] // PER_PAGE - 2)
        con.execute("UPDATE backfill_state SET shift_ads=0 WHERE category=?", (cat,))
        if page == 1:
            con.execute("UPDATE backfill_state SET cycle_started=? WHERE category=?", (today, cat))
        start, added, read = page, 0, 0
        while budget > 0:
            budget -= 1
            try:
                soup = f.get(page_url(cat, page))
            except RuntimeError as e:
                log.warning("sweep %s p%d: %s", cat, page, e)
                break
            ads = listing_ads(soup, cat, page) if soup else None
            if ads is None:  # past the last page: this pass is complete
                started = con.execute("SELECT cycle_started FROM backfill_state WHERE category=?", (cat,)).fetchone()[0]
                gone = 0
                if started:  # only judge a pass that began at page 1
                    gone = con.execute("""UPDATE ads SET delisted=? WHERE category=? AND delisted IS NULL
                                          AND last_seen < ?""", (today, cat, started)).rowcount
                con.execute("""UPDATE backfill_state SET next_page=1, done=1, cycle=cycle+1, cycle_started=NULL,
                               updated=? WHERE category=?""", (today, cat))
                con.commit()
                log.info("sweep %s: pass complete (page %d is past the end), %d ads no longer listed", cat, page, gone)
                break
            new_here = sum(save_listing_ad(con, ad, today) for ad in ads)
            added, read = added + new_here, read + 1
            log.info("sweep %s p%d: %d new", cat, page, new_here)
            page += 1
            con.execute("UPDATE backfill_state SET next_page=?, updated=? WHERE category=?", (page, today, cat))
            con.commit()
        con.commit()
        log.info("sweep %s: %d pages read from page %d, %d new ads", cat, read, start, added)


def job_details(con, f, limit, categories):
    marks = ",".join("?" * len(categories))
    rows = con.execute(f"""SELECT ad_id, url FROM ads WHERE detail_status='pending' AND category IN ({marks})
                           ORDER BY CAST(substr(ad_id, 6) AS INTEGER) DESC LIMIT ?""",
                       (*categories, limit)).fetchall()
    done = gone = 0
    for i, r in enumerate(rows, 1):
        try:
            soup = f.get(r["url"])
        except RuntimeError as e:
            log.warning("detail %s", e)
            continue
        if soup is None:
            con.execute("UPDATE ads SET detail_status='gone', delisted=COALESCE(delisted, date('now')) WHERE ad_id=?",
                        (r["ad_id"],))
            gone += 1
        else:
            save_detail(con, r["ad_id"], parse_detail(soup))
            ad = con.execute("SELECT title, description, price FROM ads WHERE ad_id=?", (r["ad_id"],)).fetchone()
            claims.save(con, r["ad_id"], ad["title"], ad["description"], ad["price"])
            done += 1
        if i % 10 == 0:
            con.commit()
        if i % 25 == 0:
            log.info("details: %d of %d opened", i, len(rows))
    con.commit()
    left = con.execute(f"SELECT COUNT(*) FROM ads WHERE detail_status='pending' AND category IN ({marks})",
                       categories).fetchone()[0]
    log.info("details: %d done, %d gone, %d still queued", done, gone, left)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--fresh", action="store_true", help="collect new ads")
    p.add_argument("--fresh-max-pages", type=int, default=25, help="page cap per category for --fresh")
    p.add_argument("--sweep", "--backfill", type=int, default=0, metavar="PAGES", dest="sweep",
                   help="listing pages for the rolling sweep (backfill on the first pass, re-observation after)")
    p.add_argument("--details", type=int, default=0, metavar="N", help="queued ads to open")
    p.add_argument("--categories", nargs="*", default=CATEGORIES)
    p.add_argument("--min-delay", type=float, default=3)
    p.add_argument("--max-delay", type=float, default=8)
    p.add_argument("--log", help="also append log lines to this file")
    a = p.parse_args()

    handlers = [logging.StreamHandler()]
    if a.log:
        handlers.append(logging.FileHandler(a.log, encoding="utf-8"))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)

    con = connect()
    f = Fetcher(a.min_delay, a.max_delay)
    lk = dt.timezone(dt.timedelta(hours=5, minutes=30))  # Sri Lanka
    now = lambda: dt.datetime.now(lk).strftime("%Y-%m-%d %H:%M:%S")
    today = dt.datetime.now(lk).date().isoformat()
    counts = lambda: con.execute("""SELECT COUNT(*), COALESCE(SUM(detail_status='done'), 0),
                                           COALESCE(SUM(detail_status='gone'), 0) FROM ads""").fetchone()
    before = counts()
    run_id = con.execute("INSERT INTO runs (started, status, args, pid) VALUES (?, 'running', ?, ?)",
                         (now(), " ".join(sys.argv[1:]), os.getpid())).lastrowid
    con.commit()
    run_log = RunLogHandler(con, run_id)
    run_log.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))
    logging.getLogger().addHandler(run_log)

    code, status = 0, "finished"
    try:
        if a.fresh:
            job_fresh(con, f, a.categories, a.fresh_max_pages, today)
        if a.sweep:
            job_sweep(con, f, a.categories, a.sweep, today)
        if a.details:
            job_details(con, f, a.details, a.categories)
    except Blocked as e:
        log.error("stopping early, site refused or kept failing: %s", e)
        code, status = 2, "blocked"
    except KeyboardInterrupt:
        log.warning("stopped by user")
        code, status = 130, "stopped"
    except Exception:
        log.exception("run failed")
        code, status = 1, "failed"
    finally:
        con.commit()
        log.info("%d requests made", f.requests)
        logging.getLogger().removeHandler(run_log)
        after = counts()
        con.execute("""UPDATE runs SET finished=?, status=?, ads_added=?, details_done=?, ads_gone=?, requests=?
                       WHERE run_id=?""",
                    (now(), status, after[0] - before[0], after[1] - before[1], after[2] - before[2], f.requests, run_id))
        con.commit()
        con.close()
    sys.exit(code)


class RunLogHandler(logging.Handler):
    """Appends each log line to this run's row in the runs table, so the UI can show it live and later."""
    def __init__(self, con, run_id):
        super().__init__()
        self.con, self.run_id = con, run_id

    def emit(self, record):
        try:
            self.con.execute("UPDATE runs SET log = log || ? WHERE run_id=?", (self.format(record) + "\n", self.run_id))
            self.con.commit()
        except Exception:
            self.handleError(record)


if __name__ == "__main__":
    main()
