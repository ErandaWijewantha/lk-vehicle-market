"""Small web UI over the scraped data.  Run:  python app.py  ->  http://127.0.0.1:5000"""
import subprocess
from datetime import date, datetime
from pathlib import Path

from flask import Flask, abort, g, redirect, render_template, request, url_for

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
    if f.get("q"):
        where.append("(title LIKE :q OR model LIKE :q)")
        params["q"] = f"%{f['q']}%"
    for col, key, op in (("manufacture_year", "year_min", ">="), ("manufacture_year", "year_max", "<="),
                         ("price", "price_min", ">="), ("price", "price_max", "<=")):
        if f.get(key, "").isdigit():
            where.append(f"{col} {op} :{key}")
            params[key] = int(f[key])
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
                           options=options, dates=dates, f=f, sorts=SORTS, claims=CLAIMS)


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
run = {"proc": None}  # the scrape started from the Run page


def running():
    return run["proc"] is not None and run["proc"].poll() is None


@app.route("/run", methods=["GET", "POST"])
def run_page():
    if request.method == "POST":
        if request.form.get("action") in ("start", "details") and not running():
            extra = ["-DetailsOnly"] if request.form["action"] == "details" else []
            run["proc"] = subprocess.Popen(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "run.ps1"), *extra],
                cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        elif request.form.get("action") == "stop" and running():
            # /T: also stop the python process that run.ps1 started
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(run["proc"].pid)], capture_output=True)
            run["proc"].wait()
            con = connect()
            con.execute("""UPDATE runs SET status='stopped', finished=datetime('now', '+5 hours', '+30 minutes')
                           WHERE run_id=(SELECT MAX(run_id) FROM runs) AND status='running'""")
            con.commit()
        return redirect(url_for("run_page"))
    con = connect()
    runs = con.execute("SELECT * FROM runs ORDER BY run_id DESC LIMIT 50").fetchall()
    queued = con.execute(f"SELECT COUNT(*) FROM ads WHERE detail_status='pending' AND category IN ({ACTIVE})").fetchone()[0]
    return render_template("run.html", running=running(), runs=runs, queued=queued, starting=running() and not any(
        r["status"] == "running" for r in runs))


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
    # no auto-reloader: a reload would forget the scrape started from the Run page
    app.run(debug=True, use_reloader=False)
