"""A filed month's budget when a payment is deleted or retyped (review R17 and its follow-up), on made-up records only,
through the real routes, for a company kept here (not in SQL Account), where such a payment may still be retyped:
  - retyping a payment of a filed month to a pay type gives its line that pay type, as elsewhere (privacy: the pay never
    shows as a bill's), and changes no figure of the budget but the Overview's bills, which leave the pay out;
  - Remove this payment in a filed month is refused, for a company kept here too (batch 7 A6): nothing on the budget
    changes;
  - a payment of a filed month that still goes another way (budget.delete_payments, the one way a payment is deleted,
    called here as the app's other routes call it) marks its line "Payment removed: not counted" and keeps its amount,
    words and type, the line the app linked by itself too: a payment that is gone never shows as still to pay, so a paid
    one's line still counts nothing and the filed budget's total to pay and funds to request don't go up;
  - the Overview's bills to pay never becomes one person's pay when that pay's payment is deleted;
  - in a month not filed, deleting still marks the line "Payment removed: not counted", as before.

Run: .venv\\Scripts\\python -m synthetic_tests.budget_filed_delete_test
"""
import json
import os
import sqlite3
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-budget-filed-delete-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8766}), encoding="utf-8")  # never the live app's port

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
N = db.current_cycle()
M = db.shift_month(N, -1)  # the filed month: a month gone by, so its paid days are before today


def add(month, desc, amount, paid=None):
    return j("post", "/api/payments", json={"entity_id": EID, "month": month, "description": desc, "category": "utility",
                                            "amount": amount, "account_id": ACCT, "due_date": f"{month}-20",
                                            "paid_date": f"{month}-{paid:02d}" if paid else None})["id"]


def line_of(month, desc):
    return q("SELECT * FROM budget_lines WHERE entity_id = ? AND month = ? AND description = ?", (EID, month, desc))[0]


def budget(month):
    return j("get", f"/api/budget?entity={EID}&month={month}")


def figures(month):
    """The filed budget's total to pay and funds to request, and the Overview's bills to pay."""
    v = budget(month)
    v["funds"] = v.get("funds_to_request")
    fund = j("get", f"/api/overview/funds?month={month}&entity_id={EID}")["companies"][0]
    return (v["totals"].get("MYR") or 0), v.get("funds"), fund.get("bills_to_pay")


KEEP = ("amount", "description", "details", "currency", "payee_id")

for m in (M, N):
    j("post", "/api/months/open", json={"entity_id": EID, "month": m})

# ---------- a filed month ----------
rent = add(M, "Made-up rent", 5000, paid=5)
wages = add(M, "Made-up wages Q", 4321)
j("post", "/api/budget/setup", json={"entity_id": EID, "month": M})
j("post", "/api/budget/lines", json={"entity_id": EID, "month": M, "description": "Made-up lamp oil", "amount": 200, "currency": "MYR"})
j("post", "/api/budget/header", json={"entity_id": EID, "month": M, "balance": 1000, "as_at": f"{M}-28"})
oil = add(M, "Made-up lamp oil", 200, paid=3)
before = {d: line_of(M, d) for d in ("Made-up rent", "Made-up wages Q", "Made-up lamp oil")}
check("the payments are on lines of the budget, the lamp oil linked by the app itself",
      before["Made-up rent"]["payment_id"] == rent and before["Made-up wages Q"]["payment_id"] == wages
      and before["Made-up lamp oil"]["payment_id"] == oil and before["Made-up lamp oil"]["linked_auto"] == oil, before)
j("post", "/api/months/close", json={"entity_id": EID, "month": M, "closed": True})
total0, funds0, bills0 = figures(M)
check("the filed budget counts the wages still to pay and the paid ones as nothing, with funds to request worked out",
      total0 == 4321 and bills0 == 4321 and funds0 is not None,
      (total0, funds0, bills0))

code, out = call("patch", f"/api/payments/{wages}", json={"category": "salary"})
check("a payment of a filed month of a company kept here can still be retyped", code == 200, (code, out))
after = line_of(M, "Made-up wages Q")
check("...and its budget line takes the payment's pay type, as elsewhere", after["category"] == "salary", after)
check("...the rest of the line as it was", {k: after[k] for k in KEEP} == {k: before["Made-up wages Q"][k] for k in KEEP}, after)
total1, funds1, bills1 = figures(M)
check("...the filed budget's total to pay and funds to request don't change", (total1, funds1) == (total0, funds0),
      ((total0, funds0), (total1, funds1)))
check("...and the Overview's bills to pay leave the pay out", bills1 == 0, bills1)

def remove(pid):
    """A payment deleted by a route other than Remove this payment (budget.delete_payments, as each of them deletes one)."""
    from hrp import budget as stored
    con = db.connect()
    con.arm("user", "test: a payment deleted by another route")
    stored.delete_payments(con, [pid], "Removed: test")
    con.commit()
    con.close()


code, out = call("delete", f"/api/payments/{wages}")
check("Remove this payment in a filed month of a company kept here is refused (batch 7 A6)",
      code == 400 and out.get("error") == f"{db.month_label(M)} is filed: reopen it on the Monthly checklist first.", (code, out))
check("...and nothing on the budget changes", line_of(M, "Made-up wages Q")["payment_id"] == wages and figures(M) == (total1, funds1, bills1))
remove(wages)
after = line_of(M, "Made-up wages Q")
check("...its budget line is marked 'Payment removed' and keeps its amount, words and pay type",
      after["payment_removed"] is not None and after["category"] == "salary"
      and {k: after[k] for k in KEEP} == {k: before["Made-up wages Q"][k] for k in KEEP}, after)
row = next(x for x in budget(M)["lines"] if x["description"] == "Made-up wages Q")
check("...the filed budget says 'Payment removed: not counted'", row["status"]["code"] == "payment_removed", row["status"])
total2, funds2, bills2 = figures(M)
check("...the Overview's bills to pay never becomes that person's pay", bills2 == 0 and bills2 != 4321, bills2)
check("...and the filed budget's total to pay doesn't go up", total2 <= total1, (total1, total2))

for desc, pid in (("Made-up rent", rent), ("Made-up lamp oil", oil)):
    remove(pid)
    after = line_of(M, desc)
    check(f"deleting the paid '{desc}' marks its filed line as having lost its payment, keeping its amount, words and type",
          after["payment_removed"] is not None and after["linked_auto"] is None and after["category"] == before[desc]["category"]
          and {k: after[k] for k in KEEP} == {k: before[desc][k] for k in KEEP}, (before[desc], after))
    total3, funds3, bills3 = figures(M)
    check(f"...its money already paid never shows as still to pay: the filed budget's figures stay as they were",
          (total3, funds3, bills3) == (total2, funds2, bills2), ((total2, funds2, bills2), (total3, funds3, bills3)))
check("the line the app linked by itself is not put back as a counted line in a filed month",
      next(x for x in budget(M)["lines"] if x["description"] == "Made-up lamp oil")["status"]["code"] == "payment_removed")

# ---------- a month not filed: as before ----------
gone2 = add(N, "Made-up gas bill", 120)
j("post", "/api/budget/setup", json={"entity_id": EID, "month": N})
if not q("SELECT 1 FROM budget_lines WHERE payment_id = ?", (gone2,)):
    j("post", "/api/budget/lines", json={"entity_id": EID, "month": N, "payment_id": gone2})
j("delete", f"/api/payments/{gone2}")
after = line_of(N, "Made-up gas bill")
check("in a month not filed, the line is still marked as having lost its payment", after["payment_removed"] is not None, after)

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "budget_filed_delete_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
