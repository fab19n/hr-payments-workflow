"""Search (slice 10, hrp/search.py and GET /api/search), on made-up records only.

Three made-up companies: one Kept in SQL Account, one Kept here and one stopped. Each record kind the palette searches is
put in, with fields that must be found and fields that must never be (notes, account numbers, tax and registration
numbers, bank details, a recurring payment's amount). Checks:
  - each kind is found by each of its fields, and never by the fields left out;
  - every word must match; an amount is found as 1163.2, 1163.20 and 1,163.20; % _ and \\ are taken literally;
  - the company and month scope: SQL entries by their own month or their payment's, Setup and Recurring in every month,
    global Setup kinds and customers of every company in every company, SQL documents only for companies Kept in SQL
    Account, a stopped company's records left out but its own Setup record found (Stopped);
  - replaced SQL entries, removed, replaced and ownerless documents, and payslips, payroll summaries and statements are
    not found;
  - ranking: an exact code first, then a title that starts with the words, ...; stopped and ignored rows last;
  - at most 12 rows per kind, with found and more at 205 matches;
  - a pay or zakat payment, and a bank line or SQL entry linked to one, shows no amount and is not found by an amount;
    a pay payment's documents are never found;
  - each row's go (a payment, a checklist item, a bank month to explain, SQL import, another company's Setup record);
  - the GET writes nothing (records.db unchanged to the byte, no trail entry), and the console line leaves the query out;
  - under 500 ms with 20,000 payments and 20,000 bank lines.

Run: .venv\\Scripts\\python -m synthetic_tests.search_test
"""
import hashlib
import io
import json
import logging
import os
import sqlite3
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-search-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QAS", "name": "Quillon Ash Sdn Bhd", "accounts": [{"label": "Quillon current", "bank": "Sample Bank", "number": "000-555-9876"}]},
    {"code": "TFN", "name": "Tarrow Fen Ltd", "uses_sql": False, "accounts": [{"label": "Tarrow main", "bank": "Other Sample Bank", "number": "111-222-3434"}]},
    {"code": "VCR", "name": "Velmont Cray Sdn Bhd", "accounts": [{"label": "Velmont main", "bank": "Sample Bank", "number": "222-333-1212"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900])


db.init()
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def write(*statements):
    con = db.connect()
    con.arm("user", "test: made-up records")
    out = [con.execute(sql, args).lastrowid for sql, args in statements]
    con.commit()
    con.disarm()
    con.close()
    return out


def one(sql, args=()):
    return write((sql, args))[0]


def q(sql, args=()):
    r = sqlite3.connect(config.DB_PATH)
    r.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in r.execute(sql, args)]
    finally:
        r.close()


meta = c.get(BASE + "/api/meta", headers=H).get_json()
IDS = {e["code"]: e["id"] for e in meta["entities"]}
ACCT = {e["code"]: e["accounts"][0]["id"] for e in meta["entities"]}
QAS, TFN, VCR = IDS["QAS"], IDS["TFN"], IDS["VCR"]
M, P = "2026-10", "2026-09"
TODAY = date.today().isoformat()
NOW = db.now()


