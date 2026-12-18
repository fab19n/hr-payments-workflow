"""Account lines on payments (update 51, hrp/acctlines.py), on made-up records only.

- Balance rules: a split that doesn't balance is refused with the reason and nothing saved; a line needs an account from the
  company's chart (a stopped one only if it already had it), one of debit or credit, never below 0, at most 2 decimals. Lines
  that balance but don't add up to the amount are saved, and said. A payment may have no lines.
- A two-line entry (Booked to one account) is the account and the bank account's account code, the right way round for money
  out and money in, and follows the amount whatever changes it; a split never changes with the amount. A bank account with no
  account code can't give the bank's line: refused, and said, with Setup named.
- The fill order when a payment is created: the same recurring payment's last lines, else an earlier payment of the same type
  with the same description or payee, else the lines of the latest SQL voucher linked to such a payment, else none; each filled
  line says where it came from. Nothing else is guessed. Add payment's chosen lines are kept as chosen.
- Every route that creates a payment fills its lines: Add payment, month set-up, a recurring payment saved into a month set
  up and its Add to month, a bank line's Create payment and the review screen's, an SQL entry's Create payment and Create
  payments (all).
- A filed month's lines are read only, by the server; a signed-off bank month's stay editable.
- Undo: of a save of lines (put back exactly), and of a payment added (its lines go with it, refused when lines were saved since).
- Removing a payment removes its lines; a chart code a line uses is protected in Setup; the audit trail records them; the
  audit pack's change check counts them under the payment.
- Nothing reaches Books, the Overview, Next up, the bell or search. A company kept here gets none.
- The page: the payment dialog's Account lines, its Save, and Add payment's filled lines (sent only when changed by hand).

Run: .venv\\Scripts\\python -m synthetic_tests.account_lines_test
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-account-lines-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import acctlines, config, db, masters, packcheck  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402
from synthetic_tests.flags import KEEP_GOING  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "EXA", "name": "Example Accounts Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-701"},
                                                                    {"label": "Spare", "bank": "Example Bank", "number": "000-702"}]},
    {"code": "EXK", "name": "Example Kept Here Trading", "uses_sql": False, "accounts": [{"label": "Current", "bank": "Example Bank", "number": "000-703"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:1200].encode("ascii", "backslashreplace").decode())
        if not KEEP_GOING:
            sys.exit(1)


def run(sql, args=()):
    con = db.connect()
    con.arm("user", "test: made-up records")
    out = con.execute(sql, args)
    last = out.lastrowid
    con.commit()
    con.close()
    return last


def q(sql, args=()):
    con = db.connect()
    got = [dict(r) for r in con.execute(sql, args)]
    con.close()
    return got


db.init()
check("the records are at the latest update, with the account lines", q("PRAGMA user_version")[0]["user_version"] == len(db.MIGRATIONS) >= 51
      and q("SELECT 1 FROM sqlite_master WHERE name = 'payment_lines'"))
ids = {r["code"]: r["id"] for r in q("SELECT id, code FROM entities")}
EXA, EXK = ids["EXA"], ids["EXK"]
MAIN = q("SELECT id FROM accounts WHERE label = 'Main'")[0]["id"]
SPARE = q("SELECT id FROM accounts WHERE label = 'Spare'")[0]["id"]
run("UPDATE accounts SET gl_code = '3100-001' WHERE id = ?", (MAIN,))  # Spare has no account code
CHART = [("3100-001", "Bank Main", 1), ("3100-002", "Bank Spare", 1), ("6100-01", "Rent", 1), ("6200-01", "Cleaning", 1),
         ("6300-01", "Salaries employer share", 1), ("2100-01", "EPF payable", 1), ("2100-02", "SOCSO payable", 1),
         ("6400-01", "Repairs", 1), ("6500-01", "Internet", 1), ("6600-01", "Parking and tolls", 1), ("6700-01", "Purchases", 1),
         ("6900-01", "Old sundry", 0), ("6900-02", "Sundry", 1), ("4100-01", "Rent received", 1)]
for code, name, active in CHART:
    run("INSERT INTO gl_accounts (entity_id, code, name, active) VALUES (?, ?, ?, ?)", (EXA, code, name, active))

c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def call(method, path, **kw):
    return getattr(c, method)(BASE + path, headers=H, **kw)


def j(method, path, expect=200, **kw):
    r = call(method, path, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:600])
    return r.get_json()


def add(desc, due, amount=None, entry=None, direction="out", category=None, account=MAIN, eid=None, month=None, expect=200):
    body = {"entity_id": eid or EXA, "month": month or due[:7], "description": desc, "category": category or ("receipt" if direction == "in" else "other"),
            "direction": direction, "due_date": due, "amount": amount, "account_id": account}
    if entry is not None:
        body["entry"] = entry
    return j("post", "/api/payments", expect, json=body)


def lines(pid):
    return q("SELECT * FROM payment_lines WHERE payment_id = ? ORDER BY line_no", (pid,))


def short(pid):
    return [(r["account_code"], r["debit"], r["credit"], r["role"]) for r in lines(pid)]


def view(pid):
    p = q("SELECT entity_id, month FROM payments WHERE id = ?", (pid,))[0]
    m = j("get", f"/api/month?entity={p['entity_id']}&month={p['month']}")
    return next(x for x in m["payments"] if x["id"] == pid)["entry"]


def patch(pid, expect=200, **body):
    return j("patch", f"/api/payments/{pid}", expect, json=body)


BOOKED = lambda code, desc=None: {"mode": "booked", "account": code, "description": desc}  # noqa: E731
SPLIT = lambda *ls: {"mode": "split", "lines": [dict(zip(("account", "debit", "credit", "description"), x)) for x in ls]}  # noqa: E731

# =============================== balance rules ===============================
M = "2027-03"
pay = add("Payroll statutory", f"{M}-15", 2400, entry={"mode": "none"})["id"]
check("a payment may be saved with no account lines", lines(pay) == [] and view(pay)["mode"] == "none")
refusals = [
    (SPLIT(("6300-01", 1300), ("2100-01", 1100), ("3100-001", None, 2300)), "don't balance"),
    (SPLIT(("6300-01", 1300, 5), ("3100-001", None, 1295)), "a debit and a credit"),
    (SPLIT(("6300-01", -10), ("3100-001", None, -10)), "never below 0"),
    (SPLIT(("6300-01", "10.005"), ("3100-001", None, "10.005")), "at most 2 decimals"),
    (SPLIT(("9999-99", 10), ("3100-001", None, 10)), "isn't in EXA's chart of accounts"),
    (SPLIT(("6900-01", 10), ("3100-001", None, 10)), "is stopped"),
    (SPLIT((None, 10), ("3100-001", None, 10)), "has no account"),
    (SPLIT(("6300-01", None, None, "no figure"), ("3100-001", None, 10)), "has no amount"),
    ({"mode": "booked", "account": ""}, "Choose the account"),
    ({"mode": "guess"}, "Say how the payment is booked"),
]
for entry, words in refusals:
    r = call("patch", f"/api/payments/{pay}", json={"entry": entry})
    check(f"refused, saying why: {words}", r.status_code == 400 and words in (r.get_json() or {}).get("error", "") and lines(pay) == [],
          (r.status_code, r.get_json()))
r = call("patch", f"/api/payments/{pay}", json={"entry": refusals[0][0]})
check("...the unbalanced split's reason gives the debit, credit and difference",
      r.get_json()["error"].startswith("The lines don't balance: debit RM 2,400.00, credit RM 2,300.00, a difference of RM 100.00."), r.get_json())
split3 = SPLIT(("6300-01", 1300, None, "Employer's share"), ("2100-01", 1100, None, "Withheld from staff"), ("3100-001", None, 2400))
patch(pay, entry=split3)
check("a balanced split is saved: an employer expense and a payable against one bank credit",
      short(pay) == [("6300-01", 1300.0, 0.0, "line"), ("2100-01", 1100.0, 0.0, "line"), ("3100-001", 0.0, 2400.0, "line")]
      and [r["description"] for r in lines(pay)] == ["Employer's share", "Withheld from staff", None]
      and all(r["fill_source"] == "typed" for r in lines(pay)))
v = view(pay)
check("...shown with names, the totals and nothing to say", v["mode"] == "split" and v["lines"][0]["name"] == "Salaries employer share"
      and v["totals"] == {"debit": 2400.0, "credit": 2400.0, "difference": 0.0} and v["notes"] == [], v)
patch(pay, entry=SPLIT(("6300-01", 1300), ("2100-01", 1000), ("2100-02", 50), ("3100-001", None, 2350)))
v = view(pay)
check("lines that balance but don't add up to the amount are saved, and said",
      len(lines(pay)) == 4 and [n["text"] for n in v["notes"] if n["kind"] == "amount"]
      == ["The lines add up to RM 2,350.00, but the payment is RM 2,400.00: RM 50.00 less in the lines."], v["notes"])
patch(pay, amount=2500)
check("an amount change leaves a split as it was", short(pay)[3] == ("3100-001", 0.0, 2350.0, "line") and len(lines(pay)) == 4)
same_ids = [r["id"] for r in lines(pay)]
patch(pay, entry=SPLIT(("6300-01", 1300), ("2100-01", 1150), ("2100-02", 50), ("3100-001", None, 2500)))
check("a line changed is changed in place (the trail shows what changed)", [r["id"] for r in lines(pay)] == same_ids)
patch(pay, entry={"mode": "none"})
check("Not yet takes the lines away", lines(pay) == [])
r = call("patch", f"/api/payments/{pay}", json={"entry": SPLIT(("6300-01", "1,250.00"), ("3100-001", None, "RM 1,250.00"))})
check("amounts typed with thousands commas (and RM) are read as the page reads them", r.status_code == 200
      and short(pay) == [("6300-01", 1250.0, 0.0, "line"), ("3100-001", 0.0, 1250.0, "line")], (r.status_code, r.get_json()))
patch(pay, entry={"mode": "none"})
run("UPDATE gl_accounts SET active = 0 WHERE entity_id = ? AND code = '6400-01'", (EXA,))
r = call("patch", f"/api/payments/{pay}", json={"entry": BOOKED("6400-01")})
check("a stopped account can't be chosen", r.status_code == 400 and "stopped" in r.get_json()["error"])
run("UPDATE gl_accounts SET active = 1 WHERE entity_id = ? AND code = '6400-01'", (EXA,))
patch(pay, entry=BOOKED("6400-01"))
run("UPDATE gl_accounts SET active = 0 WHERE entity_id = ? AND code = '6400-01'", (EXA,))
check("...but lines already on it may keep it", call("patch", f"/api/payments/{pay}", json={"entry": BOOKED("6400-01", "Kept")}).status_code == 200)
run("UPDATE gl_accounts SET active = 1 WHERE entity_id = ? AND code = '6400-01'", (EXA,))

# =============================== a two-line entry ===============================
rent = add("Office rent", f"{M}-05", 1200, entry=BOOKED("6100-01 · Rent"))["id"]
check("Booked to one account: the account and the bank's account code, money out (Dr the account, Cr the bank)",
      short(rent) == [("6100-01", 1200.0, 0.0, "booked"), ("3100-001", 0.0, 1200.0, "bank")], short(rent))
patch(rent, amount=1250.5)
check("...it follows the amount typed", short(rent) == [("6100-01", 1250.5, 0.0, "booked"), ("3100-001", 0.0, 1250.5, "bank")], short(rent))
run("UPDATE payments SET amount = 990 WHERE id = ?", (rent,))
check("...whatever changes the amount (SQL or the bank write it in the records)", short(rent)[0][1] == 990.0 and short(rent)[1][2] == 990.0)
run("UPDATE payments SET amount = NULL WHERE id = ?", (rent,))
v = view(rent)
check("...an amount not known yet: the two lines are at nothing, and it says they follow it",
      short(rent) == [("6100-01", 0.0, 0.0, "booked"), ("3100-001", 0.0, 0.0, "bank")]
      and any("follow it once it is" in n["text"] for n in v["notes"]), v["notes"])
run("UPDATE payments SET amount = 1200 WHERE id = ?", (rent,))
got_in = add("Rent received from tenant", f"{M}-06", 800, entry=BOOKED("4100-01"), direction="in")["id"]
check("money in is the other way round: Dr the bank, Cr the account",
      short(got_in) == [("4100-01", 0.0, 800.0, "booked"), ("3100-001", 800.0, 0.0, "bank")], short(got_in))
r = call("post", "/api/payments", json={"entity_id": EXA, "month": M, "description": "From the spare account", "category": "other",
                                         "direction": "out", "due_date": f"{M}-07", "amount": 50, "account_id": SPARE, "entry": BOOKED("6900-02")})
check("a bank account with no account code can't give the bank's line: refused, naming Setup",
      r.status_code == 400 and "Spare has no account code" in r.get_json()["error"] and "Setup › Bank accounts" in r.get_json()["error"], r.get_json())
spare = add("From the spare account", f"{M}-07", 50, entry={"mode": "none"}, account=SPARE)["id"]
check("...and the payment dialog says so", any(n["kind"] == "no_code" and "Spare has no account code" in n["text"] for n in view(spare)["notes"]))
patch(rent, account_id=SPARE)
notes = view(rent)["notes"]
check("a bank account with no code taken: the bank's line stays, and is said as it is (still on the old bank's code)",
      short(rent)[1][0] == "3100-001" and any(n["kind"] == "no_code" for n in notes)
      and {"kind": "bank_differs", "text": "The bank's line is still on 3100-001 Bank Main, but the payment is paid from Spare, "
                                           "which has no account code."} in notes, notes)
patch(rent, account_id=None)
notes = view(rent)["notes"]
check("...and no bank account taken: the same", short(rent)[1][0] == "3100-001"
      and {"kind": "bank_differs", "text": "The bank's line is still on 3100-001 Bank Main, but the payment has no bank account."} in notes, notes)
patch(rent, account_id=SPARE)
run("UPDATE accounts SET gl_code = '3100-002' WHERE id = ?", (SPARE,))
patch(rent, account_id=MAIN)
patch(rent, account_id=SPARE)
check("...its bank line follows a bank account that has a code", short(rent)[1][0] == "3100-002", short(rent))
patch(rent, account_id=MAIN)
run("UPDATE accounts SET gl_code = NULL WHERE id = ?", (SPARE,))
check("...and back", short(rent)[1][0] == "3100-001")

# =============================== the fill order ===============================
F = "2027-04"
# (2) an earlier payment of the same type with the same description
inet1 = add("Internet bill", f"{F}-02", 150, entry=BOOKED("6500-01"))["id"]
inet2 = add("internet BILL ", f"{F}-09", 160)["id"]
v = view(inet2)
check("(2) an earlier payment of the same type and description: booked to the same account, for its own amount",
      short(inet2) == [("6500-01", 160.0, 0.0, "booked"), ("3100-001", 0.0, 160.0, "bank")], short(inet2))
check("...each filled line says where it came from", all(r["fill_source"] == "same" for r in lines(inet2))
      and v["lines"][0]["source_note"].startswith("Filled from an earlier Other payment with the same description: Internet bill, April 2027"),
      v["lines"][0]["source_note"])
check("...and Add payment shows the same before it is saved", j("get", f"/api/entry/suggest?entity={EXA}&category=other&direction=out"
      f"&description=Internet%20bill&account_id={MAIN}&due_date={F}-20&amount=170")["lines"][0] == {"code": "6500-01", "description": None,
                                                                                                   "debit": 170.0, "credit": 0.0, "role": "booked"})
inet_split = add("Internet bill", f"{F}-12", 100, entry=SPLIT(("6500-01", 80), ("6900-02", 20), ("3100-001", None, 100)))["id"]
inet3 = add("Internet bill", f"{F}-19", 120)["id"]
check("...the latest earlier payment's lines, a split copied as it was (not changed to the amount)",
      short(inet3) == [("6500-01", 80.0, 0.0, "line"), ("6900-02", 20.0, 0.0, "line"), ("3100-001", 0.0, 100.0, "line")]
      and any("add up to RM 100.00, but the payment is RM 120.00" in n["text"] for n in view(inet3)["notes"]), short(inet3))
other_type = add("Internet bill", f"{F}-20", 130, category="utilities")["id"] if q(
    "SELECT 1 FROM payment_types WHERE key = 'utilities' AND active = 1 AND direction = 'out'") else None
if other_type:
    check("...never from another type's payment", lines(other_type) == [])
nothing = add("A one-off courier", f"{F}-21", 25)["id"]
check("(4) nothing like it before: no lines, nothing guessed", lines(nothing) == [] and view(nothing)["mode"] == "none")
typed = add("Internet bill", f"{F}-22", 140, entry=BOOKED("6900-02"))["id"]
check("Add payment's lines chosen by hand are kept as chosen, as typed", short(typed)[0][0] == "6900-02"
      and all(r["fill_source"] == "typed" for r in lines(typed)))
none_chosen = add("Internet bill", f"{F}-23", 140, entry={"mode": "none"})["id"]
check("...and Not yet chosen there fills nothing", lines(none_chosen) == [])
# a split copied from a payment paid from another bank keeps that bank's code: said, never changed
run("UPDATE accounts SET gl_code = '3100-002' WHERE id = ?", (SPARE,))
add("Made-up levy", f"{F}-03", 300, entry=SPLIT(("6300-01", 300), ("3100-001", None, 300)))
levy = add("Made-up levy", f"{F}-24", 300, account=SPARE)["id"]
other_bank = ("Line 2 is on 3100-001 Bank Main, the account code of Main, but the payment is paid from Spare (3100-002).")
check("a split filled from a payment paid from another bank: copied as it was, and said",
      short(levy) == [("6300-01", 300.0, 0.0, "line"), ("3100-001", 0.0, 300.0, "line")]
      and {"kind": "bank_other", "text": other_bank} in view(levy)["notes"], view(levy)["notes"])
sg = j("get", f"/api/entry/suggest?entity={EXA}&category=other&direction=out&description=Made-up%20levy&account_id={SPARE}&due_date={F}-25&amount=300")
check("...and Add payment says it before it is saved", {"kind": "bank_other", "text": other_bank} in sg.get("notes", []), sg)
check("...but not for a payment paid from that same bank", not j("get", f"/api/entry/suggest?entity={EXA}&category=other&direction=out"
      f"&description=Made-up%20levy&account_id={MAIN}&due_date={F}-25&amount=300").get("notes"))
run("UPDATE accounts SET gl_code = NULL WHERE id = ?", (SPARE,))

# (1) the same recurring payment's lines, before (2)
j("post", "/api/payees", json={"entity_id": EXA, "name": "Office Cleaning", "category": "other", "desc_template": "Office cleaning",
                               "amount": 300, "amount_varies": 0, "month_offset": 0, "due_day": 10, "account_id": MAIN})
cleaning = q("SELECT id FROM payees WHERE name = 'Office Cleaning'")[0]["id"]
j("post", "/api/months/open", json={"entity_id": EXA, "month": "2027-05"})
c1 = q("SELECT id FROM payments WHERE payee_id = ? AND month = '2027-05'", (cleaning,))[0]["id"]
check("(a recurring payment's first month: nothing before it)", lines(c1) == [])
patch(c1, entry=BOOKED("6200-01"))
oneoff = add("Office cleaning", "2027-05-20", 90, entry=BOOKED("6900-02"))["id"]  # same type and description, and later
j("post", "/api/months/open", json={"entity_id": EXA, "month": "2027-06"})
c2 = q("SELECT id FROM payments WHERE payee_id = ? AND month = '2027-06'", (cleaning,))[0]["id"]
check("(1) month set-up: the same recurring payment's last lines win over a later one with the same description",
      short(c2) == [("6200-01", 300.0, 0.0, "booked"), ("3100-001", 0.0, 300.0, "bank")]
      and all(r["fill_source"] == "recurring" for r in lines(c2))
      and lines(c2)[0]["fill_note"].startswith("Filled from the same recurring payment: Office cleaning, May 2027"), lines(c2))

# (3) the lines of the latest SQL voucher linked to such an earlier payment


def packet(rows):
    def attrs(r):
        return " ".join('%s="%s"' % (k, v) for k, v in r.items())
    return ('<?xml version="1.0" standalone="yes"?><DATAPACKET Version="2.0"><METADATA><FIELDS/><PARAMS/></METADATA><ROWDATA>'
            + "".join("<ROW %s/>" % attrs(r) for r in rows) + "</ROWDATA></DATAPACKET>")


_key = [700]


def voucher(no_, amount, when, desc, code="", kind="PV"):
    _key[0] += 1
    money_in = kind == "OR"
    row = {"DOCKEY": str(_key[0]), "DOCNO": no_, "DOCTYPE": kind, "DOCDATE": when.replace("-", ""), "DESCRIPTION": desc,
           "DOCAMT": f"{amount:.2f}", "CANCELLED": "FALSE", "PAYMENTMETHODDESC": "BANK", "DR": f"{amount if money_in else 0:.2f}",
           "CR": f"{0 if money_in else amount:.2f}"}
    if code:
        row["CODE"] = code
    return row


def paste(rows):
    pre = j("post", "/api/sql/preview", json={"entity_id": EXA, "text": packet(rows)})
    return j("post", "/api/sql/apply", json={"token": pre["token"], "header_row": pre["header_row"], "mapping": pre["mapping"], "links": {}})


def entry_id(doc):
    return q("SELECT id FROM sql_entries WHERE doc_no = ? ORDER BY id DESC LIMIT 1", (doc,))[0]["id"]


def sql_lines(doc_no, when, lns):
    """SQL's account lines for a voucher, as its GL Journal of Transaction gives them (ledger_docs and ledger_lines)."""
    imp = run("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'journal.xml', ?, 0, 0)", (EXA, db.now()))
    b = run("""INSERT INTO ledger_batches (entity_id, origin, report, sql_import_id, read_at) VALUES (?, 'sql', 'journal', ?, ?)""",
            (EXA, imp, db.now()))
    dr, cr = sum(x[1] for x in lns), sum(x[2] for x in lns)
    d = run("""INSERT INTO ledger_docs (entity_id, origin, doc_no, doc_key, doc_date, book, description, dr_sen, cr_sen, line_count,
               fingerprint, batch_id) VALUES (?, 'sql', ?, ?, ?, 'bank', 'made up', ?, ?, ?, ?, ?)""",
            (EXA, doc_no, doc_no.upper(), when, dr, cr, len(lns), f"fp-{doc_no}", b))
    for i, (code, d_sen, c_sen) in enumerate(lns, 1):
        run("INSERT INTO ledger_lines (doc_id, entity_id, seq, account_code, description, dr_sen, cr_sen) VALUES (?, ?, ?, ?, 'SQL line', ?, ?)",
            (d, EXA, i, code, d_sen, c_sen))


