"""Slice 7: the statutory accounts' new kinds, Net salaries payable and Zakat (update 45 and hrp/statutory.py), on
made-up records only.

A records file made at update 44 has a statutory account (EPF) confirmed for a made-up company kept in SQL; update 45
makes the table again so its kind may also be 'net' or 'zakat', keeping the row, its id and its history, with the audit
trail whole. The chart then suggests the net salaries payable (by its name: SALARY with PAYABLE, due by the 7th) and the
zakat payable, added one at a time with Use this account. A payroll journal (salary expense against the net pay, EPF
and zakat payables, no bank line) runs January to April; the net pay of January is paid in full on time, February's
late, March's short and April's never: the paid-in-full check says so month by month. Next up's rule 14 names the
net pay months with no amount (a salary is one person's pay), and zakat's with none either (4 December), opens Statutory payables on the month, and says nothing
of a month whose salary payment is entered and not paid yet. Months the journal kept doesn't reach are Not covered,
never judged; a company kept here has every month judged.

Then the review's faults, each on a company of its own: salaries paid on the 27th or 28th before the payroll journal
dated the month's last day pay their own month (QPA); an audit fee accrued to the net pay account (not a payroll
journal) is another entry, not net pay, and so is the payment that clears it (QPB); a month the journal kept reaches
only part of isn't judged (QPC); a company with only pasted journal lines says why nothing is judged (QPD); and Setup's
due day follows a kind changed while it was still the old kind's default. Every company, account, document and amount
is invented.

Run: .venv\\Scripts\\python -m synthetic_tests.statutory_kinds_test
"""
import json
import os
import sqlite3
import sys
import tempfile
from datetime import date
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-statutory-kinds-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import audit, config, db, ledger, masters, nextup, statutory  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QPS", "name": "Quillmoor Payroll Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-451"}]},
    {"code": "QPT", "name": "Quillmoor Partial Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-452"}]},
    {"code": "QPK", "name": "Quillmoor Kept Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-453"}]},
    {"code": "QPA", "name": "Quillmoor Advance Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-454"}]},
    {"code": "QPB", "name": "Quillmoor Accruals Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-455"}]},
    {"code": "QPC", "name": "Quillmoor Midmonth Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-456"}]},
    {"code": "QPD", "name": "Quillmoor Pasted Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-457"}]},
]}), encoding="utf-8")

TODAY = date(2026, 5, 20)


def check(name, ok, detail=""):
    if not ok:
        print(f"FAIL {name}" + (f"\n     {detail}" if detail else ""))
        sys.exit(1)
    print(f"PASS {name}")


def q(sql, args=()):
    with sqlite3.connect(config.DB_PATH) as r:
        r.row_factory = sqlite3.Row
        return [dict(x) for x in r.execute(sql, args)]


def write(why, *statements):
    """Changes made as a person would, on a connection of its own; the ids made."""
    con = db.connect()
    con.arm("user", f"test: {why}")
    try:
        ids = [con.execute(sql, args).lastrowid for sql, args in statements]
        con.commit()
        return ids
    except Exception:
        con.rollback()
        raise
    finally:
        con.disarm()
        con.close()


def S(rm):
    return int(round(rm * 100))


# ---------- 1. update 45 on records at update 44 ----------
full = list(db.MIGRATIONS)
check("update 45 is the statutory kinds (later updates may follow)", len(full) >= 45)
db.MIGRATIONS[:] = full[:44]
# Update 29 as the app made it before slice 7: the table's CHECK on kind without net and zakat.
NEW_TABLE = statutory.TABLE
OLD_KINDS, NEW_KINDS = "('epf', 'socso', 'eis', 'skbbk', 'pcb', 'hrdf', 'other')", "('net', 'epf', 'socso', 'eis', 'skbbk', 'pcb', 'zakat', 'hrdf', 'other')"
check("(the test knows the table's kinds)", NEW_KINDS in NEW_TABLE)
statutory.TABLE = NEW_TABLE.replace(NEW_KINDS, OLD_KINDS)
db.init()
statutory.TABLE = NEW_TABLE
check("the records are at update 44 while they are built", q("PRAGMA user_version")[0]["user_version"] == 44)
QPS, QPT, QPK = (q("SELECT id FROM entities WHERE code = ?", (x,))[0]["id"] for x in ("QPS", "QPT", "QPK"))
CHART = [("150-0000", "RETAINED EARNING", "equity"), ("310-1000", "BANK-EXAMPLE 0001", "asset"),
         ("420-1001", "EPF - PAYABLE", "liability"), ("420-1006", "ZAKAT PAYABLE", "liability"),
         ("420-2001", "SALARY PAYABLE", "liability"), ("420-2000", "ACCRUED AUDIT FEE", "liability"),
         ("900-E001", "EPF - EMPLOYER", "expense"), ("9S0-T002", "SALARY - EXAMPLE", "expense")]
