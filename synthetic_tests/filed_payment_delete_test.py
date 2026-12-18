"""Deleting a payment in a filed month is refused for every company (owner's decision, batch 7 A6, review R17), on
made-up records only.

For a company kept here (not in SQL Account), Remove this payment still deleted a payment of a month marked as filed,
paid or not, changing the filed month's budget and pack. Now:
1. Removing an unpaid payment of a filed month is refused, "<Month YYYY> is filed: reopen it on the Monthly checklist
   first.", for a company kept here; the payment stays as it was.
2. A paid one is refused too.
3. For a company kept in SQL Account it is refused as before, with its own words.
4. Once the month is reopened, the payment is removed as before; a payment of an open month is removed as before.

Run: .venv\\Scripts\\python -m synthetic_tests.filed_payment_delete_test
"""
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-filed-payment-delete-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "EXP", "name": "Example Pewter Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-441"}]},
    {"code": "EXK", "name": "Example Kept Here Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-442"}]},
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


def call(method, path, **kw):
    r = getattr(c, method)(BASE + path, headers=H, **kw)
    return r.status_code, r.get_json(silent=True) or {}


def ok(method, path, **kw):
    s, j = call(method, path, **kw)
    assert s == 200, (path, s, j)
    return j


def gone(pid):
    return not q("SELECT 1 FROM payments WHERE id = ?", (pid,))


EXP, EXK = [q("SELECT id FROM entities WHERE code = ?", (x,))[0]["id"] for x in ("EXP", "EXK")]
made = {}
for eid in (EXP, EXK):
    for m in ("2026-10", "2026-11"):
        ok("post", "/api/months/open", json={"entity_id": eid, "month": m})
    add = lambda month, desc, **kw: ok("post", "/api/payments", json={"entity_id": eid, "month": month, "description": desc, "amount": 60,  # noqa: E731
                                                                       "due_date": month + "-14", "category": "other", **kw})["id"]
    made[eid] = {"unpaid": add("2026-10", "Made-up printer ink"), "paid": add("2026-10", "Made-up parking", paid_date="2026-10-08"),
                 "open": add("2026-11", "Made-up postage")}
    ok("post", "/api/months/close", json={"entity_id": eid, "month": "2026-10", "closed": True})

# ---------- 1. and 2. a company kept here ----------
P = made[EXK]
before = q("SELECT * FROM payments WHERE id = ?", (P["unpaid"],))
s, j = call("delete", f"/api/payments/{P['unpaid']}", json={})
check("an unpaid payment of a filed month is refused for a company kept here",
      s == 400 and j.get("error") == "October 2026 is filed: reopen it on the Monthly checklist first.", (s, j))
check("...and it is as it was", q("SELECT * FROM payments WHERE id = ?", (P["unpaid"],)) == before)
s, j = call("delete", f"/api/payments/{P['paid']}", json={})
check("a paid one is refused too", s == 400 and "is filed" in j.get("error", "") and not gone(P["paid"]), (s, j))

# ---------- 3. a company kept in SQL Account ----------
s, j = call("delete", f"/api/payments/{made[EXP]['unpaid']}", json={})
check("for a company kept in SQL Account it is refused as before", s == 400 and "is filed for EXP" in j.get("error", "")
      and "Reopen it on the Monthly checklist first" in j["error"] and not gone(made[EXP]["unpaid"]), (s, j))

# ---------- 4. open and reopened months ----------
for code, eid in (("EXP", EXP), ("EXK", EXK)):
    check(f"{code}: a payment of an open month is removed as before", call("delete", f"/api/payments/{made[eid]['open']}", json={})[0] == 200
          and gone(made[eid]["open"]))
    ok("post", "/api/months/close", json={"entity_id": eid, "month": "2026-10", "closed": False})
    check(f"{code}: once reopened, the unpaid payment is removed as before",
          call("delete", f"/api/payments/{made[eid]['unpaid']}", json={})[0] == 200 and gone(made[eid]["unpaid"]))
print("All filed payment removal checks passed.")
