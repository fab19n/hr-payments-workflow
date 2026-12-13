"""Statement import refuses a statement in another currency than its account's (review R22), on made-up records only. The
PDF reader is stood in for by made-up statement text, so the real statement reader runs on it:
  - a USD statement into a ringgit account is refused, "This is a USD statement; Main is in MYR.", and nothing is
    imported (no statement, no lines, the account's number left as it was);
  - a statement that shows no currency is taken as the account's, into a ringgit account and into a USD one alike;
  - a USD statement into a USD account is taken.

Run: .venv\\Scripts\\python -m synthetic_tests.statement_currency_test
"""
import io
import json
import os
import sqlite3
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-stmt-currency-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8771}), encoding="utf-8")  # never the live app's port

from hrp import config, db, statements  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QCU", "name": "Quillcoin Umber Sdn Bhd", "uses_sql": False, "accounts": [
        {"label": "Main", "bank": "Sample Bank", "number": ""},
        {"label": "Dollar", "bank": "Sample Bank", "number": "", "currency": "USD"}]},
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
ACCTS = {a["label"]: a for a in q("SELECT * FROM accounts")}
check("the made-up accounts are in ringgit and in US dollars", ACCTS["Main"]["currency"] == "MYR" and ACCTS["Dollar"]["currency"] == "USD", ACCTS)


class Page:
    def __init__(self, text):
        self.text = text

    def extract_text(self):
        return self.text


def statement(number, day, currency):
    """Made-up statement text as the PDF reader would give it: one line, from 100.00 to 90.00."""
    d, m, y = day[8:10], day[5:7], day[2:4]
    return "\n".join([f": {number}", f"{d}/{m}/{y}", f"BEGINNING BALANCE{' ' + currency if currency else ''} 100.00",
                      f"{d}/{m} MADE-UP TRANSFER 10.00- 90.00", "ENDING BALANCE : 90.00"])


def upload(acct, number, day, currency):
    text = statement(number, day, currency)
    statements.PdfReader = lambda f: type("R", (), {"pages": [Page(text)]})()
    r = client.post(BASE + "/api/statements", headers=H, content_type="multipart/form-data",
                    data={"file": (io.BytesIO(b"%PDF-1.4 made-up"), "made-up.pdf"), "account_id": str(ACCTS[acct]["id"])})
    return r.status_code, (r.get_json(silent=True) or {})


keep = statements.PdfReader
try:
    code, out = upload("Main", "514000000001", "2026-10-31", "USD")
    check("a USD statement into a ringgit account is refused", code == 400, (code, out))
    check("...saying so in plain words", out.get("error") == "This is a USD statement; Main is in MYR.", out)
    check("...and nothing is imported", not q("SELECT 1 FROM statements") and not q("SELECT 1 FROM statement_lines"))
    check("...nor the account's number filled in from it", not q("SELECT number FROM accounts WHERE label = 'Main'")[0]["number"])
    code, out = upload("Main", "514000000001", "2026-10-31", None)
    check("a statement that shows no currency is taken as the ringgit account's", code == 200 and out.get("lines") == 1, (code, out))
    code, out = upload("Main", "514000000001", "2026-11-30", "MYR")
    check("a ringgit statement into a ringgit account is taken", code == 200, (code, out))
    code, out = upload("Dollar", "514000000002", "2026-10-31", "MYR")
    check("a ringgit statement into a USD account is refused", code == 400 and out.get("error") == "This is a MYR statement; Dollar is in USD.", (code, out))
    code, out = upload("Dollar", "514000000002", "2026-10-31", None)
    check("a statement that shows no currency is taken as the USD account's", code == 200, (code, out))
    code, out = upload("Dollar", "514000000002", "2026-11-30", "USD")
    check("a USD statement into a USD account is taken", code == 200, (code, out))
finally:
    statements.PdfReader = keep

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "statement_currency_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
