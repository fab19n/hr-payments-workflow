"""The trial balance of a company whose first SQL trial balance is mid-year (review R33), on made-up records only.

A company with its financial year from January whose first SQL trial balance kept has its openings at 1 July opened
the trial balance from 1 January: "Can't be totalled", and even its closing totals blank. Now:
1. With no dates, the trial balance (and its check against SQL, and its Excel) starts from the first opening kept,
   1 July, and balances with every total filled in.
2. A period chosen from 1 January still can't total its openings, but its closing columns are totalled (every closing
   is known), and the note says where the first opening kept is.
3. A company whose openings are at the year start opens from the year start as before.

Run: .venv\\Scripts\\python -m synthetic_tests.tb_first_opening_test
"""
import io
import os
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-tb-first-opening-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import books, config, db, ledger  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"


def check(name, ok, detail=""):
    if not ok:
        print(f"FAIL {name}" + (f"\n     {detail}" if detail else ""))
        sys.exit(1)
    print(f"PASS {name}")


db.init()
S = lambda rm: int(round(rm * 100))  # noqa: E731
con = db.connect()
con.arm("user", "test: made-up companies and their SQL reports")


def company(code, name):
    con.execute("INSERT INTO entities (code, name, uses_sql, fy_start) VALUES (?, ?, 1, 1)", (code, name))
    eid = con.execute("SELECT id FROM entities WHERE code = ?", (code,)).fetchone()[0]
    for a in (("100-0000", "MADE-UP CAPITAL", "equity", None), ("150-0000", "RETAINED EARNING", "equity", "RE"),
              ("310-1000", "BANK-EXAMPLE 0001", "asset", None), ("530-1000", "OTHER INCOME", "income", None),
              ("900-E002", "ELECTRICITY", "expense", None)):
        con.execute("INSERT INTO gl_accounts (entity_id, code, name, type, sql_type) VALUES (?, ?, ?, ?, ?)", (eid, *a))
    return eid


def batch(eid, report, f, t):
    imp = con.execute("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'made-up.xlsx', ?, 0, 0)",
                      (eid, db.now())).lastrowid
    return ledger.new_batch(con, eid, origin="sql", report=report, sql_import_id=imp, file_name=f"{report}.xlsx", period_from=f, period_to=t,
                            period_source="printed" if report == "journal" else None,
                            sections=[{"label": "Bank Journal", "book": "bank"}] if report == "journal" else None)


def books_of(eid, opening_day, figs):
    tb = batch(eid, "trial_balance", opening_day, "2026-07-31")
    ledger.put_openings(con, eid, tb, opening_day, "sql_tb", [{"code": c, "dr_sen": S(max(v, 0)), "cr_sen": S(max(-v, 0))} for c, v in figs], True)
    jb = batch(eid, "journal", opening_day, "2026-08-31")
    ledger.put_document(con, eid, jb, {"doc_no": "OR-1", "doc_date": "2026-08-10", "book": "bank",
                                       "lines": [{"code": "310-1000", "dr_sen": S(300), "cr_sen": 0}, {"code": "530-1000", "dr_sen": 0, "cr_sen": S(300)}]})


MID = company("EXM", "Example Midyear Sdn Bhd")
books_of(MID, "2026-07-01", [("100-0000", -8000), ("150-0000", -2000), ("310-1000", 10500), ("530-1000", -600), ("900-E002", 100)])
JAN = company("EXJ", "Example January Sdn Bhd")
books_of(JAN, "2026-01-01", [("100-0000", -8000), ("150-0000", -2000), ("310-1000", 10000)])
con.commit()
con.disarm()
con.close()

c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def tb(eid, q=""):
    r = c.get(f"{BASE}/api/books/trial-balance?entity={eid}{q}", headers=H)
    assert r.status_code == 200, r.data[:400]
    return r.get_json()


# ---------- 1. no dates: from the first opening kept ----------
d = tb(MID)
check("with no dates, the trial balance starts from the first opening kept, 1 July", d["from"] == "2026-07-01" and d["to"] == "2026-08-31",
      (d["from"], d["to"]))
check("and balances, with every total filled in", d["state"] == "balanced" and all(v is not None for v in d["totals"].values()),
      (d["state"], d["totals"]))
con = db.connect()
check("books.trial_balance with no dates starts there too", books.trial_balance(con, MID)["from"] == "2026-07-01")
con.close()
r = c.get(f"{BASE}/api/export/books/trial-balance.xlsx?entity_id={MID}", headers=H)
check("the Excel of the trial balance is made", r.status_code == 200, r.data[:300])
from openpyxl import load_workbook  # noqa: E402
title = str(load_workbook(io.BytesIO(r.data)).active.cell(row=2, column=1).value)
check("and starts there too", "01/07/2026 to 31/08/2026" in title, title)

# ---------- 2. a period from the year start: the closing columns are totalled ----------
d = tb(MID, "&from=2026-01-01&to=2026-08-31")
check("from 1 January the openings can't be totalled", d["state"] == "unknown" and d["totals"]["opening_dr_sen"] is None, (d["state"], d["totals"]))
check("but the closing columns are, as every closing is known",
      d["totals"]["closing_dr_sen"] == S(10800 + 100) and d["totals"]["closing_cr_sen"] == S(8000 + 2000 + 900), d["totals"])
note = next((n for n in d["notes"] if "No opening balance is kept" in n), "")
check("the note says the closing totals are added up and where the first opening kept is",
      "closing totals are added up" in note and "first opening kept is on" in note, note)

# ---------- 3. openings at the year start: as before ----------
d = tb(JAN)
check("a company whose openings are at the year start opens from the year start", d["from"] == "2026-01-01" and d["state"] == "balanced",
      (d["from"], d["state"]))
print("All checks passed.")
