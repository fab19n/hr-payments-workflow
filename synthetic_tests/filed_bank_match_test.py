"""Bank matching leaves a filed month's payments alone (owner's decision, batch 7 A1), on made-up records only.

Matching a statement linked its lines to any payment of the statement's month or the month before, even one of a month
marked as filed, changing that payment's paid date (and an estimate's amount) though a person's own link is refused
there. Now, for a company kept in SQL Account:
1. A line whose only match is a payment of a filed month is not linked: the line stays to explain, the payment keeps
   its empty paid date and its estimate.
2. The review says why on that line: "Matches a payment in <Month YYYY>, which is filed. Reopen it to link."
3. A line matching a payment of an open month is linked as before, and says nothing of the kind.
4. Once the month is reopened, matching again links the line, and the review no longer says it.
5. A person linking by hand to the filed month's payment is still refused.
6. A company kept here (not in SQL Account) is matched as before: a person may still link there.
7. The page shows the review's sentence on the line.
8. A filed month's payment still competes for its line (review F1): October's consultant fee paid late, early in
   November, is not given to November's identical fee though November's month is open; November stays unpaid, the line
   says it matches October's payment, and once October is reopened the line goes to October.

Run: .venv\\Scripts\\python -m synthetic_tests.filed_bank_match_test
"""
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-filed-bank-match-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from synthetic_tests.appsource import app_source  # noqa: E402
from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "EXF", "name": "Example Filed Match Sdn Bhd", "uses_sql": True, "accounts": [{"label": "Ops", "bank": "Example Bank", "number": "000-771"}]},
    {"code": "EXH", "name": "Example Kept Here Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-772"}]},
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
EID = q("SELECT id FROM entities WHERE code = 'EXF'")[0]["id"]
KID = q("SELECT id FROM entities WHERE code = 'EXH'")[0]["id"]
AID = q("SELECT id FROM accounts WHERE entity_id = ?", (EID,))[0]["id"]
KAID = q("SELECT id FROM accounts WHERE entity_id = ?", (KID,))[0]["id"]

con = db.connect()
con.arm("user", "test: made-up payments and statements")


def pay(eid, acct, month, desc, amount, estimate=0):
    return con.execute("""INSERT INTO payments (entity_id, month, account_id, category, description, amount, amount_is_estimate,
                          due_date, direction, created_at) VALUES (?, ?, ?, 'other', ?, ?, ?, ?, 'out', ?)""",
                       (eid, month, acct, desc, amount, estimate, month + "-25", db.now())).lastrowid


def statement(acct, rows):
    sid = con.execute("INSERT INTO statements (account_id, month, opening, closing, imported_at, check_ok) VALUES (?, '2026-11', 5000, 0, ?, 1)",
                      (acct, db.now())).lastrowid
    for no, (desc, amt) in enumerate(rows, 1):
        con.execute("""INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, status)
                       VALUES (?, ?, '2026-11-03', ?, ?, 0, 'unmatched')""", (sid, no, desc, amt))
    return sid


P_FILED = pay(EID, AID, "2026-10", "Lorem utility bill", 432.10, estimate=1)
P_OPEN = pay(EID, AID, "2026-11", "Ipsum courier", 210)
P_FEE_OCT = pay(EID, AID, "2026-10", "Sit consultant fee", 3000)  # due 25 October: 9 days from the line
P_FEE_NOV = pay(EID, AID, "2026-11", "Sit consultant fee", 3000)  # due 25 November: 22 days from the line
K_FILED = pay(KID, KAID, "2026-10", "Dolor rent", 900)
for eid in (EID, KID):
    con.execute("INSERT INTO months (entity_id, month, generated_at, closed_at) VALUES (?, '2026-10', ?, ?)", (eid, db.now(), db.now()))
    con.execute("INSERT INTO months (entity_id, month, generated_at) VALUES (?, '2026-11', ?)", (eid, db.now()))
