"""Small web UI over the scraped data.  Run:  python app.py  ->  http://127.0.0.1:5000"""
import subprocess
from datetime import datetime
from pathlib import Path

from flask import Flask, abort, g, redirect, render_template, request, url_for

import db


app = Flask(__name__)
PAGE_SIZE = 48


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
    where, params = ["1=1"], {}
    if f.get("date"):  # ads seen on a given scrape day
        where.append("ad_id IN (SELECT ad_id FROM snapshots WHERE scrape_date=:date)")
        params["date"] = f["date"]
    for col in ("category", "make", "condition", "fuel"):
        if f.get(col):
            where.append(f"{col}=:{col}")
            params[col] = f[col]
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
    options = {c: [r[0] for r in con.execute(f"SELECT DISTINCT {c} FROM ads WHERE {c} IS NOT NULL ORDER BY 1")]
               for c in ("category", "make", "condition", "fuel")}
    dates = [r[0] for r in con.execute("SELECT DISTINCT scrape_date FROM snapshots ORDER BY 1 DESC")]
    return render_template("index.html", ads=ads, total=total, page=page, pages=(total - 1) // PAGE_SIZE + 1,
                           options=options, dates=dates, f=f, sorts=SORTS)


@app.route("/ad/<ad_id>")
def ad(ad_id):
    con = connect()
    row = con.execute("SELECT * FROM ads WHERE ad_id=?", (ad_id,)).fetchone() or abort(404)
    images = [r[0] for r in con.execute("SELECT url FROM images WHERE ad_id=?", (ad_id,))]
    history = con.execute("SELECT scrape_date, price FROM snapshots WHERE ad_id=? ORDER BY scrape_date",
                          (ad_id,)).fetchall()
    return render_template("ad.html", ad=row, images=images, history=history)


@app.route("/stats")
def stats():
    con = connect()
    daily = con.execute("""SELECT s.scrape_date, a.category, COUNT(*) n, CAST(AVG(s.price) AS INT) avg_price,
                                  SUM(a.first_seen = s.scrape_date) new_ads
                           FROM snapshots s JOIN ads a USING(ad_id)
                           GROUP BY 1, 2 ORDER BY 1 DESC, 2""").fetchall()
    makes = con.execute("""SELECT make, COUNT(*) n, CAST(AVG(price) AS INT) avg_price
                           FROM ads WHERE make IS NOT NULL GROUP BY 1 ORDER BY 2 DESC LIMIT 20""").fetchall()
    coverage = con.execute("""
        SELECT a.category,
               (SELECT total FROM site_totals t WHERE t.category = a.category
                ORDER BY scrape_date DESC LIMIT 1) AS site_total,
               SUM(a.detail_status != 'gone') AS active,
               SUM(a.detail_status = 'done') AS detailed,
               SUM(a.detail_status = 'pending') AS queued,
               SUM(a.detail_status = 'gone') AS gone,
               b.next_page, b.done AS backfill_done
        FROM ads a LEFT JOIN backfill_state b USING(category)
        GROUP BY a.category ORDER BY a.category""").fetchall()
    return render_template("stats.html", daily=daily, makes=makes, coverage=coverage)


ROOT = Path(__file__).parent
LOG = ROOT / "data" / "scrape.log"
RESULTS = {0: "finished", 2: "stopped early: the site refused or served an unexpected page (progress saved, try later)"}
run = {"proc": None, "log_pos": 0, "started": None, "stopped": False}  # the scrape started from this page


def running():
    return run["proc"] is not None and run["proc"].poll() is None


@app.route("/run", methods=["GET", "POST"])
def run_page():
    if request.method == "POST":
        if request.form.get("action") == "start" and not running():
            LOG.parent.mkdir(exist_ok=True)
            run.update(log_pos=LOG.stat().st_size if LOG.exists() else 0, started=datetime.now(), stopped=False,
                       proc=subprocess.Popen(
                           ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "run.ps1")],
                           cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)))
        elif request.form.get("action") == "stop" and running():
            # /T: also stop the python process that run.ps1 started
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(run["proc"].pid)], capture_output=True)
            run["proc"].wait()
            run["stopped"] = True
        return redirect(url_for("run_page"))

    # log: this run's lines if one was started here, otherwise the end of the log file
    lines = []
    if LOG.exists():
        with open(LOG, encoding="utf-8", errors="replace") as fh:
            fh.seek(run["log_pos"])
            lines = fh.read().splitlines()[-300:]
    status = None
    if run["proc"] is not None and not running():
        code = run["proc"].returncode
        status = "stopped by you" if run["stopped"] else RESULTS.get(code, f"failed (exit code {code})")
    return render_template("run.html", running=running(), started=run["started"], status=status,
                           lines=lines, this_run=run["proc"] is not None)


@app.template_filter("rs")
def rs(v):
    return f"Rs. {v:,}" if v else "Negotiable"


if __name__ == "__main__":
    # no auto-reloader: a reload would forget the scrape started from the Run page
    app.run(debug=True, use_reloader=False)