write("the chart of accounts and the first month tracked",
      *[("INSERT INTO gl_accounts (entity_id, code, name, type) VALUES (?, ?, ?, ?)", (e, *a)) for e in (QPS, QPT, QPK) for a in CHART],
      ("UPDATE gl_accounts SET sql_type = 'RE' WHERE code = '150-0000'", ()),
      ("UPDATE entities SET first_month = '2026-01', fy_start = 1 WHERE id IN (?, ?, ?)", (QPS, QPT, QPK)))
(EPF_ID,) = write("EPF confirmed as Setup would at update 44",
                  ("INSERT INTO statutory_accounts (entity_id, kind, label, payable_code, employer_code, due_day, sort, notes) "
                   "VALUES (?, 'epf', 'EPF (KWSP)', '420-1001', '900-E001', 15, 1, 'made-up note')", (QPS,)))
write("its due day changed", ("UPDATE statutory_accounts SET due_day = 14 WHERE id = ?", (EPF_ID,)))
write("and back", ("UPDATE statutory_accounts SET due_day = 15 WHERE id = ?", (EPF_ID,)))
try:
    write("a net salaries account before update 45", ("INSERT INTO statutory_accounts (entity_id, kind, label, payable_code) "
                                                      "VALUES (?, 'net', 'Net', '420-2001')", (QPS,)))
    refused = False
except sqlite3.IntegrityError:
    refused = True
check("at update 44 the kind can't be Net salaries payable", refused)
before_row = q("SELECT * FROM statutory_accounts")
trail_rows = q("SELECT COUNT(*) AS n FROM audit_row WHERE tbl = 'statutory_accounts'")[0]["n"]

db.MIGRATIONS[:] = full
trail = db.init()  # the app's start: update 45
check("the app's start brings the records up to date", q("PRAGMA user_version")[0]["user_version"] == len(full))
check("the account is kept as it was, with the same id", q("SELECT * FROM statutory_accounts") == before_row, q("SELECT * FROM statutory_accounts"))
sql = q("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'statutory_accounts'")[0]["sql"]
check("the table now takes the kinds net and zakat", "'net'" in sql and "'zakat'" in sql, sql)
check("its audit triggers are back", q("SELECT COUNT(*) AS n FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'audit_statutory_accounts%'")[0]["n"] >= 3)
check("the trail kept its rows of the account, and update 45 wrote none (nothing in the records changed)",
      q("SELECT COUNT(*) AS n FROM audit_row WHERE tbl = 'statutory_accounts'")[0]["n"] == trail_rows)
with db.connect() as r:
    v = audit.verify(r)
check("the audit trail checks out after update 45", v["ok"], v)
check("start-up repaired nothing", trail and not trail["triggers_repaired"] and not trail["late_sealed"], trail)
with db.connect() as r:
    statutory.widen_kinds(r)
    r.commit()
check("update 45 again on the made-again table does nothing",
      q("SELECT * FROM statutory_accounts") == before_row
      and q("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'statutory_accounts'")[0]["sql"] == sql)

c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def j(method, path, expect=200, **kw):
    r = getattr(c, method)(BASE + path, headers=H, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:800])
    return r.get_json()


hist = j("get", f"/api/audit/record/statutory_accounts/{EPF_ID}")
check("the account's history is still read from the trail (added, changed twice)", len(hist["changes"]) >= 3, hist)

# ---------- 2. the kinds in Setup, and the suggestion from the chart ----------
opts = dict(next(f for f in masters.KINDS["statutory_accounts"]["fields"] if f["key"] == "kind")["options"])
check("Setup's Kind offers Net salaries payable and Zakat, and names Lindung 24 Jam (SKBBK)",
      opts.get("net") == "Net salaries payable" and opts.get("zakat") == "Zakat" and opts.get("skbbk") == "Lindung 24 Jam (SKBBK)", opts)
check("the kinds are in the page's order", statutory.KINDS == ("net", "epf", "socso", "eis", "skbbk", "pcb", "zakat", "hrdf", "other"))
check("net salaries are told by SALARY, SALARIES or WAGES with PAYABLE or ACCRUED, never by a statutory word",
      [statutory._net_name(n) for n in ("SALARY PAYABLE", "ACCRUED SALARIES", "WAGES PAYABLE", "SALARY - EXAMPLE", "EPF SALARY PAYABLE", "ACCRUED AUDIT FEE")]
      == [True, True, True, False, False, False])
