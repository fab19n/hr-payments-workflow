"""The Budget copying fixes of 2026-12-03, on made-up records only, through the real routes. A budget set up for a month
after one that has a budget copies its lines. It checks:
  - a line's description moves its month on only where a year sits with the month (Oct 2026, Oct 26, Oct'26, Dec-26, any
    case, Sep or Sept, 10/2026, 2026-10), December into January of the next year; a month word with no year (a name such
    as May Tan or Jan Lee, "for March") is left as typed, and so is a number that isn't a month and year;
  - a copied line links to a payment by its recurring payment alone only when that is the recurring payment's one payment
    of the month and the line its one line left, so a line never takes another bill of the same supplier; the same for
    the app's own link of a payment just added;
  - a line whose recurring payment now pays in another currency follows it: in that currency, linked, budgeted at the
    payment's amount, and History says so.

Run: .venv\\Scripts\\python -m synthetic_tests.budget_copy_test
"""
import json
import os
import sqlite3
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-budget-copy-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8765}), encoding="utf-8")  # never the live app's port

from hrp import budget, config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QCA", "name": "Quillmoor Copper Sdn Bhd", "accounts": [{"label": "Copper daily", "bank": "Sample Bank", "number": "000-781"}]},
    {"code": "QCB", "name": "Quillmoor Brass Sdn Bhd", "accounts": [{"label": "Brass daily", "bank": "Sample Bank", "number": "000-782"}]},
    {"code": "QCC", "name": "Quillmoor Tin Sdn Bhd", "accounts": [
        {"label": "Tin daily", "bank": "Sample Bank", "number": "000-783"},
        {"label": "Tin dollars", "bank": "Sample Bank", "number": "000-784", "currency": "USD"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900])


# ---------- the month words ----------
cases = {
    "Rental Oct 2026": "Rental Nov 2026", "Rental October 2026": "Rental November 2026", "RENTAL OCT 2026": "RENTAL NOV 2026",
    "rental oct 2026": "rental nov 2026", "Rental Sept 2026": "Rental Oct 2026", "Rental Sep 2026": "Rental Oct 2026",
    "Rental Aug 2026": "Rental Sep 2026", "Rental Dec 2026": "Rental Jan 2027", "Rental Dec 26": "Rental Jan 27",
    "Rental Oct'26": "Rental Nov'26", "Rental Dec-26": "Rental Jan-27", "Rental Oct/26": "Rental Nov/26",
    "Rental 10/2026": "Rental 11/2026", "Rental 9/2026": "Rental 10/2026", "Rental 12/2026": "Rental 01/2027",
    "Rental 10-2026": "Rental 11-2026", "Rental 2026-10": "Rental 2026-11", "Rental 2026-12": "Rental 2027-01",
    "May 2026 rent": "Jun 2026 rent", "June 2026 rent": "July 2026 rent",
    "Salary May Tan Oct 2026": "Salary May Tan Nov 2026", "Jan Lee bonus Oct 2026": "Jan Lee bonus Nov 2026",
    "Wages for March": "Wages for March", "Mayflower rent Oct": "Mayflower rent Oct",
    "Paid 15/10/2026": "Paid 15/10/2026", "Due 2026-10-15": "Due 2026-10-15", "Ref 1234-10": "Ref 1234-10", "Lot 1999-12": "Lot 1999-12",
}
wrong = {k: (budget.next_month_text(k), v) for k, v in cases.items() if budget.next_month_text(k) != v}
check("a month moves on only with its year beside it, in every form, December into the next year; names, dates and other numbers stay",
      not wrong, wrong)

db.init()
client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
assert config.SETTINGS["port"] != 8626


def j(method, path, expect=200, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:600])
    return r.get_json()


def q(sql, args=()):
    r = sqlite3.connect(config.DB_PATH)
    r.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in r.execute(sql, args)]
    finally:
        r.close()


def write(why, *statements):
    con = db.connect()
    con.arm("user", "test: " + why)
    for sql, args in statements:
        con.execute(sql, args)
    con.commit()
    con.disarm()
    con.close()


meta = j("get", "/api/meta")
IDS = {e["code"]: e["id"] for e in meta["entities"]}
ACCT = {e["id"]: {a["currency"]: a["id"] for a in e["accounts"]} for e in meta["entities"]}
QCA, QCB, QCC = IDS["QCA"], IDS["QCB"], IDS["QCC"]
M = db.current_cycle()
N = db.shift_month(M, 1)
lab = lambda m: db.month_label(m, short=True)  # as a recurring payment writes its month: Nov 2026
num = lambda m: f"{m[5:7]}/{m[:4]}"


def pay(eid, month, desc, amount, payee=None, currency="MYR"):
    pid = j("post", "/api/payments", json={"entity_id": eid, "month": month, "description": desc, "category": "utility", "amount": amount,
                                           "account_id": ACCT[eid][currency], "due_date": f"{month}-20"})["id"]
    if payee:
        write("the payment is the recurring payment's", ("UPDATE payments SET payee_id = ? WHERE id = ?", (payee, pid)))
    return pid


def payee(eid, name):
    """A recurring payment with none of its own payments in the open months (made here by hand instead)."""
    rid = j("post", "/api/payees", json={"entity_id": eid, "name": name, "category": "utility", "amount": 100, "due_day": 20,
                                         "account_id": ACCT[eid]["MYR"]})["id"]
    for x in q("SELECT id FROM payments WHERE payee_id = ?", (rid,)):
        j("delete", f"/api/payments/{x['id']}")
    return rid


