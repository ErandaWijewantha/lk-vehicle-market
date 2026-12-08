"""Daily scraper for riyasewana.com vehicle ads.

For each category it reads the first N listing pages, records today's price for
every ad seen (one snapshot per ad per day), and fetches the detail page only
for ads not seen before (specs, images, description).

Usage:  python scraper.py [--pages 3] [--categories cars suvs]
"""
import argparse
import datetime as dt
import logging
import re
import time

import requests
from bs4 import BeautifulSoup

from db import connect

BASE = "https://riyasewana.com"
CATEGORIES = ["cars", "suvs", "vans", "motorcycles", "three-wheels",
              "pickups", "lorries", "heavy-duties"]
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                         "lk-vehicle-market personal research scraper"}
DELAY = 1.5  # seconds between requests, be polite

log = logging.getLogger("scraper")
session = requests.Session()
session.headers.update(HEADERS)


def get(url):
    time.sleep(DELAY)
    r = session.get(url, timeout=30)
    r.raise_for_status()
    return BeautifulSoup(r.text, "html.parser")


def to_int(text):
    digits = re.sub(r"[^\d]", "", text or "")
    return int(digits) if digits else None


def abs_url(u):
    return "https:" + u if u and u.startswith("//") else u


def parse_listing(soup, category):
    for card in soup.select("li.v-card"):
        a = card.select_one(".v-card-title a")
        if not a:
            continue
        url = a["href"]
        m = re.search(r"-(\d+)$", url)
        if not m:
            continue
        img = card.select_one(".v-card-img img")
        yield {
            "ad_id": "riya-" + m.group(1),
            "url": abs_url(url),
            "category": category,
            "title": a.get_text(strip=True),
            "price": to_int(card.select_one(".v-card-price").get_text()) if card.select_one(".v-card-price") else None,
            "manufacture_year": to_int(card.select_one(".v-card-year").get_text()) if card.select_one(".v-card-year") else None,
            "thumbnail": abs_url(img["src"]) if img else None,
        }


PHONE_RE = re.compile(r"(\+?94|0)[\s-]?\d{2}[\s-]?\d{3}[\s-]?\d{4}")


def parse_detail(soup):
    rows = {lbl.get_text(strip=True): lbl.find_next_sibling("span").get_text(strip=True)
            for lbl in soup.select(".detail-row .detail-label")
            if lbl.find_next_sibling("span")}
    desc_el = None
    for card in soup.select(".more-card"):
        t = card.select_one(".more-card-title")
        if t and "Details" in t.get_text():
            desc_el = card.select_one(".more-card-body")
    desc = desc_el.get_text("\n", strip=True) if desc_el else ""
    desc = PHONE_RE.sub("[phone removed]", desc)  # don't store sellers' numbers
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


def save(con, ad, today):
    con.execute(
        """INSERT INTO ads (ad_id, source, category, url, title, price, manufacture_year,
                           thumbnail, first_seen, last_seen)
           VALUES (:ad_id, 'riyasewana', :category, :url, :title, :price, :manufacture_year,
                   :thumbnail, :today, :today)
           ON CONFLICT(ad_id) DO UPDATE SET price=excluded.price, last_seen=excluded.last_seen,
                                            title=excluded.title""",
        {**ad, "today": today})
    con.execute("INSERT OR REPLACE INTO snapshots VALUES (?, ?, ?)", (ad["ad_id"], today, ad["price"]))


def save_detail(con, ad_id, d):
    imgs = d.pop("images")
    sets = ", ".join(f"{k}=COALESCE(:{k}, {k})" for k in d)
    con.execute(f"UPDATE ads SET {sets} WHERE ad_id=:ad_id", {**d, "ad_id": ad_id})
    con.executemany("INSERT OR IGNORE INTO images VALUES (?, ?)", [(ad_id, u) for u in imgs])


def run(pages, categories):
    con = connect()
    today = dt.date.today().isoformat()
    seen = new = 0
    for cat in categories:
        for page in range(1, pages + 1):
            url = f"{BASE}/search/{cat}" + (f"?page={page}" if page > 1 else "")
            try:
                ads = list(parse_listing(get(url), cat))
            except Exception as e:
                log.warning("listing failed %s: %s", url, e)
                break
            if not ads:
                break
            for ad in ads:
                is_new = con.execute("SELECT 1 FROM ads WHERE ad_id=? AND make IS NOT NULL",
                                     (ad["ad_id"],)).fetchone() is None
                save(con, ad, today)
                seen += 1
                if is_new:
                    try:
                        save_detail(con, ad["ad_id"], parse_detail(get(ad["url"])))
                        new += 1
                    except Exception as e:
                        log.warning("detail failed %s: %s", ad["url"], e)
            con.commit()
            log.info("%s page %d: %d ads", cat, page, len(ads))
    log.info("done: %d ads seen, %d new detailed", seen, new)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--pages", type=int, default=3, help="listing pages per category")
    p.add_argument("--categories", nargs="*", default=CATEGORIES)
    p.add_argument("--log", help="also append log lines to this file")
    a = p.parse_args()
    handlers = [logging.StreamHandler()]
    if a.log:
        handlers.append(logging.FileHandler(a.log, encoding="utf-8"))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)
    run(a.pages, a.categories)