S = "2027-07"
repair1 = add("Aircond repair", f"{S}-03", 700, entry={"mode": "none"})["id"]
paste([voucher("PV-7001", 700, f"{S}-03", "AIRCOND REPAIR JULY")])
j("post", f"/api/sql/entries/{entry_id('PV-7001')}", json={"payment_id": repair1})
sql_lines("PV-7001", f"{S}-03", [("6400-01", 70000, 0), ("3100-001", 0, 70000)])
repair2 = add("Aircond repair", f"{S}-20", 650)["id"]
check("(3) no earlier lines: the latest SQL voucher linked to such a payment gives them, booked to its other account for this amount",
      short(repair2) == [("6400-01", 650.0, 0.0, "booked"), ("3100-001", 0.0, 650.0, "bank")]
      and all(r["fill_source"] == "sql" for r in lines(repair2))
      and lines(repair2)[0]["fill_note"].startswith("Filled from SQL PV-7001, linked to Aircond repair, July 2027, our no. PV2707-"), lines(repair2))
pay1 = add("Monthly statutory", f"{S}-04", 2400, entry={"mode": "none"})["id"]
paste([voucher("PV-7002", 2400, f"{S}-04", "STATUTORY JULY")])
j("post", f"/api/sql/entries/{entry_id('PV-7002')}", json={"payment_id": pay1})
sql_lines("PV-7002", f"{S}-04", [("6300-01", 130000, 0), ("2100-01", 110000, 0), ("3100-001", 0, 240000)])
pay2 = add("Monthly statutory", f"{S}-21", 2500)["id"]
check("...an SQL voucher of more than two lines is copied as it was, saying so",
      short(pay2) == [("6300-01", 1300.0, 0.0, "line"), ("2100-01", 1100.0, 0.0, "line"), ("3100-001", 0.0, 2400.0, "line")]
      and lines(pay2)[0]["description"] == "SQL line" and lines(pay2)[0]["fill_source"] == "sql", short(pay2))
