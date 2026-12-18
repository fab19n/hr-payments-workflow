"""No EPF, SOCSO, EIS, SKBBK, PCB or HRDF amount on the Overview or in Next up for a company with one person on its payroll
(owner, 18 December 2026), on made-up records only. Each would be that person's deductions, so it would tell their pay:
like zakat, such a payment keeps its name (the row stays, without the figure) and is left out of every total.

The head count is the people on the Summary of the month's payroll check, else the staff records (the salaried recurring
payments in use, each name once); when neither knows, no amount shows either. Four made-up companies:
  - QOA: one salaried person (staff records): EPF due soon (rule 5's one row), PCB past due and not on the statement
    (rules 3 and 4), a bill named for SOCSO due soon (rule 5) and HRDF paid in part (rule 8): each named, no amount;
    Due and overdue counts them apart (person_n), and Still to pay, excluding pay leaves them out;
  - QOB: no staff records and no payroll check: the head count isn't known, so no amount either;
  - QOC: two salaried people (one of them paid a salary and an allowance, each name counted once): EPF keeps its amount;
  - QOA again with a payroll check of two people: the check wins over the staff records and EPF shows; a check of one
    person where the staff records have two hides it.
Then rule 14 (Statutory payables) of a company whose head count isn't known names the EPF account's month with no
amount, and of a two-person company keeps it. Every figure the
cards and Next up show for all companies together, and every sum or difference of two, is checked against each hidden
amount, so All companies less the others never gives one person's figure. The bell's notifications name no amount.

Run: .venv\\Scripts\\python -m synthetic_tests.one_person_statutory_test
"""
import itertools
import json
import os
import re
import tempfile
from datetime import date
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-one-person-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8781}), encoding="utf-8")  # never the live app's port

from hrp import budget, config, db, events, nextup, payrollcheck, statutory, overview as ov  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
assert config.SETTINGS["port"] != 8626

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QOA", "name": "Quillmoor Ossa Sdn Bhd", "accounts": [{"label": "Ossa main", "bank": "Sample Bank", "number": "000-911"}]},
    {"code": "QOB", "name": "Quillmoor Orrin Sdn Bhd", "accounts": [{"label": "Orrin main", "bank": "Sample Bank", "number": "000-912"}]},
    {"code": "QOC", "name": "Quillmoor Odell Sdn Bhd", "accounts": [{"label": "Odell main", "bank": "Sample Bank", "number": "000-913"}]},
]}), encoding="utf-8")

failures, passed = [], []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    (passed if ok else failures).append(name)
    if not ok and detail != "":
        print("     " + str(detail)[:900].encode("ascii", "backslashreplace").decode())


db.init()
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def j(method, path, expect=200, **kw):
    r = getattr(c, method)(BASE + path, headers=H, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:500])
    return r.get_json()


def write(why, *statements):
    con = db.connect()
    con.arm("user", "test: " + why)
    out = [con.execute(sql, args).lastrowid for sql, args in statements]
    con.commit()
    con.disarm()
    con.close()
    return out


meta = j("get", "/api/meta")
ids = {e["code"]: (e["id"], e["accounts"][0]["id"]) for e in meta["entities"]}
QOA, QOB, QOC = (ids[k][0] for k in ("QOA", "QOB", "QOC"))
M = db.current_cycle()
day = lambda d: f"{M}-{d:02d}"
TODAY = date.fromisoformat(day(16))
for eid in (QOA, QOB, QOC):
    j("post", "/api/months/open", json={"entity_id": eid, "month": M})


def pay(code, desc, cat, amount, due, paid=None):
    eid, acct = ids[code]
    return j("post", "/api/payments", json={"entity_id": eid, "month": M, "description": desc, "category": cat, "amount": amount,
                                            "account_id": acct, "due_date": day(due), "paid_date": day(paid) if paid else None})["id"]


def staff(eid, *names):
    write("salaried people", *[("INSERT INTO payees (entity_id, name, category, desc_template, active) VALUES (?, ?, ?, 'Salary', 1)",
                                (eid, n, cat)) for n, cat in names])


# Made-up amounts: none is the sum or difference of others (checked below).
EPF_A, PCB_A, SOCSO_A, HRDF_A, HRDF_FOUND, EPF_B = 311.13, 89.47, 47.71, 23.19, 9.07, 287.43
BILL_A, BILL_LATE_A, EPF_C = 61.61, 73.37, 402.29
HIDDEN = [EPF_A, PCB_A, SOCSO_A, HRDF_A, round(HRDF_A - HRDF_FOUND, 2), EPF_B]

staff(QOA, ("Sample staff alpha", "salary"))
staff(QOC, ("Sample staff gamma", "salary"), ("Sample staff gamma", "director"), ("Sample staff delta", "salary"))

