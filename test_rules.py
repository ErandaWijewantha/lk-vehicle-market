"""Checks for the text rules: seller claims and phone-number removal.  Run:  python test_rules.py"""
import sys

from claims import extract
from scraper import strip_phones

CLAIM_CASES = [
    ("Finance Nomatha / ලීසිං නොමැත / 02 අයිතිකරු", 1, {"documents_clear": 1, "owners": 2}),
    ("Leasing Facility Can Be Arranged, price negotiable, G Grade, Colour: White", 5,
     {"leasing_offered": 1, "negotiable": 1, "variant": "G", "colour": "white"}),
    ("Corolla Axio Hybrid G-Grade", 5, {"variant": "G"}),
    ("Highest Grade, Auction Grade 5/A, non negotiable", 5, {"negotiable": 0}),
    ("2nd owner accident free original paint company maintained urgent sale", None,
     {"owners": 2, "accident_free": 1, "original_paint": 1, "service_records": 1, "urgent": 1, "negotiable": 1}),
    ("Ownership: First owner. No accidents. Pearl White exterior", 5, {"owners": 1, "accident_free": 1, "colour": "pearl white"}),
    ("leasing balance 1.2M to settle. Reason for selling: going abroad", 5, {"on_finance": 1, "sell_reason": "going abroad"}),
    ("Selling my car. Personal use only.", 5, {"seller_type": "private"}),
    ("XYZ Cars (Pvt) Ltd. Trade in accepted. Leasing facilities available", 5, {"seller_type": "dealer", "leasing_offered": 1}),
    ("Showroom condition. KIA Motors imported", 5, {}),  # not a dealer
    ("Good condition car, call me", 5, {}),
]

PHONE_CASES = [
    ("call 0777-775022 now", "call [phone removed] now"),
    ("070 24 70 942", "[phone removed]"),
    ("+94 77 123 4567", "[phone removed]"),
    ("(077)-5469744", "[phone removed]"),
    ("Whatsapp 076 -0934358", "Whatsapp [phone removed]"),
    ("0️⃣7️⃣6️⃣6️⃣3️⃣4️⃣0️⃣4️⃣1️⃣4️⃣", "[phone removed]"),
    ("price 4,500,000", "price 4,500,000"),
    ("Rs 10 000 000", "Rs 10 000 000"),
    ("mileage 100000 km", "mileage 100000 km"),
    ("CAB-1234, 2015 registered", "CAB-1234, 2015 registered"),
]

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    failures = 0
    for text, price, want in CLAIM_CASES:
        got = extract("", text, price)
        got.pop("modifications", None)
        if got != want:
            failures += 1
            print(f"FAIL claims: {text!r}\n  want {want}\n  got  {got}")
    for text, want in PHONE_CASES:
        got = strip_phones(text)
        if got != want:
            failures += 1
            print(f"FAIL phones: {text!r}\n  want {want!r}\n  got  {got!r}")
    print(f"{len(CLAIM_CASES) + len(PHONE_CASES)} checks, {failures} failed")
    sys.exit(1 if failures else 0)