check("...an earlier payment's own lines come before an SQL voucher's", short(add("Aircond repair", f"{S}-25", 10)["id"])[0][0] == "6400-01"
      and lines(q("SELECT MAX(id) AS m FROM payments")[0]["m"])[0]["fill_source"] == "same")

# =============================== every route fills ===============================
R = "2027-09"


def route(name, do, source="same", month=None):
    """Runs a route that creates payments: each one it makes (in month, when given) has its lines filled, saying from where."""
    was = {r["id"] for r in q("SELECT id FROM payments")}
    do()
    pays = [r["id"] for r in q("SELECT id FROM payments WHERE entity_id = ?" + (" AND month = ?" if month else ""), (EXA,) + ((month,) if month else ()))
            if r["id"] not in was]
    ok = bool(pays) and all(lines(p) and all(x["fill_source"] == source and x["fill_note"] for x in lines(p)) for p in pays)
    check(f"{name}: the payment it creates gets its lines filled, saying from where", ok, [(p, lines(p)) for p in pays])
    return pays


route("Add payment", lambda: add("Internet bill", f"{R}-02", 155))
route("Month set-up", lambda: j("post", "/api/months/open", json={"entity_id": EXA, "month": R}), "recurring")
add("Security", f"{R}-01", 900, entry=BOOKED("6900-02"))
route("A recurring payment saved into a month set up", lambda: j("post", "/api/payees", json={
    "entity_id": EXA, "name": "Security Guard", "category": "other", "desc_template": "Security", "amount": 900, "amount_varies": 0,
    "month_offset": 0, "due_day": 15, "account_id": MAIN}), month=R)
