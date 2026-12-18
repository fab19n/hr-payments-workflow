r"""Create payments for all links a voucher to the one payment it matches (review R2), on made-up records only.

An open payment is in the tracker (Example Supplier Ltd service fee, 120.00, due 6 October). SQL's voucher for it is
imported and left unlinked, then Create payments for all is used. Before the fix it made a second payment for the
voucher and the open one stayed past due. Now it uses the import preview's own matching: a voucher that matches exactly
one payment is linked to it; one that more than one payment could be creates nothing and is left for a person to choose
(said in the answer); one no payment matches still makes a payment.

Run: .venv\Scripts\python -m synthetic_tests.sql_create_all_match_test
"""
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-sql-create-all-match-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_source  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"

(tmp / "seed.json").write_text(json.dumps({"entities": [{"code": "EXM", "name": "Example Marten Sdn Bhd",
    "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-654"}]}]}), encoding="utf-8")


def check(name, ok, detail=""):
    if not ok:
        print(f"FAIL {name}" + (f"\n     {detail}" if detail else ""))
        sys.exit(1)
    print(f"PASS {name}")


def q(sql, args=()):
    with sqlite3.connect(config.DB_PATH) as r:
        r.row_factory = sqlite3.Row
        return [dict(x) for x in r.execute(sql, args)]


db.init()
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
EID = q("SELECT id FROM entities WHERE code = 'EXM'")[0]["id"]


def call(method, path, **kw):
    r = getattr(c, method)(BASE + path, headers=H, **kw)
    assert r.status_code == 200, (path, r.status_code, r.data[:400])
    return r.get_json()


def pay(desc, amount, due):
    return call("post", "/api/payments", json={"entity_id": EID, "month": due[:7], "description": desc, "amount": amount,
                                               "due_date": due, "category": "other"})["id"]


def packet(rows):
    out = ['<?xml version="1.0" standalone="yes"?><DATAPACKET Version="2.0"><METADATA><FIELDS/><PARAMS/></METADATA><ROWDATA>']
    for key, no, d, desc, amt in rows:
        out.append(f'<ROW DOCKEY="{key}" DOCNO="{no}" DOCTYPE="PV" DOCDATE="{d}" DESCRIPTION="{desc}" DOCAMT="{amt:.2f}" '
                   f'CANCELLED="FALSE" DR="0.00" CR="{amt:.2f}"/>')
    return "".join(out) + "</ROWDATA></DATAPACKET>"


def import_unlinked(*rows):
    pre = call("post", "/api/sql/preview", json={"entity_id": EID, "text": packet(rows)})
    call("post", "/api/sql/apply", json={"token": pre["token"], "header_row": pre["header_row"], "mapping": pre["mapping"], "links": {}})
    return pre


one = pay("Example Supplier Ltd service fee", 120, "2026-10-06")
twin_a = pay("Example Courier cartage", 75, "2026-10-08")
twin_b = pay("Example Courier cartage", 75, "2026-10-12")
pre = import_unlinked(("301", "PV2610-001", "20261006", "EXAMPLE SUPPLIER LTD SERVICE FEE", 120),
                      ("302", "PV2610-002", "20261010", "EXAMPLE COURIER CARTAGE", 75),
                      ("303", "PV2610-003", "20261015", "EXAMPLE STATIONERY ORDER", 42.5))
check("the import preview suggests the open payment for its voucher",
      {r["doc_no"]: r["payment_id"] for r in pre["records"]}.get("PV2610-001") == one, pre["records"])
check("the vouchers are imported unlinked", len(q("SELECT 1 FROM sql_entries WHERE status = 'unlinked'")) == 3)

r = call("post", "/api/sql/entries/create-all", json={"entity_id": EID})
pays = q("SELECT * FROM payments ORDER BY id")
check("the voucher that matches one open payment is linked to it, not added again",
      q("SELECT payment_id FROM sql_entries WHERE doc_no = 'PV2610-001'")[0]["payment_id"] == one, q("SELECT * FROM sql_entries"))
check("no second payment of 120.00 is made", sum(1 for p in pays if p["amount"] == 120) == 1, pays)
check("the open payment takes the voucher's number and is paid",
      next(p for p in pays if p["id"] == one)["sql_ref"] == "PV2610-001" and next(p for p in pays if p["id"] == one)["paid_date"], pays)
check("the voucher that two payments could be makes nothing and stays unlinked",
      q("SELECT status, payment_id FROM sql_entries WHERE doc_no = 'PV2610-002'")[0] == {"status": "unlinked", "payment_id": None}
      and sum(1 for p in pays if p["amount"] == 75) == 2, pays)
