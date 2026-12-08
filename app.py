"""Small web UI over the scraped data.  Run:  python app.py  ->  http://127.0.0.1:5000"""
from flask import Flask, abort, render_template, request

from db import connect

app = Flask(__name__)
PAGE_SIZE = 48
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
    return render_template("stats.html", daily=daily, makes=makes)


@app.template_filter("rs")
def rs(v):
    return f"Rs. {v:,}" if v else "Negotiable"


if __name__ == "__main__":
    app.run(debug=True)