check("...its payments in months before any like it get none (nothing earlier to fill from)",
      not [p for p in q("SELECT id FROM payments WHERE description = 'Security' AND month < ?", (R,)) if lines(p["id"])])
guard = q("SELECT id FROM payees WHERE name = 'Security Guard'")[0]["id"]
gp = q("SELECT id FROM payments WHERE payee_id = ? AND month = ?", (guard, R))[0]["id"]
j("delete", f"/api/payments/{gp}", json={})
check("removing a payment removes its lines", lines(gp) == [] or q("SELECT 1 FROM payments WHERE id = ?", (gp,)))
route("A recurring payment's Add to month", lambda: j("post", f"/api/payees/{guard}/add-to-month", json={"month": R}))
add("Parking from the bank", f"{R}-01", 10, entry=BOOKED("6600-01"))
add("Tolls from the bank", f"{R}-01", 10, entry=BOOKED("6600-01"))
sid = run("INSERT INTO statements (account_id, month, opening, closing, imported_at, check_ok) VALUES (?, ?, 10000, 9000, ?, 1)",
          (MAIN, R, db.now()))
_line = [0]


def bank_line(amount_, txn_day, desc="EXAMPLE TRANSFER"):
    _line[0] += 1
    return run("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance) VALUES (?, ?, ?, ?, ?, 0)",
               (sid, _line[0], txn_day, desc, amount_))