def pay(eid, month, desc, amount, category="other", **kw):
    cols = {"entity_id": eid, "month": month, "category": category, "description": desc, "amount": amount, "due_date": kw.pop("due", f"{month}-20"),
            "created_at": NOW, "account_id": ACCT[[k for k, v in IDS.items() if v == eid][0]], **kw}
    return one(f"INSERT INTO payments ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))


# ---- the records ----
payee_rent = one("""INSERT INTO payees (entity_id, account_id, name, category, desc_template, amount, month_offset, due_day, bank_details, reference)
                    VALUES (?, ?, 'Glasshouse Lane rental', 'other', 'Rent of the lane unit {M}', 3333.33, 1, 5, 'BANKDETAILSXQ', 'REFNOXQ')""", (QAS, ACCT["QAS"]))
payee_stop = one("""INSERT INTO payees (entity_id, account_id, name, category, desc_template, amount, active) VALUES (?, ?, 'Glasshouse cleaning', 'other', 'Cleaning {M}', 10, 0)""", (QAS, ACCT["QAS"]))
bill = pay(QAS, M, "Electricity bill Oct", 1163.2, sql_ref="PV2610-007", bank_ref="BREF77", einvoice_ref="EINV-55", notes="NOTEWORDXQ 880101-14-5566")
bill_prev = pay(QAS, P, "Electricity bill Sep", 1097.4, sql_ref="PV2609-025")
salary = pay(QAS, M, "Salary Oct - Pelham Quist", 5123.45, "salary")
zakat = pay(QAS, M, "Zakat Oct for staff", 128.08, "other")
consult = pay(QAS, M, "Consultant fee Brightwater", 3200.0, "other", payee_id=payee_rent)
tfn_bill = pay(TFN, M, "Tarrow water bill", 77.7)
vcr_bill = pay(VCR, M, "Velmont stopped bill", 55.5)
pct = pay(QAS, M, "Discount 50% off_promo back\\slash", 12.0)
pct2 = pay(QAS, M, "Discount 50 percent offXpromo", 13.0)
no_amount = pay(QAS, M, "Tentative gazebo repair", None)  # an amount not known yet (payments.amount may be NULL)
accented = pay(QAS, M, "Café Zürich ÄÖ lunch", 41.5)

stmt = one("INSERT INTO statements (account_id, month, imported_at, check_ok) VALUES (?, ?, ?, 1)", (ACCT["QAS"], M, NOW))
line_free = one("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance) VALUES (?, 1, ?, 'IBG DR WEB HOSTING 291026', -389.0, 1000)", (stmt, f"{M}-29"))
line_sal = one("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, payment_id, status) VALUES (?, 2, ?, 'IBG DR PAYROLL TRANSFER', -5123.45, 900, ?, 'matched')", (stmt, f"{M}-25", salary))
line_bill = one("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, payment_id, status) VALUES (?, 3, ?, 'JOMPAY ELECTRIC', -1163.2, 800, ?, 'matched')", (stmt, f"{M}-21", bill))
assert {(x["line_id"], x["payment_id"]) for x in q("SELECT line_id, payment_id FROM statement_line_payments")} >= {(line_sal, salary), (line_bill, bill)}
stmt_v = one("INSERT INTO statements (account_id, month, imported_at, check_ok) VALUES (?, ?, ?, 1)", (ACCT["VCR"], M, NOW))
one("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance) VALUES (?, 1, ?, 'VELMONT HOSTING LINE', -40, 1)", (stmt_v, f"{M}-02"))

imp = one("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'listing.xlsx', ?, 5, 2)", (QAS, NOW))
imp_t = one("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'listing.xlsx', ?, 1, 0)", (TFN, NOW))


def sqle(eid, imp_id, doc_no, doc_date, desc, amount, **kw):
    cols = {"import_id": imp_id, "entity_id": eid, "doc_no": doc_no, "doc_date": doc_date, "description": desc, "amount": amount, **kw}
    return one(f"INSERT INTO sql_entries ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))


s_bill = sqle(QAS, imp, "PV2610-007", f"{M}-21", "Electricity bill Oct", 1163.2, payment_id=bill, status="linked", payee="Power Board", cheque_no="CHQ7788")
s_sal = sqle(QAS, imp, "PV2610-020", f"{M}-25", "Payroll October", 5123.45, payment_id=salary, status="linked")
s_late = sqle(QAS, imp, "PV2611-002", "2026-11-03", "Late voucher for consultant", 3200.0, payment_id=consult, status="linked")
s_free = sqle(QAS, imp, "PV2610-031", f"{M}-30", "Printer toner", 245.0, code="400-100")
s_ign = sqle(QAS, imp, "PV2610-032", f"{M}-30", "Printer toner duplicate", 246.0, status="ignored")
s_gone = sqle(QAS, imp, "PV2610-033", f"{M}-30", "Printer toner deleted", 247.0, deleted_in_sql=NOW)
s_super = sqle(QAS, imp, "PV2610-034", f"{M}-30", "Printer toner replaced", 248.0, status="superseded", superseded_by=s_free, superseded_at=NOW)
s_tfn = sqle(TFN, imp_t, "PV2610-099", f"{M}-10", "Printer toner here", 249.0)

task = one("INSERT INTO tasks (entity_id, month, code, title, detail, due_date, note) VALUES (?, ?, 'xq1', 'Submit Borang Q', 'the yearly return form', ?, 'TASKNOTEXQ')", (QAS, M, f"{M}-15"))


def doc(eid, month, name, dtype="invoice", **kw):
    cols = {"entity_id": eid, "month": month, "doc_type": dtype, "original_name": name, "stored_path": "x/" + name, "sha256": "0" * 64,
            "size": 1, "uploaded_at": NOW, **kw}
    return one(f"INSERT INTO documents ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))


d_bill = doc(QAS, M, "Bank slip electricity quarry.pdf", "bank", payment_id=bill)
d_task = doc(QAS, M, "Borang quarry form.pdf", "other", task_id=task)
d_sal = doc(QAS, M, "salary transfer quarry.pdf", "bank", payment_id=salary)
d_slip = doc(QAS, M, "payslip quarry.pdf", "payslip", payment_id=consult)
d_roll = doc(QAS, M, "payroll quarry.pdf", "payroll", payment_id=consult)
d_stmt = doc(QAS, M, "statement quarry.pdf", "statement", statement_id=stmt)
d_gone = doc(QAS, M, "removed quarry.pdf", "invoice", payment_id=consult, removed_at=NOW)
d_new = doc(QAS, M, "replacement quarry.pdf", "invoice", payment_id=consult)
d_old = doc(QAS, M, "first quarry.pdf", "invoice", payment_id=consult, replaced_by=d_new)
d_alone = doc(QAS, M, "ownerless quarry.pdf", "invoice")

party = one("INSERT INTO parties (entity_id, kind, name, sql_code, tin, brn) VALUES (NULL, 'supplier', 'Hollowmere Supplies', '400-H001', 'TIN998877', 'BRN554433')")
party_tfn = one("INSERT INTO parties (entity_id, kind, name) VALUES (?, 'customer', 'Hollowmere Buyer')", (TFN,))
gl = one("INSERT INTO gl_accounts (entity_id, code, name) VALUES (?, '900-400', 'Utilities')", (QAS,))
gl_t = one("INSERT INTO gl_accounts (entity_id, code, name) VALUES (?, '900-401', 'Utilities here')", (TFN,))
write(("UPDATE entities SET active = 0 WHERE id = ?", (VCR,)))


def s(qs, entity="all", month="all", expect=200):
    r = c.get(BASE + "/api/search", query_string={"q": qs, "entity_id": entity, "month": month}, headers=H)
    assert r.status_code == expect, (qs, r.status_code, r.data[:300])
    return r.get_json()


def ids(res, kind):
    return [r["id"] for g in res["groups"] if g["kind"] == kind for r in g["rows"]]


def rows(res, kind):
    return [r for g in res["groups"] if g["kind"] == kind for r in g["rows"]]


def group(res, kind):
    return next((g for g in res["groups"] if g["kind"] == kind), None)


# ---- payments ----
for word, why in (("electricity", "the description"), ("PV2610-007", "the PV no."), ("BREF77", "the bank reference"), ("EINV-55", "the e-Invoice reference"),
                  ("1163.2", "the amount as 1163.2"), ("1163.20", "the amount as 1163.20"), ("1,163.20", "the amount as 1,163.20")):
    check(f"a payment is found by {why}", bill in ids(s(word), "payment"), ids(s(word), "payment"))
check("a payment is found by its payee's name", consult in ids(s("glasshouse lane"), "payment"))
check("a payment is found by its type's label", salary in ids(s("salary"), "payment"))
check("a payment's notes are never searched (no word of them, no IC-like number)", not ids(s("NOTEWORDXQ"), "payment") and not ids(s("880101-14-5566"), "payment"))
check("every word must match", bill in ids(s("electricity oct"), "payment") and not ids(s("electricity zzz"), "payment"))
check("% and _ are taken literally", ids(s("50%"), "payment") == [pct] and ids(s("off_promo"), "payment") == [pct], [ids(s("50%"), "payment"), ids(s("off_promo"), "payment")])
check("\\ is taken literally", ids(s("back\\slash"), "payment") == [pct], ids(s("back\\slash"), "payment"))
b = rows(s("electricity bill oct"), "payment")[0]
check("a payment row: its description, amount and PV no., company, month, and its go opens the register's payment dialog",
      b["title"] == "Electricity bill Oct" and b["sub"] == "RM 1,163.20 · PV2610-007" and b["entity"] == "QAS" and b["month"] == M and not b["private"]
      and b["go"] == {"view": "entity", "entity_id": QAS, "month": M, "payment_id": bill}, b)

# a payment with no amount has none to match: printf('%.2f', NULL) reads 0.00, which made '0', '00' and '0.00' find it
check("a payment with no amount yet is found by its words", no_amount in ids(s("gazebo", QAS, M), "payment"), ids(s("gazebo", QAS, M), "payment"))
check("...and never by '0', '00' or '0.00' (it has no figure)", all(no_amount not in ids(s(w, QAS, M), "payment") for w in ("0", "00", "0.00", "0.0")),
      {w: ids(s(w, QAS, M), "payment") for w in ("0", "00", "0.00")})
check("...while a payment with a figure holding those digits still is", bill in ids(s("0.00", QAS, M), "payment") or consult in ids(s("0.00", QAS, M), "payment"))
# case is ignored for every letter: SQLite's LIKE folds ASCII only, the Python that ranks folds all
for word in ("café", "CAFÉ", "Café", "zÜrich", "ZüRICH", "ä", "Ä", "äö", "ÄÖ LUNCH", "cafÉ zürich"):
    check(f"a payment named with accented letters is found by '{word}' in any case", accented in ids(s(word, QAS, M), "payment"), ids(s(word, QAS, M), "payment"))
check("...and not by a word that is not in it", accented not in ids(s("café zurich", QAS, M), "payment"))
check("an exact code is matched in any case too (it ranks first)", ids(s("pv2610-007", QAS, M), "payment")[:1] == [bill] and ids(s("bref77", QAS, M), "payment")[:1] == [bill])

# ---- privacy: pay and zakat ----
sal = rows(s("Pelham Quist"), "payment")
check("a pay payment is found by its words, marked private, with no amount (its type instead)", [r["id"] for r in sal] == [salary] and sal[0]["private"]
      and "5,123" not in json.dumps(sal) and "5123" not in json.dumps(sal) and sal[0]["sub"] == "Salary", sal)
check("a pay payment is never found by its amount, in any spelling", all(salary not in ids(s(w), "payment") for w in ("5123.45", "5,123.45", "5123")))
check("nor by an amount word beside a word that matches it", salary not in ids(s("salary 5123.45"), "payment"))
z = rows(s("zakat"), "payment")
check("a zakat payment is found by its words, with no amount", [r["id"] for r in z] == [zakat] and z[0]["private"] and "128" not in json.dumps(z), z)
check("a zakat payment is never found by its amount", zakat not in ids(s("128.08"), "payment"))
check("a bank line linked to a pay payment shows no amount and is not found by it", line_sal in ids(s("payroll transfer"), "bank_line")
      and "5,123" not in json.dumps(rows(s("payroll transfer"), "bank_line")) and line_sal not in ids(s("5123.45"), "bank_line"))
check("an SQL entry linked to a pay payment shows no amount and is not found by it", s_sal in ids(s("PV2610-020"), "sql")
      and "5,123" not in json.dumps(rows(s("PV2610-020"), "sql")) and s_sal not in ids(s("5123.45"), "sql"))
check("a document of a pay payment is never found by its file name", d_sal not in ids(s("salary transfer quarry"), "document"))
everything = json.dumps([s(w) for w in ("quist", "salary", "payroll", "zakat", "pv2610", "quarry", "oct")])
check("no answer anywhere holds a pay or zakat amount", not any(x in everything for x in ("5,123.45", "5123.45", "128.08")))

# ---- bank lines ----
lf = rows(s("web hosting"), "bank_line")
check("a bank line is found by its description, with the account, date and amount; to explain opens the bank's lines to explain",
      [r["id"] for r in lf] == [line_free] and lf[0]["sub"] == "Quillon current · 29 Oct · RM 389.00" and lf[0]["chip"] == "To explain"
      and lf[0]["go"] == {"view": "bank", "entity_id": QAS, "month": M, "account_id": ACCT["QAS"], "filter": "to_explain"}, lf)
check("a bank line is found by its amount, its date and its account's label", line_free in ids(s("389.00"), "bank_line") and line_free in ids(s(f"{M}-29"), "bank_line")
      and line_free in ids(s("quillon current hosting"), "bank_line"))
check("a linked line says Linked and opens its month without the filter", rows(s("jompay"), "bank_line")[0]["chip"] == "Linked" and "filter" not in rows(s("jompay"), "bank_line")[0]["go"])
check("an account number is never matched, as a bank line or a Setup record", not ids(s("9876"), "bank_line") and not [r for r in rows(s("9876"), "setup") if r["id"].startswith("accounts:")])

# ---- SQL documents ----
sb = rows(s("PV2610-007"), "sql")
check("an SQL entry is found by its doc no., linked, and opens its payment", [r["id"] for r in sb] == [s_bill] and sb[0]["chip"] == "Linked"
      and sb[0]["go"] == {"view": "entity", "entity_id": QAS, "month": M, "payment_id": bill} and sb[0]["sub"] == "Electricity bill Oct · RM 1,163.20", sb)
check("an SQL entry is found by its payee, code, cheque no. and amount", s_bill in ids(s("power board"), "sql") and s_free in ids(s("400-100"), "sql")
      and s_bill in ids(s("CHQ7788"), "sql") and s_free in ids(s("245"), "sql"))
toner = s("printer toner", entity=QAS)
check("replaced entries are left out; ignored and deleted in SQL come last with their chips", ids(toner, "sql")[0] == s_free and sorted(ids(toner, "sql")[1:]) == sorted([s_ign, s_gone])
      and {r["id"]: r["chip"] for r in rows(toner, "sql")} == {s_free: "Not linked", s_ign: "Ignored", s_gone: "Deleted in SQL"}, [ids(toner, "sql"), [r["chip"] for r in rows(toner, "sql")]])
check("an unlinked SQL entry opens SQL import for its month", rows(toner, "sql")[0]["go"] == {"view": "sql", "entity_id": QAS, "month": M})
check("SQL documents come only from companies Kept in SQL Account", s_tfn not in ids(s("printer toner here"), "sql"))
check("an SQL entry is in this month by its own date", s_free in ids(s("toner", QAS, M), "sql") and s_free not in ids(s("toner", QAS, P), "sql"))
check("...or by its payment's month", s_late in ids(s("late voucher", QAS, M), "sql") and s_late in ids(s("late voucher", QAS, "2026-11"), "sql")
      and s_late not in ids(s("late voucher", QAS, P), "sql"))

# ---- documents ----
check("a document is found by its file name, on a payment (opening it) and on a checklist item (opening it)",
      rows(s("electricity quarry"), "document")[0]["go"] == {"view": "entity", "entity_id": QAS, "month": M, "payment_id": bill}
      and rows(s("borang quarry"), "document")[0]["go"] == {"view": "entity", "entity_id": QAS, "month": M, "task_id": task})
qd = ids(s("quarry"), "document")
check("payslips, payroll summaries, statements, removed, replaced and ownerless documents are never found", sorted(qd) == sorted([d_bill, d_task, d_new]), qd)

# ---- checklist items ----
check("a checklist item is found by its title and its detail, not its note", ids(s("borang q"), "task") == [task] and ids(s("yearly return"), "task") == [task]
      and not ids(s("TASKNOTEXQ"), "task"))
check("it opens the item on the Monthly checklist", rows(s("borang q"), "task")[0]["go"] == {"view": "entity", "entity_id": QAS, "month": M, "task_id": task})

# ---- Recurring ----
rr = rows(s("glasshouse lane"), "payee")
check("a recurring payment is found by its name and its description; the sub line is its type and schedule, never an amount",
      [r["id"] for r in rr] == [payee_rent] and ids(s("lane unit"), "payee") == [payee_rent] and rr[0]["sub"] == "Other payment · Next month, day 5"
      and "3,333" not in json.dumps(rr) and rr[0]["go"] == {"view": "payees", "entity_id": QAS}, rr)
check("never by its amount, bank details or reference", not ids(s("3333.33"), "payee") and not ids(s("BANKDETAILSXQ"), "payee") and not ids(s("REFNOXQ"), "payee"))
check("a stopped recurring payment comes last, marked Stopped", ids(s("glasshouse"), "payee") == [payee_rent, payee_stop] and rows(s("glasshouse"), "payee")[1]["chip"] == "Stopped")

# ---- Setup records ----
su = rows(s("quillon current"), "setup")
check("a bank account is found by its label, shown with the last 4 digits only, and opens its record for its company",
      any(r["id"] == f"accounts:{ACCT['QAS']}" and r["sub"] == "Bank account · Sample Bank · ···· 9876" and "000-555" not in r["sub"]
          and r["go"] == {"view": "setup", "sub": "accounts", "id": ACCT["QAS"], "entity_id": QAS} for r in su), su)
check("a GL account by its code and name", f"gl_accounts:{gl}" in ids(s("900-400"), "setup") and rows(s("900-400"), "setup")[0]["title"] == "900-400 Utilities")
check("a customer or supplier by its name and SQL code, never by its TIN or BRN", f"parties:{party}" in ids(s("hollowmere"), "setup")
      and f"parties:{party}" in ids(s("400-H001"), "setup") and not ids(s("TIN998877"), "setup") and not ids(s("BRN554433"), "setup"))
check("a company by its name and code", f"entities:{QAS}" in ids(s("quillon ash"), "setup") and f"entities:{TFN}" in ids(s("TFN"), "setup"))
check("a company's registration and tax numbers are never matched", not ids(s("TIN998877"), "setup"))
item = one("INSERT INTO checklist_items (entity_id, code, completion) VALUES (?, 'xqitem', 'hand')", (QAS,))
write(("INSERT INTO checklist_terms (item_id, from_month, due_offset, due_day, title) VALUES (?, '2026-01', 0, 10, 'Old wording of the plinth check')", (item,)),
      ("INSERT INTO checklist_terms (item_id, from_month, due_offset, due_day, title) VALUES (?, '2026-08', 0, 10, 'Plinth check of the month')", (item,)))
CHK = {"id": item, "title": "Plinth check"}
check("a Setup checklist item is found by its current wording only", ids(s("old wording plinth"), "setup") == [] and f"checklist:{item}" in ids(s("plinth check"), "setup"))
REM = q("SELECT k.id, tm.title FROM people_tasks k JOIN people_task_terms tm ON tm.people_task_id = k.id ORDER BY tm.id DESC LIMIT 1")
chk_rows = [r for r in rows(s(CHK["title"], QAS), "setup") if r["id"] == f"checklist:{CHK['id']}"]
rem_rows = [r for r in rows(s(REM[0]["title"]), "setup") if r["id"] == f"reminders:{REM[0]['id']}"]
check("a payment type, a document type, a checklist item and a reminder, by their names; the last two open their Setup section",
      "payment_types:" in json.dumps(ids(s("salary"), "setup")) and "doc_types:" in json.dumps(ids(s("payment voucher"), "setup"))
      and chk_rows and chk_rows[0]["go"] == {"view": "setup", "sub": "checklist", "id": None, "entity_id": QAS}
      and rem_rows and rem_rows[0]["go"] == {"view": "setup", "sub": "reminders", "id": None, "entity_id": None}, [CHK, REM, chk_rows, rem_rows])
other = rows(s("900-401"), "setup")
check("another company's per-company Setup record opens with that company", other and other[0]["go"] == {"view": "setup", "sub": "gl_accounts", "id": gl_t, "entity_id": TFN}
      and other[0]["entity"] == "TFN", other)

# ---- scope ----
check("the company scope: one company's records only", not ids(s("bill", QAS, "all"), "payment") or all(r["entity"] == "QAS" for r in rows(s("bill", QAS), "payment")))
check("...another company's are found under All", tfn_bill in ids(s("tarrow water"), "payment") and tfn_bill not in ids(s("tarrow water", QAS), "payment"))
check("the month scope: This month leaves other months out", bill_prev in ids(s("electricity bill"), "payment") and bill_prev not in ids(s("electricity bill", QAS, M), "payment")
      and bill in ids(s("electricity bill", QAS, M), "payment"))
check("Recurring and Setup records have no month: found in any month", ids(s("glasshouse lane", QAS, "2025-01"), "payee") == [payee_rent]
      and f"accounts:{ACCT['QAS']}" in ids(s("quillon current", QAS, "2025-01"), "setup"))
check("global Setup kinds and a customer or supplier of every company are found in any company's scope",
      f"parties:{party}" in ids(s("hollowmere", TFN), "setup") and f"parties:{party_tfn}" not in ids(s("hollowmere", QAS), "setup")
      and "payment_types:" in json.dumps(ids(s("salary", TFN), "setup")))
check("a stopped company's records are left out", vcr_bill not in ids(s("velmont"), "payment") and not ids(s("velmont hosting"), "bank_line")
      and f"accounts:{ACCT['VCR']}" not in ids(s("velmont main"), "setup"))
stopped = [r for r in rows(s("velmont cray"), "setup") if r["id"] == f"entities:{VCR}"]
check("...but its own Setup record is found, marked Stopped", stopped and stopped[0]["chip"] == "Stopped", rows(s("velmont cray"), "setup"))
check("the scope label names the company and the month", s("x", QAS, M)["scope"]["label"] == "QAS · October 2026" and s("x")["scope"]["label"] == "all companies · all months")
check("the query is trimmed and cut to 8 words and 100 characters, never refused", s("  a b c d e f g h i j  ")["q"] == "a b c d e f g h" and len(s("x" * 300)["q"]) == 100)
e0 = s("")
check("an empty query gives only the actions' numbers", e0["groups"] == [] and e0["actions"]["to_explain"]["n"] == 1
      and e0["actions"]["to_explain"]["entity_id"] == QAS and e0["actions"]["to_explain"]["month"] == M, e0)

# ---- ranking ----
for i, t in enumerate(["Hosting renewal", "Annual hosting", "Webhosting"]):
    pay(TFN, M, t, 10 + i)
pay(TFN, M, "Server rent", 9, sql_ref="XHOSTX")  # the newest, so only the ranking puts it last
rk = [r["title"] for r in rows(s("host", TFN), "payment")]
check("ranking: a title that starts with the words, then a title word that starts with them, then a title that holds them, then another field",
      rk == ["Hosting renewal", "Annual hosting", "Webhosting", "Server rent"], rk)
pv = pay(TFN, M, "Annual something", 9, sql_ref="PVX")
pay(TFN, M, "PVX refund later", 8)  # newer, and its title starts with the words
check("an exact code comes first", [r["id"] for r in rows(s("PVX", TFN), "payment")][0] == pv)
pay(TFN, P, "Hosting renewal earlier", 11)
rk2 = [r["title"] for r in rows(s("hosting renewal", TFN, "all"), "payment")]
check("ties go to newer months first", rk2[:2] == ["Hosting renewal", "Hosting renewal earlier"], rk2)

# ---- many ----
write(*[("INSERT INTO payments (entity_id, month, category, description, amount, due_date, created_at) VALUES (?, ?, 'other', ?, 1, ?, ?)",
         (TFN, M, f"Manyrow item {i:03d}", f"{M}-20", NOW)) for i in range(205)])
g = group(s("manyrow"), "payment")
check("at most 12 rows per kind, found exact up to 200 and more set past it", len(g["rows"]) == 12 and g["found"] == 200 and g["more"] is True, {k: g[k] for k in ("found", "more")})
write(("DELETE FROM payments WHERE description LIKE 'Manyrow item 0%'", ()))
g = group(s("manyrow"), "payment")
check("with fewer, found is exact and more is not set", g["found"] == 105 and g["more"] is False, {k: g[k] for k in ("found", "more")})

# Setup is one group of several tables: no table passes 200, the group does
write(*[("INSERT INTO parties (entity_id, kind, name) VALUES (NULL, 'supplier', ?)", (f"Plumquat Trading {i:03d}",)) for i in range(120)])
write(*[("INSERT INTO gl_accounts (entity_id, code, name) VALUES (?, ?, ?)", (QAS, f"950-{i:03d}", f"Plumquat expense {i:03d}")) for i in range(120)])
g = group(s("plumquat"), "setup")
check("a Setup group of 240 rows over several tables says found 200 and more", len(g["rows"]) == 12 and g["found"] == 200 and g["more"] is True, {k: g[k] for k in ("found", "more")})
write(("DELETE FROM gl_accounts WHERE name LIKE 'Plumquat expense 0%' OR name LIKE 'Plumquat expense 10%'", ()))
g = group(s("plumquat"), "setup")
check("...with 130 it is exact and not more", g["found"] == 130 and g["more"] is False, {k: g[k] for k in ("found", "more")})

# ---- chips ----
due = pay(TFN, M, "Chiprow overdue", 1, due=(date.today() - timedelta(days=3)).isoformat())
check("a payment's chip: Overdue with its date", rows(s("chiprow"), "payment")[0]["chip"].startswith("Overdue ") and rows(s("chiprow"), "payment")[0]["tone"] == "bad")

# ---- pay records dropped never hide others: over 200 newer pay matches by amount alone, and an older bill of that amount ----
pays = write(*[("INSERT INTO payments (entity_id, month, category, description, amount, due_date, created_at, account_id) VALUES (?, ?, 'salary', ?, 3500, ?, ?, ?)",
                (TFN, f"2027-{(i % 12) + 1:02d}", f"Salary of staff member {i}", f"2027-{(i % 12) + 1:02d}-25", NOW, ACCT["TFN"])) for i in range(205)])
roof = pay(TFN, "2019-06", "Roof repair", 3500.0)
st_new = one("INSERT INTO statements (account_id, month, imported_at, check_ok) VALUES (?, '2027-12', ?, 1)", (ACCT["TFN"], NOW))
write(*[("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, payment_id, status) VALUES (?, ?, '2027-12-25', ?, -3500, 0, ?, 'matched')",
         (st_new, i, f"IBG DR STAFF {i}", p)) for i, p in enumerate(pays)])
st_old = one("INSERT INTO statements (account_id, month, imported_at, check_ok) VALUES (?, '2019-06', ?, 1)", (ACCT["TFN"], NOW))
roof_line = one("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance) VALUES (?, 1, '2019-06-12', 'IBG DR ROOFER', -3500, 0)", (st_old,))
write(*[("INSERT INTO documents (entity_id, month, doc_type, original_name, stored_path, sha256, size, uploaded_at, payment_id) VALUES (?, ?, 'invoice', 'hushfile.pdf', 'x/h.pdf', ?, 1, ?, ?)",
         (TFN, "2027-06", "0" * 64, NOW, p)) for p in pays])
roof_doc = doc(TFN, "2019-06", "hushfile roof.pdf", payment_id=roof)
imp_big = one("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'big.xlsx', ?, 206, 205)", (QAS, NOW))
write(*[("INSERT INTO sql_entries (import_id, entity_id, doc_no, doc_date, description, amount, payment_id, status) VALUES (?, ?, ?, '2027-03-25', 'Wages', 3500, ?, 'linked')",
         (imp_big, QAS, f"PV27-{i:04d}", salary)) for i in range(205)])
roof_sql = sqle(QAS, imp_big, "PV1906-001", "2019-06-12", "Roofer", 3500.0)
for kind, want, label in (("payment", roof, "a payment"), ("bank_line", roof_line, "a bank line"), ("sql", roof_sql, "an SQL document")):
    g = group(s("3500"), kind)
    check(f"{label} of an amount that over 200 newer pay records also have is still found by it (they are dropped, not counted)",
          g is not None and [r["id"] for r in g["rows"]] == [want] and g["found"] == 1 and g["more"] is False, g)
g = group(s("hushfile"), "document")
check("a document found by a name over 200 newer documents of pay payments also have is still found (they are dropped, not counted)",
      g is not None and [r["id"] for r in g["rows"]] == [roof_doc] and g["found"] == 1 and g["more"] is False, g)

# ---- a linked pay voucher edited in SQL and fetched again: its new entry is pay too ----
imp_edit = one("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'again.xlsx', ?, 1, 0)", (QAS, NOW))
s_sal_new = sqle(QAS, imp_edit, "PV2610-020", f"{M}-25", "Payroll October", 5200.1, status="unlinked")
from hrp import sqlimport  # noqa: E402
with db.connect() as c_:
    pairs = [(x["old"]["id"], x["new"]["id"]) for x in sqlimport.changed_linked(c_, QAS)]
check("(the edited pay voucher waits on SQL import's Changed in SQL)", (s_sal, s_sal_new) in pairs, pairs)
check("its new entry is never found by its new amount", s_sal_new not in ids(s("5200.10"), "sql") and s_sal_new not in ids(s("5,200.10"), "sql"))
nw = [r for r in rows(s("PV2610-020"), "sql") if r["id"] == s_sal_new]
check("...found by its doc no., marked private, with no amount", nw and nw[0]["private"] and "5,200" not in json.dumps(nw) and "5200" not in json.dumps(nw), nw)

# the owner clicks Ignore on the new entry, or SQL no longer lists it: it is still that person's pay
for how, sql in (("ignored", "UPDATE sql_entries SET status = 'ignored' WHERE id = ?"),
                 ("deleted in SQL", "UPDATE sql_entries SET status = 'ignored', deleted_in_sql = '2026-11-20' WHERE id = ?")):
    write((sql, (s_sal_new,)))
    check(f"a new entry of an edited pay voucher {how} is not found by its new amount",
          s_sal_new not in ids(s("5200.10"), "sql") and s_sal_new not in ids(s("5,200.10"), "sql") and s_sal_new not in ids(s("5200"), "sql"))
    nw = [r for r in rows(s("PV2610-020"), "sql") if r["id"] == s_sal_new]
    check(f"...found by its doc no. with no amount ({how})", nw and nw[0]["private"] and "5,200" not in json.dumps(nw) and "5200" not in json.dumps(nw), nw)
    write(("UPDATE sql_entries SET status = 'unlinked', deleted_in_sql = NULL WHERE id = ?", (s_sal_new,)))

# ---- a linked pay voucher by its cheque no. and code, as any voucher ----
s_sal2 = sqle(QAS, imp, "PV2610-021", f"{M}-25", "Payroll October part", 5123.45, payment_id=salary, status="linked", cheque_no="CHQ5151", code="300-W01")
check("a linked pay voucher is found by its cheque no. and its code (no amount shown)", s_sal2 in ids(s("CHQ5151"), "sql") and s_sal2 in ids(s("300-W01"), "sql")
      and "5,123" not in json.dumps(rows(s("CHQ5151"), "sql")), [ids(s("CHQ5151"), "sql"), ids(s("300-W01"), "sql")])

# ---- reads only ----
dbfile = Path(config.DB_PATH)
before = hashlib.sha256(dbfile.read_bytes()).hexdigest()
tx = q("SELECT COUNT(*) AS n FROM audit_tx")[0]["n"]
act = q("SELECT COUNT(*) AS n FROM activity")[0]["n"]
for w in ("electricity", "quarry", "", "salary 5123.45", "hollowmere"):
    s(w)
    s(w, QAS, M)
check("searching writes nothing: records.db unchanged to the byte, no trail entry, no activity line",
      hashlib.sha256(dbfile.read_bytes()).hexdigest() == before and q("SELECT COUNT(*) AS n FROM audit_tx")[0]["n"] == tx
      and q("SELECT COUNT(*) AS n FROM activity")[0]["n"] == act)
check("the route is a plain GET (query_only), not an audited read", not getattr(app.view_functions["search_records"], "audited_read", None))

# the console's request line, as werkzeug writes it
from werkzeug._internal import _log  # noqa: E402
buf = io.StringIO()
h = logging.StreamHandler(buf)
wl = logging.getLogger("werkzeug")
wl.addHandler(h)
wl.setLevel(logging.INFO)
try:
    _log("info", '127.0.0.1 - - [05/Dec/2026 10:00:00] "%s" %s %s', "GET /api/search?q=Secret word 5123.45&entity_id=1&month=2026-10 HTTP/1.1", "200", "-")
    _log("info", '127.0.0.1 - - [05/Dec/2026 10:00:01] "GET /api/search?q=Hidden%20thing HTTP/1.1" 200 -')
    _log("info", '127.0.0.1 - - [05/Dec/2026 10:00:02] "GET /api/payments?x=Kept HTTP/1.1" 200 -')
finally:
    wl.removeHandler(h)
logged = buf.getvalue()
check("the console line for /api/search leaves the query out, and other lines are as they were",
      "Secret" not in logged and "5123" not in logged and "Hidden" not in logged and logged.count('"GET /api/search HTTP/1.1" 200 -') == 2 and "/api/payments?x=Kept" in logged, logged)

# ---- the Explain bank lines count is of what its click opens ----
cnt = {QAS: 2, TFN: 3}
for eid, n_lines in cnt.items():
    st = one("INSERT INTO statements (account_id, month, imported_at, check_ok) VALUES (?, '2031-03', ?, 1)", (ACCT["QAS" if eid == QAS else "TFN"], NOW))
    write(*[("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance) VALUES (?, ?, '2031-03-05', 'SAMPLE COUNT LINE', -5, 0)",
             (st, i)) for i in range(1, n_lines + 1)])
st_feb = one("INSERT INTO statements (account_id, month, imported_at, check_ok) VALUES (?, '2031-02', ?, 1)", (ACCT["QAS"], NOW))
one("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance) VALUES (?, 1, '2031-02-05', 'SAMPLE COUNT LINE', -5, 0)", (st_feb,))
total_wait = q("SELECT COUNT(*) AS n FROM statement_lines WHERE status = 'unmatched' AND statement_id IN "
               "(SELECT s.id FROM statements s JOIN accounts a ON a.id = s.account_id WHERE a.entity_id IN (?, ?))", (QAS, TFN))[0]["n"]
opens = min(QAS, TFN)
a_all = s("")["actions"]["to_explain"]
check("all companies, all months: the count is of the company and month the click opens, the rest is said apart",
      a_all["entity_id"] == opens and a_all["month"] == "2031-03" and a_all["n"] == cnt[opens]
      and a_all["elsewhere"] > 0 and a_all["n"] + a_all["elsewhere"] == total_wait, a_all)
a_mo = s("", "all", "2031-02")["actions"]["to_explain"]
check("one month: only that month's lines of the first company count", a_mo["n"] == 1 and a_mo["entity_id"] == QAS and a_mo["month"] == "2031-02" and a_mo["elsewhere"] == 0, a_mo)
a_one = s("", QAS, "2031-03")["actions"]["to_explain"]
check("one company and month: no more elsewhere", a_one["n"] == 2 and a_one["elsewhere"] == 0, a_one)

# ---- speed ----
big = [("INSERT INTO payments (entity_id, month, category, description, amount, due_date, created_at) VALUES (?, ?, 'other', ?, ?, ?, ?)",
        (QAS, f"2025-{(i % 12) + 1:02d}", f"Bulk payment {i} supplier {i % 97}", 100 + i, "2025-01-20", NOW)) for i in range(20000)]
st_big = one("INSERT INTO statements (account_id, month, imported_at, check_ok) VALUES (?, '2025-06', ?, 1)", (ACCT["QAS"], NOW))
big += [("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance) VALUES (?, ?, '2025-06-10', ?, ?, 0)",
         (st_big, i, f"BULK LINE {i} TRANSFER {i % 89}", -(50 + i))) for i in range(20000)]
con = sqlite3.connect(config.DB_PATH)  # bulk rows straight in, as another program would put them (the trail isn't the point here)
con.executemany(big[0][0], [a for sql, a in big if sql == big[0][0]])
con.executemany(big[-1][0], [a for sql, a in big if sql == big[-1][0]])
con.commit()
con.close()
# 20,000 salary payments (all pay, so all private) whose amounts all hold "31": a short number matches them by their amount only, so each
# is dropped, one after another, and the search must still be one pass over them
con = sqlite3.connect(config.DB_PATH)
con.executemany("INSERT INTO payments (entity_id, month, category, description, amount, due_date, created_at) VALUES (?, '2027-06', 'salary', 'Monthly pay run', ?, '2027-06-25', ?)",
                [(QAS, 3100 + (i % 100), NOW) for i in range(20000)])
con.commit()
con.close()


def plain_scan():
    """The time of a plain scan of both tables for a word, on this machine as it is now (a busy PC slows this too)."""
    r, best = sqlite3.connect(config.DB_PATH), []
    for _ in range(3):
        t0 = time.perf_counter()
        r.execute("SELECT COUNT(*) FROM payments WHERE description LIKE '%zzzq%'").fetchone()
        r.execute("SELECT COUNT(*) FROM statement_lines WHERE description LIKE '%zzzq%'").fetchone()
        best.append(time.perf_counter() - t0)
    r.close()
    return min(best)


def best_of(w, n=3):
    ts = []
    for _ in range(n):
        t0 = time.perf_counter()
        s(w)
        ts.append(time.perf_counter() - t0)
    return min(ts)


# Wall-clock, so it can fail for a busy PC and not for the code: each word is the best of 3 runs, and the limit is 500 ms or 25 plain scans
# of the same tables when the machine is slow (the times are printed).
limit = max(0.5, 25 * plain_scan())
times = {w: round(best_of(w), 3) for w in ("supplier 42", "transfer", "zzznothing", "1234", "bulk")}
check("under 500 ms with 20,000 payments and 20,000 bank lines", max(times.values()) < limit, (times, round(limit, 3)))
pay_times = {w: round(best_of(w), 3) for w in ("31", "3150", "3.00", "00")}
check("...and, within twice that, with 20,000 pay payments that match a short number by their amount only (all dropped, none shown; the batches with OFFSET took 2 to 20 s)",
      max(pay_times.values()) < 2 * limit, (pay_times, round(2 * limit, 3)))
r31 = s("31")
check("...those pay payments are neither shown nor counted, and the other matches are still found",
      all(r["title"] != "Monthly pay run" for r in rows(r31, "payment")) and len(rows(r31, "payment")) == 12 and group(r31, "payment")["found"] == 200 and group(r31, "payment")["more"],
      (len(rows(r31, "payment")), group(r31, "payment")))

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "search_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