check("ZAKAT is the zakat kind", statutory.kind_of_name("ZAKAT PAYABLE") == "zakat")
d = j("get", f"/api/statutory?entity={QPS}&from=2026-01&to=2026-05")
sug = [(x["kind"], x["payable_code"], x["employer_code"], x["due_day"]) for x in d["suggestion"]]
check("the chart suggests the net salaries payable (due by the 7th) and zakat (the 15th), neither with an employer's share, in the page's order",
      sug == [("net", "420-2001", None, 7), ("zakat", "420-1006", None, 15)], sug)
check("each kind with no account is a card saying Not set up", [(o["kind"], o["off"]) for o in d["off"]]
      == [(k, "Not set up") for k in ("net", "socso", "eis", "skbbk", "pcb", "zakat", "hrdf")], d["off"])
check("the kind words go to the page", d["kind_words"]["net"] == "Net salaries payable" and d["kind_words"]["skbbk"] == "Lindung 24 Jam (SKBBK)")
bad = j("post", "/api/statutory/use-suggested", json={"entity_id": QPS, "kind": "net"}, expect=400)
check("Use this account needs the kind and the payable account", "Say which suggested account" in bad["error"], bad)
r = j("post", "/api/statutory/use-suggested", json={"entity_id": QPS, "kind": "net", "payable_code": "420-2001"})
check("Use this account adds that one suggestion only", r["added"] == 1, r)
net = q("SELECT * FROM statutory_accounts WHERE entity_id = ? AND kind = 'net'", (QPS,))
check("with its kind, account, no employer's share and the 7th", [(x["label"], x["payable_code"], x["employer_code"], x["due_day"]) for x in net]
      == [("Net salaries payable", "420-2001", None, 7)], net)
gone = j("post", "/api/statutory/use-suggested", json={"entity_id": QPS, "kind": "net", "payable_code": "420-2001"}, expect=409)
check("asked again, it says it isn't suggested any more and adds nothing", "isn't suggested any more" in gone["error"]
      and len(q("SELECT 1 FROM statutory_accounts WHERE kind = 'net'")) == 1, gone)
r = j("post", "/api/statutory/use-suggested", json={"entity_id": QPS})
check("Use these accounts adds the rest (zakat)", r["added"] == 1 and q("SELECT kind FROM statutory_accounts WHERE entity_id = ? ORDER BY id", (QPS,))
      == [{"kind": "epf"}, {"kind": "net"}, {"kind": "zakat"}])
made = j("post", "/api/setup/statutory_accounts", json={"entity_id": QPT, "fields": {"kind": "net", "label": "Net salaries payable", "payable_code": "420-2001"}})
check("Setup adds a Net salaries payable with no due day as due by the 7th",
      q("SELECT due_day FROM statutory_accounts WHERE id = ?", (made["id"],)) == [{"due_day": 7}], made)
write("QPT's EPF and zakat", *[("INSERT INTO statutory_accounts (entity_id, kind, label, payable_code, employer_code, due_day) VALUES (?, ?, ?, ?, ?, 15)",
                                (QPT, k, statutory.KIND_WORDS[k], p, e)) for k, p, e in (("epf", "420-1001", "900-E001"), ("zakat", "420-1006", None))])
write("QPK's net", ("INSERT INTO statutory_accounts (entity_id, kind, label, payable_code, due_day) VALUES (?, 'net', 'Net salaries payable', '420-2001', 7)", (QPK,)))

# ---------- 3. the books: a payroll journal each month, the net pay paid, EPF and zakat paid ----------
NET, EPF, EPF_E, ZAKAT = 4800.00, 1100.00, 1200.00, 100.00
con = db.connect()
con.arm("import", "test: SQL documents")


def books(eid, to):
    imp = con.execute("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'made-up.xlsx', ?, 0, 0)",
                      (eid, db.now())).lastrowid
    tb = ledger.new_batch(con, eid, report="trial_balance", sql_import_id=imp, period_from="2026-01-01", period_to="2026-01-31")
    ledger.put_openings(con, eid, tb, "2026-01-01", "sql_tb", [{"code": "310-1000", "name": "BANK-EXAMPLE 0001", "dr_sen": S(90000), "cr_sen": 0},
                                                              {"code": "150-0000", "name": "RETAINED EARNING", "dr_sen": 0, "cr_sen": S(90000)}], True)
    jb = ledger.new_batch(con, eid, report="journal", sql_import_id=imp, period_from="2026-01-01", period_to=to)

    def doc(no, day, book, *lines):
        if day <= to:
            ledger.put_document(con, eid, jb, {"doc_no": no, "doc_date": day, "book": book, "lines": [
                {"code": k, "dr_sen": S(dr), "cr_sen": S(cr), "description": "made up"} for k, dr, cr in lines]})

    for m in ("2026-01", "2026-02", "2026-03", "2026-04"):
        t, n = m[2:4] + m[5:7], db.shift_month(m, 1)
        # the payroll journal: the salary expense against the net pay and what is taken off; no bank line
        doc(f"JV{t}-001", f"{m}-25", "general", ("9S0-T002", NET + EPF + ZAKAT, 0), ("420-2001", 0, NET), ("420-1001", 0, EPF), ("420-1006", 0, ZAKAT))
        doc(f"PV{t}-010", f"{n}-10", "bank", ("420-1001", EPF, 0), ("900-E001", EPF_E, 0), ("310-1000", 0, EPF + EPF_E))
        if m != "2026-04":
            doc(f"PV{t}-014", f"{n}-14", "bank", ("420-1006", ZAKAT, 0), ("310-1000", 0, ZAKAT))
    # the net pay: January's on time, February's after the 7th, March's short, April's never
    for no, day, amt in (("PN2602-005", "2026-02-05", NET), ("PN2603-010", "2026-03-10", NET), ("PN2604-006", "2026-04-06", 4000.00)):
        doc(no, day, "bank", ("420-2001", amt, 0), ("310-1000", 0, amt))
    ledger.finish_batch(con, jb)