epf_a = pay("QOA", "KWSP for the month - sample", "statutory", EPF_A, 18)
pcb_a = pay("QOA", "PCB for the month - sample", "statutory", PCB_A, 5)
socso_a = pay("QOA", "PERKESO contribution - sample", "utility", SOCSO_A, 18)
hrdf_a = pay("QOA", "HRDF levy - sample", "utility", HRDF_A, 3, paid=3)
bill_a = pay("QOA", "Stationery - sample", "utility", BILL_A, 18)
late_a = pay("QOA", "Courier - sample", "utility", BILL_LATE_A, 5)
epf_b = pay("QOB", "EPF for the month - sample", "statutory", EPF_B, 18)
epf_c = pay("QOC", "EPF for the month - sample", "statutory", EPF_C, 18)

# QOA's statement, imported: a line paying part of the HRDF levy; the payments due on the 5th aren't on it.
acct_a = ids["QOA"][1]
sid = write("a statement", ("INSERT INTO statements (account_id, month, statement_date, opening, closing, imported_at, check_ok) "
                            "VALUES (?, ?, ?, 10000.5, 9991.43, ?, 1)", (acct_a, M, day(14), db.now())))[0]
write("its line", ("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, payment_id, status) "
                   "VALUES (?, 1, ?, 'TRANSFER TEST', ?, 9991.43, ?, 'matched')", (sid, day(3), -HRDF_FOUND, hrdf_a)))

con = db.connect()
check("head count: QOA one person, QOB not known, QOC two (a salary and an allowance to one name count once)",
      [budget.head_count(con, e, M) for e in (QOA, QOB, QOC)] == [1, None, 2],
      [budget.head_count(con, e, M) for e in (QOA, QOB, QOC)])
one = lambda pid: budget.is_one_person_statutory(con, con.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone())
check("QOA's EPF, PCB, SOCSO and HRDF and QOB's EPF are one person's; QOC's EPF and QOA's bills are not",
      [one(i) for i in (epf_a, pcb_a, socso_a, hrdf_a, epf_b, epf_c, bill_a, late_a)] == [True] * 5 + [False] * 3)

rows = nextup.items(con, TODAY)
by = lambda pid: [r for r in rows if pid in (r["go"].get("payment_ids") or [r["go"].get("payment_id")])]
said = lambda r: any(f"{a:,.2f}" in r["text"] or f"{a:.2f}" in r["text"] for a in HIDDEN)

r = by(epf_a)
check("rule 5: QOA's KWSP due soon is named, with no amount or currency", len(r) == 1 and r[0]["rule"] == 5
      and "KWSP for the month - sample" in r[0]["text"] and r[0]["amount"] is None and r[0]["currency"] is None and not said(r[0]), r)
r = by(pcb_a)
check("rules 3 and 4: QOA's PCB past due is named, and its row has no amount", len(r) >= 1
      and all("PCB for the month - sample" in x["text"] and x["amount"] is None and not said(x) for x in r), r)
r = by(socso_a)
check("rule 5: a bill named for PERKESO is a row of its own, named, with no amount", len(r) == 1 and r[0]["rule"] == 5
      and "PERKESO contribution - sample" in r[0]["text"] and r[0]["amount"] is None and not said(r[0]), r)
bills = [x for x in rows if x["entity_id"] == QOA and x["rule"] == 5 and x["due"] == day(18) and x["amount"] is not None]
check("...the bill due the same day keeps its amount, the PERKESO payment not in it", [x["amount"] for x in bills] == [BILL_A], bills)
r = by(hrdf_a)
check("rule 8: QOA's HRDF paid in part is named, with neither what was found nor what is left",
      len(r) == 1 and r[0]["rule"] == 8 and "HRDF levy - sample" in r[0]["text"] and r[0]["amount"] is None
      and f"{HRDF_FOUND:.2f}" not in r[0]["text"] and not said(r[0]), r)
r = by(epf_b)
check("QOB (head count not known): its EPF is named, with no amount", len(r) == 1 and r[0]["amount"] is None and not said(r[0]), r)
r = by(epf_c)
check("QOC (two people): its EPF keeps its amount", len(r) == 1 and r[0]["amount"] == EPF_C, r)

due = {x["code"]: x for x in ov.card(con, "due", M, None, TODAY)["companies"]}
funds = {x["code"]: x for x in ov.card(con, "funds", M, None, TODAY)["companies"]}
d = due["QOA"]
check("Due and overdue counts QOA's one-person statutory payments apart, with none in its amounts",
      d["overdue"]["person_n"] == 1 and d["soon"]["person_n"] == 2 and d["overdue"]["sums"] == {"MYR": BILL_LATE_A}
      and d["soon"]["sums"] == {"MYR": BILL_A}, d)
check("...QOB's too, and QOC's EPF is in its amounts", due["QOB"]["soon"]["person_n"] == 1 and due["QOB"]["soon"]["sums"] == {}
      and due["QOC"]["soon"]["person_n"] == 0 and due["QOC"]["soon"]["sums"] == {"MYR": EPF_C}, (due["QOB"], due["QOC"]))
