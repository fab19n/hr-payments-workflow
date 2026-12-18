"""Books and Customers and suppliers for a company kept here (review R54), on made-up records only. Every company, code
and name is invented.

A company kept here has no books yet: they come with the Sales, Purchases and Journals pages, which aren't built. Before,
Books' "No books yet" sent it to Journals for opening balances and to book a statement line, Customers and suppliers'
"No balances" to Sales and Purchases (placeholders all but the bank), and the ageing note spoke of "SQL's exports". Now:
  - the ageing note of a company kept here (the list and a statement) has no SQL in it; a company kept in SQL keeps
    SQL's words, unchanged;
  - Books' No books yet says plainly that books for a company kept here come later, with no link to Journals, Sales or
    Purchases, only Bank and reconciliation, where its statements are kept meanwhile;
  - Customers and suppliers' No balances says the same, with no Sales and Purchases button; Setup's Customers and
    suppliers stays.

Run: .venv\\Scripts\\python -m synthetic_tests.kept_here_books_words_test
"""
import json
import os
import re
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-kept-here-words-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8777}), encoding="utf-8")  # never the live app's port

from hrp import config, db, receivables as rv  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_source  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QKS", "name": "Quillmoor Sqlkept Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-611"}]},
    {"code": "QKH", "name": "Quillmoor Herekept Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-612"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:1200])


db.init()
client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
assert config.SETTINGS["port"] != 8626
HERE = getattr(rv, "HERE_NOTE", "(none)")
con = db.connect()
IDS = {r["code"]: r["id"] for r in con.execute("SELECT id, code FROM entities")}
con.arm("user", "test: a chart and a customer for each company")
for code, eid in IDS.items():
    con.execute("INSERT INTO gl_accounts (entity_id, code, name, type, special, sql_type) VALUES (?, '300-0000', 'TRADE DEBTORS', 'asset', 'debtor_control', 'CA')", (eid,))
    con.execute("INSERT INTO parties (entity_id, kind, name, sql_code, gl_code) VALUES (?, 'customer', 'Example Larch Goods - sample', '300-L0001', '300-0000')", (eid,))
con.commit()
con.disarm()

# ---------- the ageing note ----------
here_list = rv.balances(con, IDS["QKH"], "2026-01-01", "2026-06-30", "customers")
here_stmt = rv.statement(con, IDS["QKH"], "300-L0001", "2026-01-01", "2026-06-30")
check("a company kept here: the list's ageing note has no SQL in it", "SQL" not in here_list["ageing_note"] and here_list["ageing_note"] == HERE, here_list["ageing_note"])
check("...nor a statement's", "SQL" not in here_stmt["ageing_note"] and here_stmt["ageing_note"] == HERE, here_stmt["ageing_note"])
check("...and it still says how the ageing works (oldest invoice first, aged by its date, brought forward)",
      all(w in HERE for w in ("oldest invoice still open first", "within 30 days", "brought forward")), HERE)
sql_list = rv.balances(con, IDS["QKS"], "2026-01-01", "2026-06-30", "customers")
sql_stmt = rv.statement(con, IDS["QKS"], "300-L0001", "2026-01-01", "2026-06-30")
check("a company kept in SQL keeps SQL's words, unchanged", sql_list["ageing_note"] == sql_stmt["ageing_note"] == rv.FIFO_NOTE
      and rv.FIFO_NOTE.startswith("SQL's exports don't say"), sql_list["ageing_note"])
r = client.get(BASE + f"/api/books/parties?entity={IDS['QKH']}&side=customers", headers=H)
check("the route gives a company kept here the note without SQL", r.status_code == 200 and r.get_json()["ageing_note"] == HERE, r.data[:300])

# ---------- the pages ----------
src = app_source()


def fn(name):
    m = re.search(r"\nfunction " + name + r"\(e\) \{(.*?)\n\}", src, re.S)
    return m.group(1) if m else ""


nb, np_ = fn("bkNoBooks"), fn("ptNoBalances")
check("(Books' No books yet and Customers and suppliers' No balances are found)", bool(nb) and bool(np_))
check("Books' No books yet says books for a company kept here come later",
      "No books yet" in nb and "Books for a company kept here come later" in nb and "aren't built yet" in nb, nb)
check("...with no link to Journals, Sales or Purchases",
      not any(p in nb for p in ("accounting/journals", "accounting/sales", "accounting/purchases")) and "Opening balances in Journals" not in nb, nb)
check("...nor the promise that a voucher posted starts the books", "starts them" not in nb and "Book a statement line" not in nb, nb)
check("...only Bank and reconciliation, where its statements are kept", 'MENU_BY_PAGE["accounting/bank"]' in nb and "Bank and reconciliation</a>" in nb, nb)
check("Customers and suppliers' No balances says the same",
      "No balances" in np_ and "Books for a company kept here come later" in np_ and "Balances start with the first invoice" not in np_, np_)
check("...with no Sales and Purchases button, Setup's Customers and suppliers kept",
      "accounting/sales" not in np_ and ">Sales and Purchases</a>" not in np_ and 'data-pt-setup="parties"' in np_, np_)

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "kept_here_books_words_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