books(QPS, "2026-05-31")
books(QPT, "2026-04-30")  # the journal kept stops before April's due day
con.commit()
con.disarm()
con.close()

with db.connect() as r:
    R = statutory.report(r, QPS, "2025-11", "2026-05", TODAY)
by = {a["kind"]: {x["month"]: x for x in a["months"]} for a in R["accounts"]}
check("the check runs on the three accounts, net first", [a["kind"] for a in R["accounts"]] == ["net", "epf", "zakat"], [a["kind"] for a in R["accounts"]])
n = by["net"]
check("the payroll journal (no bank line) owes each month's net pay: it is never taken as a correction",
      all(n[m]["withheld_sen"] == S(NET) and not any(x.get("correction") for x in n[m]["credits"]) for m in ("2026-01", "2026-02", "2026-03", "2026-04")),
      {m: (n[m]["withheld_sen"], n[m]["credits"]) for m in n})
check("January's net pay is paid in full by the 7th", n["2026-01"]["status"] == "cleared" and not n["2026-01"]["paid_late"]
      and n["2026-01"]["due"] == "2026-02-07" and n["2026-01"]["text"] == "Net pay for January 2026 paid in full, on 5 Feb 2026.", n["2026-01"])
check("February's is paid in full, late", n["2026-02"]["status"] == "cleared" and n["2026-02"]["paid_late"]
      and n["2026-02"]["text"] == "Net pay for February 2026 paid in full, the last of it on 10 Mar 2026, after the due day 7 Mar 2026.", n["2026-02"])
check("March's is short: not paid in full", n["2026-03"]["status"] == "short" and n["2026-03"]["difference_sen"] == -S(800)
      and n["2026-03"]["text"] == "Net pay for March 2026: RM 800.00 of it is still unpaid.", n["2026-03"])
check("April's was never paid: late", n["2026-04"]["status"] == "late" and n["2026-04"]["text"] == "Net pay for April 2026 wasn't paid by 7 May 2026.", n["2026-04"])
check("May has no net pay booked", n["2026-05"]["status"] == "nothing" and n["2026-05"]["text"] == "No net pay was booked for May 2026.", n["2026-05"])
check("EPF is checked as before beside it, its employer's share from the voucher",
      all(by["epf"][m]["status"] == "cleared" and by["epf"][m]["employer_sen"] == S(EPF_E) for m in ("2026-01", "2026-02", "2026-03", "2026-04")),
      {m: by["epf"][m]["status"] for m in by["epf"]})
check("zakat is a deduction like PCB: cleared, and April's late", [by["zakat"][m]["status"] for m in ("2026-01", "2026-02", "2026-03", "2026-04")]
      == ["cleared", "cleared", "cleared", "late"] and by["zakat"]["2026-01"]["employer_sen"] == 0)
check("months before the journal kept are Not covered, never judged",
      [(by[k]["2025-11"]["status"], by[k]["2025-12"]["status"]) for k in ("net", "epf", "zakat")] == [("not_covered", "not_covered")] * 3
      and n["2025-12"]["text"] == "Not covered by the journal kept (from 1 Jan 2026).", n["2025-12"])
check("the page is told how far the journal reaches", R["journal"] == {"from": "2026-01-01", "to": "2026-05-31"}
      and R["journal_text"] == "The journal kept runs from 1 Jan 2026 to 31 May 2026; months outside it aren't judged.", R["journal_text"])
