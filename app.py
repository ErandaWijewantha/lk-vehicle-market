"""Small web UI over the scraped data.  Run:  python app.py  ->  http://127.0.0.1:5000"""
import re
import subprocess
import time
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlencode

from flask import Flask, abort, g, jsonify, redirect, render_template, request, url_for

import db


app = Flask(__name__)
PAGE_SIZE = 48
# claim filters: label -> SQL condition
CLAIMS = {"first owner": "owners = 1", "accident-free": "accident_free = 1", "original paint": "original_paint = 1",
          "service records": "service_records = 1", "leasing offered": "leasing_offered = 1",
          "lease to settle": "on_finance = 1", "documents clear": "documents_clear = 1", "urgent sale": "urgent = 1",
          "negotiable": "negotiable = 1", "fixed price": "negotiable = 0", "dealer": "seller_type = 'dealer'",
          "private seller": "seller_type = 'private'"}
ACTIVE = ",".join(f"'{c}'" for c in db.CATEGORIES)  # SQL list; paused categories stay stored but hidden


def connect():
    if "con" not in g:
        g.con = db.connect()
    return g.con


@app.teardown_appcontext
def close_db(_exc):
    con = g.pop("con", None)
    if con is not None:
        con.close()


SORTS = {"newest": "first_seen DESC, ad_id DESC", "price_asc": "price ASC",
         "price_desc": "price DESC", "year_desc": "manufacture_year DESC"}


@app.route("/")
def index():
    con = connect()
    f = request.args
    where, params = [f"category IN ({ACTIVE})"], {}
    if f.get("date"):  # ads seen on a given scrape day
        where.append("ad_id IN (SELECT ad_id FROM snapshots WHERE scrape_date=:date)")
        params["date"] = f["date"]
    for col in ("category", "make", "condition", "fuel"):
        if f.get(col):
            where.append(f"{col}=:{col}")
            params[col] = f[col]
    if f.get("listed") == "yes":
        where.append("delisted IS NULL")
    elif f.get("listed") == "no":
        where.append("delisted IS NOT NULL")
    if f.get("claim") in CLAIMS:
        where.append(CLAIMS[f["claim"]])
    for i, word in enumerate(f.get("q", "").split()):  # every word must match title, make, model or location
        where.append(f"(title LIKE :q{i} OR make LIKE :q{i} OR model LIKE :q{i} OR location LIKE :q{i})")
        params[f"q{i}"] = f"%{word}%"
    for col, key, op in (("manufacture_year", "year_min", ">="), ("manufacture_year", "year_max", "<="),
                         ("price", "price_min", ">="), ("price", "price_max", "<=")):
        n = parse_amount(f.get(key, ""))
        if n is not None:
            where.append(f"{col} {op} :{key}")
            params[key] = n
    sql_where = " AND ".join(where)
    page = max(int(f.get("page", 1) or 1), 1)
    order = SORTS.get(f.get("sort"), SORTS["newest"])
    total = con.execute(f"SELECT COUNT(*) FROM ads WHERE {sql_where}", params).fetchone()[0]
    ads = con.execute(f"SELECT * FROM ads WHERE {sql_where} ORDER BY {order} LIMIT {PAGE_SIZE} OFFSET {(page-1)*PAGE_SIZE}",
                      params).fetchall()
    options = {c: [r[0] for r in con.execute(f"SELECT DISTINCT {c} FROM ads WHERE {c} IS NOT NULL AND category IN ({ACTIVE}) ORDER BY 1")]
               for c in ("category", "make", "condition", "fuel")}
    dates = [r[0] for r in con.execute("SELECT DISTINCT scrape_date FROM snapshots ORDER BY 1 DESC")]
    return render_template("index.html", ads=ads, total=total, page=page, pages=(total - 1) // PAGE_SIZE + 1,
                           options=options, dates=dates, f=f, sorts=SORTS, claims=CLAIMS, active=active_filters(f))


FILTER_LABELS = {"q": "Search", "category": "Category", "make": "Make", "condition": "Condition", "fuel": "Fuel",
                 "claim": "Claim", "listed": "Listing", "date": "Seen on", "year_min": "Year from", "year_max": "Year to",
                 "price_min": "Min price", "price_max": "Max price"}


