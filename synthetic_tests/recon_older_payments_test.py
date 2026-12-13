"""Bank lines linked to older unpaid payments (review R8), on made-up records only.

The bank review and its Explain dialog offered only the payments of the statement's month and the month before, so a
bill paid late or a cheque presented months later couldn't be found. Now:
1. The review also lists the account's older payments the bank hasn't covered yet, marked earlier, after the others:
   unpaid ones, a cheque SQL's voucher or a typed date marked paid when it was written (review R8 follow-up), and a bill
   paid in part by an earlier bank line; one covered by its bank lines, one of another account, one of a filed month and
   the month's own are not marked earlier; none of the older ones is suggested.
2. The page's linkList puts them after the payments of the month (in their own group), even with the line's exact
   amount; the dropdown and the dialog head them "Earlier months, not yet through the bank".
3. Linking the line to the older payment works and marks it paid; one of a filed month is refused and nothing changes
   (it is never offered: the review leaves filed months and months before tracking out).

Run: .venv\\Scripts\\python -m synthetic_tests.recon_older_payments_test
"""
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-recon-older-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from synthetic_tests.appsource import app_source  # noqa: E402
from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "EXL", "name": "Example Later Sdn Bhd", "uses_sql": True, "accounts": [
        {"label": "Ops", "bank": "Example Bank", "number": "000-987"}, {"label": "Other", "bank": "Example Bank", "number": "000-988"}]},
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
EID = q("SELECT id FROM entities WHERE code = 'EXL'")[0]["id"]
AID, OTHER = [r["id"] for r in q("SELECT id FROM accounts WHERE entity_id = ? ORDER BY id", (EID,))]

con = db.connect()
con.arm("user", "test: made-up payments and a statement")


def pay(month, desc, amount, account=AID, paid=None, source=None):
    return con.execute("""INSERT INTO payments (entity_id, month, account_id, category, description, amount, due_date, paid_date,
                          paid_source, direction, created_at) VALUES (?, ?, ?, 'other', ?, ?, ?, ?, ?, 'out', ?)""",
                       (EID, month, account, desc, amount, month + "-15", paid, source, db.now())).lastrowid


P_JUL = pay("2026-07", "Lorem supplies bill", 432.10)
P_JUN = pay("2026-06", "Ipsum filed bill", 432.10)
P_PAID = pay("2026-05", "Dolor old paid bill", 432.10, paid="2026-05-20")
P_ELSE = pay("2026-07", "Sit amet other account", 432.10, account=OTHER)
P_SEP = pay("2026-09", "Consectetur fee", 50)
P_OCT = pay("2026-10", "Adipiscing hire", 75)
P_CHQ = pay("2026-08", "Elit cheque written", 310, paid="2026-08-05", source="sql")  # SQL's voucher marked it paid
P_PART = pay("2026-07", "Sed part paid bill", 1000)  # RM 400 of it linked to a July line below
P_FULL = pay("2026-07", "Tempor bill paid in full", 200)  # covered by a July line below
con.execute("INSERT INTO months (entity_id, month, generated_at) VALUES (?, '2026-07', ?)", (EID, db.now()))
jul = con.execute("INSERT INTO statements (account_id, month, opening, closing, imported_at, check_ok) VALUES (?, '2026-07', 5000, 4400, ?, 1)",
                  (AID, db.now())).lastrowid
for no, desc, amt, bal in ((1, "SED PART", -400, 4600), (2, "TEMPOR BILL", -200, 4400)):
    con.execute("""INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, status)
                   VALUES (?, ?, '2026-07-20', ?, ?, ?, 'unmatched')""", (jul, no, desc, amt, bal))
con.execute("INSERT INTO months (entity_id, month, generated_at, closed_at) VALUES (?, '2026-06', ?, ?)", (EID, db.now(), db.now()))
sid = con.execute("INSERT INTO statements (account_id, month, opening, closing, imported_at, check_ok) VALUES (?, '2026-10', 1000, 135.80, ?, 1)",
                  (AID, db.now())).lastrowid
for no, desc, amt, bal in ((1, "LOREM SUPPLIES BILL", -432.10, 567.90), (2, "IPSUM FILED BILL", -432.10, 135.80)):
    con.execute("""INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, status)
                   VALUES (?, ?, '2026-10-12', ?, ?, ?, 'unmatched')""", (sid, no, desc, amt, bal))
con.commit()
con.close()
LID = {r["line_no"]: r["id"] for r in q("SELECT id, line_no FROM statement_lines WHERE statement_id = ?", (sid,))}
JUL_LID = {r["line_no"]: r["id"] for r in q("SELECT id, line_no FROM statement_lines WHERE statement_id = ?", (jul,))}
for no, pid in ((1, P_PART), (2, P_FULL)):
    r = c.post(f"{BASE}/api/statement-lines/{JUL_LID[no]}", headers=H, json={"payment_id": pid})
    assert r.status_code == 200, r.data[:400]
assert q("SELECT paid_date FROM payments WHERE id = ?", (P_PART,))[0]["paid_date"], "the part-paid bill has a paid date from its line"