probs = sorted((p["kind"], p["month"], p["status"]) for p in R["problems"])
check("the problems: net pay short and late, zakat late", probs == [("net", "2026-03", "short"), ("net", "2026-04", "late"), ("zakat", "2026-04", "late")], probs)
check("the summary names them in one sentence", R["summary"].startswith("3 statutory payables to look at: ") and R["summary"].endswith(".")
      and ".;" not in R["summary"] and ".." not in R["summary"], R["summary"])
check("the cards not set up are the other kinds", [o["kind"] for o in R["off"]] == ["socso", "eis", "skbbk", "pcb", "hrdf"], R["off"])
check("the due day is written 7 May 2026", statutory.day_words("2026-05-07") == "7 May 2026")

with db.connect() as r:
    T = statutory.report(r, QPT, "2026-01", "2026-05", TODAY)
tn = {x["month"]: x for x in next(a for a in T["accounts"] if a["kind"] == "net")["months"]}
check("a month not paid whose due day the journal kept doesn't reach is Not covered yet, not late",
      tn["2026-04"]["status"] == "not_covered" and tn["2026-04"]["text"].startswith("Not covered yet: the journal kept runs to 30 Apr 2026, before the due day 7 May 2026"),
      tn["2026-04"])
check("...a month the journal reaches is judged (March short), and one after it is Not covered",
      tn["2026-03"]["status"] == "short" and tn["2026-05"]["status"] == "not_covered", (tn["2026-03"], tn["2026-05"]))
check("...and Not covered is never a problem", sorted((p["kind"], p["month"]) for p in T["problems"]) == [("net", "2026-03")], T["problems"])
with db.connect() as r:
    K = statutory.report(r, QPK, "2026-01", "2026-05", TODAY)
check("a company kept here has every month judged: no journal reach, nothing Not covered",
      K["journal"] is None and K["journal_text"] is None and all(x["status"] != "not_covered" for a in K["accounts"] for x in a["months"]), K)

# ---------- 4. Next up's rule 14 ----------
with db.connect() as r:
    rows = sorted((x for x in nextup.items(r, TODAY, QPS) if x["rule"] == 14), key=lambda x: x["key"])
words = {(x["key"].split(":")[-2], x["month"]): x for x in rows}
check("rule 14 has a row for each month late or short", sorted(words) == [("net", "2026-03"), ("net", "2026-04"), ("zakat", "2026-04")], sorted(words))
a4, m3, z4 = words[("net", "2026-04")], words[("net", "2026-03")], words[("zakat", "2026-04")]
check("net pay late: its words, and no amount (a salary is one person's pay)",
      a4["text"] == "QPS: Net pay for April 2026 wasn't paid by 7 May 2026. Check it on Statutory payables." and a4["amount"] is None and a4["currency"] is None, a4)
check("net pay short: not paid in full, with no amount either",
      m3["text"] == "QPS: Net pay for March 2026 isn't paid in full. Check it on Statutory payables." and m3["amount"] is None, m3)
check("a zakat row names Statutory payables, with no amount or currency (zakat is about 2.5% of pay: one payer's would tell it)",
      z4["text"] == "QPS: Zakat for April 2026 wasn't paid by 15 May 2026. Check it on Statutory payables."
      and z4["amount"] is None and z4["currency"] is None, z4)
check("each opens Statutory payables on its own month to today", all(x["go"] == {"view": "statutory", "from": f"{x['month']}-01", "to": TODAY.isoformat(),
                                                                         "entity_id": QPS, "month": x["month"]} for x in rows), [x["go"] for x in rows])
acct = q("SELECT id FROM accounts WHERE entity_id = ?", (QPS,))[0]["id"]
j("post", "/api/payments", json={"entity_id": QPS, "month": "2026-04", "description": "April pay - sample", "category": "salary",
                                 "amount": 4800, "account_id": acct, "due_date": "2026-05-07"})
with db.connect() as r:
    after = sorted((x["key"].split(":")[-2], x["month"]) for x in nextup.items(r, TODAY, QPS) if x["rule"] == 14)
check("a salary payment entered and not paid stands for its month's net pay: that month's row goes (the one-row rule)",
      after == [("net", "2026-03"), ("zakat", "2026-04")], after)

# ---------- 5. the review's faults ----------
QPA, QPB, QPC, QPD = (q("SELECT id FROM entities WHERE code = ?", (x,))[0]["id"] for x in ("QPA", "QPB", "QPC", "QPD"))
MORE = CHART + [("9A0-0001", "AUDIT FEE - EXAMPLE", "expense"), ("9S0-T009", "STAFF COSTS - EXAMPLE", "expense")]
write("four more made-up companies",
      *[("INSERT INTO gl_accounts (entity_id, code, name, type) VALUES (?, ?, ?, ?)", (e, *a)) for e in (QPA, QPB, QPC, QPD) for a in MORE],
      ("UPDATE gl_accounts SET sql_type = 'RE' WHERE code = '150-0000'", ()),
      ("UPDATE entities SET first_month = '2026-01', fy_start = 1 WHERE id IN (?, ?, ?, ?)", (QPA, QPB, QPC, QPD)),
      *[("INSERT INTO statutory_accounts (entity_id, kind, label, payable_code, due_day) VALUES (?, 'net', 'Net salaries payable', '420-2001', 7)", (e,))
        for e in (QPA, QPB, QPC, QPD)],
      ("INSERT INTO statutory_accounts (entity_id, kind, label, payable_code, employer_code, due_day) VALUES (?, 'epf', 'EPF (KWSP)', '420-1001', '900-E001', 15)", (QPB,)))
