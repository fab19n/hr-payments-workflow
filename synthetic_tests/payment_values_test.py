"""Every amount and date sent to save a payment is checked by the server too (review R20), on made-up records only,
through the real routes:
  - Add payment refuses an amount that isn't a finite number ("abc", "nan", "inf") or is over the app's usual cap, and a
    date that isn't a real calendar date written YYYY-MM-DD, in plain words, and adds nothing;
  - the payment dialog's Save (the same PATCH the bulk bar's Set paid date sends) refuses the same, never with an error
    page, and nothing is saved;
  - a good amount and date are still taken;
  - Undo puts back nothing it can't check: an old paid date that isn't a date is refused, and nothing changes.

Run: .venv\\Scripts\\python -m synthetic_tests.payment_values_test
"""
import json
import os
import sqlite3
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-payment-values-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8769}), encoding="utf-8")  # never the live app's port

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QFD", "name": "Quillfern Dawn Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Dawn daily", "bank": "Sample Bank", "number": "000-771"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900])


db.init()
client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
assert config.SETTINGS["port"] != 8626


def call(method, path, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    return r.status_code, (r.get_json(silent=True) or {})


def j(method, path, **kw):
    code, out = call(method, path, **kw)
    assert code == 200, (method, path, code, out)
    return out


def q(sql, args=()):
    r = sqlite3.connect(config.DB_PATH)
    r.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in r.execute(sql, args)]
    finally:
        r.close()


meta = j("get", "/api/meta")
E = meta["entities"][0]
EID, ACCT = E["id"], E["accounts"][0]["id"]
check("the company is kept here, not in SQL Account", not E.get("uses_sql"), E)
M = db.current_cycle()
N = db.shift_month(M, 1)


def add(month, desc, amount):
    return j("post", "/api/payments", json={"entity_id": EID, "month": month, "description": desc, "category": "utility",
                                            "amount": amount, "account_id": ACCT, "due_date": f"{month}-20"})["id"]


def line_of(month, desc):
    return q("SELECT * FROM budget_lines WHERE entity_id = ? AND month = ? AND description = ?", (EID, month, desc))[0]


def payments():
    return q("SELECT id, amount, paid_date, due_date, paid_source FROM payments ORDER BY id")


def write(sql, args=()):
    con = db.connect()
    con.arm("user", "test: an old value stored before the check")
    con.execute(sql, args)
    con.commit()
    con.close()


# ---------- Add payment ----------
was = payments()
for bad in ("abc", "nan", "inf", "-inf", 1e15, "1e300", True):
    code, out = call("post", "/api/payments", json={"entity_id": EID, "month": M, "description": "Made-up bill", "category": "utility",
                                                   "amount": bad, "account_id": ACCT, "due_date": f"{M}-20"})
    check(f"Add payment refuses the amount {bad!r} in plain words", code == 400 and ("number" in out.get("error", "") or "too large" in out.get("error", "")),
          (code, out))
for field, bad in (("paid_date", "hello"), ("paid_date", f"{M[:4]}-02-31"), ("due_date", "2026-13-01"), ("paid_date", "20261020")):
    code, out = call("post", "/api/payments", json={"entity_id": EID, "month": M, "description": "Made-up bill", "category": "utility",
                                                   "amount": 100, "account_id": ACCT, "due_date": f"{M}-20", field: bad})
    check(f"Add payment refuses the {field} {bad!r}", code == 400 and "in full" in out.get("error", ""), (code, out))
check("...and nothing was added", payments() == was, payments())
pid = j("post", "/api/payments", json={"entity_id": EID, "month": M, "description": "Made-up bill", "category": "utility",
                                       "amount": "250.50", "account_id": ACCT, "due_date": f"{M}-20"})["id"]
check("a good amount is still taken, stored as a number", q("SELECT amount, typeof(amount) AS t FROM payments WHERE id = ?", (pid,))[0]
      == {"amount": 250.5, "t": "real"})

# ---------- the payment dialog's Save and the bulk bar (the same PATCH) ----------
was = payments()
for bad in ("abc", "nan", 1e300, "1e15", "Infinity"):
    code, out = call("patch", f"/api/payments/{pid}", json={"amount": bad})
    check(f"Save refuses the amount {bad!r} in plain words", code == 400 and ("number" in out.get("error", "") or "too large" in out.get("error", "")),
          (code, out))
for bad in ("hello", f"{M[:4]}-02-31", "2026/10/20", "1999-1-01"):
    code, out = call("patch", f"/api/payments/{pid}", json={"paid_date": bad})
    check(f"Save refuses the paid date {bad!r}", code == 400 and "in full" in out.get("error", ""), (code, out))
code, out = call("patch", f"/api/payments/{pid}", json={"due_date": "2026-02-30"})
check("Save refuses a due date that isn't a real date", code == 400, (code, out))
code, out = call("patch", f"/api/payments/{pid}", json={"amount": 300, "paid_date": "nope"})
check("a good amount sent with a bad date is not saved either", code == 400, (code, out))
check("...and nothing was saved", payments() == was, (was, payments()))
code, out = call("patch", f"/api/payments/{pid}", json={"amount": "275", "paid_date": f"{M}-12"})
check("a good amount and date are still taken", code == 200 and q("SELECT amount, paid_date FROM payments WHERE id = ?", (pid,))[0]
      == {"amount": 275.0, "paid_date": f"{M}-12"}, (code, out))
code, out = call("patch", f"/api/payments/{pid}", json={"paid_date": ""})
check("an empty paid date still takes the date off", code == 200 and q("SELECT paid_date FROM payments WHERE id = ?", (pid,))[0]["paid_date"] is None,
      (code, out))

# ---------- Undo ----------
write("UPDATE payments SET paid_date = 'hello', paid_source = 'manual' WHERE id = ?", (pid,))
code, out = call("patch", f"/api/payments/{pid}", json={"paid_date": f"{M}-15"})
check("a paid date typed over an old one that isn't a date is saved, with an Undo", code == 200 and out.get("undo"), (code, out))
code, out = call("post", "/api/undo", json={"offers": out["undo"]["offers"]})
check("...its Undo refuses to put back the old text", code in (400, 409) and out.get("error"), (code, out))
check("...and nothing changes", q("SELECT paid_date FROM payments WHERE id = ?", (pid,))[0]["paid_date"] == f"{M}-15",
      q("SELECT paid_date FROM payments WHERE id = ?", (pid,)))

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "payment_values_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
