"""Add payment's dates (review R5), on made-up records only.

A voucher date or paid date in a month already filed gave a new PV number in that month's series, changing its filed
Voucher numbers sheet, and any year was taken as the voucher date. Now:
1. A voucher date, a paid date, or (with neither) a due date in a filed month is refused with "Reopen that month ...
   first", and no number is given.
2. A voucher date more than one month from the payment's month is asked about (409, ask far_date) and nothing is added;
   sent again with far_date_ok it is added with a number counted in that month.
3. A voucher date in or next to the payment's month is added as before.
4. The page sends far_date_ok only after the question, for the same date.

Run: .venv\\Scripts\\python -m synthetic_tests.payment_dates_filed_test
"""
import json
import os
import re
import sqlite3
import sys
import tempfile
from datetime import date
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-payment-dates-filed-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from synthetic_tests.appsource import app_source  # noqa: E402
from hrp import config, db, vouchers  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "EXD", "name": "Example Dates Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-951"}]},
    {"code": "EXK", "name": "Example Kept Here Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-952"}]},
]}), encoding="utf-8")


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


def call(m, p, **kw):
    r = getattr(c, m)(BASE + p, headers=H, **kw)
    return r.status_code, r.get_json()


EID = q("SELECT id FROM entities WHERE code = 'EXD'")[0]["id"]
KID = q("SELECT id FROM entities WHERE code = 'EXK'")[0]["id"]
M = date.today().strftime("%Y-%m")
PREV = db.shift_month(M, -1)
for eid in (EID, KID):
    for m in (PREV, M):
        check(f"{m} opens", call("post", "/api/months/open", json={"entity_id": eid, "month": m})[0] == 200)
    s, j = call("post", "/api/months/close", json={"entity_id": eid, "month": PREV, "closed": True})
    check("the month before is filed", s == 200 and db.closed_at(db.connect(), eid, PREV), f"{s} {j}")

PER = vouchers.period_of(PREV + "-01")
filed_nos = lambda: [r["voucher_no"] for r in q("SELECT voucher_no FROM voucher_numbers WHERE entity_id = ? AND period = ?", (EID, PER))]
before = filed_nos()
pays = lambda: q("SELECT COUNT(*) AS n FROM payments")[0]["n"]
n0 = pays()


def add(eid=EID, **kw):
    return call("post", "/api/payments", json={"entity_id": eid, "month": M, "category": "other", "amount": 50,
                                               "description": "Made-up courier", **kw})


# ---------- 1. a date in the filed month ----------
s, j = add(voucher_date=f"{PREV}-15")
check("a voucher date in the filed month is refused", s == 400 and "Reopen that month" in j["error"] and "voucher date" in j["error"], f"{s} {j}")
s, j = add(paid_date=f"{PREV}-20")
check("a paid date in the filed month is refused", s == 400 and "Reopen that month" in j["error"] and "paid date" in j["error"], f"{s} {j}")
s, j = add(due_date=f"{PREV}-28")
check("with neither, a due date in the filed month (the number's date) is refused", s == 400 and "due date" in j["error"], f"{s} {j}")
s, j = add(eid=KID, paid_date=f"{PREV}-20")
check("a paid date in a filed month is refused for a company kept here too", s == 400 and "Reopen that month" in j["error"], f"{s} {j}")
check("no payment was added and the filed month's numbers are as they were", pays() == n0 and filed_nos() == before,
      (pays(), n0, filed_nos(), before))

# ---------- 2. a voucher date far from the payment's month ----------
s, j = add(voucher_date="1999-03-01")
check("a voucher date years away is asked about, not taken", s == 409 and j.get("ask") == "far_date" and "press Add payment again" in j["error"],
      f"{s} {j}")
check("...and nothing was added", pays() == n0)
s, j = add(voucher_date="1999-03-01", far_date_ok=True)
check("sent again as meant, it is added, numbered in that month", s == 200 and j.get("voucher_no") == "PV9903-001", f"{s} {j}")

# ---------- 3. a voucher date in or next to the month ----------
s, j = add(voucher_date=f"{M}-05")
check("a voucher date in the payment's month is added as before", s == 200 and j.get("voucher_no", "").startswith("PV" + vouchers.period_of(M + "-01")), f"{s} {j}")
NEXT = db.shift_month(M, 1)
s, j = add(voucher_date=f"{NEXT}-02")
check("a voucher date in the month after is added without a question", s == 200 and j.get("voucher_no"), f"{s} {j}")

# ---------- 4. the page ----------
JS = app_source()
check("Add payment sends far_date_ok only for the date it was asked about",
      re.search(r"N\.farOk === body\.voucher_date\) body\.far_date_ok = true", JS) is not None
      and re.search(r'N\.farOk = ask \? body\.voucher_date : null', JS) is not None)
print("All Add payment date checks passed.")