check("Still to pay, excluding pay leaves them out: QOA's bills alone, QOB nothing, QOC its EPF",
      [funds[k]["bills_to_pay"] for k in ("QOA", "QOB", "QOC")] == [round(BILL_A + BILL_LATE_A, 2), 0, EPF_C],
      [funds[k]["bills_to_pay"] for k in ("QOA", "QOB", "QOC")])

# Every figure shown for all companies, their totals across companies (as the cards add them), and every sum or
# difference of two: never a hidden amount, so All companies less the others never gives one.
shown = [x["amount"] for x in rows if x["amount"] is not None]
shown += [float(m.replace(",", "")) for x in rows for m in re.findall(r"\d[\d,]*\.\d\d", x["text"])]
shown += [v for x in due.values() for b in (x["overdue"], x["soon"]) for v in b["sums"].values()]
shown += [x["bills_to_pay"] for x in funds.values()]
shown += [sum(x["bills_to_pay"] for x in funds.values()),
          sum(b["sums"].get("MYR", 0) for x in due.values() for b in (x["overdue"], x["soon"]))]
figs = set(round(v, 2) for v in shown)
pairs = figs | {round(abs(a - b), 2) for a, b in itertools.combinations(figs, 2)} | {round(a + b, 2) for a, b in itertools.combinations(figs, 2)}
check("no figure shown, its All companies total, nor the sum or difference of two, is a one-person statutory amount",
      not (pairs & set(HIDDEN)), sorted(pairs & set(HIDDEN)))

# The payroll check's Summary wins over the staff records.
payrollcheck.install(con)


def checked(eid, people):
    report = {"pay": {"people": [{"name": f"Row {i}"} for i in range(people)], "totals": {}}, "counts": {"fix": 0, "check": 0, "note": 0},
              "workbook_month": M, "headline": "made up"}
    write("a payroll check", ("INSERT INTO payroll_checks (entity_id, month, filename, checked_at, workbook_month, to_fix, to_check, "
                              "notes, to_pay_sen, report) VALUES (?, ?, 'sample.xlsx', ?, ?, 0, 0, 0, 0, ?)",
                              (eid, M, db.now(), M, json.dumps(report))))


con.close()
checked(QOA, 2)
checked(QOC, 1)
con = db.connect()
check("a payroll check of two people wins over QOA's staff records of one", budget.head_count(con, QOA, M) == 2)
rows = nextup.items(con, TODAY)
r = [x for x in rows if x["go"].get("payment_id") == epf_a]
check("...so QOA's EPF shows its amount", len(r) == 1 and r[0]["amount"] == EPF_A, r)
r = [x for x in rows if x["go"].get("payment_id") == epf_c]
check("a check of one person where the staff records have two: QOC's EPF shows no amount", len(r) == 1 and r[0]["amount"] is None, r)
con.close()

# Rule 14: a one-person company's statutory payable paid short names the account and month, with no amount.
real_ready, real_next = statutory.ready, statutory.next_up
statutory.ready = lambda con: True
PREV = db.shift_month(M, -1)  # a month with no unpaid EPF payment entered, so the payable's own row shows (the one-row rule)
statutory.next_up = lambda con, eid, today: [{"kind": "epf", "label": "EPF payable", "payable_code": "2200-01", "month": PREV,
                                              "status": "short", "due": f"{M}-15", "difference_sen": -1234,
                                              "text": f"EPF payable for {db.month_label(PREV)} is RM 12.34 short."}]
try:
    con = db.connect()
    r14 = {x["entity_id"]: x for x in nextup.items(con, TODAY) if x["rule"] == 14}
    check("rule 14 for QOB (not known): named, no amount, no figure in its words", r14[QOB]["amount"] is None
          and "12.34" not in r14[QOB]["text"] and "EPF payable" in r14[QOB]["text"], r14.get(QOB))
    check("rule 14 for QOC (two people that month by its staff records): the amount shows", r14[QOC]["amount"] == 12.34, r14.get(QOC))
finally:
    statutory.ready, statutory.next_up = real_ready, real_next

# The bell: no notification names an amount.
bell = json.dumps(j("get", "/api/events?limit=200"))
check("the bell's notifications name no hidden amount", not any(f"{a:.2f}" in bell or f"{a:,.2f}" in bell for a in HIDDEN))
with db.connect() as con:
    p = con.execute("SELECT * FROM payments WHERE id = ?", (epf_b,)).fetchone()
    check("(a notification names such a payment by its description, which holds no amount)",
          events.payment_name(con, __import__("hrp.rulebook", fromlist=["get"]).get(con), p) == "EPF for the month - sample")

readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
check("the README lists this test", "one_person_statutory_test" in readme)
print(f"\n{len(passed)} passed, {len(failures)} failed")
if failures:
    raise SystemExit(1)