l1, l2 = bank_line(-41, f"{R}-06"), bank_line(-52, f"{R}-07")
made = route("A bank line's Create payment", lambda: j("post", f"/api/statement-lines/{l1}", json={"create_payment": {"description": "Parking from the bank"}}))
check("...for the line's amount", short(made[0]) == [("6600-01", 41.0, 0.0, "booked"), ("3100-001", 0.0, 41.0, "bank")], short(made[0]))
route("The review screen's Create payment", lambda: j("post", "/api/recon/apply", json={
    "entity_id": EXA, "statement_id": sid, "checked": True, "rows": [{"line_id": l2, "create_payment": {"description": "Tolls from the bank"}}]}))
# an SQL entry's payee: the code of the supplier SQL names
paste([voucher("PV-9001", 500, f"{R}-03", "SUPPLIER INVOICE 1", "400-S001")])
check("(the SQL entries keep the supplier's code)", q("SELECT code FROM sql_entries WHERE doc_no = 'PV-9001'")[0]["code"] == "400-S001")
first = j("post", f"/api/sql/entries/{entry_id('PV-9001')}", json={"create_payment": {}})
p_first = q("SELECT payment_id FROM sql_entries WHERE doc_no = 'PV-9001'")[0]["payment_id"]
patch(p_first, entry=BOOKED("6700-01"))
paste([voucher("PV-9002", 610, f"{R}-11", "SUPPLIER INVOICE 2", "400-S001"), voucher("PV-9003", 620, f"{R}-12", "SUPPLIER INVOICE 3", "400-S001"),
       voucher("PV-9004", 630, f"{R}-13", "SUPPLIER INVOICE 4", "400-S001")])
made = route("An SQL entry's Create payment (the same payee: SQL's supplier code)", lambda: j("post", f"/api/sql/entries/{entry_id('PV-9002')}",
                                                                                              json={"create_payment": {}}))
check("...says it is the same payee", "with the same payee" in lines(made[0])[0]["fill_note"] and short(made[0])[0] == ("6700-01", 610.0, 0.0, "booked"),
      lines(made[0]))
route("Create payments (all)", lambda: j("post", "/api/sql/entries/create-all", json={"entity_id": EXA}))

# =============================== filed months ===============================
FILED = "2027-10"
j("post", "/api/months/open", json={"entity_id": EXA, "month": FILED})
fp = add("Internet bill", f"{FILED}-02", 150, month=FILED)["id"]
before = lines(fp)
j("post", "/api/months/close", json={"entity_id": EXA, "month": FILED, "closed": True})
r = call("patch", f"/api/payments/{fp}", json={"entry": BOOKED("6900-02")})
check("a filed month's lines are read only, refused by the server with the month's words",
      r.status_code == 400 and "is filed for EXA" in r.get_json()["error"] and lines(fp) == before, r.get_json())
check("...the dialog still shows them", view(fp)["lines"] and view(fp)["mode"] == "booked")
n_lines = len(q("SELECT * FROM payment_lines"))
r = call("post", f"/api/statement-lines/{bank_line(-9, f'{R}-20')}", json={"create_payment": {"description": "Parking from the bank", "month": FILED}})
check("a refused creation (a bank line's payment into the filed month) fills nothing", r.status_code == 400
      and len(q("SELECT * FROM payment_lines")) == n_lines, r.get_json())
j("post", "/api/months/close", json={"entity_id": EXA, "month": FILED, "closed": False})

# a signed-off bank month: lines change nothing in it, so they stay editable
SO = "2027-11"
sop = add("Signed-off month bill", f"{SO}-03", 75, entry=BOOKED("6900-02"))["id"]
patch(sop, paid_date=f"{SO}-04")
so_st = run("INSERT INTO statements (account_id, month, opening, closing, imported_at, check_ok) VALUES (?, ?, 0, -75, ?, 1)", (MAIN, SO, db.now()))
run("""INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, payment_id, status)
       VALUES (?, 1, ?, 'EXAMPLE BILL', -75, -75, ?, 'matched')""", (so_st, f"{SO}-04", sop))
run("UPDATE statements SET reconciled_at = ?, reconciled_how = 'test' WHERE id = ?", (db.now(), so_st))
locked = call("patch", f"/api/payments/{sop}", json={"amount": 80})
check("(the signed-off month locks the payment's amount)", locked.status_code == 400, locked.get_json())
check("...but its account lines can still change", call("patch", f"/api/payments/{sop}", json={"entry": BOOKED("6600-01")}).status_code == 200
      and short(sop)[0][0] == "6600-01")

# =============================== Undo ===============================
U = "2027-12"
up = add("Undo check", f"{U}-03", 400, entry=BOOKED("6900-02"))["id"]
was = lines(up)
r = patch(up, entry=SPLIT(("6900-02", 300), ("6600-01", 100), ("3100-001", None, 400)))
check("a save of lines alone offers an Undo", bool(r.get("undo", {}).get("offers")), r)
j("post", "/api/undo", json={"offers": r["undo"]["offers"]})
check("...which puts them back exactly, with their ids", lines(up) == was, (was, lines(up)))
r = patch(up, entry={"mode": "none"})
j("post", "/api/undo", json={"offers": r["undo"]["offers"]})
check("...a removal of lines too", lines(up) == was)
und = add("Added by mistake", f"{U}-04", 50, entry=BOOKED("6900-02"))
j("post", "/api/undo", json={"offers": und["undo"]["offers"]})
check("Undo of a payment added: its lines go with it", not q("SELECT 1 FROM payments WHERE id = ?", (und["id"],)) and lines(und["id"]) == [])
filled_add = add("Internet bill", f"{U}-05", 99)
check("(a payment added with lines filled offers its Undo)", bool(filled_add.get("undo")) and lines(filled_add["id"]), filled_add)
und2 = add("Added then booked", f"{U}-06", 60, entry={"mode": "none"})
patch(und2["id"], entry=BOOKED("6900-02"))
r = call("post", "/api/undo", json={"offers": und2["undo"]["offers"]})
check("...refused when lines were saved on it since", r.status_code == 409 and "Account lines were saved on this payment since" in r.get_json()["error"]
      and q("SELECT 1 FROM payments WHERE id = ?", (und2["id"],)), r.get_json())
