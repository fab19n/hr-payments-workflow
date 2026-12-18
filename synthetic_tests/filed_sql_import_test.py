r"""An SQL import and Create payments leave a filed month's payments alone (owner's decision, batch 7 A2 and A3), on
made-up records only.

An SQL import linked a voucher to a payment of a month marked as filed (one its preview picked), giving that payment
SQL's paid date, its SQL number and SQL's amount, though a person's own link is refused there. Now, for a company kept in
SQL Account:
1. The import keeps SQL's entries in full (the voucher is imported, listed as not linked); the filed month's payment
   keeps its paid date, SQL number and estimate.
2. The import's result says, per month: "1 payment in filed October 2026 not linked: reopen the month, then link it with
   Link on the SQL page", and the activity log names the entry. A voucher for an open month's payment is linked as before.
3. Create payments for all skips a filed month: a voucher whose number is typed on a filed month's payment isn't linked,
   one that would make a new payment in a filed month makes none, and the reply says "2 SQL entries in filed October
   2026 not added or linked: reopen the month, then Create payments again"; an open month's voucher is still made.
4. Once the month is reopened, Create payments again links and adds them.
5. The page shows these sentences after the import and after Create payments.

Run: .venv\Scripts\python -m synthetic_tests.filed_sql_import_test
"""
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-filed-sql-import-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_source  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"

(tmp / "seed.json").write_text(json.dumps({"entities": [{"code": "EXQ", "name": "Example Quill Sdn Bhd",
    "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-655"}]}]}), encoding="utf-8")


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
EID = q("SELECT id FROM entities WHERE code = 'EXQ'")[0]["id"]


def call(method, path, **kw):
    r = getattr(c, method)(BASE + path, headers=H, **kw)
    assert r.status_code == 200, (path, r.status_code, r.data[:400])
    return r.get_json()


def pay(desc, amount, due, **kw):
    return call("post", "/api/payments", json={"entity_id": EID, "month": due[:7], "description": desc, "amount": amount,
                                               "due_date": due, "category": "other", **kw})["id"]


def packet(rows):
    out = ['<?xml version="1.0" standalone="yes"?><DATAPACKET Version="2.0"><METADATA><FIELDS/><PARAMS/></METADATA><ROWDATA>']
    for key, no, d, desc, amt in rows:
        out.append(f'<ROW DOCKEY="{key}" DOCNO="{no}" DOCTYPE="PV" DOCDATE="{d}" DESCRIPTION="{desc}" DOCAMT="{amt:.2f}" '
                   f'CANCELLED="FALSE" DR="0.00" CR="{amt:.2f}"/>')
    return "".join(out) + "</ROWDATA></DATAPACKET>"


def close(month, closed=True):
    call("post", "/api/months/close", json={"entity_id": EID, "month": month, "closed": closed})


for m in ("2026-10", "2026-11"):
    call("post", "/api/months/open", json={"entity_id": EID, "month": m})
P_OCT = pay("Example Lorem utility", 300, "2026-10-20")
P_NOV = pay("Example Ipsum courier", 80, "2026-11-10")
P_TYPED = pay("Example Dolor rent", 1500, "2026-10-05")
con = db.connect()
con.arm("user", "test: an estimate, and an SQL number typed in")
con.execute("UPDATE payments SET amount_is_estimate = 1 WHERE id = ?", (P_OCT,))
con.execute("UPDATE payments SET sql_ref = 'PV2610-020' WHERE id = ?", (P_TYPED,))
con.commit()
con.close()
close("2026-10")

# ---------- 1. and 2. the import ----------
pre = call("post", "/api/sql/preview", json={"entity_id": EID, "text": packet([
    ("401", "PV2610-010", "20261021", "EXAMPLE LOREM UTILITY", 312.40),
    ("402", "PV2611-001", "20261110", "EXAMPLE IPSUM COURIER", 80)])})
