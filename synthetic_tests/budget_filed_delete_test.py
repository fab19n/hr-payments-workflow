"""A filed month's budget lines are left alone when a payment is deleted or retyped (review R17), on made-up records only,
through the real routes, for a company kept here (not in SQL Account), where such a payment may still be removed:
  - deleting a payment of a filed month leaves its budget line as it was: its amount, words and type, not marked
    "Payment removed", with only its link to the gone payment cleared (the records must);
  - retyping a payment of a filed month to a pay type leaves its line's type as it was;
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
M = db.current_cycle()
N = db.shift_month(M, 1)


def add(month, desc, amount):
    return j("post", "/api/payments", json={"entity_id": EID, "month": month, "description": desc, "category": "utility",
                                            "amount": amount, "account_id": ACCT, "due_date": f"{month}-20"})["id"]


def line_of(month, desc):
    return q("SELECT * FROM budget_lines WHERE entity_id = ? AND month = ? AND description = ?", (EID, month, desc))[0]


KEEP = ("amount", "description", "details", "currency", "category", "payee_id", "payment_removed", "linked_auto")

for m in (M, N):
    j("post", "/api/months/open", json={"entity_id": EID, "month": m})

# ---------- a filed month ----------
gone = add(M, "Made-up water bill", 300)
retyped = add(M, "Made-up hall hire", 450)
j("post", "/api/budget/setup", json={"entity_id": EID, "month": M})
before_gone, before_retyped = line_of(M, "Made-up water bill"), line_of(M, "Made-up hall hire")
check("both payments are on lines of the budget", before_gone["payment_id"] == gone and before_retyped["payment_id"] == retyped)
j("post", "/api/months/close", json={"entity_id": EID, "month": M, "closed": True})

code, out = call("patch", f"/api/payments/{retyped}", json={"category": "salary"})
check("a payment of a filed month of a company kept here can still be retyped", code == 200, (code, out))
after = line_of(M, "Made-up hall hire")
check("...and its budget line keeps its own type", after["category"] == before_retyped["category"] == "utility", after)
check("...and the rest of the line as it was", {k: after[k] for k in KEEP} == {k: before_retyped[k] for k in KEEP}, after)

code, out = call("delete", f"/api/payments/{gone}")
check("a payment of a filed month of a company kept here can still be removed", code == 200, (code, out))
after = line_of(M, "Made-up water bill")
check("...and its budget line is not marked as having lost its payment",
      after["payment_removed"] is None and after["linked_auto"] is None, after)
check("...it keeps its amount, words and type", {k: after[k] for k in KEEP} == {k: before_gone[k] for k in KEEP}, (before_gone, after))
v = j("get", f"/api/budget?entity={EID}&month={M}")
row = next(x for x in v["lines"] if x["description"] == "Made-up water bill")
check("...and the filed budget does not say 'Payment removed: not counted'", row["status"]["code"] != "payment_removed"
      and row["budgeted"] == 300, row["status"])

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