und3 = add("Added then changed", f"{U}-07", 60, entry=BOOKED("6900-02"))
patch(und3["id"], entry=BOOKED("6600-01"))
r = call("post", "/api/undo", json={"offers": und3["undo"]["offers"]})
check("...or changed since", r.status_code == 409 and "changed again since" in r.get_json()["error"], r.get_json())
j("post", "/api/months/close", json={"entity_id": EXA, "month": "2027-05", "closed": True})
r = patch(c1, 400, entry=BOOKED("6900-02"))
up2 = add("Undo in a month filed later", "2027-06-03", 30, entry=BOOKED("6900-02"), month="2027-06")["id"]
r = patch(up2, entry=BOOKED("6600-01"))
j("post", "/api/months/close", json={"entity_id": EXA, "month": "2027-06", "closed": True})
u = call("post", "/api/undo", json={"offers": r["undo"]["offers"]})
check("...and an Undo of lines in a month filed since is refused", u.status_code in (400, 409) and "filed" in u.get_json()["error"]
      and short(up2)[0][0] == "6600-01", u.get_json())
for m in ("2027-05", "2027-06"):
    j("post", "/api/months/close", json={"entity_id": EXA, "month": m, "closed": False})

# =============================== the records around them ===============================
code_id = q("SELECT id FROM gl_accounts WHERE entity_id = ? AND code = '6200-01'", (EXA,))[0]["id"]
con = db.connect()
used = masters.usage(con, "gl_accounts", code_id)
con.close()
check("Setup's chart: a code the lines use says so", any(w in ("account lines on payments", "account line on a payment") for w, n in used), used)
r = call("delete", f"/api/setup/gl_accounts/{code_id}", json={"reason": "test: try to delete a used code"})
check("...and can't be deleted", r.status_code == 409, (r.status_code, r.get_json()))
r = call("patch", f"/api/setup/gl_accounts/{code_id}", json={"code": "6200-99", "reason": "test: try to change a used code"})
check("...nor its code changed", r.status_code in (400, 409) and q("SELECT code FROM gl_accounts WHERE id = ?", (code_id,))[0]["code"] == "6200-01",
      (r.status_code, r.get_json()))
trail = q("""SELECT r.op, t.action FROM audit_row r JOIN audit_tx t ON t.token = r.token WHERE r.tbl = 'payment_lines' AND r.row_key = ?""",
          (str(lines(rent)[0]["id"]),))
check("the audit trail records each line's changes", trail and trail[0]["op"] == "insert", trail)
con = db.connect()
top = con.execute("SELECT MAX(id) FROM audit_row").fetchone()[0]
con.close()
patch(rent, entry=BOOKED("6900-02"))
con = db.connect()
ent = con.execute("SELECT * FROM entities WHERE id = ?", (EXA,)).fetchone()
groups = packcheck._changes(con, ent, M, top, None)
con.close()
check("the audit pack's change check counts a change of lines under the payment", any(r["tbl"] == "payment_lines" for r in groups["payments"]),
      [r["tbl"] for r in groups["payments"]])

# a company kept here gets none
kp = j("post", "/api/payments", json={"entity_id": EXK, "month": M, "description": "Internet bill", "category": "other", "direction": "out",
                                       "due_date": f"{M}-09", "amount": 150, "entry": BOOKED("6500-01")})["id"]
check("a company kept here: no lines, none filled, none shown", lines(kp) == [] and view(kp) is None)
r = call("patch", f"/api/payments/{kp}", json={"entry": BOOKED("6500-01")})
check("...and none taken", r.status_code == 400 and lines(kp) == [], r.get_json())

# =============================== nothing reaches Books, the Overview, Next up, the bell or search ===============================
READS = [f"/api/books/trial-balance?entity={EXA}&from=2027-01-01&to=2027-12-31", f"/api/books/profit-and-loss?entity={EXA}&from=2027-01-01&to=2027-12-31",
         f"/api/books/balance-sheet?entity={EXA}&to=2027-12-31", f"/api/books/ledger?entity={EXA}&from=2027-01-01&to=2027-12-31&account=6100-01",
         f"/api/overview?month={M}", f"/api/next?entity_id={EXA}", "/api/next", "/api/events/count", "/api/events",
         f"/api/search?q=6100-01&entity_id={EXA}", f"/api/search?q=Rent&entity_id={EXA}"]


def reads():
    out = {}
    for path in READS:
        r = call("get", path)
        out[path] = (r.status_code, r.get_json())
    return out


before = reads()
patch(rent, entry=SPLIT(("6100-01", 600), ("6200-01", 600), ("3100-001", None, 1200)))
patch(inet1, entry=BOOKED("6100-01"))
after = reads()
diff = [p for p in READS if before[p] != after[p]]
check("Books, the Overview, Next up, the bell and search read the same before and after lines are saved", not diff,
      [(p, json.dumps(before[p])[:300], json.dumps(after[p])[:300]) for p in diff])
src = Path(__file__).resolve().parents[1] / "hrp"
readers = [f for f in ("books.py", "booksexcel.py", "finstatements.py", "bookcharts.py", "overview.py", "nextup.py", "events.py", "search.py",
                       "ledger.py", "sqlgl.py", "statutory.py", "receivables.py", "partybook.py", "reports.py", "auditpack.py")
           if "payment_lines" in (src / f).read_text(encoding="utf-8") or "acctlines" in (src / f).read_text(encoding="utf-8")]
check("...none of what they read names the account lines", not readers, readers)
check("SQL's books (ledger_docs, ledger_lines) hold nothing made here", not q("SELECT 1 FROM ledger_docs WHERE origin = 'here'"))

# =============================== Add payment's fill never shows pay or zakat figures, nor is logged ===============================
# Add payment opens from the Overview too, which never shows a pay or zakat amount: the accounts and where they came from show, the
# amounts don't (they are copied when the payment is saved).
PZ = "2028-01"
add("Salary Made Up Person", f"{PZ}-25", 4500, category="salary",
    entry=SPLIT(("6300-01", 4500), ("2100-01", None, 495), ("3100-001", None, 4005)))
