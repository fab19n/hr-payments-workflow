r"""An account SQL moved that is not in Setup's chart of accounts (review R1), on made-up records only.

A company kept in SQL has a chart with a bank, retained earnings, sales and electricity. January has 1,000.00 of sales,
223.00 of electricity and 5,000.00 to 900-X0NEW, an account SQL has and the chart doesn't. The profit and loss can't say
what that account is (SQL's trial balance prints no type), so it leaves the amount out, but it must never say the profit
reconciles, and it names the account, in the check, the notes and on the Overview's Profit or loss card. Before the fix
the check said it reconciled and the Overview showed the profit of 777.00 with nothing said.

Run: .venv\Scripts\python -m synthetic_tests.books_left_out_test
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-books-left-out-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, db, finstatements, overview  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_source  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"

(tmp / "seed.json").write_text(json.dumps({"entities": [{"code": "EXL", "name": "Example Lantern Sdn Bhd",
    "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-321"}]}]}), encoding="utf-8")


def check(name, ok, detail=""):
    if not ok:
        print(f"FAIL {name}" + (f"\n     {detail}" if detail else ""))
        sys.exit(1)
    print(f"PASS {name}")


db.init()
con = db.connect()
EID = con.execute("SELECT id FROM entities WHERE code = 'EXL'").fetchone()[0]
con.arm("user", "test: made-up books")
ex = con.execute
for code, name, t, st in [("310-1000", "BANK-EXAMPLE", "asset", "CA"), ("150-0000", "RETAINED EARNING", "equity", "RE"),
                          ("500-0000", "SALES", "income", "SL"), ("900-E001", "ELECTRICITY", "expense", "EP")]:
    ex("INSERT INTO gl_accounts (entity_id, code, name, type, sql_type) VALUES (?,?,?,?,?)", (EID, code, name, t, st))
now = "2026-02-02T09:00:00"
imp = ex("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?,?,?,?,?)",
         (EID, "tb.xlsx", now, 0, 0)).lastrowid
b = ex("""INSERT INTO ledger_batches (entity_id, origin, report, sql_import_id, period_from, period_to, read_at)
          VALUES (?, 'sql', 'trial_balance', ?, '2026-01-01', '2026-01-31', ?)""", (EID, imp, now)).lastrowid
for code, dr, cr in [("310-1000", 1000000, 0), ("150-0000", 0, 1000000)]:
    ex("""INSERT INTO ledger_openings (entity_id, account_code, as_of, dr_sen, cr_sen, source, batch_id, set_at)
          VALUES (?,?,?,?,?,'sql_tb',?,?)""", (EID, code, "2026-01-01", dr, cr, b, now))
docs = [("OR2601-001", "2026-01-05", [("310-1000", 100000, 0), ("500-0000", 0, 100000)]),
        ("PV2601-001", "2026-01-10", [("900-E001", 22300, 0), ("310-1000", 0, 22300)]),
        ("PV2601-002", "2026-01-20", [("900-X0NEW", 500000, 0), ("310-1000", 0, 500000)])]


def add(docs):
    for no, d, lines in docs:
        did = ex("""INSERT INTO ledger_docs (entity_id, origin, doc_no, doc_key, doc_date, book, dr_sen, cr_sen, line_count,
                    fingerprint, batch_id) VALUES (?, 'sql', ?, ?, ?, 'bank', ?, ?, ?, ?, ?)""",
                 (EID, no, no, d, sum(x[1] for x in lines), sum(x[2] for x in lines), len(lines), no, b)).lastrowid
        for i, (code, dr, cr) in enumerate(lines):
            ex("INSERT INTO ledger_lines (doc_id, entity_id, seq, account_code, dr_sen, cr_sen) VALUES (?,?,?,?,?,?)",
               (did, EID, i + 1, code, dr, cr))


add(docs)
con.commit()
con.disarm()

c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}

r = c.get(BASE + f"/api/books/profit-and-loss?entity={EID}&from=2026-01-01&to=2026-01-31", headers=H)
check("the profit and loss opens", r.status_code == 200, r.data[:300])
d = r.get_json()
ch = d["check"]
check("the profit leaves out the account not in the chart", d["figures"]["after_tax"][-1] == 77700, d["figures"]["after_tax"])
check("the check never says the profit reconciles while an account is left out", ch["reconciles"] is False, ch)
check("the check names the account and its amount", "900-X0NEW" in ch["text"] and "5,000.00 debit" in ch["text"], ch["text"])
check("the check doesn't say the profit is the trial balance's movement", "is the trial balance's" not in ch["text"], ch["text"])
check("the check lists the account left out", ch["left_out"] == ["900-X0NEW"], ch)
check("the notes say the account is not in the chart and not counted",
      any("Not in the chart of accounts" in n and "900-X0NEW" in n for n in d["notes"]), d["notes"])

e = con.execute("SELECT * FROM entities WHERE id = ?", (EID,)).fetchone()
pl = overview.pl(con, e, "2026-01", date(2026, 2, 3))
check("the Overview's Profit or loss card names the account left out", pl["left_out"] == ["900-X0NEW"], pl)
r = c.get(BASE + f"/api/overview/pl?month=2026-01&entity_id={EID}", headers=H)
check("the card's answer carries the account left out", r.status_code == 200 and
      r.get_json()["companies"][0].get("left_out") == ["900-X0NEW"], r.data[:400])
src = app_source()
stale = re.search(r"stale: cs => \{ const s = cs\.filter\(c => c\.stale\).*?\.join\(\" · \"\); \}", src, re.S)
check("the Overview card's warning is found", stale is not None)
js = tmp / "pl_stale.js"
js.write_text(f"""const shortDate = d => d; const f = {stale.group(0)[len("stale: "):]};
const one = [{{ code: "EXL", left_out: ["900-X0NEW"] }}], two = [{{ code: "EXL", left_out: ["900-X0NEW"] }}, {{ code: "EXM", left_out: [] }}];
console.log(JSON.stringify([f(one), f(two)]));""", encoding="utf-8")
out = subprocess.run([shutil.which("node"), str(js)], capture_output=True, text=True, encoding="utf-8")
check("the warning runs in Node", out.returncode == 0, out.stderr[-600:])
one, two = json.loads(out.stdout)
check("the Overview card says, in a full sentence, that the profit leaves the account out and doesn't reconcile",
      one == "The profit leaves out 900-X0NEW (not in the chart of accounts), so it doesn't reconcile. "
             "Add it in Setup › Chart of accounts", one)
check("...with the company's code first when there are several", two.startswith("EXL: The profit leaves out 900-X0NEW"), two)

# Once the account is in the chart, with its type, it is counted and the check reconciles again.
con.arm("user", "test: add the account")
con.execute("INSERT INTO gl_accounts (entity_id, code, name, type, sql_type) VALUES (?,?,?,?,?)",
            (EID, "900-X0NEW", "NEW EXPENSE", "expense", "EP"))
con.commit()
con.disarm()
d = finstatements.profit_and_loss(con, EID, "2026-01-01", "2026-01-31")
check("added to the chart, the account is counted: a loss of 4,223.00", d["figures"]["after_tax"][-1] == -422300, d["figures"]["after_tax"])
check("and the profit reconciles", d["check"]["reconciles"] is True and not d["check"]["left_out"], d["check"])
check("the Overview card leaves nothing out", overview.pl(con, e, "2026-01", date(2026, 2, 3))["left_out"] == [])

print("all checks passed")