con = db.connect()
con.arm("import", "test: SQL documents of the four companies")


def kept(eid, to, docs, report="journal"):
    """SQL's documents of a company: a trial balance at 1 January and a journal read from then to `to` (or, report
    'grid', documents pasted from the journal grid, with no period)."""
    imp = con.execute("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'made-up.xlsx', ?, 0, 0)",
                      (eid, db.now())).lastrowid
    if report == "journal":
        tb = ledger.new_batch(con, eid, report="trial_balance", sql_import_id=imp, period_from="2026-01-01", period_to="2026-01-31")
        ledger.put_openings(con, eid, tb, "2026-01-01", "sql_tb", [{"code": "310-1000", "dr_sen": S(90000), "cr_sen": 0},
                                                                  {"code": "150-0000", "dr_sen": 0, "cr_sen": S(90000)}], True)
        jb = ledger.new_batch(con, eid, report="journal", sql_import_id=imp, period_from="2026-01-01", period_to=to)
    else:
        jb = ledger.new_batch(con, eid, report="grid", sql_import_id=imp)
    for no, day, book, lines in docs:
        if day <= to:
            ledger.put_document(con, eid, jb, {"doc_no": no, "doc_date": day, "book": book, "lines": [
                {"code": k, "dr_sen": S(dr), "cr_sen": S(cr), "description": "made up"} for k, dr, cr in lines]})
    ledger.finish_batch(con, jb)


LAST = {"2026-01": "31", "2026-02": "28", "2026-03": "31", "2026-04": "30"}
# QPA: the salaries paid on the 27th or 28th, the payroll journal dated the month's last day
kept(QPA, "2026-05-31", [x for m, last in LAST.items() for x in (
    (f"PN{m[2:4]}{m[5:7]}-001", f"{m}-{'27' if m == '2026-02' else '28'}", "bank", [("420-2001", NET, 0), ("310-1000", 0, NET)]),
    (f"JV{m[2:4]}{m[5:7]}-001", f"{m}-{last}", "general", [("9S0-T002", NET, 0), ("420-2001", 0, NET)]))])
# QPB: the payroll journal on the 25th, the net pay paid on the 5th of the next month; an audit fee of 3,000 accrued to the
# same account in March and paid on 15 April, one of 1,000 accrued in April and reversed in May; May's payroll journal debits
# STAFF COSTS (no salary word) and credits EPF beside the net pay; 200 received into the account in May, no month overpaid
QPB_DOCS = [x for m in ("2026-01", "2026-02", "2026-03", "2026-04") for x in (
    (f"JV{m[2:4]}{m[5:7]}-001", f"{m}-25", "general", [("9S0-T002", NET, 0), ("420-2001", 0, NET)]),
    (f"PN{m[2:4]}{m[5:7]}-005", f"{db.shift_month(m, 1)}-05", "bank", [("420-2001", NET, 0), ("310-1000", 0, NET)]))]
QPB_DOCS += [("JV2603-009", "2026-03-31", "general", [("9A0-0001", 3000, 0), ("420-2001", 0, 3000)]),
             ("PV2604-015", "2026-04-15", "bank", [("420-2001", 3000, 0), ("310-1000", 0, 3000)]),
             ("JV2604-009", "2026-04-30", "general", [("9A0-0001", 1000, 0), ("420-2001", 0, 1000)]),
             ("JV2605-009", "2026-05-10", "general", [("420-2001", 1000, 0), ("9A0-0001", 0, 1000)]),
             ("OR2605-001", "2026-05-12", "bank", [("310-1000", 200, 0), ("420-2001", 0, 200)]),
             ("JV2605-001", "2026-05-25", "general", [("9S0-T009", NET + 500, 0), ("420-2001", 0, NET), ("420-1001", 0, 500)])]