sg = j("get", f"/api/entry/suggest?entity={EXA}&category=salary&direction=out&description=Salary%20Made%20Up%20Person&account_id={MAIN}"
       f"&due_date=2028-02-25&amount=")
check("Add payment's fill from an earlier salary: its accounts and where they came from, never its figures",
      sg["mode"] == "split" and [x["code"] for x in sg["lines"]] == ["6300-01", "2100-01", "3100-001"]
      and all(x["debit"] is None and x["credit"] is None for x in sg["lines"]) and sg.get("amounts_hidden") is True
      and not any(w in json.dumps(sg) for w in ("4500", "495", "4005")), sg)
add("Zakat made up for staff", f"{PZ}-20", 112.5, entry=SPLIT(("2100-02", 112.5), ("3100-001", None, 112.5)))
sg = j("get", f"/api/entry/suggest?entity={EXA}&category=other&direction=out&description=Zakat%20made%20up%20for%20staff&account_id={MAIN}"
       f"&due_date=2028-02-20&amount=")
check("...nor an earlier zakat payment's", sg["mode"] == "split" and all(x["debit"] is None and x["credit"] is None for x in sg["lines"])
      and "112.5" not in json.dumps(sg), sg)
# a company with one person on its payroll, or none known (no payroll check, no salaried recurring payment here): its EPF is
# that person's deductions, so its figures don't show either (owner, 18 December; one_person_statutory_test)
add("EPF made up for staff", f"{PZ}-15", 987.65, entry=SPLIT(("2100-01", 987.65), ("3100-001", None, 987.65)))
sg = j("get", f"/api/entry/suggest?entity={EXA}&category=other&direction=out&description=EPF%20made%20up%20for%20staff&account_id={MAIN}"
       f"&due_date=2028-02-15&amount=")
check("...nor an earlier EPF payment's where the head count isn't known", sg["mode"] == "split" and sg.get("amounts_hidden") is True
      and all(x["debit"] is None and x["credit"] is None for x in sg["lines"]) and "987.65" not in json.dumps(sg), sg)
sg = j("get", f"/api/entry/suggest?entity={EXA}&category=other&direction=out&description=Internet%20bill&account_id={MAIN}&due_date=2028-02-20&amount=")
check("...other payments' figures still show", sg.get("amounts_hidden") is False and sg["lines"][0]["debit"] is not None, sg)
from hrp.app import quiet_search  # noqa: E402
line = '127.0.0.1 - - [11/Dec/2026 10:00:00] "GET /api/entry/suggest?entity=1&category=salary&description=Salary+Made+Up+Person&amount=4005 HTTP/1.1" 200 -'
check("the console's request line for Add payment's fill leaves out what was typed (a name, a pay figure)",
      quiet_search(line) == '127.0.0.1 - - [11/Dec/2026 10:00:00] "GET /api/entry/suggest HTTP/1.1" 200 -', quiet_search(line))

# =============================== the page ===============================
month = j("get", f"/api/month?entity={EXA}&month={M}")
rent_row = next(p for p in month["payments"] if p["id"] == rent)
patch(rent, entry=BOOKED("6100-01"))
moved = add("Moved to the spare account", f"{M}-08", 500, entry=BOOKED("6100-01"))["id"]
patch(moved, account_id=SPARE)  # Spare has no account code: the bank's line stays on Main's
month = j("get", f"/api/month?entity={EXA}&month={M}")
fx = tmp / "fixture.json"
sugg = f"/api/entry/suggest?entity={EXA}&category=other&direction=out&description=Internet+bill&account_id={MAIN}&due_date=&amount="
fx.write_text(json.dumps({"exa": EXA, "month": M, "pay": rent, "moved": moved, "sugg": sugg, "routes": {
    "/api/meta": j("get", "/api/meta"), f"/api/month?entity={EXA}&month={M}": month, f"/api/next?entity_id={EXA}": j("get", f"/api/next?entity_id={EXA}"),
    f"/api/entry/chart?entity={EXA}": j("get", f"/api/entry/chart?entity={EXA}"),
    sugg: j("get", f"/api/entry/suggest?entity={EXA}&category=other&direction=out&description=Internet%20bill&account_id={MAIN}&due_date={R}-28")}}),
    encoding="utf-8")