def lines(eid, month):
    return q("SELECT * FROM budget_lines WHERE entity_id = ? AND month = ? ORDER BY sort, id", (eid, month))


def line(eid, month, desc):
    return next((x for x in lines(eid, month) if x["description"] == desc), None)


for eid in (QCA, QCB, QCC):
    for m in (M, N):
        j("post", "/api/months/open", json={"entity_id": eid, "month": m})

# ---------- copied descriptions ----------
pay(QCA, M, f"Tea for May Tan {lab(M)}", 80)
j("post", "/api/budget/setup", json={"entity_id": QCA, "month": M})
j("post", "/api/budget/lines", json={"entity_id": QCA, "month": M, "description": "Jan Lee bonus", "amount": 50})
j("post", "/api/budget/lines", json={"entity_id": QCA, "month": M, "description": f"Rent {num(M)}", "amount": 900})
tea_n = pay(QCA, N, f"Tea for May Tan {lab(N)}", 80)
j("post", "/api/budget/setup", json={"entity_id": QCA, "month": N})
got = [x["description"] for x in lines(QCA, N)]
check("copied lines move the month with its year, and leave a name's month word as typed",
      got == [f"Tea for May Tan {lab(N)}", "Jan Lee bonus", f"Rent {num(N)}"], got)
check("...and the line still finds its payment by the moved description", (line(QCA, N, f"Tea for May Tan {lab(N)}") or {}).get("payment_id") == tea_n,
      line(QCA, N, f"Tea for May Tan {lab(N)}"))

# ---------- one recurring payment, two bills ----------
P = payee(QCB, "Harbour Lettings - sample")
Q = payee(QCB, "Kelp Fibre - sample")
pay(QCB, M, f"Rent {lab(M)}", 1000, P)
pay(QCB, M, f"Repairs {lab(M)}", 200, P)
pay(QCB, M, f"Internet {lab(M)}", 120, Q)
j("post", "/api/budget/setup", json={"entity_id": QCB, "month": M})
rent_n = pay(QCB, N, f"Rent {lab(N)}", 1000, P)
service_n = pay(QCB, N, f"Service charge {lab(N)}", 150, P)
fibre_n = pay(QCB, N, f"Fibre line {lab(N)}", 120, Q)
j("post", "/api/budget/setup", json={"entity_id": QCB, "month": N})
check("a copied line with the same description links to its own bill", line(QCB, N, f"Rent {lab(N)}")["payment_id"] == rent_n, lines(QCB, N))
check("...one whose description matches none is not linked to another bill of the same recurring payment",
      line(QCB, N, f"Repairs {lab(N)}")["payment_id"] is None, line(QCB, N, f"Repairs {lab(N)}"))
check("...a recurring payment's only payment of the month still links to its only line, renamed or not",
      line(QCB, N, f"Internet {lab(N)}")["payment_id"] == fibre_n, line(QCB, N, f"Internet {lab(N)}"))
v = j("get", f"/api/budget?entity={QCB}&month={N}")
check("...and the bill left over is counted as a payment with no line", any(x["payment_id"] == service_n for x in v["unlined"]), v["unlined"])
plumb = j("post", "/api/payments", json={"entity_id": QCB, "month": N, "description": f"Plumbing {lab(N)}", "category": "utility", "amount": 90,
                                         "account_id": ACCT[QCB]["MYR"], "due_date": f"{N}-20"})["id"]
write("the payment is the recurring payment's", ("UPDATE payments SET payee_id = ? WHERE id = ?", (P, plumb)))
with db.connect() as con:
    said = budget.link_payment(con, plumb)
    con.commit()
check("a payment just added is not linked by the app to a line of its recurring payment that has other payments that month",
      said is None and line(QCB, N, f"Repairs {lab(N)}")["payment_id"] is None, said)

# ---------- a recurring payment moved to another currency ----------
R = payee(QCC, "Ferry Freight - sample")
pay(QCC, M, f"Freight {lab(M)}", 500, R)
j("post", "/api/budget/setup", json={"entity_id": QCC, "month": M})
usd = pay(QCC, N, f"Freight {lab(N)}", 120, R, currency="USD")
n_log = q("SELECT COUNT(*) AS n FROM activity")[0]["n"]
j("post", "/api/budget/setup", json={"entity_id": QCC, "month": N})
fr = line(QCC, N, f"Freight {lab(N)}")
check("a line whose recurring payment now pays in another currency follows it: that currency, linked, at the payment's amount",
      fr and fr["currency"] == "USD" and fr["payment_id"] == usd and fr["amount"] == 120, fr)
said = [r["what"] for r in q("SELECT what FROM activity ORDER BY id")[n_log:]]
check("...and History says so, with what it was", any(f"follows its payment into USD, budgeted at USD 120.00 (it was RM 500.00 in" in s for s in said), said)
v = j("get", f"/api/budget?entity={QCC}&month={N}")
check("...so the payment is counted once, through its line", not v["unlined"] and v["totals"].get("MYR", 0) == 0 and v["totals"].get("USD") == 120,
      (v["unlined"], v["totals"]))

print()
print("budget_copy_test: " + ("all passed" if not failures else f"{len(failures)} failed"))
raise SystemExit(1 if failures else 0)