recs = {r["doc_no"]: r for r in pre["records"]}
links = {str(recs["PV2610-010"]["row"]): P_OCT, str(recs["PV2611-001"]["row"]): P_NOV}
res = call("post", "/api/sql/apply", json={"token": pre["token"], "header_row": pre["header_row"], "mapping": pre["mapping"], "links": links})
e = {r["doc_no"]: r for r in q("SELECT doc_no, payment_id, status FROM sql_entries")}
check("SQL's entries are imported in full", res["added"] == 2 and set(e) == {"PV2610-010", "PV2611-001"}, (res, e))
check("the filed month's voucher is imported not linked", e["PV2610-010"]["payment_id"] is None and e["PV2610-010"]["status"] == "unlinked", e)
p = q("SELECT paid_date, sql_ref, amount, amount_is_estimate FROM payments WHERE id = ?", (P_OCT,))[0]
check("the filed month's payment keeps its paid date, SQL number and estimate",
      p == {"paid_date": None, "sql_ref": None, "amount": 300, "amount_is_estimate": 1}, p)
check("the open month's voucher is linked as before", e["PV2611-001"]["payment_id"] == P_NOV and res["linked"] == 1, (e, res))
check("the result says it per month",
      res.get("filed") == [{"month": "2026-10", "count": 1, "text": "1 payment in filed October 2026 not linked: reopen the month, then link it with Link on the SQL page"}],
      res.get("filed"))
check("the activity log names the entry", any("PV2610-010 not linked: October 2026 is filed for EXQ" in r["action"]
                                              for r in q("SELECT what AS action FROM activity")))

# ---------- 3. Create payments for all ----------
pre = call("post", "/api/sql/preview", json={"entity_id": EID, "text": packet([
    ("403", "PV2610-020", "20261005", "EXAMPLE DOLOR RENT", 1500),
    ("404", "PV2610-030", "20261012", "EXAMPLE SIT AMET STATIONERY", 42.5),
    ("405", "PV2611-030", "20261112", "EXAMPLE CONSECTETUR TAXI", 18)])})
call("post", "/api/sql/apply", json={"token": pre["token"], "header_row": pre["header_row"], "mapping": pre["mapping"], "links": {}})
n0 = q("SELECT COUNT(*) AS n FROM payments")[0]["n"]
r = call("post", "/api/sql/entries/create-all", json={"entity_id": EID})
e = {x["doc_no"]: x for x in q("SELECT doc_no, payment_id, status FROM sql_entries")}
check("a voucher typed on a filed month's payment is not linked", e["PV2610-020"]["payment_id"] is None, e)
check("...nor is a filed month's payment made for a new one", e["PV2610-030"]["payment_id"] is None, e)
check("...nor the earlier voucher of the filed month", e["PV2610-010"]["payment_id"] is None, e)
check("an open month's voucher still makes its payment", e["PV2611-030"]["payment_id"] and r["created"] == 1
      and q("SELECT COUNT(*) AS n FROM payments")[0]["n"] == n0 + 1, (e, r))
check("the reply names the filed month",
      r.get("filed") == [{"month": "2026-10", "count": 3, "text": "3 SQL entries in filed October 2026 not added or linked: reopen the month, then Create payments again"}],
      r.get("filed"))
check("...and holds nothing else back for it", not r.get("held"), r.get("held"))
p = q("SELECT paid_date, amount, amount_is_estimate FROM payments WHERE id = ?", (P_OCT,))[0]
check("the filed month's payment is still as filed", p == {"paid_date": None, "amount": 300, "amount_is_estimate": 1}, p)

# ---------- 4. reopened ----------
close("2026-10", False)
r = call("post", "/api/sql/entries/create-all", json={"entity_id": EID})
e = {x["doc_no"]: x for x in q("SELECT doc_no, payment_id FROM sql_entries")}
check("once reopened, Create payments links and adds them", e["PV2610-020"]["payment_id"] == P_TYPED and e["PV2610-010"]["payment_id"] == P_OCT
      and e["PV2610-030"]["payment_id"] and not r.get("filed"), (e, r))

# ---------- 5. the page ----------
JS = app_source()
check("the page says what was left in filed months, after an import and after Create payments",
      "const filedNotes = filed => (filed || []).map(f => `. ${f.text}`).join(\"\");" in JS
      and "${heldNote(res.held)}${filedNotes(res.filed)}" in JS and "${heldNote(r.held)}${filedNotes(r.filed)}" in JS)
print("All filed SQL import checks passed.")