check("the answer names it for a person to choose, with the payments it could be",
      [(x["doc_no"], x["payments"]) for x in r["choose"]] == [("PV2610-002", sorted([twin_a, twin_b]))], r)
check("the voucher no payment matches still makes a payment", r["created"] == 1 and r["linked"] == 1
      and any(p["sql_ref"] == "PV2610-003" and p["amount"] == 42.5 for p in pays), r)
check("the history says which were left to choose",
      any("PV2610-002" in a["what"] and "choose" in a["what"] for a in q("SELECT what FROM activity")))
src = app_source()
check("the page's message names the vouchers left to choose", "r.choose" in src and "left for you to choose the payment with Link" in src)
check("the question before it says a voucher matching one payment is linked to it",
      "matches exactly one payment already here" in src)

# Run again: the one left stays left, nothing new is made.
r = call("post", "/api/sql/entries/create-all", json={"entity_id": EID})
check("run again, nothing is made and the unclear one is still left", r["created"] == 0 and r["linked"] == 0
      and [x["doc_no"] for x in r["choose"]] == ["PV2610-002"] and len(q("SELECT 1 FROM payments")) == 4, r)

# A voucher that matches one payment of a filed month is skipped, never linked: Link by hand is refused there too, and
# the answer names the month (batch 7 A3).
filed = pay("Example Supplier Ltd maintenance fee", 230, "2026-11-09")
call("post", "/api/months/open", json={"entity_id": EID, "month": "2026-11"})
call("post", "/api/months/close", json={"entity_id": EID, "month": "2026-11", "closed": True})
check("November is filed", bool(q("SELECT closed_at FROM months WHERE entity_id = ? AND month = '2026-11'", (EID,))[0]["closed_at"]))
was = q("SELECT * FROM payments WHERE id = ?", (filed,))[0]
import_unlinked(("304", "PV2611-001", "20261109", "EXAMPLE SUPPLIER LTD MAINTENANCE FEE", 230))
r = call("post", "/api/sql/entries/create-all", json={"entity_id": EID})
check("the filed month's payment is not linked and is left as it was",
      q("SELECT * FROM payments WHERE id = ?", (filed,))[0] == was
      and q("SELECT status, payment_id FROM sql_entries WHERE doc_no = 'PV2611-001'")[0] == {"status": "unlinked", "payment_id": None}, r)
check("the answer skips the voucher and names the filed month", r["linked"] == 0 and r["created"] == 0 and not r.get("held")
      and [(x["month"], x["count"]) for x in r.get("filed", [])] == [("2026-11", 1)] and "filed November 2026" in r["filed"][0]["text"], r)

# One bill that two estimate payments could equally be (within half their amount, same words, near both dates) is left
# for a person, never linked to one of them at its amount.
shop = pay("Example Water bill shop", 100, "2026-12-10")
office = pay("Example Water bill office", 100, "2026-12-12")
with sqlite3.connect(config.DB_PATH) as w:
    w.execute("UPDATE payments SET amount_is_estimate = 1 WHERE id IN (?, ?)", (shop, office))
import_unlinked(("305", "PV2612-001", "20261211", "EXAMPLE WATER BILL", 110))
r = call("post", "/api/sql/entries/create-all", json={"entity_id": EID})
both = q("SELECT amount, amount_is_estimate, paid_date, sql_ref FROM payments WHERE id IN (?, ?)", (shop, office))
check("the bill two estimates could be is linked to neither, and neither changes",
      all(p == {"amount": 100, "amount_is_estimate": 1, "paid_date": None, "sql_ref": None} for p in both)
      and q("SELECT status FROM sql_entries WHERE doc_no = 'PV2612-001'")[0]["status"] == "unlinked", both)
check("it is named for a person to choose, with both payments",
      [x["payments"] for x in r["choose"] if x["doc_no"] == "PV2612-001"] == [sorted([shop, office])], r)
# With one estimate only, the bill is still linked to it.
with sqlite3.connect(config.DB_PATH) as w:
    w.execute("DELETE FROM payments WHERE id = ?", (office,))
r = call("post", "/api/sql/entries/create-all", json={"entity_id": EID})
check("a bill only one estimate could be is linked to it", r["linked"] == 1
      and q("SELECT sql_ref FROM payments WHERE id = ?", (shop,))[0]["sql_ref"] == "PV2612-001", r)

print("all checks passed")