kept(QPB, "2026-05-31", QPB_DOCS)
# QPC: the journal kept stops on 20 April; each payroll journal is dated the 30th, paid on the 5th of the next month
kept(QPC, "2026-04-20", [x for m in ("2026-01", "2026-02", "2026-03", "2026-04") for x in (
    (f"JV{m[2:4]}{m[5:7]}-001", f"{m}-{min(LAST[m], '30')}", "general", [("9S0-T002", NET, 0), ("420-2001", 0, NET)]),
    (f"PN{m[2:4]}{m[5:7]}-005", f"{db.shift_month(m, 1)}-05", "bank", [("420-2001", NET, 0), ("310-1000", 0, NET)]))])
# QPD: only January's payroll journal and its payment, pasted from SQL's journal grid
kept(QPD, "2026-12-31", [("JV2601-001", "2026-01-25", "general", [("9S0-T002", NET, 0), ("420-2001", 0, NET)]),
                         ("PN2601-005", "2026-02-05", "bank", [("420-2001", NET, 0), ("310-1000", 0, NET)])], report="grid")
con.commit()
con.disarm()
con.close()


def months(eid, kind="net", m_to="2026-05"):
    with db.connect() as r:
        rep_ = statutory.report(r, eid, "2026-01", m_to, TODAY)
    return rep_, {x["month"]: x for x in next(a for a in rep_["accounts"] if a["kind"] == kind)["months"]}


# fix 2: paid before the month's payroll journal
A, an = months(QPA)
check("salaries paid on the 27th or 28th, before the payroll journal dated the month's last day, pay their own month",
      [(an[m]["status"], an[m]["paid_sen"], an[m]["paid_late"]) for m in LAST] == [("cleared", S(NET), False)] * 4
      and an["2026-01"]["text"] == "Net pay for January 2026 paid in full, on 28 Jan 2026."
      and an["2026-02"]["payments"][0]["doc_no"] == "PN2602-001", {m: (an[m]["status"], an[m]["paid_sen"], an[m]["text"]) for m in an})
check("...nothing is read as an overpayment of the month before, and no month is a problem",
      all(an[m]["difference_sen"] == 0 for m in LAST) and A["problems"] == [], A["problems"])
with db.connect() as r:
    rows_a = [x for x in nextup.items(r, TODAY, QPA) if x["rule"] == 14]
check("...so Next up raises no rule 14 row for them", rows_a == [], [x["text"] for x in rows_a])

# fix 3: only a payroll journal's credit is net pay
B_, bn = months(QPB)
check("an audit fee accrued to the net pay account isn't net pay: March owes only the payroll journal's, paid on time",
      bn["2026-03"]["withheld_sen"] == S(NET) and bn["2026-03"]["status"] == "cleared" and not bn["2026-03"]["paid_late"]
      and [x["doc_no"] for x in bn["2026-03"]["credits"]] == ["JV2603-001"], bn["2026-03"])
check("...the payment that clears it isn't net pay either, nor April's accrual and the journal reversing it to the audit fee in May",
      bn["2026-04"]["status"] == "cleared" and bn["2026-04"]["withheld_sen"] == S(NET)
      and all(x["doc_no"] != "PV2604-015" for m in bn for x in bn[m]["payments"]), bn["2026-04"])
acct_b = next(a for a in B_["accounts"] if a["kind"] == "net")
check("...they are listed apart as other entries on the account, with words saying the check leaves them out",
      [(x["doc_no"], x["amount_sen"]) for x in acct_b["other"]]
      == [("JV2603-009", S(3000)), ("PV2604-015", -S(3000)), ("JV2604-009", S(1000)), ("JV2605-009", -S(1000)), ("OR2605-001", S(200))]
      and "not a payroll journal" in acct_b["other_text"] and "leaves them out" in acct_b["other_text"], acct_b["other"])
# review R39: the Excel lists the same other entries under the net pay account, with the same words and figures
import io  # noqa: E402
from openpyxl import load_workbook  # noqa: E402
rx = c.get(BASE + f"/api/export/books/statutory-payables.xlsx?entity_id={QPB}&from=2026-01&to=2026-05", headers=H)
check("(the statutory payables Excel of QPB downloads)", rx.status_code == 200, rx.data[:300])
xrows = [list(x) for x in load_workbook(io.BytesIO(rx.data)).active.iter_rows(values_only=True)]
at = next((i for i, x in enumerate(xrows) if x[0] == f"Other entries on this account ({len(acct_b['other'])})"), None)
check("the statutory payables Excel lists the net pay account's other entries, under the words the page gives",
      at is not None and xrows[at + 1][0] == acct_b["other_text"] and xrows[at + 2][:4] == ["Date", "Document", "Credit", "Debit"]
      and xrows[at + 2][9] == "Description", xrows[at:at + 3] if at is not None else [x[0] for x in xrows])