def review():
    r = c.get(f"{BASE}/api/recon/review?entity_id={EID}&statement_id={sid}", headers=H)
    assert r.status_code == 200, r.data[:400]
    return r.get_json()


# ---------- 1. the review lists the older unpaid payments ----------
d = review()
by = {p["id"]: p for p in d["payments"]}
EARLIER = [P_CHQ, P_JUL, P_PART, P_PAID]  # newest month first
check("the older unpaid payments of the account are listed", P_JUL in by, sorted(by))
check("a cheque SQL's voucher marked paid, not yet presented, is listed too", P_CHQ in by, sorted(by))
check("...and one with a typed paid date and no bank line", P_PAID in by and by[P_PAID]["typed_date"] == "2026-05-20", by.get(P_PAID))
check("...and a bill an earlier bank line paid in part", P_PART in by and by[P_PART]["linked"] == 400, by.get(P_PART))
check("they are marked as from earlier months", all(by[i].get("earlier") is True for i in EARLIER), [by[i] for i in EARLIER])
check("SQL's paid date is not shown as typed", by[P_CHQ]["typed_date"] is None, by[P_CHQ])
check("a payment its bank lines cover is not listed", P_FULL not in by, sorted(by))
check("a payment of a filed month is not listed (it could never be linked)", P_JUN not in by, sorted(by))
check("the month's and the month before's payments are not marked", not by[P_SEP].get("earlier") and not by[P_OCT].get("earlier"),
      (by[P_SEP], by[P_OCT]))
check("an older payment of another account is not listed", P_ELSE not in by, sorted(by))
check("the older ones come after the others, newest month first", [p["id"] for p in d["payments"]][-4:] == EARLIER,
      [p["id"] for p in d["payments"]])
sugg = {s["payment_id"] for l in d["lines"] for s in l["suggestions"]}
check("none of the older ones is suggested (never chosen by itself)", not (sugg & set(EARLIER)), sugg)

# ---------- 2. the page's lists ----------
APP_JS = app_source()
LT_BLOCK = re.search(r"// LT-BEGIN.*?// LT-END", APP_JS, re.S).group(0)
line = next(l for l in d["lines"] if l["id"] == LID[1])
f = tmp / "page.js"
f.write_text(f"""{LT_BLOCK}
const rows = LT.linkList({json.dumps(line)}, {json.dumps(d["payments"])}, "", false);
const found = LT.linkList({json.dumps(line)}, {json.dumps(d["payments"])}, "lorem", false);
console.log(JSON.stringify({{ ids: rows.map(r => r.p.id), found: found.map(r => r.p.id) }}));
""", encoding="utf-8")
out = subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8")
check("the page's code runs in Node", out.returncode == 0, out.stderr[-800:])
got = json.loads(out.stdout)
check("the Explain dialog lists the month's payments first, then the older ones, though their amount is the line's",
      set(got["ids"][:2]) == {P_SEP, P_OCT} and set(got["ids"][2:]) == set(EARLIER), got)
check("a search finds the older payment by its words", got["found"] == [P_JUL], got)
check("the review's dropdown has a group for them", 'optgroup label="Earlier months, not yet through the bank"' in APP_JS)
check("the dialog heads them the same way", "ex-older" in APP_JS and APP_JS.count("Earlier months, not yet through the bank") >= 2)

# ---------- 3. linking ----------
r = c.post(f"{BASE}/api/statement-lines/{LID[1]}", headers=H, json={"payment_id": P_JUL})
check("the line is linked to the older payment", r.status_code == 200, r.data[:400])
p = q("SELECT paid_date, paid_source FROM payments WHERE id = ?", (P_JUL,))[0]
check("and the payment is paid on the bank's date", p == {"paid_date": "2026-10-12", "paid_source": "bank"}, p)
check("the line is matched to it", q("SELECT payment_id FROM statement_lines WHERE id = ?", (LID[1],))[0]["payment_id"] == P_JUL)
r = c.post(f"{BASE}/api/statement-lines/{LID[2]}", headers=H, json={"payment_id": P_JUN})
check("linking a payment of a filed month is refused", r.status_code == 400 and "filed" in (r.get_json() or {}).get("error", ""), r.data[:400])
check("and nothing changed", q("SELECT payment_id FROM statement_lines WHERE id = ?", (LID[2],))[0]["payment_id"] is None
      and q("SELECT paid_date FROM payments WHERE id = ?", (P_JUN,))[0]["paid_date"] is None)
d = review()
check("once its bank line is linked, the older payment is no longer offered as earlier", all(p["id"] != P_JUL or not p.get("earlier") for p in d["payments"]),
      [p for p in d["payments"] if p["id"] == P_JUL])
con = db.connect()
con.arm("user", "test: tracking starts in June")
con.execute("UPDATE entities SET first_month = '2026-06' WHERE id = ?", (EID,))
con.commit()
con.close()
by = {p["id"]: p for p in review()["payments"]}
check("a payment of a month before tracking is not listed (it could never be linked)", P_PAID not in by and P_CHQ in by, sorted(by))
print("All checks passed.")