def parse_amount(text):
    """'5000000', '5,000,000', '50 lakh', '50l', '5m', '5.5 million' -> int; anything else -> None."""
    t = text.lower().replace(",", "").replace(" ", "")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(lakhs?|l|million|mn|m)?", t)
    if not m:
        return None
    mult = {"l": 100_000, "lakh": 100_000, "lakhs": 100_000, "m": 1_000_000, "mn": 1_000_000, "million": 1_000_000}
    return int(float(m.group(1)) * mult.get(m.group(2), 1))


def active_filters(f):
    """[(label, value, url without that filter)] for the chips above the results."""
    out = []
    for key, label in FILTER_LABELS.items():
        if f.get(key):
            rest = {k: v for k, v in f.items() if k not in (key, "page") and v}
            value = {"yes": "still listed", "no": "no longer listed"}.get(f[key], f[key]) if key == "listed" else f[key]
            if key.startswith("price") and parse_amount(f[key]) is not None:
                value = rs(parse_amount(f[key]))
            out.append((label, value, "/?" + urlencode(rest)))
    return out


@app.route("/ad/<ad_id>")
def ad(ad_id):
    con = connect()
    row = con.execute("SELECT * FROM ads WHERE ad_id=?", (ad_id,)).fetchone() or abort(404)
    images = [r[0] for r in con.execute("SELECT url FROM images WHERE ad_id=?", (ad_id,))]
    history = con.execute("SELECT scrape_date, price FROM snapshots WHERE ad_id=? ORDER BY scrape_date",
                          (ad_id,)).fetchall()
    prices = [h["price"] for h in history if h["price"]]
    changes = [(a, b) for a, b in zip(prices, prices[1:]) if a != b]
    days = (date.fromisoformat(row["last_seen"]) - date.fromisoformat(row["first_seen"])).days + 1
    return render_template("ad.html", ad=row, images=images, history=history, days=days,
                           changes=len(changes), drops=sum(b < a for a, b in changes))


@app.route("/stats")
def stats():
    con = connect()
    daily = con.execute(f"""SELECT s.scrape_date, a.category, COUNT(*) n, CAST(AVG(s.price) AS INT) avg_price,
                                  SUM(a.first_seen = s.scrape_date) new_ads
                           FROM snapshots s JOIN ads a USING(ad_id) WHERE a.category IN ({ACTIVE})
                           GROUP BY 1, 2 ORDER BY 1 DESC, 2""").fetchall()
    makes = con.execute(f"""SELECT make, COUNT(*) n, CAST(AVG(price) AS INT) avg_price
                           FROM ads WHERE make IS NOT NULL AND category IN ({ACTIVE}) GROUP BY 1 ORDER BY 2 DESC LIMIT 20""").fetchall()
    coverage = con.execute(f"""
        SELECT a.category,
               (SELECT total FROM site_totals t WHERE t.category = a.category
                ORDER BY scrape_date DESC LIMIT 1) AS site_total,
               SUM(a.delisted IS NULL) AS active,
               SUM(a.detail_status = 'done') AS detailed,
               SUM(a.detail_status = 'pending') AS queued,
               SUM(a.delisted IS NOT NULL) AS gone,
               b.next_page, b.done AS backfill_done, b.cycle
        FROM ads a LEFT JOIN backfill_state b USING(category) WHERE a.category IN ({ACTIVE})
        GROUP BY a.category ORDER BY a.category""").fetchall()
    detailed = con.execute(f"SELECT COUNT(*) FROM ads WHERE detail_status='done' AND category IN ({ACTIVE})").fetchone()[0]
    claim_stats = [(label, *con.execute(f"""SELECT COUNT(*), CAST(AVG(price) AS INT) FROM ads
                                            WHERE detail_status='done' AND category IN ({ACTIVE}) AND {cond}""").fetchone())
                   for label, cond in CLAIMS.items()]
    paused = con.execute(f"""SELECT category, COUNT(*) n FROM ads WHERE category NOT IN ({ACTIVE})
                             GROUP BY 1 ORDER BY 1""").fetchall()
    return render_template("stats.html", daily=daily, makes=makes, coverage=coverage, paused=paused,
                           detailed=detailed, claim_stats=claim_stats)


ROOT = Path(__file__).parent
run = {"launched": 0.0}  # when the Run page last launched run.ps1 (until its scraper registers itself)
NOW_LK = "datetime('now', '+5 hours', '+30 minutes')"


def pid_alive(pid):
    if not pid:
        return False
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True, text=True).stdout
    return f'"{pid}"' in out


