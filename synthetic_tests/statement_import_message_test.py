"""The statement import's message (review R51), on made-up records only. The PDF reader is stood in for by made-up
statement text, so the real statement reader runs on it:
  - the count of bank charges and own transfers is of the statement just imported only: an earlier statement's own
    transfer waiting for the other account's statement is looked at again, but not counted again;
  - a statement whose lines don't come to its printed closing balance is still imported, its reply says check_ok false,
    and the page's message then adds "The statement doesn't add up to its closing balance: check the PDF".

Run: .venv\\Scripts\\python -m synthetic_tests.statement_import_message_test
"""
import io
import json
import os
import re
import sqlite3
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-stmt-message-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8778}), encoding="utf-8")  # never the live app's port

from hrp import config, db, statements  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_source  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QSM", "name": "Quillsmere Teal Sdn Bhd", "uses_sql": False, "accounts": [
        {"label": "Main", "bank": "Sample Bank", "number": ""}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900])


def q(sql, args=()):
    r = sqlite3.connect(config.DB_PATH)
    r.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in r.execute(sql, args)]
    finally:
        r.close()


db.init()
client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
assert config.SETTINGS["port"] != 8626
MAIN = q("SELECT * FROM accounts WHERE label = 'Main'")[0]


class Page:
    def __init__(self, text):
        self.text = text

    def extract_text(self):
        return self.text


def statement(day, opening, lines, closing):
    """Made-up statement text as the PDF reader would give it: lines are (description, amount), each carrying the
    balance forward; closing is the printed ending balance."""
    d, m, y = day[8:10], day[5:7], day[2:4]
    out, bal = [": 514000000077", f"{d}/{m}/{y}", f"BEGINNING BALANCE {opening:.2f}"], opening
    for desc, amt in lines:
        bal = round(bal + amt, 2)
        out.append(f"{d}/{m} {desc} {abs(amt):.2f}{'-' if amt < 0 else '+'} {bal:.2f}")
    out.append(f"ENDING BALANCE : {closing:.2f}")
    return "\n".join(out)


def upload(text):
    statements.PdfReader = lambda f: type("R", (), {"pages": [Page(text)]})()
    r = client.post(BASE + "/api/statements", headers=H, content_type="multipart/form-data",
                    data={"file": (io.BytesIO(b"%PDF-1.4 made-up"), "made-up.pdf"), "account_id": str(MAIN["id"])})
    return r.status_code, (r.get_json(silent=True) or {})


keep = statements.PdfReader
try:
    # October: a bank charge and a transfer to an account whose statement isn't imported (it waits for its other side)
    code, out = upload(statement("2026-10-31", 1000.00, [("BANK CHARGES MADE-UP", -5.00), ("FUND XFER TO FCA MADE-UP", -100.00),
                                                         ("MADE-UP SUPPLIER PAYMENT", -45.00)], 850.00))
    check("October's statement is imported", code == 200, (code, out))
    check("...counting its bank charge and its own transfer", out.get("no_docs") == 2, out)
    check("...and it adds up to its closing balance", out.get("check_ok") is True, out)
    waiting = q("SELECT note FROM statement_lines WHERE note LIKE '%not imported yet%'")
    check("(October's transfer waits for the other account's statement)", len(waiting) == 1, waiting)

    # November: no charge and no transfer of its own; October's waiting transfer is looked at again
    code, out = upload(statement("2026-11-30", 850.00, [("MADE-UP CUSTOMER RECEIPT", 300.00)], 1150.00))
    check("November's statement is imported", code == 200, (code, out))
    check("...counting none of October's lines: it has no bank charge or own transfer of its own", out.get("no_docs") == 0, out)
    check("...October's transfer is still marked", len(q("SELECT 1 FROM statement_lines WHERE note LIKE '%not imported yet%'")) == 1)

    # December: one charge of its own, and a printed closing balance its lines don't come to
    code, out = upload(statement("2026-12-31", 1150.00, [("SERVICE CHARGE MADE-UP", -2.00), ("MADE-UP RENT", -400.00)], 700.00))
    check("December's statement, whose lines don't come to its closing balance, is still imported", code == 200, (code, out))
    check("...counting its own bank charge only", out.get("no_docs") == 1, out)
    check("...and saying it doesn't add up (check_ok false)", out.get("check_ok") is False, out)
    check("(the statement is kept as not checked)", q("SELECT check_ok FROM statements WHERE month = '2026-12'")[0]["check_ok"] == 0)
finally:
    statements.PdfReader = keep

# The page's message after an import
src = app_source()
m = re.search(r'if \(ev\.target\.id === "stmtForm"\) \{(.*?)\n  \}', src, re.S)
form = m.group(1) if m else ""
check("(the page's statement form is found)", bool(form))
check("the message adds the sentence when the statement doesn't add up",
      "r.check_ok === false ? \" The statement doesn't add up to its closing balance: check the PDF.\"" in form, form[-600:])
check("...and still counts the statement's own bank charges or own transfers", "${r.no_docs} bank charges or own transfers" in form)

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "statement_import_message_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