PROBE = r"""
const fs = require("fs"), vm = require("vm");
const [appPath, fxPath] = process.argv.slice(2);
const fx = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const els = {}, posts = [];
const el = id => els[id] ||= { id, innerHTML: "", value: "", checked: false, hidden: id === "drawer", textContent: "", dataset: {}, classList: { add() {}, remove() {}, toggle() {} },
  setAttribute() {}, getAttribute() { return null; }, focus() {}, scrollIntoView() {}, remove() { delete els[id]; }, querySelectorAll() { return []; },
  querySelector() { return null; }, addEventListener() {}, contains() { return false; }, validity: { valid: true } };
const listeners = {};
const document = { querySelector: s => /^#[\w-]+$/.test(s) ? el(s.slice(1)) : null, addEventListener(k, f) { (listeners[k] ||= []).push(f); }, activeElement: null,
  getElementById: id => els[id] || null };
async function fetch(path, init = {}) {
  if (init.method && init.method !== "GET") { posts.push([path, JSON.parse(init.body)]); return { ok: true, status: 200, json: async () => ({ id: 9999, ok: true }) }; }
  let r = fx.routes[path];
  if (r === undefined && path.startsWith("/api/entry/suggest")) r = fx.routes[fx.sugg];
  if (r === undefined) return { ok: false, status: 404, json: async () => ({ error: "not stubbed: " + path }) };
  return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(r)) };
}
const ctx = vm.createContext({ document, fetch, FormData: class {}, console, setTimeout, clearTimeout, URLSearchParams, Date,
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: {} });
const run = code => vm.runInContext(code, ctx);
const pause = () => new Promise(r => setTimeout(r, 400));
const fire = (kind, target) => { for (const f of listeners[kind] || []) f({ target }); };
const out = {};
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  await pause();
  run(`state.view = "entity"; state.entity = ${fx.exa}; state.month = "${fx.month}"; state.day = dayKey(); state.addr = { all: false, id: null, params: {} }; state.reg = null`);
  await run("render()");
  run(`openPayment(${fx.pay})`); await pause();
  out.dialog = el("drawer").innerHTML; out.en = el("pd-en").innerHTML;
  out.dirty0 = run("enDirty()");
  run(`enClick({ enK: "pd", enMode: "split" })`);
  out.split = el("pd-en").innerHTML; out.dirty1 = run("enDirty()");
  run(`state.pay.entry.lines[0].debit = "700.00"; state.pay.entry.lines.push({ account: "6200-01 · Cleaning", description: "", debit: "500.00", credit: "", note: null }); enRefresh("pd")`);
  out.sum = el("pd-en-sum").innerHTML;
  el("pf-amount").value = String(fx.routes[`/api/month?entity=${fx.exa}&month=${fx.month}`].payments.find(p => p.id === fx.pay).amount);
  await run("paySave()");
  out.patched = posts.filter(p => p[0] === `/api/payments/${fx.pay}`).map(p => p[1]);
  await run("closeDrawer(true)");
  run(`openPayment(${fx.moved})`); await pause();
  out.moved = el("pd-en").innerHTML;
  await run("closeDrawer(true)");
  run(`openPayment(${fx.pay})`); await pause();
  // as after a Save of a split: the draft is the split saved. Then an Undo puts the two booked lines back and redraws the same dialog.
  run(`state.pay.entry = enDraft({ mode: "split", lines: [{ code: "6100-01", name: "Rent", debit: 600, credit: 0, role: "line" },
    { code: "6200-01", name: "Cleaning", debit: 600, credit: 0, role: "line" }, { code: "3100-001", name: "Bank Main", debit: 0, credit: 1200, role: "line" }] }, ${fx.exa});
    state.pay.entry0 = JSON.stringify(enPayload(state.pay.entry))`);
  run(`openPayment(${fx.pay})`); await pause();
  out.undone = el("drawer").innerHTML.split('id="pd-en"')[1] || ""; out.undoneDirty = run("enDirty()");
  await run("closeDrawer(true)");
  await run("addPaymentDrawer()"); await pause();
  el("ap-desc").value = "Internet bill"; el("ap-cat").value = run("npDefault('out')");
  run("npEntrySuggest()"); await pause();
  out.np = el("np-en").innerHTML;
  await run("npSave()"); out.posted = posts.filter(p => p[0] === "/api/payments").map(p => p[1]);
  await run("addPaymentDrawer()"); await pause();
  el("ap-desc").value = "Internet bill"; el("ap-cat").value = run("npDefault('out')");
  run("npEntrySuggest()"); await pause();
  run(`enClick({ enK: "np", enMode: "none" })`);
  await run("npSave()"); out.posted2 = posts.filter(p => p[0] === "/api/payments").map(p => p[1]);
  process.stdout.write(JSON.stringify(out));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""
probe = tmp / "probe.js"
probe.write_text(PROBE, encoding="utf-8")
res = subprocess.run([shutil.which("node"), str(probe), app_bundle(tmp / "app.js"), str(fx)], capture_output=True, text=True, encoding="utf-8", timeout=120)
o = json.loads(res.stdout) if res.returncode == 0 and res.stdout.strip() else None
check("the page script ran", o is not None, res.stderr[-1200:])
if o:
    check("the payment dialog shows Account lines: Booked to, its account, the two lines and the totals",
          "Account lines" in o["en"] and 'aria-pressed="true">Booked to one account' in o["en"] and 'value="6100-01 · Rent"' in o["en"]
          and "3100-001 · Bank Main" in o["en"] and "<dt>Difference</dt><dd>RM 0.00</dd>" in o["en"], o["en"][:1500])
    check("...nothing unsaved until a line changes; Split opens the grid with the two lines", o["dirty0"] is False and o["dirty1"] is True
          and 'id="pd-en-a-1"' in o["split"] and 'data-en-add="1"' in o["split"], o["split"][:600])
    check("...the split's grid uses the app's field boxes, each cell marked for the stacked layout, with words seen only there",
          'class="tbl-wrap en-wrap"' in o["split"] and 'id="pd-en-a-0" class="cell"' in o["split"] and 'id="pd-en-dr-0" class="cell num"' in o["split"]
          and '<td class="en-c-a"><span class="en-lab" aria-hidden="true">Line 1 · Account</span>' in o["split"]
          and '<td class="num en-c-dr"><span class="en-lab" aria-hidden="true">Debit</span>' in o["split"]
          and '<td class="num en-c-cr"><span class="en-lab" aria-hidden="true">Credit</span>' in o["split"]
          and 'aria-label="Line 1 debit"' in o["split"] and '<th scope="col" class="en-c-x">' in o["split"], o["split"][:900])
    # the layout itself (the dialog's narrow column, Add payment and a phone): read from the style sheet, as the probe draws no boxes
    css = (Path(__file__).resolve().parents[1] / "static" / "app.css").read_text(encoding="utf-8")
    block = css.split("@container en (max-width: 859px) {")[1].split("\n}")[0] if "@container en (max-width: 859px) {" in css else ""
    check("...laid out for the room its section has, wherever it sits: a table only when an account, a description and two "
          "amounts fit side by side", ".en { container: en / inline-size; }" in css and ".en-edit { table-layout: fixed; }" in css
          and ".en-edit th.num { width: 9.75rem; }" in css and 'grid-template-areas: "a" "d" "dr" "cr"' in css, css.count("en-edit"))
    check("...else each line a small block: account on its own row, the description, then Debit and Credit side by side",
          'grid-template-areas: "a a" "d d" "dr cr"' in block and "grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);" in block and ".en-edit thead { position: absolute;" in block
          and ".en-lab { display: block;" in block, block[:600])
    check("...never scrolled sideways, and 16px text in its fields on a phone", "min-width: 600px" not in css.split("/* Account lines on a payment")[1].split(".en-filled")[0]
          and ".en-edit input.cell { font-size: 16px; min-height: 40px; }" in css)
    check("...after an Undo of a save of lines, with the dialog open, it shows the lines saved now, not the ones undone",
          'aria-pressed="true">Booked to one account' in o["undone"] and 'id="pd-en-a-0"' not in o["undone"] and o["undoneDirty"] is False,
          o["undone"][:800])
    check("a payment moved to a bank account with no code: the preview shows the code its bank line is still on, and says so",
          "<td>3100-001 · Bank Main</td>" in o["moved"] and "still on 3100-001 · Bank Main, but the payment is now paid from Spare" in o["moved"]
          and "can&#39;t be made" not in o["moved"], o["moved"][:1500])
    check("...the running totals say a split that doesn't balance", "The lines don&#39;t balance" in o["sum"], o["sum"][:600])
    check("...Save sends the lines with the details", o["patched"] and o["patched"][-1].get("entry", {}).get("mode") == "split"
          and len(o["patched"][-1]["entry"]["lines"]) == 3, o["patched"])
    check("Add payment shows the lines it would fill, saying where they came from", "Filled from an earlier Other payment" in o["np"]
          and 'aria-pressed="true">Booked to one account' in o["np"], o["np"][:1200])
    check("...and sends none when they weren't changed (the server fills them the same way)", o["posted"] and "entry" not in o["posted"][0], o["posted"])
    check("...but sends a choice made by hand", len(o["posted2"]) == 2 and o["posted2"][1].get("entry") == {"mode": "none"}, o["posted2"])

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "account_lines_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