got = [(str(x[0])[:10], x[1], x[2], x[3], x[9]) for x in xrows[at + 3:at + 3 + len(acct_b["other"])]] if at is not None else []
check("...one row each, with the page's date, document, credit or debit and description",
      got == [(x["date"], x["doc_no"], x["amount_sen"] / 100 if x["amount_sen"] > 0 else None,
               -x["amount_sen"] / 100 if x["amount_sen"] < 0 else None, x["description"] or None) for x in acct_b["other"]]
      and got[0][:4] == ("2026-03-31", "JV2603-009", 3000, None) and got[1][:4] == ("2026-04-15", "PV2604-015", None, 3000), got)
check("...a payroll journal crediting EPF beside the net pay is net pay, whatever expense it debits (May: due by 7 June); money received isn't",
      bn["2026-05"]["withheld_sen"] == S(NET) and bn["2026-05"]["status"] == "due", bn["2026-05"])
check("...EPF is still checked on its own account", months(QPB, "epf")[1]["2026-05"]["withheld_sen"] == S(500))
with db.connect() as r:
    rows_b = [x for x in nextup.items(r, TODAY, QPB) if x["rule"] == 14]
    ch_b = ledger._Chart(r, QPB)
check("...no problem and no rule 14 row from the accruals", B_["problems"] == [] and rows_b == [], (B_["problems"], rows_b))
check("the payroll journal test, by itself: another statutory payable credited, or a salary or wages account debited; a liability debited is neither",
      [statutory._payroll_doc(ch_b, nets, "420-2001", {"420-2001", "420-1001"})
       for nets in ({"9S0-T002": 100, "420-2001": -100}, {"9S0-T009": 120, "420-2001": -100, "420-1001": -20},
                    {"9A0-0001": 100, "420-2001": -100}, {"420-2001": 100, "310-1000": -100},
                    {"420-2000": 100, "420-2001": -100})] == [True, True, False, False, False])
hint = next(f for f in masters.KINDS["statutory_accounts"]["fields"] if f["key"] == "payable_code")["hint"]
check("Setup's hint on the payable account says only a payroll journal's credit counts as net pay",
      "Only a payroll journal's credit counts as net pay" in hint and "listed apart" in hint, hint)

# fix 4: a month the journal kept reaches only part of
C_, cn = months(QPC, m_to="2026-04")
check("a month the journal kept reaches only part of (to 20 April, the payroll journal dated the 30th) isn't judged",
      cn["2026-04"]["status"] == "not_covered" and cn["2026-04"]["text"].startswith("Not covered in full: the journal kept runs to 20 Apr 2026"),
      cn["2026-04"])
check("...the months it covers to their last day are judged", [cn[m]["status"] for m in ("2026-01", "2026-02", "2026-03")] == ["cleared"] * 3,
      {m: cn[m]["status"] for m in cn})

# fix 5: only pasted journal lines
D_, dn = months(QPD, m_to="2026-03")
check("a company whose lines are only pasted from SQL's journal grid: the check reads them, and says why no month is judged",
      dn["2026-01"]["withheld_sen"] == S(NET) and dn["2026-01"]["paid_sen"] == S(NET)
      and all(x["status"] == "not_covered" and x["text"].startswith("Not covered: only journal lines pasted from SQL are kept") for x in dn.values()),
      {m: (x["status"], x["text"]) for m, x in dn.items()})

# fix 6: the due day follows a kind changed while it is still the old kind's default
made = j("post", "/api/setup/statutory_accounts", json={"entity_id": QPC, "fields": {"kind": "other", "label": "Accrued pay - sample", "payable_code": "420-2000"}})
due = lambda: q("SELECT due_day FROM statutory_accounts WHERE id = ?", (made["id"],))[0]["due_day"]  # noqa: E731
check("(an Other statutory account added with no due day is due by the 15th)", due() == 15)
j("patch", f"/api/setup/statutory_accounts/{made['id']}", json={"fields": {"kind": "net"}})
check("changing its kind to Net salaries payable, the due day untouched, makes it the 7th", due() == 7, due())
j("patch", f"/api/setup/statutory_accounts/{made['id']}", json={"fields": {"kind": "epf", "due_day": 7, "label": "Accrued pay - sample"}})
check("...and back to a statutory kind with the form's other fields as they were, the 15th", due() == 15, due())
j("patch", f"/api/setup/statutory_accounts/{made['id']}", json={"fields": {"due_day": 12}})
j("patch", f"/api/setup/statutory_accounts/{made['id']}", json={"fields": {"kind": "net"}})
check("...a due day entered by hand is kept when the kind changes", due() == 12, due())
j("patch", f"/api/setup/statutory_accounts/{made['id']}", json={"fields": {"kind": "zakat", "due_day": 10}})
check("...and a due day given with the kind is the one kept", due() == 10, due())
print("All statutory kinds tests passed.")
