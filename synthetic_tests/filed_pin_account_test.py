"""Setup sets no bank account on a filed month's payment (owner's decision, batch 7 A4 follow-up, review F3), on made-up
records only.

When a Setup save of bank accounts changes a signed-off month's book figures because a company's one account in a
currency no longer counts the payments with no account (another account in that currency added), the payments with no
account are set to that account (recon.pin_no_account), so nothing signed off moves. For a company kept in SQL Account
that wrote into a filed month's payment, where a person's change of its bank account is refused. Now:
1. Adding the second account is refused, naming the filed month: "October 2026 is filed for EXP and has 1 payment with no
   bank account, which Fx counts: this change would set it to Fx. Reopen the month on the Monthly checklist first.
   Nothing was saved." No account is added and the payment keeps no account.
2. Once October is reopened the same save goes through and the payment is set to Fx, as before.

(A company kept here has its payments set as before: bank_rec_test.)

Run: .venv\\Scripts\\python -m synthetic_tests.filed_pin_account_test
"""
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-filed-pin-account-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "EXP", "name": "Example Pinning Sdn Bhd", "uses_sql": True, "accounts": [
        {"label": "Main", "bank": "Example Bank", "number": "000-991"},
        {"label": "Fx", "bank": "Example Bank", "number": "000-992", "currency": "USD"}]},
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
EID = q("SELECT id FROM entities WHERE code = 'EXP'")[0]["id"]
FX = q("SELECT id FROM accounts WHERE label = 'Fx'")[0]["id"]
NOW = db.now()

con = db.connect()
con.arm("user", "test: a made-up company whose one dollar account counts the payments in dollars with no account")
con.execute("UPDATE entities SET first_month = '2026-09' WHERE id = ?", (EID,))
con.execute("INSERT INTO book_openings (account_id, month, amount, set_at) VALUES (?, '2026-10', 1000, ?)", (FX, NOW))
PID = con.execute("""INSERT INTO payments (entity_id, month, account_id, category, description, amount, currency, due_date, paid_date,
                     paid_source, direction, created_at) VALUES (?, '2026-10', NULL, 'other', 'Example Lorem hosting', 300, 'USD',
                     '2026-10-05', '2026-10-05', 'manual', 'out', ?)""", (EID, NOW)).lastrowid
con.execute("""INSERT INTO statements (account_id, month, opening, closing, imported_at, check_ok, reconciled_at, reconciled_how)
               VALUES (?, '2026-10', 1000, 700, ?, 1, ?, 'review')""", (FX, NOW, NOW))
con.execute("INSERT INTO months (entity_id, month, generated_at, closed_at) VALUES (?, '2026-10', ?, ?)", (EID, NOW, NOW))
con.commit()
con.close()

NEW = {"entity_id": EID, "fields": {"label": "Fx Two", "bank": "Example Bank", "number": "000-993", "currency": "USD"}}

# ---------- 1. refused while October is filed ----------
r = c.post(f"{BASE}/api/setup/accounts", headers=H, json=NEW)
j = r.get_json(silent=True) or {}
check("adding a second dollar account is refused while October is filed", r.status_code == 409 and j.get("error") ==
      "October 2026 is filed for EXP and has 1 payment with no bank account, which Fx counts: this change would set it to "
      "Fx. Reopen the month on the Monthly checklist first. Nothing was saved.", (r.status_code, j))
check("...no account is added", not q("SELECT 1 FROM accounts WHERE label = 'Fx Two'"))
check("...and the filed month's payment keeps no account", q("SELECT account_id FROM payments WHERE id = ?", (PID,))[0]["account_id"] is None)

# ---------- 2. reopened, it goes through ----------
r = c.post(f"{BASE}/api/months/close", headers=H, json={"entity_id": EID, "month": "2026-10", "closed": False})
check("October is reopened", r.status_code == 200, r.data[:300])
r = c.post(f"{BASE}/api/setup/accounts", headers=H, json=NEW)
check("the same save goes through once October is reopened", r.status_code == 200 and q("SELECT 1 FROM accounts WHERE label = 'Fx Two'"),
      (r.status_code, r.data[:400]))
check("...and the payment is set to Fx, as before", q("SELECT account_id FROM payments WHERE id = ?", (PID,))[0]["account_id"] == FX)
print("All filed pin account checks passed.")
