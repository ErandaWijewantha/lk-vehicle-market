"""Seller claims pulled from the ad text with simple keyword rules (a first pass; NLP can come later).

They are what the seller *says*, not verified facts. A claim not mentioned stays empty (NULL),
which means "unknown", not "no".

    python claims.py      re-extract claims for every ad (after changing the rules), and print counts
"""
import re

COLOURS = ["pearl white", "white", "black", "silver", "grey", "gray", "red", "maroon", "blue", "green", "brown",
           "beige", "gold", "yellow", "orange", "purple", "wine red", "dark blue"]
COLOUR_RE = "|".join(sorted(COLOURS, key=len, reverse=True))


def has(text, *patterns):
    return any(re.search(p, text) for p in patterns)


def extract(title, description, price):
    """Returns a dict of claim columns for one ad."""
    t = f"{title or ''}\n{description or ''}".lower()
    c = {}

    # ownership: 1st / 2nd / 3rd owner
    m = re.search(r"\b(1st|first|one|single|2nd|second|3rd|third)\W{0,3}owner", t) \
        or re.search(r"ownership\W{0,5}(1st|first|2nd|second|3rd|third)\b", t)
    if m:
        c["owners"] = {"1st": 1, "first": 1, "one": 1, "single": 1, "2nd": 2, "second": 2}.get(m.group(1), 3)
    else:
        m = re.search(r"\b0?([1-3])\W{0,3}(වන\W{0,2})?අයිතිකරු", t)  # Sinhala: "02 අයිතිකරු" = 2nd owner
        if m:
            c["owners"] = int(m.group(1))

    if has(t, r"accident\W?free", r"\bno\W{0,3}accident", r"non\W?accident", r"never\W{0,10}accident",
           r"without\W{0,5}accident"):
        c["accident_free"] = 1
    if has(t, r"original\W{0,3}paint", r"genuine\W{0,3}paint", r"factory\W{0,3}paint"):
        c["original_paint"] = 1
    if has(t, r"service\W{0,3}(record|history|book)", r"(agent|company|dealer)\W{0,3}(maintain|maintained|serviced|service)",
           r"maintenance\W{0,3}(record|history)"):
        c["service_records"] = 1

    # finance: buyer can get a lease vs. the vehicle still has a lease to settle
    if has(t, r"leas\w*\W{0,10}(balance|outstanding|settle|due|remaining|to\W?pay)",
           r"(balance|outstanding)\W{0,10}leas", r"finance\W{0,5}(balance|outstanding)", r"\bon\W?leas"):
        c["on_finance"] = 1
    no_lease = has(t, r"no\W{0,3}(leas|finance)", r"(leas\w*|finance)\W{0,3}(nomatha|natha|nehe|nam)\b", "ලීසිං නොමැත",
                   r"cash\W{0,3}(buyers?\W{0,3})?only")
    if not no_lease and has(t, r"leas\w*\W{0,10}(facilit|available|possible|arrange)", r"\d{2}\s?%\W{0,5}leas",
                            r"finance\W{0,5}(facilit|pahasukam|available)", r"easy\W?payment", "ලීසිං පහසුකම්"):
        c["leasing_offered"] = 1
    if no_lease or has(t, r"clear\W{0,3}(document|book|papers|title)", r"document\w*\W{0,3}clear"):
        c["documents_clear"] = 1

    if has(t, r"\burgent", r"quick\W{0,3}sale", r"need\w*\W{0,5}(to\W)?sell\W{0,5}(quick|asap|fast)", "හදිසි"):
        c["urgent"] = 1

    # negotiable: the site shows "Negotiable" when there's no price; the text can also say so
    if has(t, r"non\W?nego", r"not\W{0,3}nego", r"no\W{0,3}nego", r"fixed\W{0,3}price", r"final\W{0,3}price"):
        c["negotiable"] = 0
    elif price is None or has(t, r"\bnego"):
        c["negotiable"] = 1

    # seller type: only a guess from wording
    # ("showroom condition" and importer names like "United Motors" don't count)
    if has(t, r"\(pvt\)", r"\bpvt\b", r"\bltd\b", r"showroom(?!\W{0,3}(condition|cond\b|fresh))", r"\btrade\W?in",
           r"we\W{0,3}(buy|accept|have|offer)", r"our\W{0,3}(yard|stock|showroom|vehicles)"):
        c["seller_type"] = "dealer"
    elif has(t, r"personal\W{0,3}(use|vehicle|car)", r"\bmy\W{0,3}(car|vehicle|bike|van)", r"owner\W{0,3}(driven|used)",
             r"selling\W{0,3}(my|due)"):
        c["seller_type"] = "private"

    # colour: prefer "colour: X" / "X colour", else "X exterior"
    m = re.search(rf"colou?r\W{{0,15}}({COLOUR_RE})\b", t) or re.search(rf"\b({COLOUR_RE})\W{{0,3}}colou?r", t) \
        or re.search(rf"\b({COLOUR_RE})\W{{0,3}}(exterior|body)", t)
    if m:
        c["colour"] = m.group(1).replace("gray", "grey")

    # variant / grade, e.g. "G Grade", "G-Grade", "Grade – GLS"
    m = re.search(r"\b([a-z0-9][a-z0-9+]{0,9})[\s\-]+grade\b", t) or re.search(r"\bgrade\W{1,5}([a-z0-9][a-z0-9+\-]{0,9})\b", t)
    if m and m.group(1) not in ("good", "high", "highest", "higest", "top", "a", "the", "and", "with", "low", "lowest",
                                "best", "premium", "auction", "full", "option", "body", "interior"):
        c["variant"] = m.group(1).upper()

    mods = [name for name, p in [("alloy wheels", r"alloy"), ("body kit", r"body\W?kit"), ("modified", r"\bmodif"),
                                 ("lowered", r"\blowered"), ("aftermarket audio", r"(android|after\W?market)\W{0,10}(player|audio|system|setup|multimedia)")]
            if re.search(p, t)]
    if mods:
        c["modifications"] = ", ".join(mods)

    m = re.search(r"reason\W{0,3}(for\W{0,3})?sell\w*\W{1,5}([^\n|.]{3,60})", t)
    if m:
        c["sell_reason"] = m.group(2).strip()
    elif has(t, r"going\W{0,3}abroad", r"migrat", r"leaving\W{0,3}(the\W)?country"):
        c["sell_reason"] = "going abroad"
    return c


COLUMNS = ["owners", "accident_free", "original_paint", "service_records", "on_finance", "leasing_offered",
           "documents_clear", "urgent", "negotiable", "seller_type", "colour", "variant", "modifications", "sell_reason"]


def save(con, ad_id, title, description, price):
    c = extract(title, description, price)
    con.execute(f"UPDATE ads SET {', '.join(f'{k}=:{k}' for k in COLUMNS)} WHERE ad_id=:ad_id",
                {**{k: c.get(k) for k in COLUMNS}, "ad_id": ad_id})


if __name__ == "__main__":
    import db
    con = db.connect()
    rows = con.execute("SELECT ad_id, title, description, price FROM ads WHERE detail_status='done'").fetchall()
    for r in rows:
        save(con, r["ad_id"], r["title"], r["description"], r["price"])
    con.commit()
    print(f"{len(rows)} ads with details")
    for k in COLUMNS:
        n = con.execute(f"SELECT COUNT({k}) FROM ads WHERE detail_status='done'").fetchone()[0]
        print(f"  {k:16} {n:6}  ({100 * n / max(len(rows), 1):.0f}%)")