def live_run(con):
    """The run whose scraper process is alive (started here, from a terminal, or before an app restart).
    Runs marked running whose process is gone were killed: they're marked interrupted."""
    live = None
    for r in con.execute("SELECT run_id, pid FROM runs WHERE status='running' ORDER BY run_id DESC").fetchall():
        if live is None and pid_alive(r["pid"]):
            live = r
        else:
            con.execute(f"UPDATE runs SET status='interrupted', finished={NOW_LK} WHERE run_id=?", (r["run_id"],))
    con.commit()
    return live


def starting():
    """run.ps1 launched from this page in the last 30 s but its scraper hasn't registered a run yet."""
    return time.time() - run["launched"] < 30


def launch_detached(args):
    """Starts run.ps1 through Windows' process service (WMI), so it isn't a child of this app:
    stopping or restarting the app doesn't stop the scrape."""
    cmdline = subprocess.list2cmdline(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass",
                                       "-File", str(ROOT / "run.ps1"), *args])
    q = lambda v: "'" + str(v).replace("'", "''") + "'"
    ps = (f"$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments "
          f"@{{CommandLine={q(cmdline)}; CurrentDirectory={q(ROOT)}}}; exit $r.ReturnValue")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return r.returncode == 0


def run_state(con):
    live = live_run(con)
    if live is not None:
        run["launched"] = 0.0
    return live, live is not None or starting()


@app.route("/run", methods=["GET", "POST"])
def run_page():
    con = connect()
    live, busy = run_state(con)
    if request.method == "POST":
        action = request.form.get("action")
        if action in ("start", "details") and not busy:
            if launch_detached(["-DetailsOnly"] if action == "details" else []):
                run["launched"] = time.time()
        elif action == "stop" and live:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(live["pid"])], capture_output=True)
            con.execute(f"UPDATE runs SET status='stopped', finished={NOW_LK} WHERE run_id=?", (live["run_id"],))
            con.commit()
        return redirect(url_for("run_page"))
    runs = con.execute("SELECT * FROM runs ORDER BY run_id DESC LIMIT 50").fetchall()
    return render_template("run.html", running=busy, runs=runs, queued=queued_count(con),
                           starting=busy and live is None)


def queued_count(con):
    return con.execute(f"SELECT COUNT(*) FROM ads WHERE detail_status='pending' AND category IN ({ACTIVE})").fetchone()[0]


@app.route("/run/status")
def run_status():
    """Polled by the Run page every few seconds while a run is going."""
    con = connect()
    live, busy = run_state(con)
    r = con.execute("SELECT * FROM runs WHERE run_id=?", (live["run_id"],)).fetchone() if live else None
    progress = None
    if r:
        m = re.findall(r"details: (\d+) of (\d+) opened", r["log"])
        if m:
            progress = [int(m[-1][0]), int(m[-1][1])]
    return jsonify(running=busy, run_id=r["run_id"] if r else None, log=r["log"][-20000:] if r else "",
                   duration=duration(r) if r else "", progress=progress, queued=queued_count(con))


@app.template_filter("duration")
def duration(r):
    end = r["finished"] or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    secs = int((datetime.fromisoformat(end) - datetime.fromisoformat(r["started"])).total_seconds())
    return f"{secs // 3600}h {secs % 3600 // 60:02d}m" if secs >= 3600 else f"{secs // 60}m {secs % 60:02d}s"


@app.template_global()
def claim_chips(ad):
    """Short labels for the seller claims an ad makes (for cards and the ad page)."""
    keys = ad.keys()
    if "owners" not in keys:
        return []
    chips = []
    if ad["owners"]:
        chips.append({1: "first owner", 2: "second owner"}.get(ad["owners"], "3+ owners"))
    for col, label in [("accident_free", "accident-free"), ("original_paint", "original paint"),
                       ("service_records", "service records"), ("documents_clear", "documents clear"),
                       ("on_finance", "lease to settle"), ("leasing_offered", "leasing offered"), ("urgent", "urgent sale")]:
        if ad[col]:
            chips.append(label)
    if ad["negotiable"] == 1 and ad["price"]:  # price shown as "Negotiable" already when there's none
        chips.append("negotiable")
    elif ad["negotiable"] == 0:
        chips.append("fixed price")
    if ad["seller_type"]:
        chips.append(ad["seller_type"] + " seller")
    if ad["modifications"]:
        chips.append(ad["modifications"])
    return chips


@app.template_filter("rs")
def rs(v):
    return f"Rs. {v:,}" if v else "Negotiable"


if __name__ == "__main__":
    # no auto-reloader: it would restart the app on every code change while you browse
    app.run(debug=True, use_reloader=False)