SID = statement(AID, [("LOREM UTILITY", -450.00), ("IPSUM COURIER", -210.00), ("SIT CONSULTANT", -3000.00)])
KSID = statement(KAID, [("DOLOR RENT", -900.00)])
con.commit()
con.close()
LID = {r["line_no"]: r["id"] for r in q("SELECT id, line_no FROM statement_lines WHERE statement_id = ?", (SID,))}


def rematch(eid):
    r = c.post(f"{BASE}/api/statements/rematch", headers=H, json={"entity_id": eid})
    assert r.status_code == 200, r.data[:400]
    return r.get_json()


def review(eid, sid):
    r = c.get(f"{BASE}/api/recon/review?entity_id={eid}&statement_id={sid}", headers=H)
    assert r.status_code == 200, r.data[:400]
    return {l["id"]: l for l in r.get_json()["lines"]}


# ---------- 1. a line only a filed month's payment matches stays open ----------
rematch(EID)
line = lambda lid: q("SELECT payment_id, status FROM statement_lines WHERE id = ?", (lid,))[0]
check("the line matching only the filed month's payment is not linked", line(LID[1]) == {"payment_id": None, "status": "unmatched"}, line(LID[1]))
p = q("SELECT paid_date, amount, amount_is_estimate FROM payments WHERE id = ?", (P_FILED,))[0]
check("the filed month's payment keeps its empty paid date and its estimate", p == {"paid_date": None, "amount": 432.10, "amount_is_estimate": 1}, p)

# ---------- 2. and 3. the review ----------
rv = review(EID, SID)
WORDS = "Matches a payment in October 2026, which is filed. Reopen it to link."
check("the review says why on the line", rv[LID[1]]["filed_match"] == WORDS, rv[LID[1]])
check("the line of the open month's payment is linked as before", line(LID[2])["payment_id"] == P_OPEN, line(LID[2]))
check("...and says nothing of a filed month", rv[LID[2]]["filed_match"] is None, rv[LID[2]])

# ---------- 8. a filed month's payment still competes for its line ----------
check("October's late fee line is not given to November's identical fee", line(LID[3]) == {"payment_id": None, "status": "unmatched"}, line(LID[3]))
nov = q("SELECT paid_date, paid_source FROM payments WHERE id = ?", (P_FEE_NOV,))[0]
check("...so November's fee stays unpaid", nov == {"paid_date": None, "paid_source": None}, nov)
check("...and the review says the line matches October's payment", rv[LID[3]]["filed_match"] == WORDS, rv[LID[3]])

# ---------- 5. a person's link is still refused ----------
r = c.post(f"{BASE}/api/statement-lines/{LID[1]}", headers=H, json={"payment_id": P_FILED})
check("linking it by hand is still refused", r.status_code in (400, 409) and "filed" in (r.get_json() or {}).get("error", ""), r.data[:400])
check("...and nothing changed", line(LID[1])["payment_id"] is None)

# ---------- 4. reopened, it is linked ----------
s = c.post(f"{BASE}/api/months/close", headers=H, json={"entity_id": EID, "month": "2026-10", "closed": False})
check("the month is reopened", s.status_code == 200 and not db.closed_at(db.connect(), EID, "2026-10"), s.data[:300])
rematch(EID)
check("matching again links the line", line(LID[1])["payment_id"] == P_FILED, line(LID[1]))
check("...and the review no longer says it", review(EID, SID)[LID[1]]["filed_match"] is None)
check("the late fee line goes to October's fee once October is reopened", line(LID[3])["payment_id"] == P_FEE_OCT, line(LID[3]))

# ---------- 6. a company kept here ----------
rematch(KID)
k = q("SELECT payment_id FROM statement_lines WHERE statement_id = ?", (KSID,))[0]
check("a company kept here still has its filed month's payment matched (a person may link it there)", k["payment_id"] == K_FILED, k)

# ---------- 7. the page ----------
JS = app_source()
check("the review's line shows the sentence", "l.filed_match ? `<div class=\"note bk-filed\">${esc(l.filed_match)}</div>`" in JS)
print("All filed bank matching checks passed.")
